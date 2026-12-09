# Agentic Workflows: CLI + Skill (Default), Optional MCP & Mission Control

`gbench-tui` (`gbt`) is designed to work natively alongside **Antigravity (`agy`)**, **Claude Code**, **Gemini CLI**, **OpenCode**, **Cursor**, **Codex**, **Pi**, and **Hermes** — as well as **terminal-less clients** such as **Claude Desktop**.

### Choosing Between CLI + Skill (Default) and Optional MCP (`gbt mcp`)

| Integration | Recommended For | Trade-offs |
|---|---|---|
| **CLI Contract v1.0 + Agent Skill (`SKILL.md` / `AGENTS.md`)** *(Default)* | Any coding agent with shell access (**OpenCode**, **Antigravity**, **Claude Code**, **Gemini CLI**, **Codex**, **Cursor**, **Pi**, **Hermes**) | Zero tool-schema tokens added to non-benchmark chats, zero idle background servers, composable with `--fields` / `--limit` / `--spec -`, and immune to per-agent MCP config churn. |
| **Optional Stdio MCP Server (`gbt mcp`)** *(Opt-in)* | **Clients without a terminal** (e.g. **Claude Desktop**, GUI apps) or locked-down environments that allow only typed MCP tools | Zero-dependency JSON-RPC 2.0 stdio server exposing 18 typed tools, 5 live resources, and 4 prompts — requires `--with-mcp` or `gbt install-mcp`. |

Both surfaces share the exact same underlying core, verbatim `gbench` execution, approval policy, and **Split-Pane Mission Control TUI** (`[4] Live run`).

### Real-World Use Cases

#### When to Use **CLI + Skill** (Default)
1. **Autonomous local dev & tuning loops** (*OpenCode, Antigravity, Claude Code, Gemini CLI, Codex, Cursor*): change a chat template, quantization, or serving flag → `gbt plan` → `gbt run --background` → `gbt gate` → `gbt traces --failed` in one shell session, with zero tool-schema tokens spent during regular coding.
2. **CI/CD regression gates & scripts** (*GitHub Actions, pre-merge hooks, nightly jobs*): run `gbt run --spec job.json --idempotency-key "$GITHUB_SHA"` and fail builds deterministically via `gbt gate --require-comparable` exit codes (`0`/`1`/`2`) without starting an MCP server.
3. **Local models with tight context budgets** (e.g. Ollama Qwen/Gemma/LFM): avoids injecting 17 MCP tool schemas on every turn and cuts JSON payloads up to `-91%` with `--fields`, `--limit`/`--cursor`, and `gbt view --text`.
4. **Split-Pane Mission Control**: your coding agent drives `gbt` in one terminal pane while you supervise progress, approve queued jobs, and inspect results in the `gbt` TUI beside it.

#### When to Use **MCP (`gbt mcp`)** (Opt-in)
1. **Terminal-less desktop & GUI clients** (*Claude Desktop, chat apps with MCP*): estimate VRAM via `hf-mem` (`estimate_memory`), inspect `gbt://leaderboard`, run SQL via `query_results_db`, or launch a smoke benchmark directly from chat without opening a terminal.
2. **Locked-down / policy-governed environments**: teams that block arbitrary shell execution can expose an explicit allowlist of typed, JSON-Schema-validated tools (e.g. read-only analytics: `get_environment`, `estimate_memory`, `inspect_traces`, `query_results_db`).
3. **MCP-native multi-agent orchestrators**: hosts that discover capabilities dynamically via `tools/list`, read live JSON resources (`gbt://context`, `gbt://hardware`, `gbt://runs/latest`), or trigger built-in prompts (`gbench-smoke`, `gbench-gate`) without generating shell commands.

> **Rule of thumb:** If your agent already has a terminal (`bash`/`shell`), use **CLI + Skill** (`gbt setup`). Add **MCP** (`gbt setup --with-mcp` / `gbt install-mcp`) only for clients without a terminal or environments that require per-tool typed allowlists.

