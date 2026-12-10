# `gbench` ↔ `gbench-tui` (`gbt`) Contract

`gbench-tui` (`gbt`) is a faithful operational companion to Google DeepMind's [`gbench`](https://github.com/google-deepmind/gbench) — **never a fork, wrapper that rescales scores, or re-implementation of benchmark harnesses**.

This document defines the exact boundary between upstream `gbench` and `gbench-tui`, the Python APIs consumed directly, the artifact & fidelity invariants, and the versioned **CLI Contract v1.0** exposed to AI coding agents.

---

## Visual Contract Overview

```mermaid
flowchart TB
    subgraph CALLERS["1 · Operators & Coding Agents"]
        direction LR
        AGENTS["AI Coding Agents<br/>OpenCode · Claude Code · Antigravity · Gemini CLI · Codex · sbx"]
        HUMAN["Human Operator<br/>Split-Pane Mission Control TUI · CLI"]
    end

    subgraph GBT["2 · gbench-tui (gbt) — UX, Planning & Agent Contract Layer"]
        direction LR
        CLI["CLI Contract v1.0 (--json)<br/>versioned envelope · 21 ErrorCodes<br/>gbt schema · --fields / --limit / --cursor"]
        PLAN["Planning & Oversight<br/>gbt plan · hf-mem VRAM fit<br/>Approval Policy · Idempotency"]
        RT["Runtime Router (--runtime auto)<br/>Host · Ephemeral Linux Docker · sbx<br/>Zero-leak -e VAR secret forwarding"]
    end

    subgraph GBENCH["3 · Google DeepMind gbench — Source of Truth (100% Verbatim)"]
        direction LR
        API["Direct Python APIs<br/>JobSpec · validate_job_spec · build_argv<br/>discover_catalog · SUITES"]
        EXEC["python -m gbench.cli<br/>Official Prompts · Eval Suites<br/>bwrap / Docker Sandboxes · Scoring"]
        PRIM["Verbatim Primitives<br/>ProgressTracker · compare_runs<br/>merge_runs · redact_secrets"]
    end

    subgraph BOUNDARY["4 · Strict Artifact & Fidelity Boundary (results_dir/run_id/)"]
        direction LR
        RO["gbench Artifacts (READ-ONLY in gbt)<br/>summary.json · eval_*.json · golden_*.json · perf_*.json<br/>Never mutated, rescaled, or fabricated"]
        SIDE["gbtui.json (Isolated Sidecar)<br/>endpoint metadata · hf-mem GiB<br/>human notes · valid: false flag"]
        VIEWS["Derived Views & Exports<br/>gbench_results.db (SQLite)<br/>leaderboard.html · results.html · Parquet"]
    end

    AGENTS -->|"CLI + SKILL.md (or optional gbt mcp)"| CLI
    HUMAN -->|"TUI / CLI"| PLAN
    CLI --> PLAN
    PLAN -->|"validated JobSpec"| API
    PLAN --> RT
    RT -->|"executes verbatim"| EXEC
    API -.->|"exact argv & catalog"| EXEC
    EXEC -->|"live progress & logs"| PRIM
    EXEC -->|"writes verbatim JSON"| RO
    RT -.->|"sidecar only"| SIDE
    RO -->|"read-only"| VIEWS
    RO -->|"provenance: run_id · scaffold_id · comparable"| CLI
    SIDE -->|"valid / notes filter"| VIEWS
    PRIM -.->|"comparability & redaction"| CLI

    classDef caller fill:#4C1D95,stroke:#A78BFA,stroke-width:2px,color:#F5F3FF
    classDef gbt fill:#0C4A6E,stroke:#38BDF8,stroke-width:2px,color:#F0F9FF
    classDef gbench fill:#1E3A8A,stroke:#60A5FA,stroke-width:2.5px,color:#EFF6FF
    classDef readonly fill:#065F46,stroke:#34D399,stroke-width:2.5px,color:#ECFDF5
    classDef sidecar fill:#78350F,stroke:#FBBF24,stroke-width:2px,color:#FFFBEB
    classDef views fill:#831843,stroke:#F472B6,stroke-width:2px,color:#FDF2F8

    class AGENTS,HUMAN caller
    class CLI,PLAN,RT gbt
    class API,EXEC,PRIM gbench
    class RO readonly
    class SIDE sidecar
    class VIEWS views

    style CALLERS fill:#2E1065,stroke:#8B5CF6,stroke-width:1.5px,color:#EDE9FE
    style GBT fill:#082F49,stroke:#0EA5E9,stroke-width:1.5px,color:#E0F2FE
    style GBENCH fill:#172554,stroke:#3B82F6,stroke-width:2px,color:#DBEAFE
    style BOUNDARY fill:#022C22,stroke:#10B981,stroke-width:1.5px,color:#D1FAE5
```

