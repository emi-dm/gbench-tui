# Recipes, Architecture & Troubleshooting FAQ

Practical end-to-end workflows, system architecture overview, and answers to the most common setup questions for **`gbench-tui` (`gbt`)**.

---

## 1. Real-World Workflows (Recipes)

### Recipe A — Benchmark Ollama MLX vs `llama.cpp` GGUF on Apple Silicon Mac

1. Start Ollama and ensure your MLX models (e.g. `gemma4:12b-nvfp4`, `gemma4:26b-mlx`) are pulled.
2. Import your local `.gguf` files via `uv run gbt import-gguf ~/models --add` (or `1 · Endpoints` → `F`).
3. Open `gbt` → **`1 · Endpoints`**: you'll see both **`⚙ llama.cpp (GGUF)`** and **`◉ Ollama`** automatically, with pink **`MLX`** vs amber **`GGUF`** type badges.
4. Go to **`3 · Arena`** → **Contenders Arena**, pick the Ollama MLX model and the `llama.cpp` GGUF model, and choose the **`Core ★`** preset (or **`Smoke`**).
5. When finished, press `6` → `o` to compare them side-by-side in **`leaderboard.html`**, or press `S` → **Launch Datasette** and run the *MLX vs GGUF* SQL recipe!

### Recipe B — Find the Optimal LoRA Scale Without Hurting Base Skills

1. Register a base `.gguf` endpoint in **`1 · Endpoints`** (`g` or `F`).
2. Go to **`3 · Arena`** → **LoRA Scale Arena**.
3. Pick your base endpoint, select your LoRA `.gguf`, enter scales `0.0, 0.5, 0.75, 1.0, 1.25`, and select a preset.
4. `gbt` restarts `llama-server` cleanly between each scale (`--lora-scaled <path> <scale>`) and tags every run (`lora:<name>`, `lora_scale:<scale>`).
5. Open **`5 · Results`** and press **`b`** on any LoRA run for an instant **Base vs LoRA diff**, or plot the full scale curve in Datasette!

### Recipe C — Check If a Model Fits Before Downloading It (`hf-mem`)

```bash
# Check a 27B model at 32k context against a 64 GiB Unified Memory Mac or 48 GiB GPU
uv run gbt mem google/gemma-3-27b-it --ctx 32768 --kv-cache-dtype fp8 --gpu-memory 48GiB
```

Or inside the TUI: **`1 · Endpoints`** → **`M`**, enter any Hugging Face repo ID or `.gguf` path, then press `c` (ctx), `b` (batch), `k` (format-valid KV dtype), or `g` (GPU capacity) to simulate interactively in real time.

### Recipe D — Run Coding Benchmarks (`lcb`, `bigcodebench`, `cruxeval`) on Local Providers

- **No Docker required**: `cruxeval` runs 100% over HTTP against Ollama, MLX, `llama.cpp`, or Docker Model Runner.
- **Docker sandbox required**: `lcb` (LiveCodeBench), `bigcodebench`, `codeforces`, `multipl_e`, `aider_polyglot`, `ojbench`, and `scicode` still send inference prompts to **Ollama / MLX / `llama.cpp`** over `--remote-endpoint`, while `gbench` runs the model's generated code inside a local **Docker sandbox** to execute unit tests safely.
- Always run **`◇ Preflight check (--preflight)`** inside **`2 · Run`** first to verify Docker/images/datasets without spending inference tokens.

### Recipe E — Connect AI Coding Agents (`agy`, Claude Code, Cursor, OpenCode)

Install both the Agent Skill (`SKILL.md`) and native stdio MCP server (`gbt mcp`) in two commands:

```bash
uv run gbt install-skill --target all
uv run gbt install-mcp --target all
uv run gbt export-plugin -o ./gbt-plugins --target all   # optional Antigravity & Claude Code bundles
```

Or manage them inside the TUI via **`g · gbench & DB`** (`K` Skill / `M` MCP & Plugins) or **`s · Settings`**. For Ollama endpoints, set `--tokenizer` once via `gbt endpoint set <name> --tokenizer <hf_id>`, then run agents in the left pane with `gbt` open in the right pane as a live **Mission Control** monitor. See **[Agentic Workflows, MCP & Mission Control](agentic-workflows.md)** for full details and diagrams.

---

## 2. Architecture Overview

```mermaid
flowchart TB
    subgraph UI["gbench-tui (`gbt` / `gbtui`)"]
        TUI["Curses TUI (13 Command Center Screens · 17 Themes · Split-Pane Mission Control)"]
        CLI["Agent-First CLI (run · arena · traces · gate · jobs · recommend · endpoint)"]
        MCP["Native Stdio MCP Server (`gbt mcp` · 16 Tools · 4 Resources · 4 Prompts)"]
    end

    subgraph Engines["Execution, Memory & Harness Intelligence"]
        PROV["Local / Remote Providers (/v1)<br/>llama.cpp GGUF+LoRA · Ollama MLX/GGUF · Docker MR · LM Studio · vLLM"]
        GB["Google DeepMind `gbench` (Direct Dependency)<br/>python -m gbench.cli · discover_catalog() · ProgressTracker · merge_runs()"]
        MEM["hf-mem + sysmem + Harness Lens<br/>Zero-download VRAM/KV · Apple Metal GPU · 47 Coding Harnesses"]
    end

    subgraph Outputs["Verbatim Artifacts & Dashboards (`results_dir/`)"]
        RUNS["<timestamp>-<model>-<tier>/ (gbench JSON + sample_traces)"]
        DB["gbench_results.db → Datasette + charts / Datasette Lite / HF Space"]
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

### Why did Golden Set `code_canonical` or `cruxeval` fail with a `bubblewrap` error on macOS?
Linux `bubblewrap` (`bwrap`) does not exist on macOS. By default `gbench` refuses to run model-written code unsandboxed (`GBENCH_SANDBOX=required`). If you explicitly want to opt into host execution on macOS, run:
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

### Datasette opened in the browser with an error or blank page
Make sure you installed the optional extra (`uv sync --extra datasette`). `gbt` automatically picks a free port (`8001+`), logs startup to `~/.config/gbench-tui/logs/datasette.log`, waits for HTTP 200 readiness before opening the browser, and shows the exact log tail if startup fails.

### How do I run `gbt` from any folder without `uv run`?
Install it globally as a `uv` tool:
```bash
uv tool install .
# Or with Datasette included globally:
uv tool install --with "datasette,datasette-charts" .
```
Afterward, `gbt`, `gbtui`, and `gbench-tui` work from any directory.

### Are my API keys ever written to `config.json`?
Never. Endpoints only store the **name** of an environment variable (`api_key_env`, e.g. `OPENAI_API_KEY`), and **`g → e`** blocks saving any variable whose name contains `KEY`, `TOKEN`, `SECRET`, `PASSW`, `CREDENTIAL`, or `AUTH`. Community exports (`gbt db export-submission`) also run through `gbench.utils.redaction.redact_secrets()`.
