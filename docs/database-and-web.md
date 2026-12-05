# SQLite Database (`gbench_results.db`) & Offline Web Dashboards

`gbench-tui` combines a portable, zero-dependency **SQLite database** (`gbench_results.db`) with two self-contained offline web dashboards (**`leaderboard.html`** and **`results.html`**).

`gbench_results.db` is a standard SQLite file — query it directly via `gbt db query "<SQL>" --json`, MCP `query_results_db`, `sqlite3`, DuckDB, or any SQLite viewer.

---

## 1. SQLite Results Database (`gbench_results.db`)

Syncing (`S` from Home, `g` → `S`, or `uv run gbt db sync`) indexes every local `gbench` run, every per-benchmark score/perf metric, and the official `gbench` per-benchmark metric catalog into `<results_dir>/gbench_results.db`.

### Relational Schema Diagram

<p align="center">
  <img src="../assets/db-schema.png" alt="gbench_results.db Relational Database Schema" width="100%" />
</p>

### Entity-Relationship Summary

- **`runs` (1) ───< (0..N) `scores`** via `FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE`. Deleting a run automatically cascades and cleans all its associated score rows.
- **`benchmarks` (1) - - -< (0..N) `scores`** logically links each scored `suite` to its official `gbench` pillar, exact metric formula, requirements (`sandbox`, `tool calls`, etc.), and Python source file.
- **`v_leaderboard` (SQL VIEW)** joins `scores` with `runs`, keeping only non-failed (`ok` / `unknown`) runs and selecting the **latest** run (`MAX(started)`) per `(source, base_model, quant, adapter, suite)`.
- **`v_model_summary` (SQL VIEW)** aggregates `v_leaderboard` by `(source, base_model, quant, adapter)` to compute `mean_pct`, `n_benchmarks`, `decode_tok_s`, `ttft_ms`, `est_mem_gb`, `quant_bits`, and `latest_run`.
- **Indexes**:
  - `idx_scores_suite` on `scores(suite)` — fast per-benchmark lookups and joins with `benchmarks`
  - `idx_scores_model` on `scores(base_model, quant, adapter)` — fast model/LoRA filtering and `v_leaderboard` resolution
  - `idx_runs_model` on `runs(base_model, quant, adapter)` — fast run history queries per variant

### Detailed Table & View Reference

#### `runs` (Table — `PK: run_id`)

| Column | Type | Constraint / Index | Description |
|---|---|---|---|
| `run_id` | `TEXT` | `PRIMARY KEY` | Unique run directory identifier (`<YYYYMMDD-HHMMSS>-<model>-<tier>`) |
| `source` | `TEXT` | `NOT NULL DEFAULT 'local'` | `'local'` for host runs or `'reference'` when merged from a community Reference DB |
| `timestamp` | `TEXT` | | Human-readable run timestamp (`YYYY-MM-DD HH:MM`) |
| `started` | `REAL` | | Unix epoch seconds used for chronological ordering & latest-run selection |
| `duration_s` | `REAL` | | Total elapsed run time in seconds |
| `model` | `TEXT` | | Full display model label |
| `base_model` | `TEXT` | `idx_runs_model` | Canonical base model name (quant & adapter suffixes stripped) |
| `quant` | `TEXT` | `idx_runs_model` | Quantization tag (`Q4_K_M`, `Q8_0`, `NVFP4`, `BF16`, …) |
| `quant_bits` | `REAL` | | Effective bits-per-weight (`4.85`, `8.5`, `4.25`, …) for quantization plots |
| `adapter` | `TEXT` | `idx_runs_model` | LoRA adapter label (`''` for base weights) |
| `lora_scale` | `REAL` | | `--lora-scaled` weight multiplier (e.g. `0.0`, `0.5`, `0.75`, `1.0`, `1.25`) |
| `est_mem_gb` | `REAL` | | Cached `hf-mem` estimated total memory footprint in GiB |
| `tier` | `TEXT` | | `gbench` tier (`evals`, `golden`, `perf`, `quality`, `preflight`) |
| `status` | `TEXT` | | Run status (`ok`, `failed`, `cancelled`, `unknown`) |
| `gbench_version` | `TEXT` | | Installed `gbench` version string |
| `gbench_commit` | `TEXT` | | Exact `gbench` git commit recorded in the run metadata |
| `notes` | `TEXT` | | Free-text run notes |
| `tags_json` | `TEXT` | | JSON array of native `gbench --tags` (e.g. `["lora:math", "backend:mlx"]`) |

