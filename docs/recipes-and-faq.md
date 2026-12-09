# Recipes, Architecture & Troubleshooting FAQ

Practical end-to-end workflows, system architecture overview, and answers to the most common setup questions for **`gbench-tui` (`gbt`)**.

---

## 1. Real-World Workflows (Recipes)

### Recipe A — Benchmark Ollama MLX vs `llama.cpp` GGUF on Apple Silicon Mac

1. Start Ollama and ensure your MLX models (e.g. `gemma4:12b-nvfp4`, `gemma4:26b-mlx`) are pulled.
2. Import your local `.gguf` files via `uv run gbt import-gguf ~/models --add` (or `1 · Endpoints` → `F`).
3. Open `gbt` → **`1 · Endpoints`**: you'll see both **`⚙ llama.cpp (GGUF)`** and **`◉ Ollama`** automatically, with pink **`MLX`** vs amber **`GGUF`** type badges.
4. Go to **`3 · Arena`** → **Contenders Arena**, pick the Ollama MLX model and the `llama.cpp` GGUF model, and choose the **`Core ★`** preset (or **`Smoke`**).
5. When finished, press `6` → `o` to compare them side-by-side in **`leaderboard.html`**, or run the *MLX vs GGUF* SQL recipe via `gbt db query` / MCP `query_results_db`!

### Recipe B — Check a Fine-Tune Against Its Base Model

1. Merge your fine-tune into the base weights and serve it under its own model id (e.g. a merged `.gguf` via `llama-server`, or an Ollama tag); it's benchmarked like any other endpoint.
2. Register both the base and the fine-tuned model in **`1 · Endpoints`** (`g` / `F`, or `gbt endpoint add`).
3. Go to **`3 · Arena`** → **Contenders Arena**, pick both endpoints, and select a preset.
4. Open **`5 · Results`** and press **`d`** to **Compare A vs B**, or enforce a regression gate with `gbt gate --baseline <base_run> --candidate <finetune_run>`.

### Recipe C — Check If a Model Fits Before Downloading It (`hf-mem`)

```bash
# Check a 27B model at 32k context against a 64 GiB Unified Memory Mac or 48 GiB GPU
uv run gbt mem google/gemma-3-27b-it --ctx 32768 --kv-cache-dtype fp8 --gpu-memory 48GiB
```

Or inside the TUI: **`1 · Endpoints`** → **`M`**, enter any Hugging Face repo ID or `.gguf` path, then press `c` (ctx), `b` (batch), `k` (format-valid KV dtype), or `g` (GPU capacity) to simulate interactively in real time.

### Recipe D — Run Coding Benchmarks (`cruxeval`, `lcb`, `bigcodebench`) Safely on Any System

- **Linux `bubblewrap` / `prctl` suites (`cruxeval`, `lcb`, `codeforces`, `nestful`, `acebench`, `scicode`)**: execute model-written code inside isolated Linux `bubblewrap` jails.
  - On **Linux** or inside a **Docker Sandbox (`sbx`)** microVM (Linux, macOS, Windows), `--runtime auto` runs them natively with real `bwrap` + `prctl` and zero nested Docker.
  - On **macOS** — or on **any system** where you want extra container-level isolation for untrusted generated code — run `gbt docker build` once and use `--runtime auto` / `--runtime docker`. Model inference stays native on your host (**Ollama / MLX / `llama.cpp` / LM Studio**) via `host.docker.internal`.
- **Docker-native suites (`bigcodebench`, `multipl_e`, `aider_polyglot`, `swe_bench_*`)**: send inference prompts to your local or remote `/v1` endpoint while `gbench` runs generated code inside each benchmark's own Docker sandbox (kept on host automatically under `--runtime auto`).
- Always run **`◇ Preflight check (--preflight)`** inside **`2 · Run`** (or `gbt plan --json`) first to verify Docker/images/datasets without spending inference tokens.

### Recipe E — Connect AI Coding Agents (`agy`, OpenCode, Claude Code, Gemini CLI, Cursor)

