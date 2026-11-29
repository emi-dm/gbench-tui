# TUI Guide & Screenshots

Launch the terminal UI with `gbt` (or `gbtui` / `gbench-tui`).

---

## Screen Reference

| Key | Screen | What you do there |
|---|---|---|
| `1` | **Endpoints** | Add server (`a`), GGUF (`g`), import GGUF folder (`F`), auto-discover local servers (`D`), LoRA picker (`l`), `harness-hub` LoRA browser (`h`), start/stop `llama-server` (`s`), test (`t`), set active (`Space`). |
| `2` | **Run** | Saved evaluation presets (`smoke`, `core`, `coding`, `quant-shootout`, `harness-smoke`) or manual tier (Golden, evals, perf, preflight, Harbor + `normal`/`code_mode`) with command preview, RAM guard & duration estimate. |
| `3` | **Sweep & Matrix** | Overnight **Quantization Sweep** across multiple endpoints/GGUFs or **Adapter × Harness Matrix** (including `normal` vs `code_mode` A/B). |
| `4` | **Live run** | 5-stage pipeline, batch step indicator, progress bar with ETA, syntax-highlighted streamed logs (`w` wrap, `f` follow, `c` cancel, `b` background). |
| `5` | **Results** | Failure Taxonomy, Token Economy, Harbor Code Mode & KV cache telemetry, per-sample verdict explorer, notes/tags (`n`), archive (`a`/`A`), cleanup (`C`), and split-view **Compare A vs B** diff (`d`). |
| `6` | **Leaderboard** | `(base_model, quant, adapter, harness)` rankings, `H` Adapter × Harness heatmap, `M` launch matrix, `R` Markdown/HTML report, `o` offline HTML dashboard with Pareto Frontier. |
| `7` | **Harness Lens** | Inspect & compare 6 agent harnesses (`c`), read full live/reference system prompts (`p`) — Pi, OpenCode, Hermes, Claude Code, OpenHands, Aider — and launch interactive **Play** (`L`) against any endpoint + LoRA. |
| `8` | **Suites** | gbench's Golden Set cases and ~90 eval suites by pillar, prerequisites, primary metric badge, `Enter` guide, `m` metric, `Space` queue. |
| `9` | **Metrics** | Core formulas (with live `#1` worked example) & per-benchmark scoring protocols (`m` shortcut also works on Home), plus `b` quantization `bpw` table. |
| `0` | **Export** | Export **Knowledge Distillation / LoRA SFT** datasets (ChatML for Unsloth Studio & HF TRL, or ShareGPT), raw Hugging Face eval datasets (JSONL/Parquet), or comparative Markdown/HTML reports. |
| `d` | **Sandbox** | Modular setup installer (`i`), hardened Docker image (`b`), catalog refresh (`c`), live containers, `p` prune dead containers. |
| `s` | **Settings** | 17 live-preview colour themes (`t`/`T` also on Home), sandbox RAM/CPUs, host memory guard, finish notifications, results folder. |

---

## Colour Themes (`T`)

Press **`T`** on the Home screen (or inside **Settings**) to live-preview all **17 WCAG-contrast themes** as you scroll:

`Gemini Aurora`, `Antigravity Orbital` *(signature theme)*, `Cyber Neon`, `Solar Ember`, `Nordic Emerald`, `DeepMind Classic`, `Tokyo Night`, `Catppuccin Mocha`, `Dracula Prism`, `Gruvbox Forge`, `Monokai Pro`, `Nord Frost`, `Rosé Pine`, `Kanagawa Wave`, `Solarized Dark`, `One Dark Pro`, and `Synthwave '84`.

The selected theme syncs automatically with `leaderboard.html`.

---

## Screenshot Gallery

### Terminal UI

| Home — **`Antigravity Orbital`** *(signature theme)* | Live 17-Theme Preview Picker (`T`) |
| :---: | :---: |
| ![Antigravity Orbital Home](../assets/screenshots/16-antigravity-theme.png) | ![Live Theme Picker](../assets/screenshots/02-themes-live.png) |
| **Home — `Kanagawa Wave` (`1–0 · d · s` menu)** | **Endpoints, Quantizations & `harness-hub` LoRAs** |
| ![Home](../assets/screenshots/01-home.png) | ![Endpoints](../assets/screenshots/03-endpoints.png) |
| **Run Configuration, Presets & Duration Estimate** | **Harness Lens — Hermes Agent Anatomy** |
| ![Run](../assets/screenshots/04-run.png) | ![Harness Lens](../assets/screenshots/05-harness-lens.png) |
| **Harness System Prompt Viewer (`p`, XML highlight)** | **Results — Harbor Code Mode & KV Cache Telemetry** |
| ![Harness System Prompt](../assets/screenshots/06-harness-prompt.png) | ![Harbor Telemetry](../assets/screenshots/07-results-telemetry.png) |
| **Results — Failure Taxonomy & Token Economy** | **Leaderboard — Multi-Variant Rankings** |
| ![Run Diagnostics](../assets/screenshots/08-results-samples.png) | ![TUI Leaderboard](../assets/screenshots/09-leaderboard-tui.png) |
| **Leaderboard — Adapter × Harness Heatmap (`H`)** | **Suites Browser (90+ suites & `★` laptop badges)** |
| ![Adapter x Harness Matrix](../assets/screenshots/10-leaderboard-matrix.png) | ![Suites](../assets/screenshots/11-suites.png) |
| **Metrics — Core Formulas & By-Benchmark Protocols** | **Modular Setup & Hardened Docker Sandbox (`d`)** |
| ![Metrics](../assets/screenshots/12-metrics.png) | ![Modular Setup & Sandbox](../assets/screenshots/13-sandbox-setup.png) |

### Interactive Offline Web Leaderboard (`leaderboard.html`)

<p align="center">
  <img src="../assets/screenshots/14-web-matrix-charts.png" alt="Web Leaderboard — KPIs and Adapter x Harness Heatmap Matrix" width="900"><br>
  <sub>KPI strip, Quant/Adapter/Harness filter chips, and the <b>Adapter × Harness Heatmap Matrix</b> (with <code>code_mode</code> vs <code>normal</code> calls and KV cache hit %).</sub>
</p>

<p align="center">
  <img src="../assets/screenshots/15-web-pareto-table.png" alt="Web Leaderboard — Radar, Bar Charts and Pareto Frontier" width="900"><br>
  <sub><b>Radar / Polar Area</b> dimensions, grouped <b>Bar Charts</b>, and interactive <b>Pareto Frontier</b> scatter plot (<code>gScore vs decode tok/s</code>, <code>vs Size GB / bpw</code>, <code>vs gScore / 1k tok</code>).</sub>
</p>
