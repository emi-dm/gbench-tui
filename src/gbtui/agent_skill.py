"""Installable Agent Skill (`SKILL.md`) teaching AI coding agents how to use `gbench-tui` (`gbt`).

Supports standard Agent Skills directories:
- Universal (`~/.agents/skills/gbench-tui/SKILL.md`) — Antigravity, Codex, OpenCode, Pi, Hermes
- Claude Code (`~/.claude/skills/gbench-tui/SKILL.md`)
- Cursor (`~/.cursor/skills/gbench-tui/SKILL.md`)
- Current project (`./.agents/skills/gbench-tui/SKILL.md`)
"""
from __future__ import annotations

from pathlib import Path

from . import __version__

SKILL_NAME = "gbench-tui"


def skill_targets(cwd: Path | None = None) -> list[dict]:
    """Return ordered standard installation targets for the `gbench-tui` Agent Skill."""
    home = Path.home()
    proj = (cwd or Path.cwd()).resolve()
    return [
        {
            "key": "agents",
            "label": "Universal Agent Skills (~/.agents/skills)",
            "desc": "Antigravity, OpenCode, Codex, Pi, Hermes & Agent Skills standard (Recommended)",
            "dir": home / ".agents" / "skills" / SKILL_NAME,
        },
        {
            "key": "claude",
            "label": "Claude Code (~/.claude/skills)",
            "desc": "Anthropic Claude Code global skills directory",
            "dir": home / ".claude" / "skills" / SKILL_NAME,
        },
        {
            "key": "cursor",
            "label": "Cursor (~/.cursor/skills)",
            "desc": "Cursor global skills directory",
            "dir": home / ".cursor" / "skills" / SKILL_NAME,
        },
        {
            "key": "project",
            "label": f"Current project ({proj.name}/.agents/skills)",
            "desc": "Workspace-local skill committed or scoped to this repository",
            "dir": proj / ".agents" / "skills" / SKILL_NAME,
        },
    ]


