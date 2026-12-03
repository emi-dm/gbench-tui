# SQLite Database, Datasette + `datasette-charts`, HF Space & Offline Web Dashboards

`gbench-tui` combines a portable **SQLite database** (`gbench_results.db`), **[Datasette](https://datasette.io/) + [`datasette-charts`](https://charts.datasette.io/)**, one-command **Hugging Face Space** deployment, and two zero-dependency offline web dashboards (**`leaderboard.html`** and **`results.html`**).

---

## 1. SQLite Results Database (`gbench_results.db`)

Syncing (`S` from Home, `g` → `S`, or `uv run gbt db sync`) indexes every local `gbench` run, every per-benchmark score/perf metric, and the official `gbench` per-benchmark metric catalog into `<results_dir>/gbench_results.db`.

### Tables & Views

| Object | Kind | Description |
|---|---|---|
| `runs` | Table | One row per run (`run_id`, `source` = `local` \| `reference`, `timestamp`, `duration_s`, `model`, `base_model`, `quant`, `quant_bits`, `adapter`, `lora_scale`, `est_mem_gb`, `tier`, `status`, `gbench_version`, `gbench_commit`, `notes`, `tags_json`) |
| `scores` | Table | One row per `(run_id, kind, suite)` (`pillar`, `metric_tag`, `metric_full`, `value`, `unit`, `n`, `correct`, `status`, `comparable`, `scaffold_id`) |
| `benchmarks` | Table | Official `gbench` suite catalog with exact extracted `metric_tag`, `metric_full`, `pillar`, `needs`, `source_file` |
| `v_leaderboard` | View | Latest non-failed score per `(source, base_model, quant, adapter, suite)` joined with run memory & timestamp |
| `v_model_summary` | View | Aggregated model ranking (`mean_pct`, `n_benchmarks`, `decode_tok_s`, `ttft_ms`, `est_mem_gb`, `quant_bits`, `latest_run`) |

### Reference Community DB (`reference_db`)

Want to compare your local runs side-by-side against a shared team or community SQLite database without mixing sources?

1. Configure `reference_db` in **`s · Settings`** (or pass `--reference-db /path/to/community.db` to `gbt db sync`).
2. `gbt db sync` merges reference rows with `source = 'reference'` alongside your `source = 'local'` rows.
3. Both `v_leaderboard` and `v_model_summary` preserve `source` so you can filter or plot Local vs Community directly in SQL or Datasette.

### Quick SQL Queries

```bash
uv run gbt db sync
uv run gbt db query "SELECT source, base_model, quant, adapter, mean_pct, est_mem_gb FROM v_model_summary LIMIT 20"
uv run gbt db query "SELECT suite, pillar, metric_tag FROM benchmarks ORDER BY pillar, suite" --json
```

---

## 2. Datasette + `datasette-charts` (`charts.datasette.io`)

Install the optional Datasette extra once:

```bash
uv sync --extra datasette
```

Then launch Datasette locally (from TUI `S` → **Explore in Datasette**, or CLI):

```bash
uv run gbt db explore --port 8001
```

`gbt` automatically writes `datasette_metadata.json` with pre-configured **canned SQL queries** ready for one-click visualization in `datasette-charts` (Bar, Line, Scatter):
- `leaderboard_summary` — Model rankings with mean %, memory GiB, and throughput
- `pillar_breakdown` — Average score per official `gbench` pillar by model
- `lora_vs_base` — Side-by-side adapter vs base score comparisons
- `memory_vs_score` — `hf-mem` GiB vs mean score scatter data
- `benchmark_catalog` — Full official `gbench` metric definitions

### Serverless Browser Mode (Datasette Lite)

If you host `gbench_results.db` on any public HTTPS URL (e.g., a GitHub Release, Hugging Face Dataset repo, or static bucket), generate a zero-server **Datasette Lite** link (WebAssembly SQLite in the browser):

```bash
uv run gbt db lite-url https://example.com/gbench_results.db --query leaderboard_summary
```

---

## 3. Hosting on a Hugging Face Docker Space

Scaffold a complete, ready-to-push **Hugging Face Space** containing `Dockerfile`, `README.md` (with Spaces YAML front-matter), `datasette_metadata.json`, `gbench_results.db`, `leaderboard.html`, and `results.html`:

- **In the TUI**: Press `g` → `H` (or `S` → **Init HF Space**).
- **Via CLI**:
  ```bash
  uv run gbt db init-space -o ./hf-gbench-space --title "My gbench Results Hub"
  ```

Then push the generated folder to a Hugging Face Docker Space:

```bash
cd ./hf-gbench-space
git init
git remote add origin https://huggingface.co/spaces/<your-user>/<your-space>
git add .
git commit -m "Initial gbench Datasette & dashboard Space"
git push -u origin main
```

Your Space serves Datasette + `datasette-charts` on port `7860` with static links to `/static/leaderboard.html` and `/static/results.html`.

---

## 4. Offline Web Dashboards (`leaderboard.html` & `results.html`)

Both HTML dashboards are **100% self-contained single files** (no CDN dependencies, work directly via `file://`), with a glassmorphic Dark/Light theme switcher, crisp typography, and responsive cards.

### `leaderboard.html` (Radar + Scatter/Pareto)

Generate via **`6 · Leaderboard`** (`w` or `o`) or `uv run gbt leaderboard --write`:
- **Interactive SVG Radar Chart**: toggle between **Benchmarks** mode and official **`gbench` Pillars** mode; click models to compare polygon overlays.
- **Interactive SVG Scatter / Dot Plot with Pareto Frontier**: choose X-axis (`hf-mem` GiB, `decode tok/s`, `TTFT ms`, or quantization `bpw`) vs Y-axis (verbatim Mean Score %) with automatic Pareto-optimal frontier curve highlighting.
- **Pillar Tabs, Search & Sortable Table**: hover any benchmark column to see its exact `gbench` metric formula; link straight to `results.html`.

### `results.html` (Results & Traces Explorer)

Generate via **`5 · Results`** (`o`) or `uv run gbt results-web --open`:
- **Chronological Score Timeline**: interactive dot plot of runs over time colored by tier/status.
- **Run Inspector**: full verbatim score table, tags, `gbench` commit, and hardware/adapter metadata.
- **Sample Trace Viewer**: filter per-sample prompts, reasoning/outputs, and verdicts (**All** / **Passed** / **Failed**) with text search. (Use `--no-traces` for a lightweight file without prompt traces.)
- **Built-in Compare A vs B**: pick any two runs in the browser to inspect side-by-side deltas.

---

## 5. Official `gbench web` UI (`W` / `gbt web`)

Need `gbench`'s own FastAPI web server? Install `--extra web` and press `W` from Home, `5 · Results`, or `g · gbench & DB` (or run `uv run gbt web --port 8765`).