> **Color Legend:** 🟣 **Violet** = Operators & Coding Agents · 🔵 **Cyan** = `gbench-tui` Contract & Runtime Layer · 🔷 **Blue** = Upstream Google DeepMind `gbench` (Source of Truth) · 🟢 **Emerald** = Read-Only Verbatim `gbench` Artifacts · 🟠 **Amber** = Isolated `gbtui.json` Sidecar · 🩷 **Pink** = Derived SQLite / HTML / Parquet Views.

---

## 1. Division of Responsibilities

| Responsibility | Owner | Guarantee |
|---|---|---|
| Benchmark execution (`python -m gbench.cli`), prompts, sandboxes (Docker / bubblewrap), scoring formulas, exit codes | **`gbench`** | Executed verbatim as a subprocess; `gbt` never alters prompt templates or scoring logic |
| Official suites catalog, pillars, Golden Set tasks, `JobSpec` schema, CLI flag serialization, `--dry-run` validation | **`gbench`** | Read dynamically from installed `gbench` via `discover_catalog()`, `SUITES`, `JobSpec`, and `validate_job_spec()` |
| Comparability verdict (`comparable`, `scaffold_id`, mismatch reasons) & sharded run merging | **`gbench`** | Delegated directly to `GcsSyncManager.compare_runs()` and `gbench.merge.merge_runs()` |
| Secret redaction in logs and serialized payloads, live progress parsing | **`gbench`** | Uses upstream `redact_secrets()`, `redact_log_line()`, and `ProgressTracker` |
| Interactive Mission Control TUI, live log view, multi-page offline docs (`docs/`), `results.html`, `leaderboard.html` | **`gbench-tui`** | Pure presentation over verbatim `gbench` artifacts |
| Versioned Agent CLI Contract v1.0 (`--json` envelope, closed `ErrorCode`, `gbt schema`, `--fields`/`--limit`/`--cursor`) | **`gbench-tui`** | Stable machine-readable surface for Gemini CLI, Antigravity, OpenCode, Claude Code, Codex, Cursor, Pi, Hermes |
| Zero-download VRAM/RAM fit (`hf-mem`), Apple Silicon Metal GPU introspection, `gbt plan` | **`gbench-tui`** | Pre-flight planning & memory fit estimation before running `gbench` |
| Human oversight (approval policy, `gbt approve`/`deny`, run notes & `valid: false` annotations) & SQLite analytics (`gbench_results.db`) | **`gbench-tui`** | Strictly isolated outside `gbench` files (in `gbtui.json`, `~/.config/gbench-tui/policy.json`, and SQLite) |

---

## 2. Direct Upstream `gbench` Python API Surface

`gbench-tui` avoids fragile CLI stdout scraping by importing and invoking upstream `gbench` Python contracts directly:

