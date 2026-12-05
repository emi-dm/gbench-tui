"""Hardware-, memory-, `gbench`-, and Harness-Lens-aware local model recommender (`gbt recommend`).

Intersects four empirical signals owned by `gbench-tui`:
1. Host GPU / Apple Silicon unified memory (`hardware_snapshot`, `sysmem`)
2. Memory fit at requested context length (`hf-mem` / cached `est_mem_gb` / local GGUF size fallback)
3. Verbatim local `gbench` accuracy scores & inference speed (`decode tok/s`, `TTFT`)
4. Coding-agent harness specifications & compatibility (`Harness Lens`)

Never fabricates or alters `gbench` scores; unbenchmarked endpoints are clearly labeled with
suggested `gbt run` / `gbt arena` commands to measure them empirically.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from gbench.web.cli_contract import hardware_snapshot

from . import catalog, config, harness_lens as HL, leaderboard, mem_estimate, results as R, sysmem


def _detect_memory_budget() -> dict[str, Any]:
    """Determine total accelerator / unified memory budget on this host."""
    try:
        hw = dict(hardware_snapshot())
    except Exception:  # noqa: BLE001
        hw = {}
    gpus = hw.get("gpu_inventory") or []
    apple_gpu = None if gpus else sysmem.host_gpu_info()
    total_ram_gib = round(sysmem.total_bytes() / sysmem.GB, 2) if sysmem.total_bytes() > 0 else 0.0

    budget_gib: float | None = None
    source = "host_ram"
    summary = f"{total_ram_gib:.1f} GiB host RAM" if total_ram_gib else "unknown memory"

    if gpus:
        vram_sum = 0.0
        for g in gpus:
            if not isinstance(g, dict):
                continue
            for k in ("memory_total_gb", "vram_gb", "memory_gb"):
                if g.get(k):
                    vram_sum += float(g[k])
                    break
            else:
                for k in ("memory_total_mb", "vram_mb", "memory_mb"):
                    if g.get(k):
                        vram_sum += float(g[k]) / 1024.0
                        break
        if vram_sum > 0:
            budget_gib = round(vram_sum, 2)
            source = "gpu_vram"
            summary = f"{len(gpus)} GPU(s) ({hw.get('gpu_model') or 'GPU'}) · {budget_gib:.1f} GiB VRAM"
    if budget_gib is None and apple_gpu and apple_gpu.get("unified_memory_gib"):
        budget_gib = float(apple_gpu["unified_memory_gib"])
        source = "apple_unified_memory"
        summary = str(apple_gpu.get("summary") or f"{budget_gib:.1f} GiB Unified Memory")
    if budget_gib is None and total_ram_gib > 0:
        budget_gib = total_ram_gib
        source = "host_ram"
        summary = f"{total_ram_gib:.1f} GiB Host RAM"

    return {
        "budget_gib": budget_gib,
        "source": source,
        "summary": summary,
        "gpu_count": len(gpus) if gpus else (1 if apple_gpu else 0),
        "gpu_model": hw.get("gpu_model") or (apple_gpu["name"] if apple_gpu else ""),
    }


def _estimate_mem_gib(
    ep: config.Endpoint,
    *,
    ctx: int,
    kv_cache_dtype: str = "auto",
    budget_gib: float | None = None,
    allow_remote_hf: bool = False,
) -> tuple[float | None, str]:
    """Return `(estimated_gib, source_label)` without downloading weights or crashing offline."""
    if ep.est_mem_gb and ep.est_mem_gb > 0:
        return (round(float(ep.est_mem_gb), 2), "cached_hf_mem")
    if ep.gguf and Path(ep.gguf).expanduser().is_file():
        try:
            gpu_str = f"{budget_gib:.0f}GiB" if budget_gib else None
            rep = mem_estimate.estimate_model(
                str(Path(ep.gguf).expanduser()),
                max_model_len=ctx,
                kv_cache_dtype=kv_cache_dtype,
                gpu_memory=gpu_str,
                lora_path=ep.lora or "",
            )
            return (rep.total_gib, "hf_mem_gguf")
        except Exception:  # noqa: BLE001
            # Lightweight local fallback: GGUF file size + LoRA size + ~15% KV/runtime overhead
            sz = Path(ep.gguf).expanduser().stat().st_size
            if ep.lora and Path(ep.lora).expanduser().is_file():
                sz += Path(ep.lora).expanduser().stat().st_size
            return (round((sz * 1.15) / sysmem.GB, 2), "gguf_filesize_heuristic")
    if allow_remote_hf and ("/" in (ep.tokenizer or ep.model or "")):
        try:
            rep = mem_estimate.estimate_endpoint(ep, kv_cache_dtype=kv_cache_dtype)
            return (rep.total_gib, "hf_mem_hub")
        except Exception:  # noqa: BLE001
            pass
    return (None, "unknown")


def _match_lb_row(ep: config.Endpoint, lb_models: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Match a configured endpoint to its latest verbatim leaderboard row."""
    ep_name = ep.name.lower()
    ep_base = ep.base_model.lower()
    ep_q = ep.effective_quant.lower()
    ep_ad = (ep.effective_adapter or "").lower()
    name_base_raw, name_q_raw = config.split_model_quant(ep.name, ep.quant)
    name_base = name_base_raw.lower()
    name_q = (name_q_raw or ep.effective_quant).lower()

    # Exact endpoint/model name match first
    for row in lb_models:
        if str(row.get("model") or "").lower() == ep_name:
            return row
    # Structured (base_model, quant, adapter) match against either ep.base_model or ep.name
    for row in lb_models:
        r_base = str(row.get("base_model") or "").lower()
        r_q = str(row.get("quant") or "").lower()
        r_ad = str(row.get("raw_adapter") or row.get("adapter") or "").lower()
        if r_ad == "base":
            r_ad = ""
        if r_ad != ep_ad:
            continue
        if r_base and r_base == ep_base and r_q == ep_q:
            return row
        if r_base and r_base == name_base and (not name_q or r_q == name_q):
            return row
    return None