def render_skill_md() -> str:
    """Return the complete `SKILL.md` content for AI agents."""
    return f"""---
name: gbench-tui
description: Operate Google DeepMind's `gbench` via `gbench-tui` (`gbt`, `gbtui`, `gbench-tui`): auto-discover local LLM providers (Ollama MLX/GGUF, Docker Model Runner, llama-server, LM Studio, vLLM), estimate VRAM/RAM with `hf-mem`, run verbatim `gbench` evals/presets/LoRA Arenas, inspect exact per-benchmark metrics, compare runs, merge shards, query SQLite/Datasette, scaffold Hugging Face Spaces, and export Parquet/JSONL datasets.
---

# `gbench-tui` (`gbt`) Agent Skill (v{__version__})

Use this skill whenever the user wants to benchmark, compare, estimate memory for, or analyze local/remote LLMs and LoRA adapters using **`gbench-tui`** (backed directly by Google DeepMind's `gbench`).

## Core Rules

1. **Always keep scores 100% verbatim from `gbench`** — never fabricate, rescale, or invent benchmark scores.
2. **Prefer machine-readable `--json` flags** when inspecting output programmatically (`discover`, `suites`, `metrics`, `runs`, `leaderboard`, `compare`, `hardware`, `mem`, `db sync`, `db query`).
3. **Always run `--dry-run` or `--tier preflight` first** before committing to expensive evaluation suites (especially sandboxed Coding suites like `lcb`, `bigcodebench`, `swe_bench_*` which require a running Docker daemon for code execution).
4. **Never leak API keys** — endpoints reference env var names (`api_key_env`), never literal keys.

## Ways to Invoke `gbench-tui`

All of these run the exact same CLI / TUI entrypoint:
- `gbt` / `gbtui` / `gbench-tui` (when installed globally via `uv tool install .` or inside an activated venv)
- `uv run gbt` (inside the `gbench-tui` repo)
- `python -m gbtui` (direct Python module invocation)
- Running with **no subcommand** launches the interactive curses TUI; passing a subcommand runs non-interactively (ideal for agents).

## Essential Non-Interactive Workflows

### 1. Discover Local Providers, Hardware & GGUFs
```bash
gbt hardware --json                         # host + CUDA/ROCm or Apple Silicon Metal GPU
gbt discover --json                         # Ollama (with MLX vs GGUF runner), Docker Model Runner, llama-server, LM Studio, vLLM
gbt discover --add                          # save discovered endpoints into ~/.config/gbench-tui/config.json
gbt import-gguf ~/models --recursive --add  # scan local .gguf files via binary header
```

### 2. Estimate Inference Memory with `hf-mem` (Zero Weight Download)
```bash
gbt mem google/gemma-3-4b-it --ctx 8192 --gpu-memory 24GiB --json
gbt mem ~/models/model-Q4_K_M.gguf --ctx 16384 --lora ~/loras/a.gguf --json
gbt mem <saved-endpoint-name> --json        # also caches est_mem_gb on the endpoint
```
- **Valid `--kv-cache-dtype` values depend on format**:
  - Safetensors / vLLM: `auto`, `bfloat16`, `float16`, `fp8`, `fp8_e4m3`, `fp8_e5m2`
  - GGUF / llama.cpp: `auto`, `F16`, `BF16`, `F32`, `Q8_0`, `Q4_0`, `Q4_1`, `IQ4_NL`, `Q5_0`, `Q5_1`
  - ONNX: `auto`

### 3. Inspect Catalog & Exact Per-Benchmark Metrics
```bash
gbt suites --json                           # all official gbench suites + pillars + requirements
gbt suites --pillar Coding                  # filter by category (Coding, Math, General Knowledge, Long Context, Tool Use, Multimodal)
gbt suites --golden                         # list the 16 Golden Set tasks
gbt metrics --pillar Math --json            # exact scoring metrics extracted from gbench source
```

### 4. Run `gbench` (`evals` is the Default Tier)
```bash
# Dry-run or preflight first
gbt run --tier evals --evals gsm8k cruxeval --eval-limit 20 --dry-run
gbt run --tier preflight --evals lcb bigcodebench

# Fast local HTTP-only suites (work with Ollama MLX/GGUF, llama.cpp, Docker Model Runner, no Docker needed)
gbt run --endpoint <name> --tier evals --evals gsm8k ifeval mmlu_pro cruxeval --eval-limit 20

# Built-in presets (smoke, core, coding)
gbt run --endpoint <name> --preset smoke

# LoRA run (starts llama-server with --lora / --lora-scaled + tags run with lora:<name>)
gbt run --endpoint <gguf-ep> --lora ~/loras/adapter.gguf --lora-scale 0.75 --preset smoke

# Raw gbench CLI pass-through
gbt run -- --help
```

### 5. Multi-Model & LoRA Scale Arena
```bash
gbt arena --preset smoke --endpoints ep1 ep2 ep3
gbt arena --endpoint <gguf-ep> --lora ~/loras/a.gguf --scales 0.0 0.5 0.75 1.0 1.25 --preset smoke
```

### 6. Inspect Coding-Agent Harnesses & Compatibility (Harness Lens)
```bash
gbt harness-lens list [--sync] --json        # bundled 8 core harnesses or sync all 47 from harness-hub/harness-lens
gbt harness-lens show opencode --json        # all 10 verified dimensions (system_prompt, tools, edit_format, compaction, permissions…)
gbt harness-lens compare opencode pi --json  # side-by-side diff across all 10 dimensions
gbt harness-lens check <endpoint> --evals bfcl lcb --json
```

### 7. Analyze Results, Compare, Merge Shards & Generate Dashboards
```bash
gbt runs --json
gbt compare <run_a> <run_b> --json          # gbench comparability, scaffold_ids, divergences & sample diffs
gbt merge shard-0 shard-1 -o merged --dry-run
gbt leaderboard --write --json              # writes leaderboard.md, leaderboard.json, leaderboard.html (Radar + Pareto)
gbt results-web --open                      # generates offline results.html (Traces + A/B diff)
gbt docs --open                             # generates multi-page offline HTML documentation site
```

### 7. SQLite DB, Datasette + `datasette-charts`, HF Space & Dataset Export
```bash
gbt db sync --json                          # builds/updates gbench_results.db (runs, scores, benchmarks, v_leaderboard, v_model_summary)
gbt db query "SELECT base_model, quant, adapter, mean_pct, est_mem_gb FROM v_model_summary" --json
gbt db explore --port 8001                  # launches Datasette + datasette-charts (requires --extra datasette)
gbt db lite-url https://example.com/gbench_results.db --query leaderboard_summary
gbt db export-submission -o ./submission    # secret-redacted community DB bundle
gbt db init-space -o ./hf-space --title "gbench Results Hub"
gbt export -o ./hf-dataset --format parquet --schema chatml --filter passed
```
"""


def install_skill(target_dir: Path) -> Path:
    """Write `SKILL.md` into `target_dir` and return the created file path."""
    target_dir = Path(target_dir).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)
    skill_file = target_dir / "SKILL.md"
    skill_file.write_text(render_skill_md(), encoding="utf-8")
    return skill_file


def uninstall_skill(target_dir: Path) -> bool:
    """Remove `SKILL.md` from `target_dir` (and `target_dir` if empty). Returns True if removed."""
    target_dir = Path(target_dir).expanduser()
    skill_file = target_dir / "SKILL.md"
    if not skill_file.is_file():
        return False
    skill_file.unlink()
    try:
        target_dir.rmdir()
    except OSError:
        pass
    return True


def installed_targets(cwd: Path | None = None) -> list[dict]:
    """Return subset of standard targets where `SKILL.md` is currently installed."""
    return [t for t in skill_targets(cwd=cwd) if (t["dir"] / "SKILL.md").is_file()]