---

## 1. Agentic Architecture

```mermaid
flowchart LR
    subgraph Agents["AI Agents"]
        TERM["Coding Agents with Shell<br/>OpenCode · Antigravity · Claude Code · Gemini CLI · Codex · Cursor"]
        NOTERM["Terminal-less / Typed Clients<br/>Claude Desktop · Sandboxed GUI Hosts"]
    end

    subgraph Interface["Agentic Interface Layer"]
        CLI["Agent-First CLI v1.0 (Default)<br/>--json · schema · plan · traces · gate · view"]
        SKILL["SKILL.md · AGENTS.md · GEMINI.md<br/>+ Antigravity / Claude / Gemini Bundles"]
        MCP["gbt mcp (Optional Stdio MCP)<br/>18 Tools · 5 Resources · 4 Prompts"]
    end

    subgraph Core["gbench-tui Core"]
        JOBS["jobs.py (Active Runs · Approval Queue · events.jsonl)"]
        RUN["runner.py & planner.py (Direct gbench.cli & JobSpec)"]
        TRACE["results.py & compare.py (Traces · A/B Diff · Gate)"]
        REC["recommend.py (HW × hf-mem × verbatim gbench)"]
        DB["db.py (gbench_results.db)"]
    end

    subgraph Human["Split-Pane Mission Control"]
        TUI["gbt TUI ([4] Live run · [5] Results · [6] Leaderboard)"]
    end

    TERM --> CLI
    TERM --> SKILL
    NOTERM --> MCP
    TERM -. "opt-in (--with-mcp)" .-> MCP

    CLI --> Core
    MCP --> Core
    JOBS -. "atomic active_runs/*.json heartbeats" .-> TUI
    RUN -. "results_dir auto-refresh" .-> TUI
```

---

## 2. One-Command Setup for New Users & Coding Agents

### Zero-to-Ready One-Line Installer (Fresh Machine)
```bash
curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh
```
This installs `uv` (if missing), installs `gbt` globally via `uv tool install`, and runs **`gbt setup`** automatically to initialize config and install `SKILL.md` in detected coding agents. Agents then drive `gbt` through its `--json` CLI — no MCP registration needed. Pass `--with-mcp` to the installer (or `gbt setup`) to also register the optional `gbt mcp` server.

> **CLI + Skill vs. MCP.** CLI + Skill is the default because it adds zero schema tokens to non-benchmark chats, leaves no idle `gbt mcp` processes behind, and doesn't break when an agent changes its MCP config format. Use MCP only for clients without a terminal, or when you explicitly want typed tools.

Or if you already have `gbt` installed:
```bash
gbt setup --agents auto             # install SKILL.md in detected agents (agy, Claude, Cursor, OpenCode)
gbt setup --agents auto --with-mcp  # ...and also register the optional `gbt mcp` server
gbt doctor --json                   # verify PATH, gbench, Docker, engines, tokenizers & (if registered) MCP binaries
```

### Granular Agent Skill Installation (`SKILL.md`)
```bash
gbt install-skill --target agents   # ~/.agents/skills/gbench-tui/SKILL.md (universal standard)
gbt install-skill --target agy      # ~/.gemini/config/skills/gbench-tui/SKILL.md
gbt install-skill --target claude   # ~/.claude/skills/gbench-tui/SKILL.md
gbt install-skill --target cursor   # ~/.cursor/skills/gbench-tui/SKILL.md
gbt install-skill --target project  # ./.agents/skills/gbench-tui/SKILL.md
gbt install-skill --target all      # install / update all standard locations
gbt install-skill --status          # check currently installed targets
```

### Optional: Register the Native Stdio MCP Server (`gbt mcp`)
Needed **only** for clients without a terminal (such as **Claude Desktop**) or workflows that explicitly require typed MCP tools instead of shell CLI execution. `gbt install-mcp` safely merges a `gbench-tui` entry into each client's MCP configuration **without clobbering existing servers**. By default (`--command auto`), it pins the exact sibling `gbt` binary from your current virtualenv (e.g. `<repo>/.venv/bin/gbt`) — preventing `PATH` stripping issues in desktop/IDE MCP hosts and avoiding stale global shims.