| Upstream `gbench` Symbol | Consumed In | Contract Purpose |
|---|---|---|
| `gbench.web.schemas.JobSpec` | `src/gbtui/planner.py`, `src/gbtui/runner.py` | Canonical job payload for `gbt plan --spec` and `gbt run --spec` |
| `gbench.web.cli_contract.validate_job_spec` | `src/gbtui/planner.py` | Validates a `JobSpec` using `gbench`'s own rules before execution |
| `gbench.web.cli_contract.build_argv` | `src/gbtui/planner.py`, `src/gbtui/runner.py` | Compiles a `JobSpec` into the exact `python -m gbench.cli` argument vector |
| `gbench.web.cli_contract.run_dry_run` | `src/gbtui/planner.py` | Executes `gbench --dry-run` for suite/config verification without inference |
| `gbench.web.cli_contract.planned_per_task_network_suites` | `src/gbtui/planner.py` | Identifies suites requiring per-task network access |
| `gbench.web.cli_contract.discover_catalog` | `src/gbtui/catalog.py` | Live discovery of official suites, pillars, requirements, and Golden Set tasks |
| `gbench.web.cli_contract.build_subprocess_env` | `src/gbtui/runner.py` | Constructs sanitized subprocess environments with non-secret `GBENCH_*` knobs |
| `gbench.web.cli_contract.hardware_snapshot` | `src/gbtui/context.py`, `src/gbtui/mcp_server.py` | Standardized host CPU, RAM, and GPU telemetry |
| `gbench.runners.eval_suites.{SUITES, SANDBOXED_SUITES, resolve_suite_name}` | `src/gbtui/catalog.py`, `src/gbtui/metrics.py`, `src/gbtui/planner.py` | Exact scoring metric definitions, docstrings, and sandbox classifications |
| `gbench.web.progress.ProgressTracker` | `src/gbtui/runner.py` | Parses live `(done, total)` and active suite state from `gbench` stdout |
| `gbench.web.gcs_sync.GcsSyncManager.compare_runs` | `src/gbtui/results.py`, `src/gbtui/compare.py` | Authoritative comparability verdict and `scaffold_id` comparison |
| `gbench.merge.merge_runs` | `src/gbtui/runner.py` | Merges sharded runs deterministically without recomputing scores |
| `gbench.core.config.normalize_endpoint` | `src/gbtui/runner.py`, `src/gbtui/servers.py` | Canonical OpenAI-compatible `/v1` base URL normalization |
| `gbench.utils.endpoint.{list_served_models, verify_endpoint_functional}` | `src/gbtui/servers.py` | Live endpoint health check and served model enumeration |
| `gbench.utils.redaction.redact_secrets` & `gbench.web.security.redact_log_line` | `src/gbtui/runner.py`, `src/gbtui/results.py`, `src/gbtui/jobs.py`, `src/gbtui/db.py` | Zero-secret-leak redaction across logs, traces, DB exports, and JSON responses |

### Continuous Upstream Contract Verification (CI)

`.github/workflows/ci.yml` includes a dedicated **`contract-against-gbench-main`** job that installs `git+https://github.com/google-deepmind/gbench.git@main` and verifies the full contract test suite (`tests/test_contract.py`) against upstream `main` on every PR and push.

---

## 3. Artifact & Fidelity Boundary

Every benchmark run lives in `<results_dir>/<run_id>/`:

```text
<results_dir>/<run_id>/
├── summary.json          # Owned by gbench — READ-ONLY in gbt
├── eval_*.json           # Owned by gbench — verbatim scores, n, metric, sample_traces
├── golden_*.json         # Owned by gbench — verbatim Golden Set scores & traces
├── perf_*.json           # Owned by gbench — verbatim tok/s, TTFT, latency percentiles
└── gbtui.json            # Owned by gbt — strictly isolated sidecar metadata
```

### Invariants

1. **Zero Score Mutation**: `gbt` never writes to `summary.json`, `eval_*.json`, `golden_*.json`, or `perf_*.json`, and never rescales, normalizes, or fabricates scores.
2. **Isolated Oversight Metadata (`gbtui.json`)**: Endpoint tags, `hf-mem` memory estimates, human notes (`gbt annotate --note`), and validity flags (`gbt annotate --invalid --reason "..."`) are stored exclusively in `gbtui.json`. Runs marked `valid: false` are excluded from `leaderboard` rankings and `v_leaderboard` SQLite views by default, and flagged to coding agents in `gbt runs --json` and `gbt compare --json`.
3. **Grounded Provenance Citations**: Analytical JSON responses (`runs`, `traces`, `compare`, `gate`, `leaderboard`, `run`, `annotate`) attach a `provenance` object (`run_id`, `gbench_version`, `scaffold_id`, `comparable`) so every claim is auditable.
4. **Zero Secret Persistence**: API keys are passed strictly as environment variable names (`--api-key-env MY_API_KEY`), never literal tokens, and `gbt env set` refuses any variable matching `KEY|TOKEN|SECRET|PASSW|CREDENTIAL|AUTH`. Under `--runtime docker`, variables are forwarded by name only (`-e VAR`).
5. **Verbatim Host Persistence under `--runtime docker`**: Ephemeral Linux containers (`docker run --rm --init`) bind-mount `<results_dir>/<run_id>` directly to `/results` (and `~/.cache/huggingface` to `/root/.cache/huggingface`), producing the exact same verbatim `gbench` directory tree on the host with zero opaque Docker volumes.

