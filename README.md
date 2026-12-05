<p align="center">
  <img src="assets/logo-tui.png" alt="gbench-tui logo" width="480" />
</p>

# gbench-tui (`gbt`)

**A faithful terminal UI, CLI, SQLite database & offline web dashboard suite for [Google DeepMind's `gbench`](https://github.com/google-deepmind/gbench).**

> **New to `gbt`?** Start with the **[5-Minute Quickstart Tutorial →](docs/tutorial.md)** or browse the **[Full Documentation →](docs/README.md)**.

`gbench` is installed as a **direct Python dependency** in `pyproject.toml`. Every eval suite, Golden Set task, per-benchmark metric formula, progress update, score, trace, comparability check, shard merge, and hardware snapshot comes straight from `gbench` — `gbench-tui` never alters or invents benchmark scores.

---

## Highlights

| Area | Capabilities |
|---|---|
| **Redesigned Curses TUI** | Categorized **Command Center** (`BENCHMARK` / `ANALYZE` / `SYSTEM`), live KPI telemetry tiles, Leaderboard Podium spotlight, Contextual Action Inspector, smooth ~30fps monotonic-clock animations, and **17 live-preview themes** (`t` / `T`). |
| **100% Native `gbench`** | Live catalog (`discover_catalog()`), live **Per-Benchmark Metrics** (`8 · Metrics`), direct `python -m gbench.cli` execution with `ProgressTracker`, inline `--dry-run` & `--preflight`, native **Compare A vs B**, **Shard Merge** (`gbench.merge`), safe `GBENCH_*` env knobs, and `gbench web` launcher (`W`). |
| **Endpoints, LoRAs, Arena & Harness Lens** | Auto-discover **Ollama** (MLX & GGUF), **Docker Model Runner**, **llama-server**, **LM Studio**, and **vLLM**; Load/Unload/Pull from TUI; `--lora` / `--lora-scaled`; **Contenders & LoRA Scale Arena**; and [**Harness Lens**](https://huggingface.co/spaces/harness-hub/harness-lens) side-by-side harness comparison & pre-run compatibility checks (`L` / `gbt harness-lens`). |
| **`hf-mem` Integration** | Estimate weights, KV cache, runtime overhead, attached LoRA size, and GPU/RAM fit for Hugging Face repos or local `.gguf` files via [`hf-mem`](https://github.com/alvarobartt/hf-mem) without downloading weights (`1 → m` / `gbt mem`). |
| **SQLite, Datasette & HF Space** | Sync local runs + official `gbench` metrics + optional **Reference Community DB** into `gbench_results.db` (`S` / `gbt db sync`). Explore with **Datasette + [`datasette-charts`](https://charts.datasette.io/)**, serverless **Datasette Lite**, or scaffold a ready-to-push **Hugging Face Docker Space** (`H` / `gbt db init-space`). |
| **Agentic & Native MCP** | Pure-stdlib stdio **MCP server** (`gbt mcp`: 17 tools, 5 live resources, 4 playbooks), one-shot **`gbt context`** (engines, Docker, readiness & presets), one-command **`gbt install-mcp`** (auto-pinned venv binary) & **Antigravity / Claude Code plugin bundles** (`gbt export-plugin`), **`gbt endpoint set --tokenizer`**, **`gbt traces`** & **`gbt gate`**, async `--background` jobs + `--events-jsonl`, **Split-Pane Mission Control TUI**, and **`gbt recommend`** (Hardware × `hf-mem` × `gbench` × Harness Lens). |
| **Offline Web Dashboards & Export** | Self-contained **`leaderboard.html`** (glassmorphic Dark/Light UI, interactive **SVG Radar Chart** & **Scatter/Pareto Frontier**) + **`results.html`** (timeline, run inspector, sample traces, A vs B diff) + Hugging Face **JSONL / native `pyarrow` Parquet** dataset export (`9 · Export`). |

---

## Installation & Ways to Launch the TUI

### One-Line Install (Recommended for New Users)

Installs [`uv`](https://docs.astral.sh/uv/) (if needed), installs `gbt` / `gbtui` / `gbench-tui` globally, auto-discovers your local inference engines, and wires up `SKILL.md` + native MCP (`gbt mcp`) for detected coding agents (**Antigravity**, **Claude Code**, **Cursor**, **OpenCode**):

```bash
curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh
```

Optional installer flags:
```bash
# Include Datasette + datasette-charts, or register MCP across all standard agent locations:
curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh -s -- --with-datasette --agents all
```

### Install Directly with `uv tool` (No `git clone` Needed)

Requires **Python 3.11+** and [`uv`](https://docs.astral.sh/uv/):

```bash
uv tool install git+https://github.com/emi-dm/gbench-tui
gbt setup                    # discovers engines, installs SKILL.md & registers gbt mcp
gbt doctor                   # verify PATH, gbench, Docker, tokenizers & MCP health
```

### Install from a Local Clone (Development)

```bash
git clone https://github.com/emi-dm/gbench-tui
cd gbench-tui
uv sync                      # installs gbench + hf-mem + gbt / gbtui / gbench-tui
```

Optional extras:

```bash
uv sync --extra evals        # gbench[evals] extras
uv sync --extra web          # enables `gbt web` / W shortcut (official gbench web UI)
uv sync --extra datasette    # enables `gbt db explore` (Datasette + datasette-charts)
```

### Install Globally from a Local Clone

```bash
uv tool install --force .                                # global `gbt`, `gbtui`, `gbench-tui` commands
uv tool install --force --with "datasette,datasette-charts" .   # global + Datasette support
```

### Every Way to Open the TUI

All of these launch the exact same interactive curses TUI (or run any CLI subcommand when arguments are passed):

| Command | When to Use |
|---|---|
| `gbt` | Shortest global command (after `uv tool install .` or activating `.venv`) |
| `gbtui` | Explicit TUI alias |
| `gbench-tui` | Full package name alias |
| `uv run gbt` / `uv run gbtui` / `uv run gbench-tui` | Directly from the cloned repo without activating `.venv` |
| `python -m gbtui` | Direct Python module invocation (`uv run python -m gbtui`) |

---

## Agent Companion: Skill, Native MCP Server & Plugins

Connect **`gbt`** natively to **Antigravity (`agy`)**, **Claude Code**, **Cursor**, **OpenCode**, **Codex**, **Pi**, and **Hermes**:

- **Inside the TUI**: open **`g · gbench & DB`** → press **`K`** (Agent Skill) or **`M`** (MCP & Plugins), or manage them in **`s · Settings`**.
- **Via CLI**:
  ```bash
  gbt install-skill --target all            # SKILL.md -> ~/.agents, ~/.gemini/config, ~/.claude, ~/.cursor, project
  gbt install-mcp --target all              # registers `gbt mcp` (auto-pinned venv) in agy, Claude Code, Cursor, OpenCode & .mcp.json
  gbt export-plugin -o ./gbt-plugins        # exports Antigravity (plugin.json) & Claude Code (.claude-plugin) bundles
  gbt endpoint set <ep> --tokenizer <hf_id> # set --tokenizer required by gbench for Ollama/remote endpoints
  gbt recommend --harness claude-code --pillar Coding --emit-config
  ```

See **[Agentic Workflows, MCP & Mission Control →](docs/agentic-workflows.md)** for full details.

---

## Quick Start

```bash
# 1. Discover running Ollama / Docker Model Runner / llama-server / LM Studio / vLLM
uv run gbt discover --add

# 2. Launch the redesigned interactive TUI
uv run gbt
```

Or drive everything directly from the CLI:

```bash
uv run gbt import-gguf ~/models --recursive --add         # import local GGUFs via header scan
uv run gbt mem google/gemma-3-4b-it --ctx 8192            # estimate VRAM/RAM via hf-mem
uv run gbt metrics --pillar Math                          # inspect exact per-benchmark gbench metrics
uv run gbt run --preset smoke                             # run a gbench preset
uv run gbt arena --lora ~/loras/a.gguf --scales 0.0 0.5 1.0 --preset smoke
uv run gbt docs --open                                    # open offline multi-page docs site in browser
uv run gbt install-skill                                  # install Agent Skill (SKILL.md) for AI agents
uv run gbt leaderboard --write                            # write leaderboard.md, .json & .html (Radar/Pareto)
uv run gbt results-web --open                             # write & open offline results.html explorer
uv run gbt db sync                                        # build SQLite gbench_results.db
uv run gbt db explore                                     # launch Datasette + datasette-charts
uv run gbt db init-space -o ./hf-gbench-space             # scaffold a Hugging Face Docker Space
uv run gbt export -o ./dataset --format parquet           # export Hugging Face dataset (Parquet/JSONL)
```

---

## TUI Workspace Map

```text
  BENCHMARK                         ANALYZE                           SYSTEM
  [1] ◎ Endpoints                   [5] ≡ Results                     [g] ◇ gbench & DB
  [2] ▸ Run                         [6] ★ Leaderboard                 [s] ✦ Settings
  [3] ⊞ Arena                       [7] ❖ Suites                      [h] ▤ Docs (web)
  [4] ◉ Live run                    [8] ∑ Metrics
                                    [l] ◫ Harness Lens                S SQLite · W web
                                    [9] ↓ Export                      t/T 17 themes · ? help · q quit
```

---

## Documentation

| Document | Description |
|---|---|
| **[Quickstart Tutorial](docs/tutorial.md)** | Step-by-step beginner guide from install to first eval, LoRA Arena, Radar/Pareto charts & Datasette |
| **[TUI Guide](docs/tui-guide.md)** | Redesigned Home Command Center, every screen's keyboard shortcuts, animations & 17 themes |
| **[Endpoints, LoRAs & `hf-mem`](docs/endpoints-loras-hfmem.md)** | Server auto-discovery, GGUF header scanning, `--lora-scaled`, Arena & memory estimation |
| **[Benchmarks, Metrics & Comparison](docs/benchmarks-and-metrics.md)** | `gbench` tiers, dry-run/preflight, live per-benchmark metrics, Compare, Shard Merge & `GBENCH_*` knobs |
| **[Database, Datasette & Web Dashboards](docs/database-and-web.md)** | **Relational ER schema diagram (`db-schema.png`)**, full column/PK/FK reference, **9 Datasette + `datasette-charts` SQL recipes**, Reference DB, Datasette Lite, HF Spaces, `leaderboard.html` & `results.html` |
| **[Agentic Workflows, MCP & Mission Control](docs/agentic-workflows.md)** | Native MCP server (`gbt mcp`), plugin bundles, `gbt traces`, `gbt gate`, async jobs, Split-Pane Mission Control TUI & `gbt recommend` |
| **[Recipes, Architecture & FAQ](docs/recipes-and-faq.md)** | End-to-end workflows (MLX vs GGUF, LoRA Scale Arena, Coding evals, Agent Skill), architecture diagram & troubleshooting |
| **[Dataset Export & Submissions](docs/export-format.md)** | Hugging Face JSONL / `pyarrow` Parquet export (`gbench`, `chatml`, `sharegpt`) & redacted submissions |
| **[CLI Reference](docs/cli-reference.md)** | Complete reference for all `gbt` commands, options & environment paths |

---

## Development & Testing

```bash
uv sync --extra dev
uv run --extra dev ruff check --select F,E4,E7,E9 src tests
uv run --extra dev pytest -v -W error::SyntaxWarning
```

## License

Apache-2.0. `gbench` is © Google LLC, Apache-2.0.
