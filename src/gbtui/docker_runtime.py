"""Linux Docker execution runtime for running `gbench` inside a container.

Unlocks Linux-only `gbench` suites (`cruxeval`, `lcb`, `codeforces`, `nestful`, `acebench`,
`scicode`, Golden `code_canonical`) on macOS/Apple Silicon while model inference stays native
on the host via `host.docker.internal`.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from . import config

DEFAULT_IMAGE = "gbench-tui/gbench:latest"
DEFAULT_RUNTIME = "auto"
VALID_RUNTIMES = ("auto", "docker", "host")

# Suites requiring Linux kernel primitives (prctl / bubblewrap) that cannot run natively on macOS.
LINUX_ONLY_SUITES = frozenset({"cruxeval", "lcb", "livecodebench", "nestful", "acebench"})
# Additional code-execution suites that run cleanly inside Linux bubblewrap isolation on macOS.
BWRAP_CODE_SUITES = frozenset({"codeforces", "scicode"})
AUTO_DOCKER_MACOS_SUITES = LINUX_ONLY_SUITES | BWRAP_CODE_SUITES

_EMBEDDED_DOCKERFILE = """\
FROM python:3.12-slim AS builder

ARG GBENCH_GIT_URL="git+https://github.com/google-deepmind/gbench.git"
ARG EXTRA_PACKAGES=""

ENV DEBIAN_FRONTEND=noninteractive \\
    UV_NO_CACHE=1 \\
    UV_COMPILE_BYTECODE=0

RUN apt-get update && apt-get install -y --no-install-recommends \\
        ca-certificates \\
        git \\
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

RUN uv venv /opt/gbench-venv --python 3.12 \\
    && uv pip install --python /opt/gbench-venv/bin/python \\
        "gbench @ ${GBENCH_GIT_URL}" \\
        "transformers>=4.45" \\
        "jinja2>=3.1" \\
        "json_repair" \\
        "jsonschema" \\
        "pyyaml" \\
        "rapidfuzz" \\
        "regex" \\
        "langdetect" \\
        "tiktoken" \\
        "openai>=2.0" \\
        ${EXTRA_PACKAGES} \\
    && find /opt/gbench-venv -type d -name "__pycache__" -exec rm -rf {} + \\
    && find /opt/gbench-venv -type f -name "*.pyc" -delete

FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \\
    PYTHONUNBUFFERED=1 \\
    HF_HOME=/root/.cache/huggingface \\
    GBENCH_SANDBOX=required \\
    PATH="/opt/gbench-venv/bin:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends \\
        bubblewrap \\
        ca-certificates \\
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/gbench-venv /opt/gbench-venv

WORKDIR /results

