# Endpoints, Batch Runs & `hf-mem`

`gbench-tui` treats every model target as an explicit OpenAI-compatible `/v1` endpoint (what `gbench` calls `--remote-endpoint`), supporting zero-config ad-hoc runs (`--base-url` + `--model` + optional `--api-key-env` / `--tokenizer`), saved endpoint aliases, local `llama-server` lifecycle management for GGUF workflows, and pre-flight inference memory estimation via [`hf-mem`](https://github.com/alvarobartt/hf-mem).

---

## 1. Explicit Endpoints (Ad-Hoc or Saved Aliases)

Pass `--base-url` and `--model` directly to `gbt run` (zero `config.json` setup required), or save reusable aliases with `gbt endpoint add`:

```bash
# Ad-hoc run (omit --tokenizer when --model is already a Hugging Face org/model repo ID)
gbt run --base-url https://api.example.com/v1 --model Qwen/Qwen3-32B --api-key-env MY_API_KEY --preset smoke --eval-limit 5

# Ad-hoc run against an opaque local alias (Ollama tag needs --tokenizer for gbench --remote-endpoint)
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --tier golden

# Or save a reusable alias in ~/.config/gbench-tui/config.json
gbt endpoint add lfm3 --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --active
gbt endpoint list
gbt endpoint rm lfm3
```

---

## 2. Binary GGUF Header Import

When working with local `.gguf` weights, `gbt` parses the binary GGUF v2/v3 header directly in pure Python (`gbtui.gguf_meta`) without loading tensors into RAM:
- Detects architecture, model name, quantization (e.g., `Q4_K_M`, `Q8_0`, `UD-Q4_K_XL`), context length, and parameter/layer metadata.
- Automatically populates context length and quantization tags on the endpoint.

### Usage

- **TUI**: `1 · Endpoints` → press `g` (single file) or `F` (scan folder)
- **CLI**:
  ```bash
  uv run gbt import-gguf ~/models --recursive          # preview detected GGUFs
  uv run gbt import-gguf ~/models --recursive --add    # register GGUFs as endpoints
  ```

---

## 3. Sequential Batch Runs (`3 · Batch run` / `gbt run --endpoints`)

Run the exact same `gbench` preset sequentially across multiple saved endpoints so every result is directly comparable:

- Select 2+ saved endpoints (different models, quantizations, or runtimes) and a preset (`smoke`, `core`, etc.).
- `gbt` executes each endpoint sequentially and stops managed `llama-server` processes between runs so large models never fight for VRAM/RAM.

```bash
uv run gbt run --endpoints ollama-gemma3-4b gemma-3-4b-q4_k_m gemma-3-4b-q8_0 --preset smoke
```

Fine-tuned model? Merge it and serve it under its own model id; it's benchmarked like any other endpoint.

---

## 4. `hf-mem` Inference Memory Estimator

Powered directly by [`hf-mem`](https://github.com/alvarobartt/hf-mem), `gbt` estimates total inference memory **without downloading model weights**:
- Fetches only metadata (`config.json` / safetensors headers / GGUF header) for Hugging Face Hub repo IDs or inspects local `.gguf` files directly.
- Reports **weights**, **KV cache** (for your chosen `--ctx`, `--batch-size`, and `--kv-cache-dtype`), **runtime overhead**, and **hardware fit** against your GPU/RAM capacity (`--gpu-memory`).
- When estimated on a saved endpoint (`1 · Endpoints` → `m`, or `gbt mem <endpoint-name>`), the resulting `est_mem_gb` is persisted to `config.json`, displayed in the Home Telemetry card, indexed in `gbench_results.db`, and plotted on the **Memory vs Score Pareto Frontier** in `leaderboard.html`.

### Usage

- **TUI**:
  - `1 · Endpoints` → `m` (estimate highlighted endpoint)
  - `1 · Endpoints` → `M` (estimate any Hugging Face repo ID or `.gguf` path)
- **CLI**:
  ```bash
  # Estimate a Hugging Face Hub model
  uv run gbt mem google/gemma-3-4b-it --ctx 8192 --gpu-memory 24GiB

  # Estimate a local GGUF
  uv run gbt mem ~/models/gemma-3-4b-q4_k_m.gguf --ctx 16384

  # Estimate a saved endpoint and persist est_mem_gb
  uv run gbt mem gemma-3-4b-q4_k_m --json
  ```
