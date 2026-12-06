<div align="center">
  <img src="assets/logo-gbt.png" alt="Benchi — gbench-tui mascot" width="185" />

  <h1>gbench-tui (<code>gbt</code>)</h1>

  <p><strong>Benchmark any Local or Remote LLM with <a href="https://github.com/google-deepmind/gbench">Google DeepMind's <code>gbench</code></a> — built for Local AI, driven by your Coding Agent, watched live in your Terminal.</strong></p>

  <p>
    <a href="https://github.com/google-deepmind/gbench"><img src="https://img.shields.io/badge/powered%20by-Google%20DeepMind%20gbench-4285F4?style=for-the-badge&logo=google&logoColor=white" alt="Powered by Google DeepMind gbench" /></a>
    <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-2EA44F?style=for-the-badge" alt="Apache-2.0 License" /></a>
  </p>
  <p>
    <img src="https://img.shields.io/badge/Local%20AI-Ollama%20%C2%B7%20llama.cpp%20%C2%B7%20LM%20Studio%20%C2%B7%20MLX%20%C2%B7%20vLLM-00C4A7?style=flat-square" alt="Local AI Providers" />
    <img src="https://img.shields.io/badge/Any%20Harness-OpenCode%20%C2%B7%20Claude%20Code%20%C2%B7%20Antigravity%20%C2%B7%20Gemini%20CLI%20%C2%B7%20Codex%20%C2%B7%20Cursor%20%C2%B7%20Pi%20%C2%B7%20Hermes-7C3AED?style=flat-square" alt="Any Agent Harness" />
    <img src="https://img.shields.io/badge/Agent%20Contract-CLI%20v1.0%20%2B%20Optional%20MCP%20(18%20tools)-EC4899?style=flat-square" alt="CLI v1.0 + Optional MCP" />
    <img src="https://img.shields.io/badge/Runtime-macOS%20Docker%20(0.76%20GiB)%20%C2%B7%20Linux%20%C2%B7%20sbx-0EA5E9?style=flat-square&logo=docker&logoColor=white" alt="Linux Docker & sbx Runtime" />
  </p>

  <p>
    <a href="#the-agent-runs-the-mission">Agent Mission Control</a> ·
    <a href="#built-for-local-ai--any-provider">Local AI Providers</a> ·
    <a href="#works-with-any-agent-harness">Any Harness</a> ·
    <a href="#smart-linux-runtime---runtime-auto--sbx">Docker &amp; <code>sbx</code></a> ·
    <a href="#installation">Install</a> ·
    <a href="#tui-workspace--offline-dashboards">TUI</a> ·
    <a href="docs/tutorial.md">5-Min Tutorial</a> ·
    <a href="docs/README.md">Full Docs</a>
  </p>
</div>

---

> **100% Verbatim `gbench` Fidelity:** `gbench` is installed as a direct Python dependency in `pyproject.toml`. Every eval suite, Golden Set task, per-benchmark metric formula, progress tracker, score, trace, comparability check, and shard merge comes **straight from Google DeepMind's `gbench`** — `gbench-tui` never alters, rescales, or fabricates a single score.

---

## The Agent Runs the Mission

