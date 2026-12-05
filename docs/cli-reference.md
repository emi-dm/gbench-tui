# CLI Reference (`gbt`)

Every command is available via **`gbt`**, **`gbtui`**, **`gbench-tui`**, or **`python -m gbtui`** (use `uv run gbt ...` inside the repo, or install globally with `uv tool install .` to run `gbt` anywhere). Running with no subcommand launches the interactive curses TUI.

```text
gbt [--version] <command> [options]
```

---

## Discovery & Local Models

### `gbt setup`
One-command onboarding for new users: discovers local inference engines, cleans any unused `local-llama` placeholder, installs `SKILL.md`, and registers `gbt mcp` (auto-pinning the active virtualenv binary) for detected or all coding agents.

```bash
uv run gbt setup [--agents {auto,all,none}] [--no-discover] [--timeout 0.8] [--command auto] [--json]
```

### `gbt doctor`
Run a complete environment health audit across `gbench` runtime, `PATH` shims, Docker daemon, inference engines, `--tokenizer` readiness, installed Agent Skills, and MCP binary validity.

```bash
uv run gbt doctor [--timeout 0.8] [--json]
```

### `gbt context`
One-shot live environment snapshot built for AI agents and quick diagnostics: reports all 5 local inference engines (Ollama MLX/GGUF, `llama.cpp` / auto-start GGUFs, Docker Model Runner, LM Studio, vLLM), Docker daemon status, every saved endpoint's reachability & `--tokenizer` readiness, built-in/custom presets, hardware summary, and interactive ask-before-running guidance.

```bash
uv run gbt context [--timeout 0.8] [--json]
```

### `gbt presets`
List all built-in and custom `gbench` presets with their exact steps and Docker sandbox requirements.

```bash
uv run gbt presets [--json]
```

### `gbt discover`
Auto-discover local OpenAI-compatible servers (Ollama, Docker Model Runner, `llama-server`, LM Studio, vLLM).

```bash
uv run gbt discover [--add] [--timeout 0.8] [--json]
```
- `--add`: Save newly discovered models as endpoints in `~/.config/gbench-tui/config.json`.
- `--timeout <float>`: Per-port probe timeout in seconds (default: `0.8`).
- `--json`: Output discovered endpoints as JSON.

### `gbt import-gguf`
Scan a directory for local `.gguf` base models and LoRA adapters by parsing binary GGUF headers.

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

### `gbt endpoint`
Inspect saved endpoints (including effective `--tokenizer`) or update endpoint fields non-interactively without editing `config.json` by hand.

```bash
uv run gbt endpoint list [--json]
uv run gbt endpoint set <name_or_model> [--tokenizer HF_ID_OR_PATH] \
                        [--ctx N] [--lora PATH] [--lora-scale 1.0] \
                        [--target-harness ID] [--active] [--json]
```

### `gbt mem`
Estimate inference memory (weights, KV cache, runtime overhead, attached LoRA, and GPU fit) via `hf-mem` without downloading weights.

```bash
uv run gbt mem <target> [--ctx N] [--batch-size 1] [--kv-cache-dtype auto] \
                        [--gpu-memory 24GiB] [--file FILE] [--lora PATH] [--json]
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
               [--thinking] [--tokenizer HF_ID_OR_PATH] \
               [--lora PATH] [--lora-scale 1.0] [--dry-run] \
               [--results-dir DIR] [--background] [--events-jsonl] \
               [--on-complete CMD] [--json] [-q/--quiet]
```
- `--dry-run` is propagated to every step of `--preset` (both synchronous and `--background`).
- `--tokenizer` overrides `endpoint.tokenizer` for `gbench --remote-endpoint` (required by `gbench` when the endpoint has no saved tokenizer or HF repo model ID).

Raw `gbench` pass-through:
```bash
uv run gbt run -- --help
```

### `gbt arena`
Run **Contenders Arena** (multiple endpoints) or **LoRA Scale Arena** (one base GGUF + LoRA across scales) under an identical preset.