By default, terminal-capable coding agents drive `gbt` through **CLI Contract v1.0 + Agent Skill (`SKILL.md`)** with zero MCP overhead:

```bash
uv run gbt install-skill --target all                     # Default: zero-overhead SKILL.md everywhere
uv run gbt install-mcp --target all                       # Optional: opt-in stdio MCP (Claude Desktop / terminal-less clients)
uv run gbt export-plugin -o ./gbt-plugins --target all    # Optional: Antigravity, Claude Code & Gemini CLI bundles
```

Or manage them inside the TUI via **`g · gbench & DB`** (`K` Skill / `M` MCP & Plugins) or **`s · Settings`**. For Ollama endpoints, set `--tokenizer` once via `gbt endpoint set <name> --tokenizer <hf_id>`, then run agents in the left pane with `gbt` open in the right pane as a live **Mission Control** monitor. See **[Agentic Workflows, MCP & Mission Control](agentic-workflows.md)** for full details and diagrams.

---

## 2. Architecture Overview

```mermaid
flowchart TB
    subgraph UI["gbench-tui (`gbt`)"]
        TUI["Curses TUI (12 Command Center Screens · 17 Themes · Split-Pane Mission Control)"]
        CLI["Agent-First CLI v1.0 (plan · schema · run · arena · traces · gate · jobs · recommend · view)"]
        MCP["Native Stdio MCP Server (`gbt mcp` · 18 Tools · 5 Resources · 4 Prompts)"]
    end

    subgraph Engines["Execution, Memory & Routing Intelligence"]
        PROV["Local / Remote Providers (/v1)<br/>llama.cpp GGUF · Ollama MLX/GGUF · Docker MR · LM Studio · vLLM"]
        GB["Google DeepMind `gbench` (Direct Dependency)<br/>python -m gbench.cli · JobSpec · discover_catalog() · ProgressTracker · merge_runs()"]
        MEM["hf-mem + sysmem + planner<br/>Zero-download VRAM/KV · Apple Metal GPU · JobSpec Planning & Approval Gates"]
    end

    subgraph Outputs["Verbatim Artifacts & Dashboards (`results_dir/`)"]
        RUNS["<timestamp>-<model>-<tier>/ (gbench JSON + sample_traces)"]
        DB["gbench_results.db (standard SQLite · gbt db query · MCP · sqlite3 · DuckDB)"]
        WEB["leaderboard.html · results.html · docs/ (10-page offline interactive site)"]
        DS["HF Dataset Export (JSONL / native pyarrow Parquet)"]
    end

    UI --> Engines
    GB --> PROV
    GB --> RUNS
    RUNS --> DB
    RUNS --> WEB
    RUNS --> DS
```

---

## 3. Troubleshooting & FAQ

### Why did Golden Set `code_canonical` or `cruxeval` fail with a `bubblewrap` error on macOS — and how can I run code-execution evals safely on any OS?
Linux `bubblewrap` (`bwrap`) and `prctl` do not exist natively on macOS. Instead of disabling sandboxing on your host, the recommended and safer path on **any system (Linux, macOS, or Windows)** is either:
1. **Isolated Linux Docker Runtime (`--runtime auto` / `docker`)**: run `gbt docker build && gbt docker check` once so `gbt` executes code-eval suites inside a minimal ephemeral Linux container with real `bubblewrap` + `prctl`, while model inference stays native on your host.
2. **Docker Sandboxes (`sbx`)**: run your coding agent + `gbt` inside a hardware-isolated Linux microVM (`sbx create -m 2g --cpus 2 ...`) with explicit network allowlists — `gbt`'s `--runtime auto` runs `gbench` natively inside the microVM with zero nested Docker.

Only if you explicitly trust running model-written eval code directly on a non-Linux host without Docker should you opt into:
```bash
gbt env set GBENCH_SANDBOX none
```
Verify your runtime (`transformers`, `bubblewrap`/`GBENCH_SANDBOX`, Docker, MCP, tokenizers) anytime with `gbt doctor`.