#### `scores` (Table — `PK: (run_id, kind, suite)`)

| Column | Type | Constraint / Index | Description |
|---|---|---|---|
| `run_id` | `TEXT` | `PK · FK → runs.run_id (CASCADE)` | Parent run ID |
| `kind` | `TEXT` | `PK · NOT NULL` | Score category (`eval`, `golden`, `perf`, `quality`) |
| `suite` | `TEXT` | `PK · idx_scores_suite` | Benchmark or metric name (`gsm8k`, `cruxeval`, `decode tok/s`, …) |
| `source` | `TEXT` | `NOT NULL DEFAULT 'local'` | `'local'` or `'reference'` |
| `model`, `base_model`, `quant`, `adapter` | `TEXT` | `idx_scores_model` | Denormalized variant identifiers for fast grouping |
| `pillar` | `TEXT` | | Official `gbench` pillar (`CODING & ALGORITHMIC DESIGN`, etc.) |
| `metric_tag` / `metric_full` | `TEXT` | | Exact official `gbench` scoring metric tag & full definition |
| `value` | `REAL` | | Verbatim numeric score reported by `gbench` |
| `unit` | `TEXT` | | Unit (`%`, `tok/s`, `ms`, etc.) |
| `n` / `correct` | `INTEGER` | | Evaluated sample count and passing count |
| `status` | `TEXT` | | Per-suite completion status |
| `comparable` | `INTEGER` | | `1` if `gbench` marks this score comparable, `0` otherwise |
| `scaffold_id` | `TEXT` | | `gbench` scaffold fingerprint hash |

#### `benchmarks` (Table — `PK: suite`)

| Column | Type | Constraint | Description |
|---|---|---|---|
| `suite` | `TEXT` | `PRIMARY KEY` | Official `gbench` suite name |
| `pillar` | `TEXT` | | Official `gbench` pillar |
| `metric_tag` | `TEXT` | | Short official metric tag (`pass@1`, `exact_match`, `strict_acc`, …) |
| `metric_full` | `TEXT` | | Full metric description extracted via AST from installed `gbench` |
| `needs` | `TEXT` | | Comma-separated prerequisites (`sandbox`, `tool calls`, `docker net`) |
| `source_file` | `TEXT` | | Relative Python file inside `gbench` defining the suite |

#### Derived Views (`v_leaderboard` & `v_model_summary`)

| View | Purpose |
|---|---|
| `v_leaderboard` | Latest non-failed score per `(source, base_model, quant, adapter, suite)` joined with `runs` (`est_mem_gb`, `quant_bits`, `updated_at`) |
| `v_model_summary` | Aggregated model ranking (`mean_pct`, `n_benchmarks`, `decode_tok_s`, `ttft_ms`, `est_mem_gb`, `quant_bits`, `latest_run`) |

### Reference Community DB (`reference_db`)

Compare your local runs side-by-side against a shared team or community SQLite database without mixing sources:

1. Configure `reference_db` in **`s · Settings`** (or pass `--reference-db /path/to/community.db` to `gbt db sync`).
2. `gbt db sync` merges reference rows with `source = 'reference'` alongside your `source = 'local'` rows.
3. Both `v_leaderboard` and `v_model_summary` preserve `source` so you can filter or compare by `source` in any SQL query.

---

## 2. Querying `gbench_results.db` & SQL Analytical Recipes

Run any SQL recipe below via `gbt db query "<SQL>" --json`, MCP `query_results_db`, `sqlite3`, or DuckDB:

```bash
gbt db sync --json
gbt db query "SELECT base_model, quant, adapter, mean_pct, est_mem_gb FROM v_model_summary ORDER BY mean_pct DESC" --json
gbt db export-submission -o ./community-submission --json
```

