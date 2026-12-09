"""Installable Agent Skill (`SKILL.md`), MCP server config installer, plugin bundles & curated agent playbooks.

Supports standard Agent Skills & MCP directories across:
- Universal Agent Skills (`~/.agents/skills/gbench-tui/SKILL.md`) — Antigravity, Codex, OpenCode, Pi, Hermes
- Antigravity global config (`~/.gemini/config/skills/gbench-tui/SKILL.md` & `~/.gemini/config/mcp_config.json`)
- Claude Code (`~/.claude/skills/gbench-tui/SKILL.md`, `~/.claude.json`, `./.mcp.json`, `.claude-plugin/plugin.json`)
- Cursor (`~/.cursor/skills/gbench-tui/SKILL.md` & `~/.cursor/mcp.json`)
- OpenCode (`~/.opencode/skills/gbench-tui/SKILL.md` & `~/.config/opencode/opencode.jsonc` / `opencode.json`)
- Current project (`./.agents/skills/gbench-tui/SKILL.md` & `./.mcp.json`)
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from . import __version__

SKILL_NAME = "gbench-tui"
MCP_SERVER_NAME = "gbench-tui"

# ------------------------------------------------------------------------------------------------
# Curated Agent Workflow Playbooks (shared by SKILL.md, MCP prompts, plugin bundles & docs)
# ------------------------------------------------------------------------------------------------
WORKFLOWS: dict[str, dict[str, str]] = {
    "gbench-smoke": {
        "title": "Safe Context Check, Ask User, Preflight & Smoke Check",
        "description": "Inspect host hardware, Docker, saved endpoints & presets via `gbt context`, confirm base URL / model-id / API key / preset with the user, verify preflight, and run a fast smoke check.",
        "body": """# Workflow: Safe Context Check, Ask User, Preflight & Smoke Check

Follow this ordered checklist before running any evaluation:

1. **Take a one-shot environment snapshot (hardware, Docker, runtime sandbox, saved endpoints & presets):**
   ```bash
   gbt context --json
   ```
   *(Or MCP tool `get_environment`, if the optional MCP server is registered.)*
2. **Confirm target endpoint details and preset/suites with the user BEFORE running:**
   - Target **`base_url`** (e.g. `http://127.0.0.1:11434/v1`, `http://127.0.0.1:8080/v1`, or remote OpenAI-compatible URL)
   - Target **`model`** (`model-id`, e.g. `Qwen/Qwen3-32B` or `lfm3:1.7b-nvfp4`)
   - Optional **`api_key_env`** (env var name if the server requires auth)
   - Optional **`tokenizer`** (only required by `gbench --remote-endpoint` when `model` is NOT a valid Hugging Face `org/model` repo ID or local tokenizer directory)
   - Which **preset or eval suites** to run (or let the user pick one of their saved `endpoints` from `gbt context --json`).
   - Never silently default to `active_endpoint`.
3. **Run ad-hoc directly (or save a reusable alias with `gbt endpoint add`):**
   ```bash
   gbt run --base-url <url> --model <model_id> [--api-key-env <VAR>] [--tokenizer <hf_repo>] --preset smoke --dry-run --json
   ```
4. **Run the fast `smoke` preset (streaming NDJSON or background job):**
   ```bash
   gbt run --base-url <url> --model <model_id> [--tokenizer <hf_repo>] --preset smoke --events-jsonl
   ```
5. **Sync SQLite & summarize verbatim `gbench` results:**
   ```bash
   gbt db sync --json
   gbt leaderboard --json
   ```
""",
    },
    "gbench-arena": {
        "title": "Contenders Arena Shoot-out",
        "description": "Benchmark several saved endpoints (models, quants or merged fine-tunes) under one preset, then rank and diff them.",
        "body": """# Workflow: Contenders Arena Shoot-out

1. **List saved endpoints and verify memory fit at target context:**
   ```bash
   gbt context --json
   gbt mem <endpoint> --json
   ```
2. **Launch the Arena (use `--background --json` for long runs):**
   ```bash
   gbt arena --endpoints <ep_a> <ep_b> [<ep_c> ...] --preset smoke --background --json
   gbt wait <job_id> --json
   ```
3. **Rank the contenders:**
   ```bash
   gbt leaderboard --json
   ```
4. **Diff the top two with sample-level details:**
   ```bash
   gbt compare <run_a> <run_b> --details --limit 15 --json
   ```
5. **Inspect remaining failures and refresh dashboards:**
   ```bash
   gbt traces <best_run_id> --failed --limit 10 --json
   gbt db sync --json
   gbt leaderboard --write --json
   ```
""",
    },
    "gbench-diagnose": {
        "title": "Failure Post-Mortem & Trace Export",
        "description": "Pull exact failing sample traces, classify root causes, and export failed traces for fine-tuning or prompt iteration.",
        "body": """# Workflow: Failure Post-Mortem & Trace Export

1. **Identify failing samples in the target run (context-safe truncation):**
   ```bash
   gbt traces <run_id> --failed --limit 20 --truncate 1200 --json
   ```
2. **If comparing against a baseline, pull exact regressed sample pairs:**
   ```bash
   gbt compare <baseline_run_id> <candidate_run_id> --details --limit 20 --json
   ```
