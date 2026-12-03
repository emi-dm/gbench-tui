"""Endpoints: probing OpenAI-compatible servers (Ollama, Docker Model Runner, llama-server, LM Studio, vLLM)
using `gbench.utils.endpoint`, plus optional local `llama-server` lifecycle with `--lora` / `--lora-scaled`.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from gbench.core.config import normalize_endpoint
from gbench.utils.endpoint import EndpointError, list_served_models, verify_endpoint_functional

from . import sysmem
from .config import Endpoint, config_dir


def _key(ep: Endpoint) -> str:
    return os.environ.get(ep.api_key_env, "") if ep.api_key_env else ""


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", str(name or "")).strip(".") or "endpoint"


def probe(ep: Endpoint, timeout: float = 4.0) -> dict:
    """{'ok': bool, 'models': [...], 'error': str, 'latency_ms': int, 'max_model_len': int | None}"""
    norm = normalize_endpoint(ep.base_url) or ep.base_url.strip()
    headers = {"Authorization": f"Bearer {_key(ep)}"} if _key(ep) else {}
    t0 = time.time()
    try:
        items = list_served_models(norm, timeout=timeout, headers=headers)
        ids = [str(m["id"]) for m in items if m.get("id")]
        max_len = None
        for m in items:
            if m.get("max_model_len") is not None:
                try:
                    max_len = int(m["max_model_len"])
                    break
                except (TypeError, ValueError):
                    pass
        if not ids and ":11434" in norm:
            ids = _ollama_tags(timeout=timeout)
        return {
            "ok": True,
            "models": ids,
            "error": "",
            "latency_ms": int((time.time() - t0) * 1000),
            "max_model_len": max_len,
        }
    except EndpointError as exc:
        if ":11434" in norm:
            tags = _ollama_tags(timeout=timeout)
            if tags:
                return {
                    "ok": True,
                    "models": tags,
                    "error": "",
                    "latency_ms": int((time.time() - t0) * 1000),
                    "max_model_len": None,
                }
        return {"ok": False, "models": [], "error": str(exc)[:140], "latency_ms": 0, "max_model_len": None}


def verify_with_gbench(ep: Endpoint, timeout: int = 5) -> tuple[bool, str, int | None]:
    """Direct call to `gbench.utils.endpoint.verify_endpoint_functional`."""
    return verify_endpoint_functional(ep.base_url, timeout=timeout, model_id=ep.served_model_id or ep.model or None)


def _ollama_tags_detailed(base_url: str = "http://127.0.0.1:11434/v1", timeout: float = 1.5) -> dict[str, dict]:
    """Read full Ollama `/api/tags` metadata: runner ('mlx' vs 'llamacpp'), format, quant, size, capabilities."""
    origin = _ollama_origin(base_url)
    try:
        with urllib.request.urlopen(f"{origin}/api/tags", timeout=timeout) as r:
            if r.status != 200:
                return {}
            data = json.loads(r.read().decode(errors="replace") or "{}")
        out: dict[str, dict] = {}
        for m in data.get("models") or []:
            if not isinstance(m, dict) or not m.get("name"):
                continue
            name = str(m["name"])
            det = m.get("details") if isinstance(m.get("details"), dict) else {}
            out[name] = {
                "runner": str(det.get("runner") or "").strip().lower(),
                "format": str(det.get("format") or "").strip().lower(),
                "quant": str(det.get("quantization_level") or "").strip(),
                "context_length": int(det.get("context_length") or 0) or None,
                "size": int(m.get("size") or 0),
                "capabilities": [str(c) for c in (m.get("capabilities") or []) if c],
            }
        return out
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return {}


def _ollama_tags(timeout: float = 1.5) -> list[str]:
    return list(_ollama_tags_detailed(timeout=timeout).keys())


def chat_once(ep: Endpoint, prompt: str = "Say hello in five words.", timeout: float = 60,
              model: str | None = None) -> dict:
    """One short chat completion: checks the endpoint really answers (not only lists models)."""
    body = json.dumps({"model": model or ep.model or "default", "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": 48, "temperature": 0}).encode()
    headers = {"Content-Type": "application/json"}
    if _key(ep):
        headers["Authorization"] = f"Bearer {_key(ep)}"
    req = urllib.request.Request(ep.base_url.rstrip("/") + "/chat/completions", data=body, headers=headers)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode(errors="replace"))
        if not isinstance(data, dict) or not isinstance(data.get("choices"), list) or not data["choices"]:
            return {"ok": False, "text": "unexpected response format (missing choices)", "seconds": 0}
        msg = data["choices"][0].get("message") or {}
        return {"ok": True, "text": str(msg.get("content") or msg.get("reasoning_content") or "").strip(),
                "seconds": round(time.time() - t0, 2), "usage": data.get("usage", {})}
    except urllib.error.HTTPError as e:
        return {"ok": False, "text": f"HTTP {e.code}: {e.read().decode(errors='replace')[:200]}", "seconds": 0}
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, TypeError, AttributeError, KeyError, IndexError) as e:
        return {"ok": False, "text": str(e)[:200], "seconds": 0}


# ------------------------------------------------------------------------------------------------
# llama-server for a local GGUF (+ optional LoRA adapter)
# ------------------------------------------------------------------------------------------------
def _servers_dir() -> Path:
    d = config_dir() / "servers"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _state_file(ep: Endpoint) -> Path:
    return _servers_dir() / f"{_safe_name(ep.name)}.json"


def log_file(ep: Endpoint) -> Path:
    d = config_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"llama-server-{_safe_name(ep.name)}.log"


def llama_installed() -> bool:
    return shutil.which("llama-server") is not None


def _alive(pid: int) -> bool:
    # Reap if it's our own exited child so zombie processes don't look alive to os.kill(pid, 0)
    with contextlib.suppress(ChildProcessError, OSError):
        wpid, _status = os.waitpid(pid, os.WNOHANG)
        if wpid == pid:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _read_state(path: Path) -> dict | None:
    try:
        st = json.loads(path.read_text(encoding="utf-8"))
        return st if isinstance(st, dict) else None
    except (OSError, ValueError):
        return None


def server_pid(ep: Endpoint) -> int | None:
    st = _read_state(_state_file(ep))
    pid = st.get("pid") if st else None
    if isinstance(pid, int) and pid > 0 and _alive(pid):
        return pid
    _state_file(ep).unlink(missing_ok=True)
    return None


def _kill_pid(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGTERM)
    for _ in range(30):                             # up to 1.5s graceful exit (snappy quit)
        if not _alive(pid):
            break
        time.sleep(0.05)
    else:
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
        _alive(pid)


LOCAL_DISCOVERY_PORTS: tuple[tuple[str, int, str], ...] = (
    ("ollama", 11434, "http://127.0.0.1:11434/v1"),
    ("docker-model-runner", 12434, "http://127.0.0.1:12434/engines/v1"),
    ("docker-model-runner-llama", 12434, "http://127.0.0.1:12434/engines/llama.cpp/v1"),
    ("llama-server", 8080, "http://127.0.0.1:8080/v1"),
    ("llama-server-8081", 8081, "http://127.0.0.1:8081/v1"),
    ("lm-studio", 1234, "http://127.0.0.1:1234/v1"),
    ("vllm", 8000, "http://127.0.0.1:8000/v1"),
)


def discover_local(timeout: float = 0.8) -> list[dict]:
    """Probes standard local OpenAI-compatible servers (Ollama, Docker Model Runner, llama-server, LM Studio, vLLM)."""
    from concurrent.futures import ThreadPoolExecutor

    def _check(item):
        kind, port, url = item
        pr = probe(Endpoint(name=kind, base_url=url), timeout=timeout)
        if pr["ok"]:
            label_map = {
                "ollama": "Ollama",
                "docker-model-runner": "Docker Model Runner",
                "docker-model-runner-llama": "Docker Model Runner",
                "llama-server": "llama-server",
                "llama-server-8081": "llama-server",
                "lm-studio": "LM Studio",
                "vllm": "vLLM",
            }
            meta = _ollama_tags_detailed(url, timeout=timeout) if kind == "ollama" else {}
            models = pr["models"] or list(meta.keys())
            return {
                "kind": kind,
                "provider": label_map.get(kind, kind),
                "port": port,
                "base_url": url,
                "models": models,
                "model_meta": meta,
                "latency_ms": pr["latency_ms"],
                "max_model_len": pr.get("max_model_len"),
            }
        return None

    with ThreadPoolExecutor(max_workers=len(LOCAL_DISCOVERY_PORTS)) as ex:
        raw = [r for r in ex.map(_check, LOCAL_DISCOVERY_PORTS) if r is not None]
    # Deduplicate Docker Model Runner fallback if /engines/v1 already responded
    seen_dmr = any(r["kind"] == "docker-model-runner" for r in raw)
    out: list[dict] = []
    for r in raw:
        if r["kind"] == "docker-model-runner-llama":
            if seen_dmr:
                continue
            r = dict(r, kind="docker-model-runner")
        out.append(r)
    return out


def stop_all_servers(endpoints: list) -> list[str]:
    """Stops all running gbtui-managed llama-servers in parallel for fast exit."""
    from concurrent.futures import ThreadPoolExecutor

    live = started_servers(endpoints)
    if not live:
        return []
    with ThreadPoolExecutor(max_workers=max(1, len(live))) as ex:
        list(ex.map(stop_server, live))
    return [e.name for e in live]


def stop_port_conflicts(ep: Endpoint, on_line=None) -> list[str]:
    """Stops any other gbtui-managed llama-server already bound to ep.port (e.g. switching base <-> LoRA)."""
    say = on_line or (lambda _m: None)
    stopped: list[str] = []
    mine = _state_file(ep)
    for sf in _servers_dir().glob("*.json"):
        if sf == mine:
            continue
        st = _read_state(sf)
        if not st:
            continue
        pid = st.get("pid")
        port = st.get("port")
        if port == ep.port and isinstance(pid, int) and pid > 0 and _alive(pid):
            say(f"stopping previous llama-server on port {ep.port} ({sf.stem}, pid {pid})…")
            _kill_pid(pid)
            sf.unlink(missing_ok=True)
            stopped.append(sf.stem)
        elif not (isinstance(pid, int) and pid > 0 and _alive(pid)):
            sf.unlink(missing_ok=True)
    return stopped


def estimate_bytes(ep: Endpoint) -> int:
    """Base weights + LoRA adapter weights + KV cache estimate + compute buffers."""
    try:
        weights = Path(ep.gguf).expanduser().stat().st_size if ep.gguf else 0
    except OSError:
        weights = 0
    try:
        lora_w = Path(ep.lora).expanduser().stat().st_size if ep.lora else 0
    except OSError:
        lora_w = 0
    return int(weights * 1.05 + lora_w * 1.15 + max(0, ep.ctx) * 0.06 * 1024 ** 2 + 600 * 1024 ** 2)


def llama_cmd(ep: Endpoint) -> list[str]:
    """Exact `llama-server` argv for `ep` (includes `--lora` / `--lora-scaled` when configured)."""
    gguf = Path(ep.gguf).expanduser()
    extra = shlex.split(ep.extra_args or "")
    cmd = ["llama-server", "-m", str(gguf), "--alias", ep.model or gguf.stem, "--host", "127.0.0.1",
           "--port", str(ep.port), "-c", str(max(512, ep.ctx)), "-np", str(max(1, ep.parallel)), "--jinja", "-ngl", "99",
           "--no-webui"]
    if ep.lora:
        lora_p = str(Path(ep.lora).expanduser())
        scale = float(ep.lora_scale if ep.lora_scale is not None else 1.0)
        if abs(scale - 1.0) > 1e-6:
            cmd += ["--lora-scaled", lora_p, f"{scale:g}"]
        else:
            cmd += ["--lora", lora_p]
    cmd += extra
    return cmd


def _config_matches_running(ep: Endpoint) -> bool:
    st = _read_state(_state_file(ep))
    if not st:
        return False
    try:
        want = llama_cmd(ep)
    except ValueError:
        return False
    return st.get("cmd") == want


def start_server(ep: Endpoint, min_free_gb: float, wait: float = 120, on_line=None) -> str | None:
    """Starts llama-server for the endpoint's GGUF (+ optional LoRA). None on success, else the reason."""
    say = on_line or (lambda _m: None)
    if not ep.gguf:
        return "this endpoint has no GGUF file: start its server yourself"
    gguf = Path(ep.gguf).expanduser()
    if not gguf.is_file():
        return f"GGUF not found: {gguf}"
    lora_p: Path | None = None
    if ep.lora:
        lora_p = Path(ep.lora).expanduser()
        if not lora_p.is_file():
            return f"LoRA GGUF not found: {lora_p}"
    if not llama_installed():
        return "llama-server not found (brew install llama.cpp)"
    if server_pid(ep):
        if _config_matches_running(ep) and probe(ep, timeout=1.5)["ok"]:
            return None
        say(f"restarting llama-server for {ep.name} (config changed)…")
        stop_server(ep)
    stop_port_conflicts(ep, on_line=say)
    if probe(ep, timeout=1.5)["ok"]:
        return None                                  # external server already serves that port
    need = estimate_bytes(ep)
    why = sysmem.check(need, min_free_gb)
    if why:
        return why
    try:
        cmd = llama_cmd(ep)
    except ValueError as e:
        return f"invalid llama-server extra args: {e}"
    if ep.ctx_warning:
        say("⚠ " + ep.ctx_warning)
    lora_note = (f" + lora {lora_p.name}" + (f" (scale {ep.lora_scale:g})" if abs(ep.lora_scale - 1.0) > 1e-6 else "")
                 if lora_p else "")
    say(f"llama-server {gguf.name}{lora_note} · ctx {ep.ctx} · {ep.parallel} slots · ~{sysmem.fmt(need)}")
    with open(log_file(ep), "ab") as log:
        p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    _state_file(ep).write_text(json.dumps({
        "pid": p.pid, "cmd": cmd, "port": ep.port, "gguf": str(gguf),
        "lora": str(lora_p) if lora_p else "", "lora_scale": float(ep.lora_scale),
        "started": time.time(),
    }), encoding="utf-8")
    t0 = time.time()
    while time.time() - t0 < wait:
        if p.poll() is not None:
            _state_file(ep).unlink(missing_ok=True)
            tail = log_file(ep).read_text(errors="replace").splitlines()[-4:]
            return "llama-server exited: " + " | ".join(tail)[-300:]
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{ep.port}/health", timeout=2) as r:
                if r.status == 200:
                    return None
        except (urllib.error.URLError, http.client.HTTPException, OSError):
            pass
        time.sleep(1)
    stop_server(ep)
    return "llama-server did not become ready in time (see its log)"