> **Tip**: Because SQLite lets you compute **derived columns** directly inside `SELECT ... AS <new_col>`, you can create custom labels (`model_variant`), efficiency ratios (`score_per_gib`), deltas (`delta_pct`), and backend tags (`MLX` vs `GGUF`) on the fly without modifying the underlying database!

### Recipe 1 — Model Ranking Bar Chart with Derived `model_variant` & `score_per_gib`

Creates two handy derived columns: a readable `model_variant` label and `score_per_gib` (accuracy points per GiB of `hf-mem` footprint).

```sql
SELECT
  base_model || ' [' || COALESCE(NULLIF(quant, ''), 'default') || ' · ' || adapter || ']' AS model_variant,
  adapter,
  mean_pct,
  est_mem_gb,
  ROUND(mean_pct / NULLIF(est_mem_gb, 0), 2) AS score_per_gib,
  n_benchmarks
FROM v_model_summary
WHERE mean_pct IS NOT NULL
ORDER BY mean_pct DESC;
```


### Recipe 2 — Memory vs Score Pareto Scatter Plot (`hf-mem` GiB vs `mean_pct`)

```sql
SELECT
  base_model || ' (' || COALESCE(quant, 'base') || ')' AS label,
  est_mem_gb,
  mean_pct,
  COALESCE(NULLIF(quant, ''), 'unspecified') AS quant_group,
  adapter
FROM v_model_summary
WHERE est_mem_gb IS NOT NULL AND mean_pct IS NOT NULL
ORDER BY est_mem_gb ASC;
```


### Recipe 3 — Speed vs Quality Scatter Plot (`decode_tok_s` vs `mean_pct`)

```sql
SELECT
  base_model || ' · ' || adapter AS model_label,
  decode_tok_s,
  ttft_ms,
  mean_pct,
  ROUND(mean_pct * decode_tok_s / 100.0, 1) AS quality_weighted_tps,
  base_model
FROM v_model_summary
WHERE decode_tok_s IS NOT NULL AND mean_pct IS NOT NULL;
```


### Recipe 4 — Base vs LoRA Delta Chart (Derived `delta_pct` & `verdict` Columns)

Computes the exact gain or regression of every LoRA adapter against its matching Base model on every shared benchmark:

```sql
SELECT
  l.base_model,
  l.adapter AS lora_adapter,
  l.suite,
  ROUND(b.value, 2) AS base_pct,
  ROUND(l.value, 2) AS lora_pct,
  ROUND(l.value - b.value, 2) AS delta_pct,
  CASE
    WHEN l.value - b.value > 0.5 THEN 'improved'
    WHEN l.value - b.value < -0.5 THEN 'regressed'
    ELSE 'neutral'
  END AS verdict
FROM v_leaderboard l
JOIN v_leaderboard b
  ON LOWER(l.base_model) = LOWER(b.base_model)
  AND COALESCE(l.quant, '') = COALESCE(b.quant, '')
  AND l.suite = b.suite
  AND l.source = b.source
WHERE l.adapter != 'base'
  AND b.adapter = 'base'
  AND l.unit = '%'
ORDER BY delta_pct DESC;
```


### Recipe 5 — LoRA Scale Arena Curve (`lora_scale` vs `avg_pct`)

Visualizes how capability changes across scales (`0.0 → 0.5 → 0.75 → 1.0 → 1.25`) from a **3 · Arena → LoRA Scale Arena** sweep:

```sql
SELECT
  COALESCE(r.lora_scale, 0.0) AS scale,
  s.suite,
  ROUND(AVG(s.value), 2) AS avg_pct,
  COUNT(*) AS runs_n
FROM runs r
JOIN scores s ON s.run_id = r.run_id
WHERE s.unit = '%' AND r.status = 'ok'
GROUP BY COALESCE(r.lora_scale, 0.0), s.suite
ORDER BY scale ASC;
```


### Recipe 6 — Score Breakdown by Official `gbench` Pillar

```sql
SELECT
  COALESCE(NULLIF(pillar, ''), 'Other') AS pillar,
  base_model || ' [' || adapter || ']' AS model_variant,
  ROUND(AVG(value), 2) AS pillar_mean_pct,
  COUNT(*) AS suites_count
FROM v_leaderboard
WHERE unit = '%'
GROUP BY pillar, model_variant
ORDER BY pillar, pillar_mean_pct DESC;
```


