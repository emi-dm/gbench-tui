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
    "gbench-lora-sweep": {
        "title": "Autonomous LoRA Scale Sweep & Sweet-Spot Finder",
        "description": "Sweep a local LoRA adapter across scales (0.0 baseline -> 1.25), compare regressions vs base, and plot the Pareto frontier.",
        "body": """# Workflow: Autonomous LoRA Scale Sweep & Sweet-Spot Finder

1. **Verify memory fit for base GGUF + LoRA at target context:**
   ```bash
   gbt mem <gguf_endpoint> --lora <lora.gguf> --ctx 32768 --json
   ```
2. **Verify Harness Lens alignment for the target coding harness:**
   ```bash
   gbt harness-lens check <gguf_endpoint> --evals cruxeval bfcl --json
   ```
3. **Launch the LoRA Scale Arena (use `--background --json` for long sweeps):**
   ```bash
   gbt arena --endpoint <gguf_endpoint> --lora <lora.gguf> --scales 0.0 0.5 0.75 1.0 1.25 --preset smoke --background --json
   gbt wait <job_id> --json
   ```
4. **Compare each candidate scale against the `0.0` baseline with sample diffs:**
   ```bash
   gbt compare <base_run_id> <best_scale_run_id> --details --limit 15 --json
   ```
5. **Inspect any remaining failures and build updated visual dashboards:**
   ```bash
   gbt traces <best_scale_run_id> --failed --limit 10 --json
   gbt db sync --json
   gbt leaderboard --write --json
   ```
""",
    },
    "gbench-diagnose": {
        "title": "Failure Post-Mortem & Harness Alignment",
        "description": "Pull exact failing sample traces, classify root causes against Harness Lens specs, and export failed traces for fine-tuning.",
        "body": """# Workflow: Failure Post-Mortem & Harness Alignment

1. **Identify failing samples in the target run (context-safe truncation):**
   ```bash
   gbt traces <run_id> --failed --limit 20 --truncate 1200 --json
   ```
2. **If comparing against a baseline, pull exact regressed sample pairs:**
   ```bash
   gbt compare <baseline_run_id> <candidate_run_id> --details --limit 20 --json
   ```
3. **Cross-check failure patterns against the target coding harness specification:**
   ```bash
   gbt harness-lens show <harness_id> --json
   gbt harness-lens check <endpoint> --harness <harness_id> --json
   ```
   Classify failures into:
   - **Chat template / stop-token leak** (e.g., extra markdown fences, missing `<|eot|>`)
   - **Tool-call schema drift** (function arguments vs harness tool definitions)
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
        "description": "Enforce a deterministic comparability and regression gate before promoting a new quantization, runtime, or LoRA.",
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
description: Operate Google DeepMind's `gbench` via `gbench-tui` (`gbt`, `gbtui`, `gbench-tui`) via its non-interactive `--json` CLI (optional native MCP server `gbt mcp`): benchmark any OpenAI-compatible `--base-url` + `--model` (with optional `--api-key-env` and `--tokenizer`) or saved endpoints, estimate VRAM/RAM with `hf-mem`, run verbatim `gbench` evals/presets/LoRA Arenas (with async `--background` jobs and `--events-jsonl`), inspect failing sample traces (`gbt traces`), enforce pass/fail regression gates (`gbt gate`), recommend hardware- & harness-optimal models (`gbt recommend`), query SQLite (`gbench_results.db`), and export Parquet/JSONL datasets.
---

# `gbench-tui` (`gbt`) Agent Skill (v{__version__})

Use this skill whenever the user wants to benchmark, compare, diagnose failures in, estimate memory for, route models for, or analyze local/remote LLMs and LoRA adapters using **`gbench-tui`** (backed directly by Google DeepMind's `gbench`).

## Core Rules

1. **ALWAYS inspect the environment FIRST and ASK the user before running:**
   - Start every benchmarking conversation by running **`gbt context --json`** (CLI; or MCP `get_environment` if the optional MCP server is registered). Never blindly scan ports or silently fall back to `active_endpoint`.
   - Unless the user already explicitly specified them, **ASK the user for**:
     - Target **`base_url`** (e.g. `http://127.0.0.1:11434/v1` or remote OpenAI-compatible URL) and **`model`** (`model-id`), plus optional **`api_key_env`** (env var name) if the endpoint requires authentication — OR let them pick one of their saved `endpoints`.
     - Which **preset or eval suites** (and `--eval-limit`) to run.
   - **Tokenizer rule (`gbench` requirement):** If `model` is already a valid Hugging Face `org/model` repo ID (e.g. `LiquidAI/LFM3-1.7B`) or a local tokenizer directory, **no `--tokenizer` flag is needed**. Only ask for `--tokenizer <hf_repo_or_path>` when `model` is an opaque alias (like an Ollama tag `lfm3:1.7b-nvfp4`), because Google DeepMind's `gbench --remote-endpoint` requires it.
2. **Always keep scores 100% verbatim from `gbench`** — never fabricate, rescale, or invent benchmark scores.
3. **Prefer `--json` / `--events-jsonl` CLI flags** when inspecting output programmatically (or MCP tools, only if `gbt mcp` is already registered in this agent).
4. **Always run `--dry-run` or `--tier preflight` first** before committing to expensive evaluation suites.
   - **macOS caveat:** `cruxeval` and `lcb` require Linux `prctl`/bubblewrap and report `INFRA REQUIRED` on macOS even with `GBENCH_SANDBOX=none`. Golden `code_canonical` and `scicode` work on macOS with explicit `GBENCH_SANDBOX=none` opt-in (ask user first!). Docker-sandboxed Coding suites (`bigcodebench`, `multipl_e`, `aider_polyglot`, `swe_bench_*`, etc.) require Docker running + locally built `gbench` images.
5. **Use `--background --json` + `gbt status` / `gbt wait`** for long evals or LoRA Arenas so tool calls never time out.
6. **Never leak API keys** — always reference env var names (`--api-key-env MY_API_KEY`), never literal keys.

## Ways to Invoke `gbench-tui`

- **Primary — Non-Interactive CLI + this Skill:** Run `gbt ... --json` from the shell (or `uv run gbt` inside the `gbench-tui` repo, or the installed venv binary `{default_mcp_command()[0]}`). Every workflow below works end-to-end via CLI; no MCP registration is required. Avoid bare `python -m gbtui` unless `.venv` is activated (system Python won't have `gbench` installed).
- **Optional — Native MCP Server (`gbt mcp`):** Only for clients without a terminal or when typed tools are explicitly wanted. If the user has registered it (`gbt install-mcp --target <agent>` or `gbt setup --with-mcp`), the equivalent tools are `get_environment`, `configure_endpoint`, `configure_env`, `estimate_memory`, `preflight_run`, `start_run`, `inspect_traces`, `check_gate`, `recommend_model`. Do not register it on the user's behalf unless asked.
- **Interactive TUI (Split-Pane Mission Control):** running `gbt` with no arguments opens the curses TUI, which automatically watches external CLI/MCP runs live on `[4] Live run` and auto-refreshes `[5] Results` & `[6] Leaderboard`.

## Essential Non-Interactive Workflows

### 1. One-Shot Environment Snapshot & Explicit Endpoint Setup
```bash
gbt context --json                                            # CALL FIRST: hardware, Docker, sandbox, saved endpoints & presets
gbt presets --json                                            # list built-in & custom presets with steps and platform notes
gbt hardware --json                                           # host + CUDA/ROCm or Apple Silicon Metal GPU
gbt endpoint add my-ep --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --active --json
gbt endpoint list --json                                      # inspect saved endpoints & effective --tokenizer
gbt endpoint set <name> --tokenizer <hf_id> --json            # update tokenizer/ctx/api-key-env on a saved endpoint
gbt endpoint rm <name> --json                                 # remove a saved endpoint
gbt env list --json                                           # view non-secret GBENCH_* knobs
gbt env set GBENCH_SANDBOX none --json                        # opt-in for macOS hosts without Linux bubblewrap (ask user first!)
gbt doctor --json                                             # verify transformers, sandbox, Docker, PATH, tokenizers & Skill/optional MCP health
gbt import-gguf ~/models --recursive --add --json             # optional: import local GGUF models for llama-server auto-start
```

### 2. Estimate Inference Memory with `hf-mem` (Zero Weight Download)
```bash
gbt mem google/gemma-3-4b-it --ctx 8192 --gpu-memory 24GiB --json
gbt mem ~/models/model-Q4_K_M.gguf --ctx 16384 --lora ~/loras/a.gguf --json
gbt mem <saved-endpoint-name> --json        # also caches est_mem_gb on the endpoint
```
- **Valid `--kv-cache-dtype` values depend on format**:
  - Safetensors / vLLM: `auto`, `bfloat16`, `float16`, `fp8`, `fp8_e4m3`, `fp8_e5m2`
  - GGUF / llama.cpp: `auto`, `F16`, `BF16`, `F32`, `Q8_0`, `Q4_0`, `Q4_1`, `IQ4_NL`, `Q5_0`, `Q5_1`
  - ONNX: `auto`

### 3. Inspect Catalog & Exact Per-Benchmark Metrics
```bash
gbt suites --json                           # compact summary of all official gbench suites + pillars + needs (add --verbose for full canonical_sync)
gbt suites --pillar Coding --json           # filter by pillar (Coding, Math, General Knowledge, Long Context, Tool Use, Multimodal)
gbt suites --golden --json                  # list the 16 Golden Set tasks
gbt metrics --pillar Math --json            # exact scoring metrics extracted from gbench source
```

### 4. Run `gbench` (Ad-Hoc or Saved Endpoint), Stream NDJSON & Manage Jobs
```bash
# Ad-hoc direct run (no config.json entry required; omit --tokenizer if --model is already a HF org/model)
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --tier evals --evals gsm8k --eval-limit 10 --dry-run --json
gbt run --base-url https://api.example.com/v1 --model Qwen/Qwen3-32B --api-key-env MY_API_KEY --preset smoke --eval-limit 5 --background --json

# Preflight returns structured per-suite PASS/FAIL + untruncated remediation in --json
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --tier preflight --evals scicode bigcodebench --json

# Stream structured NDJSON progress events
gbt run --endpoint <name> --preset smoke --events-jsonl

# Launch detached background job (returns job_id immediately)
gbt run --endpoint <name> --preset smoke --eval-limit 5 --background --json
gbt arena --endpoint <gguf-ep> --lora ~/loras/a.gguf --scales 0.0 0.5 0.75 1.0 1.25 --preset smoke --background --json

# Monitor, wait, or cancel background jobs & inspect event history
gbt jobs --active --json
gbt status <job_id> --json
gbt wait <job_id> --timeout 1800 --json
gbt cancel <job_id> --json
gbt events [job_id] --limit 30 --json
```

### 5. Inspect Failing Traces, Detailed Comparisons & Regression Gates
```bash
# Pull exact failing sample traces (bounded by --limit and --truncate for context safety)
gbt traces <run_id> --failed --benchmark bfcl --limit 10 --truncate 1200 --json
gbt traces <run_id> --sample gsm8k:3 --json

# Compare runs with full sample-level regression & improvement diffs
gbt compare <run_a> <run_b> --details --limit 20 --json

# Deterministic pass/fail regression gate (exit 0 = pass, 1 = fail, 2 = not comparable)
gbt gate --baseline <run_a> --candidate <run_b> --max-regression 2.0 --require-comparable --json
```

### 6. Inspect Coding-Agent Harnesses & Route Optimal Models
```bash
gbt harness-lens list [--sync] --json        # bundled 8 core harnesses or sync all 47 from harness-hub/harness-lens
gbt harness-lens show opencode --json        # all 10 verified dimensions (system_prompt, tools, edit_format, compaction, permissions…)
gbt harness-lens compare opencode pi --json  # side-by-side diff across all 10 dimensions
gbt harness-lens check <endpoint> --evals bfcl lcb --json

# Hardware x hf-mem x gbench x Harness Lens recommender + provider config snippet
gbt recommend --harness claude-code --pillar Coding --ctx 32768 --json
gbt recommend --harness opencode --pillar Coding --emit-config --json
```

### 7. Analyze Results, Merge Shards & Generate Dashboards
```bash
gbt runs --json
gbt merge shard-0 shard-1 -o merged --dry-run --json
gbt leaderboard --write --json              # writes leaderboard.md, leaderboard.json, leaderboard.html (Radar + Pareto)
gbt results-web --open                      # generates offline results.html (Traces + A/B diff)
gbt docs --open                             # generates multi-page offline HTML documentation site
```

### 8. SQLite DB (`gbench_results.db`) & Dataset Export
```bash
gbt db sync --json                          # builds/updates gbench_results.db (runs, scores, benchmarks, v_leaderboard, v_model_summary)
gbt db query "SELECT base_model, quant, adapter, mean_pct, est_mem_gb FROM v_model_summary" --json
gbt db export-submission -o ./submission --json  # secret-redacted community DB bundle
gbt export -o ./hf-dataset --format parquet --schema chatml --filter failed --json
```
*(Standard SQLite file — also directly queryable via MCP `query_results_db`, `sqlite3`, or DuckDB.)*

### 9. Optional Native MCP Server & Plugin Bundles (opt-in)
```bash
gbt mcp                                     # start stdio MCP server (tools, resources & workflow prompts)
gbt install-mcp --target <agent>            # opt-in: register `gbt mcp` (agy|claude|cursor|opencode|project|all)
gbt export-plugin -o ./gbt-plugins          # generate Antigravity & Claude Code plugin bundles
```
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
    """Generate ready-to-install plugin bundles for Antigravity (`plugin.json`) and Claude Code (`.claude-plugin`)."""
    root = Path(out_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    created_files: list[str] = []
    targets = ("agy", "claude") if target == "all" else (target,)

    if "agy" in targets:
        agy_dir = root / "antigravity" / SKILL_NAME
        (agy_dir / "skills" / SKILL_NAME).mkdir(parents=True, exist_ok=True)
        (agy_dir / "workflows").mkdir(parents=True, exist_ok=True)

        plugin_manifest = {
            "name": SKILL_NAME,
            "version": __version__,
            "description": "Verbatim Google DeepMind gbench benchmarking, hf-mem, LoRA Scale Arena, Harness Lens, failure trace diagnostics & hardware-aware model routing.",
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

    return {
        "out_dir": str(root),
        "targets": list(targets),
        "files": created_files,
        "count": len(created_files),
    }
