# gbench-tui (`gbt`)

A faithful terminal UI, CLI, SQLite database & offline web suite for [Google DeepMind's `gbench`](https://github.com/google-deepmind/gbench) with smooth 30fps prism animations, 17 live-preview themes, [`hf-mem`](https://github.com/alvarobartt/hf-mem) memory estimation, local model auto-discovery, LoRA & LoRA Scale Arena support, per-benchmark `gbench` metrics, **Datasette + `datasette-charts`** (`charts.datasette.io`) & Hugging Face Space hosting, polished **Leaderboard (Radar + Scatter/Pareto)** and **Results & Traces** web dashboards, and JSONL/Parquet dataset export.

`gbench` is a **direct Python dependency** of this package (`pyproject.toml`). Every suite catalog, Golden Set task, per-benchmark metric, execution, progress update, result summary, trace, comparison, shard merge, and hardware snapshot comes straight from `gbench`—`gbench-tui` never alters or invents benchmark scores.

## Features

- **100% `gbench`-native**:
  - Live catalog (pillars, eval suites, Golden Set tasks) from `gbench.web.cli_contract.discover_catalog()`.
  - Live **Per-Benchmark Metrics (`8 · Metrics` / `gbt metrics`)**: exact `result["metric"]` definitions extracted directly from `gbench`'s installed suite sources.
  - Direct host execution via `python -m gbench.cli` with `gbench.web.progress.ProgressTracker`, plus quick `--dry-run` & `--preflight` actions inside **2 · Run**.
  - Verbatim scores, per-sample traces, **Compare A vs B** (`comparable`, `scaffold_ids`, `divergences`), **1-key Base vs LoRA diff (`b`)**, and **Shard Merge (`M`)** via `gbench.merge.merge_runs()`.
  - Hardware & calibration snapshot (`gbench.utils.calibrate`), safe non-secret `GBENCH_*` env knobs (`e`), and integrated **`gbench web` launcher (`W`)**.
- **Smooth curses TUI & 17 Live-Preview Themes (`t` / `T`)**:
  - Continuous monotonic-clock 30fps aurora prism shimmer, eased intro reveal, damped sub-character progress bars, flicker-free `noutrefresh`/`doupdate` frames, and the full ordered screen workspace (`1–9 · g · s`).
- **SQLite Results DB, Datasette + `datasette-charts` & Hugging Face Space**:
  - Sync local runs + official `gbench` benchmark metrics + optional read-only **Community Reference DB** into `gbench_results.db` (`gbt db sync` / `S`).
  - Explore with **Datasette + `datasette-charts`** locally (`gbt db explore`), serverless in the browser via **Datasette Lite** (`gbt db lite-url`), or generate a ready-to-push **Hugging Face Docker Space** (`gbt db init-space` / `H`).
- **`hf-mem` Inference Memory Estimator (`m` / `gbt mem`)**:
  - Estimates weights, KV cache, runtime overhead, attached LoRA footprint, and hardware fit for Hugging Face repo IDs or local `.gguf` files via `hf-mem` without downloading weights.
- **Auto-Discovery, LoRAs & Arena (`3 · Arena`)**:
  - Auto-discover **Ollama** (`:11434`), **Docker Model Runner** (`:12434/engines/v1`), **llama-server** (`:8080`/`:8081`), LM Studio (`:1234`), and vLLM (`:8000`) via `gbench.utils.endpoint`.
  - Attach local LoRA `.gguf` adapters (`--lora` / `--lora-scaled`) to `llama-server` endpoints, pass native `--tags lora:<name>` to `gbench`, and run **Contenders Arena** or **LoRA Scale Arena** (`0.0, 0.5, 0.75, 1.0, 1.25`).
- **Offline Web Dashboards (`leaderboard.html` & `results.html`) & Dataset Export**:
  - **`leaderboard.html`**: glassmorphic Dark/Light UI with interactive **SVG Radar Chart** (Benchmarks or `gbench` Pillars), **SVG Scatter / Dot Plot with Pareto Frontier** (`hf-mem` GiB / tok/s / TTFT / bpw vs Score), and sortable rankings table.
  - **`results.html`**: matching offline **Results & Traces Explorer** with chronological score timeline dot plot, run inspector, sample trace viewer (All / Passed / Failed), and built-in A vs B diff.
  - Export evaluations to **JSONL** or native **`pyarrow` Parquet** (`gbench`, `chatml`, `sharegpt`) with a Hugging Face dataset card (`README.md`).

## Installation

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/emi-dm/gbench-tui && cd gbench-tui
uv sync                      # installs gbench + hf-mem + gbt / gbtui / gbench-tui
uv sync --extra evals        # optional: install gbench[evals] extras
uv sync --extra web          # optional: enable `gbt web` / W shortcut (gbench official web UI)
uv sync --extra datasette    # optional: enable `gbt db explore` (Datasette + datasette-charts)
```

## Usage

```bash
uv run gbt                                         # launch the TUI
uv run gbt discover --add                          # discover Ollama, Docker Model Runner, llama-server
uv run gbt mem google/gemma-3-4b-it --ctx 8192     # estimate VRAM/RAM via hf-mem
uv run gbt metrics --pillar Math                   # inspect exact per-benchmark gbench metrics
uv run gbt run --preset smoke                      # run a gbench preset
uv run gbt arena --lora ~/loras/a.gguf --scales 0.0 0.5 1.0 --preset smoke
uv run gbt leaderboard --write                     # generate leaderboard.html & results.html
uv run gbt results-web --open                      # open offline Results & Traces web dashboard
uv run gbt db sync                                 # build/sync SQLite gbench_results.db
uv run gbt db explore                              # launch Datasette + datasette-charts
uv run gbt db init-space -o ./hf-gbench-space      # scaffold a ready-to-push Hugging Face Space
uv run gbt export -o ./dataset --format parquet    # export evaluation dataset
```

## License

Apache-2.0. `gbench` is © Google LLC, Apache-2.0.