<table>
  <tr>
    <td width="220" align="center" valign="middle">
      <img src="assets/mascot/benchi-agent.png" alt="Benchi running agentic benchmark missions" width="195" />
    </td>
    <td valign="middle">
      <h3>You set the objective. Your AI agent runs the entire benchmark loop.</h3>
      <p><strong><code>gbt</code> is designed agent-first.</strong> Instead of babysitting terminal flags, comparing JSON files by hand, or guessing which quantization fits your Mac or GPU, hand the mission to your coding agent — and watch it live in the TUI.</p>
      <ul>
        <li><strong>1. Inspect &amp; size:</strong> Agent runs <code>gbt context --json</code> + <code>gbt mem</code> (<code>hf-mem</code>) to verify hardware, VRAM/RAM fit, endpoints, and tokenizers before spending a single token.</li>
        <li><strong>2. Plan &amp; preflight:</strong> Validates upstream <code>gbench</code> <code>JobSpec</code>, request count, ETA, and approval gates via <code>gbt plan --json</code> &amp; <code>--dry-run</code>.</li>
        <li><strong>3. Execute safely:</strong> Launches <code>gbt run</code> or Contenders <code>gbt arena</code> with <code>--background</code>, <code>--idempotency-key</code>, and <code>--resume</code>.</li>
        <li><strong>4. Diagnose, gate &amp; route:</strong> Pulls failing sample traces (<code>gbt traces --failed</code>), enforces pass/fail regression gates (<code>gbt gate --require-comparable</code>), and emits secret-free model configs (<code>gbt recommend --emit-config</code>).</li>
        <li><strong>5. Human oversight in parallel:</strong> Open <code>gbt</code> in a split pane to watch live progress on <strong>4 · Live run</strong>, approve/deny gated jobs, or inspect shared views (<code>gbt view live --text</code>).</li>
      </ul>
    </td>
  </tr>
</table>

```text
You → Agent: "Benchmark my local lfm3:1.7b-nvfp4 vs gemma4:12b-nvfp4 on Coding & Math,
              inspect failing traces, check regressions, and tell me which one to wire into OpenCode."

Agent → gbt: gbt context --json → gbt mem → gbt plan → gbt arena --background --idempotency-key ...
             → gbt wait → gbt traces --failed → gbt gate --require-comparable
             → gbt recommend --harness opencode --pillar Coding --emit-config --json
```

---

## Built for Local AI — Any Provider

Whether you run **Apple Silicon MLX**, **GGUF quants**, **NVFP4/FP8**, or **remote OpenAI-compatible APIs**, `gbt` talks to **any `/v1` endpoint** and treats local engines as first-class citizens.

<table align="center">
  <tr>
    <td align="center" width="33%">
      <img src="assets/mascot/benchi-ollama.png" alt="Benchi with Ollama & llama.cpp" width="165" /><br />
      <strong>Ollama &amp; <code>llama.cpp</code></strong><br />
      <sub>Auto-discover MLX/GGUF models, binary GGUF header scan, Load/Unload/Pull &amp; managed <code>llama-server</code></sub>
    </td>
    <td align="center" width="33%">
      <img src="assets/mascot/benchi-lmstudio.png" alt="Benchi with LM Studio" width="165" /><br />
      <strong>LM Studio &amp; Local Hubs</strong><br />
      <sub>Instant <code>:1234</code> discovery, live model probing, quant badges &amp; inline tokenizer setup</sub>
    </td>
    <td align="center" width="33%">
      <img src="assets/mascot/benchi-local-ai.png" alt="Benchi running local models on laptop" width="165" /><br />
      <strong>Any OpenAI-Compatible Provider</strong><br />
      <sub>Docker Model Runner, vLLM, SGLang, MLX-LM, OpenRouter, Together, Groq, or any <code>--base-url</code></sub>
    </td>
  </tr>
</table>

| Provider / Engine | Auto-Discover &amp; Lifecycle | Local AI Superpowers in `gbt` |
|---|---|---|
| **Ollama** (`:11434`) | Discover (`D`), Load (`s`), Unload (`u`), Pull (`P`) | Detects **Apple MLX** vs **GGUF**, exact quant tags (`NVFP4`, `Q4_K_M`, `Q8_0`), and auto-suggests cached HF tokenizers |
| **`llama.cpp` / `llama-server`** | Local `.gguf` folder scan (`F` / `gbt import-gguf`) | Reads binary GGUF headers (architecture, params, native ctx, exact quant) and auto-starts/stops `llama-server` per Arena contender |
| **LM Studio** (`:1234`) | Auto-discover (`D`), live `/v1/models` probe | Zero-config probing, chat smoke test (`t`), and `hf-mem` memory fit estimation |
| **Docker Model Runner** (`:12434`) | Discover (`D`), Pull (`P`), Load/Unload | Native support for `ai/*` models with strict tokenizer validation |
| **vLLM / SGLang / MLX-LM** (`:8000`) | Auto-discover (`D`) or ad-hoc `--base-url` | Automatic HF `org/model` tokenizer detection (no `--tokenizer` flag needed when model ID is a HF repo) |
| **Any Remote `/v1` API** | Zero-config ad-hoc `gbt run --base-url ... --model ...` | Secret-free `--api-key-env VAR` (never stores literal keys), `--tokenizer-trust-remote-code`, and gated `HF_TOKEN` checks |

