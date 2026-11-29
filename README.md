<p align="center">
  <b>gbench-tui (<code>gbt</code>)</b><br>
  A zero-dependency terminal UI and CLI for <a href="https://github.com/google-deepmind/gbench">Google DeepMind's gbench</a> and <a href="https://github.com/laude-institute/harbor">Harbor</a> agentic harnesses.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/CLI-gbt%20%7C%20gbtui%20%7C%20gbench--tui-00E5FF" alt="CLI aliases">
  <img src="https://img.shields.io/badge/backend-gbench%20%2B%20Harbor-4F7CFF" alt="backend: gbench + Harbor">
  <img src="https://img.shields.io/badge/sandbox-Docker%20(hardened)-7C5CFF" alt="sandbox: hardened Docker">
  <img src="https://img.shields.io/badge/distill-Unsloth%20%2B%20HF%20TRL-2EE6A6" alt="distillation: Unsloth + HF TRL">
  <img src="https://img.shields.io/badge/host%20deps-none%20(stdlib%20curses)-F472B6" alt="no host dependencies">
  <img src="https://img.shields.io/badge/license-Apache--2.0-34D399" alt="Apache-2.0">
</p>

<p align="center">
  <img src="assets/gbt-demo.gif" alt="gbench-tui (gbt) live demo" width="880">
</p>

`gbench` and `Harbor` run the actual evaluations and scoring (Golden Set, ~90 academic suites, serving speed, containerized coding-agent trials). **`gbt`** wraps them in a fast stdlib `curses` TUI and CLI that manages local `llama-server` + GGUF LoRAs, enforces hardened Docker isolation and RAM guards, dissects and launches coding harnesses, exports LoRA distillation datasets, and builds offline Pareto leaderboards.

---

## Quick Start

**Requirements:** Python 3.10+, Docker (Desktop, OrbStack, Colima, or Linux Engine — no login required), and optionally [`llama.cpp`](https://github.com/ggml-org/llama.cpp) (`brew install llama.cpp`) for local GGUF models.

```bash
git clone https://github.com/emi-dm/gbench-tui && cd gbench-tui
uv tool install --editable .          # installs `gbt`, `gbtui`, and `gbench-tui`

gbt setup --profile llm               # gbench hardened Docker image + catalog
# or: gbt setup --profile agents      # Harbor + Pi / OpenCode / Hermes harnesses
# or: gbt setup --profile full        # everything

gbt                                   # launch the TUI
```

Common first commands:

```bash
gbt discover --add                                   # detect Ollama / LM Studio / llama-server / vLLM
gbt import-gguf ~/models --recursive --add           # import local .gguf models via binary header scan
gbt run --preset smoke                               # run a quick Golden Set + eval check
gbt play <endpoint> --harness hermes                 # interactive chat via Hermes, Pi, OpenCode, Claude Code…
gbt leaderboard                                      # regenerate Markdown, JSON & offline Pareto HTML
```

---

## What It Does

| Area | Highlights | Guide |
|---|---|---|
| **Endpoints & LoRAs** | Auto-discover local servers, parse binary GGUF v2/v3 headers, apply GGUF LoRAs dynamically (`--lora-scaled`), and browse/download from `harness-hub`. | [Endpoints & LoRAs](docs/endpoints-and-loras.md) |
| **Benchmarks & Sweeps** | Golden Set, ~90 eval suites, serving tok/s & TTFT, overnight Quant Sweeps, Harbor Adapter × Harness Matrix (`normal` vs `code_mode`), Failure Taxonomy, and Compare A vs B. | [Benchmarks & Sweeps](docs/benchmarks-and-sweeps.md) |
| **Harnesses & Play** | Side-by-side Harness Lens, full system prompt viewer, and `gbt play` against any endpoint + LoRA (`hermes`, `pi`, `opencode`, `claude-code`, `openhands`, `aider`). | [Harnesses & Play](docs/harnesses-and-play.md) |
| **Distillation & Custom Evals** | Export verified traces & Harbor ATIF trajectories for Unsloth / HF TRL SFT (`gbt distill`), and plug in your own custom `gbench` suites. | [Export Format](docs/export-format.md) · [Custom Benchmarks](docs/custom-benchmarks.md) |
| **TUI & Offline Dashboard** | Ordered `1–0 · d · s` TUI with 17 live-preview themes (`T`) synced to a self-contained offline `leaderboard.html` (Pareto Frontier + Heatmap Matrix). | [TUI Guide & Screenshots](docs/tui.md) |

---

## Documentation

Full documentation lives in [`docs/`](docs/README.md):

- [Getting Started](docs/getting-started.md) — installation, modular setup profiles, and first run
- [Endpoints & LoRAs](docs/endpoints-and-loras.md) — local GGUFs, `llama-server`, dynamic LoRA loading, `harness-hub`
- [Benchmarks, Sweeps & Leaderboards](docs/benchmarks-and-sweeps.md) — tiers, presets, sweeps, Harbor matrices, diagnostics, and LFM3-1.7B example results
- [Harnesses & Interactive Play](docs/harnesses-and-play.md) — `gbt lens` and `gbt play` for all 6 harnesses
- [TUI Guide & Screenshots](docs/tui.md) — keyboard shortcuts, themes, and full screenshot gallery
- [CLI Reference](docs/cli-reference.md) — all subcommands and flags
- [Export & Distillation Format](docs/export-format.md) — ChatML / ShareGPT / TRL datasets and provenance
- [Custom Benchmarks](docs/custom-benchmarks.md) — writing and registering custom `gbench` plugins
- [Worked Example: SecCodePLT](docs/seccodeplt/README.md) — secure code generation → teacher distillation → LFM3-1.7B LoRA
- [Architecture & Isolation](docs/architecture.md) — Docker hardening, memory guards, paths, and module map

---

## Notes & License

- `gbt` reports `gbench` and `Harbor` scores unchanged. Verify third-party dataset licenses before publishing exported or distilled datasets.
- Inspired by [slmbench](https://github.com/emi-dm/slm-bench). Not affiliated with Google DeepMind.
- Licensed under **Apache-2.0**. `gbench` is © Google LLC, Apache-2.0.
