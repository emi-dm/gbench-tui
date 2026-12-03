# `gbench-tui` (`gbt`) Documentation

Welcome to the official documentation for **`gbench-tui`** — a faithful terminal UI, CLI, SQLite database, and offline web dashboard suite backed directly by [Google DeepMind's `gbench`](https://github.com/google-deepmind/gbench).

## Start Here

- **[Quickstart Tutorial (`tutorial.md`)](tutorial.md)** — Go from zero to running your first `gbench` eval, checking `hf-mem`, testing LoRAs in Arena, opening Radar/Pareto charts, and spinning up Datasette in ~5 minutes.

## Guides

| Guide | What You'll Learn |
|---|---|
| **[TUI Guide](tui-guide.md)** | Redesigned Home Command Center, all 11 screens (`1–9 · g · s`), complete keyboard shortcut reference, smooth 30fps animations, and 17 live-preview themes |
| **[Endpoints, LoRAs & `hf-mem`](endpoints-loras-hfmem.md)** | Auto-discovering Ollama / Docker Model Runner / llama-server / LM Studio / vLLM, GGUF binary header scanning, `--lora` / `--lora-scaled`, Contenders & LoRA Scale Arena, and `hf-mem` memory estimation |
| **[Benchmarks, Metrics & Comparison](benchmarks-and-metrics.md)** | `gbench` tiers & presets, `--dry-run` & `--preflight`, exact live per-benchmark metrics (`8 · Metrics`), Compare A vs B, 1-key Base vs LoRA diff, Shard Merge (`gbench.merge`), and safe `GBENCH_*` environment knobs |
| **[Database, Datasette & Web Dashboards](database-and-web.md)** | SQLite `gbench_results.db` schema & views, Reference Community DB merging, Datasette + `datasette-charts` (`charts.datasette.io`), serverless Datasette Lite, Hugging Face Docker Space deployment, and offline `leaderboard.html` & `results.html` |
| **[Dataset Export & Submissions](export-format.md)** | Hugging Face dataset export (`gbench`, `chatml`, `sharegpt` in JSONL and native `pyarrow` Parquet) and redacted community submission bundles |
| **[CLI Reference](cli-reference.md)** | Exhaustive reference for every `gbt` subcommand, flag, and raw `gbench` pass-through |

## Core Principle: 100% Verbatim `gbench`

`gbench` is installed as a direct Python dependency in `pyproject.toml`. `gbench-tui` never invents synthetic scores, never alters `gbench` outputs, and never wraps `gbench` inside a custom runner:

- Catalogs & Golden Set definitions come from `gbench.web.cli_contract.discover_catalog()`.
- Per-benchmark metric formulas are extracted directly from installed `gbench` suite sources.
- Runs execute `python -m gbench.cli` directly with `gbench.web.progress.ProgressTracker`.
- Comparability (`comparable`, `scaffold_ids`, `divergences`) uses `gbench.web.gcs_sync.GcsSyncManager.compare_runs()`.
- Shard merging calls `gbench.merge.merge_runs()`.
- Hardware snapshots come from `gbench.web.cli_contract.hardware_snapshot()`.
