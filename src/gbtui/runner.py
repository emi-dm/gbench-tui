"""Direct `gbench` runner: executes `python -m gbench.cli` natively on the host.

Uses `gbench`'s own CLI, `build_subprocess_env`, `ProgressTracker`, `redact_log_line`,
and `normalize_endpoint`. For local GGUF endpoints, starts `llama-server` on demand and passes
native `--tags quant:<q>` to `gbench`.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from gbench.core.config import normalize_endpoint
from gbench.merge import merge_runs as gbench_merge_runs
from gbench.web.cli_contract import build_subprocess_env
from gbench.web.progress import ProgressTracker
from gbench.web.schemas import JobSpec
from gbench.web.security import redact_log_line

from . import docker_runtime, jobs, notify, results as R, servers
from .config import Endpoint, Settings, config_dir, detect_quant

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


def _run_tags(ep: Endpoint) -> list[str]:
    """Return gbench-valid `--tags key:value` entries describing the quant/backend."""
    tags: list[str] = []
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
    resume_run_id: str = ""          # reuse an existing run_id directory with --skip-existing
    runtime: str = "auto"            # auto | docker | host (auto uses Linux Docker on macOS for bwrap/prctl suites, native on Linux/sbx)

    def run_id(self) -> str:
        if self.resume_run_id.strip():
            return re.sub(r"[^A-Za-z0-9_.-]+", "-", self.resume_run_id.strip())[:80]
        ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        tag = self.endpoint.name
        q = self.endpoint.effective_quant
        if q and q.lower() not in tag.lower().replace("-", "_"):
            tag = f"{tag}-{q}"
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
        tok = effective_tokenizer(ep) or None
        kw: dict = {
            "mode": mode,
            "models": models,
            "remote_endpoint": normalize_endpoint(ep.base_url) or ep.base_url,
            "tokenizer": tok,
            "served_model_id": ep.served_model_id or None,
            "tags": _run_tags(ep),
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


def run_spec_from_job_spec(
    spec: JobSpec,
    settings: Settings,
    *,
    api_key_env: str = "",
    dry_run: bool = False,
    resume_run_id: str = "",
    runtime: str = "",
) -> RunSpec:
    """Convert an upstream `gbench.web.schemas.JobSpec` into a `gbtui.runner.RunSpec`."""
    model_id = (spec.models[0] if spec.models else "") or (spec.served_model_id or "default")
    base_url = str(spec.remote_endpoint or "").strip() or "http://127.0.0.1:8000/v1"
    # Match a saved endpoint if available (e.g. to inherit api_key_env/gguf/ctx)
    matched = next(
        (
            e for e in settings.endpoints
            if e.base_url.rstrip("/") == base_url.rstrip("/") and (e.model == model_id or e.served_model_id == model_id)
        ),
        None,
    )
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", model_id.lower()).strip(".-")[:40] or "spec-ep"
    ep = Endpoint(
        name=matched.name if matched else slug,
        base_url=base_url,
        model=model_id,
        served_model_id=spec.served_model_id or model_id,
        tokenizer=str(spec.tokenizer or (matched.tokenizer if matched else "") or "").strip(),
        tokenizer_trust_remote_code=bool(
            getattr(spec, "tokenizer_trust_remote_code", False)
            or (matched.tokenizer_trust_remote_code if matched else False)
        ),
        api_key_env=api_key_env or (matched.api_key_env if matched else ""),
        quant=detect_quant(model_id) or (matched.quant if matched else ""),
        ctx=int(spec.max_model_len or (matched.ctx if matched else 16384)),
        gguf=matched.gguf if matched else "",
        est_mem_gb=matched.est_mem_gb if matched else None,
    )
    if spec.preflight:
        tier = "preflight"
    elif spec.mode == "golden" or spec.golden_only:
        tier = "golden"
    elif spec.mode == "performance":
        tier = "perf"
    elif spec.mode == "quality" or spec.quality_only:
        tier = "quality"
    else:
        tier = "evals"
    return RunSpec(
        endpoint=ep,
        tier=tier,
        evals=list(spec.evals or ([] if tier != "evals" else ["gsm8k"])),
        golden_tasks=list(spec.golden_tasks or []),
        scenarios=list(spec.scenarios or []),
        eval_limit=int(spec.eval_limit) if spec.eval_limit is not None else 0,
        max_output_tokens=int(spec.max_output_tokens or settings.run.max_output_tokens),
        thinking=bool(spec.eval_thinking),
        temperature="" if spec.temperature is None else str(spec.temperature),
        concurrency=int(spec.eval_concurrency or settings.run.concurrency),
        suite_timeout=int(spec.suite_timeout or settings.run.suite_timeout),
        perf_mode="personal" if spec.personal else "quick",
        shard=str(spec.shard or ""),
        skip_existing=bool(spec.skip_existing or bool(resume_run_id)),
        dry_run=bool(dry_run),
        resume_run_id=resume_run_id.strip(),
        runtime=docker_runtime.normalize_runtime(runtime or settings.run.runtime),
    )


_HF_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_NON_HF_PREFIXES = ("ai/", "http://", "https://", "docker.io/", "hf.co/", "huggingface.co/", "registry.", "localhost:")
_GATED_HF_PREFIXES = ("google/gemma-", "meta-llama/")


def _hf_hub_cache_dir() -> Path:
    return Path(os.environ.get("HF_HUB_CACHE") or (Path.home() / ".cache" / "huggingface" / "hub"))


def is_tokenizer_cached_locally(repo_id: str) -> bool:
    """Return True if a Hugging Face repo ID already has tokenizer files cached locally."""
    s = str(repo_id or "").strip()
    if not is_valid_hf_repo_id(s):
        return False
    org, name = s.split("/", 1)
    snaps = _hf_hub_cache_dir() / f"models--{org}--{name}" / "snapshots"
    if not snaps.is_dir():
        return False
    try:
        return any(
            any((sn / fn).is_file() for fn in ("tokenizer_config.json", "tokenizer.json", "tokenizer.model"))
            for sn in snaps.iterdir()
            if sn.is_dir()
        )
    except OSError:
        return False


def is_gated_hf_repo(repo_id: str) -> bool:
    """Return True for well-known gated Hugging Face model families (e.g. Gemma, Llama)."""
    low = str(repo_id or "").strip().lower()
    return any(low.startswith(pref) for pref in _GATED_HF_PREFIXES)


def has_hf_token(settings: Settings | None = None) -> bool:
    """Return True if an HF auth token is configured in env, `gbench_env`, or `~/.cache/huggingface/token`."""
    for key in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
        if str(os.environ.get(key) or "").strip():
            return True
        if settings is not None and str((settings.gbench_env or {}).get(key) or "").strip():
            return True
    tok_file = Path(os.environ.get("HF_HOME") or (Path.home() / ".cache" / "huggingface")) / "token"
    try:
        return tok_file.is_file() and bool(tok_file.read_text(encoding="utf-8").strip())
    except OSError:
        return False


def gated_tokenizer_warning(ep: Endpoint, settings: Settings | None = None) -> str:
    """Return a non-blocking warning when `ep` uses a gated HF tokenizer without local cache or HF_TOKEN."""
    tok = effective_tokenizer(ep)
    if not tok or is_local_tokenizer_path(tok):
        return ""
    if not is_gated_hf_repo(tok):
        return ""
    if is_tokenizer_cached_locally(tok) or has_hf_token(settings):
        return ""
    return (
        f"tokenizer `{tok}` is a gated Hugging Face repo and is not cached locally; "
        f"set `HF_TOKEN` (e.g. `gbt env set HF_TOKEN <token>` or `hf auth login`) to avoid 401/403 errors"
    )


def validate_tokenizer_path(tok: str) -> str:
    """Return an error message if `tok` looks like a local filesystem path that lacks tokenizer files."""
    s = str(tok or "").strip()
    if not s:
        return ""
    looks_like_path = s.startswith(("/", "./", "../", "~/")) or s == "~" or "\\" in s
    if not looks_like_path:
        return ""
    if is_local_tokenizer_path(s):
        return ""
    p = Path(s).expanduser()
    if not p.exists():
        return f"local tokenizer path does not exist: {s}"
    return f"local path `{s}` does not contain tokenizer_config.json, tokenizer.json, or tokenizer.model"


def is_valid_hf_repo_id(ident: str) -> bool:
    """Return True only when `ident` looks like a clean Hugging Face repo ID (`org/model`), not a registry/GGUF tag."""
    s = str(ident or "").strip()
    if not s or ":" in s or s.lower().startswith(_NON_HF_PREFIXES):
        return False
    if not _HF_REPO_RE.match(s):
        return False
    repo = s.split("/", 1)[1].lower()
    if repo.endswith("-gguf") or repo.endswith("_gguf"):
        return False
    return True


def is_local_tokenizer_path(ident: str) -> bool:
    """Return True if `ident` is an existing local directory or file containing a tokenizer."""
    s = str(ident or "").strip()
    if not s:
        return False
    try:
        p = Path(s).expanduser()
        if p.is_dir():
            return any((p / fn).is_file() for fn in ("tokenizer_config.json", "tokenizer.json", "tokenizer.model"))
        return p.is_file() and p.name in ("tokenizer_config.json", "tokenizer.json", "tokenizer.model")
    except OSError:
        return False


def suggest_local_tokenizer(model_id: str) -> str:
    """Best-effort hint: find a matching tokenizer repo already cached in `~/.cache/huggingface/hub/`."""
    raw = str(model_id or "").strip().lower()
    if not raw:
        return ""
    norm = re.sub(r"^(?:hf\.co/|huggingface\.co/|docker\.io/[^/]+/)", "", raw)
    norm = norm.split("@", 1)[0]
    norm = re.sub(r"[-_:](?:nvfp4|mxfp[48]|fp[48]|bf16|fp16|f16|q[0-9][_a-z0-9]*|gguf|mlx|latest|instruct|it)$", "", norm)
    tokens = [t for t in re.split(r"[^a-z0-9.]+", norm) if len(t) >= 2]
    if not tokens:
        return ""
    hub = _hf_hub_cache_dir()
    if not hub.is_dir():
        return ""
    best: tuple[int, str] = (0, "")
    try:
        for d in sorted(hub.iterdir()):
            if not d.is_dir() or not d.name.startswith("models--"):
                continue
            parts = d.name[len("models--"):].split("--", 1)
            if len(parts) != 2:
                continue
            repo_id = f"{parts[0]}/{parts[1]}"
            if not is_valid_hf_repo_id(repo_id):
                continue
            snaps = d / "snapshots"
            if not snaps.is_dir():
                continue
            has_tok = any(
                any((sn / fn).is_file() for fn in ("tokenizer_config.json", "tokenizer.json", "tokenizer.model"))
                for sn in snaps.iterdir()
                if sn.is_dir()
            )
            if not has_tok:
                continue
            low_repo = repo_id.lower()
            score = sum(1 for t in tokens if t in low_repo)
            if score == len(tokens) and score > best[0]:
                best = (score, repo_id)
    except OSError:
        return ""
    return best[1]


def effective_tokenizer(ep: Endpoint) -> str:
    """Return the Hugging Face repo ID or local tokenizer path to pass as `gbench --tokenizer`."""
    tok = str(ep.tokenizer or "").strip()
    if tok:
        return tok
    mod = str(ep.model or "").strip()
    if is_local_tokenizer_path(mod) or is_valid_hf_repo_id(mod):
        return mod
    return ""


def gbench_args(spec: RunSpec, results_dir: str, plugin_dirs: list[str] | None = None) -> list[str]:
    """Build the exact `gbench` CLI command line for `spec`."""
    ep = spec.endpoint
    url = normalize_endpoint(ep.base_url) or ep.base_url.strip()
    a = ["gbench", "--remote-endpoint", url, "--results-dir", results_dir]
    if ep.model:
        a += ["--models", ep.model]
    if ep.served_model_id:
        a += ["--served-model-id", ep.served_model_id]
    tok = effective_tokenizer(ep)
    if tok:
        a += ["--tokenizer", tok]
    if getattr(ep, "tokenizer_trust_remote_code", False):
        a += ["--tokenizer-trust-remote-code"]
    tags = _run_tags(ep)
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


def command_preview(
    spec: RunSpec,
    results_dir: str = "<results>/<run_id>",
    plugin_dirs: list[str] | None = None,
    settings: Settings | None = None,
) -> str:
    argv = gbench_args(spec, results_dir, plugin_dirs=plugin_dirs)
    use_docker, _ = docker_runtime.resolve_runtime(spec.runtime, spec.tier, spec.evals, settings)
    if use_docker:
        img = docker_runtime.effective_image(settings)
        rewritten = docker_runtime._rewrite_cli_argv_for_container(argv[1:])
        return f"docker run --rm --init {img} " + " ".join(rewritten)
    return " ".join(argv)


def specs_for_preset(
    ep: Endpoint,
    preset_name: str,
    settings: Settings,
    stop_after: bool = False,
    *,
    dry_run: bool = False,
    eval_limit: int | None = None,
    max_output_tokens: int | None = None,
    thinking: bool | None = None,
    temperature: str | None = None,
    runtime: str | None = None,
) -> list[RunSpec]:
    """Expand a preset name (e.g. 'smoke', 'core', 'quant-shootout') into an ordered list of RunSpecs."""
    preset = settings.all_presets().get(preset_name)
    if not preset:
        raise KeyError(f"unknown preset {preset_name!r}")
    d = settings.run
    out: list[RunSpec] = []
    steps = preset.get("steps") or []
    for i, st in enumerate(steps):
        tier = st.get("tier", "golden")
        step_limit = int(eval_limit) if eval_limit is not None else int(st.get("eval_limit", d.eval_limit))
        step_max_tok = int(max_output_tokens) if max_output_tokens is not None else int(st.get("max_output_tokens", d.max_output_tokens))
        step_thinking = bool(thinking) if thinking is not None else bool(st.get("thinking", d.thinking))
        step_temp = str(temperature) if (temperature is not None and str(temperature).strip()) else str(st.get("temperature", d.temperature))
        step_rt = docker_runtime.normalize_runtime(runtime if runtime is not None else st.get("runtime", d.runtime))
        out.append(RunSpec(
            endpoint=ep,
            tier=tier,
            evals=list(st.get("evals") or d.evals),
            golden_tasks=list(st.get("golden_tasks") or []),
            scenarios=list(st.get("scenarios") or d.scenarios),
            eval_limit=step_limit,
            max_output_tokens=step_max_tok,
            thinking=step_thinking,
            temperature=step_temp,
            concurrency=int(st.get("concurrency", d.concurrency)),
            suite_timeout=int(st.get("suite_timeout", d.suite_timeout)),
            perf_mode=str(st.get("perf_mode", d.perf_mode)),
            shard=str(st.get("shard", d.shard)),
            skip_existing=bool(st.get("skip_existing", d.skip_existing)),
            dry_run=bool(dry_run or st.get("dry_run", False)),
            stop_server_after=(stop_after and i == len(steps) - 1),
            runtime=step_rt,
        ))
    return out


def build_arena_specs(
    endpoints: list[Endpoint],
    preset_name: str,
    settings: Settings,
    stop_between: bool = True,
    *,
    dry_run: bool = False,
    eval_limit: int | None = None,
    max_output_tokens: int | None = None,
    thinking: bool | None = None,
    runtime: str | None = None,
) -> list[RunSpec]:
    """Build a sequential Arena batch across models or quantizations."""
    specs: list[RunSpec] = []
    for ep in endpoints:
        specs.extend(
            specs_for_preset(
                ep,
                preset_name,
                settings,
                stop_after=stop_between,
                dry_run=dry_run,
                eval_limit=eval_limit,
                max_output_tokens=max_output_tokens,
                thinking=thinking,
                runtime=runtime,
            )
        )
    return specs


build_sweep_specs = build_arena_specs



def _build_env(ep: Endpoint, settings: Settings) -> dict[str, str]:
    env = build_subprocess_env()
    env.setdefault("PYTHONUNBUFFERED", "1")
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


_PREFLIGHT_INFRA_RE = re.compile(r"\[INFRA REQUIRED\]\s+([A-Za-z0-9_.-]+)\s+cannot run[^:]*:\s*(.+)")
_PREFLIGHT_ROW_RE = re.compile(r"^\s*([a-z0-9][a-z0-9_-]{1,40})\s+(PASS|FAIL)\s*(.*)$")


def parse_preflight_output(text: str | list[str]) -> dict:
    """Extract untruncated per-suite PASS/FAIL results and remediation details from `gbench --preflight` output."""
    lines = text.splitlines() if isinstance(text, str) else list(text)
    full_reasons: dict[str, str] = {}
    checks_map: dict[str, dict] = {}
    i = 0
    while i < len(lines):
        ln = lines[i]
        m = _PREFLIGHT_INFRA_RE.search(ln)
        if m:
            suite = m.group(1).strip().lower()
            parts = [m.group(2).strip()]
            j = i + 1
            while j < len(lines):
                nxt = lines[j]
                if not nxt.strip() or re.match(r"^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\s+-", nxt):
                    break
                parts.append(nxt.strip())
                j += 1
            full_reasons[suite] = "\n".join(parts).strip()
            i = j
            continue
        rm = _PREFLIGHT_ROW_RE.match(ln)
        if rm:
            suite = rm.group(1).strip().lower()
            st = rm.group(2).strip().upper()
            tail = rm.group(3).strip()
            reason = full_reasons.get(suite) or tail
            checks_map[suite] = {"suite": suite, "status": st, "reason": reason}
        i += 1
    for suite, reason in full_reasons.items():
        if suite not in checks_map:
            checks_map[suite] = {"suite": suite, "status": "FAIL", "reason": reason}
        elif not checks_map[suite].get("reason") or len(reason) > len(checks_map[suite]["reason"]):
            checks_map[suite]["reason"] = reason
    checks = list(checks_map.values())
    passed = [c["suite"] for c in checks if c["status"] == "PASS"]
    failed = [c["suite"] for c in checks if c["status"] == "FAIL"]
    return {
        "passed_count": len(passed),
        "failed_count": len(failed),
        "passed": passed,
        "failed": failed,
        "checks": checks,
    }


def run_probe(spec: RunSpec, settings: Settings, flag: str = "--dry-run", timeout_s: int = 60) -> dict:
    """Run `python -m gbench.cli ... --dry-run` or `--preflight` synchronously (on host or inside Docker)."""
    plugin_dirs = [str(Path(p).expanduser().resolve()) for p in (settings.plugin_dirs or []) if str(p).strip()]
    use_docker, _ = docker_runtime.resolve_runtime(spec.runtime, spec.tier, spec.evals, settings)
    env = _build_env(spec.endpoint, settings)
    with tempfile.TemporaryDirectory(prefix="gbtui-probe-") as tmp_dir:
        argv_full = gbench_args(spec, tmp_dir, plugin_dirs=plugin_dirs)
        cli_argv = list(argv_full[1:])
        if flag not in cli_argv:
            cli_argv.append(flag)
        if use_docker:
            st = docker_runtime.runtime_status(settings)
            if not st["ready"]:
                msg = (
                    f"Docker daemon is not running: {st['error']}"
                    if not st["running"]
                    else f"Docker image `{st['image']}` is not built yet. Run `gbt docker build` first."
                )
                return {"ok": False, "exit_code": 2, "argv": cli_argv, "output": msg, "runtime": "docker"}
            eff_tok = effective_tokenizer(spec.endpoint)
            cmd, _cname = docker_runtime.build_docker_run_cmd(
                cli_argv,
                out_dir=Path(tmp_dir),
                settings=settings,
                env=env,
                run_id=f"probe-{spec.tier}",
                api_key_env=spec.endpoint.api_key_env,
                local_tokenizer=eff_tok if is_local_tokenizer_path(eff_tok) else "",
                plugin_dirs=plugin_dirs,
            )
        else:
            cmd = [sys.executable, "-m", "gbench.cli", *cli_argv]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                env=env,
                check=False,
            )
            out = redact_log_line((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else ""))
            res = {
                "ok": proc.returncode == 0,
                "exit_code": proc.returncode,
                "argv": cli_argv,
                "runtime": "docker" if use_docker else "host",
                "output": out.strip(),
            }
            if flag == "--preflight" or spec.tier == "preflight":
                res["preflight"] = parse_preflight_output(out)
            return res
        except subprocess.TimeoutExpired:
            return {"ok": False, "exit_code": -1, "argv": cli_argv, "runtime": "docker" if use_docker else "host", "output": f"Timed out after {timeout_s}s"}
        except OSError as exc:
            return {"ok": False, "exit_code": 2, "argv": cli_argv, "runtime": "docker" if use_docker else "host", "output": str(exc)}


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
    container_name: str = ""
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


def active_lock_info() -> dict | None:
    """Return active run lock info `{'pid', 'run_id', 'started'}` if another run is currently live, else None."""
    p = _lock_path()
    if not p.is_file():
        return None
    try:
        info = json.loads(p.read_text(encoding="utf-8"))
        pid = int(info.get("pid", 0))
        if pid > 0:
            os.kill(pid, 0)
            return info
    except (OSError, ValueError, TypeError):
        p.unlink(missing_ok=True)
    return None


def _acquire_lock(run_id: str) -> str | None:
    p = _lock_path()
    try:
        fd = os.open(str(p), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "run_id": run_id, "started": time.time()}, f)
        return None
    except FileExistsError:
        info = active_lock_info()
        if info is not None:
            return f"another gbench-tui run is active (pid {info.get('pid')}, {info.get('run_id', '?')})"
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
        sp = _LIVE.spec
        return {
            "run_id": _LIVE.run_id,
            "spec": sp,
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
            "origin": "tui",
            "external": False,
            "pid": os.getpid(),
            "job_id": "",
            "endpoint_name": sp.endpoint.name if sp else "",
            "endpoint_url": sp.endpoint.base_url if sp else "",
            "tier": sp.tier if sp else "",
            "batch": {
                "label": _BATCH["label"],
                "total": _BATCH["total"],
                "index": _BATCH["index"],
                "done_ids": list(_BATCH["done_ids"]),
            },
        }


def effective_snapshot() -> dict:
    """Return local live snapshot, or auto-attach to an active external CLI/MCP run (Mission Control mode)."""
    local = snapshot()
    if local["active"]:
        return local
    ext_runs = jobs.list_active_runs(prune_stale=True, exclude_pid=os.getpid())
    if not ext_runs:
        return local
    ext = ext_runs[0]
    prog = ext.get("progress") or [0, 0]
    prog_t = (int(prog[0]), int(prog[1])) if isinstance(prog, (list, tuple)) and len(prog) >= 2 else (0, 0)
    batch_raw = ext.get("batch") or {}
    return {
        "run_id": str(ext.get("run_id") or ""),
        "spec": None,
        "lines": list(ext.get("recent_lines") or []),
        "dropped": int(ext.get("dropped") or 0),
        "phase": str(ext.get("phase") or "running"),
        "active": str(ext.get("phase") or "running") in ("server", "running", "collecting"),
        "started": float(ext.get("started") or ext.get("updated_at") or time.time()),
        "finished": float(ext.get("finished") or 0.0),
        "rc": ext.get("rc"),
        "progress": prog_t,
        "current": str(ext.get("current") or ""),
        "sandbox": "",
        "result_dir": str(ext.get("result_dir") or ""),
        "error": str(ext.get("error") or ""),
        "origin": str(ext.get("origin") or "cli"),
        "external": True,
        "pid": int(ext.get("pid") or 0),
        "job_id": str(ext.get("job_id") or ""),
        "endpoint_name": str(ext.get("endpoint_name") or ""),
        "endpoint_url": str(ext.get("endpoint_url") or ""),
        "tier": str(ext.get("tier") or ""),
        "batch": {
            "label": str(batch_raw.get("label") or ""),
            "total": int(batch_raw.get("total") or 0),
            "index": int(batch_raw.get("index") or 0),
            "done_ids": list(batch_raw.get("done_ids") or []),
        },
    }


def cancel_active() -> bool:
    """Cancel the active in-process run, or cancel an active external CLI/MCP run."""
    if cancel():
        return True
    ext_runs = jobs.list_active_runs(prune_stale=True, exclude_pid=os.getpid())
    if not ext_runs:
        return False
    ext = ext_runs[0]
    jid = str(ext.get("job_id") or "")
    if jid:
        res = jobs.cancel_job(jid)
        return bool(res.get("ok"))
    pid = int(ext.get("pid") or 0)
    ok = jobs.cancel_pid(pid) if pid else False
    if ext.get("run_id"):
        jobs.remove_active_run(str(ext["run_id"]))
    return ok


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
        cname = _LIVE.container_name
    _LIVE.add("cancelling gbench run…")
    if cname:
        docker_runtime.stop_container(cname)
    _kill_proc(proc)
    return True


def wait(timeout: float | None = None) -> None:
    """Wait for the active background run thread to finish."""
    with _LOCK:
        t = _LIVE._thread
    if t is not None and t.is_alive():
        t.join(timeout=timeout)


def _write_gbtui_meta(out_dir: Path, payload: dict) -> None:
    tmp = out_dir / f".gbtui.{os.getpid()}.tmp"
    try:
        tmp.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        tmp.replace(out_dir / "gbtui.json")
    except OSError:
        tmp.unlink(missing_ok=True)


def _run_one(
    spec: RunSpec,
    settings: Settings,
    on_line=None,
    notify_done: bool = True,
    *,
    origin: str | None = None,
    job_id: str | None = None,
    events_stream=None,
    on_complete: str = "",
) -> Path | None:
    """Execute one RunSpec directly via `python -m gbench.cli`."""
    run_id = spec.run_id()
    ephemeral_dir: tempfile.TemporaryDirectory[str] | None = None
    if spec.dry_run:
        ephemeral_dir = tempfile.TemporaryDirectory(prefix="gbtui-dryrun-")
        out_dir = Path(ephemeral_dir.name)
    else:
        out_dir = settings.results_path / run_id
        out_dir.mkdir(parents=True, exist_ok=True)
    eff_origin = origin or os.environ.get("GBTUI_RUN_ORIGIN") or "tui"
    eff_job_id = job_id if job_id is not None else os.environ.get("GBTUI_JOB_ID", "")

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
        _LIVE.result_dir = "" if spec.dry_run else str(out_dir)
        _LIVE.error = ""
        _LIVE.proc = None
        _LIVE.cancel = False

    ep = spec.endpoint
    last_hb = 0.0

    def _publish_heartbeat(force: bool = False) -> None:
        nonlocal last_hb
        now = time.monotonic()
        if not force and (now - last_hb) < 0.35:
            return
        last_hb = now
        with _LOCK:
            child_pid = _LIVE.proc.pid if (_LIVE.proc is not None and _LIVE.proc.poll() is None) else None
            state = {
                "run_id": _LIVE.run_id,
                "job_id": eff_job_id,
                "origin": eff_origin,
                "pid": os.getpid(),
                "child_pid": child_pid,
                "phase": _LIVE.phase,
                "started": _LIVE.started,
                "finished": _LIVE.finished,
                "rc": _LIVE.rc,
                "progress": list(_LIVE.progress),
                "current": _LIVE.current,
                "result_dir": _LIVE.result_dir,
                "error": _LIVE.error,
                "dropped": _LIVE.dropped,
                "endpoint_name": ep.name,
                "endpoint_url": ep.base_url,
                "tier": spec.tier,
                "evals": list(spec.evals),
                "batch": {
                    "label": _BATCH["label"],
                    "total": _BATCH["total"],
                    "index": _BATCH["index"],
                    "done_ids": list(_BATCH["done_ids"]),
                },
                "recent_lines": list(_LIVE.lines[-120:]),
            }
        try:
            jobs.write_active_run(state)
        except OSError:
            pass

    def _emit(ev_type: str, payload: dict) -> None:
        jobs.emit_event(ev_type, payload, origin=eff_origin, job_id=eff_job_id, stream=events_stream)

    def say(msg: str) -> None:
        clean = redact_log_line(msg)
        _LIVE.add(clean)
        if on_line:
            on_line(clean)
        _publish_heartbeat(force=False)

    if eff_job_id:
        jobs.update_job(eff_job_id, active_run_id=run_id, status="running", append_run_id=run_id)
    _publish_heartbeat(force=True)
    _emit(
        "run_started",
        {
            "run_id": run_id,
            "endpoint": ep.name,
            "base_url": ep.base_url,
            "tier": spec.tier,
            "evals": list(spec.evals) if spec.tier in ("evals", "preflight") else [],
            "result_dir": str(out_dir),
            "dry_run": spec.dry_run,
        },
    )

    try:
        # gbench requires `--tokenizer <hf_repo_or_local_path>` with `--remote-endpoint`
        eff_tok = effective_tokenizer(ep)
        tok_path_err = validate_tokenizer_path(eff_tok) if eff_tok else ""
        if not eff_tok or tok_path_err:
            err = (
                tok_path_err
                if tok_path_err
                else (
                    f"endpoint '{ep.name}' has no --tokenizer set (required by gbench with --remote-endpoint). "
                    f"Pass --tokenizer <hf_repo_or_local_path> or save one via `gbt endpoint set {ep.name} --tokenizer <id>`."
                )
            )
            with _LOCK:
                _LIVE.phase = "failed"
                _LIVE.rc = 2
                _LIVE.error = err
                _LIVE.finished = time.time()
            say(f"✗ {err}")
            _emit("error", {"run_id": run_id, "stage": "config", "error": err})
            _emit("run_finished", {"run_id": run_id, "status": "failed", "exit_code": 2, "result_dir": str(out_dir), "error": err})
            return None

        if ep.gguf:
            say(f"starting llama-server for {ep.name}…")
            err = servers.start_server(ep, settings.min_free_gb, on_line=say)
            if err:
                with _LOCK:
                    _LIVE.phase = "failed"
                    _LIVE.error = err
                    _LIVE.finished = time.time()
                say(f"✗ {err}")
                _emit("error", {"run_id": run_id, "stage": "server", "error": err})
                _emit("run_finished", {"run_id": run_id, "status": "failed", "exit_code": 2, "result_dir": str(out_dir), "error": err})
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
                _emit("error", {"run_id": run_id, "stage": "probe", "error": err})
                _emit("run_finished", {"run_id": run_id, "status": "failed", "exit_code": 2, "result_dir": str(out_dir), "error": err})
                return None

        plugin_dirs = [str(Path(p).expanduser().resolve()) for p in (settings.plugin_dirs or []) if str(p).strip()]
        argv_full = gbench_args(spec, str(out_dir), plugin_dirs=plugin_dirs)
        cli_argv = argv_full[1:]  # strip leading "gbench"
        env = _build_env(ep, settings)

        use_docker, rt_reason = docker_runtime.resolve_runtime(spec.runtime, spec.tier, spec.evals, settings)
        container_name = ""
        docker_img = ""
        if use_docker:
            dst = docker_runtime.runtime_status(settings)
            if not dst["ready"]:
                err = (
                    f"Docker daemon is not running: {dst['error']}"
                    if not dst["running"]
                    else f"Docker image `{dst['image']}` is not built yet. Run `gbt docker build` first."
                )
                with _LOCK:
                    _LIVE.phase = "failed"
                    _LIVE.rc = 2
                    _LIVE.error = err
                    _LIVE.finished = time.time()
                say(f"✗ {err}")
                _emit("error", {"run_id": run_id, "stage": "docker", "error": err})
                _emit("run_finished", {"run_id": run_id, "status": "failed", "exit_code": 2, "result_dir": str(out_dir), "error": err})
                return None
            docker_img = dst["image"]
            cmd, container_name = docker_runtime.build_docker_run_cmd(
                cli_argv,
                out_dir=out_dir,
                settings=settings,
                env=env,
                run_id=run_id,
                api_key_env=ep.api_key_env,
                local_tokenizer=eff_tok if is_local_tokenizer_path(eff_tok) else "",
                plugin_dirs=plugin_dirs,
                image=docker_img,
            )
            say(f"[docker] {rt_reason} ({docker_img})")
        else:
            cmd = [sys.executable, "-m", "gbench.cli", *cli_argv]

        job_spec = spec.to_job_spec()
        tracker = ProgressTracker(job_spec, results_dir=out_dir) if job_spec is not None else None

        with _LOCK:
            _LIVE.phase = "running"
            _LIVE.container_name = container_name
        _publish_heartbeat(force=True)

        say("$ " + " ".join(cmd if use_docker else argv_full))
        t0 = time.time()
        rc = -1
        log_path = out_dir / "gbtui.log"
        last_suite = ""
        last_prog: tuple[int, int] = (0, 0)

        if not spec.dry_run:
            _write_gbtui_meta(
                out_dir,
                {
                    "run_id": run_id,
                    "status": "running",
                    "exit_code": None,
                    "origin": eff_origin,
                    "job_id": eff_job_id,
                    "runtime": "docker" if use_docker else "host",
                    "docker_image": docker_img,
                    "started": t0,
                    "finished": None,
                    "elapsed_s": 0.0,
                    "cmd": cmd if use_docker else argv_full,
                    "spec": asdict(spec),
                },
            )

        prev_sigterm = None
        installed_sigterm = False
        if threading.current_thread() is threading.main_thread():
            def _on_term(_signum, _frame) -> None:
                cancel()
            try:
                prev_sigterm = signal.signal(signal.SIGTERM, _on_term)
                installed_sigterm = True
            except (ValueError, OSError):
                installed_sigterm = False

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
            if eff_job_id:
                jobs.update_job(eff_job_id, child_pid=proc.pid)
            _publish_heartbeat(force=True)
            assert proc.stdout is not None
            with log_path.open("w", buffering=1, encoding="utf-8") as logf:
                for raw_line in proc.stdout:
                    line = raw_line.rstrip("\r\n")
                    clean = redact_log_line(line)
                    logf.write(clean + "\n")
                    logf.flush()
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
                    cur_suite = _LIVE.current
                    cur_prog = _LIVE.progress
                    if cur_suite and cur_suite != last_suite:
                        last_suite = cur_suite
                        _emit("suite_started", {"run_id": run_id, "suite": cur_suite})
                        _publish_heartbeat(force=True)
                    if cur_prog != last_prog and cur_prog[1] > 0:
                        last_prog = cur_prog
                        _emit(
                            "progress",
                            {
                                "run_id": run_id,
                                "suite": cur_suite,
                                "completed": cur_prog[0],
                                "total": cur_prog[1],
                            },
                        )
                        _publish_heartbeat(force=True)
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
            _emit("error", {"run_id": run_id, "stage": "exec", "error": str(exc)})
            rc = 2
        finally:
            if installed_sigterm:
                try:
                    signal.signal(signal.SIGTERM, prev_sigterm)
                except (ValueError, OSError):
                    pass
            with _LOCK:
                _LIVE.proc = None
                _LIVE.container_name = ""
            if eff_job_id:
                jobs.update_job(eff_job_id, child_pid=None)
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

        if not spec.dry_run:
            # Write minimal UI metadata without touching any of gbench's files
            meta = {
                "run_id": run_id,
                "status": status,
                "exit_code": rc,
                "origin": eff_origin,
                "job_id": eff_job_id,
                "runtime": "docker" if use_docker else "host",
                "docker_image": docker_img,
                "started": t0,
                "finished": time.time(),
                "elapsed_s": elapsed,
                "cmd": cmd if use_docker else argv_full,
                "spec": asdict(spec),
            }
            _write_gbtui_meta(out_dir, meta)

        with _LOCK:
            _LIVE.rc = rc
            _LIVE.phase = "done" if status == "ok" else status
            _LIVE.finished = time.time()
            if status == "failed" and not _LIVE.error:
                _LIVE.error = f"gbench exited with code {rc}"

        finish_payload = {
            "run_id": run_id,
            "status": status,
            "exit_code": rc,
            "elapsed_s": elapsed,
            "endpoint": ep.name,
            "tier": spec.tier,
            "result_dir": "" if spec.dry_run else str(out_dir),
            "dry_run": spec.dry_run,
            "error": _LIVE.error,
        }
        _emit("run_finished", finish_payload)
        if eff_job_id and not spec.dry_run:
            jobs.update_job(eff_job_id, append_result_dir=str(out_dir))

        hook_cmd = (on_complete or "").strip() or (getattr(settings, "on_complete_hook", "") or "").strip()
        if hook_cmd:
            jobs.run_on_complete_hook(hook_cmd, finish_payload)

        if notify_done and settings.notify_on_finish:
            notify.notify(
                f"gbench {spec.tier} {status}",
                f"{ep.name} ({elapsed:.0f}s · exit {rc})",
                bell=(events_stream is None and on_line is not None),
            )
        return (out_dir if (status == "ok" and not spec.dry_run) else None)
    finally:
        jobs.remove_active_run(run_id)
        if ephemeral_dir is not None:
            try:
                ephemeral_dir.cleanup()
            except OSError:
                pass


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


def run_sync_detailed(
    spec: RunSpec,
    settings: Settings,
    *,
    on_line=print,
    origin: str = "cli",
    job_id: str | None = None,
    events_stream=None,
    on_complete: str = "",
) -> dict:
    """Run one spec synchronously and return a structured result dict (used by CLI & background workers)."""
    eff_job_id = job_id if job_id is not None else os.environ.get("GBTUI_JOB_ID", "")
    err = _acquire_lock(spec.run_id())
    if err:
        if on_line:
            on_line(f"✗ {err}")
        if eff_job_id:
            jobs.update_job(eff_job_id, status="failed", exit_code=2, error=err, finished_at=time.time())
        return {"ok": False, "exit_code": 2, "status": "failed", "run_id": "", "result_dir": "", "error": err}
    try:
        with _LOCK:
            _BATCH.update({"label": "", "total": 1, "index": 1, "done_ids": [], "cancel": False})
        out = _run_one(
            spec,
            settings,
            on_line=on_line,
            notify_done=True,
            origin=origin,
            job_id=eff_job_id,
            events_stream=events_stream,
            on_complete=on_complete,
        )
        rc = int(_LIVE.rc if _LIVE.rc is not None else 2)
        status = "ok" if _LIVE.phase == "done" else _LIVE.phase
        prov = None
        headline = ""
        scores_compact: list[dict] = []
        if out is not None and not spec.dry_run:
            loaded_r = R.load_run(out)
            if loaded_r is not None:
                prov = R.run_provenance(loaded_r)
                headline = loaded_r.headline
                scores_compact = [
                    {"kind": sc.kind, "name": sc.name, "value": sc.value, "unit": sc.unit, "n": sc.n, "scaffold_id": sc.scaffold_id}
                    for sc in loaded_r.scores
                ]
        res = {
            "ok": status == "ok",
            "exit_code": rc,
            "status": status,
            "run_id": _LIVE.run_id,
            "result_dir": str(out) if out else _LIVE.result_dir,
            "headline": headline,
            "scores": scores_compact,
            "dry_run": spec.dry_run,
            "error": _LIVE.error,
            "provenance": prov,
        }
        if spec.tier == "preflight":
            res["preflight"] = parse_preflight_output(list(_LIVE.lines))
        if spec.dry_run:
            res["output"] = "\n".join(_LIVE.lines[-80:])
        if eff_job_id:
            jobs.update_job(
                eff_job_id,
                status=status,
                exit_code=rc,
                error=_LIVE.error,
                finished_at=time.time(),
            )
        return res
    finally:
        _release_lock()


def run_batch_sync(
    specs: list[RunSpec],
    settings: Settings,
    *,
    label: str = "Arena",
    on_line=print,
    origin: str = "cli",
    job_id: str | None = None,
    events_stream=None,
    on_complete: str = "",
) -> dict:
    """Run an ordered batch of RunSpecs synchronously with active-run heartbeats & NDJSON events."""
    eff_job_id = job_id if job_id is not None else os.environ.get("GBTUI_JOB_ID", "")
    if not specs:
        return {"ok": False, "exit_code": 2, "status": "failed", "runs": [], "error": "nothing to run"}
    err = _acquire_lock(specs[0].run_id())
    if err:
        if on_line:
            on_line(f"✗ {err}")
        if eff_job_id:
            jobs.update_job(eff_job_id, status="failed", exit_code=2, error=err, finished_at=time.time())
        return {"ok": False, "exit_code": 2, "status": "failed", "runs": [], "error": err}
    runs_out: list[dict] = []
    last_rc = 0
    try:
        with _LOCK:
            _BATCH.update({"label": label, "total": len(specs), "index": 0, "done_ids": [], "cancel": False})
        for idx, sp in enumerate(specs, start=1):
            with _LOCK:
                _BATCH["index"] = idx
            out = _run_one(
                sp,
                settings,
                on_line=on_line,
                notify_done=(idx == len(specs)),
                origin=origin,
                job_id=eff_job_id,
                events_stream=events_stream,
                on_complete=(on_complete if idx == len(specs) else ""),
            )
            rc = int(_LIVE.rc if _LIVE.rc is not None else 2)
            last_rc = rc
            st = "ok" if _LIVE.phase == "done" else _LIVE.phase
            if out:
                with _LOCK:
                    _BATCH["done_ids"].append(out.name)
            prov = None
            if out is not None and not sp.dry_run:
                loaded_r = R.load_run(out)
                if loaded_r is not None:
                    prov = R.run_provenance(loaded_r)
            runs_out.append({
                "index": idx,
                "run_id": _LIVE.run_id,
                "endpoint": sp.endpoint.name,
                "tier": sp.tier,
                "status": st,
                "exit_code": rc,
                "result_dir": str(out) if out else _LIVE.result_dir,
                "error": _LIVE.error,
                "provenance": prov,
            })
            if rc not in (0, 1):
                break
        ok = all(r["status"] == "ok" for r in runs_out) and len(runs_out) == len(specs)
        final_status = "ok" if ok else "failed"
        jobs.emit_event(
            "arena_completed",
            {"label": label, "status": final_status, "total": len(specs), "completed": len(runs_out), "runs": runs_out},
            origin=origin,
            job_id=eff_job_id,
            stream=events_stream,
        )
        if eff_job_id:
            jobs.update_job(eff_job_id, status=final_status, exit_code=last_rc, finished_at=time.time())
        return {"ok": ok, "exit_code": last_rc, "status": final_status, "label": label, "runs": runs_out}
    finally:
        _release_lock()


def run_sync(spec: RunSpec, settings: Settings, on_line=print) -> int:
    """Run one spec synchronously (used by CLI)."""
    res = run_sync_detailed(spec, settings, on_line=on_line, origin="cli")
    return int(res["exit_code"])
