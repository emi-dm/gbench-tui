# Benchmarks, Per-Benchmark Metrics & Comparison

`gbench-tui` delegates 100% of benchmark discovery, execution, scoring, comparability validation, and shard merging directly to your installed `gbench` package.

---

## 1. Execution Tiers & Presets

`gbench` organizes evaluation work into five native tiers, all selectable in **`2 · Run`** or via `gbt run --tier <tier>`:

| Tier | Purpose |
|---|---|
| `golden` | Fast **Golden Set** smoke tasks covering canonical reasoning, math, coding, and instruction checks |
| `evals` | Official `gbench` evaluation suites (e.g. `gsm8k`, `aime25`, `ifeval`, `humaneval`, etc.) |
| `perf` | Inference throughput & latency benchmarks (`decode tok/s`, `TTFT ms`, prompt processing) |
| `quality` | Output quality / coherence checks |
| `preflight` | Lightweight connectivity & endpoint validation before launching long evals |

### Dry Run & Preflight

Inside **`2 · Run`**, before committing to a long evaluation:
- **Dry run** (`--dry-run`): validates the `JobSpec` via `gbench.web.cli_contract.validate_job_spec()` and prints the exact `python -m gbench.cli ...` invocation.
- **Preflight**: verifies that your endpoint responds cleanly and exposes the expected model ID via `gbench.utils.endpoint.verify_endpoint_functional()`.

You can also pass raw `gbench` CLI flags directly through `gbt`:

```bash
uv run gbt run -- --help
```

---

## 2. Live Per-Benchmark Metrics (`8 · Metrics` / `gbt metrics`)

Different benchmarks use different official scoring definitions (exact match, pass@1, strict/loose instruction accuracy, F1, LLM-as-judge, etc.).

`gbtui.metrics` parses the installed `gbench` suite source files via Python's `ast` module to extract each suite's exact `result["metric"]` / `metric_name` string and pillar mapping — so it automatically stays in sync whenever you upgrade `gbench`.

- **In the TUI**: Press `8` (`Metrics`) from Home (or `m` alias).
  - Filter by pillar (`p`), search (`/`), inspect the full metric definition and source file (`Enter`), or open the Tiers & Exit Codes guide (`g`).
- **Via CLI**:
  ```bash
  uv run gbt metrics                  # list all gbench suites & exact metrics
  uv run gbt metrics --pillar Math    # filter by pillar
  uv run gbt metrics --json           # JSON output
  ```

These exact metric tags and full descriptions are also stored in the `benchmarks` and `scores` tables of `gbench_results.db` and shown as tooltips/badges in `leaderboard.html`, `results.html`, and `docs/categories.html`.

### Official `gbench` Categories, Popular Suites, Metrics & Examples

