# Getting Started

`gbench-tui` (invoked as `gbt`, `gbtui`, or `gbench-tui`) is a zero-dependency terminal UI and CLI wrapper for [Google DeepMind's gbench](https://github.com/google-deepmind/gbench) and [Harbor](https://github.com/laude-institute/harbor).

`gbench` and `Harbor` perform all evaluations and scoring; `gbt` manages local `llama-server` + GGUF LoRAs, hardened Docker execution, diagnostics, interactive agent playgrounds, distillation exports, and leaderboards.

---

## Prerequisites

| Requirement | Needed for | Notes |
|---|---|---|
| **Python 3.10+** | Host TUI / CLI | Pure stdlib + `curses`; no third-party Python packages on the host. |
| **Docker** | `gbench` evals & Harbor trials | Docker Desktop, OrbStack, Colima, or Linux Docker Engine (no Docker login required). |
| **[llama.cpp](https://github.com/ggml-org/llama.cpp)** (`llama-server`) | Local `.gguf` models & LoRAs | Optional if you only evaluate external servers (Ollama, LM Studio, vLLM, remote APIs). On macOS: `brew install llama.cpp`. |

---

## Installation

```bash
git clone https://github.com/emi-dm/gbench-tui
cd gbench-tui
uv tool install --editable .
```

This installs three identical entrypoints: **`gbt`** (recommended), `gbtui`, and `gbench-tui`.

---

## Modular Setup (`gbt setup`)

Choose only the components you need:

```bash
# 1. LLM benchmarks only: builds the hardened gbench Docker image + suite catalog
gbt setup --profile llm

# 2. Agentic benchmarks: installs Harbor + coding harness CLIs (Pi, OpenCode, Hermes)
gbt setup --profile agents

# 3. Everything (gbench Docker image + Harbor + harnesses)
gbt setup --profile full

# Check what is installed vs missing at any time
gbt setup --check
```

You can also pass `--harnesses pi opencode hermes aider claude-code` to choose specific harness CLIs during setup, or run setup interactively inside the TUI from **`d` → Sandbox → `i`**.

---

## Your First 5 Minutes

1. **Add or discover an endpoint**
   ```bash
   gbt discover --add                      # Ollama (:11434), LM Studio (:1234), llama-server (:8080), vLLM (:8000)
   gbt import-gguf ~/models --recursive --add   # import local .gguf files via binary header scan
   gbt endpoints                           # list configured endpoints and probe health
   ```
2. **Run a quick smoke benchmark**
   ```bash
   gbt run --preset smoke
   ```
3. **Inspect results & open the TUI**
   ```bash
   gbt results
   gbt leaderboard
   gbt                                     # interactive TUI
   ```
4. **Chat interactively with a model through a coding harness**
   ```bash
   gbt play <endpoint> --harness hermes    # or pi | opencode | claude-code | aider | openhands
   ```

---

## Next Steps

- [Endpoints & LoRAs](endpoints-and-loras.md) — local GGUFs, `llama-server`, and `harness-hub` LoRAs
- [Benchmarks, Sweeps & Leaderboards](benchmarks-and-sweeps.md) — presets, Harbor matrices, diagnostics, and Pareto HTML
- [Harnesses & Interactive Play](harnesses-and-play.md) — Harness Lens, system prompts, and `gbt play`
- [TUI Guide & Screenshots](tui.md) — screen-by-screen keyboard reference
