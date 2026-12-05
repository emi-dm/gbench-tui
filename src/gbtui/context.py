"""Single-call live environment snapshot for AI coding agents (`gbt context` / MCP `get_environment`).

Eliminates blind port probing and silent default-endpoint mistakes by returning in one structured payload:
- Host hardware (GPU / Apple Silicon Metal / available RAM)
- Docker daemon availability & version (needed for sandboxed Coding suites like lcb/bigcodebench)
- All 5 local inference engines (Ollama MLX/GGUF, llama.cpp/GGUF, Docker Model Runner, LM Studio, vLLM)
- Saved endpoints enriched with live reachability, memory residency, `--tokenizer` readiness & blockers
- All built-in + custom `gbench` presets with exact steps & Docker requirements
- Structured questions so agents ask the user which engine, model & preset/suites they want before running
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

from . import catalog, config, runner, servers, sysmem

ENGINE_CATALOG: tuple[tuple[str, str, str | None, str], ...] = (
    ("ollama", "Ollama (MLX & GGUF)", "ollama", "http://127.0.0.1:11434/v1"),
    ("llama.cpp", "llama.cpp (`llama-server` / local GGUF + LoRA)", "llama-server", "http://127.0.0.1:8080/v1"),
    ("docker-model-runner", "Docker Model Runner", "docker", "http://127.0.0.1:12434/engines/v1"),
    ("lm-studio", "LM Studio", "lms", "http://127.0.0.1:1234/v1"),
    ("vllm", "vLLM", "vllm", "http://127.0.0.1:8000/v1"),
)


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
    """Return all built-in and custom presets with exact steps and Docker sandbox requirements."""
    s = settings or config.load()
    cat_suites = {x["name"]: x for x in (catalog.load().get("suites") or [])}
    out: list[dict[str, Any]] = []
    for name, p in s.all_presets().items():
        steps = list(p.get("steps") or [])
        all_evals: list[str] = []
        requires_docker = False
        for st in steps:
            if st.get("tier") == "evals":
                evs = list(st.get("evals") or s.run.evals)
                all_evals.extend(evs)
                for ev in evs:
                    if cat_suites.get(ev, {}).get("sandboxed"):
                        requires_docker = True
        out.append({
            "name": name,
            "label": str(p.get("label") or name),
            "desc": str(p.get("desc") or ""),
            "steps": steps,
            "evals": all_evals,
            "requires_docker": requires_docker,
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


def get_environment_context(
    settings: config.Settings | None = None,
    *,
    timeout: float = 0.8,
) -> dict[str, Any]:
    """Build a complete one-shot live environment snapshot for agents and users."""
    s = settings or config.load()
    found = servers.discover_local(timeout=timeout)
    dk = docker_status(timeout=max(1.5, timeout * 2))
    hw = _hardware_summary()
    loaded_map = servers.loaded_models_snapshot(s.endpoints, timeout=max(1.0, timeout))

    # Index live discovered servers by canonical provider key
    found_by_pk: dict[str, list[dict[str, Any]]] = {}
    for item in found:
        pk = servers.canonical_provider_kind(item.get("kind", ""))
        found_by_pk.setdefault(pk, []).append(item)

    # Probe endpoints whose provider isn't already confirmed by discover_local (or unique base_url)
    live_urls: dict[str, dict[str, Any]] = {}
    for item in found:
        live_urls[str(item.get("base_url") or "").rstrip("/")] = item

    # Build structured engine inventory
    engines: list[dict[str, Any]] = []
    for eid, label, cli_bin, default_url in ENGINE_CATALOG:
        hits = found_by_pk.get(eid, [])
        eps_for_eng = [e for e in s.endpoints if e.provider_key == eid]
        bin_path = shutil.which(cli_bin) if cli_bin else None
        discovered_models: list[str] = []
        mlx_models: list[str] = []
        gguf_models: list[str] = []
        for h in hits:
            details = h.get("model_details") or {}
            for m in h.get("models") or []:
                if m not in discovered_models:
                    discovered_models.append(m)
                runner_kind = str((details.get(m) or {}).get("runner") or "").lower()
                if runner_kind == "mlx" and m not in mlx_models:
                    mlx_models.append(m)
                elif runner_kind and m not in gguf_models:
                    gguf_models.append(m)

        running = bool(hits) or any(
            bool(loaded_map.get(e.name, {}).get("loaded")) for e in eps_for_eng
        )
        gguf_auto_start = [
            e.name for e in eps_for_eng if e.gguf and Path(e.gguf).expanduser().is_file()
        ]
        engines.append({
            "id": eid,
            "label": label,
            "installed": bool(bin_path) or running or bool(eps_for_eng),
            "binary": bin_path or "",
            "running": running,
            "base_url": hits[0]["base_url"] if hits else (eps_for_eng[0].base_url if eps_for_eng else default_url),
            "latency_ms": hits[0].get("latency_ms", 0) if hits else None,
            "discovered_models": discovered_models,
            "mlx_models": mlx_models,
            "gguf_models": gguf_models,
            "configured_endpoints": [e.name for e in eps_for_eng],
            "auto_start_gguf_endpoints": gguf_auto_start,
            "auto_start_supported": eid == "llama.cpp",
        })

    # Include any remote/custom endpoints as an extra engine group if present
    remote_eps = [e for e in s.endpoints if e.provider_key not in {x[0] for x in ENGINE_CATALOG}]
    if remote_eps:
        engines.append({
            "id": "remote",
            "label": "Remote / Custom OpenAI-Compatible APIs",
            "installed": True,
            "binary": "",
            "running": True,
            "base_url": remote_eps[0].base_url,
            "latency_ms": None,
            "discovered_models": [],
            "mlx_models": [],
            "gguf_models": [],
            "configured_endpoints": [e.name for e in remote_eps],
            "auto_start_gguf_endpoints": [],
            "auto_start_supported": False,
        })

    # Enrich every saved endpoint with live reachability & gbench readiness
    probe_cache: dict[str, dict[str, Any]] = {}
    endpoints_out: list[dict[str, Any]] = []
    for ep in s.endpoints:
        url_key = ep.base_url.rstrip("/")
        if url_key in live_urls:
            hit = live_urls[url_key]
            reachable = True
            latency_ms = int(hit.get("latency_ms") or 0)
            probe_err = ""
        else:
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
        blockers: list[str] = []
        if not eff_tok:
            blockers.append(f"missing --tokenizer (fix via `gbt endpoint set {ep.name} --tokenizer <hf_repo>`)")
        if ep_status == "offline":
            blockers.append(f"endpoint unreachable ({probe_err or ep.base_url})")
        elif ep_status == "auto_start_gguf" and not servers.llama_installed():
            blockers.append("`llama-server` binary not found in PATH")

        ready = (len(blockers) == 0)
        load_info = loaded_map.get(ep.name) or {}
        endpoints_out.append({
            "name": ep.name,
            "active": ep.name == s.active,
            "provider": ep.provider_key,
            "base_url": ep.base_url,
            "model": ep.model,
            "quant": ep.effective_quant,
            "adapter": ep.effective_adapter or "base",
            "gguf": ep.gguf,
            "lora": ep.lora,
            "ctx": ep.ctx,
            "est_mem_gb": ep.est_mem_gb,
            "effective_tokenizer": eff_tok,
            "status": ep_status,
            "reachable": reachable,
            "latency_ms": latency_ms,
            "loaded": load_info.get("loaded"),
            "loaded_detail": load_info.get("detail", ""),
            "ready_for_gbench": ready,
            "missing_requirements": blockers,
        })

    presets = list_presets(s)
    running_engines = [e["id"] for e in engines if e["running"]]
    auto_start_engines = [e["id"] for e in engines if not e["running"] and e["auto_start_gguf_endpoints"]]
    has_transformers = importlib.util.find_spec("transformers") is not None
    has_bwrap = shutil.which("bwrap") is not None
    eff_sandbox = str(
        (s.gbench_env or {}).get("GBENCH_SANDBOX")
        or os.environ.get("GBENCH_SANDBOX")
        or "required"
    ).strip().lower()

    return {
        "hardware": hw,
        "docker": dk,
        "runtime": {
            "platform": sys.platform,
            "transformers_installed": has_transformers,
            "bwrap_available": has_bwrap,
            "gbench_sandbox": eff_sandbox,
            "sandbox_ready": has_bwrap or eff_sandbox == "none",
        },
        "engines": engines,
        "active_endpoint": s.active,
        "endpoints": endpoints_out,
        "presets": presets,
        "summary": {
            "running_engines": running_engines,
            "auto_start_engines": auto_start_engines,
            "total_endpoints": len(endpoints_out),
            "ready_endpoints": [e["name"] for e in endpoints_out if e["ready_for_gbench"]],
            "needs_tokenizer_endpoints": [e["name"] for e in endpoints_out if not e["effective_tokenizer"]],
        },
        "agent_guidance": {
            "ask_before_running": True,
            "protocol": [
                "Present the available inference engines (running vs auto-start local GGUFs) and models to the user.",
                "Ask the user which inference engine, model/LoRA, and preset or eval suites they want to run before executing preflight or gbench.",
                "Never silently run against `active_endpoint` unless the user explicitly asked for it.",
                "If the chosen endpoint is listed in `needs_tokenizer_endpoints`, propose the matching Hugging Face repo ID, confirm with the user, and save it via `configure_endpoint` or `gbt endpoint set <name> --tokenizer <hf_id>`.",
                "Use `docker.running` to advise whether sandboxed Coding suites (`lcb`, `bigcodebench`, `swe_bench_*`) can run right now (HTTP-only suites like `cruxeval`, `gsm8k`, `ifeval`, `mmlu_pro`, `bfcl` do not need Docker).",
            ],
        },
    }
