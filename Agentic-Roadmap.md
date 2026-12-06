# `gbench-tui` Agentic Roadmap

> Making **`gbt` (`gbench-tui`)** a first-class companion to **Antigravity (`agy`)**, **Claude Code**, **Codex**, **OpenCode**, **Cursor**, **Pi**, **Hermes**, and any MCP- or Agent-Skills-compatible coding agent.

---

## Vision & Design Principles

`gbench-tui` sits at a unique intersection of local LLM benchmarking: it already owns **hardware introspection**, **memory estimation (`hf-mem`)**, **endpoint management**, **verbatim `gbench` execution**, **sample trace extraction**, **SQLite analytics**, and **Harness Lens** (coding-agent harness specifications).

The goal of this roadmap is to make `gbt` effortless for AI coding agents to operate — and *delightful* for humans working alongside those agents in split terminals — while preserving `gbench-tui`'s core invariants:

1. **100% Verbatim `gbench` Fidelity** — Agents never modify, rescale, or fabricate scores; every metric, verdict, `scaffold_id`, and comparability check originates directly from `gbench`.
2. **Zero Secret Leakage** — Endpoints continue to reference environment variable names (`api_key_env`), and all agent-facing logs/traces pass through `gbench`'s secret redaction (`redact_log_line` / `redact_secrets`).
3. **Structured-First, Stream-Friendly I/O** — Every workflow supports machine-readable JSON / NDJSON and deterministic exit codes without breaking human-friendly CLI output.
4. **Dual-Mode Symbiosis (Agent + Human)** — When an agent drives `gbt` from one terminal pane, an open `gbt` TUI in another pane acts as a live **Mission Control** dashboard.
5. **Lightweight Core, Optional Extras** — Keep the base installation fast (`uv sync`); any heavy protocol or server dependencies live behind clean optional extras or stdlib implementations.

---

## Current Baseline (`v0.2.0`)

`gbench-tui` already has strong agentic foundations:

| Capability | Current Implementation | Module |
|---|---|---|
| **Installable Agent Skill (`SKILL.md`)** | `gbt install-skill --target agents\|claude\|cursor\|project\|all` | `src/gbtui/agent_skill.py` |
| **Structured Read CLI (`--json`)** | `discover`, `suites`, `runs`, `leaderboard`, `compare`, `hardware`, `mem`, `metrics`, `harness-lens`, `db sync`, `db query` | `src/gbtui/cli.py` |
| **Sample Trace Extraction & A/B Diffs** | `results.samples(run)` and `compare.compare_runs()` compute full sample-level `improvements` & `regressions` | `src/gbtui/results.py`, `src/gbtui/compare.py` |
| **Coding-Agent Harness Modeling** | Offline seed + 47-harness sync from `harness-hub/harness-lens` (`claude-code`, `opencode`, `codex`, `gemini-cli`, `pi`, `hermes-agent`, …) + pre-run compatibility checks | `src/gbtui/harness_lens.py` |
| **SQLite + Analytical Views** | Read-only SQL via `gbt db query` over `runs`, `scores`, `benchmarks`, `v_leaderboard`, `v_model_summary` | `src/gbtui/db.py` |
| **Completion Notifications** | Local completion notification hooks | `src/gbtui/notify.py` |

### Key Gaps Today
- `gbt compare --json` only exposes *counts* of `improvements` and `regressions`, not the actual sample traces/diffs that `compare.py` already computes.
- No direct CLI command to inspect failing sample traces (`prompt`, `response_text`, `reasoning`, `gold_answer`).
- `gbt run` and `gbt arena` run synchronously with human-oriented output — no `--background` job handles, `gbt status`, or structured `--events-jsonl` streaming.
- No native **MCP server** (`gbt mcp`) or bundled **Antigravity / Claude Code plugin** manifests.
- An open `gbt` TUI does not automatically watch runs launched externally by an agent CLI.
- No unified recommendation command combining hardware, `hf-mem`, local `gbench` scores, and Harness Lens.

---

## Target Architecture

