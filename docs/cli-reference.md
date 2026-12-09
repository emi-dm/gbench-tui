# CLI Reference (`gbt`)

Every command is available via **`gbt`**, **`gbench-tui`**, or **`python -m gbtui`** (use `uv run gbt ...` inside the repo, or install globally with `uv tool install .` to run `gbt` anywhere). Running with no subcommand launches the interactive curses TUI.

```text
gbt [--version] <command> [options]
```

---

## Setup, Context & Explicit Endpoints

### `gbt setup`
One-command onboarding for new users: initializes a clean `config.json` (zero blind port scanning or auto-saved endpoints), and installs `SKILL.md` for detected or all coding agents. The native MCP server is opt-in: `--with-mcp` also registers `gbt mcp` (auto-pinning the active virtualenv binary, including OpenCode `opencode.jsonc` support); `--command` only applies together with `--with-mcp`.

```bash
uv run gbt setup [--agents {auto,all,none}] [--with-mcp] [--timeout 0.8] [--command auto] [--json]
```

### `gbt doctor`
Run a complete environment health audit across `gbench` runtime, `transformers`, `PATH` shims, sandbox (`bwrap` / `GBENCH_SANDBOX`), Docker daemon, saved endpoints, installed Agent Skills, and MCP binary validity (an unregistered MCP server is reported as optional info, not a warning).

```bash
uv run gbt doctor [--timeout 0.8] [--json]
```

### `gbt context`
One-shot environment snapshot built for AI agents and quick diagnostics: reports host hardware, Docker daemon status, runtime sandbox readiness (including macOS Linux-only suite notes), explicitly saved endpoints & `--tokenizer` readiness, built-in/custom presets, and explicit ask-before-running guidance.

```bash
uv run gbt context [--timeout 0.8] [--json]
```

### `gbt presets`
List all built-in and custom `gbench` presets with their exact steps, Docker requirements, and platform compatibility notes.

```bash
uv run gbt presets [--json]
```

### `gbt endpoint`
Manage saved endpoint aliases (or skip saving altogether and pass `--base-url` + `--model` + optional `--api-key-env` / `--tokenizer` directly to `gbt run`).

```bash
uv run gbt endpoint add <name> --base-url <url> --model <model_id> [--api-key-env <VAR>] [--tokenizer <hf_id>] [--tokenizer-trust-remote-code] [--active] [--json]
uv run gbt endpoint list [--json]
uv run gbt endpoint set <name> [--base-url <url>] [--model <id>] [--api-key-env <VAR>] [--tokenizer <hf_id>] [--tokenizer-trust-remote-code | --no-tokenizer-trust-remote-code] [--ctx 32768] [--target-harness ID] [--active] [--json]
uv run gbt endpoint rm <name> [--json]
```

### `gbt docker`
Build, inspect, and verify the minimal multi-stage Linux `gbench` container (`gbench-tui/gbench:latest`, ~0.76 GiB from `docker/Dockerfile.gbench`). Works on **any OS (Linux, macOS, Windows)** to execute untrusted code-eval suites (`cruxeval`, `lcb`, `nestful`, `acebench`, `codeforces`, `scicode`) inside an ephemeral Linux container with real `prctl` + `bubblewrap` isolation while model inference stays native on your host.

```bash
uv run gbt docker status [--image TAG] [--json]
uv run gbt docker build [--image TAG] [--no-cache] [--gbench-url URL] [--json]
uv run gbt docker check [--image TAG] [--json]   # verifies gbench, Linux prctl & bubblewrap inside the container
```

### `gbt import-gguf`
Scan a directory for local `.gguf` models by parsing binary GGUF headers.

```bash
uv run gbt import-gguf <folder> [--recursive] [--add] [--json] [-q/--quiet]
```

### `gbt env`
Manage non-secret `GBENCH_*` environment knobs persisted in `config.json` (blocks `KEY`, `TOKEN`, `SECRET`, `PASSW`, `CREDENTIAL`, and `AUTH` names).

