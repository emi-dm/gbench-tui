# gbench-tui (`gbt`)

A faithful terminal UI and CLI for [Google DeepMind's `gbench`](https://github.com/google-deepmind/gbench) with smooth 30fps prism animations, 17 live-preview themes, [`hf-mem`](https://github.com/alvarobartt/hf-mem) memory estimation, local model auto-discovery, LoRA & LoRA Scale Arena support, a verbatim `gbench` Leaderboard with interactive Radar & Scatter/Pareto HTML charts, and JSONL/Parquet dataset export.

`gbench` is a **direct Python dependency** of this package (`pyproject.toml`). Every suite catalog, Golden Set task, execution, progress update, result summary, trace, comparison, shard merge, and hardware snapshot comes straight from `gbench`—`gbench-tui` never alters or invents benchmark scores.

## Features

- **100% `gbench`-native**:
  - Live catalog (pillars, eval suites, Golden Set tasks) from `gbench.web.cli_contract.discover_catalog()`.
  - Direct host execution via `python -m gbench.cli` with `gbench.web.progress.ProgressTracker`, plus quick `--dry-run` & `--preflight` actions inside **2 · Run**.
  - Verbatim scores, per-sample traces, **Compare A vs B** (`comparable`, `scaffold_ids`, `divergences` via `GcsSyncManager`), **1-key Base vs LoRA diff (`b`)**, and **Shard Merge (`M`)** via `gbench.merge.merge_runs()`.
  - Hardware & calibration snapshot (`gbench.utils.calibrate`), safe non-secret `GBENCH_*` env knobs (`e`), and integrated **`gbench web` launcher (`W`)**.
- **Smooth curses TUI & 17 Live-Preview Themes (`t` / `T`)**:
  - Continuous monotonic-clock 30fps aurora prism shimmer, eased intro reveal, damped sub-character progress bars, flicker-free `noutrefresh`/`doupdate` frames, and the full ordered screen workspace (`1–9 · g · s`).
- **`hf-mem` Inference Memory Estimator (`m` / `gbt mem`)**:
  - Estimates weights, KV cache, runtime overhead, attached LoRA footprint, and hardware fit for Hugging Face repo IDs or local `.gguf` files via `hf-mem` without downloading weights.
- **Auto-Discovery, LoRAs & Arena (`3 · Arena`)**:
  - Auto-discover **Ollama** (`:11434`), **Docker Model Runner** (`:12434/engines/v1`), **llama-server** (`:8080`/`:8081`), LM Studio (`:1234`), and vLLM (`:8000`) via `gbench.utils.endpoint`.
  - Attach local LoRA `.gguf` adapters (`--lora` / `--lora-scaled`) to `llama-server` endpoints, pass native `--tags lora:<name>` to `gbench`, and run **Contenders Arena** or **LoRA Scale Arena** (`0.0, 0.5, 0.75, 1.0, 1.25`).
- **Leaderboard + Interactive Offline Web Analytics (`leaderboard.html`) & Dataset Export**:
  - Ranked verbatim `gbench` Leaderboard (filterable by official `gbench` pillars, separating quant & LoRA variants) with Markdown, JSON, and a self-contained offline HTML dashboard featuring an interactive **SVG Radar Chart** (Benchmarks or `gbench` Pillars), an interactive **SVG Scatter / Dot Plot with Pareto Frontier** (`hf-mem` GiB / tok/s / TTFT / bpw vs Score), and a sortable table.
  - Export evaluations to **JSONL** or native **`pyarrow` Parquet** (`gbench`, `chatml`, `sharegpt`) with a Hugging Face dataset card (`README.md`).

## Installation

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/emi-dm/gbench-tui && cd gbench-tui
uv sync                  # installs gbench + hf-mem + gbt / gbtui / gbench-tui
uv sync --extra evals    # optional: install gbench[evals] extras
uv sync --extra web      # optional: enable `gbt web` / W shortcut (gbench official web UI)
```

## Usage

```bash
uv run gbt                                         # launch the TUI
uv run gbt discover --add                          # discover Ollama, Docker Model Runner, llama-server
uv run gbt mem google/gemma-3-4b-it --ctx 8192     # estimate VRAM/RAM via hf-mem
uv run gbt import-gguf ~/models --recursive --add  # import local .gguf models
uv run gbt run --preset smoke                      # run a gbench preset
uv run gbt arena --lora ~/loras/a.gguf --scales 0.0 0.5 1.0 --preset smoke
uv run gbt merge ./results/shard1 ./results/shard2 # merge sharded runs via gbench.merge
uv run gbt leaderboard --write                     # generate leaderboard.md/.json/.html (Radar + Scatter)
uv run gbt export -o ./dataset --format parquet    # export evaluation dataset
uv run gbt web                                     # launch gbench's official web UI
```

## License

Apache-2.0. `gbench` is © Google LLC, Apache-2.0.
