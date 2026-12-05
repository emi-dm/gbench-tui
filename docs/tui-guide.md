# TUI Guide

`gbench-tui` (`gbt`) is built on Python's native `curses` with a flicker-free double-buffered compositor (`noutrefresh` + `doupdate`), continuous ~30fps monotonic-clock animations (`anim_phase`, cubic easing, damped progress bars), and 17 live-preview color themes.

Launch it using any alias (`gbt`, `gbtui`, `gbench-tui`, or `python -m gbtui` — prefix with `uv run` inside the repo, or install globally via `uv tool install .`):

```bash
uv run gbt
```

---

## Redesigned Home Command Center

When you launch `gbt`, an eased prism reveal sweeps across the `GBENCH` wordmark (press any key to skip immediately) and presents a two-column dashboard:

1. **Hero Banner & Live KPI Deck** (top row, adapts gracefully to narrow terminals):
   - Version & status pills (`gbench <ver>`, `gbt v<ver>`, active theme label).
   - **3 elevated KPI telemetry tiles**:
     - **Runs**: total run count, ranked model variants, pass rate with smooth damped bar, and SQLite sync indicator.
     - **Leader**: top-ranked model variant, verbatim mean score with gradient bar, benchmark count, and active adapter label.
     - **Target**: active endpoint pulse indicator, latency (`ms`) or GGUF status, selected tier, and saved `hf-mem` GiB estimate.
2. **Categorized Command Center Dock + Action Inspector** (left column):
   - Menu items grouped into **BENCHMARK** (`1–4`), **ANALYZE** (`5–9`), and **SYSTEM** (`g`, `s`) with `[key]` badges, left accent bar, and live right-aligned status badges (endpoint status, live run spinner, run count, leader %, catalog count, SQLite status, active theme).
   - **Contextual Action Inspector** directly beneath the dock showing the highlighted screen's icon, hotkey, and full capabilities.
3. **Telemetry, Podium & Recent Runs** (right column):
   - **Target & Host Telemetry**: active endpoint URL, `hf-mem` estimate, `llama-server` PID & RSS memory (for local GGUFs), and live RAM/swap bar with historical sparkline.
   - **Active / Last Run Spotlight**: appears automatically whenever a run is active or has just finished (with smooth progress bar or wave bar).
   - **Leaderboard Podium**: Top 3 ranked models with medal icons and proportional score bars.
   - **Recent gbench Runs** (or a 3-step **Quickstart Checklist** when your results folder is empty).

---

## Screen Map & Keyboard Shortcuts

### Home Screen

| Key | Action |
|---|---|
| `↑` / `↓` or `j` / `k` | Move selection in Command Center |
| `Enter` | Open selected screen |
| `1` – `9`, `l`, `g`, `s`, `h` | Jump directly to any screen (`l`/`L` → **Harness Lens**, `m` → Metrics, `0` → Export, `d` → gbench & DB, `h`/`H` → Docs web) |
| `S` | Open **SQLite & Datasette Hub** directly |
| `h` / `H` | Generate & open interactive offline **Docs (`docs.html`)** in your browser |
| `W` | Launch official `gbench web` UI (`python -m gbench.web`) |
| `r` | Open details of the most recently finished run |
| `t` / `T` | Cycle color theme / open live-preview theme picker |
| `?` | Show built-in help overlay |
| `q` / `Esc` / `Ctrl+C` | Fast non-hanging exit (cancels active run if confirmed; stops managed `llama-server`s if enabled) |

### `1 · Endpoints`

Models are automatically **grouped by provider** (**llama.cpp**, **Ollama**, **Docker Model Runner**, **LM Studio**, **vLLM**, **OpenAI / Remote**) with live memory residency pills (`● LOADED`, `◐ READY`, `○ OFF`).

