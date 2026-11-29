# Endpoints & LoRAs

An **endpoint** in `gbt` is any OpenAI-compatible `/v1` server (`http://host:port/v1`). An endpoint can either point to an external server or reference a local `.gguf` file (plus an optional LoRA `.gguf`), in which case `gbt` starts and stops `llama-server` on demand.

---

## Adding Endpoints

### Auto-discover running local servers
Scans common localhost ports in parallel (Ollama `:11434`, LM Studio `:1234`, `llama-server :8080`, vLLM `:8000`):

```bash
gbt discover          # preview running servers
gbt discover --add    # save discovered servers to config.json
```

In the TUI: **`1` Endpoints → `D`**.

### Import local GGUF folders
`gbt` includes a pure-stdlib binary **GGUF v2/v3 header parser** ([`gguf_meta.py`](../src/gbtui/gguf_meta.py)) that reads architecture, parameter count, native context length, quantization (`general.file_type`), and LoRA markers (`general.type == "adapter"` / `adapter.type == "lora"`) directly from the file headers without loading weights:

```bash
gbt import-gguf ~/models --recursive          # inspect base models and LoRA adapters
gbt import-gguf ~/models --recursive --add    # add base models as endpoints
```

In the TUI: **`1` Endpoints → `F`** (folder) or **`g`** (single GGUF).

### Manage & probe endpoints

```bash
gbt endpoints                  # list endpoints (URL, quant, adapter, ctx) + live health probe
gbt serve <endpoint>           # start llama-server for a GGUF (+ optional LoRA)
gbt serve <endpoint> --stop    # stop llama-server
```

---

## How LoRA Adapters Work

LoRA adapters are **not merged into a new GGUF on disk**. When an endpoint has a `lora` path configured, `gbt` launches `llama-server` with the base model and applies the adapter dynamically in memory:

- Default scale (`1.0`): `llama-server -m <base.gguf> --lora <adapter.gguf> …`
- Custom scale: `llama-server -m <base.gguf> --lora-scaled <adapter.gguf> <scale> …`

Multiple LoRA endpoints (for example `pi-lora`, `opencode-lora`, `hermes-lora`, `seccodeplt-lora`) share the same base `.gguf` on disk. Switching endpoints automatically restarts `llama-server` with the requested adapter.

### Compatibility & base model matching

- **Different architecture or tensor dimensions**: `llama-server` refuses to start and reports an incompatible tensor/shape error.
- **Same architecture and dimensions, different checkpoint** (e.g. Base vs Instruct of the same size): `llama-server` will load the LoRA without error, but output quality will degrade because the deltas were trained against different weights. Always pair a LoRA with the exact base checkpoint it was trained on.
- **Metadata**: GGUF LoRAs record `general.architecture`, `general.type = "adapter"`, and `adapter.type = "lora"` in the header; Hugging Face PEFT adapters record `base_model_name_or_path` in `adapter_config.json` and `base_model:<repo>` in Hub tags.

---

## Downloading LoRAs from `harness-hub`

`gbt` can browse and download pre-converted GGUF LoRAs from [`huggingface.co/harness-hub`](https://huggingface.co/harness-hub) and attach them to an existing base endpoint:

```bash
# List adapters compatible with a base model
gbt loras --base LFM3-1.7B

# Filter by target harness
gbt loras --base LFM3-1.7B --harness hermes

# Download to ~/.cache/gbench-tui/loras/ and create a linked endpoint
gbt loras --base LFM3-1.7B \
  --download harness-hub/LFM3-1.7B-hermes-GGUF \
  --attach lfm3-1.7b
```

In the TUI: **`1` Endpoints → `l`** (pick a local LoRA) or **`h`** (browse `harness-hub`).

---

## Memory Guard & Context Window

Before starting `llama-server`, `gbt` estimates total RAM usage (`GGUF + LoRA + KV cache + overhead`) and refuses to launch if free host RAM would drop below `min_free_gb` (default **4 GB**, configurable in Settings).

For agentic coding harnesses (`pi`, `opencode`, `hermes`, `claude-code`, `openhands`), aim for at least **32K–64K** context per slot (`ctx / parallel`). See [Harnesses & Interactive Play](harnesses-and-play.md#context-window-auto-adjustment) for how `gbt play` adjusts slots automatically.
