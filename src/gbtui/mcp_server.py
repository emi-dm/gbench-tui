"""Native Model Context Protocol (MCP) stdio server for `gbench-tui` (`gbt mcp`).

Zero-extra-dependency JSON-RPC 2.0 stdio transport exposing:
- 18 typed tools wrapping `gbench-tui`'s core modules (`get_environment`, `configure_env`,
  `estimate_memory`, `list_suites`, `configure_endpoint`, `manage_docker`, `plan_job`, `preflight_run`,
  async `start_run`/`start_arena`, `view_screen`, `get_job_status`/`cancel_job`,
  `inspect_traces`, `compare_runs`, `check_gate`, `query_results_db`, `recommend_model`)
- 5 live JSON resources (`gbt://context`, `gbt://hardware`, `gbt://endpoints`, `gbt://leaderboard`, `gbt://runs/latest`)
- 4 curated workflow prompts (`gbench-smoke`, `gbench-arena`, `gbench-diagnose`, `gbench-gate`)

Every score, trace, comparability check, and metric comes verbatim from `gbench`.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, BinaryIO

import gbench
from gbench.utils.redaction import redact_secrets
from gbench.web.cli_contract import hardware_snapshot

from . import (
    __version__,
    agent_skill,
    catalog,
    compare as CMP,
    config,
    context as CTX,
    db as DB,
    docker_runtime,
    jobs,
    leaderboard,
    mem_estimate,
    metrics,
    planner,
    policy,
    recommend as REC,
    results as R,
    runner,
    sysmem,
    view as V,
)

_SECRET_ENV_RE = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL|AUTH", re.IGNORECASE)

SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2024-11-05"


def _json_dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, default=str)


def _redacted_endpoints(s: config.Settings) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ep in s.endpoints:
        d = asdict(ep)
        d["provider_key"] = ep.provider_key
        d["effective_quant"] = ep.effective_quant
        d["effective_harness"] = ep.effective_harness
        d["active"] = ep.name == s.active
        out.append(redact_secrets(d))
    return out


# ------------------------------------------------------------------------------------------------
# MCP Tool Definitions
# ------------------------------------------------------------------------------------------------
TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_environment",
        "description": (
            "CALL THIS FIRST before running any preflight or benchmark! Returns a complete one-shot environment snapshot "
            "(without blind port scanning): host hardware, Docker daemon status, runtime sandbox readiness, explicitly "
            "saved endpoints & --tokenizer readiness, and all gbench presets with platform notes — so you can ask the "
            "user for base_url, model-id, optional api_key_env, and preset/suites before running."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "timeout": {"type": "number", "default": 0.8, "description": "HTTP probe timeout in seconds for saved endpoints."},
            },
        },
    },
    {
        "name": "configure_env",
        "description": "List, set, or unset non-secret `GBENCH_*` env knobs persisted in config.json (e.g. `GBENCH_SANDBOX=none`, `GBENCH_SCICODE_EVAL_TIMEOUT_S=120`). Refuses KEY/TOKEN/SECRET names.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "set", "unset"], "default": "list"},
                "key": {"type": "string", "description": "Env var name starting with GBENCH_."},
                "value": {"type": "string", "description": "Value when action='set'."},
            },
        },
    },
    {
        "name": "estimate_memory",
        "description": "Estimate weights, KV cache, runtime overhead, and VRAM/RAM fit via hf-mem without downloading full model weights.",
        "inputSchema": {
            "type": "object",
            "required": ["target"],
            "properties": {
                "target": {"type": "string", "description": "Saved endpoint name, Hugging Face repo ID (org/name), or local .gguf path."},
                "ctx": {"type": "integer", "description": "Context length (--max-model-len)."},
                "batch_size": {"type": "integer", "default": 1},
                "kv_cache_dtype": {"type": "string", "default": "auto"},
                "gpu_memory": {"type": "string", "description": "Optional target GPU/RAM capacity, e.g. '24GiB' or '64GiB'."},
                "file": {"type": "string", "description": "Optional specific file/quantization inside a Hub repo."},
            },
        },
    },
    {
        "name": "list_suites",
        "description": "List official gbench evaluation suites, Golden Set tasks, pillars, prerequisites, and exact per-benchmark metrics (compact by default; set verbose=true for full canonical_sync/Golden messages).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pillar": {"type": "string", "default": "", "description": "Optional pillar filter (e.g. Coding, Math, General Knowledge, Tool Use)."},
                "golden": {"type": "boolean", "default": False, "description": "If true, return the 16 Golden Set tasks."},
                "include_metrics": {"type": "boolean", "default": False, "description": "If true, include exact per-benchmark scoring metric formulas."},
                "verbose": {"type": "boolean", "default": False, "description": "If true, include full canonical_sync metadata & Golden messages."},
            },
        },
    },
    {
        "name": "configure_endpoint",
        "description": "Add, update, remove, or list saved endpoints (base_url, model, api_key_env, tokenizer, ctx, active). Atomic and lock-safe.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["upsert", "set", "remove", "list"], "default": "upsert"},
                "endpoint": {"type": "string", "description": "Saved endpoint name (required unless action='list')."},
                "base_url": {"type": "string", "description": "OpenAI-compatible base URL (e.g. http://127.0.0.1:11434/v1)."},
                "model": {"type": "string", "description": "Served model ID (e.g. Qwen/Qwen3-32B or lfm3:1.7b-nvfp4)."},
                "api_key_env": {"type": "string", "description": "Env var name holding API key (never literal keys)."},
                "tokenizer": {"type": "string", "description": "HF repo ID or local tokenizer path (only needed if model is not org/model)."},
                "tokenizer_trust_remote_code": {"type": "boolean", "description": "Pass --tokenizer-trust-remote-code to gbench for custom HF tokenizers."},
                "ctx": {"type": "integer"},
                "target_harness": {"type": "string"},
                "active": {"type": "boolean"},
            },
        },
    },
    {
        "name": "preflight_run",
        "description": "Safely run `gbench --dry-run` or `--preflight` without sending inference requests, returning structured per-suite PASS/FAIL checks. Pass either `base_url` + `model` ad-hoc or a saved `endpoint`.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "endpoint": {"type": "string", "description": "Saved endpoint name (omit when using ad-hoc base_url + model)."},
                "base_url": {"type": "string", "description": "Ad-hoc OpenAI-compatible base URL."},
                "model": {"type": "string", "description": "Ad-hoc served model ID."},
                "api_key_env": {"type": "string", "description": "Optional env var name holding API key."},
                "tokenizer": {"type": "string", "description": "Optional HF repo or local path override for `gbench --tokenizer`."},
                "tokenizer_trust_remote_code": {"type": "boolean", "default": False},
                "runtime": {"type": "string", "enum": ["auto", "docker", "host"], "default": "auto", "description": "Execution runtime (default 'auto': uses Linux Docker on macOS for bwrap/prctl suites, native host on Linux/sbx)."},
                "tier": {"type": "string", "enum": ["evals", "golden", "perf", "quality", "preflight"], "default": "evals"},
                "evals": {"type": "array", "items": {"type": "string"}},
                "eval_limit": {"type": "integer", "default": 20},
                "flag": {"type": "string", "enum": ["--dry-run", "--preflight"], "default": "--preflight"},
            },
        },
    },
    {
        "name": "start_run",
        "description": "Launch an asynchronous background `gbench` evaluation run (returns job_id immediately). Supports ad-hoc `base_url` + `model` (+ optional `api_key_env`/`tokenizer`) or a saved `endpoint`. Always confirm target with the user first.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "endpoint": {"type": "string", "description": "Saved endpoint name (omit when using ad-hoc base_url + model)."},
                "base_url": {"type": "string", "description": "Ad-hoc OpenAI-compatible base URL."},
                "model": {"type": "string", "description": "Ad-hoc served model ID."},
                "api_key_env": {"type": "string", "description": "Optional env var name holding API key."},
                "tokenizer": {"type": "string", "description": "Optional HF repo or local path override for `gbench --tokenizer`."},
                "tokenizer_trust_remote_code": {"type": "boolean", "default": False},
                "runtime": {"type": "string", "enum": ["auto", "docker", "host"], "default": "auto", "description": "Execution runtime (default 'auto': uses Linux Docker on macOS for bwrap/prctl suites, native host on Linux/sbx)."},
                "preset": {"type": "string", "description": "Optional preset name (smoke, core, coding, quant-shootout, quality)."},
                "tier": {"type": "string", "enum": ["evals", "golden", "perf", "quality", "preflight"], "default": "evals"},
                "evals": {"type": "array", "items": {"type": "string"}},
                "eval_limit": {"type": "integer"},
                "max_output_tokens": {"type": "integer"},
                "thinking": {"type": "boolean", "default": False},
                "dry_run": {"type": "boolean", "default": False},
                "idempotency_key": {"type": "string", "default": "", "description": "Optional stable key to deduplicate retries."},
                "resume": {"type": "string", "default": "", "description": "Optional existing run_id to resume with --skip-existing."},
                "results_dir": {"type": "string"},
                "on_complete": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "plan_job",
        "description": "Validate an upstream gbench JobSpec (or endpoint + suites) and return request count, estimated duration, hf-mem fit, Docker/bubblewrap/network requirements, and approval-gate policy check.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_spec": {"type": "object", "description": "Upstream gbench.web.schemas.JobSpec JSON object."},
                "endpoint": {"type": "string"},
                "base_url": {"type": "string"},
                "model": {"type": "string"},
                "tokenizer": {"type": "string"},
                "runtime": {"type": "string", "enum": ["auto", "docker", "host"], "default": "auto"},
                "tier": {"type": "string", "enum": ["evals", "golden", "perf", "quality", "preflight"], "default": "evals"},
                "evals": {"type": "array", "items": {"type": "string"}},
                "eval_limit": {"type": "integer"},
                "max_output_tokens": {"type": "integer"},
                "with_dry_run": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "view_screen",
        "description": "Return a plain-text snapshot of what the human sees in the gbt TUI (home, endpoints, live, results, leaderboard, suites).",
        "inputSchema": {
            "type": "object",
            "required": ["screen"],
            "properties": {
                "screen": {"type": "string", "enum": list(V.SCREENS)},
                "width": {"type": "integer", "default": 100},
                "results_dir": {"type": "string"},
            },
        },
    },
    {
        "name": "start_arena",
        "description": "Launch an asynchronous Contenders Arena (several saved endpoints under one preset) in the background.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "preset": {"type": "string", "default": "smoke"},
                "endpoints": {"type": "array", "items": {"type": "string"}, "description": "Saved endpoint names (default: all)."},
                "tokenizer": {"type": "string", "description": "Optional HF repo or local path override for `gbench --tokenizer`."},
                "tokenizer_trust_remote_code": {"type": "boolean", "default": False},
                "runtime": {"type": "string", "enum": ["auto", "docker", "host"], "default": "auto"},
                "eval_limit": {"type": "integer", "description": "Optional override for preset --eval-limit."},
                "max_output_tokens": {"type": "integer", "description": "Optional override for preset --max-output-tokens."},
                "thinking": {"type": "boolean", "default": False},
                "dry_run": {"type": "boolean", "default": False},
                "idempotency_key": {"type": "string", "default": "", "description": "Optional stable key to deduplicate retries."},
                "resume": {"type": "string", "default": "", "description": "Optional existing run_id to resume with --skip-existing."},
                "results_dir": {"type": "string"},
                "on_complete": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "get_job_status",
        "description": "Inspect live status and progress of a specific background job_id, or list all jobs and active runs when job_id is omitted.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "Specific job ID (omit to list recent jobs & active runs)."},
                "active_only": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "cancel_job",
        "description": "Cancel a running background gbench-tui job cleanly.",
        "inputSchema": {
            "type": "object",
            "required": ["job_id"],
            "properties": {
                "job_id": {"type": "string"},
            },
        },
    },
    {
        "name": "inspect_traces",
        "description": "Read verbatim, secret-redacted per-sample traces from a gbench run (filter by failed/passed, benchmark, or sample ref; context-safe truncation).",
        "inputSchema": {
            "type": "object",
            "required": ["run_id"],
            "properties": {
                "run_id": {"type": "string"},
                "benchmark": {"type": "string", "default": ""},
                "failed_only": {"type": "boolean", "default": False},
                "passed_only": {"type": "boolean", "default": False},
                "sample": {"type": "string", "default": "", "description": "Specific sample ref, e.g. 'bfcl:3' or '3'."},
                "limit": {"type": "integer", "default": 15},
                "truncate": {"type": "integer", "default": 1200},
                "results_dir": {"type": "string"},
            },
        },
    },
    {
        "name": "compare_runs",
        "description": "Compare two gbench runs (A vs B) using gbench comparability, scaffold_ids, divergences, benchmark deltas, and optional sample-level regression diffs.",
        "inputSchema": {
            "type": "object",
            "required": ["run_a", "run_b"],
            "properties": {
                "run_a": {"type": "string"},
                "run_b": {"type": "string"},
                "details": {"type": "boolean", "default": True},
                "limit": {"type": "integer", "default": 15},
                "truncate": {"type": "integer", "default": 1000},
                "results_dir": {"type": "string"},
            },
        },
    },
    {
        "name": "check_gate",
        "description": "Evaluate a deterministic pass/fail regression gate between baseline and candidate gbench runs.",
        "inputSchema": {
            "type": "object",
            "required": ["baseline", "candidate"],
            "properties": {
                "baseline": {"type": "string"},
                "candidate": {"type": "string"},
                "max_regression": {"type": "number", "default": 2.0},
                "require_comparable": {"type": "boolean", "default": True},
                "benchmarks": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "default": 10},
                "results_dir": {"type": "string"},
            },
        },
    },
    {
        "name": "query_results_db",
        "description": "Run a read-only SQL SELECT query against gbench_results.db (tables: runs, scores, benchmarks; views: v_leaderboard, v_model_summary). Auto-syncs if DB does not exist yet.",
        "inputSchema": {
            "type": "object",
            "required": ["sql"],
            "properties": {
                "sql": {"type": "string"},
                "sync_first": {"type": "boolean", "default": False},
                "results_dir": {"type": "string"},
            },
        },
    },
    {
        "name": "recommend_model",
        "description": "Recommend the best local endpoint by intersecting host hardware, hf-mem memory fit, and verbatim gbench scores/speed; optionally emits a secret-free coding-agent provider config snippet.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "harness": {"type": "string", "default": "", "description": "Target coding agent for config snippet (e.g. claude-code, opencode, codex, gemini-cli, aider, pi, hermes-agent)."},
                "pillar": {"type": "string", "default": "Coding"},
                "ctx": {"type": "integer", "default": 32768},
                "max_mem_pct": {"type": "number", "default": 80.0},
                "emit_config": {"type": "boolean", "default": False},
                "results_dir": {"type": "string"},
            },
        },
    },
    {
        "name": "manage_docker",
        "description": "Inspect, check (prctl + bubblewrap), or build the Linux gbench Docker image (`gbench-tui/gbench:latest`) that unlocks cruxeval/lcb/nestful/acebench on macOS against native host inference.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["status", "check", "build"], "default": "status"},
                "image": {"type": "string", "default": ""},
                "no_cache": {"type": "boolean", "default": False},
            },
        },
    },
]


# ------------------------------------------------------------------------------------------------
# MCP Resource & Prompt Definitions
# ------------------------------------------------------------------------------------------------
RESOURCES: list[dict[str, Any]] = [
    {
        "uri": "gbt://context",
        "name": "Live Environment Snapshot (Engines, Docker, Endpoints & Presets)",
        "description": "One-shot live inventory of inference engines, Docker status, endpoint reachability/tokenizer readiness, presets & agent guidance.",
        "mimeType": "application/json",
    },
    {
        "uri": "gbt://hardware",
        "name": "Host Hardware & GPU Snapshot",
        "description": "Live gbench hardware_snapshot + Apple Silicon Metal GPU / host RAM inventory.",
        "mimeType": "application/json",
    },
    {
        "uri": "gbt://endpoints",
        "name": "Configured Endpoints",
        "description": "Secret-redacted saved LLM endpoints, quantizations, and GGUF paths.",
        "mimeType": "application/json",
    },
    {
        "uri": "gbt://leaderboard",
        "name": "Verbatim gbench Leaderboard",
        "description": "Current local gbench leaderboard grouped by model and quantization.",
        "mimeType": "application/json",
    },
    {
        "uri": "gbt://runs/latest",
        "name": "Latest gbench Runs",
        "description": "Most recent local gbench evaluation runs with status, tier, scores, and headlines.",
        "mimeType": "application/json",
    },
]


def _read_resource(uri: str) -> dict[str, Any]:
    s = config.load()
    if uri == "gbt://context":
        return CTX.get_environment_context(s)
    if uri == "gbt://hardware":
        hw = dict(hardware_snapshot())
        gpus = hw.get("gpu_inventory") or []
        if not gpus:
            apple = sysmem.host_gpu_info()
            if apple:
                hw["apple_gpu"] = apple
        hw["gbench_version"] = str(getattr(gbench, "__version__", "unknown"))
        hw["gbench_tui_version"] = __version__
        hw["total_ram_gib"] = round(sysmem.total_bytes() / sysmem.GB, 2) if sysmem.total_bytes() else 0.0
        hw["available_ram_gib"] = round(sysmem.available_bytes() / sysmem.GB, 2) if sysmem.available_bytes() else 0.0
        return hw
    if uri == "gbt://endpoints":
        return {"active": s.active, "endpoints": _redacted_endpoints(s)}
    if uri == "gbt://leaderboard":
        runs = R.load_runs(s.results_path)
        lb = leaderboard.build(runs)
        return leaderboard.to_json_dict(lb)
    if uri == "gbt://runs/latest":
        runs = R.load_runs(s.results_path)[:25]
        return {
            "results_dir": str(s.results_path),
            "runs": [
                {
                    "id": r.id,
                    "model": r.model_label,
                    "quant": r.quant,
                    "tier": r.tier,
                    "status": r.status,
                    "when": r.when,
                    "headline": r.headline,
                    "gbench_commit": r.gbench_commit,
                    "valid": r.valid,
                    "annotations": r.annotations,
                    "provenance": R.run_provenance(r),
                }
                for r in runs
            ],
        }
    raise ValueError(f"Unknown resource URI: {uri}")


def _prompts_list() -> list[dict[str, Any]]:
    return [
        {
            "name": wf_id,
            "description": wf["description"],
            "arguments": [],
        }
        for wf_id, wf in agent_skill.WORKFLOWS.items()
    ]


def _get_prompt(name: str) -> dict[str, Any]:
    wf = agent_skill.WORKFLOWS.get(name)
    if not wf:
        raise ValueError(f"Unknown prompt: {name}")
    return {
        "description": wf["description"],
        "messages": [
            {
                "role": "user",
                "content": {"type": "text", "text": wf["body"]},
            }
        ],
    }


# ------------------------------------------------------------------------------------------------
# MCP Tool Dispatcher
# ------------------------------------------------------------------------------------------------
def _call_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    s = config.load()

    def _res_dir() -> Path:
        raw = args.get("results_dir")
        return Path(raw).expanduser().resolve() if raw else s.results_path

    def _resolve_ep() -> config.Endpoint | None:
        base_url = str(args.get("base_url") or "").strip()
        model = str(args.get("model") or "").strip()
        api_key_env = str(args.get("api_key_env") or "").strip()
        tok = str(args.get("tokenizer") or "").strip()
        trc = bool(args.get("tokenizer_trust_remote_code", False))
        ep_name = args.get("endpoint")
        if base_url and model and not ep_name:
            slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", model.lower()).strip(".-")[:40] or "ad-hoc"
            return config.Endpoint(
                name=slug,
                base_url=base_url,
                model=model,
                served_model_id=model,
                tokenizer=tok,
                tokenizer_trust_remote_code=trc,
                api_key_env=api_key_env,
                quant=config.detect_quant(model),
            )
        ep = s.find_endpoint(ep_name)
        if ep is None:
            if base_url and model:
                slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", model.lower()).strip(".-")[:40] or "ad-hoc"
                return config.Endpoint(
                    name=slug,
                    base_url=base_url,
                    model=model,
                    served_model_id=model,
                    tokenizer=tok,
                    tokenizer_trust_remote_code=trc,
                    api_key_env=api_key_env,
                    quant=config.detect_quant(model),
                )
            return None
        if base_url:
            ep = replace(ep, base_url=base_url)
        if model:
            ep = replace(ep, model=model, served_model_id=model, quant=config.detect_quant(model) or ep.quant)
        if api_key_env:
            ep = replace(ep, api_key_env=api_key_env)
        if tok:
            ep = replace(ep, tokenizer=tok)
        if trc:
            ep = replace(ep, tokenizer_trust_remote_code=True)
        return ep

    if name == "get_environment":
        return CTX.get_environment_context(s, timeout=float(args.get("timeout", 0.8)))

    if name == "configure_env":
        action = str(args.get("action") or "list").strip().lower()
        if action == "list":
            return {"ok": True, "gbench_env": dict(s.gbench_env or {})}
        key = str(args.get("key") or "").strip().upper()
        if action == "set":
            val = str(args.get("value") or "").strip()
            if not key.startswith("GBENCH_") or _SECRET_ENV_RE.search(key):
                raise ValueError(f"Refused to save `{key}`: only non-secret `GBENCH_*` variables may be persisted.")
            if not val:
                raise ValueError(f"Value for `{key}` cannot be empty.")
            with config.edit_settings() as locked_s:
                locked_s.gbench_env[key] = val
                knobs = dict(locked_s.gbench_env)
            return {"ok": True, "key": key, "value": val, "gbench_env": knobs}
        if action == "unset":
            with config.edit_settings() as locked_s:
                removed = locked_s.gbench_env.pop(key, None) is not None
                knobs = dict(locked_s.gbench_env)
            return {"ok": True, "key": key, "removed": removed, "gbench_env": knobs}
        raise ValueError(f"Unsupported configure_env action: {action}")

    if name == "estimate_memory":
        target = str(args.get("target") or "").strip()
        if not target:
            raise ValueError("target is required")
        ep = s.find_endpoint(target)
        kv = str(args.get("kv_cache_dtype") or "auto")
        gpu_mem = args.get("gpu_memory")
        if ep is not None and not Path(target).expanduser().exists() and "/" not in target:
            rep = mem_estimate.estimate_endpoint(ep, kv_cache_dtype=kv, gpu_memory=gpu_mem)
            with config.edit_settings() as locked_s:
                locked_ep = locked_s.find_endpoint(ep.name)
                if locked_ep is not None:
                    locked_ep.est_mem_gb = rep.total_gib
        else:
            rep = mem_estimate.estimate_model(
                target,
                max_model_len=args.get("ctx"),
                batch_size=int(args.get("batch_size") or 1),
                kv_cache_dtype=kv,
                gpu_memory=gpu_mem,
                file=args.get("file"),
            )
        return rep.to_dict()

    if name == "list_suites":
        cat = catalog.load()
        pillar = str(args.get("pillar") or "").strip()
        verbose = bool(args.get("verbose", False))
        if args.get("golden"):
            g_rows = cat.get("golden") or []
            if not verbose:
                g_rows = [
                    {
                        "id": g.get("id", ""),
                        "title": g.get("title", ""),
                        "category": g.get("category", ""),
                        "tools": bool(g.get("tools", False)),
                        "description": g.get("description", ""),
                    }
                    for g in g_rows
                ]
            return {"gbench_version": cat.get("gbench_version"), "count": len(g_rows), "golden": g_rows}
        suites = [
            x for x in (cat.get("suites") or [])
            if not pillar or pillar.lower() in str(x.get("pillar", "")).lower()
        ]
        if not verbose:
            suites = [
                {
                    "name": x.get("name", ""),
                    "pillar": x.get("pillar", ""),
                    "summary_desc": x.get("summary_desc", x.get("description", "")),
                    "sandboxed": bool(x.get("sandboxed", False)),
                    "tool_calling": bool(x.get("tool_calling", False)),
                    "named_only": bool(x.get("named_only", False)),
                    "light": bool(x.get("light", False)),
                    "needs": list(x.get("needs") or []),
                    "example_cmd": x.get("example_cmd", ""),
                }
                for x in suites
            ]
        out: dict[str, Any] = {
            "gbench_version": cat.get("gbench_version"),
            "pillars": cat.get("pillars") or [],
            "count": len(suites),
            "suites": suites,
        }
        if args.get("include_metrics"):
            all_m = metrics.suite_metrics()
            out["metrics"] = [
                {"name": m.name, "pillar": m.pillar, "metric_tag": m.metric_tag, "metric_full": m.metric_full}
                for m in all_m
                if not pillar or pillar.lower() in m.pillar.lower()
            ]
        return out

    if name == "configure_endpoint":
        action = str(args.get("action") or "upsert").strip().lower()
        if action == "list":
            return {"ok": True, "active": s.active, "endpoints": _redacted_endpoints(s)}
        ep_name = str(args.get("endpoint") or "").strip()
        if not ep_name:
            raise ValueError("`endpoint` name is required")
        with config.edit_settings() as locked_s:
            if action == "remove":
                before = len(locked_s.endpoints)
                locked_s.endpoints = [e for e in locked_s.endpoints if e.name != ep_name]
                if len(locked_s.endpoints) == before:
                    raise ValueError(f"Endpoint '{ep_name}' not found")
                if locked_s.active == ep_name:
                    locked_s.active = locked_s.endpoints[0].name if locked_s.endpoints else ""
                return {"ok": True, "removed": ep_name, "active": locked_s.active}
            ep = locked_s.find_endpoint(ep_name)
            created = False
            if ep is None:
                if action == "set":
                    raise ValueError(f"Endpoint '{ep_name}' not found")
                base_url = str(args.get("base_url") or "").strip()
                model = str(args.get("model") or "").strip()
                if not base_url or not model:
                    raise ValueError(f"Endpoint '{ep_name}' does not exist yet — provide `base_url` and `model` to create it.")
                ep = config.Endpoint(
                    name=ep_name,
                    base_url=base_url,
                    model=model,
                    served_model_id=model,
                    quant=config.detect_quant(model),
                )
                locked_s.endpoints.append(ep)
                created = True
            if args.get("base_url") is not None:
                ep.base_url = str(args["base_url"]).strip()
            if args.get("model") is not None:
                ep.model = str(args["model"]).strip()
                ep.served_model_id = ep.model
            if args.get("api_key_env") is not None:
                ep.api_key_env = str(args["api_key_env"]).strip()
            if args.get("tokenizer") is not None:
                tok_val = str(args["tokenizer"]).strip()
                tok_err = runner.validate_tokenizer_path(tok_val)
                if tok_err:
                    raise ValueError(tok_err)
                ep.tokenizer = tok_val
            if args.get("tokenizer_trust_remote_code") is not None:
                ep.tokenizer_trust_remote_code = bool(args["tokenizer_trust_remote_code"])
            if args.get("ctx") is not None:
                ep.ctx = int(args["ctx"])
            if args.get("target_harness") is not None:
                ep.target_harness = str(args["target_harness"]).strip()
            if args.get("active") or not locked_s.active:
                locked_s.active = ep.name
            d = redact_secrets(asdict(ep))
            d["effective_tokenizer"] = runner.effective_tokenizer(ep)
            return {"ok": True, "created": created, "active": locked_s.active, "endpoint": d}

    if name == "preflight_run":
        ep = _resolve_ep()
        if not ep:
            raise ValueError("No target endpoint specified. Pass `base_url` + `model` or a saved `endpoint` name.")
        eff_tok = runner.effective_tokenizer(ep)
        if not eff_tok:
            sug = runner.suggest_local_tokenizer(ep.model)
            hint = f" (local HF cache match: `{sug}`)" if sug else ""
            raise ValueError(
                f"Endpoint '{ep.name}' has no --tokenizer set (required by gbench with --remote-endpoint when model is not a HF org/model).{hint}"
            )
        tok_err = runner.validate_tokenizer_path(eff_tok)
        if tok_err:
            raise ValueError(tok_err)
        sp = runner.RunSpec(
            endpoint=ep,
            tier=str(args.get("tier") or "evals"),
            evals=list(args.get("evals") or s.run.evals),
            eval_limit=int(args.get("eval_limit", s.run.eval_limit)),
            runtime=str(args.get("runtime") or s.run.runtime or "auto"),
        )
        flag = str(args.get("flag") or "--preflight")
        return runner.run_probe(sp, s, flag=flag)

    if name == "plan_job":
        raw_spec = args.get("job_spec")
        if isinstance(raw_spec, dict) and raw_spec:
            js, errs = planner.parse_job_spec(raw_spec)
            if js is None:
                return {"valid": False, "validation_errors": errs}
        else:
            ep = _resolve_ep()
            if not ep:
                raise ValueError("Provide `job_spec` or target endpoint (`endpoint` or `base_url` + `model`).")
            eff_tok = runner.effective_tokenizer(ep)
            if not eff_tok:
                sug = runner.suggest_local_tokenizer(ep.model)
                hint = f" (local HF cache match: `{sug}`)" if sug else ""
                raise ValueError(
                    f"Endpoint '{ep.name}' has no --tokenizer set (required by gbench with --remote-endpoint when model is not a HF org/model).{hint}"
                )
            tok_err = runner.validate_tokenizer_path(eff_tok)
            if tok_err:
                raise ValueError(tok_err)
            sp = runner.RunSpec(
                endpoint=ep,
                tier=str(args.get("tier") or "evals"),
                evals=list(args.get("evals") or s.run.evals),
                eval_limit=int(args["eval_limit"]) if args.get("eval_limit") is not None else s.run.eval_limit,
                max_output_tokens=int(args["max_output_tokens"]) if args.get("max_output_tokens") is not None else s.run.max_output_tokens,
            )
            js = sp.to_job_spec()
            if js is None:
                raise ValueError("Could not build valid JobSpec from parameters.")
        return planner.plan_job_spec(
            js,
            s,
            origin="mcp",
            with_dry_run=bool(args.get("with_dry_run", False)),
            runtime=str(args.get("runtime") or s.run.runtime or "auto"),
        )

    if name == "view_screen":
        res_dir = Path(args["results_dir"]).expanduser().resolve() if args.get("results_dir") else s.results_path
        return V.render_view(str(args.get("screen") or "home"), s, width=int(args.get("width") or 100), results_dir=res_dir)

    if name == "start_run":
        idem_key = str(args.get("idempotency_key") or "").strip()
        if idem_key:
            hit = jobs.lookup_idempotency(idem_key)
            if hit is not None and hit["kind"] == "job":
                out_j = dict(hit["job"])
                out_j["idempotent_replay"] = True
                return out_j
        ep = _resolve_ep()
        if not ep:
            raise ValueError("No target endpoint specified. Pass `base_url` + `model` or a saved `endpoint` name.")
        eff_tok = runner.effective_tokenizer(ep)
        if not eff_tok:
            sug = runner.suggest_local_tokenizer(ep.model)
            hint = f" (local HF cache match: `{sug}`)" if sug else ""
            raise ValueError(
                f"Endpoint '{ep.name}' has no --tokenizer set (required by gbench with --remote-endpoint when model is not a HF org/model).{hint}"
            )
        tok_err = runner.validate_tokenizer_path(eff_tok)
        if tok_err:
            raise ValueError(tok_err)
        argv = ["run"]
        if args.get("endpoint"):
            argv += ["--endpoint", str(args["endpoint"])]
        if args.get("base_url"):
            argv += ["--base-url", str(args["base_url"])]
        if args.get("model"):
            argv += ["--model", str(args["model"])]
        if args.get("api_key_env"):
            argv += ["--api-key-env", str(args["api_key_env"])]
        if not args.get("endpoint") and not (args.get("base_url") and args.get("model")):
            argv += ["--endpoint", ep.name]
        if args.get("preset"):
            argv += ["--preset", str(args["preset"])]
        else:
            argv += ["--tier", str(args.get("tier") or "evals")]
            if args.get("evals"):
                argv += ["--evals", *[str(x) for x in args["evals"]]]
        if args.get("eval_limit") is not None:
            argv += ["--eval-limit", str(int(args["eval_limit"]))]
        if args.get("max_output_tokens") is not None:
            argv += ["--max-output-tokens", str(int(args["max_output_tokens"]))]
        if args.get("thinking"):
            argv += ["--thinking"]
        if args.get("dry_run"):
            argv += ["--dry-run"]
        if args.get("resume"):
            argv += ["--resume", str(args["resume"])]
        tok_override = str(args.get("tokenizer") or "").strip()
        if tok_override:
            argv += ["--tokenizer", tok_override]
        if args.get("tokenizer_trust_remote_code"):
            argv += ["--tokenizer-trust-remote-code"]
        if args.get("runtime"):
            argv += ["--runtime", str(args["runtime"])]
        if args.get("results_dir"):
            argv += ["--results-dir", str(args["results_dir"])]
        if args.get("on_complete"):
            argv += ["--on-complete", str(args["on_complete"])]

        if not args.get("dry_run") and policy.load_policy().enabled:
            sp_check = runner.RunSpec(
                endpoint=ep,
                tier=str(args.get("tier") or "evals"),
                evals=list(args.get("evals") or s.run.evals),
                eval_limit=int(args["eval_limit"]) if args.get("eval_limit") is not None else s.run.eval_limit,
                max_output_tokens=int(args["max_output_tokens"]) if args.get("max_output_tokens") is not None else s.run.max_output_tokens,
            )
            js_check = sp_check.to_job_spec()
            if js_check is not None:
                pl = planner.plan_job_spec(js_check, s, origin="mcp", with_dry_run=False)
                if pl["policy"]["blocked"]:
                    raise ValueError("; ".join(pl["policy"]["blocked_reasons"]))
                if pl["policy"]["requires_approval"]:
                    return jobs.create_pending_approval_job(
                        "run",
                        argv,
                        reasons=pl["policy"]["reasons"],
                        origin="mcp",
                        meta={
                            "endpoint": ep.name,
                            "base_url": ep.base_url,
                            "model": ep.model,
                            "preset": args.get("preset") or "",
                            "tier": args.get("tier") or "evals",
                            "eval_limit": args.get("eval_limit"),
                            "dry_run": False,
                        },
                        idempotency_key=idem_key,
                    )

        lock = runner.active_lock_info()
        if lock is not None:
            return {
                "ok": False,
                "code": "run_active",
                "error": f"Another gbench-tui run is already active (pid {lock.get('pid')}, {lock.get('run_id', '?')}).",
                "active_pid": lock.get("pid"),
                "active_run_id": lock.get("run_id", ""),
            }
        job = jobs.spawn_background_job(
            "run",
            argv,
            origin="mcp",
            meta={
                "endpoint": ep.name,
                "base_url": ep.base_url,
                "model": ep.model,
                "preset": args.get("preset") or "",
                "tier": args.get("tier") or "evals",
                "eval_limit": args.get("eval_limit"),
                "dry_run": bool(args.get("dry_run", False)),
            },
        )
        if idem_key:
            jobs.record_idempotency(idem_key, kind="run", job_id=job["job_id"], status=str(job.get("status") or "running"))
        return job

    if name == "start_arena":
        preset = str(args.get("preset") or "smoke")
        tok_override = str(args.get("tokenizer") or "").strip()
        lock = runner.active_lock_info()
        if lock is not None:
            return {
                "ok": False,
                "code": "run_active",
                "error": f"Another gbench-tui run is already active (pid {lock.get('pid')}, {lock.get('run_id', '?')}).",
                "active_pid": lock.get("pid"),
                "active_run_id": lock.get("run_id", ""),
            }
        argv = ["arena", "--preset", preset]
        eps = (
            [e for e in s.endpoints if e.name in set(args["endpoints"])]
            if args.get("endpoints")
            else list(s.endpoints)
        )
        if not eps:
            raise ValueError("No endpoints selected for Arena")
        missing = [e.name for e in eps if not (tok_override or runner.effective_tokenizer(e))]
        if missing:
            raise ValueError(
                f"Endpoint(s) missing --tokenizer (required by gbench): {', '.join(missing)}. Pass `tokenizer` or call `configure_endpoint`."
            )
        if args.get("endpoints"):
            argv += ["--endpoints", *[str(x) for x in args["endpoints"]]]
        if args.get("eval_limit") is not None:
            argv += ["--eval-limit", str(int(args["eval_limit"]))]
        if args.get("max_output_tokens") is not None:
            argv += ["--max-output-tokens", str(int(args["max_output_tokens"]))]
        if args.get("thinking"):
            argv += ["--thinking"]
        if tok_override:
            tok_err = runner.validate_tokenizer_path(tok_override)
            if tok_err:
                raise ValueError(tok_err)
            argv += ["--tokenizer", tok_override]
        if args.get("tokenizer_trust_remote_code"):
            argv += ["--tokenizer-trust-remote-code"]
        if args.get("runtime"):
            argv += ["--runtime", str(args["runtime"])]
        if args.get("dry_run"):
            argv += ["--dry-run"]
        if args.get("results_dir"):
            argv += ["--results-dir", str(args["results_dir"])]
        if args.get("on_complete"):
            argv += ["--on-complete", str(args["on_complete"])]
        return jobs.spawn_background_job(
            "arena",
            argv,
            origin="mcp",
            meta={
                "preset": preset,
                "endpoints": args.get("endpoints") or [],
                "dry_run": bool(args.get("dry_run", False)),
            },
        )

    if name == "get_job_status":
        jid = str(args.get("job_id") or "").strip()
        if jid:
            rec = jobs.get_job(jid) or jobs.get_active_run(jid)
            if not rec:
                raise ValueError(f"Job '{jid}' not found")
            return rec
        return {
            "jobs": jobs.list_jobs(active_only=bool(args.get("active_only", False))),
            "active_runs": jobs.list_active_runs(prune_stale=True),
        }

    if name == "cancel_job":
        jid = str(args.get("job_id") or "").strip()
        res = jobs.cancel_job(jid)
        if not res.get("ok"):
            raise ValueError(res.get("error") or f"Failed to cancel '{jid}'")
        return res

    if name == "inspect_traces":
        res_dir = _res_dir()
        rid = str(args.get("run_id") or "").strip()
        run = R.load_run(res_dir / rid)
        if not run:
            raise ValueError(f"Run '{rid}' not found in {res_dir}")
        rows = R.filter_samples(
            run,
            suite=str(args.get("benchmark") or "") or None,
            failed_only=bool(args.get("failed_only", False)),
            passed_only=bool(args.get("passed_only", False)),
            sample_ref=str(args.get("sample") or "") or None,
            limit=int(args.get("limit", 15)),
            truncate=int(args.get("truncate", 1200)),
        )
        return {"run_id": run.id, "model": run.model_label, "count": len(rows), "samples": rows}

    if name == "compare_runs":
        res_dir = _res_dir()
        ra = R.load_run(res_dir / str(args["run_a"]))
        rb = R.load_run(res_dir / str(args["run_b"]))
        if not ra or not rb:
            raise ValueError("Could not locate one or both run directories")
        cmp_res = CMP.compare_runs(ra, rb, results_dir=res_dir)
        return CMP.compare_to_dict(
            cmp_res,
            details=bool(args.get("details", True)),
            limit=int(args.get("limit", 15)),
            truncate=int(args.get("truncate", 1000)),
        )

    if name == "check_gate":
        res_dir = _res_dir()
        ra = R.load_run(res_dir / str(args["baseline"]))
        rb = R.load_run(res_dir / str(args["candidate"]))
        if not ra or not rb:
            raise ValueError("Could not locate one or both run directories")
        return CMP.gate_runs(
            ra,
            rb,
            results_dir=res_dir,
            max_regression=float(args.get("max_regression", 2.0)),
            require_comparable=bool(args.get("require_comparable", True)),
            benchmarks=args.get("benchmarks"),
            sample_limit=int(args.get("limit", 10)),
        )

    if name == "query_results_db":
        res_dir = _res_dir()
        s_eff = replace(s, results_dir=str(res_dir))
        dbf = DB.db_path(s_eff)
        if args.get("sync_first") or not dbf.is_file():
            DB.sync(res_dir, out_db=dbf, reference_db=s.reference_db or None)
        cols, rows = DB.query(dbf, str(args.get("sql") or ""))
        return {"columns": cols, "rows": [dict(zip(cols, row)) for row in rows], "count": len(rows)}

    if name == "recommend_model":
        return REC.recommend_models(
            s,
            harness=str(args.get("harness") or ""),
            pillar=str(args.get("pillar") or "Coding"),
            ctx=int(args.get("ctx", 32768)),
            max_mem_pct=float(args.get("max_mem_pct", 80.0)),
            emit_config=bool(args.get("emit_config", False)),
            results_dir=_res_dir(),
        )

    if name == "manage_docker":
        action = str(args.get("action") or "status").strip().lower()
        img = str(args.get("image") or "").strip() or None
        if action == "status":
            return docker_runtime.runtime_status(s, image=img)
        if action == "check":
            return docker_runtime.check_container(img, settings=s)
        if action == "build":
            return docker_runtime.build_image(img, settings=s, no_cache=bool(args.get("no_cache", False)))
        raise ValueError(f"Unsupported manage_docker action: {action!r}")

    raise ValueError(f"Unknown MCP tool: {name}")


# ------------------------------------------------------------------------------------------------
# JSON-RPC 2.0 Protocol Handler & Stdio Loop
# ------------------------------------------------------------------------------------------------
def handle_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Process one decoded JSON-RPC 2.0 request/notification and return response dict (or None for notifications)."""
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    # Notifications have no id and require no response
    if req_id is None and isinstance(method, str) and method.startswith("notifications/"):
        return None

    def _ok(result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def _err(code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    try:
        if method == "initialize":
            client_ver = str(params.get("protocolVersion") or "")
            proto = client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
            return _ok({
                "protocolVersion": proto,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                    "prompts": {"listChanged": False},
                },
                "serverInfo": {
                    "name": "gbench-tui",
                    "version": __version__,
                },
            })
        if method == "ping":
            return _ok({})
        if method == "tools/list":
            return _ok({"tools": TOOLS})
        if method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") or {}
            try:
                res = _call_tool(tname, targs if isinstance(targs, dict) else {})
                return _ok({
                    "content": [{"type": "text", "text": _json_dumps(res)}],
                    "isError": False,
                })
            except Exception as exc:  # noqa: BLE001
                return _ok({
                    "content": [{"type": "text", "text": _json_dumps({"error": str(exc)})}],
                    "isError": True,
                })
        if method == "resources/list":
            return _ok({"resources": RESOURCES})
        if method == "resources/read":
            uri = str(params.get("uri") or "")
            data = _read_resource(uri)
            return _ok({
                "contents": [
                    {
                        "uri": uri,
                        "mimeType": "application/json",
                        "text": _json_dumps(data),
                    }
                ]
            })
        if method == "prompts/list":
            return _ok({"prompts": _prompts_list()})
        if method == "prompts/get":
            pname = str(params.get("name") or "")
            return _ok(_get_prompt(pname))
        if req_id is None:
            return None
        return _err(-32601, f"Method not found: {method}")
    except Exception as exc:  # noqa: BLE001
        if req_id is None:
            return None
        return _err(-32603, str(exc))


def _read_framed_message(stream: BinaryIO) -> tuple[dict[str, Any] | None, str]:
    """Read either newline-delimited JSON-RPC (standard MCP stdio) or Content-Length framed JSON-RPC."""
    while True:
        line_b = stream.readline()
        if not line_b:
            return (None, "ndjson")
        stripped = line_b.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(b"content-length:"):
            length = int(stripped.split(b":", 1)[1].strip())
            # Consume remaining headers until blank line
            while True:
                hdr = stream.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            body = stream.read(length)
            if not body:
                return (None, "lsp")
            return (json.loads(body.decode("utf-8")), "lsp")
        return (json.loads(stripped.decode("utf-8")), "ndjson")


def _write_framed_message(stream: BinaryIO, payload: dict[str, Any], mode: str = "ndjson") -> None:
    raw = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
    if mode == "lsp":
        header = f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii")
        stream.write(header + raw)
    else:
        stream.write(raw + b"\n")
    stream.flush()


def serve_stdio(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
    """Run the blocking MCP JSON-RPC 2.0 server over stdio."""
    in_s = stdin or sys.stdin.buffer
    out_s = stdout or sys.stdout.buffer
    while True:
        try:
            msg, mode = _read_framed_message(in_s)
        except json.JSONDecodeError as exc:
            _write_framed_message(
                out_s,
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}},
                mode="ndjson",
            )
            continue
        except (OSError, ValueError):
            break
        if msg is None:
            break
        resp = handle_message(msg)
        if resp is not None:
            _write_framed_message(out_s, resp, mode=mode)
    return 0