### Recipe 7 — MLX vs GGUF Backend Comparison (Derived `backend` Column)

Uses `tags_json` (`backend:mlx`) and model naming to classify Apple Silicon MLX runs against GGUF / llama.cpp runs:

```sql
SELECT
  CASE
    WHEN r.tags_json LIKE '%backend:mlx%' OR LOWER(r.model) LIKE '%mlx%' THEN 'Apple MLX'
    ELSE 'GGUF / Standard'
  END AS backend,
  r.base_model,
  ROUND(AVG(CASE WHEN s.unit = '%' THEN s.value END), 2) AS mean_pct,
  ROUND(AVG(CASE WHEN s.suite = 'decode tok/s' THEN s.value END), 1) AS avg_tok_s,
  COUNT(DISTINCT r.run_id) AS runs_n
FROM runs r
JOIN scores s ON s.run_id = r.run_id
WHERE r.status = 'ok'
GROUP BY backend, r.base_model
ORDER BY mean_pct DESC;
```


### Recipe 8 — Chronological Run Progress Timeline

```sql
SELECT
  r.timestamp,
  r.base_model || ' (' || COALESCE(NULLIF(r.adapter, ''), 'base') || ')' AS model_label,
  r.tier,
  ROUND(AVG(CASE WHEN s.unit = '%' THEN s.value END), 2) AS run_mean_pct,
  ROUND(r.duration_s, 1) AS duration_s
FROM runs r
JOIN scores s ON s.run_id = r.run_id
WHERE r.status = 'ok' AND s.unit = '%'
GROUP BY r.run_id
ORDER BY r.started ASC;
```


### Recipe 9 — Local vs Community Reference DB Comparison

```sql
SELECT
  base_model,
  source,
  ROUND(MAX(mean_pct), 2) AS best_mean_pct,
  MIN(est_mem_gb) AS min_mem_gib
FROM v_model_summary
WHERE mean_pct IS NOT NULL
GROUP BY base_model, source
ORDER BY best_mean_pct DESC;
```

---

## 3. Offline Web Dashboards (`leaderboard.html` & `results.html`) & `gbench web`

Both HTML dashboards are **100% self-contained single files** (including the embedded `gbench-tui` logo, unified Dark/Light theme synced via `localStorage`, and direct links to each other and `docs/index.html`):

- **`leaderboard.html`** (`6 · Leaderboard` → `o` or `uv run gbt leaderboard --write`):
  - **Top-3 Podium Spotlight**, **Interactive SVG Radar Chart** (`Top 5` / `All` / `None`, Benchmarks or `gbench` Pillars), **Scatter / Pareto Frontier Plot** (toggleable labels, shaded Pareto zone), **Heatmap Rankings Table** (sticky Model column, click-any-row **Model Breakdown Drawer**), and **CSV Export**.
- **`results.html`** (`5 · Results` → `o` or `uv run gbt results-web --open`):
  - **Gradient Score Timeline** with selected-run highlight halo, **Run Detail Inspector** with **Copy CLI**, visual score bars with exact `gbench` metric tooltips, **Trace Inspector** (`All / Passed / Failed` tabs, suite filter, search, `Expand / Collapse`), and **Compare A vs B** diff with win/regression summary.
- **`gbench web`** (`W` or `uv run gbt web`): launches `gbench`'s official FastAPI server (requires `uv sync --extra web`).

---

## 4. Shared Community Results Hub on Hugging Face Spaces (Design & Benefits)

Because `gbench_results.db`, `leaderboard.html`, and `results.html` are 100% self-contained artifacts (and `gbt db export-submission` produces secret-redacted, trace-free bundles with verbatim `gbench` metadata), teams or the open-source community can host a **Shared Results Hub** as a lightweight **Static Hugging Face Space** — with zero database server or third-party web framework required.

### Shared HF Space Architecture