| Key | Action |
|---|---|
| `s` | **Load / Start** model into memory (`llama-server`, Ollama `keep_alive`, LM Studio `lms load`, or warm-up) |
| `u` | **Unload / Stop** model from RAM/VRAM (`llama-server` stop, Ollama `keep_alive: 0`, `docker model unload`, `lms unload`) |
| `P` | **Pull / Download** a new model live via `ollama pull` or `docker model pull` |
| `Enter` | Edit selected endpoint (including provider group) |
| `Space` | Set as active target endpoint |
| `a` | Add a new endpoint manually |
| `D` | Auto-discover running Ollama, Docker Model Runner, llama-server, LM Studio & vLLM |
| `g` | Register a single local `.gguf` model (reads GGUF header metadata) |
| `F` | Scan a folder recursively for `.gguf` base models and LoRAs |
| `l` | Attach / edit / clear a LoRA `.gguf` adapter & scale (`--lora` / `--lora-scaled`) |
| `m` / `M` | Open interactive visual **`hf-mem`** estimator (`c` ctx · `b` batch · `k` kv-dtype · `g` GPU cap · `m` model · `j` JSON) |
| `t` | Probe / test endpoint connectivity & served model IDs |
| `d` | Delete endpoint from config |

### `2 · Run`

Configure and launch official `gbench` runs — defaults to **`evals`**, with a live **Tier Explainer & Command Preview** panel and an inline **`? Run & Tiers Guide`** action.

- Eval suites are **grouped by official `gbench` category** (`CODING & ALGORITHMIC DESIGN`, `GENERAL KNOWLEDGE & SCIENTIFIC REASONING`, `MATHEMATICS & PROOFS`, `LONG CONTEXT & RETRIEVAL`, `TOOL USE & AGENTIC WORKFLOWS`, `MULTIMODAL VISION & GROUNDING`). Press `Space` to toggle a single suite or **`c`** to toggle an entire category.
- Includes inline actions for **Dry run**, **Preflight**, and **Run & Tiers Guide** (TUI or browser `docs.html`).

### `3 · Arena`

Run multi-contender or multi-scale evaluations back-to-back under identical `gbench` presets:
- **Contenders Arena**: Compare 2+ models, quantizations, or LoRA configurations. Automatically stops local `llama-server` between contenders to reclaim RAM/VRAM.
- **LoRA Scale Arena**: Sweep one base GGUF + LoRA adapter across scales (default `0.0, 0.5, 0.75, 1.0, 1.25`) to measure exact capability deltas.

### `4 · Live run` (Split-Pane Mission Control)

Live monitor powered by `gbench.web.progress.ProgressTracker` and the shared `~/.cache/gbench-tui/active_runs/` heartbeat registry:
- Smoothly interpolated progress bar & percentage (`d/t`), Arena step badge, elapsed timer, current task name, and live scrollable stdout/stderr log.
- **Mission Control auto-attach:** When an AI coding agent (`agy`, Claude Code, OpenCode) launches `gbt run`, `gbt arena`, or an MCP job in another terminal pane, Home lights up with an **`⚡ MCP RUN`** / **`⚡ CLI RUN`** badge and `4 · Live run` attaches automatically with live progress, ETA, redacted logs, and smooth completion handover (`r ▸ inspect`).
- Press `c` to cancel either an in-process run or an attached external CLI/MCP run cleanly; press `Esc` / `q` to leave it running in the background while browsing other screens.

### `5 · Results`

Browse all runs in your results directory (non-archived by default; toggle archived inside the screen). Automatically watches `results_dir` and reloads live whenever an external CLI/MCP run completes.

| Key | Action |
|---|---|
| `Enter` | Open run detail (verbatim scores, metadata, tags, `gbench` commit) |
| `d` | **Compare A vs B** (shows `gbench` `comparable`, `scaffold_ids`, `divergences`, score deltas, and sample-level improvements/regressions) |
| `b` | **1-key Base vs LoRA diff** (automatically finds the matching base run for a LoRA run) |
| `o` | Generate & open offline **`results.html`** in your browser |
| `M` | **Merge Shards** (`gbench.merge.merge_runs`) on marked runs |
| `S` | Sync runs into SQLite (`gbench_results.db`) & open Datasette Hub |
| `W` | Launch official `gbench web` |
| `m` | Mark / unmark runs for batch export or shard merging |
| `x` | Export marked (or highlighted) runs to JSONL / Parquet |