### Why does `gbench` say `--tokenizer` is required with Ollama / remote endpoints?
Google DeepMind's `gbench` requires `--tokenizer <hf_repo_or_local_path>` whenever `--remote-endpoint` is used (for chat-template leak checks, prompt token counting, and metadata enrichment). Auto-discovered Ollama tags like `lfm3:1.7b-nvfp4` don't carry an HF repo ID automatically. Set it once per endpoint or override it per run:
```bash
gbt endpoint set ollama-lfm3-1.7b-nvfp4 --tokenizer LiquidAI/LFM2.5-1.2B-Instruct
# or per-run override:
gbt run --endpoint ollama-lfm3-1.7b-nvfp4 --tokenizer LiquidAI/LFM2.5-1.2B-Instruct --preset smoke
```

### Why did `gbt mem <ollama-tag>` ask for an HF repo ID or `--tokenizer`?
`hf-mem` inspects either a Hugging Face repo (`org/name`) or a local `.gguf` file header. If you pass an Ollama tag (e.g. `lfm3:1.7b-nvfp4`), `gbt mem` checks your saved endpoints by name and model tag: once you configure `--tokenizer` (or attach a local `.gguf`) on that endpoint via `gbt endpoint set`, `gbt mem lfm3:1.7b-nvfp4 --json` resolves it automatically.

### Why did `gbt install-mcp` write an absolute `.venv/bin/gbt` path instead of bare `gbt`?
Desktop/IDE MCP hosts (Antigravity, Claude Code, Cursor) often launch subprocesses with a minimal `PATH` or hit an older global shim in `~/.local/bin/gbt` whose virtualenv lacks `gbench`. `gbt install-mcp` defaults to `--command auto`, pinning the exact working `gbt` binary from the active virtualenv (pass `--command gbt` if you explicitly want bare `PATH` lookup).

### Why did `gbench` show `0 GPUs` on my Apple Silicon Mac before?
`gbench`'s built-in hardware probe checks CUDA (`nvidia-smi`) and ROCm (`rocm-smi`), which aren't present on macOS. `gbench-tui` supplements this with `system_profiler SPDisplaysDataType` + Unified Memory so Home, **`g · gbench & DB`**, **`hf-mem`**, and `gbt hardware` display your exact Apple Silicon GPU (e.g., `Apple M4 Pro · 20-core Metal 4 · 64.0 GiB Unified Memory`).

### Why does `hf-mem` reject `--kv-cache-dtype=fp16` on some models?
`hf-mem` uses backend-specific KV cache dtype names:
- **Safetensors / vLLM**: `auto`, `bfloat16`, `float16`, `fp8`, `fp8_e4m3`, `fp8_e5m2`
- **GGUF / llama.cpp**: `auto`, `F16`, `BF16`, `F32`, `Q8_0`, `Q4_0`, `Q4_1`, `IQ4_NL`, `Q5_0`, `Q5_1`
- **ONNX**: `auto`

In the TUI `hf-mem` screen, pressing **`k`** opens a format-aware picker showing only valid options for the active model format, and `gbt mem` automatically normalizes common aliases like `fp16` → `float16` / `F16`.

### My provider (Ollama / Docker Model Runner) isn't showing models
- Check the **Providers status strip** at the top of **`1 · Endpoints`**: if it shows `○ off`, the daemon isn't running yet (start Ollama or Docker Desktop and press **`r`** to refresh).
- If you previously deleted an auto-discovered model with `d`, press **`D`** to clear the session ignore list and re-discover all local servers.

### How do I run `gbt` from any folder without `uv run`?
Use the one-line installer or install globally as a `uv` tool:
```bash
curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh
# Or from a local clone:
uv tool install --force .
```
Afterward, `gbt` and `gbench-tui` work from any directory.

### Are my API keys ever written to `config.json`?
Never. Endpoints only store the **name** of an environment variable (`api_key_env`, e.g. `OPENAI_API_KEY`), and **`g → e`** blocks saving any variable whose name contains `KEY`, `TOKEN`, `SECRET`, `PASSW`, `CREDENTIAL`, or `AUTH`. Community exports (`gbt db export-submission`) also run through `gbench.utils.redaction.redact_secrets()`.
