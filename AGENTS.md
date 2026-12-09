# `gbench-tui` (`gbt`) — Universal Agent Instructions (v0.3.0)

Canonical CLI & TUI companion for Google DeepMind's **`gbench`**. Use this file as the single source of truth across all AI coding agents (**Gemini CLI**, **Antigravity**, **OpenCode**, **Claude Code**, **Codex**, **Cursor**, **Pi**, **Hermes**).

## Core Operating Contract (v1.0)
1. **Inspect environment FIRST, ask user before running:**
   - Call **`gbt context --json`** before any preflight or benchmark (never blindly scan ports or fall back silently to `active_endpoint`).
   - Confirm with the user: target **`base_url`**, **`model`** (`model-id`), optional **`api_key_env`** (env var name, never literal secrets), optional **`tokenizer`** (only required when `model` is not a Hugging Face `org/model` repo ID or local tokenizer dir; pass `--tokenizer-trust-remote-code` for custom HF tokenizers), optional **`--runtime`** (`auto` default: uses Linux Docker on macOS for `cruxeval`/`lcb`/`codeforces`/`nestful`/`acebench`/`scicode` and runs natively on Linux/`sbx`; pass `--runtime docker` on any OS for extra container isolation, or `host`), and desired preset or eval suites.
2. **Versioned JSON Envelope (every non-server `--json` command):**
   - Success: `{"schema_version":"1.0","ok":true,"data":...}` (compact single-line JSON on pipes; pretty JSON only in an interactive TTY).
   - Error: `{"schema_version":"1.0","ok":false,"error":{"code":"<closed_enum>","message":"...","hint":"..."}}` (including argparse errors -> `code: "invalid_args"` and unexpected runtime errors -> `code: "internal_error"`; never raw Python tracebacks).
   - Exit codes: `0` ok (or queued `awaiting_approval`) · `1` regression gate / doctor / run failed · `2` invalid args / config / not comparable / approval required / missing dependency · `124` wait timeout.
   - Discover Draft 2020-12 input/output schemas anytime with **`gbt schema [command] --json`**.
3. **100% Verbatim `gbench` Fidelity & Grounded Citations (MANDATORY):**
   - Never fabricate, rescale, or modify any benchmark score.
   - **Always cite the exact `run_id`** (from `provenance.run_id`) — and report `comparable` / `scaffold_id` on comparisons — for every benchmark claim.
   - Respect human annotations in `gbt runs --json`: never treat runs marked `valid: false` as authoritative.
4. **Plan, Preflight & Safe Retries (Upstream `JobSpec`):**
   - Validate plans first with **`gbt plan [--spec job.json] --json`** (request count, estimated duration, `hf-mem` memory fit, Docker/bubblewrap/network checks, approval policy) or `--dry-run` / `--tier preflight`.
   - Run with **`gbt run --spec job.json --idempotency-key <key> --background --json`** (or ad-hoc `--base-url` + `--model`) so retries never duplicate runs and tool calls never time out.
   - Resume partial runs with **`--resume <run_id>`** (`gbench --skip-existing`).
5. **Token Economy:**
   - Use **`--fields`** (e.g. `--fields id,model,headline` or `--fields model,mean_pct,run_ids`) and **`--limit` / `--cursor`** on list commands (`runs`, `suites`, `traces`, `leaderboard`, `jobs`, `events`, `recommend`, `metrics`, `db query`).
   - Keep summaries by default; pass `--details` only when inspecting sample-level diffs or full score tables.
6. **Human Oversight & Split-Pane Mission Control:**
   - If a run returns `status: "awaiting_approval"`, notify the human so they can approve or deny it in the `gbt` TUI (`[4] Live run`) or via `gbt approve <job_id>` / `gbt deny <job_id>`.
   - Use **`gbt view <screen> --text`** (`home`, `endpoints`, `live`, `results`, `leaderboard`, `suites`) to share the exact plain-text view the human sees in the TUI.
7. **Zero Secret Leakage:**
   - Always pass environment variable names (`--api-key-env MY_API_KEY`), never literal tokens or API keys.

## Essential Command Map
- Environment & schema: `gbt context --json` · `gbt schema [cmd] --json` · `gbt doctor --json` · `gbt docker status|build|check --json`
- Memory fit (`hf-mem`): `gbt mem <target> --ctx 32768 --gpu-memory 24GiB --json`
- Plan & execute: `gbt plan --spec job.json [--runtime docker] --json` · `gbt run --spec job.json [--runtime docker|auto] --idempotency-key <k> --background --json` · `gbt wait <job_id> --json`
- Diagnose & gate: `gbt traces <run_id> --failed --truncate 1200 --json` · `gbt compare <a> <b> --details --json` · `gbt gate --baseline <a> --candidate <b> --require-comparable --json`
- Oversight & views: `gbt view home --text` · `gbt annotate <run_id> --note "..." --json` · `gbt policy show --json` · `gbt approve <job_id> --json`
- Route & query: `gbt recommend --harness opencode --pillar Coding --emit-config --json` · `gbt db sync --json` · `gbt db query "SELECT * FROM v_model_summary" --json`
