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
    <img src="https://img.shields.io/badge/Agent%20Contract-CLI%20v1.0%20%2B%20Optional%20MCP%20(16%20tools)-EC4899?style=flat-square" alt="CLI v1.0 + Optional MCP" />
    <img src="https://img.shields.io/badge/Runtime-Docker%20Sandboxes%20(sbx)%20%C2%B7%20Linux%20%C2%B7%20macOS%20%C2%B7%20Windows-0EA5E9?style=flat-square&logo=docker&logoColor=white" alt="Cross-Platform Docker Sandboxes & Linux Runtime" />
  </p>

  <p>
    <a href="#installation">Installation</a> ·
    <a href="#quick-start">Quick Start</a> ·
    <a href="#the-agent-runs-the-mission">Agentic Loop</a> ·
    <a href="#why-gbench-tui-is-agent-friendly">Why Agent-Friendly</a> ·
    <a href="#built-for-local-ai--any-provider">Local AI Providers</a> ·
    <a href="#docker-sandboxes-sbx--isolated-linux-runtime">Docker Sandboxes (<code>sbx</code>)</a> ·
    <a href="#tui-workspace--offline-dashboards">TUI</a> ·
    <a href="docs/tutorial.md">5-Min Tutorial</a> ·
    <a href="docs/README.md">Full Docs</a>
  </p>
</div>

---

> **100% Verbatim `gbench` Fidelity:** `gbench` is installed as a direct Python dependency in `pyproject.toml`. Every eval suite, Golden Set task, per-benchmark metric formula, progress tracker, score, trace, comparability check, and shard merge comes **straight from Google DeepMind's `gbench`** — `gbench-tui` never alters, rescales, or fabricates a single score.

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
        <li><strong>3. Execute safely:</strong> Launches single or multi-endpoint <code>gbt run</code> jobs with <code>--background</code>, <code>--idempotency-key</code>, and <code>--resume</code>.</li>
        <li><strong>4. Diagnose &amp; gate:</strong> Pulls failing sample traces (<code>gbt traces --failed</code>), compares runs side-by-side (<code>gbt compare --details</code>), and enforces pass/fail regression gates (<code>gbt gate --require-comparable</code>).</li>
        <li><strong>5. Human oversight in parallel:</strong> Open <code>gbt</code> in a split pane to watch live progress on <strong>4 · Live run</strong>, approve/deny gated jobs, or inspect shared views (<code>gbt view live --text</code>).</li>
      </ul>
    </td>
  </tr>
</table>

```text
You → Agent: "Benchmark my local lfm3:1.7b-nvfp4 vs gemma4:12b-nvfp4 on Coding & Math,
              inspect failing traces, check regressions, and summarize the leaderboard."

Agent → gbt: gbt context --fields hardware,summary --json → gbt mem → gbt plan --spec lfm3_job.json
             → gbt run --endpoints lfm3 gemma4 --preset coding --background --idempotency-key ...
             → gbt wait → gbt gate --require-comparable → gbt traces --failed
             → gbt db sync → gbt leaderboard --fields model,mean_pct,run_ids --json
```

---

## Why `gbench-tui` is Agent-Friendly

Standard benchmark CLIs break AI coding agents: unstructured logs blow up context windows, raw Python tracebacks derail tool loops, long evals time out shell calls, and ad-hoc wrappers risk silently mutating scores or leaking API keys. **`gbt` is engineered from the ground up as a deterministic, machine-verifiable surface for AI agents:**