```bash
# Contenders Arena (sync, streaming NDJSON, dry-run, or detached background job)
uv run gbt arena --preset smoke --endpoints ep1 ep2 ep3 [--tokenizer HF_ID] [--dry-run] [--background] [--events-jsonl] [--json]

# LoRA Scale Arena
uv run gbt arena --endpoint base-ep --lora ~/loras/a.gguf \
                 --scales 0.0 0.5 0.75 1.0 1.25 --preset smoke [--tokenizer HF_ID] [--dry-run] [--background] [--on-complete CMD]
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
List recorded `gbench` runs.

```bash
uv run gbt runs [--results-dir DIR] [--all] [--json]
```

### `gbt leaderboard`
Print verbatim `gbench` rankings (Markdown or JSON) and optionally write `leaderboard.md`, `leaderboard.json`, and `leaderboard.html` (Radar + Scatter/Pareto).

```bash
uv run gbt leaderboard [--results-dir DIR] [--pillar all] [--comparable] [--write] [--json]
```

### `gbt results-web`
Generate the offline interactive `results.html` Results & Traces Explorer.

```bash
uv run gbt results-web [--results-dir DIR] [--no-traces] [--open]
```

### `gbt docs`
Generate and optionally open the offline multi-page HTML docs site (`index.html`, `runs.html`, `categories.html`, `providers.html`, `database.html`, `tui.html`, `cli.html`).

```bash
uv run gbt docs [--results-dir DIR] [-o OUT_DIR] [--open]
```

### `gbt install-skill`
Install, inspect, or print the `gbench-tui` Agent Skill (`SKILL.md`) for AI coding agents.

```bash
uv run gbt install-skill [--target {agents,agy,claude,cursor,project,all}] [--dir PATH] [--status] [--print]
```

### `gbt mcp` / `gbt install-mcp` / `gbt export-plugin`
Run the native stdio MCP server (17 typed tools, 5 live resources, 4 prompts), register it across coding agents, or export Antigravity & Claude Code plugin bundles.

```bash
uv run gbt mcp
uv run gbt install-mcp [--target {agy,claude,cursor,opencode,project,all}] \
                       [--file PATH] [--schema {mcpServers,opencode}] \
                       [--command auto|gbt|PATH] [--status] [--uninstall] [--json]
uv run gbt export-plugin -o <out_dir> [--target {agy,claude,all}] [--command gbt] [--json]
```
- `--command auto` (default for `install-mcp`) resolves the exact `gbt` binary from the active Python virtualenv so MCP hosts never hit stripped-`PATH` or stale global-shim errors.

### `gbt recommend`
Rank configured endpoints & benchmarked models by host hardware, `hf-mem` fit, verbatim `gbench` accuracy/speed, and Harness Lens compatibility.

```bash
uv run gbt recommend [--harness ID] [--pillar Coding] [--ctx 32768] \
                     [--max-mem-pct 80] [--benchmarked-only] [--emit-config] [--json]
```

### `gbt harness-lens`
Inspect, sync, and compare coding-agent harnesses from [`harness-hub/harness-lens`](https://huggingface.co/spaces/harness-hub/harness-lens) and run pre-run compatibility checks (`Endpoint × Harness × gbench suites`).

```bash
uv run gbt harness-lens list [--sync] [--json]
uv run gbt harness-lens show <harness_id> [--refresh] [--json]
uv run gbt harness-lens compare <harness_a> <harness_b> [--json]
uv run gbt harness-lens check [endpoint] [--harness ID] [--evals SUITE ...] [--json]
uv run gbt harness-lens open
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

## SQLite Database, Datasette & Hugging Face Space (`gbt db`)

### `gbt db sync`
Build or refresh `<results_dir>/gbench_results.db` from local runs, official `gbench` benchmark metrics, and an optional reference SQLite DB.

```bash
uv run gbt db sync [--results-dir DIR] [--out PATH] [--reference-db PATH] [--json]
```

### `gbt db query`
Run a read-only SQL query against `gbench_results.db`.

```bash
uv run gbt db query "<SQL>" [--db PATH] [--results-dir DIR] [--json]
```

### `gbt db explore`
Sync the DB and launch **Datasette + `datasette-charts`** (`charts.datasette.io`) with pre-built canned queries (requires `uv sync --extra datasette`).

```bash
uv run gbt db explore [--port 8001] [--results-dir DIR]
```

### `gbt db lite-url`
Generate a serverless **Datasette Lite** browser URL for a publicly hosted `gbench_results.db`.

```bash
uv run gbt db lite-url <https_db_url> [--query leaderboard_summary]
```

### `gbt db export-submission`
Export a secret-redacted JSON bundle of local runs for community DB merging.

```bash
uv run gbt db export-submission -o <out_dir> [--results-dir DIR]
```

### `gbt db init-space`
Scaffold a ready-to-push **Hugging Face Docker Space** bundling Datasette + `datasette-charts`, `gbench_results.db`, `leaderboard.html`, and `results.html`.

```bash
uv run gbt db init-space -o <out_dir> [--title "gbench Results Hub"] [--results-dir DIR]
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