def _extract_perf(row: dict[str, Any] | None) -> tuple[float | None, float | None]:
    """Return `(decode_tok_s, ttft_ms)` from a leaderboard row's verbatim perf scores."""
    if not row:
        return (None, None)
    tok_s: float | None = None
    ttft: float | None = None
    for name, sc in (row.get("scores") or {}).items():
        if getattr(sc, "kind", "") != "perf" or getattr(sc, "value", None) is None:
            continue
        low = name.lower()
        unit = str(getattr(sc, "unit", "") or "").lower()
        if tok_s is None and ("tok/s" in unit or "decode" in low):
            tok_s = round(float(sc.value), 2)
        if ttft is None and ("ttft" in low or "ms" in unit):
            ttft = round(float(sc.value), 2)
    return (tok_s, ttft)


def _pillar_suites(pillar: str) -> list[str]:
    if not pillar or pillar.lower() == "all":
        return []
    cat = catalog.load()
    low = pillar.lower()
    return [s["name"] for s in (cat.get("suites") or []) if low in str(s.get("pillar", "")).lower()]


def _mark_pareto(candidates: list[dict[str, Any]]) -> None:
    """Flag candidates on the accuracy-vs-memory Pareto frontier (higher score, lower memory)."""
    scored = [
        c for c in candidates
        if c.get("pillar_score") is not None and c.get("mem_gib") is not None and c.get("fits_memory") is not False
    ]
    for c in candidates:
        c["pareto_optimal"] = False
    for a in scored:
        dominated = False
        for b in scored:
            if b is a:
                continue
            better_or_eq_score = b["pillar_score"] >= a["pillar_score"]
            better_or_eq_mem = b["mem_gib"] <= a["mem_gib"]
            strictly_better = (b["pillar_score"] > a["pillar_score"]) or (b["mem_gib"] < a["mem_gib"])
            if better_or_eq_score and better_or_eq_mem and strictly_better:
                dominated = True
                break
        if not dominated:
            a["pareto_optimal"] = True