3. **Classify failure patterns from the verbatim traces:**
   - **Chat template / stop-token leak** (e.g., extra markdown fences, missing `<|eot|>`)
   - **Tool-call schema drift** (function arguments vs tool definitions)
   - **Edit-format mismatch** (search/replace vs unified diff vs whole-file edits)
   - **Context truncation / compaction pressure** (`finish_reason == "length"`)
   - **Genuine reasoning or knowledge errors**
4. **Export only the failed traces as a targeted dataset for fine-tuning or prompt iteration:**
   ```bash
   gbt export <run_id> -o ./failed-traces --format jsonl --schema chatml --filter failed --json
   ```
""",
    },
    "gbench-gate": {
        "title": "Model / Quant Upgrade Regression Gate",
        "description": "Enforce a deterministic comparability and regression gate before promoting a new quantization, runtime, or fine-tuned model.",
        "body": """# Workflow: Model / Quant Upgrade Regression Gate

1. **Run the candidate on the exact same `gbench` suite/preset as the baseline:**
   ```bash
   gbt run --endpoint <candidate_endpoint> --preset coding --events-jsonl
   ```
2. **Enforce a strict comparability + regression threshold gate:**
   ```bash
   gbt gate --baseline <baseline_run_id> --candidate <candidate_run_id> \\
     --max-regression 2.0 --require-comparable --json
   ```
   - Exit code `0`: PASS — safe to promote.
   - Exit code `1`: FAIL — inspect `failed_benchmarks` and `worst_regressions` in the JSON verdict.
   - Exit code `2`: NOT COMPARABLE — inspect `scaffold_ids` and `divergences` before trusting the delta.
3. **If passed, refresh SQLite, dashboards, and hardware×harness recommendations:**
   ```bash
   gbt db sync --json
   gbt leaderboard --write --json
   gbt recommend --harness <harness_id> --pillar Coding --emit-config --json
   ```
""",
    },
}


# ------------------------------------------------------------------------------------------------
# Agent Skill (SKILL.md) targets & installation
# ------------------------------------------------------------------------------------------------
def skill_targets(cwd: Path | None = None) -> list[dict]:
    """Return ordered standard installation targets for the `gbench-tui` Agent Skill."""
    home = Path.home()
    proj = (cwd or Path.cwd()).resolve()
    return [
        {
            "key": "agents",
            "label": "Universal Agent Skills (~/.agents/skills)",
            "desc": "Antigravity, OpenCode, Codex, Pi, Hermes & Agent Skills standard (Recommended)",
            "dir": home / ".agents" / "skills" / SKILL_NAME,
        },
        {
            "key": "agy",
            "label": "Antigravity Global (~/.gemini/config/skills)",
            "desc": "Antigravity global machine-local skills directory",
            "dir": home / ".gemini" / "config" / "skills" / SKILL_NAME,
        },
        {
            "key": "claude",
            "label": "Claude Code (~/.claude/skills)",
            "desc": "Anthropic Claude Code global skills directory",
            "dir": home / ".claude" / "skills" / SKILL_NAME,
        },
        {
            "key": "cursor",
            "label": "Cursor (~/.cursor/skills)",
            "desc": "Cursor global skills directory",
            "dir": home / ".cursor" / "skills" / SKILL_NAME,
        },
        {
            "key": "opencode",
            "label": "OpenCode (~/.opencode/skills)",
            "desc": "OpenCode global skills directory",
            "dir": home / ".opencode" / "skills" / SKILL_NAME,
        },
        {
            "key": "gemini",
            "label": "Gemini CLI (~/.gemini/skills)",
            "desc": "Gemini CLI global skills directory",
            "dir": home / ".gemini" / "skills" / SKILL_NAME,
        },
        {
            "key": "project",
            "label": f"Current project ({proj.name}/.agents/skills)",
            "desc": "Workspace-local skill committed or scoped to this repository",
            "dir": proj / ".agents" / "skills" / SKILL_NAME,
        },
    ]


def render_skill_md() -> str:
    """Return the complete `SKILL.md` content for AI agents."""
    return f"""---
name: gbench-tui
description: Operate Google DeepMind's `gbench` via `gbench-tui` (`gbt`, `gbench-tui`) using its versioned v1.0 `--json` CLI contract (optional native MCP server `gbt mcp`): validate `JobSpec` plans (`gbt plan`), benchmark any OpenAI-compatible `--base-url` + `--model` (or `--spec job.json`) with `--idempotency-key` and `--background`, estimate VRAM/RAM with `hf-mem`, inspect failing sample traces (`gbt traces`), enforce pass/fail regression gates (`gbt gate`), share live TUI views (`gbt view`), manage human approval gates & annotations (`gbt approve`/`annotate`), recommend hardware- & harness-optimal models (`gbt recommend`), query SQLite (`gbench_results.db`), and export Parquet/JSONL datasets.
---

# `gbench-tui` (`gbt`) Agent Skill (v{__version__})

