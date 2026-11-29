# Architecture & Isolation

## System Overview

```text
  host (macOS / Linux)                             Hardened Docker containers (RAM / CPU / PID capped)
 ┌──────────────────────────────┐  docker exec  ┌──────────────────────────────────────────────────────────────┐
 │ gbt  (stdlib curses TUI/CLI) │ ────────────▶ │ gbench --remote-endpoint http://host.docker.internal:8080/v1 │
 │  endpoints · LoRAs · sweeps  │               │   /opt/gbench   gbench + eval extras (gbtui-gbench:v3)       │
 │  Harness Lens · diagnostics  │ ◀──────────── │   /work         ← ~/.cache/gbench-tui/work (HF cache + runs) │
 │  distill · Pareto leaderboard│    results    │   hardened      --read-only · --cap-drop=ALL · non-root      │
 └──────────────┬───────────────┘               └──────────────────────────────────┬───────────────────────────┘
                │  + Harbor agentic trials (Pi / OpenCode / Hermes / …)            │ host-gateway
                ▼  auto-starts on demand                                           │
        llama-server (Metal/CUDA) + --lora-scaled ◀────────────────────────────────┘
        or Ollama / LM Studio / vLLM / any OpenAI-compatible /v1 server
```

---

## Docker Isolation & Memory Guards

- **gbench never runs on the host.** `gbt setup --profile llm` builds `gbtui-gbench:v3` (`python:3.12-slim`) with `gbench` from a pinned checkout + eval extras + tokenizer stack (no torch) in `/opt/gbench`, and dumps the suite catalog in an offline (`--network=none`) container.
- **One fresh, hardened container per gbench run**:
  - Explicit RAM cap (4 GB default, no swap), CPU cap (half cores, max 6), `--pids-limit 256`
  - `--read-only` rootfs (writable `/tmp` tmpfs), `--cap-drop=ALL`, `--security-opt no-new-privileges:true`, non-root host `UID:GID`
  - Only `~/.cache/gbench-tui/work` mounted at `/work` (never `$HOME`, never `docker.sock`); custom plugin folders are mounted read-only
  - Catalog refreshes and Parquet conversions run with `--network=none`
  - Every container is removed on completion, failure, or cancellation; orphans can be cleaned with `gbt prune`
- **Harbor task isolation**: Harbor runs isolated per-task Docker containers against the endpoint via `host.docker.internal`, while `gbt` captures ATIF trajectories, token usage, KV cache hit rates, and `normal` vs `code_mode` tool-call breakdowns.
- **Host memory guard & run lock**: before starting a container or `llama-server`, `gbt` checks available RAM (refusing if free RAM would fall below `min_free_gb`, default 4 GB), estimates GGUF + LoRA + KV-cache footprint, and enforces one active run at a time via a lock file.
- **Scoring fidelity**: `gbt` does not alter `gbench` or `Harbor` scoring — numbers, statuses, and per-sample verdicts are reported unchanged.

---

## Local Directories

| Path | Env override | Contents |
|---|---|---|
| `~/.config/gbench-tui/` | `GBTUI_HOME` | `config.json` (endpoints, settings, plugin dirs), `plugins/` |
| `~/.cache/gbench-tui/` | `GBTUI_CACHE` | `work/` (Docker mount & HF cache), `loras/` (downloaded `harness-hub` GGUF LoRAs), `play/pi/` (isolated Pi `models.json`) |
| `~/.local/share/gbench-tui/results/` | `results_dir` in config | Per-run folders (`<run_id>/`), `leaderboard.md/.html/.json`, `report.md/.html` |

---

## Module Map

```text
src/gbtui/
├── cli.py              CLI entrypoint (`gbt`, `gbtui`, `gbench-tui`)
├── tui.py              App coordinator composing modular screen mixins
├── screens/            Modular TUI screens (home, endpoints, run, results, compare,
│                       leaderboard, harness_lens, suites, metrics, export, system, common)
├── theme.py            17 WCAG-contrast palettes (incl. Antigravity Orbital) + animations
├── ui.py               Zero-dep curses primitives, live-preview modals & pair-table guard
├── config.py           Settings, endpoints, LoRA metadata & saved evaluation presets
├── gguf_meta.py        Pure-stdlib binary GGUF v2/v3 header parser
├── harness_hub.py      Zero-dep Hugging Face harness-hub LoRA browser & downloader
├── servers.py          llama-server lifecycle (--lora-scaled), RAM estimation & auto-discovery
├── sandbox.py          Hardened Docker container builder, runner & orphan pruning
├── installer.py        Modular setup engine (`llm` | `agents` | `full`)
├── plugins.py          Custom gbench evaluation plugin discovery & read-only mounts
├── runner.py           gbench execution, progress parsing, Quant Sweeps & lock management
├── harbor_runner.py    Harbor execution, ATIF trajectory parsing & Code Mode telemetry
├── harness_lens.py     Harness profiles, system prompt loader & interactive Play launcher
├── results.py          Result parsing, Failure Taxonomy, Token Economy & history notes
├── compare.py          Sample-by-sample A vs B diff & regression engine
├── leaderboard.py      TUI/Markdown/JSON + offline SVG/JS Pareto & Matrix HTML dashboard
├── report.py           Comparative Markdown & HTML model-card report generator
├── export.py           HF Dataset export + Unsloth / HF TRL Knowledge Distillation exporter
├── metrics.py          Metric formulas, scoring protocols & quantization bpw reference
└── notify.py           Native macOS / Linux desktop & terminal bell notifications
```