ENTRYPOINT ["python", "-m", "gbench.cli"]
"""


def effective_image(settings: config.Settings | None = None) -> str:
    env_img = str(os.environ.get("GBTUI_DOCKER_IMAGE") or "").strip()
    if env_img:
        return env_img
    if settings is not None:
        s_img = str(getattr(settings, "docker_image", "") or "").strip()
        if s_img:
            return s_img
    return DEFAULT_IMAGE


def normalize_runtime(val: str | None) -> str:
    s = str(val or DEFAULT_RUNTIME).strip().lower()
    return s if s in VALID_RUNTIMES else DEFAULT_RUNTIME


def in_linux_sandbox() -> bool:
    """Return True when already running inside a Linux container or microVM sandbox (e.g. Docker Sandboxes `sbx`)."""
    if not sys.platform.startswith("linux"):
        return False
    return (
        Path("/.dockerenv").exists()
        or Path("/run/.containerenv").exists()
        or any(k.startswith(("DOCKER_SANDBOX", "SBX_")) for k in os.environ)
    )


def dockerfile_path() -> Path:
    """Return path to `docker/Dockerfile.gbench`, materializing an embedded copy in cache if installed as a wheel."""
    repo_candidate = Path(__file__).resolve().parents[2] / "docker" / "Dockerfile.gbench"
    if repo_candidate.is_file():
        return repo_candidate
    cached = config.cache_dir() / "docker" / "Dockerfile.gbench"
    cached.parent.mkdir(parents=True, exist_ok=True)
    if not cached.is_file() or cached.read_text(encoding="utf-8") != _EMBEDDED_DOCKERFILE:
        cached.write_text(_EMBEDDED_DOCKERFILE, encoding="utf-8")
    return cached


def rewrite_url_for_docker(url: str) -> str:
    """Rewrite localhost / loopback URLs so a Docker container reaches the host inference server."""
    raw = str(url or "").strip()
    if not raw:
        return raw
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "0.0.0.0", "::1"):
        return raw
    netloc = "host.docker.internal"
    if parts.port is not None:
        netloc = f"{netloc}:{parts.port}"
    if parts.username:
        auth = parts.username
        if parts.password:
            auth = f"{auth}:{parts.password}"
        netloc = f"{auth}@{netloc}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def docker_daemon_ready(timeout: float = 2.0) -> tuple[bool, str]:
    """Check whether the `docker` CLI is installed and the daemon responds."""
    if not shutil.which("docker"):
        return False, "docker CLI not found in PATH"
    try:
        r = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if r.returncode == 0:
            return True, (r.stdout or "").strip()
        return False, (r.stderr or r.stdout or "docker daemon not running").strip().splitlines()[0]
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)


def image_info(image: str = DEFAULT_IMAGE, timeout: float = 3.0) -> dict[str, Any]:
    """Inspect whether `image` exists locally in Docker and return metadata."""
    if not shutil.which("docker"):
        return {"exists": False, "image": image, "id": "", "size": "", "created": ""}
    try:
        r = subprocess.run(
            ["docker", "image", "inspect", image, "--format", "{{.Id}}\t{{.Size}}\t{{.Created}}"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if r.returncode != 0:
            return {"exists": False, "image": image, "id": "", "size": "", "created": ""}
        parts = (r.stdout or "").strip().split("\t")
        size_b = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        size_s = f"{size_b / (1024 ** 3):.2f} GiB" if size_b else ""
        return {
            "exists": True,
            "image": image,
            "id": (parts[0][:19] if parts else ""),
            "size": size_s,
            "size_bytes": size_b,
            "created": (parts[2] if len(parts) > 2 else ""),
        }
    except (OSError, subprocess.TimeoutExpired):
        return {"exists": False, "image": image, "id": "", "size": "", "created": ""}


def runtime_status(settings: config.Settings | None = None, *, image: str | None = None, timeout: float = 2.0) -> dict[str, Any]:
    """Return full status of the `gbench` Docker Linux runtime."""
    img = (image or "").strip() or effective_image(settings)
    daemon_ok, daemon_msg = docker_daemon_ready(timeout=timeout)
    info = image_info(img, timeout=timeout) if daemon_ok else {"exists": False, "image": img, "id": "", "size": "", "created": ""}
    df = dockerfile_path()
    return {
        "installed": shutil.which("docker") is not None,
        "running": daemon_ok,
        "server_version": daemon_msg if daemon_ok else "",
        "error": "" if daemon_ok else daemon_msg,
        "image": img,
        "image_ready": bool(info.get("exists")),
        "image_info": info,
        "dockerfile": str(df),
        "ready": bool(daemon_ok and info.get("exists")),
    }


def build_image(
    image: str | None = None,
    *,
    settings: config.Settings | None = None,
    no_cache: bool = False,
    gbench_git_url: str = "",
    on_line=None,
) -> dict[str, Any]:
    """Build the Linux `gbench` Docker image from `docker/Dockerfile.gbench`."""
    img = (image or "").strip() or effective_image(settings)
    ok, msg = docker_daemon_ready()
    if not ok:
        return {"ok": False, "exit_code": 2, "image": img, "error": f"Docker is not ready: {msg}", "lines": []}
    df = dockerfile_path()
    cmd = ["docker", "build", "-f", str(df), "-t", img]
    if no_cache:
        cmd.append("--no-cache")
    if gbench_git_url.strip():
        cmd += ["--build-arg", f"GBENCH_GIT_URL={gbench_git_url.strip()}"]
    cmd.append(str(df.parent))

    lines: list[str] = []
    if on_line:
        on_line("$ " + " ".join(cmd))
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        assert proc.stdout is not None
        for raw in proc.stdout:
            ln = raw.rstrip("\r\n")
            lines.append(ln)
            if on_line:
                on_line(ln)
        rc = proc.wait()
    except OSError as exc:
        return {"ok": False, "exit_code": 2, "image": img, "error": str(exc), "lines": lines}

    info = image_info(img) if rc == 0 else {"exists": False, "image": img}
    return {
        "ok": rc == 0,
        "exit_code": rc,
        "image": img,
        "dockerfile": str(df),
        "image_info": info,
        "error": "" if rc == 0 else f"docker build failed with exit code {rc}",
        "lines": lines[-120:],
    }


def check_container(
    image: str | None = None,
    *,
    settings: config.Settings | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Verify gbench CLI, Linux prctl(PR_SET_DUMPABLE), and bubblewrap inside the built container."""
    img = (image or "").strip() or effective_image(settings)
    st = runtime_status(settings, image=img)
    if not st["ready"]:
        return {
            "ok": False,
            "image": img,
            "error": (
                f"Docker daemon is not running: {st['error']}"
                if not st["running"]
                else f"Docker image `{img}` is not built yet. Run `gbt docker build` first."
            ),
        }
    probe_code = (
        "import ctypes, json, shutil, subprocess, gbench; "
        "from gbench.runners.eval_suites import sandbox; "
        "libc = ctypes.CDLL(None, use_errno=True); "
        "prctl_ok = (libc.prctl(4, 0, 0, 0, 0) == 0); "
        "bwrap_path = shutil.which('bwrap') or ''; "
        "gbench_bwrap_ok = bool(sandbox._probe_bwrap()); "
        "userns_rc = subprocess.run([bwrap_path, '--ro-bind', '/', '/', '--unshare-all', '--unshare-user', 'true'], "
        "capture_output=True).returncode if bwrap_path else -1; "
        "print(json.dumps({'gbench_version': getattr(gbench, '__version__', 'unknown'), "
        "'prctl_ok': prctl_ok, 'bwrap_installed': bool(bwrap_path), "
        "'bwrap_ok': gbench_bwrap_ok and userns_rc == 0, 'gbench_sandbox_ok': gbench_bwrap_ok}))"
    )
    cmd = [
        "docker", "run", "--rm", "--init",
        "--cap-add=SYS_ADMIN",
        "--cap-add=NET_ADMIN",
        "--security-opt=seccomp=unconfined",
        "--entrypoint", "python",
        img, "-c", probe_code,
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "image": img, "error": str(exc)}
    if r.returncode != 0:
        return {"ok": False, "image": img, "error": (r.stderr or r.stdout or f"exit {r.returncode}").strip()}
    import json
    try:
        data = json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "image": img, "error": f"unexpected probe output: {exc}", "stdout": r.stdout}
    return {
        "ok": bool(data.get("prctl_ok")),
        "image": img,
        **data,
        "cruxeval_ready": bool(data.get("prctl_ok")),
        "nestful_ready": bool(data.get("bwrap_ok")),
    }