- **Zero-download memory fit (`hf-mem`)**: estimate weights, KV cache, and GPU/Unified Memory fit for any HF repo or local `.gguf` before loading (`gbt mem <target> --ctx 32768 --gpu-memory 24GiB`).
- **Contenders Arena**: race multiple models, quantizations (`Q4_K_M` vs `Q8_0` vs `NVFP4` vs `MLX`), or merged fine-tunes under the exact same `gbench` preset — then inspect the **SVG Radar Chart &amp; Pareto Frontier** (`leaderboard.html`).

---

## Works with Any Agent Harness

Use `gbt` from **whatever coding agent or orchestrator you prefer** — no lock-in, zero wasted context tokens.

| Mode | Supported Harnesses | Why Use It |
|---|---|---|
| **CLI v1.0 + Universal Skill** *(Default — recommended)* | **OpenCode** · **Antigravity** · **Claude Code** · **Gemini CLI** · **Codex** · **Cursor** · **Pi** · **Hermes** | Versioned `--json` contract (`gbt schema`), `--fields`/`--limit`/`--cursor` token economy, **0 schema tokens** in non-benchmark chats, universal `SKILL.md` + `AGENTS.md`. |
| **Native Stdio MCP Server (`gbt mcp`)** *(Opt-in)* | **Claude Desktop** · GUI/IDE hosts without shell · strict tool-allowlist setups | Pure-stdlib JSON-RPC 2.0 server with **18 typed tools** (including `manage_docker`, `plan_job`, `start_run`, `inspect_traces`, `check_gate`, `recommend_model`), **5 live resources**, and **4 playbooks**. |
| **Native Extension Bundles** | **Antigravity** · **Claude Code** · **Gemini CLI** | Export turnkey plugin bundles via `gbt export-plugin -o ./gbt-plugins --target all`. |

```bash
# Install the Agent Skill everywhere (default, zero MCP overhead):
gbt install-skill --target all

# Optional: register native MCP server (for terminal-less clients like Claude Desktop):
gbt install-mcp --target all

# Ask gbt to recommend the best local model for your harness and emit its config snippet:
gbt recommend --harness opencode --pillar Coding --ctx 32768 --emit-config --json
```

---

## Smart Linux Runtime (`--runtime auto`) &amp; `sbx`

<table>
  <tr>
    <td width="220" align="center" valign="middle">
      <img src="assets/mascot/benchi-docker.png" alt="Benchi with Docker whale and security shield" width="195" />
    </td>
    <td valign="middle">
      <h3>Run <code>cruxeval</code>, <code>lcb</code>, <code>nestful</code> &amp; <code>acebench</code> on macOS — with native Apple Silicon inference.</h3>
      <p>Code-execution suites like <code>cruxeval</code>, <code>lcb</code>, <code>codeforces</code>, <code>nestful</code>, and <code>acebench</code> require Linux <code>prctl</code> and <code>bubblewrap</code> isolation. <code>gbt</code> ships a minimal multi-stage Linux image (<code>docker/Dockerfile.gbench</code>, <strong>~0.76&nbsp;GiB</strong>) and defaults to <strong><code>--runtime auto</code></strong>:</p>
      <ul>
        <li><strong>On macOS:</strong> <code>auto</code> runs Linux <code>bwrap</code>/<code>prctl</code> suites inside the ephemeral Linux container (<code>--rm --init</code>, capped at <strong>2&nbsp;GiB RAM</strong> by default so your LLM keeps Unified Memory) and automatically rewrites <code>127.0.0.1</code>/<code>localhost</code> → <code>host.docker.internal</code> so inference stays native on Ollama/MLX/<code>llama.cpp</code>. Docker-native suites (<code>bigcodebench</code>, <code>swe_bench_*</code>) stay on host.</li>
        <li><strong>Inside Docker Sandboxes (<code>sbx</code>) &amp; Linux:</strong> <code>auto</code> detects Linux and runs <code>gbench</code> <strong>natively inside the microVM</strong> with real <code>bwrap</code> + <code>prctl</code> and zero nested Docker!</li>
        <li><strong>Direct Host Persistence:</strong> Bind-mounts <code>&lt;results_dir&gt;/&lt;run_id&gt;</code> → <code>/results</code> and <code>~/.cache/huggingface</code> → <code>/root/.cache/huggingface</code> — zero hidden Docker volumes, zero secret leakage (<code>-e VAR</code> by name only).</li>
      </ul>
    </td>
  </tr>
