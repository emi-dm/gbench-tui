"""Direct `gbench` runner: executes `python -m gbench.cli` natively on the host.

Uses `gbench`'s own CLI, `build_subprocess_env`, `ProgressTracker`, `redact_log_line`,
and `normalize_endpoint`. For local GGUF (+ optional LoRA) endpoints, starts `llama-server`
with `--lora` / `--lora-scaled` on demand and passes native `--tags lora:<name>` to `gbench`.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from gbench.core.config import normalize_endpoint
from gbench.merge import merge_runs as gbench_merge_runs
from gbench.web.cli_contract import build_subprocess_env
from gbench.web.progress import ProgressTracker
from gbench.web.schemas import JobSpec
from gbench.web.security import redact_log_line

from . import notify, servers
from .config import Endpoint, Settings, config_dir, detect_adapter

TIERS = {
    "evals": "Official gbench eval suites by pillar: Coding, Math, General Knowledge, Agentic… (--evals-only)",
    "golden": "Golden Set: 16 fast deterministic sanity, chat-template & tool-use checks (--golden-only)",
    "perf": "Performance: throughput (decode tok/s) & latency (TTFT ms) benchmarks (--personal / --serving-only)",
    "quality": "Agentic quality: multi-turn GemmaClaw QA & real-world workflow scenarios (--quality-only)",
    "preflight": "Preflight: verify suites, tokenizers & prerequisites without calling the model (--preflight)",
}

TIER_SHORT_GUIDE: dict[str, str] = {
    "evals": "Scores your model on official benchmarks (Coding, Math, Knowledge, Long-Ctx, Tool Use). Use --eval-limit (e.g. 20) for fast checks or 0 for the full suite.",
    "golden": "Runs 16 fast, deterministic smoke tasks (chat template, JSON, math, code, tool use, safety) to verify serving setup before long evals.",
    "perf": "Measures real inference speed: decode tok/s, prompt processing & time-to-first-token (TTFT) with --personal (single stream) or quick serving load.",
    "quality": "Runs end-to-end agentic GemmaClaw quality scenarios testing multi-step reasoning and tool reliability.",
    "preflight": "Validates suite dependencies, datasets, and tokenizer access locally — sends zero inference requests to your model.",
}

_SAFE_TAG_VAL = re.compile(r"[^A-Za-z0-9_./-]+")


def _lora_tags(ep: Endpoint) -> list[str]:
    """Return gbench-valid `--tags key:value` entries describing the active LoRA/quant."""
    tags: list[str] = []
    ad = ep.effective_adapter
    if ad:
        clean = _SAFE_TAG_VAL.sub("-", ad).strip("-")
        if clean:
            tags.append(f"lora:{clean}")
        scale = float(ep.lora_scale if ep.lora_scale is not None else 1.0)
        if abs(scale - 1.0) > 1e-6:
            tags.append(f"lora_scale:{scale:g}")
    q = ep.effective_quant
    if q:
        clean_q = _SAFE_TAG_VAL.sub("-", q).strip("-")
        if clean_q:
            tags.append(f"quant:{clean_q}")
    if ep.is_mlx:
        tags.append("backend:mlx")
    return tags


@dataclass
class RunSpec:
    endpoint: Endpoint
    tier: str = "evals"
    evals: list = field(default_factory=list)
    golden_tasks: list = field(default_factory=list)
    scenarios: list = field(default_factory=list)
    eval_limit: int = 20
    max_output_tokens: int = 4096
    thinking: bool = False
    temperature: str = ""
    concurrency: int = 2
    suite_timeout: int = 3600
    perf_mode: str = "personal"
    shard: str = ""
    skip_existing: bool = False
    dry_run: bool = False
    stop_server_after: bool = False  # stop llama-server after this spec (used by Arena batches)

    def run_id(self) -> str:
        ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        tag = self.endpoint.name
        q = self.endpoint.effective_quant
        if q and q.lower() not in tag.lower().replace("-", "_"):
            tag = f"{tag}-{q}"
        ad = self.endpoint.effective_adapter
        if ad and ad.lower() not in tag.lower().replace("_", "-"):
            tag = f"{tag}-{ad}"
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", tag)[:46]
        return f"{ts}-{safe}-{self.tier}"

    def to_job_spec(self) -> JobSpec | None:
        """Build gbench's own typed JobSpec when possible (used by gbench's ProgressTracker)."""
        ep = self.endpoint
        mode_map = {
            "golden": "golden",
            "evals": "evals",
            "preflight": "evals",
            "perf": "performance",
            "quality": "quality",
        }
        mode = mode_map.get(self.tier, "evals")
        models = [ep.model] if ep.model else [ep.name or "default"]
        tok = ep.tokenizer or (ep.model if "/" in (ep.model or "") else "google/gemma-3-4b-it")
        kw: dict = {
            "mode": mode,
            "models": models,
            "remote_endpoint": normalize_endpoint(ep.base_url) or ep.base_url,
            "tokenizer": tok,
            "served_model_id": ep.served_model_id or None,
            "tags": _lora_tags(ep),
            "skip_existing": self.skip_existing,
        }
        if mode == "golden":
            kw["golden_only"] = True
            kw["golden_tasks"] = list(self.golden_tasks)
        elif mode == "evals":
            kw["evals_only"] = True
            kw["evals"] = list(self.evals or ["gsm8k"])
            kw["max_output_tokens"] = max(1, int(self.max_output_tokens or 4096))
            if self.eval_limit:
                kw["eval_limit"] = int(self.eval_limit)
            if self.concurrency:
                kw["eval_concurrency"] = int(self.concurrency)
            if self.suite_timeout:
                kw["suite_timeout"] = int(self.suite_timeout)
            kw["eval_thinking"] = bool(self.thinking)
            if str(self.temperature).strip():
                try:
                    kw["temperature"] = float(str(self.temperature).strip())
                except ValueError:
                    pass
            if self.shard.strip():
                kw["shard"] = self.shard.strip()
            kw["preflight"] = self.tier == "preflight"
        elif mode == "performance":
            kw["preset"] = "quick"
            if self.perf_mode == "personal":
                kw["personal"] = True
                if ep.gguf:
                    kw["text_only"] = True
            else:
                kw["serving_only"] = True
                kw["text_only"] = True
                kw["no_stress_test"] = True
        elif mode == "quality":
            kw["quality_only"] = True
            kw["eval_thinking"] = bool(self.thinking)
            kw["scenarios"] = list(self.scenarios)
        try:
            return JobSpec(**kw)
        except Exception:  # noqa: BLE001
            return None


def gbench_args(spec: RunSpec, results_dir: str, plugin_dirs: list[str] | None = None) -> list[str]:
    """Build the exact `gbench` CLI command line for `spec`."""
    ep = spec.endpoint
    url = normalize_endpoint(ep.base_url) or ep.base_url.strip()
    a = ["gbench", "--remote-endpoint", url, "--results-dir", results_dir]
    if ep.model:
        a += ["--models", ep.model]
    if ep.served_model_id:
        a += ["--served-model-id", ep.served_model_id]
    if ep.tokenizer:
        a += ["--tokenizer", ep.tokenizer]
    tags = _lora_tags(ep)
    if tags:
        a += ["--tags", *tags]
    if spec.skip_existing:
        a += ["--skip-existing"]

    if spec.tier == "golden":
        a += ["--golden-only"]
        if spec.golden_tasks:
            a += ["--golden-tasks", *spec.golden_tasks]
    elif spec.tier in ("evals", "preflight"):
        a += ["--evals-only", "--evals", *(spec.evals or ["gsm8k"])]
        if plugin_dirs:
            a += ["--eval-plugins-dir", *plugin_dirs]
        a += ["--max-output-tokens", str(spec.max_output_tokens)]
        if spec.tier == "preflight":
            a += ["--preflight"]
        else:
            if spec.eval_limit:
                a += ["--eval-limit", str(spec.eval_limit)]
            if spec.concurrency:
                a += ["--eval-concurrency", str(spec.concurrency)]
            if spec.suite_timeout:
                a += ["--suite-timeout", str(spec.suite_timeout)]
            if spec.shard.strip():
                a += ["--shard", spec.shard.strip()]
    elif spec.tier == "perf":
        if spec.perf_mode == "personal":
            a += ["--personal"]
            if ep.gguf:
                a += ["--text-only"]
        else:
            a += ["--serving-only", "--preset", "quick", "--text-only", "--no-stress-test"]
    elif spec.tier == "quality":
        a += ["--quality-only"]
        if spec.scenarios:
            a += ["--scenarios", *spec.scenarios]

    if spec.tier != "perf":
        if spec.thinking:
            a += ["--eval-thinking"]
        if str(spec.temperature).strip():
            a += ["--temperature", str(spec.temperature).strip()]
    if spec.dry_run:
        a += ["--dry-run"]
    return a


def command_preview(spec: RunSpec, results_dir: str = "<results>/<run_id>",
                    plugin_dirs: list[str] | None = None) -> str:
    return " ".join(gbench_args(spec, results_dir, plugin_dirs=plugin_dirs))


def specs_for_preset(ep: Endpoint, preset_name: str, settings: Settings, stop_after: bool = False) -> list[RunSpec]:
    """Expand a preset name (e.g. 'smoke', 'core', 'quant-shootout') into an ordered list of RunSpecs."""
    preset = settings.all_presets().get(preset_name)
    if not preset:
        raise KeyError(f"unknown preset {preset_name!r}")
    d = settings.run
    out: list[RunSpec] = []
    steps = preset.get("steps") or []
    for i, st in enumerate(steps):
        tier = st.get("tier", "golden")
        out.append(RunSpec(
            endpoint=ep,
            tier=tier,
            evals=list(st.get("evals") or d.evals),
            golden_tasks=list(st.get("golden_tasks") or []),
            scenarios=list(st.get("scenarios") or d.scenarios),
            eval_limit=int(st.get("eval_limit", d.eval_limit)),
            max_output_tokens=int(st.get("max_output_tokens", d.max_output_tokens)),
            thinking=bool(st.get("thinking", d.thinking)),
            temperature=str(st.get("temperature", d.temperature)),
            concurrency=int(st.get("concurrency", d.concurrency)),
            suite_timeout=int(st.get("suite_timeout", d.suite_timeout)),
            perf_mode=str(st.get("perf_mode", d.perf_mode)),
            shard=str(st.get("shard", d.shard)),
            skip_existing=bool(st.get("skip_existing", d.skip_existing)),
            stop_server_after=(stop_after and i == len(steps) - 1),
        ))
    return out


def build_arena_specs(endpoints: list[Endpoint], preset_name: str, settings: Settings,
                      stop_between: bool = True) -> list[RunSpec]:
    """Build a sequential Arena batch across models, quantizations or LoRAs."""
    specs: list[RunSpec] = []
    for ep in endpoints:
        specs.extend(specs_for_preset(ep, preset_name, settings, stop_after=stop_between))
    return specs


build_sweep_specs = build_arena_specs


def build_lora_scale_arena_specs(
    ep: Endpoint,
    lora_path: str,
    scales: list[float],
    preset_name: str,
    settings: Settings,
) -> list[RunSpec]:
    """Build a sequential LoRA Scale Arena: evaluates scale=0.0 (base) and each LoRA scale under one preset."""
    base_ad = detect_adapter(lora_path) or Path(lora_path).stem or "lora"
    specs: list[RunSpec] = []
    for sc in scales:
        val = float(sc)
        if abs(val) <= 1e-9:
            variant = replace(
                ep,
                name=f"{ep.name}-base",
                lora="",
                lora_scale=0.0,
                adapter_name="",
            )
        else:
            sc_tag = f"{val:g}"
            ad_lbl = f"{base_ad}-{sc_tag}"
            variant = replace(
                ep,
                name=f"{ep.name}-{ad_lbl}",
                lora=lora_path,
                lora_scale=val,
                adapter_name=ad_lbl,
            )
        specs.extend(specs_for_preset(variant, preset_name, settings, stop_after=True))
    return specs


def _build_env(ep: Endpoint, settings: Settings) -> dict[str, str]:
    env = build_subprocess_env()
    for k, v in (settings.gbench_env or {}).items():
        ks = str(k or "").strip()
        vs = str(v or "").strip()
        if ks and vs:
            env[ks] = vs
    if ep.api_key_env and os.environ.get(ep.api_key_env):
        key_val = os.environ[ep.api_key_env]
        env.setdefault("OPENAI_API_KEY", key_val)
        env.setdefault("VLLM_API_KEY", key_val)
    return env


def run_probe(spec: RunSpec, settings: Settings, flag: str = "--dry-run", timeout_s: int = 60) -> dict:
    """Run `python -m gbench.cli ... --dry-run` or `--preflight` synchronously and return redacted output."""
    plugin_dirs = [str(Path(p).expanduser().resolve()) for p in (settings.plugin_dirs or []) if str(p).strip()]
    argv_full = gbench_args(spec, str(settings.results_path / "_probe"), plugin_dirs=plugin_dirs)
    cli_argv = list(argv_full[1:])
    if flag not in cli_argv:
        cli_argv.append(flag)
    cmd = [sys.executable, "-m", "gbench.cli", *cli_argv]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=_build_env(spec.endpoint, settings),
            check=False,
        )
        out = redact_log_line((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else ""))
        return {"ok": proc.returncode == 0, "exit_code": proc.returncode, "argv": cli_argv, "output": out.strip()}
    except subprocess.TimeoutExpired:
        return {"ok": False, "exit_code": -1, "argv": cli_argv, "output": f"Timed out after {timeout_s}s"}
    except OSError as exc:
        return {"ok": False, "exit_code": 2, "argv": cli_argv, "output": str(exc)}


def merge_shards(run_dirs: list[Path], out_dir: Path, *, dry_run: bool = False) -> dict:
    """Merge sharded gbench eval runs directly using `gbench.merge.merge_runs`."""
    dirs = [Path(d).expanduser().resolve() for d in run_dirs]
    target = Path(out_dir).expanduser().resolve()
    res = gbench_merge_runs(dirs, target, dry_run=dry_run)
    return {"ok": True, "out_dir": str(target), "dry_run": dry_run, "result": res}


def estimate_duration_seconds(spec: RunSpec, runs: list) -> tuple[float | None, str]:
    """Estimate approximate wall-clock duration using measured decode tok/s from prior gbench runs."""
    tok_s: float | None = None
    src = ""
    ep = spec.endpoint
    for r in runs:
        if r.status not in ("ok", "unknown"):
            continue
        same_ep = (r.model == ep.name) or (r.base_model.lower() == ep.base_model.lower() and r.quant == ep.effective_quant)
        if not same_ep:
            continue
        for s in r.scores:
            if s.kind == "perf" and ("tok/s" in (s.unit or "").lower() or "decode" in s.name.lower()) and s.value and s.value > 0:
                tok_s = float(s.value)
                src = f"{tok_s:.0f} tok/s"
                break
        if tok_s:
            break
    if not tok_s:
        return None, ""
    if spec.tier == "preflight":
        return 6.0, "preflight (no model calls)"
    if spec.tier == "perf":
        n_req = 12 if spec.perf_mode == "personal" else 30
        return round(n_req * (512 / tok_s) + 10.0, 1), src
    if spec.tier == "golden":
        n_tasks = len(spec.golden_tasks) if spec.golden_tasks else 16
        avg_tok = 450 if spec.thinking else 240
        return round((n_tasks * avg_tok / tok_s) + 10.0, 1), src
    if spec.tier == "evals":
        n_suites = max(1, len(spec.evals or ["gsm8k"]))
        n_per = spec.eval_limit if spec.eval_limit > 0 else 100
        avg_tok = min(spec.max_output_tokens, 900 if spec.thinking else 380)
        eff = max(1.0, max(1, spec.concurrency) * 0.75)
        return round((n_suites * n_per * avg_tok) / (tok_s * eff) + 12.0 * n_suites, 1), src
    return None, ""


# ------------------------------------------------------------------------------------------------
# Live state of the run in progress (one at a time)
# ------------------------------------------------------------------------------------------------
@dataclass
class Live:
    run_id: str = ""
    spec: RunSpec | None = None
    lines: list = field(default_factory=list)
    dropped: int = 0
    phase: str = "idle"            # idle | server | running | collecting | done | failed | cancelled
    started: float = 0.0
    finished: float = 0.0
    rc: int | None = None
    progress: tuple = (0, 0)       # (done, total) from gbench's ProgressTracker
    current: str = ""              # phase / suite from gbench's ProgressTracker
    result_dir: str = ""
    error: str = ""
    proc: subprocess.Popen | None = None
    cancel: bool = False
    _thread: threading.Thread | None = None

    @property
    def active(self) -> bool:
        return self.phase in ("server", "running", "collecting")

    def add(self, line: str) -> None:
        with _LOCK:
            self.lines.append(line)
            if len(self.lines) > 4000:
                cut = len(self.lines) - 3000
                self.lines = self.lines[cut:]
                self.dropped += cut


_LOCK = threading.Lock()
_LIVE = Live()
_BATCH: dict = {"label": "", "total": 0, "index": 0, "done_ids": [], "cancel": False}

_TQDM_RE = re.compile(r"Eval \[([A-Z0-9_]+)\]:\s*\d+%\|[^|\r\n]*\|\s*(\d+)/(\d+)")
_SUITE_RE = re.compile(r"Running eval:\s+(\S+)")


def _lock_path() -> Path:
    return config_dir() / "run.lock"


def _acquire_lock(run_id: str) -> str | None:
    p = _lock_path()
    try:
        fd = os.open(str(p), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "run_id": run_id, "started": time.time()}, f)
        return None
    except FileExistsError:
        try:
            info = json.loads(p.read_text(encoding="utf-8"))
            pid = int(info.get("pid", 0))
            os.kill(pid, 0)
            return f"another gbench-tui run is active (pid {pid}, {info.get('run_id', '?')})"
        except (OSError, ValueError, TypeError):
            p.unlink(missing_ok=True)
            return _acquire_lock(run_id)


def _release_lock() -> None:
    try:
        info = json.loads(_lock_path().read_text(encoding="utf-8"))
        if info.get("pid") == os.getpid():
            _lock_path().unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def snapshot() -> dict:
    with _LOCK:
        return {
            "run_id": _LIVE.run_id,
            "spec": _LIVE.spec,
            "lines": list(_LIVE.lines),
            "dropped": _LIVE.dropped,
            "phase": _LIVE.phase,
            "active": _LIVE.active,
            "started": _LIVE.started,
            "finished": _LIVE.finished,
            "rc": _LIVE.rc,
            "progress": _LIVE.progress,
            "current": _LIVE.current,
            "sandbox": "",
            "result_dir": _LIVE.result_dir,
            "error": _LIVE.error,
            "batch": {
                "label": _BATCH["label"],
                "total": _BATCH["total"],
                "index": _BATCH["index"],
                "done_ids": list(_BATCH["done_ids"]),
            },
        }


def _kill_proc(proc: subprocess.Popen | None) -> None:
    if not proc or proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.terminate()
        except OSError:
            return
    for _ in range(30):
        if proc.poll() is not None:
            return
        time.sleep(0.05)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass


def cancel() -> bool:
    with _LOCK:
        if not _LIVE.active:
            return False
        _LIVE.cancel = True
        _BATCH["cancel"] = True
        proc = _LIVE.proc
    _LIVE.add("cancelling gbench run…")
    _kill_proc(proc)
    return True


def wait(timeout: float | None = None) -> None:
    """Wait for the active background run thread to finish."""
    with _LOCK:
        t = _LIVE._thread
    if t is not None and t.is_alive():
        t.join(timeout=timeout)


def _run_one(spec: RunSpec, settings: Settings, on_line=None, notify_done: bool = True) -> Path | None:
    """Execute one RunSpec directly via `python -m gbench.cli`."""
    run_id = spec.run_id()
    out_dir = settings.results_path / run_id
    out_dir.mkdir(parents=True, exist_ok=True)

    with _LOCK:
        _LIVE.run_id = run_id
        _LIVE.spec = spec
        _LIVE.lines = []
        _LIVE.dropped = 0
        _LIVE.phase = "server" if spec.endpoint.gguf else "running"
        _LIVE.started = time.time()
        _LIVE.finished = 0.0
        _LIVE.rc = None
        _LIVE.progress = (0, 0)
        _LIVE.current = ""
        _LIVE.result_dir = str(out_dir)
        _LIVE.error = ""
        _LIVE.proc = None
        _LIVE.cancel = False

    def say(msg: str) -> None:
        clean = redact_log_line(msg)
        _LIVE.add(clean)
        if on_line:
            on_line(clean)

    ep = spec.endpoint
    if ep.gguf:
        say(f"starting llama-server for {ep.name}" + (f" + LoRA {Path(ep.lora).name}" if ep.lora else "") + "…")
        err = servers.start_server(ep, settings.min_free_gb, on_line=say)
        if err:
            with _LOCK:
                _LIVE.phase = "failed"
                _LIVE.error = err
                _LIVE.finished = time.time()
            say(f"✗ {err}")
            return None

    # Verify endpoint before running (unless dry-run or preflight)
    if not spec.dry_run and spec.tier != "preflight":
        pr = servers.probe(ep, timeout=5.0)
        if not pr["ok"]:
            err = f"endpoint unreachable ({ep.base_url}): {pr['error']}"
            with _LOCK:
                _LIVE.phase = "failed"
                _LIVE.error = err
                _LIVE.finished = time.time()
            say(f"✗ {err}")
            return None

    plugin_dirs = [str(Path(p).expanduser().resolve()) for p in (settings.plugin_dirs or []) if str(p).strip()]
    argv_full = gbench_args(spec, str(out_dir), plugin_dirs=plugin_dirs)
    cli_argv = argv_full[1:]  # strip leading "gbench"
    cmd = [sys.executable, "-m", "gbench.cli", *cli_argv]

    env = _build_env(ep, settings)

    job_spec = spec.to_job_spec()
    tracker = ProgressTracker(job_spec, results_dir=out_dir) if job_spec is not None else None

    with _LOCK:
        _LIVE.phase = "running"

    say("$ " + " ".join(argv_full))
    t0 = time.time()
    rc = -1
    log_path = out_dir / "gbtui.log"

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
            start_new_session=True,
        )
        with _LOCK:
            _LIVE.proc = proc
        assert proc.stdout is not None
        with log_path.open("w", encoding="utf-8") as logf:
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                clean = redact_log_line(line)
                logf.write(clean + "\n")
                say(clean)
                if tracker is not None:
                    tracker.feed_line(clean)
                    snap = tracker.snapshot()
                    with _LOCK:
                        if snap.total and snap.total > 0:
                            _LIVE.progress = (snap.completed, snap.total)
                        if snap.phase:
                            _LIVE.current = snap.phase
                # Also extract per-sample tqdm progress if present
                m_bar = _TQDM_RE.search(clean)
                if m_bar:
                    with _LOCK:
                        _LIVE.current = m_bar.group(1).lower()
                        _LIVE.progress = (int(m_bar.group(2)), int(m_bar.group(3)))
                else:
                    m_s = _SUITE_RE.search(clean)
                    if m_s:
                        with _LOCK:
                            _LIVE.current = m_s.group(1).lower()
        rc = proc.wait()
        if rc == 0 and tracker is not None:
            tracker.mark_completed()
            snap = tracker.snapshot()
            with _LOCK:
                if snap.total and snap.total > 0:
                    _LIVE.progress = (snap.completed, snap.total)
    except Exception as exc:  # noqa: BLE001
        say(f"✗ {exc}")
        with _LOCK:
            _LIVE.error = str(exc)
        rc = 2
    finally:
        with _LOCK:
            _LIVE.proc = None
        if spec.stop_server_after and ep.gguf:
            servers.stop_server(ep)

    elapsed = round(time.time() - t0, 2)
    cancelled = _LIVE.cancel
    if cancelled:
        status = "cancelled"
    elif rc == 0:
        status = "ok"
    elif rc == 1 and spec.tier == "golden":
        # gbench exit code 1 = model verdict failed (Golden Set failing cases), still a valid result!
        status = "ok"
    else:
        status = "failed"

    # Write minimal UI metadata without touching any of gbench's files
    meta = {
        "run_id": run_id,
        "status": status,
        "exit_code": rc,
        "started": t0,
        "finished": time.time(),
        "elapsed_s": elapsed,
        "cmd": argv_full,
        "spec": asdict(spec),
    }
    try:
        (out_dir / "gbtui.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    except OSError:
        pass

    with _LOCK:
        _LIVE.rc = rc
        _LIVE.phase = "done" if status == "ok" else status
        _LIVE.finished = time.time()
        if status == "failed" and not _LIVE.error:
            _LIVE.error = f"gbench exited with code {rc}"

    if notify_done and settings.notify_on_finish:
        notify.send(
            f"gbench {spec.tier} {status}",
            f"{ep.name} ({elapsed:.0f}s · exit {rc})",
        )
    return out_dir if status == "ok" else None


def start(spec: RunSpec, settings: Settings, on_line=None) -> str | None:
    """Start a single gbench run in a background thread. Returns None on start, else error message."""
    with _LOCK:
        if _LIVE.active:
            return f"a run is already in progress ({_LIVE.run_id})"
    err = _acquire_lock(spec.run_id())
    if err:
        return err

    def worker() -> None:
        try:
            with _LOCK:
                _BATCH.update({"label": "", "total": 1, "index": 1, "done_ids": [], "cancel": False})
            out = _run_one(spec, settings, on_line=on_line, notify_done=True)
            if out:
                with _LOCK:
                    _BATCH["done_ids"].append(out.name)
        finally:
            _release_lock()

    t = threading.Thread(target=worker, daemon=True)
    with _LOCK:
        _LIVE._thread = t
    t.start()
    return None


def start_batch(specs: list[RunSpec], settings: Settings, label: str = "Arena", on_line=None) -> str | None:
    """Run an ordered batch of RunSpecs (preset / Arena) sequentially."""
    if not specs:
        return "nothing to run"
    with _LOCK:
        if _LIVE.active:
            return f"a run is already in progress ({_LIVE.run_id})"
    err = _acquire_lock(specs[0].run_id())
    if err:
        return err

    def worker() -> None:
        try:
            with _LOCK:
                _BATCH.update({"label": label, "total": len(specs), "index": 0, "done_ids": [], "cancel": False})
            for idx, sp in enumerate(specs, start=1):
                if _BATCH["cancel"]:
                    break
                with _LOCK:
                    _BATCH["index"] = idx
                out = _run_one(sp, settings, on_line=on_line, notify_done=(idx == len(specs)))
                if out:
                    with _LOCK:
                        _BATCH["done_ids"].append(out.name)
        finally:
            _release_lock()

    t = threading.Thread(target=worker, daemon=True)
    with _LOCK:
        _LIVE._thread = t
    t.start()
    return None


def run_sync(spec: RunSpec, settings: Settings, on_line=print) -> int:
    """Run one spec synchronously (used by CLI)."""
    err = _acquire_lock(spec.run_id())
    if err:
        on_line(f"✗ {err}")
        return 2
    try:
        _run_one(spec, settings, on_line=on_line, notify_done=True)
        return int(_LIVE.rc if _LIVE.rc is not None else 2)
    finally:
        _release_lock()