def spec_needs_linux_container(tier: str, evals: list[str] | tuple[str, ...]) -> bool:
    """Return True if the selected suites need Linux bubblewrap/prctl isolation on macOS."""
    if tier not in ("evals", "preflight"):
        return False
    low = {str(s or "").strip().lower() for s in (evals or ())}
    return bool(low & AUTO_DOCKER_MACOS_SUITES)


def resolve_runtime(
    runtime: str,
    tier: str,
    evals: list[str] | tuple[str, ...],
    settings: config.Settings | None = None,
) -> tuple[bool, str]:
    """Decide whether a run should execute inside Docker (`(use_docker, reason)`)."""
    mode = normalize_runtime(runtime)
    if mode == "docker":
        return True, "explicit --runtime docker"
    if mode == "host":
        return False, "explicit --runtime host"
    # mode == "auto":
    if sys.platform == "darwin" and spec_needs_linux_container(tier, evals):
        return True, "auto-selected Linux Docker container for bwrap/prctl suite(s) on macOS"
    if sys.platform.startswith("linux"):
        return False, "native Linux host/sandbox (no nested Docker needed)"
    return False, "host"


def _rewrite_cli_argv_for_container(
    cli_argv: list[str],
    *,
    local_tokenizer_host: Path | None = None,
    plugin_mounts: dict[str, str] | None = None,
) -> list[str]:
    """Rewrite host paths and localhost URLs in `gbench.cli` argv for container execution."""
    out: list[str] = []
    i = 0
    pmap = plugin_mounts or {}
    while i < len(cli_argv):
        arg = cli_argv[i]
        if arg == "--remote-endpoint" and i + 1 < len(cli_argv):
            out += ["--remote-endpoint", rewrite_url_for_docker(cli_argv[i + 1])]
            i += 2
            continue
        if arg == "--results-dir" and i + 1 < len(cli_argv):
            out += ["--results-dir", "/results"]
            i += 2
            continue
        if arg == "--tokenizer" and i + 1 < len(cli_argv) and local_tokenizer_host is not None:
            if local_tokenizer_host.is_dir():
                out += ["--tokenizer", "/tokenizer"]
            else:
                out += ["--tokenizer", f"/tokenizer/{local_tokenizer_host.name}"]
            i += 2
            continue
        if arg == "--eval-plugins-dir":
            out.append(arg)
            i += 1
            while i < len(cli_argv) and not cli_argv[i].startswith("--"):
                out.append(pmap.get(cli_argv[i], cli_argv[i]))
                i += 1
            continue
        out.append(arg)
        i += 1
    return out