| Category / Pillar | Representative Suites | Exact Metric | Example Task & Quick Command |
|---|---|---|---|
| **CODING & ALGORITHMIC DESIGN** | `cruxeval` ★, `lcb`, `bigcodebench`, `aider_polyglot`, `swe_bench_live` | `pass@1`, calibrated `pass@1`, execution accuracy | Predict program output (`cruxeval`, HTTP-only) or write Python/C++ passing hidden tests (`lcb`/`bigcodebench`, Docker sandbox).<br>`uv run gbt run --tier evals --evals cruxeval --eval-limit 20` |
| **MATHEMATICS & PROOFS** | `gsm8k` ★, `aime`, `amc_aime`, `imo_answer_bench` ★ | Exact numerical / symbolic match (`accuracy`) | Multi-step arithmetic & olympiad math producing an exact final answer.<br>`uv run gbt run --tier evals --evals gsm8k --eval-limit 20` |
| **GENERAL KNOWLEDGE & SCIENTIFIC REASONING** | `mmlu_pro` ★, `gpqa_diamond` ★, `ifeval` ★, `arc_agi` ★, `causalbench` ★ | Multiple-choice accuracy, strict/loose instruction compliance | Graduate science Q&A (`gpqa_diamond`), broad 10-option reasoning (`mmlu_pro`), or constraint following (`ifeval`).<br>`uv run gbt run --tier evals --evals mmlu_pro ifeval --eval-limit 20` |
| **LONG CONTEXT & RETRIEVAL** | `aa_lcr`, `beam_128k`, `ruler` | Retrieval / multi-doc reasoning accuracy | Answer multi-hop questions across 32K–128K token documents.<br>`uv run gbt run --tier evals --evals aa_lcr --eval-limit 10` |
| **TOOL USE & AGENTIC WORKFLOWS** | `bfcl`, `acebench`, `api_bank`, `agent_dojo` | AST / executable function-call accuracy, attack resilience | Choose the right tool schema, emit valid JSON arguments, and handle multi-turn tool replies.<br>`uv run gbt run --tier evals --evals bfcl --eval-limit 20` |
| **MULTIMODAL VISION & GROUNDING** | `mmmu`, `chartqa`, `docvqa`, `ocrbench` | Visual QA accuracy / relaxed accuracy / ANLS | Read charts, scanned documents, or diagrams alongside text questions (requires a vision-capable endpoint).<br>`uv run gbt run --tier evals --evals chartqa --eval-limit 20` |

> **Browse all 91 suites live**: Open **`[h] Docs (web)`** → **Eval Categories** (`categories.html`) or press **`7`** (`Suites`) / **`8`** (`Metrics`) inside `gbt` for every suite's source-extracted description, exact metric, and ready-to-copy CLI example.

---

## 3. Comparing Runs (`d` & `b` / `gbt compare`)

`gbench-tui` uses `gbench`'s native comparison engine (`gbench.web.gcs_sync.GcsSyncManager.compare_runs()`) so you immediately know whether two runs are scientifically comparable:

- **`comparable`**: `True` / `False` as verified by `gbench`.
- **`scaffold_ids`**: Scaffold / harness fingerprints for each run.
- **`divergences`**: Exact list of parameter, version, or prompt-template differences if the runs diverge.
- **Per-benchmark deltas** and **per-sample diff**: counts matched samples, **improvements** (`A` failed → `B` passed), and **regressions** (`A` passed → `B` failed).

### Ways to Compare

- **Compare any two runs**: In `5 · Results`, press `d` and choose Run B (or run `uv run gbt compare <run_a> <run_b>`).
- **1-key Base vs LoRA diff**: In `5 · Results` or `6 · Leaderboard`, highlight a LoRA run/model and press `b` to automatically diff it against its matching Base model run.
- **In the browser**: Open `results.html` (`5 · Results` → `o` or `uv run gbt results-web --open`) and use the built-in **Compare A vs B** panel.

---

## 4. Shard Merge (`M` / `gbt merge`)

If you split a large evaluation across multiple shards (e.g. different GPUs, machines, or subset indices), `gbt` wraps `gbench.merge.merge_runs()` to combine them into a single verified run directory:

- **In the TUI**: In `5 · Results`, mark two or more shard runs with `m`, then press `M` (`Merge`).
- **Via CLI**:
  ```bash
  # Dry-run verification first
  uv run gbt merge ./results/shard-0 ./results/shard-1 --dry-run

  # Merge into a new run directory
  uv run gbt merge ./results/shard-0 ./results/shard-1 -o ./results/merged-run
  ```

---

## 5. Safe `GBENCH_*` Environment Knobs (`g` → `e`)

In **`g · gbench & DB`**, press `e` to view and edit safe, non-secret `GBENCH_*` environment variables (such as concurrency, timeouts, or cache paths). Values are injected into every `python -m gbench.cli` subprocess via `gbench.web.cli_contract.build_subprocess_env()`.

> **Security note**: API keys and secrets are never persisted in `config.json` and are flagged as secret/read-only in the env inspector. Export API keys in your shell environment as usual.
