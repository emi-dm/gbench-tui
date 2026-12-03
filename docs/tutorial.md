<p align="center">
  <img src="../assets/logo-tui.png" alt="gbench-tui logo" width="420" />
</p>

# Quickstart Tutorial: Getting Started with `gbt`

This hands-on tutorial walks you from zero to running your first official [`gbench`](https://github.com/google-deepmind/gbench) evaluations, checking model memory with `hf-mem`, comparing models or LoRAs in **Arena**, viewing interactive Radar & Pareto charts, and querying your results with SQLite + Datasette.

---

## Prerequisites

- **Python 3.11+**
- **[`uv`](https://docs.astral.sh/uv/)** package manager
- At least one local or remote OpenAI-compatible model server (e.g. **Ollama**, **Docker Model Runner**, **llama-server**, **LM Studio**, or **vLLM**) **or** a local `.gguf` file with `llama-server` installed.

---

## Step 1 — Install `gbench-tui` (`gbt`)

Clone the repository and sync dependencies with `uv`:

```bash
git clone https://github.com/emi-dm/gbench-tui
cd gbench-tui
uv sync
```

`uv sync` installs `gbench` and `hf-mem` automatically alongside the `gbt` (also aliased as `gbtui` and `gbench-tui`) command.

Optional extras (you can install them now or later):

```bash
uv sync --extra evals      # optional: gbench[evals] dependencies
uv sync --extra web        # optional: enables `gbt web` / W shortcut (gbench official web UI)
uv sync --extra datasette  # optional: enables `gbt db explore` (Datasette + datasette-charts)
```

Verify your installation:

```bash
uv run gbt --version
```

### Ways to Launch `gbench-tui`

You can run the TUI (or any CLI subcommand) using any of these aliases:
- Inside the repo: `uv run gbt`, `uv run gbtui`, `uv run gbench-tui`, or `uv run python -m gbtui`
- Globally from **any** directory after `uv tool install .`: just type `gbt`, `gbtui`, or `gbench-tui`!

> **Using AI coding agents?** Install the built-in Agent Skill (`SKILL.md`) so Antigravity, Claude Code, Cursor, OpenCode, Codex, Pi, or Hermes know how to run `gbt` for you: run `uv run gbt install-skill` (or inside the TUI: **`g · gbench & DB`** → **`K`**).

---

## Step 2 — Launch the TUI & Discover Your Models

Start the interactive terminal UI:

```bash
uv run gbt
```

You land on the **Home Command Center**, organized into three sections:
- **BENCHMARK**: `1 · Endpoints`, `2 · Run`, `3 · Arena`, `4 · Live run`
- **ANALYZE**: `5 · Results`, `6 · Leaderboard`, `7 · Suites`, `8 · Metrics`, `9 · Export`
- **SYSTEM**: `g · gbench & DB`, `s · Settings`

> **Tip**: Press `t` anytime on the Home screen to cycle through **17 color themes**, or `T` for a **live-preview theme picker**.

### Option A: Auto-Discover Running Local Servers (Fastest)

If you already have **Ollama** (`:11434`), **Docker Model Runner** (`:12434`), **llama-server** (`:8080`/`:8081`), **LM Studio** (`:1234`), or **vLLM** (`:8000`) running:

- **In the TUI**: Press `1` (`Endpoints`) → `D` (`Discover`), then confirm to save discovered models.
- **Or via CLI**:
  ```bash
  uv run gbt discover --add
  ```

### Option B: Import Local `.gguf` Files

If you have `.gguf` files on disk (for `llama-server`):

- **In the TUI**: Press `1` (`Endpoints`) → `F` (`Import folder`) and enter your GGUF folder path. `gbt` reads the binary GGUF header directly to auto-detect model name, quantization, architecture, and context length.
- **Or via CLI**:
  ```bash
  uv run gbt import-gguf ~/models --recursive --add
  ```

Press `Space` on an endpoint in `1 · Endpoints` to make it your **active target**, and press `t` to test connectivity (or `s` to start `llama-server` for a GGUF endpoint).

---

## Step 3 — Check Memory Footprint with `hf-mem`

Before running long-context benchmarks or launching a large GGUF, estimate weights, KV cache, and total RAM/VRAM without downloading any model weights:

- **In the TUI**: In `1 · Endpoints`, highlight a model and press `m` (or `M` to estimate any Hugging Face repo ID like `google/gemma-3-4b-it`). The estimated GiB is saved to your endpoint and also used in the Leaderboard's **Memory vs Score Pareto plot**.
- **Or via CLI**:
  ```bash
  uv run gbt mem google/gemma-3-4b-it --ctx 8192 --gpu-memory 24GiB
  ```

---

## Step 4 — Run Your First `gbench` Evaluation

Let's start with a quick **Golden Set** or **smoke** run to verify everything end-to-end.

### In the TUI

1. From Home, press `2` (`Run`).
2. Review the prefilled target endpoint and tier (`golden` is a fast sanity check; `evals` runs official `gbench` benchmarks like `aime25`, `gsm8k`, `ifeval`, etc.).
3. *(Optional)* Select **Dry run** to inspect the exact `python -m gbench.cli` command without executing, or **Preflight** to verify endpoint health first.
4. Select **Start run**. `gbt` switches to **`4 · Live run`**, where you can watch the live `ProgressTracker` progress bar, elapsed timer, and streamed logs.
   - You can press `Esc` / `q` to return to Home while the run continues in the background, and press `4` anytime to come back.

### Or via CLI

```bash
# Quick smoke preset (Golden Set + lightweight evals)
uv run gbt run --preset smoke

# Or run specific official gbench eval suites with a small sample limit
uv run gbt run --tier evals --evals gsm8k ifeval --eval-limit 20
```

---

## Step 5 — Compare Models or LoRAs in **Arena**

Want to pit multiple models, quantizations, or LoRA adapter scales against each other under the exact same `gbench` preset?

### Attaching a LoRA to a GGUF Endpoint

1. Go to `1 · Endpoints`, highlight a GGUF endpoint, and press `l`.
2. Enter the path to your `.gguf` LoRA file and scale (e.g. `1.0`).
3. `gbt` automatically passes `--lora` / `--lora-scaled` to `llama-server` and tags the `gbench` run with `--tags lora:<adapter>`.

### Running Arena (`3 · Arena`)

- **Contenders Arena**: Pick 2+ endpoints and a preset (e.g. `smoke`). `gbt` runs them back-to-back, stopping local `llama-server` instances cleanly between contenders to free RAM/VRAM.
- **LoRA Scale Arena**: Sweep a single LoRA across scales (`0.0, 0.5, 0.75, 1.0, 1.25`) to find the sweet spot where your adapter improves scores without hurting base capabilities.

CLI equivalent:

```bash
uv run gbt arena --lora ~/loras/my-adapter.gguf --scales 0.0 0.5 1.0 --preset smoke
```

---

## Step 6 — Inspect Results, Metrics & Interactive Web Dashboards

Once you have one or more completed runs:

1. **Results & Traces (`5 · Results`)**:
   - Press `Enter` on any run to see verbatim `gbench` scores and drill into per-sample traces (`f` filters to failures only).
   - Press `d` to **Compare A vs B** using `gbench`'s native comparability checks (`comparable`, `scaffold_ids`, `divergences`).
   - Press `b` for a **1-key Base vs LoRA diff** against the matching base run.
   - Press `o` to generate and open **`results.html`** — a standalone offline **Results & Traces Explorer**.
2. **Leaderboard (`6 · Leaderboard`)**:
   - View rankings grouped by official `gbench` pillars (`p` cycles pillars, `c` toggles comparable-only).
   - Press `o` to open **`leaderboard.html`** in your browser — featuring an interactive **SVG Radar Chart** (Benchmarks or Pillars) and a **Scatter / Dot Plot with Pareto Frontier** (`hf-mem` GiB / tok/s / TTFT / bpw vs Score).
3. **Exact Per-Benchmark Metrics (`8 · Metrics`)**:
   - Curious how `aime25` vs `ifeval` vs `humaneval` are scored? Press `8` (or run `uv run gbt metrics`) to inspect the exact metric formulas extracted live from your installed `gbench` package.

CLI shortcuts:

```bash
uv run gbt leaderboard --write     # writes leaderboard.md, leaderboard.json, leaderboard.html
uv run gbt results-web --open      # writes & opens results.html
```

---

## Step 7 — SQLite Database, Datasette + `datasette-charts` & HF Space

Turn all your runs into a queryable SQLite database (`gbench_results.db`) with pre-built SQL views (`v_leaderboard`, `v_model_summary`):

- **In the TUI**: Press `S` from Home (or `g` → `S`) to open the **SQLite & Datasette Hub**.
- **Via CLI**:
  ```bash
  # Sync local runs + official gbench metrics into gbench_results.db
  uv run gbt db sync

  # Run an instant SQL query
  uv run gbt db query "SELECT base_model, quant, adapter, mean_pct, est_mem_gb FROM v_model_summary"

  # Launch interactive Datasette + datasette-charts UI (requires --extra datasette)
  uv run gbt db explore

  # Scaffold a ready-to-push Hugging Face Docker Space with Datasette + charts + HTML dashboards
  uv run gbt db init-space -o ./hf-gbench-space --title "My gbench Hub"
  ```

---

## Step 8 — Export as a Hugging Face Dataset

Package your runs and traces into a clean JSONL or native `pyarrow` Parquet dataset with an auto-generated dataset card (`README.md`):

- **In the TUI**: Press `9` (`Export`) and pick schema (`gbench`, `chatml`, or `sharegpt`), format (`jsonl` or `parquet`), and filter (`all`, `passed`, `failed`).
- **Or via CLI**:
  ```bash
  uv run gbt export -o ./my-gbench-dataset --format parquet --schema chatml --filter passed
  ```

---

## Where to Go Next

- **[TUI Guide](tui-guide.md)** — Full walkthrough of every screen, keyboard shortcut, and all 17 themes.
- **[Endpoints, LoRAs & `hf-mem`](endpoints-loras-hfmem.md)** — Local server discovery, GGUF header scanning, LoRA Scale Arena, and memory estimation.
- **[Benchmarks, Metrics & Comparison](benchmarks-and-metrics.md)** — Tiers, presets, per-benchmark metrics, Shard Merge, and `GBENCH_*` env knobs.
- **[Database, Datasette & Web Dashboards](database-and-web.md)** — SQLite schema, Reference Community DB, `datasette-charts`, Datasette Lite, and HF Spaces.
- **[CLI Reference](cli-reference.md)** — Every `gbt` command and option.