```bash
gbt install-mcp --target agy        # merges into ~/.gemini/config/mcp_config.json
gbt install-mcp --target claude     # merges into ~/.claude.json
gbt install-mcp --target cursor     # merges into ~/.cursor/mcp.json
gbt install-mcp --target opencode   # merges into ~/.config/opencode/opencode.json
gbt install-mcp --target project    # merges into ./.mcp.json
gbt install-mcp --target all        # register across all standard configs
gbt install-mcp --status --json     # inspect registered configs
gbt install-mcp --target agy --uninstall  # remove only gbench-tui
```

For **Claude Desktop** (or any custom MCP host config file), pass `--file`:
```bash
gbt install-mcp --file "$HOME/Library/Application Support/Claude/claude_desktop_config.json" --command auto
```

You can also manage Skill, optional MCP registration, and Plugin export directly inside the TUI via **`g · gbench & DB`** (`K` / `M`) or **`s · Settings`**.

### Export Native Plugin & Extension Bundles
Generate self-contained **Antigravity** (`plugin.json`), **Claude Code** (`.claude-plugin/plugin.json`), and **Gemini CLI** (`gemini-extension.json` + `GEMINI.md` referencing universal `AGENTS.md`) bundles packaging `SKILL.md`, optional MCP config, and all 4 workflow commands:

```bash
gbt export-plugin -o ./gbt-plugins --target all --json
```

```text
gbt-plugins/
├── antigravity/gbench-tui/
│   ├── plugin.json
│   ├── mcp_config.json
│   ├── skills/gbench-tui/SKILL.md
│   └── workflows/{gbench-smoke,gbench-arena,gbench-diagnose,gbench-gate}.md
├── claude-code/gbench-tui/
│   ├── .claude-plugin/plugin.json
│   ├── .mcp.json
│   ├── skills/gbench-tui/SKILL.md
│   └── commands/{gbench-smoke,gbench-arena,gbench-diagnose,gbench-gate}.md
└── gemini-cli/gbench-tui/
    ├── gemini-extension.json
    ├── GEMINI.md                     # references @AGENTS.md
    ├── AGENTS.md                     # universal agent operating contract
    ├── skills/gbench-tui/SKILL.md
    └── commands/{gbench-smoke,gbench-arena,gbench-diagnose,gbench-gate}.toml
```

---

## 3. Configuring `--tokenizer` for Ollama & Remote Endpoints

`gbench` requires `--tokenizer <hf_repo_or_local_path>` whenever evaluating via `--remote-endpoint`. Auto-discovered Ollama / Docker Model Runner / LM Studio endpoints often expose short local tags (such as `lfm3:1.7b-nvfp4` or `gemma3:4b`) rather than a Hugging Face repo ID.

Inspect and set tokenizers cleanly from the CLI or MCP (no manual JSON editing):

```bash
# List endpoints and see which ones need a --tokenizer
gbt endpoint list --json

# Persist a Hugging Face tokenizer ID onto a saved endpoint (matches by name or Ollama model tag)
gbt endpoint set ollama-lfm3-1.7b-nvfp4 --tokenizer LiquidAI/LFM2.5-1.2B-Instruct --ctx 32768 --json

# Or pass --tokenizer as a one-off override on `gbt run` / `gbt arena`
gbt run --endpoint ollama-lfm3-1.7b-nvfp4 --tokenizer LiquidAI/LFM2.5-1.2B-Instruct --preset smoke --dry-run --json
```

