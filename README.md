# gbench-tui (`gbt`)

A faithful terminal UI and CLI for [Google DeepMind's `gbench`](https://github.com/google-deepmind/gbench) with smooth 30fps prism animations, 17 live-preview themes, local model auto-discovery, LoRA support, a verbatim `gbench` Leaderboard, and JSONL/Parquet dataset export.

`gbench` is a **direct Python dependency** of this package (`pyproject.toml`). Every suite catalog, Golden Set task, execution, progress update, result summary, trace, comparison, and hardware snapshot comes straight from `gbench`—`gbench-tui` never alters or invents benchmark scores.

## Features

- **100% `gbench`-native**:
  - Live catalog (pillars, eval suites, Golden Set tasks) from `gbench.web.cli_contract.discover_catalog()`.
  - Direct host execution via `python -m gbench.cli` with `gbench.web.progress.ProgressTracker`.
  - Verbatim scores, per-sample traces, and `compare_runs` (`comparable`, `scaffold_ids`, `divergences`) via `gbench.web.gcs_sync.GcsSyncManager`.
  - Hardware & calibration snapshot via `gbench.utils.calibrate`.
- **Smooth curses TUI & 17 Live-Preview Themes (`t` / `T`)**:
  - Continuous monotonic-clock 30fps aurora prism shimmer, eased intro reveal, damped sub-character progress bars, flicker-free `noutrefresh`/`doupdate` frames, and the full ordered screen workspace (`1–9 · g · s`).
- **Auto-Discovery & LoRAs**:
  - Auto-discover **Ollama** (`:11434`), **Docker Model Runner** (`:12434/engines/v1`), **llama-server** (`:8080`/`:8081`), LM Studio (`:1234`), and vLLM (`:8000`) via `gbench.utils.endpoint`.
  - Attach local LoRA `.gguf` adapters (`--lora` / `--lora-scaled`) to `llama-server` endpoints, pass native `--tags lora:<name>` to `gbench`, and compare them head-to-head in **Arena**.
- **Leaderboard & Dataset Export**:
  - Ranked verbatim `gbench` Leaderboard (filterable by official `gbench` pillars, separating quant & LoRA variants) with Markdown, JSON, and offline interactive HTML export.
  - Export evaluations to **JSONL** or native **`pyarrow` Parquet** (`gbench`, `chatml`, `sharegpt`) with a Hugging Face dataset card (`README.md`).

## Installation

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/emi-dm/gbench-tui && cd gbench-tui
uv sync                  # installs gbench + gbt / gbtui / gbench-tui
uv sync --extra evals    # optional: install gbench[evals] extras
```

## Usage

```bash
uv run gbt                                         # launch the TUI
uv run gbt discover --add                          # discover Ollama, Docker Model Runner, llama-server
uv run gbt import-gguf ~/models --recursive --add  # import local .gguf models
uv run gbt run --preset smoke                      # run a gbench preset
uv run gbt run --tier evals --evals gsm8k --lora ~/loras/my-lora.gguf
uv run gbt leaderboard --write                     # generate leaderboard.md/.json/.html
uv run gbt export -o ./dataset --format parquet    # export evaluation dataset
```

## License

Apache-2.0. `gbench` is © Google LLC, Apache-2.0.