```mermaid
flowchart LR
    subgraph Agents["AI Coding Agents"]
        AGY["Antigravity (agy)"]
        CC["Claude Code"]
        OC["OpenCode / Codex / Cursor / Pi"]
    end

    subgraph Interface["Agentic Interface Layer"]
        SKILL["SKILL.md & Workflow Runbooks"]
        PLUGIN["Plugins (plugin.json / .claude-plugin)"]
        MCP["gbt mcp (stdio MCP Server)"]
        CLI["Agent-First CLI (--json, --events-jsonl, gate, traces)"]
    end

    subgraph Core["gbench-tui Core"]
        RUNNER["runner.py + Active Run Registry"]
        TRACE["results.py & compare.py"]
        REC["recommend.py (HW x hf-mem x DB x Harness Lens)"]
        DB["db.py (gbench_results.db)"]
        HL["harness_lens.py"]
    end

    subgraph Human["Human Split-Pane Companion"]
        TUI["gbt TUI ([4] Live run, [5] Results, [6] Leaderboard)"]
    end

    Agents --> SKILL
    Agents --> PLUGIN
    Agents --> MCP
    Agents --> CLI

    MCP --> Core
    CLI --> Core
    RUNNER -. "heartbeat & progress JSON" .-> TUI
    DB -. "auto-refresh on complete" .-> TUI
```

---

## Phase 1: Agent-First CLI & Autonomous Eval/Diagnose Loop

**Goal:** Enable an agent to run evaluations safely, monitor progress without shell timeouts or ANSI scraping, inspect exact failures, and enforce pass/fail regression gates.

### 1.1 Failure Trace & Regression Deep-Dive
Expose the rich sample data already extracted by `src/gbtui/results.py` and `src/gbtui/compare.py`:

- **`gbt traces <run_id>`**
  ```bash
  gbt traces <run_id> --failed --benchmark bfcl --limit 10 --json
  gbt traces <run_id> --sample <suite>:<idx> --json
  ```
  Returns structured sample records (`suite`, `idx`, `passed`, `score`, `prompt` / `messages`, `response_text`, `reasoning`, `gold_answer`, `error`, `latency_ms`) with optional `--truncate <chars>` so agents don't blow their context window.
- **`gbt compare <run_a> <run_b> --details [--limit 20] --json`**
  Extends existing `gbt compare` to include actual sample pairs from `res.regressions` and `res.improvements` (not just counts), grouped by benchmark.

### 1.2 Pass/Fail Regression Gate (`gbt gate`)
Give agents and CI pipelines a crisp, deterministic verdict:

```bash
gbt gate --baseline <run_a> --candidate <run_b> \
  --max-regression 2.0 \
  --require-comparable \
  --benchmarks gsm8k cruxeval bfcl \
  --json
```

- **Exit codes:**
  - `0` — Gate passed (within threshold on all checked benchmarks)
  - `1` — Regression threshold exceeded (lists offending benchmarks + worst regressed samples)
  - `2` — Runs missing or not comparable according to `gbench` (`scaffold_ids` / `divergences`) when `--require-comparable` is set

### 1.3 Async Jobs, Status & NDJSON Progress Streaming
Long evals and multi-model Arenas shouldn't block a single agent tool call:

- **`gbt run ... --events-jsonl`** / **`gbt arena ... --events-jsonl`**
  Emits one JSON object per line (`run_started`, `suite_started`, `progress`, `suite_finished`, `run_finished`, `error`) built directly from `gbench`'s `ProgressTracker`.
- **`gbt run ... --background --json`** / **`gbt arena ... --background --json`**
  Spawns a detached worker, records metadata in `~/.cache/gbench-tui/jobs/<job_id>.json`, and returns `{"job_id": "...", "run_id": "...", "pid": ...}` immediately.
- **`gbt jobs [--active] --json`**, **`gbt status <job_id> --json`**, **`gbt cancel <job_id>`**
  Lets agents poll, wait (`gbt wait <job_id> --timeout 600 --json`), or cancel cleanly.