```mermaid
flowchart LR
    subgraph Contributors["Local Machines (Apple Silicon · CUDA · ROCm)"]
        U1["Developer A<br/>(Ollama MLX / GGUF)"]
        U2["Fine-Tuner B<br/>(llama.cpp + LoRA Arena)"]
        U3["Lab / CI C<br/>(vLLM · H100 / RTX)"]
    end

    subgraph Export["Privacy-Safe Submission"]
        SUB["gbt db export-submission<br/>• redact_secrets()<br/>• strips sample_traces<br/>• keeps scaffold_id &amp; gbench_commit"]
    end

    subgraph Hub["Shared Hugging Face Space (Static Hub)"]
        MERGE["Automated Merge (gbt db sync)"]
        CDB["Community gbench_results.db<br/>(SQLite + v_leaderboard + v_model_summary)"]
        STATIC["Static Dashboards<br/>• leaderboard.html (Radar + Pareto)<br/>• results.html (Timeline + Scores)"]
    end

    subgraph Consumers["Local Users & Coding Agents"]
        REF["gbt db sync --reference-db community.db<br/>(source = 'local' vs 'reference')"]
        AG["agy / Claude Code / OpenCode<br/>(MCP query_results_db &amp; gbt recommend)"]
    end

    U1 --> SUB
    U2 --> SUB
    U3 --> SUB
    SUB -->|"PR / HF Upload"| MERGE
    MERGE --> CDB
    MERGE --> STATIC
    CDB -->|"download as reference_db"| REF
    REF --> AG
```

### Key Benefits

| Benefit | Why It Matters |
|---|---|
| **Apples-to-Apples Local vs Community Baselines** | Every score preserves `gbench`'s native `scaffold_id` and `gbench_commit`. Attaching the shared DB via `reference_db` lets you compare `source = 'local'` against `source = 'reference'` side-by-side to immediately spot serving bugs, chat-template regressions, or quantization loss. |
| **Cross-Hardware & Backend Visibility** | Pool real measured `decode tok/s`, `TTFT`, `hf-mem` GiB footprints, and accuracy across Apple Silicon MLX, `llama.cpp` GGUF, Docker Model Runner, and CUDA/vLLM GPUs — giving everyone a true multi-hardware Pareto frontier without owning every GPU. |
| **Zero-Download Pre-Eval Decisions for Agents** | Before pulling a 30 GB model or spending GPU hours, coding agents (`agy`, Claude Code, OpenCode) can query the community `reference_db` via `gbt db query` or MCP `query_results_db` to shortlist candidates that already score well on the target pillar and fit local memory. |
| **Shared LoRA & Harness-Adapter Benchmarks** | Fine-tuners publishing coding-agent LoRAs (`opencode-lora`, `pi-lora`, `hermes-lora`, scale sweeps `0.0 → 1.25`) can share reproducible Base vs LoRA deltas on identical `gbench` suites alongside Harness Lens profiles. |
| **Privacy-Preserving & Verifiable by Design** | `gbt db export-submission` strips raw `sample_traces` and runs every file through `gbench.utils.redaction.redact_secrets()`, so API keys, host paths, and private prompts never leave the contributor's machine while verbatim `gbench` provenance remains intact. |
| **Zero-Server Static Hosting** | Because `leaderboard.html` and `results.html` are single-file offline dashboards and `gbench_results.db` is a portable SQLite artifact, the Space can run as a free **Static Hugging Face Space** with zero backend maintenance or runtime dependencies. |

### How Contributors & Consumers Interact with It

```bash
# 1. Contributor: export a secret-redacted submission bundle (no raw traces or API keys)
gbt db export-submission -o ./my-submission --json

# 2. Hub maintainer / CI: rebuild the shared SQLite DB + static HTML dashboards
gbt db sync --results-dir ./community-submissions --out ./space/gbench_results.db
gbt leaderboard --results-dir ./community-submissions --write
gbt results-web --results-dir ./community-submissions --no-traces

# 3. Any user or agent: attach the community DB read-only alongside local runs
gbt db sync --reference-db ./community_gbench_results.db --json
gbt db query "SELECT base_model, source, ROUND(MAX(mean_pct), 2) AS best_pct FROM v_model_summary GROUP BY base_model, source ORDER BY best_pct DESC" --json
```