def build_docker_run_cmd(
    cli_argv: list[str],
    *,
    out_dir: Path,
    settings: config.Settings,
    env: dict[str, str],
    run_id: str,
    api_key_env: str = "",
    local_tokenizer: str = "",
    plugin_dirs: list[str] | None = None,
    image: str | None = None,
) -> tuple[list[str], str]:
    """Build a hardened `docker run` command wrapping `gbench.cli` without leaking secrets in argv."""
    img = (image or "").strip() or effective_image(settings)
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", run_id)[:48].strip(".-") or "run"
    cname = f"gbt-{safe_id}-{os.getpid()}"

    hf_home = Path(os.environ.get("HF_HOME") or (Path.home() / ".cache" / "huggingface")).expanduser()
    hf_home.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        "docker", "run", "--rm", "--init",
        "--name", cname,
        "--memory", f"{max(1, int(settings.sandbox_memory_gb or 4))}g",
        "--cpus", str(settings.cpus()),
        "--add-host=host.docker.internal:host-gateway",
        "--cap-add=SYS_ADMIN",
        "--cap-add=NET_ADMIN",
        "--security-opt=seccomp=unconfined",
        "-v", f"{out_dir.resolve()}:/results",
        "-v", f"{hf_home.resolve()}:/root/.cache/huggingface",
    ]
    if sys.platform.startswith("linux"):
        cmd.append("--security-opt=apparmor=unconfined")

    local_tok_path: Path | None = None
    if local_tokenizer:
        p = Path(local_tokenizer).expanduser().resolve()
        if p.exists():
            local_tok_path = p
            mount_src = p if p.is_dir() else p.parent
            cmd += ["-v", f"{mount_src}:/tokenizer:ro"]

    plugin_mounts: dict[str, str] = {}
    for idx, pd in enumerate(plugin_dirs or ()):
        pp = Path(pd).expanduser().resolve()
        if pp.is_dir():
            cpath = f"/plugins/{idx}"
            plugin_mounts[str(pp)] = cpath
            cmd += ["-v", f"{pp}:{cpath}:ro"]

    # Forward env vars by NAME ONLY (`-e KEY`), so Docker pulls values from subprocess env
    # and secrets never appear in `ps` output or command logs.
    pass_keys: list[str] = ["PYTHONUNBUFFERED", "HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "OPENAI_API_KEY", "VLLM_API_KEY"]
    if api_key_env:
        pass_keys.append(api_key_env)
    for k in sorted((settings.gbench_env or {}).keys()):
        ks = str(k or "").strip()
        # Do not downgrade bubblewrap inside Linux Docker just because macOS host opted into GBENCH_SANDBOX=none
        if ks == "GBENCH_SANDBOX" and str(env.get(ks) or "").strip().lower() == "none":
            continue
        if ks and ks not in pass_keys:
            pass_keys.append(ks)
    for k in pass_keys:
        if k in env and str(env[k]).strip():
            cmd += ["-e", k]

    rewritten = _rewrite_cli_argv_for_container(
        cli_argv,
        local_tokenizer_host=local_tok_path,
        plugin_mounts=plugin_mounts,
    )
    cmd += [img, *rewritten]
    return cmd, cname


def stop_container(name: str, timeout: float = 10.0) -> None:
    """Force-remove a running `gbench` container on cancellation."""
    if not name or not shutil.which("docker"):
        return
    try:
        subprocess.run(
            ["docker", "rm", "-f", name],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass
