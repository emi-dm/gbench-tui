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
| **CODING & ALGORITHMIC DESIGN** | `cruxeval` ★, `lcb`, `bigcodebench`, `aider_polyglot`, `swe_bench_live` | `pass@1`, calibrated `pass@1`, execution accuracy | Predict program I/O (`cruxeval`) or pass hidden tests (`lcb`/`bigcodebench`). On macOS, use `--runtime docker` (or `--runtime auto`) for `cruxeval`/`lcb`.<br>`uv run gbt run --tier evals --evals cruxeval --eval-limit 20 --runtime auto` |
| **MATHEMATICS & PROOFS** | `gsm8k` ★, `aime`, `amc_aime`, `imo_answer_bench` ★ | Exact numerical / symbolic match (`accuracy`) | Multi-step arithmetic & olympiad math producing an exact final answer.<br>`uv run gbt run --tier evals --evals gsm8k --eval-limit 20` |
| **GENERAL KNOWLEDGE & SCIENTIFIC REASONING** | `mmlu_pro` ★, `gpqa_diamond` ★, `ifeval` ★, `arc_agi` ★, `causalbench` ★ | Multiple-choice accuracy, strict/loose instruction compliance | Graduate science Q&A (`gpqa_diamond`), broad 10-option reasoning (`mmlu_pro`), or constraint following (`ifeval`).<br>`uv run gbt run --tier evals --evals mmlu_pro ifeval --eval-limit 20` |
| **LONG CONTEXT & RETRIEVAL** | `aa_lcr`, `beam_128k`, `ruler` | Retrieval / multi-doc reasoning accuracy | Answer multi-hop questions across 32K–128K token documents.<br>`uv run gbt run --tier evals --evals aa_lcr --eval-limit 10` |
| **TOOL USE & AGENTIC WORKFLOWS** | `bfcl`, `acebench`, `api_bank`, `agent_dojo` | AST / executable function-call accuracy, attack resilience | Choose the right tool schema, emit valid JSON arguments, and handle multi-turn tool replies.<br>`uv run gbt run --tier evals --evals bfcl --eval-limit 20` |
| **MULTIMODAL VISION & GROUNDING** | `mmmu`, `chartqa`, `docvqa`, `ocrbench` | Visual QA accuracy / relaxed accuracy / ANLS | Read charts, scanned documents, or diagrams alongside text questions (requires a vision-capable endpoint).<br>`uv run gbt run --tier evals --evals chartqa --eval-limit 20` |

> **Browse all 91 suites live**: Open **`[h] Docs (web)`** → **Eval Categories** (`categories.html`) or press **`7`** (`Suites`) / **`8`** (`Metrics`) inside `gbt` for every suite's source-extracted description, exact metric, and ready-to-copy CLI example.

---

## 3. Comparing Runs (`d` / `gbt compare`)

`gbench-tui` uses `gbench`'s native comparison engine (`gbench.web.gcs_sync.GcsSyncManager.compare_runs()`) so you immediately know whether two runs are scientifically comparable:

- **`comparable`**: `True` / `False` as verified by `gbench`.
- **`scaffold_ids`**: Scaffold / harness fingerprints for each run.
- **`divergences`**: Exact list of parameter, version, or prompt-template differences if the runs diverge.
- **Per-benchmark deltas** and **per-sample diff**: counts matched samples, **improvements** (`A` failed → `B` passed), and **regressions** (`A` passed → `B` failed).

### Ways to Compare

- **Compare any two runs**: In `5 · Results`, press `d` and choose Run B (or run `uv run gbt compare <run_a> <run_b>`).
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

---

## 6. Docker Sandboxes (`sbx`) & Isolated Linux Docker Runtime (`--runtime auto` / `docker`)

Code-execution `gbench` suites (`cruxeval`, `lcb`, `nestful`, `acebench`, `codeforces`, `scicode`) execute **untrusted model-generated code** inside Linux `prctl` + `bubblewrap` jails. `gbench-tui` makes this safe and portable on **any system (Linux, macOS, and Windows)** via two complementary isolation layers and defaults to **`--runtime auto`**:

