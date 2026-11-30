# Benchmarks, Sweeps & Leaderboards

`gbt` orchestrates five evaluation tiers across **gbench** (hardened Docker) and **Harbor** (containerized coding-agent trials), then parses every run into diagnostics, A/B comparisons, leaderboards, and reports.

---

## Evaluation Tiers

| Tier | Backend | What it measures |
|---|---|---|
| **Golden Set** (`--tier golden`) | `gbench --golden-only` | 16 deterministic sanity checks: code, math, tool calls, structured JSON, chat-template pairs, translation, safety, knowledge. |
| **Eval suites** (`--tier evals`) | `gbench --evals-only --evals …` | ~90 academic suites across pillars. Laptop-ready (`★`) suites need only the endpoint (`gsm8k`, `ifeval`, `mmlu_pro`, `gpqa_diamond`, `arc_agi`, `causalbench`, `mmlu_redux`, `multilingual_mmlu`, `imo_answer_bench`, `cruxeval`). |
| **Performance** (`--tier perf`) | `gbench --personal` / `--serving-only` | Single-stream decode `tok/s`, output `tok/s`, and TTFT on your hardware. |
| **Preflight** (`--tier preflight`) | `gbench --evals-only --preflight` | Prerequisite verification per suite without sending requests to the model. |
| **Harbor Harness** (`--tier harness`) | `harbor run` | End-to-end coding agent trials (`pi`, `opencode`, `hermes`, `claude-code`, `openhands`, `aider`) on datasets like `terminal-bench@2.0` or `swe-bench-verified`, tracking `% resolved`, tokens, `normal` vs `code_mode` tool calls, KV cache hit %, steps, and tool error rate. |

`--limit N` runs a stratified subset; results record the sample count and the leaderboard displays `(n)` next to every score so smoke tests are never confused with full runs.

For custom suites, see [Custom Benchmarks](custom-benchmarks.md).

---

## Collinear AI CWE-bench 2.0 (Agentic Security)