def emit_harness_config(candidate: dict[str, Any], harness: str = "") -> dict[str, Any]:
    """Emit a ready-to-paste, secret-free provider config snippet for the recommended endpoint."""
    hid = HL.resolve_harness_id(harness) or str(harness or "").strip().lower() or "openai-compatible"
    base_url = str(candidate.get("base_url") or "http://127.0.0.1:8080/v1")
    model_id = str(candidate.get("model_id") or candidate.get("model") or candidate.get("endpoint") or "local-model")
    api_key_env = str(candidate.get("api_key_env") or "OPENAI_API_KEY")
    ctx = int(candidate.get("ctx") or 32768)
    name = str(candidate.get("endpoint") or candidate.get("model") or "gbench-local")

    if hid == "claude-code":
        # Claude Code supports Anthropic-compatible local gateways (Ollama >=0.14 / llama-server proxy)
        anthropic_base = base_url[:-3] if base_url.endswith("/v1") else base_url
        snippet = (
            f"# Wire {name} into Claude Code (never commit literal keys)\n"
            f"export ANTHROPIC_BASE_URL={anthropic_base!r}\n"
            f"export ANTHROPIC_MODEL={model_id!r}\n"
            f"export ANTHROPIC_AUTH_TOKEN=\"${{{api_key_env}:-local}}\"\n"
            "claude\n"
        )
        return {"harness": "claude-code", "format": "shell", "target_file": "shell environment", "snippet": snippet}

    if hid == "opencode":
        cfg = {
            "$schema": "https://opencode.ai/config.json",
            "provider": {
                "gbench-local": {
                    "npm": "@ai-sdk/openai-compatible",
                    "name": f"gbench ({name})",
                    "options": {
                        "baseURL": base_url,
                        "apiKey": f"{{env:{api_key_env}}}",
                    },
                    "models": {
                        model_id: {
                            "name": name,
                            "limit": {"context": ctx, "output": 8192},
                        },
                    },
                },
            },
            "model": f"gbench-local/{model_id}",
        }
        return {
            "harness": "opencode",
            "format": "json",
            "target_file": "opencode.json",
            "snippet": json.dumps(cfg, indent=2),
        }

    if hid == "codex":
        snippet = (
            "# ~/.codex/config.toml\n"
            f'model = "{model_id}"\n'
            'model_provider = "gbench_local"\n\n'
            "[model_providers.gbench_local]\n"
            f'name = "gbench ({name})"\n'
            f'base_url = "{base_url}"\n'
            f'env_key = "{api_key_env}"\n'
        )
        return {"harness": "codex", "format": "toml", "target_file": "~/.codex/config.toml", "snippet": snippet}

    if hid == "aider":
        snippet = (
            "# .aider.conf.yml\n"
            f"model: openai/{model_id}\n"
            f"openai-api-base: {base_url}\n"
            f"# Export {api_key_env} in your shell before running aider\n"
        )
        return {"harness": "aider", "format": "yaml", "target_file": ".aider.conf.yml", "snippet": snippet}

    snippet = (
        f"# Generic OpenAI-compatible local provider config ({hid})\n"
        f"export OPENAI_BASE_URL={base_url!r}\n"
        f"export OPENAI_MODEL={model_id!r}\n"
        f"export OPENAI_API_KEY=\"${{{api_key_env}:-local}}\"\n"
    )
    return {"harness": hid, "format": "shell", "target_file": "shell environment", "snippet": snippet}


