# gbench-tui (`gbt`)

A faithful [Textual](https://textual.textualize.io/) terminal UI and CLI for [Google DeepMind's `gbench`](https://github.com/google-deepmind/gbench).

`gbench` is a direct Python dependency of this package. Every benchmark catalog, CLI validation, dry-run, preflight, execution, live progress update, result summary, sample trace, run comparison, and hardware snapshot comes straight from `gbench` itself—`gbench-tui` never alters, re-scores, or invents benchmark results.

## Features

- **100% `gbench`-native execution & results**:
  - Live catalog (pillars, eval suites, Golden Set tasks, campaigns, presets) from `gbench.web.cli_contract.discover_catalog()`.
  - Strict `JobSpec` validation, `--dry-run`, `--preflight`, and CLI argument generation via `gbench.web.cli_contract`.
  - Direct execution via `python -m gbench.cli` with live data-driven progress from `gbench.web.progress.ProgressTracker`.
  - Faithful results, paginated `sample_traces`, and `compare_runs` (including `comparable`, `scaffold_ids`, and `divergences`) via `gbench.web.gcs_sync.GcsSyncManager`.
  - Hardware & calibration snapshot via `gbench.utils.calibrate`.
- **Local Model / Endpoint Auto-Discovery**:
  - Automatically discovers **Ollama** (`11434`), **Docker Model Runner** (`12434/engines/v1`), and **llama-server** (`8080`/`8081`) (plus LM Studio / vLLM) using `gbench.utils.endpoint`.
  - Save discovered or custom OpenAI-compatible endpoints as profiles for `--remote-endpoint`.
- **Evaluation Dataset Export**:
  - Export `gbench` evaluation runs to **JSONL** or **Parquet** (`pyarrow`) in `gbench`, `chatml`, or `sharegpt` schemas with a Hugging Face dataset card (`README.md`), preserving `gbench`'s exact scores, verdicts, and provenance.

## Installation

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/emi-dm/gbench-tui && cd gbench-tui
uv sync                  # installs gbench + textual + gbt / gbtui / gbench-tui
# Optional: include gbench's [evals] extras
uv sync --extra evals
```

## Usage

Launch the Textual TUI:

```bash
uv run gbt
# or point at a specific gbench results directory:
uv run gbt --results-dir ./results
```

CLI subcommands:

```bash
uv run gbt discover [--add] [--json]               # discover Ollama, Docker Model Runner, llama-server
uv run gbt catalog [--pillar Math] [--golden]      # browse gbench's live catalog
uv run gbt runs [--results-dir ./results]          # list gbench runs
uv run gbt compare <run_a> <run_b>                 # compare runs using gbench's compare_runs
uv run gbt export <run_a> -o ./dataset --format parquet --schema gbench
uv run gbt hardware                                # gbench hardware & calibration snapshot
uv run gbt run -- --golden-only --remote-endpoint http://127.0.0.1:11434/v1 --models gemma3:4b
```

## TUI Tabs

| Key | Tab | Purpose |
|---|---|---|
| `1` | **Run** | Configure & validate `JobSpec`, run `--dry-run` / `--preflight` / `gbench`, watch live `ProgressTracker` & logs |
| `2` | **Endpoints** | Auto-discover Ollama / Docker Model Runner / llama-server, verify with `gbench`, manage saved profiles |
| `3` | **Catalog** | Browse `gbench`'s live eval suites & Golden Set tasks and send selections to Run |
| `4` | **Results** | Browse `gbench` runs, verbatim reported metrics, and paginated `sample_traces` |
| `5` | **Compare** | Compare 2+ runs with `gbench`'s `comparable`, `scaffold_ids`, and `divergences` checks |
| `6` | **Export & System** | Export runs as JSONL/Parquet datasets, set `results_dir`, inspect `gbench` hardware snapshot |

## License

Apache-2.0. `gbench` is © Google LLC, Apache-2.0.