- **Docker Sandboxes (`sbx`) — Any OS (Linux, macOS, Windows):** isolate **both** your AI coding agent (OpenCode, Claude Code, Codex, Gemini CLI) **and** `gbench`'s code-execution evals inside a hardware-isolated Linux microVM with strict RAM/CPU caps and explicit domain/port network allowlists. Because `sbx` provides Linux `bwrap` + `prctl` out of the box, `--runtime auto` runs `gbench` natively inside the microVM with zero nested Docker overhead.
- **Isolated Linux Docker Runtime (`--runtime docker` / `auto`) — Any OS (Linux, macOS, Windows):** `gbt` ships a minimal multi-stage Linux image (`docker/Dockerfile.gbench`, ~0.76 GiB). On **macOS**, `auto` automatically runs `bwrap`/`prctl` suites inside this ephemeral container while inference stays native on Apple Silicon (Ollama, MLX, `llama.cpp`, LM Studio). On **Linux or Windows**, pass `--runtime docker` anytime you want an extra ephemeral container boundary (`--rm --init`, RAM/CPU caps, no host filesystem access beyond explicit bind mounts) around untrusted benchmark code! Docker-native suites (`bigcodebench`, `swe_bench_*`) stay on host under `auto`.

```bash
# Build & verify the minimal Linux gbench image (any OS: Linux, macOS, Windows):
gbt docker build
gbt docker check

# Run cruxeval inside the ephemeral Linux container (auto on macOS, or explicit --runtime docker on any OS):
gbt run --endpoint <ep> --evals cruxeval --eval-limit 20 --runtime docker
```

### Data Persistence, Bind Mounts & Container Lifecycle

Containers are **ephemeral** (`docker run --rm --init`) and deleted automatically when the run finishes or is cancelled — no hidden named Docker volumes accumulate. All results and Hugging Face caches persist directly on your host via **bind mounts**:

| Host Path | Container Path | Mode | Purpose |
|---|---|---|---|
| `<results_dir>/<run_id>` *(default `~/.local/share/gbench-tui/results/<run_id>`)* | `/results` | `rw` | Verbatim `gbench` JSON/CSV/trace outputs; immediately visible in **Results**, **Leaderboard**, `gbt traces`, and SQLite |
| `~/.cache/huggingface` *(or `$HF_HOME`)* | `/root/.cache/huggingface` | `rw` | Shares downloaded datasets, tokenizers, and HF login token with the host (no duplicate downloads) |
| `<local_tokenizer_dir>` *(when `--tokenizer` is a local path)* | `/tokenizer` | `ro` | Read-only access to local tokenizer files |
| `<plugin_dir>` *(when `plugin_dirs` are configured)* | `/plugins/<i>` | `ro` | Read-only access to custom `gbench` eval plugins |

### Networking, Isolation & Secrets

- **Host inference reachability**: loopback URLs (`127.0.0.1`, `localhost`, `0.0.0.0`, `::1`) are automatically rewritten to `http://host.docker.internal:<port>/...` (with `--add-host=host.docker.internal:host-gateway`), leaving remote HTTPS APIs untouched.
- **Full `bubblewrap` + `prctl` inside Docker**: containers run with `--cap-add=SYS_ADMIN --cap-add=NET_ADMIN --security-opt=seccomp=unconfined` and lightweight resource caps (`--memory 2g`, `--cpus` up to `4` by default — configurable via `sandbox_memory_gb` / `sandbox_cpus` in `config.json`, since LLM weights stay on your host), keeping `GBENCH_SANDBOX=required` active inside Linux even if your host previously set `GBENCH_SANDBOX=none`.
- **Zero secret leakage in argv/logs**: `HF_TOKEN`, `OPENAI_API_KEY`, `VLLM_API_KEY`, and `--api-key-env` are forwarded strictly by variable name (`-e VAR`), so secret values never appear in `docker run` arguments, `ps`, or `gbtui.log`.

