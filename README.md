<p align="center">
  <img src="assets/logo-gbt.png" alt="gbench-tui logo" width="210" />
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
| **Endpoints & Contenders Arena** | Auto-discover **Ollama** (MLX & GGUF), **Docker Model Runner**, **llama-server**, **LM Studio**, and **vLLM**; Load/Unload/Pull from TUI; and **Contenders Arena** to race multiple models or quants under identical `gbench` presets. |
| **`hf-mem` Integration** | Estimate weights, KV cache, runtime overhead, and GPU/RAM fit for Hugging Face repos or local `.gguf` files via [`hf-mem`](https://github.com/alvarobartt/hf-mem) without downloading weights (`1 → m` / `gbt mem`). |
| **SQLite Results DB** | Sync local runs + official `gbench` metrics + optional **Reference Community DB** into standard SQLite (`gbench_results.db`) via `S` / `gbt db sync`. Query with `gbt db query`, MCP `query_results_db`, `sqlite3`, or DuckDB, and export secret-redacted community bundles (`gbt db export-submission`). |
| **Agentic CLI v1.0 & Optional MCP** | Versioned CLI Contract v1.0 (`gbt schema`, `gbt plan --spec`, `--idempotency-key`, `--resume`, `--fields`/`--limit`/`--cursor`), human approval gates & annotations (`gbt policy`/`approve`/`annotate`, `gbt view --text`), pure-stdlib stdio **MCP server** (`gbt mcp`: 17 tools, 5 live resources, 4 playbooks), one-shot **`gbt context`**, **Antigravity / Claude Code / Gemini CLI bundles** (`gbt export-plugin`), **`gbt traces`** & **`gbt gate`**, async `--background` jobs, **Split-Pane Mission Control TUI**, and **`gbt recommend`** (Hardware × `hf-mem` × verbatim `gbench`). |
| **Offline Web Dashboards & Export** | Self-contained **`leaderboard.html`** (glassmorphic Dark/Light UI, interactive **SVG Radar Chart** & **Scatter/Pareto Frontier**) + **`results.html`** (timeline, run inspector, sample traces, A vs B diff) + Hugging Face **JSONL / native `pyarrow` Parquet** dataset export (`9 · Export`). |

---

## Installation & Ways to Launch the TUI

### One-Line Install (Recommended for New Users)

Installs [`uv`](https://docs.astral.sh/uv/) (if needed), installs `gbt` / `gbench-tui` globally, and runs `gbt setup` to initialize a clean config (no blind port scanning) and install `SKILL.md` for detected coding agents (**Antigravity**, **Claude Code**, **Cursor**, **OpenCode**, **Gemini CLI**, **Codex**). MCP (`gbt mcp`) is **opt-in** via `--with-mcp`:

```bash
curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh
```

Optional installer flags:
```bash
# Include official gbench web UI and install the Agent Skill in all standard agent locations:
curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh -s -- --with-web --agents all
# Opt in to the optional native MCP server too (only needed for agents without a terminal):
curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh -s -- --with-mcp
```

### Install Directly with `uv tool` (No `git clone` Needed)

Requires **Python 3.11+** and [`uv`](https://docs.astral.sh/uv/):

```bash
uv tool install git+https://github.com/emi-dm/gbench-tui
gbt setup                    # initializes config & installs SKILL.md (add --with-mcp to also register gbt mcp)
gbt doctor                   # verify PATH, gbench, Docker, tokenizers & Skill health
```

### Install from a Local Clone (Development)

```bash
git clone https://github.com/emi-dm/gbench-tui
cd gbench-tui
uv sync                      # installs gbench + hf-mem + gbt / gbench-tui
```

Optional extras:

```bash
uv sync --extra evals        # gbench[evals] extras
uv sync --extra web          # enables `gbt web` / W shortcut (official gbench web UI)
```

### Install Globally from a Local Clone

```bash
uv tool install --force .    # global `gbt` & `gbench-tui` commands
```

### Every Way to Open the TUI

All of these launch the exact same interactive curses TUI (or run any CLI subcommand when arguments are passed):

| Command | When to Use |
|---|---|
| `gbt` | Shortest global command (after `uv tool install .` or activating `.venv`) |
| `gbench-tui` | Full package name alias |
| `uv run gbt` / `uv run gbench-tui` | Directly from the cloned repo without activating `.venv` |
| `python -m gbtui` | Direct Python module invocation (`uv run python -m gbtui`) |

---

## Agent Companion: CLI + Skill (Default) & Optional MCP

`gbt` supports **two** agent integration modes — pick the one that matches your client:

| Mode | Best For | Key Use Cases |
|---|---|---|
| **CLI v1.0 + Skill (`SKILL.md` / `AGENTS.md`)** *(Default)* | Terminal-capable coding agents (**OpenCode**, **Antigravity**, **Claude Code**, **Gemini CLI**, **Codex**, **Cursor**, **Pi**, **Hermes**) | Autonomous local eval → diagnose → gate loops; CI/CD regression pipelines (`gbt gate`); low-context local models (`--fields`/`--limit`, **0 schema tokens** in non-benchmark chats); Split-Pane Mission Control. |
| **Native Stdio MCP Server (`gbt mcp`)** *(Opt-in)* | **Terminal-less clients** (e.g. **Claude Desktop**, GUI/IDE hosts without shell) or strict tool-allowlist environments | Running `hf-mem`, querying `gbench_results.db` / `gbt://leaderboard`, or launching benchmarks from desktop chat apps with no terminal; read-only or allowlisted typed tools in locked-down orgs; MCP-native orchestrators. |

- **Inside the TUI**: open **`g · gbench & DB`** → press **`K`** (Agent Skill) or **`M`** (Optional MCP & Plugins), or manage them in **`s · Settings`**.
- **Via CLI**:
  ```bash
  # Default (recommended for coding agents with a terminal):
  gbt install-skill --target all            # SKILL.md -> ~/.agents, ~/.gemini/config, ~/.claude, ~/.cursor, ~/.opencode, project

  # Optional (for Claude Desktop / clients without a terminal, or typed MCP tools):
  gbt install-mcp --target all              # registers `gbt mcp` (auto-pinned venv binary) without clobbering other servers
  gbt export-plugin -o ./gbt-plugins        # exports Antigravity, Claude Code & Gemini CLI extension bundles

  # Useful agent helpers:
  gbt endpoint set <ep> --tokenizer <hf_id> # set --tokenizer required by gbench for Ollama/remote endpoints
  gbt recommend --harness opencode --pillar Coding --emit-config
  ```

See **[Agentic Workflows, CLI + Skill & Optional MCP →](docs/agentic-workflows.md)** and **[`gbench` ↔ `gbench-tui` Contract →](docs/gbench-contract.md)** for full details.

---

## Quick Start

```bash
# 1. Run ad-hoc against any OpenAI-compatible endpoint (no config needed)
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --preset smoke --eval-limit 5

# Or save a reusable endpoint alias and launch the interactive TUI
gbt endpoint add lfm3 --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --active
gbt
```

Or drive everything directly from the CLI:

```bash
uv run gbt import-gguf ~/models --recursive --add         # import local GGUFs via header scan
uv run gbt mem google/gemma-3-4b-it --ctx 8192            # estimate VRAM/RAM via hf-mem
uv run gbt metrics --pillar Math                          # inspect exact per-benchmark gbench metrics
uv run gbt run --preset smoke                             # run a gbench preset
uv run gbt arena --endpoints a b c --preset smoke         # compare contenders under one preset
uv run gbt docs --open                                    # open offline multi-page docs site in browser
uv run gbt install-skill                                  # install Agent Skill (SKILL.md) for AI agents
uv run gbt leaderboard --write                            # write leaderboard.md, .json & .html (Radar/Pareto)
uv run gbt results-web --open                             # write & open offline results.html explorer
uv run gbt db sync                                        # build SQLite gbench_results.db
uv run gbt db query "SELECT base_model, mean_pct FROM v_model_summary" --json
uv run gbt export -o ./dataset --format parquet           # export Hugging Face dataset (Parquet/JSONL)
```

---

## TUI Workspace Map

```text
  BENCHMARK                         ANALYZE                           SYSTEM
  [1] ◎ Endpoints                   [5] ≡ Results                     [g] ◇ gbench & DB
  [2] ▸ Run                         [6] ★ Leaderboard                 [s] ✦ Settings
  [3] ⊞ Arena                       [7] ❖ Suites                      [h] ▤ Docs (web)
  [4] ◉ Live run                    [8] ∑ Metrics                     S SQLite · W web
                                    [9] ↓ Export                      t/T 17 themes · ? help · q quit
```

---

## Documentation

| Document | Description |
|---|---|
| **[Quickstart Tutorial](docs/tutorial.md)** | Step-by-step beginner guide from install to first eval, Arena, Radar/Pareto charts & SQLite DB |
| **[TUI Guide](docs/tui-guide.md)** | Redesigned Home Command Center, every screen's keyboard shortcuts, animations & 17 themes |
| **[Endpoints & `hf-mem`](docs/endpoints-hfmem.md)** | Server auto-discovery, GGUF header scanning, Arena & memory estimation |
| **[Benchmarks, Metrics & Comparison](docs/benchmarks-and-metrics.md)** | `gbench` tiers, dry-run/preflight, live per-benchmark metrics, Compare, Shard Merge & `GBENCH_*` knobs |
| **[SQLite Database & Web Dashboards](docs/database-and-web.md)** | **Relational ER schema diagram (`db-schema.png`)**, full column/PK/FK reference, **SQL analytical recipes**, Reference DB, `leaderboard.html` & `results.html` |
| **[`gbench` ↔ `gbench-tui` Contract](docs/gbench-contract.md)** | Exact upstream `gbench` Python APIs, artifact & fidelity boundary (`gbtui.json` sidecar), `JobSpec` planning, and Agent CLI Contract v1.0 |
| **[Agentic Workflows, MCP & Mission Control](docs/agentic-workflows.md)** | CLI Contract v1.0, `SKILL.md` + universal `AGENTS.md`, optional MCP server (`gbt mcp`), plugin/extension bundles, `gbt traces`, `gbt gate`, approval gates, Split-Pane Mission Control TUI & `gbt recommend` |
| **[Recipes, Architecture & FAQ](docs/recipes-and-faq.md)** | End-to-end workflows (MLX vs GGUF, fine-tune vs base, Coding evals, Agent Skill), architecture diagram & troubleshooting |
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
