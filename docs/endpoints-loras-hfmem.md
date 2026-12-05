# Endpoints, LoRAs, Arena & `hf-mem`

`gbench-tui` treats every model target as an explicit OpenAI-compatible `/v1` endpoint (what `gbench` calls `--remote-endpoint`), supporting zero-config ad-hoc runs (`--base-url` + `--model` + optional `--api-key-env` / `--tokenizer`), saved endpoint aliases, local `llama-server` lifecycle management for GGUF + LoRA workflows, and pre-flight inference memory estimation via [`hf-mem`](https://github.com/alvarobartt/hf-mem).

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
- Detects architecture, model name, quantization (e.g., `Q4_K_M`, `Q8_0`, `UD-Q4_K_XL`), context length, parameter/layer metadata, and whether a file is a **base model** or a **LoRA adapter**.
- Automatically populates context length and quantization tags on the endpoint.

### Usage

- **TUI**: `1 · Endpoints` → press `g` (single file) or `F` (scan folder)
- **CLI**:
  ```bash
  uv run gbt import-gguf ~/models --recursive          # preview detected GGUFs & LoRAs
  uv run gbt import-gguf ~/models --recursive --add    # register base GGUFs as endpoints
  ```

---

## 3. LoRA Adapters (`--lora` & `--lora-scaled`)

For any GGUF endpoint managed by `llama-server`, you can attach a local LoRA `.gguf` file and scale factor:

- When `lora_scale == 1.0`, `gbt` launches `llama-server` with `--lora <path>`.
- When `lora_scale != 1.0`, `gbt` launches `llama-server` with `--lora-scaled <path> <scale>`.
- Every `gbench` invocation automatically receives native tags (`--tags lora:<adapter>`) so results, leaderboards, SQLite views, and 1-key **Base vs LoRA diffs (`b`)** distinguish each adapter and scale cleanly while keeping base scores intact.

### Usage

- **TUI**: `1 · Endpoints` → highlight a GGUF endpoint → press `l` to set path, scale, and adapter label.
- **CLI**:
  ```bash
  uv run gbt run --endpoint gemma-3-4b-q4_k_m --lora ~/loras/math-lora.gguf --lora-scale 0.75 --preset smoke
  ```

---

## 4. Arena (`3 · Arena` / `gbt arena`)

**Arena** runs multiple contenders or adapter strengths under the exact same `gbench` preset so every result is directly comparable:

### Contenders Arena
- Select 2+ saved endpoints (different models, quantizations, runtimes, or LoRAs) and a preset (`smoke`, `standard`, etc.).
- `gbt` executes each contender sequentially and stops managed `llama-server` processes between runs so large models never fight for VRAM/RAM.

```bash
uv run gbt arena --preset smoke --endpoints ollama-gemma3-4b gemma-3-4b-q4_k_m gemma-3-4b-q8_0
```

### LoRA Scale Arena
- Evaluates one base GGUF + LoRA adapter across multiple scales (default: `0.0, 0.5, 0.75, 1.0, 1.25`).
- Scale `0.0` establishes the baseline; subsequent scales restart `llama-server` cleanly with `--lora-scaled` and tag each run with its exact scale so you can inspect the capability curve in `leaderboard.html` or `gbench_results.db` (`gbt db query`).

```bash
uv run gbt arena --endpoint gemma-3-4b-q4_k_m --lora ~/loras/code.gguf --scales 0.0 0.5 0.75 1.0 1.25 --preset smoke
```

---

## 5. `hf-mem` Inference Memory Estimator

Powered directly by [`hf-mem`](https://github.com/alvarobartt/hf-mem), `gbt` estimates total inference memory **without downloading model weights**:
- Fetches only metadata (`config.json` / safetensors headers / GGUF header) for Hugging Face Hub repo IDs or inspects local `.gguf` files directly.
- Reports **weights**, **KV cache** (for your chosen `--ctx`, `--batch-size`, and `--kv-cache-dtype`), **runtime overhead**, **attached LoRA file size**, and **hardware fit** against your GPU/RAM capacity (`--gpu-memory`).
- When estimated on a saved endpoint (`1 · Endpoints` → `m`, or `gbt mem <endpoint-name>`), the resulting `est_mem_gb` is persisted to `config.json`, displayed in the Home Telemetry card, indexed in `gbench_results.db`, and plotted on the **Memory vs Score Pareto Frontier** in `leaderboard.html`.

### Usage

- **TUI**:
  - `1 · Endpoints` → `m` (estimate highlighted endpoint)
  - `1 · Endpoints` → `M` (estimate any Hugging Face repo ID or `.gguf` path)
- **CLI**:
  ```bash
  # Estimate a Hugging Face Hub model
  uv run gbt mem google/gemma-3-4b-it --ctx 8192 --gpu-memory 24GiB

  # Estimate a local GGUF + LoRA adapter
  uv run gbt mem ~/models/gemma-3-4b-q4_k_m.gguf --ctx 16384 --lora ~/loras/adapter.gguf

  # Estimate a saved endpoint and persist est_mem_gb
  uv run gbt mem gemma-3-4b-q4_k_m --json
  ```
