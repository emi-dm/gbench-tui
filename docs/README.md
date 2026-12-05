<p align="center">
  <img src="../assets/logo-tui.png" alt="gbench-tui logo" width="440" />
</p>

# `gbench-tui` (`gbt`) Documentation

Welcome to the official documentation for **`gbench-tui`** — a faithful terminal UI, CLI, SQLite database, and offline web dashboard suite backed directly by [Google DeepMind's `gbench`](https://github.com/google-deepmind/gbench).

## Start Here

- **[Quickstart Tutorial (`tutorial.md`)](tutorial.md)** — Go from zero to running your first `gbench` eval, checking `hf-mem`, testing LoRAs in Arena, opening Radar/Pareto charts, and spinning up Datasette in ~5 minutes.

## Guides

| Guide | What You'll Learn |
|---|---|
| **[TUI Guide](tui-guide.md)** | Redesigned Home Command Center, all 12 menu items (`1–9 · g · s · h`), complete keyboard shortcut reference, smooth 30fps animations, and 17 live-preview themes |
| **[Endpoints, LoRAs & `hf-mem`](endpoints-loras-hfmem.md)** | Auto-discovering Ollama (MLX & GGUF) / Docker Model Runner / llama-server / LM Studio / vLLM, Load/Unload/Pull lifecycle, GGUF binary header scanning, `--lora` / `--lora-scaled`, Contenders & LoRA Scale Arena, and interactive `hf-mem` |
| **[Benchmarks, Metrics & Comparison](benchmarks-and-metrics.md)** | `gbench` tiers (`evals` default, `golden`, `perf`, `quality`, `preflight`) & presets, `--dry-run` & `--preflight`, exact live per-benchmark metrics (`8 · Metrics`), Compare A vs B, 1-key Base vs LoRA diff, Shard Merge (`gbench.merge`), and safe `GBENCH_*` env knobs |
| **[Database, Datasette & Web Dashboards](database-and-web.md)** | SQLite `gbench_results.db` schema & views, **9 Datasette + `datasette-charts` SQL & derived-column chart recipes**, Reference Community DB, Datasette Lite, Hugging Face Docker Space deployment, and offline `leaderboard.html` & `results.html` |
| **[Agentic Workflows, MCP & Mission Control](agentic-workflows.md)** | Native stdio MCP server (`gbt mcp`), `install-mcp`, Antigravity/Claude Code plugin bundles, `gbt traces`, `gbt gate`, async `--background` jobs, Split-Pane Mission Control TUI, and `gbt recommend` |
| **[Recipes, Architecture & FAQ](recipes-and-faq.md)** | End-to-end workflows (Ollama MLX vs GGUF, LoRA Scale Arena, Coding evals, Agent Skill), system architecture diagram, and troubleshooting FAQ |
| **[Dataset Export & Submissions](export-format.md)** | Hugging Face dataset export (`gbench`, `chatml`, `sharegpt` in JSONL and native `pyarrow` Parquet) and redacted community submission bundles |
| **[CLI Reference](cli-reference.md)** | Exhaustive reference for every `gbt` / `gbtui` / `gbench-tui` / `python -m gbtui` subcommand and option |

## Core Principle: 100% Verbatim `gbench`

`gbench` is installed as a direct Python dependency in `pyproject.toml`. `gbench-tui` never invents synthetic scores, never alters `gbench` outputs, and never wraps `gbench` inside a custom runner:

- Catalogs & Golden Set definitions come from `gbench.web.cli_contract.discover_catalog()`.
- Per-benchmark metric formulas are extracted directly from installed `gbench` suite sources.
- Runs execute `python -m gbench.cli` directly with `gbench.web.progress.ProgressTracker`.
- Comparability (`comparable`, `scaffold_ids`, `divergences`) uses `gbench.web.gcs_sync.GcsSyncManager.compare_runs()`.
- Shard merging calls `gbench.merge.merge_runs()`.
- Hardware snapshots come from `gbench.web.cli_contract.hardware_snapshot()` (supplemented with Apple Silicon Metal GPU detection on macOS).
