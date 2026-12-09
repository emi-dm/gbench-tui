# `gbench` ↔ `gbench-tui` (`gbt`) Contract

`gbench-tui` (`gbt`) is a faithful operational companion to Google DeepMind's [`gbench`](https://github.com/google-deepmind/gbench) — **never a fork, wrapper that rescales scores, or re-implementation of benchmark harnesses**.

This document defines the exact boundary between upstream `gbench` and `gbench-tui`, the Python APIs consumed directly, the artifact & fidelity invariants, and the versioned **CLI Contract v1.0** exposed to AI coding agents.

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
| Zero-download VRAM/RAM fit (`hf-mem`), Apple Silicon Metal GPU introspection, `gbt plan`, `gbt recommend` | **`gbench-tui`** | Pre-flight planning & hardware-aware model routing using verbatim local `gbench` scores |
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
| `gbench.web.cli_contract.hardware_snapshot` | `src/gbtui/context.py`, `src/gbtui/recommend.py`, `src/gbtui/mcp_server.py` | Standardized host CPU, RAM, and GPU telemetry |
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
3. **Grounded Provenance Citations**: Analytical JSON responses (`runs`, `traces`, `compare`, `gate`, `leaderboard`, `run`, `arena`, `annotate`) attach a `provenance` object (`run_id`, `gbench_version`, `scaffold_id`, `comparable`) so every claim is auditable.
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
- **Formatting**: Compact single-line JSON automatically when stdout is not a TTY (for optimal agent token economy); pretty-printed JSON only in an interactive TTY (override with `GBTUI_PRETTY_JSON=1` or `0`).
- **Schema discovery**: Draft 2020-12 input & output JSON Schemas for every command and nested subcommand (e.g. `gbt schema gate --json`, `gbt schema endpoint.set --json`, `gbt schema db.query --json`) are inspectable live via `gbt schema [command] --json` and validated continuously in CI.
- **Token economy**: List commands (`runs`, `suites`, `traces`, `leaderboard`, `jobs`, `events`, `recommend`, `metrics`, `presets`, `endpoint list`, `db query`) support `--fields f1,f2`, `--limit N`, and opaque `--cursor <token>` pagination; summaries are compact by default unless `--details` is requested.
- **Safe planning, retries & resume**: Validate upstream `JobSpec`s first via `gbt plan --spec job.json --json`; pass `--idempotency-key <key>` on `gbt run` / `gbt arena` (deduplicates retries across `~/.cache/gbench-tui/idempotency.json`, returning `idempotent_replay: true`) and `--resume <run_id>` (forwards `--skip-existing` to `gbench`).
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