def stop_server(ep: Endpoint) -> bool:
    pid = server_pid(ep)
    if not pid:
        return False
    _kill_pid(pid)
    _state_file(ep).unlink(missing_ok=True)
    return True


def started_servers(endpoints: list) -> list:
    return [e for e in endpoints if server_pid(e)]


# ------------------------------------------------------------------------------------------------
# Provider-aware model lifecycle (Load / Unload / Pull / Loaded state)
# ------------------------------------------------------------------------------------------------
PROVIDER_ORDER: tuple[str, ...] = (
    "llama.cpp",
    "ollama",
    "docker-model-runner",
    "lm-studio",
    "vllm",
    "remote",
)


def _ollama_origin(base_url: str) -> str:
    url = str(base_url or "http://127.0.0.1:11434/v1").strip().rstrip("/")
    if url.endswith("/v1"):
        url = url[:-3]
    return url.rstrip("/") or "http://127.0.0.1:11434"


def ollama_ps(base_url: str = "http://127.0.0.1:11434/v1", timeout: float = 1.5) -> dict[str, dict]:
    """Return {model_name: {'size_vram': int, 'size': int}} for models currently loaded in Ollama memory."""
    origin = _ollama_origin(base_url)
    try:
        with urllib.request.urlopen(f"{origin}/api/ps", timeout=timeout) as r:
            if r.status != 200:
                return {}
            data = json.loads(r.read().decode(errors="replace") or "{}")
        out: dict[str, dict] = {}
        for m in data.get("models") or []:
            if isinstance(m, dict) and m.get("name"):
                name = str(m["name"])
                out[name] = {
                    "size": int(m.get("size") or 0),
                    "size_vram": int(m.get("size_vram") or 0),
                }
        return out
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return {}