- When `ep.model` is already a Hugging Face `org/name` repo ID, `gbt` passes `--tokenizer` automatically.
- Pass `--tokenizer-trust-remote-code` on `gbt endpoint add/set` or `gbt run` for HF tokenizers shipping custom code.
- If a tokenizer is still missing, `gbt run`, `gbt arena`, and MCP `start_run` / `start_arena` fail fast with exit code `2` and an actionable hint instead of launching a broken job.
- `gbt mem <ollama-tag> --json` also resolves saved endpoints by `model` or `served_model_id` and uses their configured `tokenizer` or local `.gguf` automatically.
- **Isolated Linux container runtime & Docker Sandboxes (`--runtime auto|docker` & `sbx`):** Works on **Linux, macOS, and Windows** for safer execution of untrusted model-generated code. Run `gbt docker build` once (and `gbt docker check` to verify `prctl` + `bwrap`) to isolate code-execution suites (`cruxeval`, `lcb`, `nestful`, `acebench`, `codeforces`, `scicode`) inside an ephemeral Linux container while keeping inference native on your host (`host.docker.internal`), or run both your agent and `gbt` inside a Docker Sandbox (`sbx`) microVM with explicit network allowlists. Also available via MCP `manage_docker` and `runtime: "docker" | "auto"`.

---

## 4. Autonomous Eval → Diagnose → Tune → Verify Loop

```mermaid
sequenceDiagram
    participant Agent as Coding Agent (agy / Claude Code)
    participant MCP as gbt mcp / CLI
    participant GB as gbench (verbatim)
    participant TUI as gbt TUI (Mission Control)

    Agent->>MCP: get_environment() [engines, Docker, endpoints, presets]
    MCP-->>Agent: Ollama/llama.cpp/DMR status + ready_for_gbench + presets
    Note over Agent: Ask user which engine, model & preset/suites to run
    Agent->>MCP: estimate_memory + plan_job
    MCP-->>Agent: VRAM/RAM fit, request count & policy check
    Agent->>MCP: start_run(preset="coding", dry_run=true)
    MCP-->>Agent: dry-run validated (0 tokens spent)
    Agent->>MCP: start_arena(endpoints=[a, b, c], preset, background)
    MCP-->>Agent: {job_id} returned immediately
    MCP->>GB: python -m gbench.cli ...
    MCP-->>TUI: active_runs/*.json heartbeats (⚡ MCP RUN)
    GB-->>MCP: verbatim JSON scores + sample_traces
    TUI-->>TUI: auto-refresh [5] Results & [6] Leaderboard
    Agent->>MCP: check_gate(baseline, candidate, max_regression=2.0)
    MCP-->>Agent: verdict (0 pass / 1 fail / 2 not comparable)
    Agent->>MCP: inspect_traces(candidate, failed_only=true)
    MCP-->>Agent: bounded, secret-redacted failing traces
```

### Failure Post-Mortem (`gbt traces` + `gbt compare --details`)
Inspect exact failing sample traces with bounded `--limit` and `--truncate` so agent context windows stay clean:

```bash
gbt traces <run_id> --failed --benchmark bfcl --limit 10 --truncate 1200 --json
gbt traces <run_id> --sample gsm8k:3 --json
gbt compare <baseline_run> <candidate_run> --details --limit 20 --json
```

Classify failure patterns from the verbatim traces, then export failed traces for targeted fine-tuning:

```bash
gbt export <run_id> -o ./failed-traces --format jsonl --schema chatml --filter failed --json
```

### Deterministic Regression Gate (`gbt gate`)
Verify model, quantization, or runtime upgrades with crisp exit codes:

```bash
gbt gate --baseline <run_a> --candidate <run_b> \
  --max-regression 2.0 \
  --require-comparable \
  --benchmarks gsm8k cruxeval \
  --json
```

| Exit Code | Verdict | Meaning |
|---|---|---|
| `0` | `pass` | All checked benchmarks are within `--max-regression`. |
| `1` | `fail` | One or more benchmarks regressed beyond threshold (`failed_benchmarks` & `worst_regressions` included in JSON). |
| `2` | `not_comparable` / `no_overlap` / `error` | Runs diverged according to `gbench` (`scaffold_ids` / `divergences`), had no overlapping benchmarks, or could not be located. |