---

## 4. Agent CLI Contract v1.0 (`--json`)

Every non-server `gbt … --json` CLI command adheres to a versioned wire contract defined in `src/gbtui/contract.py` (every leaf subcommand supports `--json` except the interactive server commands `gbt mcp` [stdio JSON-RPC] and `gbt web` [FastAPI UI]):

- **Success envelope**:
  ```json
  {"schema_version":"1.0","ok":true,"data":{}}
  ```
- **Error envelope** (guaranteed on `argparse` errors, invalid cursors/SQL/specs, missing dependencies, and unexpected runtime errors — **never** dumping raw Python tracebacks when `--json` is passed):
  ```json
  {"schema_version":"1.0","ok":false,"error":{"code":"invalid_args","message":"...","hint":"..."}}
  ```
  *(When an evaluation verdict fails — e.g. `gbt gate` or `gbt doctor` — the error envelope also attaches the structured `"data"` payload so agents can inspect failing benchmarks or checks without a second call.)*
- **Formatting**: Compact single-line JSON automatically when stdout is not a TTY (keeping CLI output concise and non-verbose for agents); pretty-printed JSON only in an interactive TTY (override with `GBTUI_PRETTY_JSON=1` or `0`).
- **Schema discovery**: Draft 2020-12 input & output JSON Schemas for every command and nested subcommand (e.g. `gbt schema gate --json`, `gbt schema endpoint.set --json`, `gbt schema db.query --json`) are inspectable live via `gbt schema [command] --json` and validated continuously in CI.
- **Concise output controls**: List commands (`runs`, `suites`, `traces`, `leaderboard`, `jobs`, `events`, `metrics`, `presets`, `endpoint list`, `db query`) support `--fields f1,f2`, `--limit N`, and opaque `--cursor <token>` pagination; summaries are compact by default unless `--details` is requested.
- **Safe planning, retries & resume**: Validate upstream `JobSpec`s first via `gbt plan --spec job.json --json`; pass `--idempotency-key <key>` on `gbt run` (deduplicates retries across `~/.cache/gbench-tui/idempotency.json`, returning `idempotent_replay: true`) and `--resume <run_id>` (forwards `--skip-existing` to `gbench`).
- **Isolated execution (`--runtime auto|docker|host` & Docker Sandboxes `sbx`)**: Run untrusted code-execution suites inside an ephemeral Linux Docker container (`--runtime docker` on Linux, macOS, or Windows) or run both the coding agent and `gbt` inside a hardware-isolated Docker Sandbox (`sbx`) microVM. Under `--runtime auto` (default), macOS automatically delegates `bwrap`/`prctl` suites to Docker while Linux hosts and `sbx` microVMs run `gbench` natively with zero nested Docker.

### Exit Codes & `ErrorCode` Mapping

| Exit Code | Meaning | Associated `ErrorCode` Values |
|---|---|---|
| `0` | Success (command succeeded, regression gate passed, or background job queued `awaiting_approval`) | *(none — `ok: true`)* |
| `1` | Evaluation/check verdict failed (`gbt gate` exceeded threshold, `gbt doctor` found failures, or `gbench`/Docker build run failed) | `gate_failed`, `doctor_failed`, `run_failed` |
| `2` | Invalid arguments/spec/SQL, missing resource/dependency, not comparable / no benchmark overlap, secret rejected, policy violation, approval denied/required, or unexpected runtime error | `invalid_args`, `invalid_spec`, `invalid_sql`, `endpoint_not_found`, `endpoint_unreachable`, `tokenizer_missing`, `run_active`, `run_not_found`, `job_not_found`, `not_comparable`, `approval_required`, `approval_denied`, `policy_violation`, `secret_rejected`, `dependency_missing`, `not_found`, `internal_error` |
| `124` | `gbt wait --timeout` expired while the background job was still active | `timeout` |

### Closed `ErrorCode` Enum (21 Codes)

`invalid_args` · `invalid_spec` · `invalid_sql` · `endpoint_not_found` · `endpoint_unreachable` · `tokenizer_missing` · `run_active` · `run_not_found` · `job_not_found` · `not_comparable` · `gate_failed` · `approval_required` · `approval_denied` · `policy_violation` · `secret_rejected` · `timeout` · `dependency_missing` · `not_found` · `run_failed` · `doctor_failed` · `internal_error`