`cwe-bench@2.0` ([`collinear-ai/cwe-bench`](https://huggingface.co/datasets/collinear-ai/cwe-bench)) is integrated as a native **Harbor** benchmark for evaluating defensive cybersecurity and vulnerability-patching coding agents:

- **Scope**: 100 public real-world open-source repository tasks spanning **91 distinct CWEs** across **8 languages** (Go, Java, JS, TS, C, C++, Python, Rust).
- **Dual-condition binary verifier**: a patch passes (`reward = 1`) only if it **neutralizes the security exploit** AND **passes all functional/regression tests**.
- **Configurable target CWEs (`--cwes`)**: filter any CWE IDs (`79`, `CWE-89`, `cwe22`) or built-in groups (`web`, `injection`, `memory`, `auth`, `crypto`, `deserialization`) via CLI (`--cwes`) or the TUI Run/Matrix screens. Each run records per-CWE accuracy in `cwe_breakdown`, plus `avg_tool_calls` and `avg_tokens`.
- **Prerequisites**: accept the gated dataset terms on Hugging Face and export `HF_TOKEN` (forwarded automatically only for HF-hosted Harbor registries).
- **Scoring**: feeds both the **Agentic Coding Score** (`--domain agentic-coding`) and the **Security** coding dimension (`--domain coding-security`).

### LLM Secure Coding Plugins (`Coding · Security [LLM]`)

In addition to `SecCodePLT` ([`docs/seccodeplt/`](seccodeplt/README.md)), `gbench-tui` ships execution-based plugins for:
- **CodeSecEval** ([`JasonWang1/CodeSecEval`](https://huggingface.co/datasets/JasonWang1/CodeSecEval) — [`docs/codeseceval/`](codeseceval/README.md)): 255 Python tasks across 77 CWEs (`SecEvalBase` + `SecEvalPlus`), measuring `F-Pass@1` & `S-Pass@1` for Secure Code Generation and Insecure Code Repair (`codeseceval`, `codeseceval_plus`, `codeseceval_repair`).
- **CWEval** ([`Co1lin/CWEval`](https://github.com/Co1lin/CWEval) — [`docs/cweval/`](cweval/README.md)): outcome-driven dual-track `pytest` evaluation measuring `func@1`, `sec@1`, and `func-sec@1` simultaneously (`cweval`).

---

## Presets

Presets bundle common evaluation recipes so you can launch them in one command:

| Preset | Purpose |
|---|---|
| `smoke` | Fast Golden Set + small eval sanity check |
| `core` | Core laptop-ready reasoning & instruction suites |
| `coding` | Coding & Math suites (`golden` + `cruxeval` + `gsm8k`) |
| `llm-coding` | Single-turn LLM Coding Score (`cruxeval`; add `seccodeplt` plugin for Security) |
| `agentic-coding` | Multi-turn Agentic Coding Score (`terminal-bench@2.0` + `cwe-bench@2.0`) |
| `cwe-bench` | Collinear AI `cwe-bench@2.0` (Harbor) — filter target CWEs via `--cwes` |
| `quant-shootout` | Balanced quality + speed suite designed for comparing quantizations |
| `harness-smoke` | Quick Harbor coding-agent trial |

```bash
gbt run --preset smoke
gbt run --endpoint lfm3-1.7b-pi-lora --tier harness --harness pi --tool-mode code_mode --limit 2
# Collinear AI CWE-bench 2.0 with configurable target CWEs (IDs or groups: web, injection, memory, auth, crypto)
gbt run --preset cwe-bench --cwes 79 89 22 --limit 4
gbt run --tier harness --harness pi --dataset cwe-bench@2.0 --cwes web --limit 5
```

---

## Overnight Quantization Sweeps

Automatically cycles `llama-server` through multiple endpoints or every `.gguf` in a folder, running the same preset on each:

```bash
gbt sweep --folder ~/models --preset quant-shootout --stop-server
gbt sweep --endpoints lfm3-q4 lfm3-q8 --preset core
```

In the TUI: **`3` Sweep & Matrix**.

---

## Adapter × Harness Matrix (Harbor)

Crosses multiple endpoints (e.g. `base` + LoRA variants) against multiple Harbor harnesses, optionally running both `normal` and `code_mode` tool modes for A/B comparison:

```bash
gbt matrix \
  --endpoints lfm3-1.7b lfm3-1.7b-pi-lora lfm3-1.7b-hermes-lora \
  --harnesses pi opencode hermes \
  --tool-mode both \
  --dataset terminal-bench@2.0 \
  --limit 2 \
  --stop-server
```

---

## Diagnostics, Compare A vs B & Metrics

- **Failure Taxonomy**: automatically classifies failures into `truncated`, `tool_format`, `timeout_error`, and `wrong_answer`.
- **Token Economy**: reports average pass/fail tokens and `gScore / 1k tok`.
- **Harbor Telemetry**: reports `avg_code_mode_calls`, `avg_normal_tool_calls`, KV cache hit %, steps, and tool error rate.
- **Compare A vs B**: sample-by-sample diff showing regressions (`Pass → Fail`), improvements (`Fail → Pass`), and token delta:
  ```bash
  gbt compare <run_a> <run_b>
  ```
- **Metric Formulas**: inspect scoring protocols and quantization `bpw` reference:
  ```bash
  gbt metrics
  gbt metrics gsm8k
  ```

---

## Leaderboards & Reports

Every run updates `~/.local/share/gbench-tui/results/` with:
- `leaderboard.md` & `leaderboard.json`
- `leaderboard.html` — self-contained offline dashboard (inline SVG + vanilla JS, works over `file://`) with 17 themes, Quant/Adapter/Harness filters, **Adapter × Harness Heatmap Matrix**, **Radar / Polar Area**, bar charts, and **Pareto Frontier** scatter plots (`gScore vs decode tok/s`, `vs Size GB/bpw`, `vs gScore/1k tok`).
- `report.md` & `report.html` — comparative reports ready for GitHub, Reddit, or Hugging Face model cards.

```bash
gbt leaderboard                   # regenerate leaderboard.md / .html / .json
gbt leaderboard --comparable      # restrict to matched comparable runs
gbt leaderboard --domain coding           # balanced Coding Score (LLM + Agentic)
gbt leaderboard --domain llm-coding       # single-turn LLM Coding Score
gbt leaderboard --domain agentic-coding   # multi-turn Agentic Coding Score
gbt leaderboard --domain coding-security  # Security coding dimension (SecCodePLT, CWE-bench, CyberSecEval)
gbt report                        # generate report.md & report.html
```

---

## Example Results: LFM3-1.7B on a MacBook

**LFM3-1.7B (`Q8_0`, 1.72 GB GGUF)** served by `llama-server` (Metal, MacBook Pro M4 Pro 64 GB) across `gbench` (isolated 4 GB / 6 CPU Docker containers) and Harbor `terminal-bench` (`ctx 65536`):

### Core LLM Benchmarks & LoRA Regression Check (`gbench`)

| Variant | Golden Set | GSM8K (`n=20`) | IFEval (`n=20`) | Decode speed | TTFT | Notes |
|---|---|---|---|---|---|---|
| `lfm3-1.7b (Q8_0 · base)` | **85.7 %** (12/14) | **70.0 %** (14/20) | **90.0 %** (18/20) | **105.9 tok/s** | **0.33 s** | Zero failures in tool/JSON/code checks |
| `lfm3-1.7b (Q8_0 · pi-lora)` | **85.7 %** (12/14) | – | – | – | – | **0 regression** on Golden Set |
| `lfm3-1.7b (Q8_0 · opencode-lora)` | **85.7 %** (12/14) | – | – | – | – | **0 regression** on Golden Set |

### Agentic Adapter × Harness Matrix & `code_mode` Telemetry (`Harbor · terminal-bench`)

| Adapter | `opencode` (normal) | `pi` (normal) | `pi [code_mode]` |
|---|---|---|---|
| `base` | 451,845 tok · 21.0 tools | 686,292 tok · 35.0 tools | – |
| `opencode-lora` | **20,791 tok · 2.0 tools** *(matched)* | 262,861 tok · 16.0 tools | – |
| `pi-lora` | 772,866 tok · 34.0 tools | **185,387 tok · 14.0 tools** *(matched)* | **48,330 tok · 6.0 tools** (`6.0 code / 0.0 norm`) · **74.2 % KV hit** |

Two takeaways stand out even on a 1.7B model:
1. **Adapter–harness alignment** eliminates wasted tool loops (`pi-lora` on `pi`: `-73 %` tokens vs `base`; `opencode-lora` on `opencode`: `-95 %` tokens vs `base`).
2. Enabling **`code_mode`** on `pi-lora` drops trajectory token burn another **`-74 %`** (`185k → 48k tok`, `14 → 6` tool calls) while maintaining a **`74.2 %` KV cache hit rate**.