### Async Background Jobs, NDJSON Streaming & Hooks
Long evals and Arenas never have to block an agent shell call:

```bash
# Stream structured NDJSON progress events to stdout
gbt run --endpoint qwen3-q4 --preset smoke --events-jsonl

# Launch detached background run or Arena (also supports `--preset ... --dry-run`)
gbt arena --endpoints qwen3-q4 qwen3-q8 gemma3-4b \
  --preset coding --background --json

# Monitor, wait, cancel, or inspect event history
gbt jobs --active --json
gbt status <job_id> --json
gbt wait <job_id> --timeout 1800 --json
gbt cancel <job_id> --json
gbt events --limit 30 --json
```

Attach shell triggers via `--on-complete "<cmd>"` (or `Settings → On-complete hook`): hooks receive `GBTUI_EVENT_JSON`, `GBTUI_RUN_ID`, `GBTUI_STATUS`, `GBTUI_RESULT_DIR`, and `GBTUI_EXIT_CODE` with secrets redacted.

---

## 5. Native MCP Reference (`gbt mcp`)

`gbt mcp` implements JSON-RPC 2.0 over stdio using pure Python stdlib (supporting both newline-delimited JSON-RPC and `Content-Length` framing).

### Tools (18)

| Category | Tool | Purpose |
|---|---|---|
| **Context & Config** | `get_environment` | **Call first!** One-shot snapshot: hardware, Docker status, runtime sandbox readiness, saved endpoints & `--tokenizer` readiness, presets with platform notes & ask-before-running protocol |
| | `configure_env` | List, set, or unset non-secret `GBENCH_*` env knobs (`GBENCH_SANDBOX=none`, `GBENCH_SCICODE_EVAL_TIMEOUT_S=120`) |
| | `configure_endpoint` | Add, update, remove, or list saved endpoints (`base_url`, `model`, `api_key_env`, `tokenizer`, `ctx`, `active`) |
| | `estimate_memory` | Zero-download VRAM/RAM/KV-cache fit via `hf-mem` |
| | `list_suites` | Compact `gbench` suites, Golden Set tasks, pillars & exact per-benchmark metrics (`verbose=true` for full metadata) |
| **Execution & Jobs** | `plan_job` | Validate an upstream `gbench` `JobSpec`, estimate requests/duration, `hf-mem` fit, sandbox/network needs & approval policy |
| | `preflight_run` | Run `gbench --preflight` or `--dry-run` safely (supports ad-hoc `base_url` + `model` + `api_key_env` and returns structured per-suite checks) |
| | `start_run` | Launch detached background `gbench` run (supports ad-hoc `base_url` + `model`, `preset` + `eval_limit` overrides, `tokenizer`, `idempotency_key`, `resume`, `dry_run`) |
| | `start_arena` | Launch detached Contenders Arena (2+ endpoints under one preset) |
| | `get_job_status` | Poll a `job_id` or list recent jobs & active runs |
| | `cancel_job` | Terminate a running background job cleanly |
| **Oversight & Views** | `view_screen` | Return a plain-text snapshot of what the human sees in the TUI (`home`, `endpoints`, `live`, `results`, `leaderboard`, `suites`) |
| **Traces & Gates** | `inspect_traces` | Filtered, truncated, secret-redacted per-sample traces |
| | `compare_runs` | `gbench` comparability, benchmark deltas & sample-level regressions/improvements |
| | `check_gate` | Deterministic pass/fail regression gate (`pass` / `fail` / `not_comparable`) |
| **Analytics & Routing** | `query_results_db` | Read-only SQL over `gbench_results.db` (auto-syncs if missing) |
| | `recommend_model` | Hardware × `hf-mem` × verbatim `gbench` ranking + secret-free coding-agent config snippet |
| **Linux Container** | `manage_docker` | Inspect, verify (`prctl` + `bwrap`), or build the Linux `gbench` Docker image (`gbench-tui/gbench:latest`) for isolated code-execution evals on any OS |

