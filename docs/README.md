# gbench-tui Documentation

## Start Here

| Guide | What it covers |
|---|---|
| [Getting Started](getting-started.md) | Prerequisites, installation, `gbt setup` profiles (`llm` / `agents` / `full`), and your first 5 minutes |
| [TUI Guide & Screenshots](tui.md) | Screen-by-screen keyboard reference (`1–0`, `d`, `s`), 17 live-preview themes, and full screenshot gallery |

## Core Workflows

| Guide | What it covers |
|---|---|
| [Endpoints & LoRAs](endpoints-and-loras.md) | Local GGUFs (`llama-server`), auto-discovery, binary GGUF header import, dynamic `--lora` loading, and `harness-hub` downloads |
| [Benchmarks, Sweeps & Leaderboards](benchmarks-and-sweeps.md) | Evaluation tiers, presets, overnight Quant Sweeps, Harbor Adapter × Harness Matrix, diagnostics, Compare A vs B, and Pareto HTML leaderboards |
| [Harnesses & Interactive Play](harnesses-and-play.md) | Harness Lens (`gbt lens`), system prompts, and interactive `gbt play` across Hermes, Pi, OpenCode, Claude Code, OpenHands, and Aider |

## Distillation, Custom Benchmarks & Reference

| Guide | What it covers |
|---|---|
| [Export & Distillation Format](export-format.md) | Datasets exported by `gbt distill` / `gbt export`: files, ChatML / ShareGPT / TRL schemas, Harbor ATIF trajectories, and training caveats |
| [Custom Benchmarks](custom-benchmarks.md) | Define your own benchmark as a `gbench` evaluation plugin, register it, test it, and compare/distill its results |
| [Worked Example: SecCodePLT](seccodeplt/README.md) | End-to-end walkthrough: SecCodePLT secure code generation (17 CWEs), teacher distillation with Gemma 4 26B-A4B, and a LoRA for LFM3-1.7B |
| [CLI Reference](cli-reference.md) | Complete subcommand and flag reference for `gbt` / `gbtui` / `gbench-tui` |
| [Architecture & Isolation](architecture.md) | System diagram, hardened Docker execution, host memory guards, local directories, and `src/gbtui/` module map |