```bash
uv run gbt env list [--json]
uv run gbt env set GBENCH_SANDBOX none [--json]   # opt-in for macOS / hosts without Linux bubblewrap
uv run gbt env unset GBENCH_SANDBOX [--json]
```

### `gbt mem`
Estimate inference memory (weights, KV cache, runtime overhead, and GPU fit) via `hf-mem` without downloading weights.

```bash
uv run gbt mem <target> [--ctx N] [--batch-size 1] [--kv-cache-dtype auto] \
                        [--gpu-memory 24GiB] [--file FILE] [--json]
```
- `<target>`: A saved endpoint name or model tag (uses its local GGUF or configured `--tokenizer` and updates `est_mem_gb`), a Hugging Face repo ID (`org/name`), or a local `.gguf` file path.

---

## Running `gbench` & Arena

### `gbt run`
Launch `gbench` directly against a configured endpoint, or pass arbitrary raw `gbench` flags after `--`.

```bash
uv run gbt run [--endpoint NAME] [--preset NAME] \
               [--tier {golden,evals,perf,quality,preflight}] \
               [--evals SUITE ...] [--eval-limit N] [--max-output-tokens N] \
               [--thinking] [--tokenizer HF_ID_OR_PATH] [--tokenizer-trust-remote-code] \
               [--runtime {host,docker,auto}] [--dry-run] \
               [--results-dir DIR] [--background] [--events-jsonl] \
               [--on-complete CMD] [--json] [-q/--quiet]
```
- `--dry-run` is propagated to every step of `--preset` (both synchronous and `--background`).
- `--tokenizer` overrides `endpoint.tokenizer` for `gbench --remote-endpoint` (required by `gbench` when the endpoint has no saved tokenizer or HF repo model ID).
- `--runtime auto` *(default)*: on macOS automatically runs Linux `bwrap`/`prctl` suites (`cruxeval`, `lcb`, `codeforces`, `nestful`, `acebench`, `scicode`) inside the ephemeral Linux container (`gbench-tui/gbench:latest`) while keeping HTTP-only and Docker-native suites (`bigcodebench`, `swe_bench_*`) on `host`; on Linux (including inside Linux microVM sandboxes like Docker Sandboxes `sbx`) runs natively with zero nested Docker. Pass `--runtime docker` or `--runtime host` to override.

Raw `gbench` pass-through:
```bash
uv run gbt run -- --help
```

### `gbt arena`
Run **Contenders Arena**: compare multiple endpoints (models, quantizations, runtimes) under an identical preset.

```bash
# Contenders Arena (sync, streaming NDJSON, dry-run, or detached background job)
uv run gbt arena --preset smoke --endpoints ep1 ep2 ep3 [--tokenizer HF_ID] [--tokenizer-trust-remote-code] \
                 [--runtime {host,docker,auto}] [--dry-run] \
                 [--background] [--events-jsonl] [--on-complete CMD] [--json]
```

### `gbt jobs` / `gbt status` / `gbt wait` / `gbt cancel` / `gbt events`
Manage detached background jobs launched via `--background` or `gbt mcp`, and inspect structured lifecycle events (`~/.cache/gbench-tui/events.jsonl`).

```bash
uv run gbt jobs [--active] [--limit 50] [--json]
uv run gbt status <job_id> [--json]
uv run gbt wait <job_id> [--timeout SECONDS] [--json] [-q/--quiet]
uv run gbt cancel <job_id> [--json]
uv run gbt events [--limit 30] [--event TYPE] [--json]
```

---

## Catalog, Metrics & Hardware

### `gbt suites`
List live `gbench` evaluation suites or Golden Set tasks.

```bash
uv run gbt suites [--pillar TEXT] [--golden] [--json]
```

### `gbt metrics`
Show exact per-benchmark `gbench` scoring metrics extracted live from installed `gbench` sources.

```bash
uv run gbt metrics [--pillar TEXT] [--json]
```