def recommend_models(
    settings: config.Settings,
    *,
    harness: str = "",
    pillar: str = "all",
    ctx: int = 32768,
    max_mem_pct: float = 80.0,
    kv_cache_dtype: str = "auto",
    include_unbenchmarked: bool = True,
    allow_remote_hf: bool = False,
    emit_config: bool = False,
    results_dir: Path | None = None,
) -> dict[str, Any]:
    """Rank configured endpoints & benchmarked models by hardware fit, Harness Lens, and verbatim gbench scores."""
    res_dir = results_dir or settings.results_path
    hw = _detect_memory_budget()
    budget_gib = hw["budget_gib"]
    usable_gib = round(budget_gib * (max_mem_pct / 100.0), 2) if budget_gib else None

    hid = HL.resolve_harness_id(harness) if harness else ""
    hprof = HL.load_harness(hid, allow_remote=False) if hid else None

    runs = R.load_runs(res_dir)
    base_lb = leaderboard.build(runs)
    # Resolve pillar case-insensitively against known pillars
    resolved_pillar = "all"
    if pillar and pillar.lower() != "all":
        low = pillar.lower()
        for p_name in base_lb.get("pillars") or []:
            if low in p_name.lower():
                resolved_pillar = p_name
                break
        else:
            # Also check catalog pillars
            for p_name in catalog.load().get("pillars") or []:
                if low in p_name.lower():
                    resolved_pillar = p_name
                    break
            else:
                resolved_pillar = pillar

    lb = leaderboard.filter_pillar(base_lb, resolved_pillar)
    lb_models = lb.get("models") or []
    p_suites = _pillar_suites(resolved_pillar)

    candidates: list[dict[str, Any]] = []
    matched_lb_keys: set[str] = set()

    for ep in settings.endpoints:
        row = _match_lb_row(ep, lb_models)
        if row is not None:
            matched_lb_keys.add(str(row.get("model") or "").lower())
        mem_gib, mem_src = _estimate_mem_gib(
            ep,
            ctx=ctx,
            kv_cache_dtype=kv_cache_dtype,
            budget_gib=budget_gib,
            allow_remote_hf=allow_remote_hf,
        )
        fits_mem: bool | None = None
        mem_pct: float | None = None
        if mem_gib is not None and budget_gib:
            mem_pct = round((mem_gib / budget_gib) * 100.0, 1)
            fits_mem = mem_gib <= (usable_gib or budget_gib) + 1e-6

        compat = HL.compatibility_check(ep, suites=p_suites or settings.run.evals, harness_id=hid or None) if (hid or ep.effective_harness) else None
        ep_hid = HL.resolve_harness_id(ep)
        harness_aligned = bool(hid and ep_hid and ep_hid == hid)
        warnings_list: list[str] = []
        reasons: list[str] = []

        if fits_mem is True:
            reasons.append(f"fits memory ({mem_gib:.1f} GiB / {budget_gib:.1f} GiB = {mem_pct:.0f}%)")
        elif fits_mem is False:
            warnings_list.append(f"exceeds {max_mem_pct:.0f}% memory cap ({mem_gib:.1f} GiB > {usable_gib:.1f} GiB usable)")
        elif mem_gib is not None:
            reasons.append(f"est. memory {mem_gib:.1f} GiB ({mem_src})")

        if compat:
            if compat["warnings"] == 0:
                reasons.append(f"0 Harness Lens warnings for {compat['harness_name'] or hid}")
            else:
                for chk in compat["checks"]:
                    if chk["level"] == "warn":
                        warnings_list.append(chk["title"])
        if harness_aligned:
            reasons.append(f"adapter matches target harness ({hid})")

        p_score = row.get("active_score") if row else None
        overall_score = row.get("gscore") if row else None
        tok_s, ttft_ms = _extract_perf(row)
        benchmarked = p_score is not None or overall_score is not None

        if p_score is not None:
            reasons.insert(0, f"{resolved_pillar} score {p_score:.1f}% ({row.get('n_bench', 0)} bench)")
        elif overall_score is not None:
            reasons.insert(0, f"overall mean {overall_score:.1f}% (no {resolved_pillar} suites yet)")
        else:
            warnings_list.append("unbenchmarked locally")
        if tok_s is not None:
            reasons.append(f"{tok_s:.1f} tok/s decode")

        if not benchmarked and not include_unbenchmarked:
            continue

        candidates.append({
            "endpoint": ep.name,
            "model": row["model"] if row else ep.name,
            "model_id": ep.served_model_id or ep.model or ep.name,
            "base_model": ep.base_model,
            "quant": ep.effective_quant,
            "adapter": ep.effective_adapter or "base",
            "base_url": ep.base_url,
            "api_key_env": ep.api_key_env or "",
            "ctx": ep.ctx or ctx,
            "provider": ep.provider_key,
            "benchmarked": benchmarked,
            "pillar_score": round(float(p_score), 2) if p_score is not None else None,
            "overall_score": round(float(overall_score), 2) if overall_score is not None else None,
            "n_bench": int(row.get("n_bench", 0)) if row else 0,
            "decode_tok_s": tok_s,
            "ttft_ms": ttft_ms,
            "mem_gib": mem_gib,
            "mem_source": mem_src,
            "mem_pct": mem_pct,
            "fits_memory": fits_mem,
            "harness_id": hid or ep_hid,
            "harness_aligned": harness_aligned,
            "harness_warnings": compat["warnings"] if compat else 0,
            "reasons": reasons,
            "warnings": warnings_list,
        })

    # Also include benchmarked leaderboard rows not tied to a saved endpoint
    for row in lb_models:
        if str(row.get("model") or "").lower() in matched_lb_keys:
            continue
        p_score = row.get("active_score")
        overall_score = row.get("gscore")
        tok_s, ttft_ms = _extract_perf(row)
        reasons = []
        if p_score is not None:
            reasons.append(f"{resolved_pillar} score {p_score:.1f}% ({row.get('n_bench', 0)} bench)")
        elif overall_score is not None:
            reasons.append(f"overall mean {overall_score:.1f}%")
        if tok_s is not None:
            reasons.append(f"{tok_s:.1f} tok/s decode")
        candidates.append({
            "endpoint": "",
            "model": row["model"],
            "model_id": row["model"],
            "base_model": row.get("base_model") or row["model"],
            "quant": row.get("quant") or "",
            "adapter": row.get("adapter") or "base",
            "base_url": "",
            "api_key_env": "",
            "ctx": ctx,
            "provider": "history",
            "benchmarked": True,
            "pillar_score": round(float(p_score), 2) if p_score is not None else None,
            "overall_score": round(float(overall_score), 2) if overall_score is not None else None,
            "n_bench": int(row.get("n_bench", 0)),
            "decode_tok_s": tok_s,
            "ttft_ms": ttft_ms,
            "mem_gib": None,
            "mem_source": "unknown",
            "mem_pct": None,
            "fits_memory": None,
            "harness_id": hid,
            "harness_aligned": bool(hid and HL.resolve_harness_id(row.get("adapter") or "") == hid),
            "harness_warnings": 0,
            "reasons": reasons,
            "warnings": ["no saved endpoint in config (from run history)"],
        })

    # Rank: fits_memory (not False) -> benchmarked -> pillar_score -> overall_score -> harness_aligned -> low warnings -> tok/s
    def _rank_key(c: dict[str, Any]) -> tuple:
        fits_rank = 0 if c["fits_memory"] is True else (1 if c["fits_memory"] is None else 2)
        bench_rank = 0 if c["pillar_score"] is not None else (1 if c["overall_score"] is not None else 2)
        p_val = -(c["pillar_score"] if c["pillar_score"] is not None else -1.0)
        o_val = -(c["overall_score"] if c["overall_score"] is not None else -1.0)
        align_rank = 0 if c["harness_aligned"] else 1
        warn_rank = int(c.get("harness_warnings") or 0)
        speed_val = -(c["decode_tok_s"] if c["decode_tok_s"] is not None else 0.0)
        return (fits_rank, bench_rank, p_val, o_val, align_rank, warn_rank, speed_val, c["model"])

    candidates.sort(key=_rank_key)
    for idx, c in enumerate(candidates, start=1):
        c["rank"] = idx
    _mark_pareto(candidates)

    unbenchmarked_eps = [
        c["endpoint"]
        for c in candidates
        if c["endpoint"] and not c["benchmarked"] and c["fits_memory"] is not False
    ]
    suggested_cmd = ""
    if unbenchmarked_eps:
        preset = "coding" if "coding" in resolved_pillar.lower() else "smoke"
        if len(unbenchmarked_eps) == 1:
            suggested_cmd = f"gbt run --endpoint {unbenchmarked_eps[0]} --preset {preset}"
        else:
            suggested_cmd = f"gbt arena --preset {preset} --endpoints {' '.join(unbenchmarked_eps[:5])}"

    winner = next((c for c in candidates if c["fits_memory"] is not False), candidates[0] if candidates else None)
    emitted = emit_harness_config(winner, harness=hid or harness) if (emit_config and winner) else None

    return {
        "hardware": hw,
        "usable_gib": usable_gib,
        "max_mem_pct": max_mem_pct,
        "ctx": ctx,
        "pillar": resolved_pillar,
        "harness": {
            "id": hid,
            "name": hprof["name"] if hprof else "",
            "tools": ((hprof.get("dimensions") or {}).get("tools") or {}).get("headline", "") if hprof else "",
            "edit_format": ((hprof.get("dimensions") or {}).get("edit_format") or {}).get("headline", "") if hprof else "",
        } if hid else None,
        "recommended": winner,
        "candidates": candidates,
        "unbenchmarked_endpoints": unbenchmarked_eps,
        "suggested_benchmark_cmd": suggested_cmd,
        "emitted_config": emitted,
    }