### Running Safely Inside Docker Sandboxes (`sbx`) on Any OS

Running an AI coding agent + `gbt` inside a **Docker Sandbox (`sbx`)** works on **Linux, macOS, and Windows** and provides defense-in-depth isolation: the microVM isolates both agent shell commands and untrusted LLM-generated benchmark code from your host OS, with explicit network allowlists and built-in Linux `prctl` + `/usr/bin/bwrap` (so `gbt`'s default `--runtime auto` runs `gbench` natively inside the microVM with zero nested Docker).

#### Option 1 — Benchmark a Local Host Endpoint (Ollama, LM Studio, `llama-server`, vLLM)

```bash
# 1. Create a lightweight 2 GiB microVM sandbox (swap `opencode` for `claude`, `codex`, `gemini`, or `shell`)
sbx create -m 2g --cpus 2 --name gbench-eval opencode .

# 2. Allowlist ONLY your host inference port, Astral (`uv`), & Hugging Face (comma-separated; `**` matches multi-level subdomains like `*.xethub.hf.co` / `*.cdn.hf.co`)
#    Ports: 11434 (Ollama) · 1234 (LM Studio) · 8080 (llama-server) · 8000 (vLLM)
sbx policy allow network --sandbox gbench-eval \
  "localhost:11434,astral.sh,**.astral.sh,huggingface.co,**.hf.co,**.huggingface.co"

# 3. Install gbt inside the sandbox and evaluate via host.docker.internal:
sbx exec gbench-eval -- bash -lc '
  curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh
  gbt run \
    --base-url http://host.docker.internal:11434/v1 \
    --model "<MODEL_ID>" \
    --tokenizer "<HF_ORG/REPO>" \
    --evals cruxeval gsm8k \
    --eval-limit 10 \
    --max-output-tokens 32768 \
    --json
'
```

*(Omit `--tokenizer` when `<MODEL_ID>` is already a Hugging Face `org/model` repo ID. You can also pass `--preset smoke` instead of `--evals ...`.)*

#### Option 2 — Benchmark a Remote OpenAI-Compatible Endpoint (OpenRouter, Together, Groq, remote vLLM)

```bash
# 1. Create the sandbox and allowlist the remote API domain, Astral (`uv`), & Hugging Face
sbx create -m 2g --cpus 2 --name gbench-eval opencode .
sbx policy allow network --sandbox gbench-eval \
  "api.openrouter.ai,astral.sh,**.astral.sh,huggingface.co,**.hf.co,**.huggingface.co"

# 2. Install gbt and pass the API key strictly by env var name (`--api-key-env`)
sbx exec gbench-eval -- bash -lc '
  curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh
  export MY_API_KEY="<your_api_key>"
  gbt run \
    --base-url https://api.openrouter.ai/api/v1 \
    --model "<org/model>" \
    --api-key-env MY_API_KEY \
    --evals cruxeval gsm8k \
    --eval-limit 10 \
    --max-output-tokens 32768 \
    --json
'
```

#### Interactive Agent Mode Inside `sbx`

Once `gbt` (and its `SKILL.md`) are installed inside the sandbox, launch your coding agent interactively with:

```bash
sbx run gbench-eval
```

Then ask the agent directly to benchmark your model against `http://host.docker.internal:<PORT>/v1` (or your allowlisted remote endpoint).

> **Important inside `sbx`:**
> - Reach host inference servers at `http://host.docker.internal:<PORT>/v1` (not `127.0.0.1`).
> - Keep the Python virtualenv outside `/tmp` (e.g. `~/.local/share/uv/tools`, which `install.sh` uses automatically, or `/opt/gbt-venv`), because `gbench`'s `bubblewrap` jail mounts a fresh `--tmpfs /tmp` over `/tmp`.