### `gbt hardware`
Print `gbench`'s hardware & calibration snapshot (`gbench.web.cli_contract.hardware_snapshot()`).

```bash
uv run gbt hardware [--json]
```

---

## Results, Leaderboard, Comparison & Merge

### `gbt runs`
List recorded `gbench` runs (with human annotations, validity flags, and provenance).

```bash
uv run gbt runs [--results-dir DIR] [--all] [--exclude-invalid] [--details] [--fields F1,F2] [--limit N] [--cursor TOK] [--json]
```

### `gbt leaderboard`
Print verbatim `gbench` rankings (Markdown or JSON) and optionally write `leaderboard.md`, `leaderboard.json`, and `leaderboard.html` (Radar + Scatter/Pareto).

```bash
uv run gbt leaderboard [--results-dir DIR] [--pillar all] [--comparable] [--include-invalid] [--write] [--fields F1,F2] [--limit N] [--cursor TOK] [--json]
```

### `gbt results-web`
Generate the offline interactive `results.html` Results & Traces Explorer.

```bash
uv run gbt results-web [--results-dir DIR] [--no-traces] [--open] [--json]
```

### `gbt docs`
Generate and optionally open the offline multi-page HTML docs site (`index.html`, `runs.html`, `categories.html`, `providers.html`, `contract.html`, `agentic.html`, `database.html`, `recipes.html`, `tui.html`, `cli.html`, plus `llms.txt`).

```bash
uv run gbt docs [--results-dir DIR] [-o OUT_DIR] [--open] [--json]
```

### `gbt install-skill`
Install, inspect, or print the `gbench-tui` Agent Skill (`SKILL.md`) — the **default, zero-overhead** integration for terminal-capable coding agents (OpenCode, Antigravity, Claude Code, Gemini CLI, Cursor, Codex).

```bash
uv run gbt install-skill [--target {agents,agy,claude,cursor,opencode,gemini,project,all}] [--dir PATH] [--status] [--print] [--json]
```

### `gbt mcp` / `gbt install-mcp` / `gbt export-plugin` *(Optional MCP & Extension Bundles)*
Run the **optional** native stdio MCP server (18 typed tools, 5 live resources, 4 prompts — recommended for terminal-less clients like Claude Desktop or strict tool-allowlist hosts), register it across clients, or export Antigravity, Claude Code & Gemini CLI extension bundles.

```bash
uv run gbt mcp
uv run gbt install-mcp [--target {agy,claude,cursor,opencode,project,all}] \
                       [--file PATH] [--schema {mcpServers,opencode}] \
                       [--command auto|gbt|PATH] [--status] [--uninstall] [--json]
uv run gbt export-plugin -o <out_dir> [--target {agy,claude,gemini,all}] [--command gbt] [--json]
```
- `--command auto` (default for `install-mcp`) resolves the exact `gbt` binary from the active Python virtualenv so desktop/IDE MCP hosts never hit stripped-`PATH` or stale global-shim errors.
- For **Claude Desktop**, use `--file "$HOME/Library/Application Support/Claude/claude_desktop_config.json"`.

### `gbt recommend`
Rank configured endpoints & benchmarked models by host hardware, `hf-mem` fit, and verbatim local `gbench` accuracy/speed; optionally emit a secret-free provider config snippet for a coding agent (`--harness`).

```bash
uv run gbt recommend [--harness ID] [--pillar Coding] [--ctx 32768] \
                     [--max-mem-pct 80] [--benchmarked-only] [--emit-config] [--json]
```

### `gbt schema` & `gbt plan`
Discover Draft 2020-12 JSON Schemas for CLI Contract v1.0 and validate upstream `gbench` `JobSpec` execution plans before launch.

```bash
uv run gbt schema [command] --json
uv run gbt plan [--spec job.json] [--base-url URL --model ID] [--evals SUITE ...] [--with-dry-run] --json
```

### `gbt policy`, `gbt approve`, `gbt deny`, `gbt annotate` & `gbt view`
Human oversight gates, isolated run annotations (`gbtui.json`), and shared plain-text TUI snapshots.