| Advantage | How `gbench-tui` Solves It |
|---|---|
| **Versioned CLI Contract v1.0 &amp; Zero Tracebacks** | Every non-server `--json` command returns `{"schema_version":"1.0","ok":true\|false,...}` with a closed 21-code `ErrorCode` enum and deterministic exit codes (`0` ok · `1` gate/run/doctor fail · `2` invalid args/config/not comparable/approval required · `124` wait timeout). Even `argparse` mistakes and unexpected runtime exceptions emit clean JSON error envelopes — **never** raw Python tracebacks. |
| **Self-Describing Runtime Schemas (`gbt schema`)** | Agents discover exact Draft 2020-12 input/output JSON Schemas live via `gbt schema [command] --json` (including nested subcommands like `endpoint.set` or `db.query`), continuously verified against live outputs in CI. |
| **Concise, Non-Verbose Output** | Designed to keep agent context windows lean without verbose boilerplate: compact single-line JSON automatically on non-TTY pipes (pretty only in interactive TTYs), `--fields f1,f2` projection, `--limit N --cursor <tok>` pagination, and bounded `--truncate` on traces — validated at **100% pass rate with 0 contract errors** even on free coding models (e.g. OpenCode `deepseek-v4.1-flash-free` &amp; `mimo-v2.6-flash-free`). |
| **Zero-Overhead Skill Default + Optional MCP** | Terminal-capable agents use **CLI v1.0 + `SKILL.md` / `AGENTS.md`** by default (no tool schemas loaded in non-benchmark chats, zero idle daemons). Terminal-less clients (e.g. Claude Desktop) opt in to the pure-stdlib stdio MCP server (`gbt mcp`: 16 tools, 5 live resources, 3 playbooks). |
| **Safe Planning, Async Jobs &amp; Idempotent Retries** | Validate upstream `gbench` `JobSpec` payloads first with `gbt plan --json` (request count, ETA, `hf-mem` VRAM fit, sandbox/network needs, approval policy). Run with `--background` so tool calls never time out, `--idempotency-key <key>` so retries replay without duplicating runs, and `--resume <run_id>` to continue partial runs. |
| **100% Verbatim Provenance &amp; Grounded Citations** | Analytical responses attach `provenance.run_id`, `gbench_version`, `scaffold_id`, and `comparable` so every claim is auditable. Agents automatically respect human annotations (`valid: false` in isolated `gbtui.json` sidecars) and never treat invalidated runs as authoritative. |
| **Human-in-the-Loop Oversight &amp; Shared Views** | Gate expensive or Docker/network evals with `gbt policy` (`status: "awaiting_approval"` → approve/deny in the TUI or `gbt approve`), watch agent runs live on **`4 · Live run`**, and share exact terminal state via `gbt view <screen> --text`. |
| **Zero Secret Leakage** | API keys are passed strictly by environment variable name (`--api-key-env VAR`), `gbt env set` blocks secret variable names, Docker forwards `-e VAR` by name only, and logs/traces/DB exports are redacted via upstream `gbench.utils.redaction.redact_secrets()`. |

See **[`gbench` ↔ `gbench-tui` Contract →](docs/gbench-contract.md)** and **[Agentic Workflows →](docs/agentic-workflows.md)** for the full specification.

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
| **`llama.cpp` / `llama-server`** | Local `.gguf` folder scan (`F` / `gbt import-gguf`) | Reads binary GGUF headers (architecture, params, native ctx, exact quant) and auto-starts/stops `llama-server` between sequential batch runs |
| **LM Studio** (`:1234`) | Auto-discover (`D`), live `/v1/models` probe | Zero-config probing, chat smoke test (`t`), and `hf-mem` memory fit estimation |
| **Docker Model Runner** (`:12434`) | Discover (`D`), Pull (`P`), Load/Unload | Native support for `ai/*` models with strict tokenizer validation |
| **vLLM / SGLang / MLX-LM** (`:8000`) | Auto-discover (`D`) or ad-hoc `--base-url` | Automatic HF `org/model` tokenizer detection (no `--tokenizer` flag needed when model ID is a HF repo) |
| **Any Remote `/v1` API** | Zero-config ad-hoc `gbt run --base-url ... --model ...` | Secret-free `--api-key-env VAR` (never stores literal keys), `--tokenizer-trust-remote-code`, and gated `HF_TOKEN` checks |

- **Zero-download memory fit (`hf-mem`)**: estimate weights, KV cache, and GPU/Unified Memory fit for any HF repo or local `.gguf` before loading (`gbt mem <target> --ctx 32768 --gpu-memory 24GiB`).
- **Sequential multi-endpoint batch runs**: evaluate multiple models, quantizations (`Q4_K_M` vs `Q8_0` vs `NVFP4` vs `MLX`), or merged fine-tunes under the exact same `gbench` preset (`gbt run --endpoints a b --preset smoke` or `3 · Batch run`) — then inspect the **SVG Radar Chart &amp; Pareto Frontier** (`leaderboard.html`).

---

## Works with Any Agent Harness

Use `gbt` from **whatever coding agent or orchestrator you prefer** — no lock-in, zero wasted context tokens.