Inside **Run Detail**: `Enter` opens per-sample **Traces**, `f` filters to **Failures only**, `l` views raw run logs, `x` exports that run.

### `6 · Leaderboard`

Rankings built verbatim from your `gbench` results, grouped by `(base_model, quant, adapter)`. Automatically refreshes live when new external CLI/MCP runs finish.

| Key | Action |
|---|---|
| `Enter` | Open model variant breakdown across all benchmarks |
| `b` | Compare LoRA variant against its matching Base model |
| `p` | Cycle / select official `gbench` pillar filter |
| `←` / `→` | Scroll benchmark score columns horizontally |
| `/` | Filter models by text |
| `c` | Toggle comparable-only mode |
| `R` | Generate Markdown & HTML summary report |
| `w` | Write `leaderboard.md`, `leaderboard.json`, and `leaderboard.html` |
| `o` | Write & open **`leaderboard.html`** (Radar + Scatter/Pareto charts) in browser |

### `7 · Suites` & `8 · Metrics`

- **`7 · Suites`**: Live catalog from `gbench.web.cli_contract.discover_catalog()`. Press `Enter` for a detailed suite card, `Space` to queue suites for your next run, `/` to search, `l` to toggle Golden Set only, `r` to jump straight into `2 · Run`.
- **`8 · Metrics`**: Exact per-benchmark scoring metrics extracted via AST directly from your installed `gbench` suite files. Press `Enter` for the full metric definition and source file path, `p` to filter by pillar, `/` to search, or `g` for the `gbench` Tiers & Exit Codes guide.

### `9 · Export`

Interactive form to export runs & sample traces to Hugging Face datasets (`gbench`, `chatml`, `sharegpt`) in JSONL or native `pyarrow` Parquet format, or generate a full Markdown/HTML report.

### `g · gbench & DB`

System telemetry, hardware calibration snapshot (`gbench.utils.calibrate` + Apple Silicon Metal GPU detection on macOS), **Install Agent Skill (`K`)**, **Native MCP Server & Plugin Bundles (`M`)**, **Harness Lens (`L`)**, safe non-secret `GBENCH_*` environment knobs (`e`), **SQLite & Datasette Hub** (`S`), **Hugging Face Space scaffold** (`H`), and official **`gbench web`** launcher (`W`).

### `s · Settings`

Configure:
- Results directory (`~/.local/share/gbench-tui/results` or custom path)
- Reference Community SQLite DB path (`reference_db`) for comparing local models against community baselines
- Color theme (17 palettes with live preview)
- Memory guard threshold, auto-stop `llama-server` on exit, and **On-complete shell hook** (`on_complete_hook`)
- Install / Update **Agent Skill (`SKILL.md`)** and register **Native MCP Server (`gbt mcp`) & Plugin Bundles**

### `h · Docs (web)`

Generate and open the offline 10-page interactive HTML documentation site (`docs/index.html`, including **Harness Lens** comparator and **Agentic & MCP** explorer) directly in your browser.

---

## 17 Live-Preview Color Themes

Press `t` on Home to cycle themes or `T` to open the live-preview selector (`↑↓` previews immediately on the background canvas; `Enter` saves to `~/.config/gbench-tui/config.json`; `Esc` restores):

`aurora` · `tokyo` · `catppuccin` · `dracula` · `nord` · `gruvbox` · `rosepine` · `kanagawa` · `synthwave` · `everforest` · `solarized` · `monokai` · `amber` · `matrix` · `cyberpunk` · `ocean` · `mono`