```bash
uv run gbt policy show|init|set|disable --json
uv run gbt approve <job_id> --json
uv run gbt deny <job_id> [--reason "..."] --json
uv run gbt annotate <run_id> [--note "..."] [--invalid --reason "..."] [--valid] --json
uv run gbt view home|endpoints|live|results|leaderboard|suites [--text|--json]
```

### `gbt traces`
Inspect verbatim, secret-redacted per-sample traces from a `gbench` run (bounded for agent context safety).

```bash
uv run gbt traces <run_id> [--benchmark SUITE] [--failed] [--passed] \
                  [--sample SUITE:IDX] [--limit 20] [--truncate 1200] [--results-dir DIR] [--json]
```

### `gbt compare`
Compare two `gbench` runs using `gbench`'s native comparability & sample-level diff engine.

```bash
uv run gbt compare <run_a> <run_b> [--details] [--limit 20] [--truncate 1200] [--results-dir DIR] [--json]
```

### `gbt gate`
Enforce a deterministic pass/fail regression gate (`0` pass, `1` fail, `2` not comparable / no overlap).

```bash
uv run gbt gate --baseline <run_a> --candidate <run_b> \
                [--max-regression 2.0] [--require-comparable] \
                [--benchmarks SUITE ...] [--results-dir DIR] [--json] [-q/--quiet]
```

### `gbt merge`
Merge two or more sharded `gbench` run directories via `gbench.merge.merge_runs()`.

```bash
uv run gbt merge <dir1> <dir2> [...] [-o OUT_DIR] [--results-dir DIR] [--dry-run] [--json] [-q/--quiet]
```

### `gbt report`
Generate a standalone Markdown & HTML evaluation report.

```bash
uv run gbt report [--results-dir DIR] [--title "gbench Evaluation Report"] [--json] [-q/--quiet]
```

### `gbt web`
Launch `gbench`'s official FastAPI web UI (`python -m gbench.web`, requires `uv sync --extra web`).

```bash
uv run gbt web [--port 8765] [--results-dir DIR]
```

---

## SQLite Database (`gbt db`)

### `gbt db sync`
Build or refresh `<results_dir>/gbench_results.db` from local runs, official `gbench` benchmark metrics, and an optional reference SQLite DB.

```bash
uv run gbt db sync [--results-dir DIR] [--out PATH] [--reference-db PATH] [--json]
```

### `gbt db query`
Run a read-only SQL query against `gbench_results.db` (standard SQLite — also queryable via MCP `query_results_db`, `sqlite3`, or DuckDB).

```bash
uv run gbt db query "<SQL>" [--db PATH] [--results-dir DIR] [--json]
```

### `gbt db export-submission`
Export a secret-redacted JSON bundle of local runs for community DB merging.

```bash
uv run gbt db export-submission -o <out_dir> [--results-dir DIR] [--json]
```

---

## Dataset Export

### `gbt export`
Export one or more `gbench` runs (or all non-archived runs if omitted) as a Hugging Face dataset with `README.md`.

```bash
uv run gbt export [run_id ...] -o <out_dir> \
                  [--schema {gbench,chatml,sharegpt}] \
                  [--format {jsonl,parquet}] \
                  [--filter {all,passed,failed}] \
                  [--reasoning {think_tags,separate,strip}] \
                  [--title "gbench Evaluation Dataset"] \
                  [--results-dir DIR]
```

---

## Environment Variables & Paths

| Variable / Path | Default | Purpose |
|---|---|---|
| `GBTUI_HOME` | `~/.config/gbench-tui` | Config directory (`config.json`) |
| `results_dir` (in `config.json`) | `~/.local/share/gbench-tui/results` | Default storage for `gbench` runs, `gbench_results.db`, `leaderboard.html`, and `results.html` |
| `GBENCH_*` | *(managed in `g → e`)* | Non-secret `gbench` runtime knobs forwarded into `python -m gbench.cli` |
