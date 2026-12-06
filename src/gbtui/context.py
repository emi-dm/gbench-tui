"""Single-call live environment snapshot for AI coding agents (`gbt context` / MCP `get_environment`).

Returns in one structured payload (without blind port scanning or autodiscovery):
- Host hardware (GPU / Apple Silicon Metal / available RAM)
- Docker daemon availability & version (needed for Docker-sandboxed Coding suites)
- Runtime checks (`transformers`, `bubblewrap` / `GBENCH_SANDBOX`, macOS Linux-only suite notes)
- Explicitly saved endpoints enriched with live reachability & `--tokenizer` readiness
- All built-in + custom `gbench` presets with exact steps & platform/Docker notes
- Structured protocol so agents ask the user for `base_url`, `model` (`model-id`), optional `api_key_env`,
  and `tokenizer` (only needed when `model` is not a Hugging Face `org/model` repo ID or local path)
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from gbench.web.cli_contract import hardware_snapshot

from . import catalog, config, docker_runtime, jobs, runner, servers, sysmem

LINUX_ONLY_SUITES: tuple[str, ...] = ("cruxeval", "lcb")


def docker_status(timeout: float = 2.0) -> dict[str, Any]:
    """Check whether Docker CLI is installed and the Docker daemon is currently reachable."""
    bin_path = shutil.which("docker")
    if not bin_path:
        return {"installed": False, "running": False, "version": "", "binary": ""}
    try:
        p = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        ver = (p.stdout or "").strip().splitlines()[0].strip() if p.returncode == 0 and (p.stdout or "").strip() else ""
        return {
            "installed": True,
            "running": p.returncode == 0,
            "version": ver,
            "binary": bin_path,
        }
    except (OSError, subprocess.SubprocessError):
        return {"installed": True, "running": False, "version": "", "binary": bin_path}


def list_presets(settings: config.Settings | None = None) -> list[dict[str, Any]]:
    """Return all built-in and custom presets with exact steps, Docker & platform requirements."""
    s = settings or config.load()
    cat_suites = {x["name"]: x for x in (catalog.load().get("suites") or [])}
    is_macos = sys.platform == "darwin"
    out: list[dict[str, Any]] = []
    for name, p in s.all_presets().items():
        steps = list(p.get("steps") or [])
        all_evals: list[str] = []
        requires_docker = False
        linux_only_hits: list[str] = []
        for st in steps:
            if st.get("tier") == "evals":
                evs = list(st.get("evals") or s.run.evals)
                all_evals.extend(evs)
                for ev in evs:
                    if cat_suites.get(ev, {}).get("sandboxed"):
                        requires_docker = True
                    if ev.lower() in LINUX_ONLY_SUITES and ev not in linux_only_hits:
                        linux_only_hits.append(ev)
        notes: list[str] = []
        if is_macos and linux_only_hits:
            notes.append(
                f"On macOS host, {', '.join(linux_only_hits)} require Linux prctl/bubblewrap (INFRA REQUIRED). "
                f"Run `gbt docker build` once and pass `--runtime docker` (or `--runtime auto`) to execute them in the Linux gbench container."
            )
        out.append({
            "name": name,
            "label": str(p.get("label") or name),
            "desc": str(p.get("desc") or ""),
            "steps": steps,
            "evals": all_evals,
            "requires_docker": requires_docker,
            "platform_compatible": not (is_macos and bool(linux_only_hits)),
            "platform_notes": notes,
        })
    return out


def _hardware_summary() -> dict[str, Any]:
    try:
        hw = dict(hardware_snapshot())
    except Exception:  # noqa: BLE001
        hw = {}
    gpus = hw.get("gpu_inventory") or []
    apple_gpu = None if gpus else sysmem.host_gpu_info()
    tot_b = sysmem.total_bytes()
    avail_b = sysmem.available_bytes()
    return {
        "hostname": hw.get("hostname") or "",
        "gpu_count": len(gpus) if gpus else (1 if apple_gpu else 0),
        "gpu_summary": (
            f"{len(gpus)} GPU(s): {hw.get('gpu_model')}"
            if gpus
            else (apple_gpu["summary"] if apple_gpu else "none detected (CPU / remote)")
        ),
        "total_ram_gib": round(tot_b / sysmem.GB, 1) if tot_b > 0 else 0.0,
        "available_ram_gib": round(avail_b / sysmem.GB, 1) if avail_b > 0 else 0.0,
    }


hardware_summary = _hardware_summary


def get_environment_context(
    settings: config.Settings | None = None,
    *,
    timeout: float = 0.8,
) -> dict[str, Any]:
    """Build a complete one-shot environment snapshot without blind port autodiscovery."""
    s = settings or config.load()
    dk = docker_status(timeout=max(1.5, timeout * 2))
    gbench_img = docker_runtime.effective_image(s)
    img_info = docker_runtime.image_info(gbench_img, timeout=timeout) if dk["running"] else {"exists": False, "image": gbench_img}
    dk["gbench_image"] = gbench_img
    dk["gbench_image_ready"] = bool(img_info.get("exists"))
    hw = _hardware_summary()

    # Probe ONLY explicitly saved endpoints (zero blind port scanning)
    probe_cache: dict[str, dict[str, Any]] = {}
    endpoints_out: list[dict[str, Any]] = []
    for ep in s.endpoints:
        url_key = ep.base_url.rstrip("/")
        if url_key not in probe_cache:
            probe_cache[url_key] = servers.probe(ep, timeout=timeout)
        pr = probe_cache[url_key]
        reachable = bool(pr.get("ok"))
        latency_ms = int(pr.get("latency_ms") or 0) if reachable else None
        probe_err = str(pr.get("error") or "")

        has_local_gguf = bool(ep.gguf and Path(ep.gguf).expanduser().is_file())
        if reachable:
            ep_status = "up"
        elif has_local_gguf:
            ep_status = "auto_start_gguf"
        else:
            ep_status = "offline"

        eff_tok = runner.effective_tokenizer(ep)
        tok_path_err = runner.validate_tokenizer_path(eff_tok) if eff_tok else ""
        suggested_tok = "" if eff_tok else runner.suggest_local_tokenizer(ep.model)
        hf_tok_warn = "" if tok_path_err else runner.gated_tokenizer_warning(ep, s)
        blockers: list[str] = []
        if not eff_tok:
            hint = f" (local HF cache match: `{suggested_tok}`)" if suggested_tok else ""
            blockers.append(
                f"missing --tokenizer (required by gbench when model-id is not a Hugging Face org/model){hint}"
            )
        elif tok_path_err:
            blockers.append(tok_path_err)
        if ep_status == "offline":
            blockers.append(f"endpoint unreachable ({probe_err or ep.base_url})")
        elif ep_status == "auto_start_gguf" and not servers.llama_installed():
            blockers.append("`llama-server` binary not found in PATH")

        ready = (len(blockers) == 0)
        endpoints_out.append({
            "name": ep.name,
            "active": ep.name == s.active,
            "provider": ep.provider_key,
            "base_url": ep.base_url,
            "model": ep.model,
            "api_key_env": ep.api_key_env,
            "quant": ep.effective_quant,
            "gguf": ep.gguf,
            "ctx": ep.ctx,
            "est_mem_gb": ep.est_mem_gb,
            "effective_tokenizer": eff_tok,
            "tokenizer_trust_remote_code": bool(ep.tokenizer_trust_remote_code),
            "suggested_tokenizer": suggested_tok,
            "hf_token_warning": hf_tok_warn,
            "status": ep_status,
            "reachable": reachable,
            "latency_ms": latency_ms,
            "ready_for_gbench": ready,
            "missing_requirements": blockers,
        })

    presets = list_presets(s)
    has_transformers = importlib.util.find_spec("transformers") is not None
    has_bwrap = shutil.which("bwrap") is not None
    eff_sandbox = str(
        (s.gbench_env or {}).get("GBENCH_SANDBOX")
        or os.environ.get("GBENCH_SANDBOX")
        or "required"
    ).strip().lower()
    is_macos = sys.platform == "darwin"

    pending_count = len(jobs.list_pending_approvals())
    return {
        "hardware": hw,
        "docker": dk,
        "runtime": {
            "platform": sys.platform,
            "transformers_installed": has_transformers,
            "bwrap_available": has_bwrap,
            "gbench_sandbox": eff_sandbox,
            "sandbox_ready": has_bwrap or eff_sandbox == "none",
            "linux_only_suites": list(LINUX_ONLY_SUITES) if is_macos else [],
        },
        "active_endpoint": s.active,
        "endpoints": endpoints_out,
        "presets": presets,
        "pending_approvals": pending_count,
        "summary": {
            "total_endpoints": len(endpoints_out),
            "ready_endpoints": [e["name"] for e in endpoints_out if e["ready_for_gbench"]],
            "needs_tokenizer_endpoints": [e["name"] for e in endpoints_out if not e["effective_tokenizer"]],
            "gated_tokenizer_warnings": [e["name"] for e in endpoints_out if e["hf_token_warning"]],
            "pending_approvals": pending_count,
        },
        "agent_guidance": {
            "ask_before_running": True,
            "explicit_endpoint_mode": True,
            "protocol": [
                "Ask the user for the target endpoint (`base_url`), `model` (model-id), optional `api_key_env` (if authentication is needed), and which preset or eval suites to run — OR let them pick one of their explicitly saved `endpoints`.",
                "Never scan ports or silently fall back to `active_endpoint` unless the user explicitly requested it.",
                "You can run directly ad-hoc without saving to config.json: `gbt run --base-url <url> --model <id> [--api-key-env <VAR>] [--tokenizer <hf_id>] ...` (or save a reusable alias with `gbt endpoint add <name> --base-url ... --model ...`).",
                "If `model` is already a valid Hugging Face `org/model` repo ID (or local tokenizer directory), `--tokenizer` is not needed. Only ask for `--tokenizer` when `model` is an opaque local alias (like an Ollama tag `lfm3:1.7b-nvfp4`), because `gbench --remote-endpoint` requires it.",
                "On macOS, `cruxeval`, `lcb`, `nestful`, and `acebench` require Linux `prctl`/bubblewrap on host; run `gbt docker build` once and pass `--runtime docker` (or `--runtime auto`) to execute them inside the Linux `gbench` container against your native Mac inference server.",
            ],
        },
    }