### Live JSON Resources (5)
- `gbt://context` — One-shot live environment snapshot (hardware, Docker daemon & image status, runtime sandbox readiness, explicitly saved endpoints, presets & agent guidance)
- `gbt://hardware` — Host `hardware_snapshot`, Apple Silicon Metal GPU / unified memory & RAM stats
- `gbt://endpoints` — Secret-redacted saved endpoints, quantizations & active selection
- `gbt://leaderboard` — Current verbatim local `gbench` leaderboard JSON
- `gbt://runs/latest` — Most recent 25 runs with tier, status, scores & headlines

### Curated Workflow Prompts (4)
- `gbench-smoke` — Safe Preflight & Smoke Check
- `gbench-arena` — Contenders Arena Shoot-out (models / quants under one preset)
- `gbench-diagnose` — Failure Post-Mortem & Harness Alignment
- `gbench-gate` — Model / Quant Upgrade Regression Gate

---

## 6. Split-Pane "Mission Control" Mode

Keep your coding agent (`agy`, Claude Code, OpenCode) in the left pane and **`gbt`** TUI open in the right pane:

```mermaid
flowchart LR
    A["Left Pane: agy / Claude Code<br/>(CLI or gbt mcp)"] -->|"writes heartbeats"| B["~/.cache/gbench-tui/active_runs/<run_id>.json"]
    A -->|"appends lifecycle events"| C["~/.cache/gbench-tui/events.jsonl"]
    A -->|"writes verbatim gbench JSON"| D["results_dir/<run_id>/"]
    B -->|"auto-attach [4] Live run + ⚡ MCP RUN pill"| E["Right Pane: gbt TUI"]
    D -->|"mtime poll auto-refreshes [5] Results & [6] Leaderboard"| E
```

- **Home** displays an **`⚡ MCP RUN`** or **`⚡ CLI RUN`** pill in the hero banner and spins `[4] Live run`.
- **`[4] Live run`** automatically attaches to the external run with progress bars, ETA, redacted log tail, `c` cancel support, and smooth completion handover (`r ▸ inspect`).
- **`[5] Results`** and **`[6] Leaderboard`** detect completed runs automatically and reload live without restarting the TUI.

---

## 7. Hardware- & Harness-Aware Model Routing (`gbt recommend`)

Combine host memory (`sysmem` / `hardware_snapshot`), `hf-mem` fit, and verbatim local `gbench` accuracy + decode `tok/s`:

```bash
gbt recommend --harness claude-code --pillar Coding --ctx 32768 --json
gbt recommend --harness opencode --pillar Coding --emit-config
```

- Filters candidates against `--max-mem-pct` (default `80%` of host VRAM / unified memory).
- Flags **Pareto-optimal** models (accuracy vs memory footprint).
- Identifies unbenchmarked local endpoints that fit your hardware and prints the exact `gbt arena` / `gbt run` command to measure them.
- With `--emit-config`, prints secret-free provider snippets for `claude-code`, `opencode`, `codex`, `aider`, or generic OpenAI-compatible clients (referencing `${ENV_VAR}` placeholders, never literal keys).

---

## 8. Versioned JSON Contract v1.0 (`--json`)

Every CLI subcommand that accepts `--json` guarantees a versioned `schema_version: "1.0"` envelope on stdout — including on `argparse` or runtime errors — never dumping raw Python tracebacks. See **[`gbench` ↔ `gbench-tui` Contract](gbench-contract.md)** for the full schema & closed `ErrorCode` enum, or inspect live via `gbt schema [command] --json`:

```json
{
  "schema_version": "1.0",
  "ok": false,
  "error": {
    "code": "tokenizer_missing",
    "message": "Endpoint 'ollama-lfm3-1.7b-nvfp4' has no --tokenizer set (required by gbench with --remote-endpoint).",
    "hint": "Pass --tokenizer <hf_repo_or_local_path> or save one via `gbt endpoint set ollama-lfm3-1.7b-nvfp4 --tokenizer <id>`."
  }
}
```
