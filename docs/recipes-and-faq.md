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

### Recipe E — Let AI Coding Agents Operate `gbt` Automatically

Install the built-in Agent Skill (`SKILL.md`) once:

```bash
uv run gbt install-skill --target all
```

Or inside the TUI: **`g · gbench & DB`** → **`K`** (or **`s · Settings`** → **Install / Update Agent Skill**). Now Antigravity, Claude Code, Cursor, OpenCode, Codex, Pi, and Hermes know every `gbt` subcommand, JSON flag, and safety rule!

---

## 2. Architecture Overview

```text
┌──────────────────────────────────────────────────────────────────────────┐
│                        gbench-tui (`gbt` / `gbtui`)                      │
│   Curses TUI (12 Command Center screens, 17 themes, ~30fps smooth UI)   │
│   + Non-interactive CLI (`gbt run/arena/mem/discover/metrics/db/docs`)  │
└───────────────┬──────────────────────┬───────────────────────┬───────────┘
                │                      │                       │
                ▼                      ▼                       ▼
     ┌──────────────────┐   ┌────────────────────┐  ┌─────────────────────┐
     │ Local / Remote   │   │ Google DeepMind    │  │ hf-mem + sysmem     │
     │ Providers (/v1)  │   │ `gbench` (direct)  │  │                     │
     │ • llama.cpp GGUF │◄──│ • python -m gbench │  │ • Weights/KV/LoRA   │
     │ • Ollama MLX/GGUF│   │ • discover_catalog │  │ • Apple Metal GPU   │
     │ • Docker MR      │   │ • ProgressTracker  │  │ • RAM guard         │
     │ • LM Studio/vLLM │   │ • merge_runs()     │  └─────────────────────┘
     └──────────────────┘   └─────────┬──────────┘
                                      │ Verbatim JSON + sample_traces
                                      ▼
                    ┌───────────────────────────────────┐
                    │   results_dir/                    │
                    │   ├── <timestamp>-<model>-<tier>/ │
                    │   ├── gbench_results.db (SQLite)  │
                    │   ├── leaderboard.html            │
                    │   ├── results.html                │
                    │   └── docs/ (7-page offline site) │
                    └─────────────────┬─────────────────┘
                                      │
                   ┌──────────────────┼──────────────────┐
                   ▼                  ▼                  ▼
          Datasette + charts    HF Docker Space    HF Dataset Export
          (charts.datasette.io) (init-space)       (JSONL / pyarrow Parquet)
```

---

## 3. Troubleshooting & FAQ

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
