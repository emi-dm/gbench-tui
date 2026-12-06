"""Upstream `gbench` JobSpec planner (`gbt plan`) & spec loader (`gbt run --spec`).

Builds directly on `gbench.web.schemas.JobSpec` and `gbench.web.cli_contract`
(`validate_job_spec`, `build_argv`, `run_dry_run`, `planned_per_task_network_suites`,
`SANDBOXED_SUITES`), enriching them with request-count estimation, duration estimation,
`hf-mem` memory fit, Docker/bubblewrap/network requirement checks, and approval policy evaluation.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from gbench.runners.eval_suites import SANDBOXED_SUITES, resolve_suite_name
from gbench.utils.redaction import redact_secrets
from gbench.web.cli_contract import (
    build_argv,
    planned_per_task_network_suites,
    run_dry_run,
    validate_job_spec,
)
from gbench.web.schemas import JobSpec
from pydantic import ValidationError

from . import catalog, config, context as CTX, docker_runtime, mem_estimate, policy, results as R, runner, sysmem

LINUX_ONLY_BWRAP_SUITES = frozenset({"cruxeval", "lcb", "livecodebench", "nestful", "acebench"})


def load_job_spec_data(spec_source: str) -> dict[str, Any]:
    """Load raw JSON dict for a JobSpec from a file path or `-` (stdin)."""
    if spec_source == "-":
        raw_text = sys.stdin.read()
    else:
        p = Path(spec_source).expanduser()
        if not p.is_file():
            raise FileNotFoundError(f"JobSpec file not found: {p}")
        raw_text = p.read_text(encoding="utf-8")
    try:
        data = json.loads(raw_text)
    except ValueError as exc:
        raise ValueError(f"Invalid JSON in JobSpec ({spec_source}): {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("JobSpec JSON must be an object.")
    return data


def parse_job_spec(raw: dict[str, Any]) -> tuple[JobSpec | None, list[str]]:
    """Validate raw dict into upstream `gbench.web.schemas.JobSpec` + `validate_job_spec()`."""
    try:
        spec = JobSpec.model_validate(raw)
    except ValidationError as exc:
        errs = [f"{'.'.join(str(x) for x in e.get('loc', ()))}: {e.get('msg', '')}" for e in exc.errors()]
        return None, errs
    cli_errs = list(validate_job_spec(spec))
    return spec, cli_errs


def _expand_eval_names(spec: JobSpec) -> list[str]:
    if spec.mode != "evals" and not spec.evals_only and not spec.evals:
        return []
    raw = [sub.strip().lower() for item in (spec.evals or []) for sub in item.split(",") if sub.strip()]
    if not raw:
        raw = ["gsm8k"]
    resolved: list[str] = []
    for name in raw:
        if name == "all":
            resolved.append("all")
            continue
        try:
            resolved.append(resolve_suite_name(name))
        except ValueError:
            resolved.append(name)
    return list(dict.fromkeys(resolved))


def _suite_requirements(
    spec: JobSpec,
    suites: list[str],
    *,
    runtime: str = "auto",
    settings: config.Settings | None = None,
) -> dict[str, Any]:
    cat = catalog.load()
    by_name = {str(s.get("name") or "").lower(): s for s in (cat.get("suites") or [])}
    docker_suites: list[str] = []
    bwrap_suites: list[str] = []
    net_suites = list(planned_per_task_network_suites(spec))

    for name in suites:
        info = by_name.get(name, {})
        needs = [str(n).lower() for n in (info.get("needs") or [])]
        if name in LINUX_ONLY_BWRAP_SUITES:
            bwrap_suites.append(name)
        if name in SANDBOXED_SUITES or any("docker" in n for n in needs):
            if name not in LINUX_ONLY_BWRAP_SUITES:
                docker_suites.append(name)
        if any("net" in n or "internet" in n for n in needs) and name not in net_suites:
            net_suites.append(name)

    docker_info = CTX.docker_status()
    bwrap_avail = shutil.which("bwrap") is not None
    tier = "preflight" if spec.preflight else ("evals" if (spec.mode == "evals" or spec.evals_only or suites) else spec.mode)
    use_docker, _ = docker_runtime.resolve_runtime(runtime, tier, suites, settings)
    gbench_img = docker_runtime.effective_image(settings)
    gbench_img_ready = docker_runtime.image_info(gbench_img).get("exists", False) if (use_docker and docker_info["running"]) else False

    warnings: list[str] = []
    if use_docker:
        if not docker_info["running"]:
            warnings.append("Docker runtime requested, but Docker daemon is not running.")
        elif not gbench_img_ready:
            warnings.append(f"Docker image `{gbench_img}` is not built yet. Run `gbt docker build` first.")
        if docker_suites:
            warnings.append(
                f"Suite(s) {', '.join(sorted(set(docker_suites)))} launch their own Docker containers and should run with `--runtime host` (or `--runtime auto`), not nested inside `--runtime docker`."
            )
    elif sys.platform == "darwin" and bwrap_suites:
        warnings.append(
            f"On macOS host, {', '.join(sorted(set(bwrap_suites)))} require Linux prctl/bubblewrap and report INFRA REQUIRED. "
            f"Run `gbt docker build` and pass `--runtime docker` (or `--runtime auto`) to execute them in the Linux gbench container."
        )
    if docker_suites and not docker_info["running"]:
        warnings.append(
            f"Suite(s) {', '.join(sorted(set(docker_suites)))} require Docker, but Docker daemon is not running."
        )

    return {
        "suites": suites,
        "docker_suites": sorted(set(docker_suites)),
        "bubblewrap_suites": sorted(set(bwrap_suites)),
        "network_suites": sorted(set(net_suites)),
        "docker_running": bool(docker_info["running"]),
        "bwrap_available": bool(bwrap_avail),
        "runtime": "docker" if use_docker else "host",
        "gbench_docker_image": gbench_img,
        "gbench_docker_image_ready": bool(gbench_img_ready),
        "platform": sys.platform,
        "platform_warnings": warnings,
    }


def _estimate_requests(spec: JobSpec, suites: list[str]) -> int:
    if spec.preflight:
        return 0
    if spec.mode == "golden" or spec.golden_only:
        return len(spec.golden_tasks) if spec.golden_tasks else 16
    if spec.mode == "performance":
        if spec.personal:
            return 12
        return 30
    if spec.mode == "quality" or spec.quality_only:
        return max(1, len(spec.scenarios) if spec.scenarios else 8) * 4
    n_suites = max(1, len(suites))
    per_suite = int(spec.eval_limit) if spec.eval_limit else 100
    attempts = int(spec.attempt_count) if spec.attempt_count else 1
    return n_suites * per_suite * attempts


def _estimate_memory_fit(spec: JobSpec, settings: config.Settings) -> dict[str, Any]:
    total_b = sysmem.total_bytes()
    avail_b = sysmem.available_bytes()
    total_gib = (total_b / sysmem.GB) if total_b else 0.0
    avail_gib = (avail_b / sysmem.GB) if avail_b else 0.0
    gpu = sysmem.host_gpu_info()
    target_mem_gib = total_gib
    if gpu and isinstance(gpu.get("vram_gib"), (int, float)) and gpu["vram_gib"] > 0:
        target_mem_gib = float(gpu["vram_gib"])

    # Match saved endpoint first for cached est_mem_gb / ctx
    model_id = (spec.models[0] if spec.models else "") or (spec.served_model_id or "")
    ep = None
    for cand in settings.endpoints:
        if (spec.remote_endpoint and cand.base_url.rstrip("/") == spec.remote_endpoint.rstrip("/") and cand.model == model_id) or (
            cand.model == model_id and model_id
        ):
            ep = cand
            break

    est_gib: float | None = None
    source = "unavailable"
    notes: list[str] = []
    if ep is not None and ep.est_mem_gb and ep.est_mem_gb > 0:
        est_gib = round(float(ep.est_mem_gb), 2)
        source = "cached_endpoint"
    else:
        hf_target = spec.tokenizer or (model_id if runner.is_valid_hf_repo_id(model_id) else "")
        if hf_target and runner.is_valid_hf_repo_id(hf_target):
            try:
                rep = mem_estimate.estimate_model(
                    hf_target,
                    max_model_len=spec.max_model_len or (ep.ctx if ep else 8192),
                    batch_size=1,
                )
                est_gib = round(float(rep.total_gib), 2) if rep.total_gib is not None else None
                source = "hf-mem"
            except Exception as exc:  # noqa: BLE001
                notes.append(f"hf-mem skipped: {exc}")

    fits: bool | None = None
    pct: float | None = None
    if est_gib is not None and target_mem_gib and target_mem_gib > 0:
        pct = round(100.0 * est_gib / target_mem_gib, 1)
        fits = est_gib <= target_mem_gib * 0.85

    return {
        "estimated_gib": est_gib,
        "host_total_gib": round(total_gib, 2) if total_gib else None,
        "host_available_gib": round(avail_gib, 2) if avail_gib else None,
        "fits": fits,
        "mem_pct": pct,
        "source": source,
        "notes": notes,
    }


def plan_job_spec(
    spec: JobSpec,
    settings: config.Settings,
    *,
    origin: str = "cli",
    with_dry_run: bool = False,
    dry_run_timeout_s: int = 30,
    results_dir: Path | None = None,
    runtime: str = "auto",
) -> dict[str, Any]:
    """Validate `JobSpec` and produce an execution plan with requests, duration, memory fit, requirements & policy."""
    val_errors = list(validate_job_spec(spec))
    argv = build_argv(spec)
    suites = _expand_eval_names(spec)
    req_count = _estimate_requests(spec, suites)
    reqs = _suite_requirements(spec, suites, runtime=runtime, settings=settings)

    # Duration estimate from prior local runs or conservative baseline (35 tok/s)
    res_dir = results_dir or settings.results_path
    prior_runs = R.load_runs(res_dir)
    r_spec = runner.run_spec_from_job_spec(spec, settings, runtime=runtime)
    est_s, est_src = runner.estimate_duration_seconds(r_spec, prior_runs)
    if est_s is None and req_count > 0:
        avg_tok = min(int(spec.max_output_tokens or 1024), 600 if spec.eval_thinking else 320)
        conc = max(1, int(spec.eval_concurrency or 2))
        est_s = round((req_count * avg_tok) / (35.0 * max(1.0, conc * 0.75)) + 10.0, 1)
        est_src = "heuristic (35 tok/s baseline)"
    elif est_s is None:
        est_s = 5.0
        est_src = "preflight (0 model calls)"

    mem_fit = _estimate_memory_fit(spec, settings)
    pol_res = policy.evaluate_policy(
        origin=origin,
        suites=suites,
        docker_suites=reqs["docker_suites"],
        network_suites=reqs["network_suites"],
        estimated_duration_s=est_s,
        dry_run=bool(spec.preflight),
        tier=r_spec.tier,
    )

    dry_res: dict[str, Any] | None = None
    if with_dry_run and not val_errors:
        try:
            dry_res = asyncio.run(run_dry_run(spec, timeout_s=dry_run_timeout_s))
        except RuntimeError:
            # Already inside an event loop (e.g. async host); fall back to sync probe
            dry_res = runner.run_probe(r_spec, settings, flag="--dry-run", timeout_s=dry_run_timeout_s)

    valid = (len(val_errors) == 0) and (dry_res is None or bool(dry_res.get("ok", True)))
    compact_spec = spec.model_dump(exclude_none=True, exclude_defaults=True)
    compact_spec.setdefault("mode", spec.mode)
    if spec.models:
        compact_spec.setdefault("models", list(spec.models))
    if spec.evals:
        compact_spec.setdefault("evals", list(spec.evals))
    return {
        "valid": valid,
        "validation_errors": val_errors,
        "job_spec": redact_secrets(compact_spec),
        "argv": argv,
        "request_count": req_count,
        "estimated_duration_s": est_s,
        "estimated_duration_source": est_src,
        "memory_fit": mem_fit,
        "requirements": reqs,
        "policy": pol_res,
        "dry_run": dry_res,
    }