</table>

```bash
# One-time setup on macOS (builds ~0.76 GiB arm64/amd64 Linux image & verifies prctl + bwrap):
gbt docker build && gbt docker check

# Run cruxeval on macOS against your local Ollama/MLX server (--runtime auto is default!):
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 \
        --tokenizer LiquidAI/LFM3-1.7B --evals cruxeval --eval-limit 20

# Running OpenCode + gbt inside a Docker Sandbox (sbx) with minimal RAM (2 GiB):
sbx create -m 2g --cpus 2 --name opencode-eval opencode .
sbx policy allow network --sandbox opencode-eval localhost:11434
```

---

## Installation

### One-Line Install (Recommended)

Installs [`uv`](https://docs.astral.sh/uv/) if needed, installs `gbt` / `gbench-tui` globally, initializes a clean config (zero blind port scanning), and installs `SKILL.md` for your coding agents:

```bash
curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh
```

Optional flags:
```bash
# Install Skill in all agent directories + official gbench web UI:
curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh -s -- --with-web --agents all
# Also register optional native MCP server (for Claude Desktop / terminal-less clients):
curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh -s -- --with-mcp
```

### Install with `uv tool` or From Source

```bash
# Global tool install (Python 3.11+ & uv):
uv tool install git+https://github.com/emi-dm/gbench-tui
gbt setup && gbt doctor

# Or clone for local development:
git clone https://github.com/emi-dm/gbench-tui && cd gbench-tui
uv sync                      # add `--extra web` for `gbt web` or `--extra evals` for full gbench extras
```

---

## Quick Start

```bash
# Run ad-hoc against any local or remote /v1 endpoint (no config.json needed; omit --tokenizer if --model is a HF org/model)
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 \
        --tokenizer LiquidAI/LFM3-1.7B --preset smoke --eval-limit 5

# Save a reusable endpoint alias and open the interactive TUI Command Center
gbt endpoint add lfm3 --base-url http://127.0.0.1:11434/v1 \
        --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --active
gbt
```

<details>
<summary><strong>More essential CLI commands (Arena, hf-mem, Traces, Gate, SQLite, Export)</strong></summary>

```bash
gbt import-gguf ~/models --recursive --add                # scan local GGUF headers & register endpoints
gbt mem google/gemma-3-4b-it --ctx 8192 --gpu-memory 24GiB # estimate VRAM/RAM via hf-mem (no download)
gbt metrics --pillar Coding                               # exact per-benchmark gbench metric definitions
gbt arena --endpoints a b c --preset smoke --background   # race contenders under an identical preset
gbt traces <run_id> --failed --truncate 1200 --json       # inspect exact failing sample traces
gbt compare <run_a> <run_b> --details --json              # native comparability & sample-level diff
gbt gate --baseline <a_id> --candidate <b_id> --require-comparable --json
gbt leaderboard --write                                   # writes leaderboard.md, .json & .html (Radar/Pareto)
gbt results-web --open                                    # offline interactive results.html explorer
gbt db sync && gbt db query "SELECT base_model, quant, mean_pct FROM v_model_summary" --json
gbt export -o ./dataset --format parquet --schema chatml  # Hugging Face Parquet / JSONL dataset export
gbt docs --open                                           # offline multi-page HTML docs + llms.txt
```

</details>

---

## TUI Workspace &amp; Offline Dashboards

<p align="center">
  <img src="assets/tui-home.png" alt="gbench-tui Home Command Center" width="900" />
</p>

<p align="center">
  <em>Home Command Center (<code>1–9 · g · s · h</code>) · live KPI tiles, Apple Silicon / GPU &amp; RAM telemetry, Leaderboard Podium, Recent Runs, 17 live themes (<code>t</code>/<code>T</code>), and Split-Pane Mission Control.</em>
</p>

| Capability | What You Get |
|---|---|
| **Command Center TUI** | Categorized navigation (`BENCHMARK` / `ANALYZE` / `SYSTEM`), smooth ~30fps animations, quick tokenizer setup (`T` / `e` in Endpoints), inline `--dry-run` / `--preflight`, and live watching of external agent runs. |
| **SQLite Results DB** | Sync verbatim runs + official `gbench` metrics + optional Reference Community DB into `gbench_results.db` (`S` / `gbt db sync`), queryable via `gbt db query`, MCP, `sqlite3`, or DuckDB. |
| **Offline Web Dashboards** | Self-contained **`leaderboard.html`** (Dark/Light glassmorphic UI, interactive **SVG Radar Chart** &amp; **Pareto Frontier**) + **`results.html`** (timeline, trace viewer, Compare A vs B) + **Parquet/JSONL** export. |

---

## Documentation

| Document | Description |
|---|---|
| **[5-Minute Quickstart Tutorial](docs/tutorial.md)** | Step-by-step guide from install to first eval, Arena, Radar/Pareto charts &amp; SQLite DB |
| **[TUI Guide](docs/tui-guide.md)** | Home Command Center, keyboard shortcuts, animations &amp; 17 themes |
| **[Endpoints &amp; `hf-mem`](docs/endpoints-hfmem.md)** | Local server discovery (Ollama, `llama.cpp`, LM Studio, DMR, vLLM), GGUF scanning &amp; memory fit |
| **[Benchmarks, Metrics, Docker &amp; `sbx`](docs/benchmarks-and-metrics.md)** | `gbench` tiers, live metrics, Compare, Shard Merge, `--runtime auto`/Docker bind mounts &amp; `sbx` workflow |
| **[Agentic Workflows, Skill &amp; Optional MCP](docs/agentic-workflows.md)** | CLI Contract v1.0, `SKILL.md` + `AGENTS.md`, optional MCP (`gbt mcp`, 18 tools), traces, gates &amp; `gbt recommend` |
| **[`gbench` ↔ `gbench-tui` Contract](docs/gbench-contract.md)** | Exact upstream `gbench` APIs, verbatim fidelity invariants (`gbtui.json` sidecar) &amp; CLI Contract v1.0 |
| **[SQLite Database &amp; Web Dashboards](docs/database-and-web.md)** | Relational ER schema (`db-schema.png`), SQL recipes, Reference DB, `leaderboard.html` &amp; `results.html` |
| **[Dataset Export &amp; Submissions](docs/export-format.md)** | Hugging Face JSONL / `pyarrow` Parquet export (`gbench`, `chatml`, `sharegpt`) &amp; redacted submissions |
| **[Recipes, Architecture &amp; FAQ](docs/recipes-and-faq.md)** | End-to-end recipes (MLX vs GGUF, fine-tune vs base, Coding evals) &amp; troubleshooting |
| **[CLI Reference](docs/cli-reference.md)** | Complete reference for every `gbt` command, flag &amp; environment path |

---

## Development &amp; Testing

```bash
uv sync --extra dev
uv run --extra dev ruff check --select F,E4,E7,E9 src tests
uv run --extra dev pytest -v -W error::SyntaxWarning
```

## License

Apache-2.0. `gbench` is © Google LLC, Apache-2.0.