def dmr_ps(timeout: float = 2.0) -> set[str]:
    """Return model names currently loaded in Docker Model Runner via `docker model ps` (best-effort)."""
    if not shutil.which("docker"):
        return set()
    try:
        p = subprocess.run(
            ["docker", "model", "ps"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if p.returncode != 0:
            return set()
        loaded: set[str] = set()
        for line in (p.stdout or "").splitlines()[1:]:
            parts = line.split()
            if parts:
                loaded.add(parts[0].strip())
        return loaded
    except (OSError, subprocess.SubprocessError):
        return set()


def loaded_models_snapshot(endpoints: list[Endpoint], timeout: float = 1.5) -> dict[str, dict]:
    """Query active memory residency per endpoint across providers.

    Returns {ep.name: {'loaded': bool | None, 'detail': str}}.
    """
    out: dict[str, dict] = {}
    ollama_cache: dict[str, dict[str, dict]] = {}
    has_dmr = any(e.provider_key == "docker-model-runner" for e in endpoints)
    dmr_loaded = dmr_ps(timeout=timeout) if has_dmr else set()

    for ep in endpoints:
        pk = ep.provider_key
        if pk == "llama.cpp" and ep.gguf:
            pid = server_pid(ep)
            if pid:
                rss = sysmem.fmt(sysmem.rss_bytes(pid))
                out[ep.name] = {"loaded": True, "detail": f"pid {pid} · {rss}"}
            else:
                out[ep.name] = {"loaded": False, "detail": "stopped"}
        elif pk == "ollama":
            origin = _ollama_origin(ep.base_url)
            if origin not in ollama_cache:
                ollama_cache[origin] = ollama_ps(ep.base_url, timeout=timeout)
            ps = ollama_cache[origin]
            mid = ep.model or ep.served_model_id
            matched = ps.get(mid) or ps.get(f"{mid}:latest")
            if not matched and mid:
                for k, v in ps.items():
                    if k.split(":")[0] == mid.split(":")[0] and (":" not in mid or k == mid):
                        matched = v
                        break
            if matched:
                vram = matched.get("size_vram") or matched.get("size") or 0
                out[ep.name] = {"loaded": True, "detail": f"in RAM/VRAM ({sysmem.fmt(vram)})" if vram else "loaded"}
            else:
                out[ep.name] = {"loaded": False, "detail": "unloaded"}
        elif pk == "docker-model-runner":
            mid = ep.model or ep.served_model_id
            is_in = bool(mid and any(mid in x or x in mid for x in dmr_loaded))
            out[ep.name] = {"loaded": is_in, "detail": "loaded" if is_in else "idle"}
        else:
            out[ep.name] = {"loaded": None, "detail": ""}
    return out


def _ollama_keep_alive(ep: Endpoint, keep_alive: str | int, timeout: float = 120.0) -> tuple[bool, str]:
    mid = ep.model or ep.served_model_id
    if not mid:
        return (False, f"Endpoint '{ep.name}' has no model ID set.")
    origin = _ollama_origin(ep.base_url)
    body = json.dumps({"model": mid, "prompt": "", "keep_alive": keep_alive}).encode()
    req = urllib.request.Request(
        f"{origin}/api/generate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if 200 <= r.status < 300:
                action = "unloaded from memory" if keep_alive == 0 else "loaded into memory"
                return (True, f"Ollama model '{mid}' {action}.")
            return (False, f"Ollama returned HTTP {r.status}")
    except urllib.error.HTTPError as e:
        return (False, f"Ollama HTTP {e.code}: {e.read().decode(errors='replace')[:180]}")
    except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
        return (False, f"Ollama request failed: {e}")


def load_model(ep: Endpoint, min_free_gb: float = 1.5, on_line=None) -> tuple[bool, str]:
    """Load/start an endpoint's model into memory across supported providers."""
    pk = ep.provider_key
    if ep.gguf:
        why = start_server(ep, min_free_gb, on_line=on_line)
        return (why is None, why or f"llama-server ready on {ep.base_url}")
    if pk == "ollama":
        return _ollama_keep_alive(ep, "15m", timeout=180.0)
    if pk == "lm-studio" and shutil.which("lms") and ep.model:
        try:
            p = subprocess.run(["lms", "load", ep.model, "--yes"], capture_output=True, text=True, timeout=180, check=False)
            if p.returncode == 0:
                return (True, f"LM Studio loaded '{ep.model}'.")
        except (OSError, subprocess.SubprocessError):
            pass
    # Docker Model Runner, vLLM, LM Studio fallback, or remote: warm-up with a 1-token chat completion
    r = chat_once(ep, prompt="Hi", timeout=120, model=ep.served_model_id or ep.model or None)
    if r["ok"]:
        return (True, f"{ep.provider_label}: '{ep.model or ep.name}' loaded & responsive ({r['seconds']}s).")
    return (False, f"{ep.provider_label}: could not load '{ep.model or ep.name}': {r['text']}")


def unload_model(ep: Endpoint) -> tuple[bool, str]:
    """Unload/stop an endpoint's model from RAM/VRAM across supported providers."""
    pk = ep.provider_key
    if ep.gguf:
        stopped = stop_server(ep)
        return (True, f"llama-server for {ep.name} stopped." if stopped else f"llama-server for {ep.name} was not running.")
    if pk == "ollama":
        return _ollama_keep_alive(ep, 0, timeout=30.0)
    if pk == "docker-model-runner":
        mid = ep.model or ep.served_model_id
        if not shutil.which("docker"):
            return (False, "`docker` CLI not found in PATH.")
        if not mid:
            return (False, f"Endpoint '{ep.name}' has no model ID to unload.")
        try:
            p = subprocess.run(["docker", "model", "unload", mid], capture_output=True, text=True, timeout=45, check=False)
            if p.returncode == 0:
                return (True, f"Docker Model Runner unloaded '{mid}'.")
            msg = (p.stderr or p.stdout or "").strip()[:180]
            return (False, f"docker model unload failed: {msg}")
        except (OSError, subprocess.SubprocessError) as e:
            return (False, f"docker model unload failed: {e}")
    if pk == "lm-studio":
        if not shutil.which("lms"):
            return (False, "LM Studio CLI (`lms`) not found. Unload the model inside LM Studio.")
        cmd = ["lms", "unload", ep.model] if ep.model else ["lms", "unload", "--all"]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
            if p.returncode == 0:
                return (True, f"LM Studio unloaded '{ep.model or 'all'}'.")
            return (False, (p.stderr or p.stdout or "lms unload failed").strip()[:180])
        except (OSError, subprocess.SubprocessError) as e:
            return (False, f"lms unload failed: {e}")
    return (False, f"{ep.provider_label} manages model memory externally (cannot unload remotely).")


def pull_model(provider: str, model_id: str, on_line=None) -> tuple[bool, str]:
    """Pull/download a model for Ollama (`ollama pull`) or Docker Model Runner (`docker model pull`)."""
    say = on_line or (lambda _m: None)
    mid = str(model_id or "").strip()
    if not mid:
        return (False, "Model ID is required.")
    if provider == "ollama":
        if not shutil.which("ollama"):
            return (False, "`ollama` CLI not found in PATH.")
        cmd = ["ollama", "pull", mid]
    elif provider == "docker-model-runner":
        if not shutil.which("docker"):
            return (False, "`docker` CLI not found in PATH.")
        cmd = ["docker", "model", "pull", mid]
    else:
        return (False, f"Pull is supported for Ollama and Docker Model Runner (got '{provider}').")

    say(f"$ {' '.join(cmd)}")
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.rstrip("\r\n")
            if line:
                say(line)
        rc = proc.wait()
        if rc == 0:
            return (True, f"Downloaded '{mid}' via {provider}.")
        return (False, f"`{' '.join(cmd)}` exited with code {rc}.")
    except (OSError, subprocess.SubprocessError) as e:
        return (False, f"Failed to run `{' '.join(cmd)}`: {e}")


def canonical_provider_kind(kind: str) -> str:
    k = str(kind or "").strip().lower()
    if k.startswith("llama"):
        return "llama.cpp"
    if k.startswith("docker-model-runner"):
        return "docker-model-runner"
    return k or "remote"


def merge_discovered_endpoints(settings, found: list[dict], ignored_keys: set[tuple[str, str]] | None = None) -> int:
    """Merge live-discovered local provider models into `settings.endpoints` without duplicating existing ones."""
    from . import config as C

    ignored = ignored_keys or set()
    existing_names = {e.name for e in settings.endpoints}
    existing_by_pair = {(e.provider_key, (e.model or e.served_model_id).lower()): e for e in settings.endpoints}
    added = 0
    for f in found:
        pk = canonical_provider_kind(f.get("kind", ""))
        # Skip unmanaged llama-server port if user already manages local GGUFs on that port
        if pk == "llama.cpp" and any(e.gguf and e.port == f.get("port") for e in settings.endpoints):
            continue
        models = f.get("models") or [""]
        meta_map = f.get("model_meta") if isinstance(f.get("model_meta"), dict) else {}
        for mid in models:
            mid_s = str(mid or "").strip()
            meta = meta_map.get(mid_s) or {}
            rb = str(meta.get("runner") or meta.get("format") or "").strip().lower()
            quant_val = C.normalize_quant(meta.get("quant", "")) or C.detect_quant(mid_s)
            pair = (pk, mid_s.lower())
            if pair in existing_by_pair:
                ex_ep = existing_by_pair[pair]
                if rb and not ex_ep.runtime_backend:
                    ex_ep.runtime_backend = rb
                if quant_val and not ex_ep.quant:
                    ex_ep.quant = quant_val
                continue
            if pair in ignored:
                continue
            slug_src = f"{f['kind']}-{mid_s}" if mid_s else str(f["kind"])
            slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", slug_src.lower()).strip(".-") or "local-server"
            if slug in existing_names:
                slug = f"{slug}-{f.get('port', 0)}"
            if slug in existing_names:
                continue
            note_parts = [f["provider"]]
            if rb:
                note_parts.append("MLX" if rb == "mlx" else rb)
            if meta.get("size"):
                note_parts.append(sysmem.fmt(meta["size"]))
            caps = [c for c in (meta.get("capabilities") or []) if c != "completion"]
            if caps:
                note_parts.append("/".join(caps[:3]))
            ep = C.Endpoint(
                name=slug,
                base_url=f["base_url"],
                model=mid_s,
                served_model_id=mid_s,
                quant=quant_val,
                ctx=meta.get("context_length") or 16384,
                provider=pk,
                runtime_backend=rb,
                notes=" · ".join(note_parts),
            )
            settings.endpoints.append(ep)
            settings.active = settings.active or ep.name
            existing_names.add(slug)
            existing_by_pair[pair] = ep
            added += 1
    return added


def provider_status_summary(endpoints: list[Endpoint], discovered: list[dict] | None = None) -> list[dict]:
    """Return status cards for every local provider installed, online, or configured."""
    disc_by_pk: dict[str, dict] = {}
    for f in (discovered or []):
        pk = canonical_provider_kind(f.get("kind", ""))
        disc_by_pk[pk] = f

    bins = {
        "llama.cpp": shutil.which("llama-server") is not None,
        "ollama": shutil.which("ollama") is not None,
        "docker-model-runner": shutil.which("docker") is not None,
        "lm-studio": shutil.which("lms") is not None,
        "vllm": shutil.which("vllm") is not None,
        "remote": False,
    }
    labels = {
        "llama.cpp": "llama.cpp",
        "ollama": "Ollama",
        "docker-model-runner": "Docker Model Runner",
        "lm-studio": "LM Studio",
        "vllm": "vLLM",
        "remote": "Remote API",
    }
    out: list[dict] = []
    for pk in PROVIDER_ORDER:
        eps_pk = [e for e in endpoints if e.provider_key == pk]
        disc = disc_by_pk.get(pk)
        installed = bins.get(pk, False)
        online = disc is not None
        if not eps_pk and not online and not installed:
            continue
        out.append({
            "key": pk,
            "label": labels.get(pk, pk),
            "installed": installed,
            "online": online,
            "count": len(eps_pk),
            "detail": (
                f"{len(eps_pk)} models"
                if (online or eps_pk)
                else ("installed · daemon off" if installed else "")
            ),
        })
    return out