Use this skill whenever the user wants to benchmark, compare, diagnose failures in, estimate memory for, route models for, or analyze local/remote LLMs using **`gbench-tui`** (backed directly by Google DeepMind's `gbench`).

## Core Rules (Agent Contract v1.0)

1. **ALWAYS inspect the environment FIRST and ASK the user before running:**
   - Start every benchmarking conversation by running **`gbt context --json`** (CLI; or MCP `get_environment` if the optional MCP server is registered). Never blindly scan ports or silently fall back to `active_endpoint`.
   - Unless the user already explicitly specified them, **ASK the user for**:
     - Target **`base_url`** (e.g. `http://127.0.0.1:11434/v1` or remote OpenAI-compatible URL) and **`model`** (`model-id`), plus optional **`api_key_env`** (env var name) if the endpoint requires authentication — OR let them pick one of their saved `endpoints`.
     - Which **preset or eval suites** (and `--eval-limit`) to run.
   - **Tokenizer rule (`gbench` requirement):** If `model` is already a valid Hugging Face `org/model` repo ID (e.g. `LiquidAI/LFM3-1.7B`) or a local tokenizer directory, **no `--tokenizer` flag is needed**. Only ask for `--tokenizer <hf_repo_or_path>` when `model` is an opaque alias (like an Ollama tag `lfm3:1.7b-nvfp4`), because Google DeepMind's `gbench --remote-endpoint` requires it. Pass `--tokenizer-trust-remote-code` for HF tokenizers shipping custom code.
2. **Versioned JSON Contract v1.0 (every `--json` command):**
   - Success envelope: `{{"schema_version":"1.0","ok":true,"data":...}}` (compact JSON on pipes, pretty on TTY).
   - Error envelope: `{{"schema_version":"1.0","ok":false,"error":{{"code":"<closed_enum>","message":"...","hint":"..."}}}}` (including argparse errors!).
   - Exit codes: `0` ok (or queued `awaiting_approval`) · `1` gate regression / run failed / doctor failed · `2` config / invalid args / not comparable / approval required · `124` wait timeout.
   - Discover exact input/output JSON Schemas anytime via **`gbt schema [command] --json`**.
3. **Grounded Answers & Provenance Mandate (CRITICAL):**
   - **Always keep scores 100% verbatim from `gbench`** — never fabricate, rescale, or invent benchmark scores.
   - **ALWAYS cite the exact `run_id`** (from `provenance.run_id`) — and report `comparable` / `scaffold_id` when comparing runs — for every benchmark claim you make to the user.
   - Respect human oversight annotations: check `annotations.valid` / `annotations.note` in `gbt runs --json`, and do not treat runs marked `valid: false` as authoritative.
4. **Token Economy:**
   - Use **`--fields`** (e.g. `--fields id,model,headline` or `--fields model,mean_pct`) and **`--limit` / `--cursor`** on list commands (`runs`, `suites`, `traces`, `leaderboard`, `jobs`, `events`, `recommend`, `metrics`, `db query`) to keep tool outputs compact.
   - Keep summaries by default; request `--details` only when inspecting sample diffs or full score tables.
5. **Plan, Preflight & Safe Retries:**
   - Validate `JobSpec` or run flags first via **`gbt plan --json`** (checks request count, estimated duration, `hf-mem` fit, Docker/bubblewrap/network needs, and approval policy) or `--dry-run` / `--tier preflight`.
   - **Smart Linux container runtime (`--runtime auto`, default):** `auto` automatically routes Linux `bwrap`/`prctl` suites (`cruxeval`, `lcb`, `codeforces`, `nestful`, `acebench`, `scicode`) to the minimal Linux Docker container (`gbench-tui/gbench:latest`, built once via **`gbt docker build`** and verified via `gbt docker check`) on macOS — rewriting `127.0.0.1`/`localhost` to `host.docker.internal` so inference stays native on Apple Silicon — while running natively on Linux hosts and inside Linux microVM sandboxes (such as Docker Sandboxes `sbx`) with zero nested Docker. Docker-sandboxed Coding suites (`bigcodebench`, `multipl_e`, `aider_polyglot`, `swe_bench_*`) stay on `host` against the local Docker daemon.
   - Pass **`--idempotency-key <key>`** and **`--background --json`** for long evals/Arenas so retries never duplicate runs and tool calls never time out. Use **`--resume <run_id>`** to resume partial runs via `gbench --skip-existing`.
   - If a job returns `status: "awaiting_approval"`, inform the human so they can approve it in the `gbt` TUI (`[4] Live run`) or via `gbt approve <job_id>`.
6. **Never leak API keys** — always reference env var names (`--api-key-env MY_API_KEY`), never literal keys.

## Ways to Invoke `gbench-tui`

- **Primary — Non-Interactive CLI + this Skill:** Run `gbt ... --json` from the shell (or `uv run gbt` inside the `gbench-tui` repo, or the installed venv binary `{default_mcp_command()[0]}`). Every workflow below works end-to-end via CLI; no MCP registration is required. Avoid bare `python -m gbtui` unless `.venv` is activated.
- **Optional — Native MCP Server (`gbt mcp`):** Only for clients without a terminal or when typed tools are explicitly wanted. If registered (`gbt install-mcp --target <agent>` or `gbt setup --with-mcp`), tools include `get_environment`, `plan_job`, `view_screen`, `configure_endpoint`, `configure_env`, `manage_docker`, `estimate_memory`, `preflight_run`, `start_run`, `start_arena`, `inspect_traces`, `check_gate`, `recommend_model`.
- **Interactive TUI (Split-Pane Mission Control):** running `gbt` with no arguments opens the curses TUI, which automatically watches external CLI/MCP runs live on `[4] Live run`, surfaces pending approval gates, and auto-refreshes `[5] Results` & `[6] Leaderboard`. Use `gbt view <screen> --text` to see the exact same plain-text snapshot as the human.

## Essential Non-Interactive Workflows

### 1. One-Shot Environment Snapshot, Schema & Explicit Endpoint Setup
```bash
gbt context --json                                            # CALL FIRST: hardware, Docker, sandbox, saved endpoints & presets
gbt context --fields hardware,summary --json                  # token-minimal context projection
gbt schema --json                                             # list all commands, v1.0 envelope, error codes & exit codes
gbt schema run --json                                         # exact Draft 2020-12 input/output JSON Schema for `gbt run`
gbt presets --json                                            # list built-in & custom presets with steps and platform notes
gbt hardware --json                                           # host + CUDA/ROCm or Apple Silicon Metal GPU
gbt endpoint add my-ep --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --active --json
gbt endpoint list --fields name,model,effective_tokenizer --json
gbt endpoint set <name> --tokenizer <hf_id> [--tokenizer-trust-remote-code] --json # update tokenizer/ctx/api-key-env on a saved endpoint
gbt endpoint rm <name> --json                                 # remove a saved endpoint
gbt docker status --json                                      # check Docker daemon & Linux gbench image readiness
gbt docker build                                              # build Linux gbench container (unlocks cruxeval/lcb/nestful on macOS)
gbt docker check --json                                       # verify gbench, Linux prctl & bubblewrap inside the container
gbt env list --json                                           # view non-secret GBENCH_* knobs
gbt env set GBENCH_SANDBOX none --json                        # opt-in for macOS hosts without Linux bubblewrap (ask user first!)
gbt doctor --json                                             # verify transformers, sandbox, Docker, HF_TOKEN, PATH, tokenizers & Skill/MCP health
```

### 2. Estimate Inference Memory with `hf-mem` (Zero Weight Download)
```bash
gbt mem google/gemma-3-4b-it --ctx 8192 --gpu-memory 24GiB --json
gbt mem ~/models/model-Q4_K_M.gguf --ctx 16384 --json
gbt mem <saved-endpoint-name> --json                          # also caches est_mem_gb on the endpoint
```
- **Valid `--kv-cache-dtype` values depend on format**:
  - Safetensors / vLLM: `auto`, `bfloat16`, `float16`, `fp8`, `fp8_e4m3`, `fp8_e5m2`
  - GGUF / llama.cpp: `auto`, `F16`, `BF16`, `F32`, `Q8_0`, `Q4_0`, `Q4_1`, `IQ4_NL`, `Q5_0`, `Q5_1`
  - ONNX: `auto`

### 3. Inspect Catalog & Exact Per-Benchmark Metrics (with Projection & Pagination)
```bash
gbt suites --pillar Coding --fields name,pillar,needs --limit 10 --json
gbt suites --golden --fields id,category,tools --json         # list the 16 Golden Set tasks
gbt metrics --pillar Math --fields name,metric_tag --json     # exact scoring metrics extracted from gbench source
```

### 4. Plan (`JobSpec`), Run `gbench` (with Idempotency & Resume), Stream & Manage Jobs
```bash
# Plan & validate before executing (upstream gbench JobSpec or CLI flags)
gbt plan --spec job.json --json
gbt plan --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --evals gsm8k --eval-limit 10 --json

# Run directly from upstream gbench JobSpec JSON (or stdin `-`)
gbt run --spec job.json --idempotency-key lfm3-gsm8k-v1 --json

# Ad-hoc direct run (no config.json entry required; omit --tokenizer if --model is already a HF org/model)
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --tier evals --evals gsm8k --eval-limit 10 --dry-run --json
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --tier evals --evals gsm8k --eval-limit 5 --idempotency-key lfm3-gsm8k-5 --background --json

# Run Linux-only suites (cruxeval, lcb, nestful, acebench) on macOS via Docker Linux container (native Apple Silicon inference!)
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --evals cruxeval --eval-limit 5 --runtime docker --background --json

# Resume a partial run without re-running completed suites
gbt run --endpoint <name> --tier evals --evals gsm8k ifeval --resume <run_id> --json

# Preflight returns structured per-suite PASS/FAIL + untruncated remediation in --json
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --tier preflight --evals scicode bigcodebench --json

# Stream structured NDJSON progress events
gbt run --endpoint <name> --preset smoke --events-jsonl

# Monitor, wait, cancel or approve/deny background jobs
gbt jobs --active --json
gbt status <job_id> --json
gbt wait <job_id> --timeout 1800 --json
gbt cancel <job_id> --json
gbt approve <job_id> --json                                   # human approval gate
gbt deny <job_id> --reason "too expensive" --json
gbt policy show --json                                        # inspect approval-gate policy
gbt events [job_id] --limit 30 --json
```

### 5. Inspect Failing Traces, Detailed Comparisons & Regression Gates
```bash
# Pull exact failing sample traces (bounded by --limit, --cursor, --fields and --truncate)
gbt traces <run_id> --failed --benchmark bfcl --limit 10 --truncate 1200 --json
gbt traces <run_id> --sample gsm8k:3 --json

# Compare runs with full sample-level regression & improvement diffs (always check `comparable` & `provenance`)
gbt compare <run_a> <run_b> --details --limit 20 --json

# Deterministic pass/fail regression gate (exit 0 = pass, 1 = fail, 2 = not comparable)
gbt gate --baseline <run_a> --candidate <run_b> --max-regression 2.0 --require-comparable --json
```

### 6. Human Oversight: Shared TUI Views & Run Annotations
```bash
gbt view home --text                                          # plain-text snapshot of what the human sees in the TUI
gbt view live --text                                          # active run progress + pending approvals
gbt view results --text                                       # run history with notes & invalid flags
gbt annotate <run_id> --note "ctx=16k nvfp4" --json           # add human note
gbt annotate <run_id> --invalid --reason "wrong template" --json
```

### 7. Route Optimal Local Models & Emit Provider Config
```bash
# Hardware x hf-mem x verbatim gbench recommender + secret-free coding-agent config snippet
gbt recommend --harness claude-code --pillar Coding --ctx 32768 --json
gbt recommend --harness opencode --pillar Coding --emit-config --json
```

### 8. Analyze Results, SQLite DB, Dashboards & Ecosystem Bundles
```bash
gbt runs --fields id,model,status,headline,valid --limit 20 --json
gbt leaderboard --fields model,mean_pct,run_ids --json
gbt leaderboard --write --json                                # writes leaderboard.md, leaderboard.json, leaderboard.html (no stdout noise!)
gbt db sync --json                                            # builds/updates gbench_results.db (respects valid/invalid annotations)
gbt db query "SELECT base_model, quant, mean_pct, est_mem_gb FROM v_model_summary" --json
gbt export -o ./hf-dataset --format parquet --schema chatml --filter failed --json
gbt docs --open                                               # generates offline HTML docs site + llms.txt
gbt export-plugin -o ./gbt-plugins --target all --json        # Antigravity, Claude Code & Gemini CLI extension bundles
```
"""


def render_agents_md() -> str:
    """Return the universal `AGENTS.md` instructions shared across all coding agents (Gemini CLI, OpenCode, Claude Code, Codex, Antigravity, Cursor, Pi, Hermes)."""
    return f"""# `gbench-tui` (`gbt`) — Universal Agent Instructions (v{__version__})

Canonical CLI & TUI companion for Google DeepMind's **`gbench`**. Use this file as the single source of truth across all AI coding agents (**Gemini CLI**, **Antigravity**, **OpenCode**, **Claude Code**, **Codex**, **Cursor**, **Pi**, **Hermes**).

## Core Operating Contract (v1.0)
1. **Inspect environment FIRST, ask user before running:**
   - Call **`gbt context --json`** before any preflight or benchmark (never blindly scan ports or fall back silently to `active_endpoint`).
   - Confirm with the user: target **`base_url`**, **`model`** (`model-id`), optional **`api_key_env`** (env var name, never literal secrets), optional **`tokenizer`** (only required when `model` is not a Hugging Face `org/model` repo ID or local tokenizer dir; pass `--tokenizer-trust-remote-code` for custom HF tokenizers), optional **`--runtime`** (`auto` default: uses Linux Docker on macOS for `cruxeval`/`lcb`/`codeforces`/`nestful`/`acebench`/`scicode` and runs natively on Linux/`sbx`; pass `--runtime docker` on any OS for extra container isolation, or `host`), and desired preset or eval suites.
2. **Versioned JSON Envelope (every non-server `--json` command):**
   - Success: `{{"schema_version":"1.0","ok":true,"data":...}}` (compact single-line JSON on pipes; pretty JSON only in an interactive TTY).
   - Error: `{{"schema_version":"1.0","ok":false,"error":{{"code":"<closed_enum>","message":"...","hint":"..."}}}}` (including argparse errors -> `code: "invalid_args"` and unexpected runtime errors -> `code: "internal_error"`; never raw Python tracebacks).
   - Exit codes: `0` ok (or queued `awaiting_approval`) · `1` regression gate / doctor / run failed · `2` invalid args / config / not comparable / approval required / missing dependency · `124` wait timeout.
   - Discover Draft 2020-12 input/output schemas anytime with **`gbt schema [command] --json`**.
3. **100% Verbatim `gbench` Fidelity & Grounded Citations (MANDATORY):**
   - Never fabricate, rescale, or modify any benchmark score.
   - **Always cite the exact `run_id`** (from `provenance.run_id`) — and report `comparable` / `scaffold_id` on comparisons — for every benchmark claim.
   - Respect human annotations in `gbt runs --json`: never treat runs marked `valid: false` as authoritative.
4. **Plan, Preflight & Safe Retries (Upstream `JobSpec`):**
   - Validate plans first with **`gbt plan [--spec job.json] --json`** (request count, estimated duration, `hf-mem` memory fit, Docker/bubblewrap/network checks, approval policy) or `--dry-run` / `--tier preflight`.
   - Run with **`gbt run --spec job.json --idempotency-key <key> --background --json`** (or ad-hoc `--base-url` + `--model`) so retries never duplicate runs and tool calls never time out.
   - Resume partial runs with **`--resume <run_id>`** (`gbench --skip-existing`).
5. **Token Economy:**
   - Use **`--fields`** (e.g. `--fields id,model,headline` or `--fields model,mean_pct,run_ids`) and **`--limit` / `--cursor`** on list commands (`runs`, `suites`, `traces`, `leaderboard`, `jobs`, `events`, `recommend`, `metrics`, `db query`).
   - Keep summaries by default; pass `--details` only when inspecting sample-level diffs or full score tables.
6. **Human Oversight & Split-Pane Mission Control:**
   - If a run returns `status: "awaiting_approval"`, notify the human so they can approve or deny it in the `gbt` TUI (`[4] Live run`) or via `gbt approve <job_id>` / `gbt deny <job_id>`.
   - Use **`gbt view <screen> --text`** (`home`, `endpoints`, `live`, `results`, `leaderboard`, `suites`) to share the exact plain-text view the human sees in the TUI.
7. **Zero Secret Leakage:**
   - Always pass environment variable names (`--api-key-env MY_API_KEY`), never literal tokens or API keys.

## Essential Command Map
- Environment & schema: `gbt context --json` · `gbt schema [cmd] --json` · `gbt doctor --json` · `gbt docker status|build|check --json`
- Memory fit (`hf-mem`): `gbt mem <target> --ctx 32768 --gpu-memory 24GiB --json`
- Plan & execute: `gbt plan --spec job.json [--runtime docker] --json` · `gbt run --spec job.json [--runtime docker|auto] --idempotency-key <k> --background --json` · `gbt wait <job_id> --json`
- Diagnose & gate: `gbt traces <run_id> --failed --truncate 1200 --json` · `gbt compare <a> <b> --details --json` · `gbt gate --baseline <a> --candidate <b> --require-comparable --json`
- Oversight & views: `gbt view home --text` · `gbt annotate <run_id> --note "..." --json` · `gbt policy show --json` · `gbt approve <job_id> --json`
- Route & query: `gbt recommend --harness opencode --pillar Coding --emit-config --json` · `gbt db sync --json` · `gbt db query "SELECT * FROM v_model_summary" --json`
"""


def render_gemini_md() -> str:
    """Return `GEMINI.md` referencing the universal `AGENTS.md` instructions for Gemini CLI."""
    return """# `gbench-tui` (`gbt`) — Gemini CLI Context

All agent operating rules, CLI Contract v1.0, `JobSpec` planning, provenance citations, token-economy flags, and human oversight workflows live in the universal **`AGENTS.md`**:

@AGENTS.md

## Gemini CLI Specifics
- Prefer `gbt recommend --harness gemini-cli --pillar Coding --json` when routing models for Gemini CLI.
- Workflow slash commands bundled with this extension: `/gbench-smoke`, `/gbench-arena`, `/gbench-diagnose`, `/gbench-gate`.
"""


def install_skill(target_dir: Path) -> Path:
    """Write `SKILL.md` into `target_dir` and return the created file path."""
    target_dir = Path(target_dir).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)
    skill_file = target_dir / "SKILL.md"
    skill_file.write_text(render_skill_md(), encoding="utf-8")
    return skill_file


def uninstall_skill(target_dir: Path) -> bool:
    """Remove `SKILL.md` from `target_dir` (and `target_dir` if empty). Returns True if removed."""
    target_dir = Path(target_dir).expanduser()
    skill_file = target_dir / "SKILL.md"
    if not skill_file.is_file():
        return False
    skill_file.unlink()
    try:
        target_dir.rmdir()
    except OSError:
        pass
    return True


def installed_targets(cwd: Path | None = None) -> list[dict]:
    """Return subset of standard targets where `SKILL.md` is currently installed."""
    return [t for t in skill_targets(cwd=cwd) if (t["dir"] / "SKILL.md").is_file()]


def _strip_jsonc(text: str) -> str:
    """Strip // line comments, /* block comments */, and trailing commas outside JSON strings."""
    out: list[str] = []
    i = 0
    n = len(text)
    in_str = False
    esc = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    cleaned = "".join(out)
    # Remove trailing commas before } or ]
    return re.sub(r",(\s*[}\]])", r"\1", cleaned)


def load_json_config(path: Path) -> dict[str, Any]:
    """Read a JSON or JSONC config file into a dict (empty dict on parse error)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    for candidate in (text, _strip_jsonc(text)):
        try:
            raw = json.loads(candidate)
            if isinstance(raw, dict):
                return raw
        except ValueError:
            continue
    return {}


def opencode_config_path(home: Path | None = None) -> Path:
    """Resolve OpenCode's active global config path (`opencode.jsonc` takes precedence over `opencode.json`)."""
    h = home or Path.home()
    d = h / ".config" / "opencode"
    jsonc = d / "opencode.jsonc"
    if jsonc.is_file():
        return jsonc
    return d / "opencode.json"


# ------------------------------------------------------------------------------------------------
# Native MCP Server Configuration Installer (`gbt install-mcp`)
# ------------------------------------------------------------------------------------------------
def mcp_targets(cwd: Path | None = None) -> list[dict[str, Any]]:
    """Return standard MCP config targets for Antigravity, Claude Code, Cursor, OpenCode & current project."""
    home = Path.home()
    proj = (cwd or Path.cwd()).resolve()
    oc_path = opencode_config_path(home)
    return [
        {
            "key": "agy",
            "label": "Antigravity (~/.gemini/config/mcp_config.json)",
            "desc": "Global Antigravity MCP server configuration",
            "path": home / ".gemini" / "config" / "mcp_config.json",
            "schema": "mcpServers",
        },
        {
            "key": "claude",
            "label": "Claude Code (~/.claude.json)",
            "desc": "Global Claude Code MCP server configuration",
            "path": home / ".claude.json",
            "schema": "mcpServers",
        },
        {
            "key": "cursor",
            "label": "Cursor (~/.cursor/mcp.json)",
            "desc": "Global Cursor MCP server configuration",
            "path": home / ".cursor" / "mcp.json",
            "schema": "mcpServers",
        },
        {
            "key": "opencode",
            "label": f"OpenCode (~/.config/opencode/{oc_path.name})",
            "desc": "Global OpenCode MCP server configuration",
            "path": oc_path,
            "schema": "opencode",
        },
        {
            "key": "project",
            "label": f"Current project ({proj.name}/.mcp.json)",
            "desc": "Workspace-local MCP config (Claude Code, Cursor, Antigravity)",
            "path": proj / ".mcp.json",
            "schema": "mcpServers",
        },
    ]


def default_mcp_command() -> tuple[str, list[str]]:
    """Resolve the exact working `(command, args)` for `gbt mcp` from the current Python environment.

    Using the sibling `gbt` script next to `sys.executable` (without resolving the venv python symlink)
    ensures MCP hosts launch the exact virtualenv containing `gbench` and `gbench-tui`, even under a
    minimal GUI PATH or when a stale global `gbt` shim exists in `~/.local/bin`.
    """
    exe = Path(sys.executable)
    for cand in (exe.parent / "gbt", exe.parent / "gbt.exe"):
        if cand.is_file() and os.access(cand, os.X_OK):
            return (str(cand), ["mcp"])
    return (str(exe), ["-m", "gbtui", "mcp"])


def _mcp_entry(command: str = "auto", args: list[str] | None = None, schema: str = "mcpServers") -> dict[str, Any]:
    if not command or command == "auto":
        cmd, default_args = default_mcp_command()
        argv = list(args) if args is not None else default_args
    else:
        cmd = command
        argv = list(args) if args is not None else ["mcp"]
    if schema == "opencode":
        return {
            "type": "local",
            "command": [cmd, *argv],
            "enabled": True,
        }
    return {
        "command": cmd,
        "args": argv,
    }


def _atomic_write_json_file(p: Path, data: dict[str, Any]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=str(p.parent), prefix=f".{p.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, p)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def install_mcp(
    config_path: Path,
    *,
    command: str = "auto",
    args: list[str] | None = None,
    schema: str = "mcpServers",
    server_name: str = MCP_SERVER_NAME,
) -> Path:
    """Safely merge the `gbench-tui` MCP stdio server entry into `config_path` (JSON or JSONC) without clobbering existing keys."""
    p = Path(config_path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    data = load_json_config(p) if p.is_file() else {}
    root_key = "mcp" if schema == "opencode" else "mcpServers"
    servers_obj = data.get(root_key)
    if not isinstance(servers_obj, dict):
        servers_obj = {}
    servers_obj[server_name] = _mcp_entry(command=command, args=args, schema=schema)
    data[root_key] = servers_obj
    _atomic_write_json_file(p, data)
    return p


def uninstall_mcp(
    config_path: Path,
    *,
    schema: str = "mcpServers",
    server_name: str = MCP_SERVER_NAME,
) -> bool:
    """Remove only `server_name` from `config_path`, leaving all other MCP servers untouched."""
    p = Path(config_path).expanduser()
    if not p.is_file():
        return False
    data = load_json_config(p)
    if not data:
        return False
    root_key = "mcp" if schema == "opencode" else "mcpServers"
    servers_obj = data.get(root_key)
    if not isinstance(servers_obj, dict) or server_name not in servers_obj:
        return False
    del servers_obj[server_name]
    data[root_key] = servers_obj
    _atomic_write_json_file(p, data)
    return True


def is_mcp_installed(config_path: Path, *, schema: str = "mcpServers", server_name: str = MCP_SERVER_NAME) -> bool:
    p = Path(config_path).expanduser()
    if not p.is_file():
        return False
    data = load_json_config(p)
    root_key = "mcp" if schema == "opencode" else "mcpServers"
    return isinstance(data, dict) and isinstance(data.get(root_key), dict) and server_name in data[root_key]


def installed_mcp_targets(cwd: Path | None = None) -> list[dict[str, Any]]:
    return [t for t in mcp_targets(cwd=cwd) if is_mcp_installed(t["path"], schema=t["schema"])]


# ------------------------------------------------------------------------------------------------
# Native Plugin Bundle Exporter (`gbt export-plugin`) — Antigravity & Claude Code
# ------------------------------------------------------------------------------------------------
def export_plugin(
    out_dir: Path,
    *,
    target: str = "all",
    command: str = "gbt",
) -> dict[str, Any]:
    """Generate ready-to-install plugin/extension bundles for Antigravity, Claude Code, and Gemini CLI."""
    root = Path(out_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    created_files: list[str] = []
    targets = ("agy", "claude", "gemini") if target == "all" else (target,)

    if "agy" in targets:
        agy_dir = root / "antigravity" / SKILL_NAME
        (agy_dir / "skills" / SKILL_NAME).mkdir(parents=True, exist_ok=True)
        (agy_dir / "workflows").mkdir(parents=True, exist_ok=True)

        plugin_manifest = {
            "name": SKILL_NAME,
            "version": __version__,
            "description": "Verbatim Google DeepMind gbench benchmarking, hf-mem, Contenders Arena, JobSpec planning, failure trace diagnostics & hardware-aware model routing.",
            "skills": [f"skills/{SKILL_NAME}"],
            "mcpConfig": "mcp_config.json",
            "workflows": [f"workflows/{wf_id}.md" for wf_id in WORKFLOWS],
        }
        p_json = agy_dir / "plugin.json"
        p_json.write_text(json.dumps(plugin_manifest, indent=2) + "\n", encoding="utf-8")
        created_files.append(str(p_json))

        sk_p = agy_dir / "skills" / SKILL_NAME / "SKILL.md"
        sk_p.write_text(render_skill_md(), encoding="utf-8")
        created_files.append(str(sk_p))

        mcp_p = agy_dir / "mcp_config.json"
        mcp_p.write_text(
            json.dumps({"mcpServers": {MCP_SERVER_NAME: _mcp_entry(command=command)}}, indent=2) + "\n",
            encoding="utf-8",
        )
        created_files.append(str(mcp_p))

        for wf_id, wf in WORKFLOWS.items():
            wf_p = agy_dir / "workflows" / f"{wf_id}.md"
            wf_p.write_text(f"---\nname: {wf_id}\ndescription: {wf['description']}\n---\n\n{wf['body']}", encoding="utf-8")
            created_files.append(str(wf_p))

    if "claude" in targets:
        cc_dir = root / "claude-code" / SKILL_NAME
        (cc_dir / ".claude-plugin").mkdir(parents=True, exist_ok=True)
        (cc_dir / "skills" / SKILL_NAME).mkdir(parents=True, exist_ok=True)
        (cc_dir / "commands").mkdir(parents=True, exist_ok=True)

        cc_manifest = {
            "name": SKILL_NAME,
            "version": __version__,
            "description": "Operate Google DeepMind's gbench via gbench-tui (MCP server, Agent Skill & slash-command playbooks).",
            "author": {"name": "emi-dm"},
            "license": "Apache-2.0",
            "skills": "./skills/",
            "commands": "./commands/",
            "mcpServers": "./.mcp.json",
        }
        cc_p = cc_dir / ".claude-plugin" / "plugin.json"
        cc_p.write_text(json.dumps(cc_manifest, indent=2) + "\n", encoding="utf-8")
        created_files.append(str(cc_p))

        sk_p = cc_dir / "skills" / SKILL_NAME / "SKILL.md"
        sk_p.write_text(render_skill_md(), encoding="utf-8")
        created_files.append(str(sk_p))

        mcp_p = cc_dir / ".mcp.json"
        mcp_p.write_text(
            json.dumps({"mcpServers": {MCP_SERVER_NAME: _mcp_entry(command=command)}}, indent=2) + "\n",
            encoding="utf-8",
        )
        created_files.append(str(mcp_p))

        for wf_id, wf in WORKFLOWS.items():
            cmd_p = cc_dir / "commands" / f"{wf_id}.md"
            cmd_p.write_text(f"---\ndescription: {wf['description']}\n---\n\n{wf['body']}", encoding="utf-8")
            created_files.append(str(cmd_p))

    if "gemini" in targets:
        gem_dir = root / "gemini-cli" / SKILL_NAME
        (gem_dir / "commands").mkdir(parents=True, exist_ok=True)
        (gem_dir / "skills" / SKILL_NAME).mkdir(parents=True, exist_ok=True)

        gem_manifest = {
            "name": SKILL_NAME,
            "version": __version__,
            "description": "Canonical Google DeepMind gbench CLI & TUI companion: JobSpec planning, verbatim evals, hf-mem, failure traces, regression gates & hardware-aware model routing.",
            "contextFileName": "GEMINI.md",
            "mcpServers": {
                MCP_SERVER_NAME: _mcp_entry(command=command),
            },
        }
        gm_p = gem_dir / "gemini-extension.json"
        gm_p.write_text(json.dumps(gem_manifest, indent=2) + "\n", encoding="utf-8")
        created_files.append(str(gm_p))

        ag_p = gem_dir / "AGENTS.md"
        ag_p.write_text(render_agents_md(), encoding="utf-8")
        created_files.append(str(ag_p))

        gmd_p = gem_dir / "GEMINI.md"
        gmd_p.write_text(render_gemini_md(), encoding="utf-8")
        created_files.append(str(gmd_p))

        sk_p = gem_dir / "skills" / SKILL_NAME / "SKILL.md"
        sk_p.write_text(render_skill_md(), encoding="utf-8")
        created_files.append(str(sk_p))

        for wf_id, wf in WORKFLOWS.items():
            toml_p = gem_dir / "commands" / f"{wf_id}.toml"
            desc_esc = wf["description"].replace('"', '\\"')
            body_esc = wf["body"].replace('"""', '\\"\\"\\"')
            toml_p.write_text(
                f'description = "{desc_esc}"\nprompt = """\n{body_esc}\n"""\n',
                encoding="utf-8",
            )
            created_files.append(str(toml_p))

    return {
        "out_dir": str(root),
        "targets": list(targets),
        "files": created_files,
        "count": len(created_files),
    }