### 1.4 Full `--json` Parity & Quiet Mode
Add `--json` (and `-q` / `--quiet`) across remaining commands in `src/gbtui/cli.py`: `import-gguf`, `export`, `report`, `merge`, `run`, `arena`.

---

## Phase 2: Native MCP Server (`gbt mcp`) & Plugin Packaging

**Goal:** Make `gbt` discoverable as native typed tools & resources inside Antigravity, Claude Code, Cursor, OpenCode, and Codex with one-command setup.

### 2.1 Stdio MCP Server (`gbt mcp`)
Implement `src/gbtui/mcp_server.py` (preferring a minimal stdlib JSON-RPC 2.0 stdio transport or lightweight optional `mcp` extra) wrapping existing core modules without duplicating logic:

| MCP Primitive | Name | Backed By |
|---|---|---|
| **Tool** | `discover_endpoints` | `servers.discover_local()` + `config.load()` |
| **Tool** | `estimate_memory` | `mem_estimate.estimate()` (`hf-mem`) |
| **Tool** | `list_suites` | `catalog.load()` + `metrics.load()` |
| **Tool** | `harness_inspect` / `harness_check` | `harness_lens.py` |
| **Tool** | `preflight_run` | `runner.py` (`--tier preflight` / `--dry-run`) |
| **Tool** | `start_run` / `start_arena` | Async job launcher (Phase 1.3) |
| **Tool** | `get_job_status` / `cancel_job` | Active job registry |
| **Tool** | `inspect_traces` | `results.samples()` (Phase 1.1) |
| **Tool** | `compare_runs` / `check_gate` | `compare.compare_runs()` (Phase 1.1–1.2) |
| **Tool** | `query_results_db` | `db.query()` (read-only SQLite) |
| **Tool** | `recommend_model` | `recommend.py` (Phase 4) |
| **Resource** | `gbt://hardware` | Live `hardware_snapshot` + `sysmem` |
| **Resource** | `gbt://endpoints` | Saved endpoints (redacted, never includes secrets) |
| **Resource** | `gbt://leaderboard` | Current verbatim leaderboard JSON |
| **Resource** | `gbt://runs/latest` | Latest run summaries + statuses |

### 2.2 One-Command Installers & Plugin Bundles
Extend `src/gbtui/agent_skill.py` (and TUI `g · gbench & DB` / `s · Settings`):

- **`gbt install-mcp --target agy|claude|cursor|opencode|project|all`**
  Safely merges a `gbench-tui` stdio server entry (`command: "gbt", args: ["mcp"]`) into the target tool's MCP config (e.g., Antigravity `mcp_config.json`, Claude Code `.mcp.json`, Cursor `.cursor/mcp.json`) without clobbering existing servers.
- **Native Plugin Bundles (`gbt export-plugin`)**
  Generate ready-to-install bundles combining `SKILL.md`, MCP server config, and workflow prompts:
  - Antigravity plugin layout (`plugins/gbench-tui/plugin.json`)
  - Claude Code plugin layout (`.claude-plugin/plugin.json` + skills + commands + `.mcp.json`)
- **`SKILL.md` Polish (`src/gbtui/agent_skill.py`)**
  - Add Antigravity global discovery path (`~/.gemini/config/skills/gbench-tui`) alongside `~/.agents/skills/gbench-tui`.
  - Document the new `traces`, `gate`, `jobs`/`status`, `recommend`, and `mcp` workflows.
  - Fix duplicate `### 7.` section numbering in `render_skill_md()`.

---

## Phase 3: Split-Pane "Mission Control" Mode (Live TUI + Agent Co-Pilot)

**Goal:** Turn a side-by-side terminal setup (`agy` / Claude Code on the left, `gbt` TUI on the right) into a live collaborative workspace.

### 3.1 Shared Active-Run State Registry
- Whenever `runner.py` starts a run or Arena (whether from the TUI, CLI, or `gbt mcp`), write atomic heartbeat snapshots to `~/.cache/gbench-tui/active_runs/<run_id>.json`:
  - `run_id`, `job_id`, `pid`, `origin` (`tui` | `cli` | `mcp`), `endpoint`, `tier`, `evals`, `started_at`, `updated_at`, `progress` (from `ProgressTracker`), `recent_log_lines` (redacted).