| Mode | Supported Harnesses | Why Use It |
|---|---|---|
| **CLI v1.0 + Universal Skill** *(Default — recommended)* | **OpenCode** · **Antigravity** · **Claude Code** · **Gemini CLI** · **Codex** · **Cursor** · **Pi** · **Hermes** | Versioned `--json` contract (`gbt schema`), designed for concise, non-verbose output (compact JSON, `--fields`/`--limit`/`--cursor`), no tool schemas loaded in non-benchmark chats, universal `SKILL.md` + `AGENTS.md`. |
| **Native Stdio MCP Server (`gbt mcp`)** *(Opt-in)* | **Claude Desktop** · GUI/IDE hosts without shell · strict tool-allowlist setups | Pure-stdlib JSON-RPC 2.0 server with **16 typed tools** (including `manage_docker`, `plan_job`, `start_run`, `inspect_traces`, `check_gate`), **5 live resources**, and **3 playbooks**. |
| **Native Extension Bundles** | **Antigravity** · **Claude Code** · **Gemini CLI** | Export turnkey plugin bundles via `gbt export-plugin -o ./gbt-plugins --target all`. |

```bash
# Install the Agent Skill everywhere (default, zero MCP overhead):
gbt install-skill --target all

# Optional: register native MCP server (for terminal-less clients like Claude Desktop):
gbt install-mcp --target all
```

---

## Docker Sandboxes (`sbx`) &amp; Isolated Linux Runtime

<table>
  <tr>
    <td width="220" align="center" valign="middle">
      <img src="assets/mascot/benchi-docker.png" alt="Benchi with Docker whale and security shield" width="195" />
    </td>
    <td valign="middle">
      <h3>Safer code-execution evals &amp; isolated agents on <strong>any OS</strong> (Linux, macOS, Windows).</h3>
      <p>Coding and agentic benchmarks (<code>cruxeval</code>, <code>lcb</code>, <code>codeforces</code>, <code>nestful</code>, <code>acebench</code>, <code>scicode</code>, <code>bigcodebench</code>, <code>swe_bench_*</code>) execute <strong>untrusted LLM-generated code</strong>. <code>gbt</code> supports two complementary isolation layers that work on <strong>any system</strong> — not just macOS — while keeping model inference fast and native on your host GPU or Apple Silicon:</p>
      <ul>
        <li><strong>Docker Sandboxes (<code>sbx</code>) — Any OS (Linux, macOS, Windows):</strong> Run <em>both</em> your coding agent (OpenCode, Claude Code, Codex, Gemini CLI) and <code>gbt</code> inside a hardware-isolated Linux microVM with strict RAM/CPU caps (<code>-m 2g --cpus 2</code>), explicit domain/port network allowlists, and zero unrestricted access to your host filesystem or credentials. Because <code>sbx</code> provides native Linux <code>prctl</code> + <code>bubblewrap</code>, <code>gbt</code>'s default <code>--runtime auto</code> runs <code>gbench</code> directly inside the microVM with zero nested Docker!</li>
        <li><strong>Isolated Linux Docker Runtime (<code>--runtime auto</code> / <code>docker</code>) — Any OS:</strong> <code>gbt</code> ships a minimal multi-stage Linux image (<code>docker/Dockerfile.gbench</code>, <strong>~0.76&nbsp;GiB</strong>) running ephemeral containers (<code>--rm --init</code>, capped at <strong>2&nbsp;GiB RAM</strong> by default) with real <code>bubblewrap</code> + <code>prctl</code> and automatic <code>localhost</code> → <code>host.docker.internal</code> rewriting. Pass <code>--runtime docker</code> on <strong>Linux, macOS, or Windows</strong> whenever you want an extra ephemeral container boundary around untrusted eval code (on macOS, <code>--runtime auto</code> selects it automatically for Linux-only <code>bwrap</code>/<code>prctl</code> suites).</li>
        <li><strong>Direct Host Persistence &amp; Zero Secret Leakage:</strong> Bind-mounts <code>&lt;results_dir&gt;/&lt;run_id&gt;</code> → <code>/results</code> and <code>~/.cache/huggingface</code> → <code>/root/.cache/huggingface</code> (zero hidden Docker volumes) and forwards env vars by name only (<code>-e VAR</code>).</li>
      </ul>
    </td>
  </tr>
</table>

```bash
# Option A — Docker Sandboxes (sbx) on Linux, macOS, or Windows (isolates both agent & untrusted eval code):
sbx create -m 2g --cpus 2 --name opencode-eval opencode .
sbx policy allow network --sandbox opencode-eval \
  "localhost:11434,astral.sh,**.astral.sh,huggingface.co,**.hf.co,**.huggingface.co"

# Option B — Ephemeral Linux Docker container runtime on any OS (auto on macOS, explicit --runtime docker anywhere):
gbt docker build && gbt docker check
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 \
        --tokenizer LiquidAI/LFM3-1.7B --evals cruxeval --eval-limit 20 --runtime docker
```

