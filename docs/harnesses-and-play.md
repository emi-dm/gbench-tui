# Harnesses & Interactive Play

`gbt` includes **Harness Lens** (inspired by [`harness-hub/harness-lens`](https://huggingface.co/spaces/harness-hub/harness-lens)) to dissect coding-agent harnesses side-by-side and an interactive **Play** launcher (`gbt play`) to chat with any configured endpoint + LoRA inside the real harness CLI.

---

## Harness Lens (`gbt lens`)

Inspect prompt anatomy, tool surface, edit strategy, Code Mode support, and compaction across 6 harnesses (`pi`, `opencode`, `hermes`, `claude-code`, `openhands`, `aider`):

```bash
gbt lens                        # list all 6 profiled harnesses and CLI install status
gbt lens hermes                 # detailed profile of one harness
gbt lens hermes --prompt        # full system prompt (live-captured Harbor trajectory or reference)
gbt lens --compare pi hermes    # side-by-side comparison
```

In the TUI: **`7` Harness Lens** (`c` compare, `p` system prompt with XML highlighting, `L` launch Play).

---

## Interactive Play (`gbt play`)

Launch any harness against any endpoint in `gbt endpoints` (starting or restarting `llama-server` automatically for local GGUFs):

```bash
gbt play <endpoint> --harness hermes
gbt play <endpoint> --harness pi
gbt play <endpoint> --harness opencode
gbt play <endpoint> --harness claude-code
gbt play <endpoint> --harness aider
gbt play <endpoint> --harness openhands
```

If `<endpoint>` is omitted, `gbt play` uses your active endpoint. If a harness CLI is not installed locally, `gbt play` falls back to a built-in interactive REPL framed with that harness's system prompt so you can still test the model immediately.

### How each native harness connects

`gbt` isolates playground configuration so it **never modifies** your `~/.hermes`, `~/.pi`, or `~/.config/opencode` user files:

| Harness | Command launched | How it connects to the endpoint | Notes / Caveats |
|---|---|---|---|
| **Hermes** (`hermes`) | `hermes chat --cli --provider custom --base-url <url> --model <model>` (+ `--api-key` if set, masked in output) | OpenAI-compatible `/v1` via Hermes's `custom` provider. | Uses `--cli` (classic interface) because Hermes's fullscreen TUI rejects `--base-url` / `--api-key`. Requires ≥64K context window. |
| **Pi** (`pi`) | `pi --provider gbtui --model <model> --offline` | Writes an isolated `models.json` under `~/.cache/gbench-tui/play/pi/` (`0600`) and sets `PI_CODING_AGENT_DIR` + `PI_OFFLINE=1`. | Works at ≥32K context; does not touch `~/.pi/agent`. |
| **OpenCode** (`opencode`) | `opencode --standalone` | Injects the `local` (`@ai-sdk/openai-compatible`) provider and `"model": "local/<model>"` via `OPENCODE_CONFIG_CONTENT` on a private standalone server. | Opens the full OpenCode TUI with your endpoint model pre-selected. |
| **Claude Code** (`claude-code`) | `claude --model <model>` | Sets `ANTHROPIC_BASE_URL` (endpoint URL without `/v1`), `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_MODEL` / `ANTHROPIC_DEFAULT_*`, and `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`. | Speaks **Anthropic Messages API (`/v1/messages`)** — works natively with `llama-server` and Anthropic-compatible servers, not OpenAI-only servers. |
| **OpenHands** (`openhands`) | `openhands` | Sets `LLM_MODEL=openai/<model>`, `LLM_BASE_URL`, and `LLM_API_KEY`. | OpenAI-compatible `/v1`. |
| **Aider** (`aider`) | `aider --model openai/<model> --openai-api-base <url> --openai-api-key ***` | Direct CLI flags + `OPENAI_*` env vars. | Works at ≥32K context. |

---

## Context Window Auto-Adjustment & Override

Interactive Play serves a single user. When a harness requires more context per request (`min_ctx`) than a local `llama-server` slot currently provides (`ctx / parallel`), `gbt play` temporarily restarts `llama-server` with **1 slot × `max(ctx, min_ctx)`** (for example, `65,536` × 1 slot instead of `65,536` / 2 slots = 32K) and prints a notice.

You can also override the context window for a single session or benchmark without touching your saved endpoint in `config.json`:

- **CLI**: `gbt play <endpoint> --harness opencode --ctx 131072` or `gbt run --preset smoke --ctx 32768`
- **TUI**:
  - **`7` Harness Lens → `L` (Play)**: prompts for a context window (`Auto`, `16K`, `32K`, `64K`, `128K`, or `Custom…`) before launching.
  - **`2` Run**: set **Context override** (`0` = endpoint default); the live RAM estimate updates immediately.

- Your saved endpoint configuration in `config.json` is **not** modified.
- The next `gbench` evaluation run will start `llama-server` again with your saved `ctx` and `parallel` slot count.
- For external/remote endpoints not managed by `gbt`, `--ctx` updates the context window reported to the harness (`models.json` / `OPENCODE_CONFIG_CONTENT`).
