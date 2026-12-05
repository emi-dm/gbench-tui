"""Native Model Context Protocol (MCP) stdio server for `gbench-tui` (`gbt mcp`).

Zero-extra-dependency JSON-RPC 2.0 stdio transport exposing:
- 14 typed tools wrapping `gbench-tui`'s core modules (`discover`, `hf-mem`, `suites`,
  `harness-lens`, `preflight`, async `start_run`/`start_arena`, `jobs`/`status`/`cancel`,
  `inspect_traces`, `compare_runs`, `check_gate`, `query_results_db`, `recommend_model`)
- 4 live JSON resources (`gbt://hardware`, `gbt://endpoints`, `gbt://leaderboard`, `gbt://runs/latest`)
- 4 curated workflow prompts (`gbench-smoke`, `gbench-lora-sweep`, `gbench-diagnose`, `gbench-gate`)

Every score, trace, comparability check, and metric comes verbatim from `gbench`.
"""
from __future__ import annotations

import json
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
    harness_lens as HL,
    jobs,
    leaderboard,
    mem_estimate,
    metrics,
    recommend as REC,
    results as R,
    runner,
    servers,
    sysmem,
)

SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2024-11-05"


def _json_dumps(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False, default=str)


def _redacted_endpoints(s: config.Settings) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ep in s.endpoints:
        d = asdict(ep)
        d["provider_key"] = ep.provider_key
        d["effective_quant"] = ep.effective_quant
        d["effective_adapter"] = ep.effective_adapter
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
            "CALL THIS FIRST before running any preflight or benchmark! Returns a complete one-shot live snapshot: "
            "all local inference engines (Ollama MLX/GGUF, llama.cpp/GGUF, Docker Model Runner, LM Studio, vLLM), "
            "Docker daemon status, every saved endpoint's reachability & --tokenizer readiness, all gbench presets, "
            "and host hardware — so you can present choices and ask the user which engine, model, and preset/suites to run."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "timeout": {"type": "number", "default": 0.8, "description": "Per-server HTTP probe timeout in seconds."},
            },
        },
    },
    {
        "name": "discover_endpoints",
        "description": "Discover running local LLM servers (Ollama MLX/GGUF, Docker Model Runner, llama-server, LM Studio, vLLM) and list saved gbench-tui endpoints.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "timeout": {"type": "number", "default": 0.8, "description": "Per-server HTTP probe timeout in seconds."},
                "save": {"type": "boolean", "default": False, "description": "If true, merge newly discovered endpoints into config.json."},
            },
        },
    },
    {
        "name": "estimate_memory",
        "description": "Estimate weights, KV cache, runtime overhead, attached LoRA size, and VRAM/RAM fit via hf-mem without downloading full model weights.",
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
                "lora": {"type": "string", "default": "", "description": "Optional local LoRA .gguf path."},
            },
        },
    },
    {
        "name": "list_suites",
        "description": "List live official gbench evaluation suites, Golden Set tasks, pillars, prerequisites, and exact per-benchmark metrics.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pillar": {"type": "string", "default": "", "description": "Optional pillar filter (e.g. Coding, Math, General Knowledge, Tool Use)."},
                "golden": {"type": "boolean", "default": False, "description": "If true, return the 16 Golden Set tasks."},
                "include_metrics": {"type": "boolean", "default": False, "description": "If true, include exact per-benchmark scoring metric formulas."},
            },
        },
    },
    {
        "name": "harness_inspect",
        "description": "Inspect or compare coding-agent harnesses via Harness Lens (claude-code, opencode, codex, gemini-cli, pi, hermes-agent, openhands, aider, and 47 HF specs).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "show", "compare"], "default": "list"},
                "harness": {"type": "string", "description": "Harness ID for action='show'."},
                "harness_a": {"type": "string", "description": "First harness ID for action='compare'."},
                "harness_b": {"type": "string", "description": "Second harness ID for action='compare'."},
                "sync": {"type": "boolean", "default": False, "description": "Sync full 47-harness index from Hugging Face Space."},
            },
        },
    },
    {
        "name": "harness_check",
        "description": "Run pre-run compatibility check across Endpoint x Target Coding Harness x selected gbench suites (ctx sizing, Docker sandbox, tool calls).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "endpoint": {"type": "string", "description": "Saved endpoint name (defaults to active endpoint)."},
                "harness": {"type": "string", "description": "Optional target harness ID override."},
                "evals": {"type": "array", "items": {"type": "string"}, "description": "Selected gbench suite names."},
            },
        },
    },
    {
        "name": "configure_endpoint",
        "description": "Update a saved endpoint's tokenizer (HF repo ID or local path required by gbench), context length, LoRA adapter, target harness, or active flag.",
        "inputSchema": {
            "type": "object",
            "required": ["endpoint"],
            "properties": {
                "endpoint": {"type": "string", "description": "Saved endpoint name or model id."},
                "tokenizer": {"type": "string", "description": "HF repo ID (e.g. 'google/gemma-3-4b-it') or local tokenizer path."},
                "ctx": {"type": "integer"},
                "lora": {"type": "string"},
                "lora_scale": {"type": "number"},
                "target_harness": {"type": "string"},
                "active": {"type": "boolean"},
            },
        },
    },
    {
        "name": "preflight_run",
        "description": "Safely run `gbench --dry-run` or `--preflight` without sending inference requests. Always call `get_environment` first and confirm the target engine/model with the user instead of silently using the default active endpoint.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "endpoint": {"type": "string", "description": "Explicit saved endpoint name (confirm with user via `get_environment` first)."},
                "tokenizer": {"type": "string", "description": "Optional HF repo or local path override for `gbench --tokenizer`."},
                "tier": {"type": "string", "enum": ["evals", "golden", "perf", "quality", "preflight"], "default": "evals"},
                "evals": {"type": "array", "items": {"type": "string"}},
                "eval_limit": {"type": "integer", "default": 20},
                "flag": {"type": "string", "enum": ["--dry-run", "--preflight"], "default": "--preflight"},
            },
        },
    },
    {
        "name": "start_run",
        "description": "Launch an asynchronous background `gbench` evaluation run (returns job_id immediately). Call `get_environment` first and confirm target inference engine, model, tokenizer, and preset/suites with the user before starting.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "endpoint": {"type": "string", "description": "Saved endpoint name (defaults to active endpoint)."},
                "tokenizer": {"type": "string", "description": "Optional HF repo or local path override for `gbench --tokenizer`."},
                "preset": {"type": "string", "description": "Optional preset name (smoke, core, coding, quant-shootout, quality)."},
                "tier": {"type": "string", "enum": ["evals", "golden", "perf", "quality", "preflight"], "default": "evals"},
                "evals": {"type": "array", "items": {"type": "string"}},
                "eval_limit": {"type": "integer"},
                "max_output_tokens": {"type": "integer"},
                "thinking": {"type": "boolean", "default": False},
                "lora": {"type": "string", "default": ""},
                "lora_scale": {"type": "number", "default": 1.0},
                "dry_run": {"type": "boolean", "default": False},
                "results_dir": {"type": "string"},
                "on_complete": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "start_arena",
        "description": "Launch an asynchronous Contenders Arena (multi-endpoint) or LoRA Scale Arena (0.0 -> 1.25) in the background.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "preset": {"type": "string", "default": "smoke"},
                "endpoints": {"type": "array", "items": {"type": "string"}, "description": "Endpoint names for Contenders Arena."},
                "endpoint": {"type": "string", "description": "Base GGUF endpoint for LoRA Scale Arena."},
                "tokenizer": {"type": "string", "description": "Optional HF repo or local path override for `gbench --tokenizer`."},
                "lora": {"type": "string", "default": "", "description": "Local LoRA GGUF path for LoRA Scale Arena."},
                "scales": {"type": "array", "items": {"type": "number"}, "default": [0.0, 0.5, 0.75, 1.0, 1.25]},
                "dry_run": {"type": "boolean", "default": False},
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
        "description": "Recommend the best local endpoint + LoRA by intersecting host hardware, hf-mem memory fit, verbatim gbench scores/speed, and Harness Lens compatibility; optionally emits a secret-free provider config snippet.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "harness": {"type": "string", "default": "", "description": "Target coding harness (e.g. claude-code, opencode, codex, aider, pi, hermes-agent)."},
                "pillar": {"type": "string", "default": "Coding"},
                "ctx": {"type": "integer", "default": 32768},
                "max_mem_pct": {"type": "number", "default": 80.0},
                "emit_config": {"type": "boolean", "default": False},
                "results_dir": {"type": "string"},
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
        "description": "Secret-redacted saved LLM endpoints, quantizations, GGUF paths, and attached LoRAs.",
        "mimeType": "application/json",
    },
    {
        "uri": "gbt://leaderboard",
        "name": "Verbatim gbench Leaderboard",
        "description": "Current local gbench leaderboard grouped by model, quantization, and adapter.",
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
                    "adapter": r.adapter or "base",
                    "tier": r.tier,
                    "status": r.status,
                    "when": r.when,
                    "headline": r.headline,
                    "gbench_commit": r.gbench_commit,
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

    if name == "get_environment":
        return CTX.get_environment_context(s, timeout=float(args.get("timeout", 0.8)))

    if name == "discover_endpoints":
        timeout = float(args.get("timeout", 0.8))
        found = servers.discover_local(timeout=timeout)
        added = 0
        if args.get("save") and found:
            added = servers.merge_discovered_endpoints(s, found)
        return {"discovered": found, "added": added, "saved_endpoints": _redacted_endpoints(s)}

    if name == "estimate_memory":
        target = str(args.get("target") or "").strip()
        if not target:
            raise ValueError("target is required")
        ep = s.find_endpoint(target)
        kv = str(args.get("kv_cache_dtype") or "auto")
        gpu_mem = args.get("gpu_memory")
        if ep is not None and not Path(target).expanduser().exists() and "/" not in target:
            rep = mem_estimate.estimate_endpoint(ep, kv_cache_dtype=kv, gpu_memory=gpu_mem)
            ep.est_mem_gb = rep.total_gib
            config.save(s)
        else:
            rep = mem_estimate.estimate_model(
                target,
                max_model_len=args.get("ctx"),
                batch_size=int(args.get("batch_size") or 1),
                kv_cache_dtype=kv,
                gpu_memory=gpu_mem,
                file=args.get("file"),
                lora_path=str(args.get("lora") or ""),
            )
        return rep.to_dict()

    if name == "list_suites":
        cat = catalog.load()
        pillar = str(args.get("pillar") or "").strip()
        if args.get("golden"):
            return {"golden": cat.get("golden") or []}
        suites = [
            x for x in (cat.get("suites") or [])
            if not pillar or pillar.lower() in str(x.get("pillar", "")).lower()
        ]
        out: dict[str, Any] = {
            "gbench_version": cat.get("gbench_version"),
            "pillars": cat.get("pillars") or [],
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

    if name == "harness_inspect":
        action = str(args.get("action") or "list")
        if action == "list":
            return {"harnesses": HL.list_harnesses(sync_remote=bool(args.get("sync", False)))}
        if action == "show":
            hid = str(args.get("harness") or "").strip()
            prof = HL.load_harness(hid, allow_remote=bool(args.get("sync", False)))
            if not prof:
                raise ValueError(f"Harness '{hid}' not found")
            return prof
        if action == "compare":
            ha = str(args.get("harness_a") or "").strip()
            hb = str(args.get("harness_b") or "").strip()
            return HL.compare_harnesses(ha, hb, allow_remote=bool(args.get("sync", False)))
        raise ValueError(f"Unsupported harness_inspect action: {action}")

    if name == "harness_check":
        ep = s.endpoint(args.get("endpoint"))
        if not ep:
            raise ValueError(f"Endpoint '{args.get('endpoint') or s.active}' not found")
        return HL.compatibility_check(ep, suites=args.get("evals") or s.run.evals, harness_id=args.get("harness"))

    if name == "configure_endpoint":
        ep = s.find_endpoint(args.get("endpoint"))
        if not ep:
            raise ValueError(f"Endpoint '{args.get('endpoint')}' not found")
        if args.get("tokenizer") is not None:
            ep.tokenizer = str(args["tokenizer"]).strip()
        if args.get("ctx") is not None:
            ep.ctx = int(args["ctx"])
        if args.get("lora") is not None:
            ep.lora = str(args["lora"]).strip()
            ep.adapter_name = config.detect_adapter(ep.lora) if ep.lora else ""
        if args.get("lora_scale") is not None:
            ep.lora_scale = float(args["lora_scale"])
        if args.get("target_harness") is not None:
            ep.target_harness = str(args["target_harness"]).strip()
        if args.get("active"):
            s.active = ep.name
        config.save(s)
        d = redact_secrets(asdict(ep))
        d["effective_tokenizer"] = runner.effective_tokenizer(ep)
        return {"ok": True, "active": s.active, "endpoint": d}

    if name == "preflight_run":
        ep = s.find_endpoint(args.get("endpoint"))
        if not ep:
            raise ValueError(f"Endpoint '{args.get('endpoint') or s.active}' not found")
        if args.get("tokenizer"):
            ep = replace(ep, tokenizer=str(args["tokenizer"]).strip())
        if not runner.effective_tokenizer(ep):
            raise ValueError(
                f"Endpoint '{ep.name}' has no --tokenizer set (required by gbench with --remote-endpoint). "
                f"Pass `tokenizer` or call `configure_endpoint` for '{ep.name}'."
            )
        sp = runner.RunSpec(
            endpoint=ep,
            tier=str(args.get("tier") or "evals"),
            evals=list(args.get("evals") or s.run.evals),
            eval_limit=int(args.get("eval_limit", s.run.eval_limit)),
        )
        flag = str(args.get("flag") or "--preflight")
        return runner.run_probe(sp, s, flag=flag)

    if name == "start_run":
        ep = s.find_endpoint(args.get("endpoint"))
        if not ep:
            raise ValueError(f"Endpoint '{args.get('endpoint') or s.active}' not found")
        tok_override = str(args.get("tokenizer") or "").strip()
        eff_ep = replace(ep, tokenizer=tok_override) if tok_override else ep
        if not runner.effective_tokenizer(eff_ep):
            raise ValueError(
                f"Endpoint '{ep.name}' has no --tokenizer set (required by gbench with --remote-endpoint). "
                f"Pass `tokenizer` or call `configure_endpoint` for '{ep.name}'."
            )
        argv = ["run", "--endpoint", ep.name]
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
        if tok_override:
            argv += ["--tokenizer", tok_override]
        if args.get("lora"):
            argv += ["--lora", str(args["lora"]), "--lora-scale", str(float(args.get("lora_scale", 1.0)))]
        if args.get("results_dir"):
            argv += ["--results-dir", str(args["results_dir"])]
        if args.get("on_complete"):
            argv += ["--on-complete", str(args["on_complete"])]
        return jobs.spawn_background_job(
            "run",
            argv,
            origin="mcp",
            meta={
                "endpoint": ep.name,
                "preset": args.get("preset") or "",
                "tier": args.get("tier") or "evals",
                "dry_run": bool(args.get("dry_run", False)),
            },
        )

    if name == "start_arena":
        preset = str(args.get("preset") or "smoke")
        tok_override = str(args.get("tokenizer") or "").strip()
        argv = ["arena", "--preset", preset]
        if args.get("lora"):
            ep = s.find_endpoint(args.get("endpoint"))
            if not ep:
                raise ValueError("No endpoint configured for LoRA Scale Arena")
            eff_ep = replace(ep, tokenizer=tok_override) if tok_override else ep
            if not runner.effective_tokenizer(eff_ep):
                raise ValueError(
                    f"Endpoint '{ep.name}' has no --tokenizer set (required by gbench). Pass `tokenizer` or call `configure_endpoint`."
                )
            scales = [str(x) for x in (args.get("scales") or [0.0, 0.5, 0.75, 1.0, 1.25])]
            argv += ["--endpoint", ep.name, "--lora", str(args["lora"]), "--scales", *scales]
        else:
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
        if tok_override:
            argv += ["--tokenizer", tok_override]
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
                "lora": args.get("lora") or "",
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
        return {"run_id": run.id, "model": run.model_label, "adapter": run.adapter or "base", "count": len(rows), "samples": rows}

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