- Clean up stale entries automatically if `pid` is no longer alive.

### 3.2 Live TUI Auto-Attach & Auto-Refresh
- **`[4] Live run` (`src/gbtui/screens/run.py`)**: Detects active external runs in `~/.cache/gbench-tui/active_runs/`, displays an `AGENT / CLI` badge, and renders live progress bars, current suite, ETA, and redacted log tail in real time.
- **Home Command Center (`src/gbtui/screens/home.py`)**: Shows an active-run indicator pill in the KPI bar when an agent is running a benchmark in the background.
- **`[5] Results` & `[6] Leaderboard`**: Watch `results_dir` mtime (lightweight poll on tick) and automatically reload + re-sync SQLite when an external run finishes so the podium updates live without restarting the TUI.

### 3.3 Agent Event Log & Completion Hooks
- Append structured lifecycle events to `~/.cache/gbench-tui/events.jsonl` (`run_started`, `run_completed`, `arena_completed`, `gate_failed`).
- Support `--on-complete <cmd>` (or config hook) alongside `src/gbtui/notify.py` so external scripts, terminal multiplexers (e.g., tmux / Rex), or webhooks react instantly when a benchmark finishes.

---

## Phase 4: Hardware- & Harness-Aware Model Routing (`gbt recommend`)

**Goal:** Let both agents and humans ask *"Which local model should I actually use for this coding harness on this machine?"* backed by real measurements instead of guesswork.

### 4.1 `gbt recommend`
```bash
gbt recommend \
  --harness claude-code \
  --pillar Coding \
  --ctx 32768 \
  --max-mem-pct 80 \
  --json
```

Combines four signals `gbench-tui` already owns:
1. **Host Hardware** (`sysmem.py` + `hardware_snapshot`) — available VRAM or Apple Silicon unified memory.
2. **Memory Fit** (`mem_estimate.py` / `hf-mem`) — exact weights + KV cache at requested `--ctx`.
3. **Harness Requirements** (`harness_lens.py`) — tool-calling format, edit format, context window, and pre-run compatibility checks for the target harness (`claude-code`, `opencode`, `codex`, `gemini-cli`, `pi`, `hermes-agent`, `aider`, etc.).
4. **Empirical Local Scores & Speed** (`db.py` / `leaderboard.py`) — verbatim `gbench` accuracy scores on the requested pillar(s) + `perf` throughput (`decode tok/s`, `TTFT`) from `gbench_results.db`.