---

## Quick Start

### 1. Run Directly Against Any Local or Remote Endpoint

```bash
# Run ad-hoc against any local or remote /v1 endpoint (no config.json needed; omit --tokenizer if --model is a HF org/model)
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 \
        --tokenizer LiquidAI/LFM3-1.7B --preset smoke --eval-limit 5

# Save a reusable endpoint alias and open the interactive TUI Command Center
gbt endpoint add lfm3 --base-url http://127.0.0.1:11434/v1 \
        --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --active
gbt
```

### 2. Run Safely Inside a Docker Sandbox (`sbx`) — Any OS (Linux, macOS, Windows)

Isolate both your coding agent and untrusted LLM-generated eval code inside a lightweight Linux microVM while keeping model inference native on your host GPU or Apple Silicon (or targeting any remote OpenAI-compatible endpoint):

```bash
# 1. Create a 2 GiB microVM sandbox (swap `opencode` for `claude`, `codex`, `gemini`, or `shell`)
sbx create -m 2g --cpus 2 --name gbench-eval opencode .

# 2. Allowlist ONLY your host's local inference port (11434=Ollama, 1234=LM Studio, 8080=llama-server, 8000=vLLM),
#    Astral (`uv` installer) and Hugging Face (`**` matches multi-level subdomains like `*.xethub.hf.co` / `*.cdn.hf.co`):
sbx policy allow network --sandbox gbench-eval \
  "localhost:11434,astral.sh,**.astral.sh,huggingface.co,**.hf.co,**.huggingface.co"

# 3. Install gbt inside the sandbox and evaluate a model from your host endpoint via host.docker.internal:
sbx exec gbench-eval -- bash -lc '
  curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh
  gbt run --base-url http://host.docker.internal:11434/v1 \
          --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B \
          --evals cruxeval gsm8k --eval-limit 10 --max-output-tokens 32768 --json
'

# Or target a remote OpenAI-compatible API (allowlist its domain and pass --api-key-env):
# sbx policy allow network --sandbox gbench-eval api.openrouter.ai
# sbx exec gbench-eval -- bash -lc 'export MY_API_KEY="..."; gbt run --base-url https://api.openrouter.ai/api/v1 --model "<org/model>" --api-key-env MY_API_KEY --evals cruxeval gsm8k --eval-limit 10 --max-output-tokens 32768 --json'
```

*(Once installed inside the sandbox, you can also run `sbx run gbench-eval` to drive benchmarks interactively through your agent. See [Benchmarks, Docker & `sbx`](docs/benchmarks-and-metrics.md#running-safely-inside-docker-sandboxes-sbx-on-any-os) for full details.)*

<details>
<summary><strong>More essential CLI commands (Batch runs, hf-mem, Traces, Gate, SQLite, Export)</strong></summary>

```bash
gbt import-gguf ~/models --recursive --add                # scan local GGUF headers & register endpoints
gbt mem google/gemma-3-4b-it --ctx 8192 --gpu-memory 24GiB # estimate VRAM/RAM via hf-mem (no download)
gbt metrics --pillar Coding                               # exact per-benchmark gbench metric definitions
gbt run --endpoints a b c --preset smoke --background     # run multiple endpoints sequentially under one preset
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
| **[5-Minute Quickstart Tutorial](docs/tutorial.md)** | Step-by-step guide from install to first eval, batch runs, Radar/Pareto charts &amp; SQLite DB |
| **[TUI Guide](docs/tui-guide.md)** | Home Command Center, keyboard shortcuts, animations &amp; 17 themes |
| **[Endpoints &amp; `hf-mem`](docs/endpoints-hfmem.md)** | Local server discovery (Ollama, `llama.cpp`, LM Studio, DMR, vLLM), GGUF scanning &amp; memory fit |
| **[Benchmarks, Metrics, Docker &amp; `sbx`](docs/benchmarks-and-metrics.md)** | `gbench` tiers, live metrics, Compare, Shard Merge, `--runtime auto`/Docker bind mounts &amp; `sbx` workflow |
| **[Agentic Workflows, Skill &amp; Optional MCP](docs/agentic-workflows.md)** | CLI Contract v1.0, `SKILL.md` + `AGENTS.md`, optional MCP (`gbt mcp`, 16 tools), traces &amp; gates |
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