Outputs a ranked Pareto shortlist with clear explanations of *why* each candidate ranked where it did (and flags endpoints that haven't been benchmarked yet, suggesting the exact `gbt run` command to fill the gap).

### 4.2 Provider Config Snippet Generator (`gbt snippet`)
Optionally emit ready-to-use local provider configuration for the winning endpoint so switching a coding harness to your top-benchmarked local model takes seconds:
```bash
gbt recommend --harness opencode --pillar Coding --emit-config
gbt recommend --harness claude-code --pillar Coding --emit-config
```
(Strictly emits endpoint URL, model ID, context length, and env var placeholder — never literal credentials.)

---

## Phase 5: Curated Agent Workflows & Ecosystem Recipes

**Goal:** Ship battle-tested, reusable agent playbooks so users get immediate value the moment they install the skill/plugin.

### 5.1 Built-in Workflow Templates
Include concise runbooks (referenced from `SKILL.md` and packaged in plugin bundles):

1. **Safe Preflight & Smoke Check**
   `hardware` → `discover` → `mem` fit check → `harness-lens check` → `--tier preflight` → `--preset smoke`.
2. **Contenders Arena Shoot-out**
   `gbt arena --endpoints <a> <b> ... --preset smoke --events-jsonl` → `gbt leaderboard --json` → `gbt compare` the top two with `--details` → generate `leaderboard.html` Radar/Pareto chart.
3. **Failure Post-Mortem & Harness Alignment**
   `gbt traces <run_id> --failed --json` → classify failures (chat template / tool schema / edit format / truncation / reasoning) → cross-check against `gbt harness-lens show <harness> --json` → export failed subset (`gbt export --filter failed`) for targeted fine-tuning or prompt iteration.
4. **Model Upgrade Regression Gate**
   Run candidate on identical `gbench` scaffold → `gbt gate --baseline A --candidate B --require-comparable --json` → surface top regressions if failed, or sync DB + publish updated `leaderboard.html` if passed.

### 5.2 Documentation & Examples
- Add an **Agentic Workflows** section to `docs/` and the offline `gbt docs` web site showing real end-to-end conversations with `agy`, Claude Code, and OpenCode.

---

## Phase 6: Canonical `gbench` TUI — Agent-Friendly Contract

**Goal:** Make `gbench-tui` the official, canonical TUI/CLI for `gbench`: one contract, two consumers. Agents drive the non-interactive CLI (`--json`); humans supervise from the TUI (Mission Control).

### Gaps Found in the Current Code
- **No versioned machine contract.** `_fail()` in `cli.py` emits `{ok: false, error, hint}` with no `schema_version` and no stable error code (only ad-hoc `extra` such as `run_active`).
- **argparse errors are plain text even with `--json`** (e.g. `gbt: error: unrecognized arguments: ...`), so agents cannot parse them.
- **JSON is pretty-printed (`indent=2`)** on every call, wasting agent tokens.
- **Parallel job format.** `gbench.web.cli_contract` already provides `JobSpec`, `validate_job_spec`, `run_dry_run`, and `run_preflight`; `gbt` only uses part of it.

### 6.1 Stable, Versioned Output Contract (Priority 1)
- Single envelope for every `--json` command: `{schema_version, ok, data}` on success, `{schema_version, ok: false, error: {code, message, hint}}` on failure.
- Closed enum of error codes (`endpoint_unreachable`, `tokenizer_missing`, `run_active`, `not_comparable`, `invalid_args`, …), documented with the existing exit codes (`0` ok · `1` gate regression · `2` config / not comparable · `124` wait timeout).
- argparse errors returned as the same JSON envelope when `--json` is present.
- Compact JSON when stdout is not a TTY; pretty JSON only in a terminal.
- **`gbt schema [command]`** — JSON Schema for each command's input and output, validated in CI.

### 6.2 Build on Upstream `gbench` Contract (`JobSpec`)
- **`gbt plan`** — validates a `JobSpec` via `validate_job_spec` / `run_dry_run` and returns request count, estimated duration, memory fit, and which suites need Docker / bubblewrap / network.
- **`gbt run --spec job.json`** (or `--spec -`) — the same job format as `gbench web`, so `gbench web`, the TUI, and agents share one job definition.

### 6.3 Token Economy & Grounded Answers
- **Projection & pagination:** `--fields model,mean_pct`, `--limit` + cursor; summaries by default, `--details` opt-in.
- **Provenance on every result:** `run_id`, `gbench` version/commit, `scaffold_id`, `comparable`. `SKILL.md` requires agents to cite the `run_id`, preventing fabricated or non-comparable claims.
- **Safe retries:** `--idempotency-key` and resumable runs, so an agent retry never duplicates a multi-hour run.

### 6.4 TUI as the Human Oversight Layer
- **Approval gates:** a policy file (e.g. runs > 1 h, Docker sandboxes, network suites) puts agent-launched runs in `awaiting_approval`; the human approves from the TUI, and the agent sees `status: awaiting_approval`.
- **Human annotations visible to agents:** marking a run invalid or adding a note in the TUI shows up in `gbt runs --json`.
- **`gbt view <screen> --text`:** a plain-text snapshot of what the human sees, so agent and human share the same vocabulary.

### 6.5 DeepMind Ecosystem Integration
- **Gemini CLI extension** (`gemini-extension.json` + `GEMINI.md`), next to the existing Antigravity and Claude Code bundles.
- **CI against `gbench` main** with contract tests.
- **`llms.txt`** on the docs site.

### 6.6 Measure It: Agent-Usability Benchmark
- 10–15 real tasks ("evaluate this endpoint", "find why `bfcl` dropped", "which model fits in 16 GB?") run by Gemini CLI, Claude Code, and Codex.
- Metrics: task success rate, tool calls, tokens, and contract errors; report before/after 6.1–6.3.

### Open Questions for Google DeepMind
- Stability guarantees for `cli_contract` / `JobSpec` and for the results file layout.
- Where the event schema (`ProgressTracker`) lives and how it is versioned.
- Release coupling between `gbench` and `gbench-tui`.
- Repository home, governance, and maintainers.
- Division of labor between `gbench web` and the TUI.

---

## Benefits & Direct Use Cases

### Why This Matters (Core Benefits)

| Beneficiary | Concrete Benefit |
|---|---|
| **Individual Developers & Tinkerers** | Stop babysitting long evals, copy-pasting JSON traces, or guessing which model or quantization works best on your Mac/GPU. Ask your coding agent in plain English and watch live results appear in the `gbt` TUI. |
| **Fine-Tuners** | Merge the fine-tune, serve it under its own model id, and compress hours of manual "train → serve → eval → inspect failures → tweak dataset → re-eval" cycles into a repeatable, evidence-backed agent loop — without ever losing `gbench` comparability guarantees. |
| **AI Coding Agents (`agy`, Claude Code, Codex, OpenCode, Cursor)** | Gain **grounded empirical feedback** instead of guessing about local models: typed MCP tools, safe preflight/memory checks before launching jobs, bounded trace payloads that fit in context, and deterministic exit codes. |
| **Teams & Maintainers (CI / Model Upgrades)** | Turn local or self-hosted `gbench` runs into enforceable regression gates (`gbt gate`) and reproducible, secret-redacted reports (`leaderboard.html`, `results.html`, SQLite `gbench_results.db`). |

---

### Direct Use Cases by Phase

#### Phase 1 — Agent-First CLI (`traces`, `compare --details`, `gate`, async jobs)
1. **Autonomous Failure Post-Mortem**
   - *Prompt to `agy` / Claude Code:* *"My new fine-tune dropped 6 points on `bfcl` compared to the base model. Inspect the regressed samples and tell me why."*
   - *Flow:* Agent runs `gbt compare <base> <tuned> --details --json` and `gbt traces <tuned> --failed --benchmark bfcl --limit 10 --json` → spots that tool-call arguments are wrapped in markdown fences or missing a stop token → proposes exact chat-template or training-data fix → exports the failed subset via `gbt export --filter failed` for targeted fine-tuning.
2. **Unattended Overnight / Background Benchmarking**
   - *Prompt:* *"Kick off a full `coding` + `math` eval on my Qwen 32B Q4_K_M endpoint and keep working on my PR; tell me when it finishes."*
   - *Flow:* Agent launches `gbt run ... --background --json`, receives `job_id`, continues normal coding work, checks `gbt status <job_id> --json` (or reacts to `events.jsonl`) without hitting shell command timeouts.
3. **Quantization / Runtime Upgrade Gate (Pre-Merge or Pre-Switch)**
   - *Prompt:* *"I just updated `llama.cpp` and re-quantized to IQ4_XS. Verify it doesn't regress more than 2% vs Q4_K_M on `smoke` + `cruxeval`."*
   - *Flow:* Agent runs candidate on the identical scaffold → invokes `gbt gate --baseline <q4> --candidate <iq4> --max-regression 2.0 --require-comparable --json` → gets an unambiguous pass (`0`), regression report (`1`), or comparability warning (`2`).

#### Phase 2 — Native MCP Server (`gbt mcp`) & Plugin Bundles
4. **Zero-Friction Tool Discovery Across Any Agent**
   - *Use Case:* A user installs once (`gbt install-mcp --target all`) and immediately every session in Antigravity, Claude Code, Cursor, and OpenCode sees typed `gbench` tools (`estimate_memory`, `discover_endpoints`, `compare_runs`, `query_results_db`) and live resources (`gbt://hardware`, `gbt://leaderboard`) — no manual CLI flags, no quoting bugs, no pasting README instructions.
5. **Preventing OOM Crashes Before Pulling or Loading a Model**
   - *Prompt:* *"Can I run `google/gemma-3-27b-it` at 32k context on this machine?"*
   - *Flow:* Agent reads `gbt://hardware` and calls `estimate_memory` (`hf-mem`, zero weight download) → immediately answers with exact weights + KV cache footprint and recommends a KV quantization (e.g., `Q8_0` / `fp8`) or smaller quant before wasting bandwidth or crashing the GPU.
6. **Natural-Language Analytics Over Historical Runs**
   - *Prompt:* *"Across all my runs this month, which 4-bit model has the best Math-to-VRAM ratio?"*
   - *Flow:* Agent invokes `query_results_db` against `gbench_results.db` (`v_model_summary`, `runs`, `scores`) and returns an exact table backed by verbatim `gbench` numbers.

#### Phase 3 — Split-Pane "Mission Control" Mode
7. **Live Visual Oversight While an Agent Runs an Arena**
   - *Setup:* `agy` or Claude Code in the left pane; `gbt` TUI open in the right pane.
   - *Flow:* You tell the agent *"Compare my base model, its merged coding fine-tune and a Q8 quant on `smoke`."* The right-hand `gbt` TUI automatically lights up `[4] Live run` with an `AGENT` badge, live progress bars, and redacted logs — and as each contender finishes, `[6] Leaderboard` updates the podium live without touching the keyboard.
8. **Multiplexer & Automation Triggers (`events.jsonl` / `--on-complete`)**
   - *Use Case:* Hook benchmark completion into desktop notifications, tmux status bars, Rex panes, or Slack/Discord webhooks so long multi-model arenas alert you (or trigger the next agent step) the second they finish.

#### Phase 4 — Hardware- & Harness-Aware Model Routing (`gbt recommend` + `--emit-config`)
9. **Picking the Right Local Model for Your Coding Harness**
   - *Prompt:* *"Which local model on my Mac gives the best `claude-code` or `opencode` experience for coding?"*
   - *Flow:* `gbt recommend --harness opencode --pillar Coding --ctx 32768 --json` filters out models that won't fit (`hf-mem` + `sysmem`) or fail Harness Lens checks (e.g., missing native tool calling or weak edit format), then ranks the survivors by real local `gbench` Coding/Tool Use accuracy + `perf` tok/s.
10. **One-Command Local Subagent / Fallback Configuration**
    - *Use Case:* After finding the winning model, `gbt recommend --harness opencode --pillar Coding --emit-config` prints a ready-to-paste provider block (with env var placeholders, never literal keys) so you can wire your best benchmarked local model directly into OpenCode, Claude Code, Codex, or Aider in seconds.
11. **Identifying Benchmark Coverage Gaps**
    - *Use Case:* You pulled 4 new local models via Ollama/GGUF but only benchmarked 2 of them. `gbt recommend` flags the unbenchmarked candidates that fit your hardware and outputs the exact `gbt arena --endpoints ...` command to evaluate them fairly.

#### Phase 5 — Curated Agent Workflows & Playbooks
12. **Repeatable "One-Sentence" Benchmark Rituals**
    - *Use Case:* Instead of re-explaining safe evaluation hygiene every session, bundled runbooks ensure agents *always* follow best practices automatically: check hardware & memory first → verify Harness Lens compatibility → run `--dry-run` / `--tier preflight` before Docker-heavy coding suites → verify comparability → sync SQLite & regenerate `leaderboard.html`.

---

## Prioritized Rollout Plan

| Milestone | Status | Scope | Agentic Impact | Key Files |
|---|---|---|---|---|
| **v0.3 — Agent-Friend Starter Pack** | ✅ Implemented | Phase 1.1 (`traces`, `compare --details`), Phase 1.2 (`gate`), Phase 1.3 (`--events-jsonl`, `--background`, `jobs`/`status`/`wait`/`cancel`/`events`), Phase 1.4 (`--json` / `--quiet` parity), `SKILL.md` polish | **Very High** — unlocks the autonomous eval → diagnose → verify loop | `cli.py`, `jobs.py`, `results.py`, `compare.py`, `runner.py`, `agent_skill.py` |
| **v0.3.5 — Native MCP & Plugins** | ✅ Implemented | Phase 2.1 (`gbt mcp` stdio server: 15 tools, 4 resources, 4 prompts), Phase 2.2 (`install-mcp`, Antigravity + Claude Code plugin export via `export-plugin`) | **Very High** — zero-friction native tool discovery across all major agents | `mcp_server.py`, `agent_skill.py`, `cli.py`, `screens/system.py` |
| **v0.4 — Split-Pane Mission Control** | ✅ Implemented | Phase 3.1–3.3 (shared active-run state registry, TUI live auto-attach & auto-refresh, `events.jsonl`, `--on-complete` hooks) | **High** — turns TUI + agent side-by-side into a cohesive UX | `jobs.py`, `runner.py`, `screens/run.py`, `screens/home.py`, `screens/common.py`, `screens/results.py`, `screens/leaderboard.py` |
| **v0.5 — Hardware Routing & Playbooks** | ✅ Implemented | Phase 4 (`gbt recommend`, `--emit-config`) + Phase 5 (curated workflow runbooks, `docs/agentic-workflows.md`, `agentic.html` offline docs page). *(External Harness Lens Space dependency removed in favor of direct `gbench` contract.)* | **High** — closes the loop from benchmarking to daily agent usage | `recommend.py`, `docs_web.py`, `docs/agentic-workflows.md` |
| **v0.6 — Agent Contract v1** | ✅ Implemented | Phase 6.1 (versioned envelope `1.0`, closed `ErrorCode` enum, JSON argparse errors, compact non-TTY JSON, Draft 2020-12 `gbt schema`) + 6.6 end-to-end agent usability benchmark (`benchmarks/agent_usability.py`) | **Very High** — prerequisite for being the canonical, agent-consumable `gbench` interface | `contract.py`, `cli.py`, `mcp_server.py`, `agent_skill.py`, `benchmarks/agent_usability.py` |
| **v0.7 — Upstream `JobSpec` & Token Economy** | ✅ Implemented | Phase 6.2 (`gbt plan`, `run --spec` consuming `gbench.web.schemas.JobSpec`) + 6.3 (`--fields`, `--limit`/`--cursor`, provenance citations, `--idempotency-key`, `--resume`) | **High** — one job format across `gbench web`, TUI, and agents | `planner.py`, `cli.py`, `runner.py`, `jobs.py`, `results.py` |
| **v0.8 — Oversight & Ecosystem** | ✅ Implemented | Phase 6.4 (`gbt policy`/`approve`/`deny`, `gbt annotate`, `gbt view --text`, TUI approval queue & validity toggle) + 6.5 (universal `AGENTS.md` + `GEMINI.md`, Gemini CLI extension bundle, CI against `gbench@main`, `docs/gbench-contract.md`, `contract.html`, `docs/llms.txt`) | **High** — human-in-the-loop supervision and ecosystem integration | `policy.py`, `view.py`, `screens/`, `jobs.py`, `agent_skill.py`, `docs_web.py`, `.github/workflows/ci.yml` |

---

## Verification & Quality Standards

Every phase must ship with:
- Unit & integration tests in `tests/` (mocking `gbench` artifacts/subprocesses, verifying JSON schemas, exit codes, secret redaction, and MCP JSON-RPC framing).
- Clean lint & test pass:
  ```bash
  uv run --extra dev ruff check --select F,E4,E7,E9 src tests
  uv run --extra dev pytest -v -W error::SyntaxWarning
  ```
- Strict adherence to `gbench` fidelity: zero mutation of `gbench` JSON artifacts or scores.
