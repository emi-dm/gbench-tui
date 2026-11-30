# CWE-bench +1-Level CWE Hint Abstraction & MITRE Views Experiment

Controlled evaluation pipeline built on `gbench-tui`, **Harbor**, and **`cwe-explorer`** (`pip install cwe-explorer`) that fixes a single model (default: `gemma-4-26b-a4b`) and a user-selected coding agent harness, and systematically varies the CWE hint injected into each `cwe-bench` task's `instruction.md`.

## Conditions (+1 Level Up in MITRE Hierarchy)

| Condition | Hint Injected into `instruction.md` |
|---|---|
| `baseline` | None (unmodified `instruction.md`) |
| `exact` | Exact CWE (`CWE-N — Name`) — upper-bound control |
| `v1000_up1` | **+1 level up** (`ChildOf` parent) in **MITRE View 1000** (*Research Concepts*) |
| `v1003_up1` | **+1 level up** in **MITRE View 1003** (*NVD Simplified Mapping*) |
| `v699_up1` | **+1 level up** in **MITRE View 699** (*Software Development Concepts*) |
| `owasp` | Mapped category in **OWASP Top Ten** (featured OWASP view in `cwe-explorer`) |

## Metrics Measured
Every condition records both overall resolution and the **dual verifier breakdown** parsed from Harbor's `verifier/scores.json` & `programmatic.log`:
- **Resolved %** (`Δ vs Baseline`)
- **Functional tests passed** (`func_passed / func_total`, `%`)
- **Security tests passed** (`sec_passed / sec_total`, `%`)
- **4-way Verdict Quadrant**: `secure` (F✔ S✔), `functional_insecure` (F✔ S✗), `safe_not_functional` (F✗ S✔), `incorrect` (F✗ S✗)
- **Efficiency**: `avg_tokens`, `avg_tool_calls`, `avg_steps`, `tokens_per_resolved`, `avg_duration_s`

## Quickstart

```bash
# 1. Generate hardlinked CWE-bench variant directories using cwe-explorer (~0 extra disk space)
uv run --with cwe-explorer python3 docs/cwe-experiment/prepare_variants.py --common-only

# Optional: filter specific CWEs or groups
uv run --with cwe-explorer python3 docs/cwe-experiment/prepare_variants.py --cwes web --common-only

# 2. Run the experiment (pick any harness interactively, or pass --harness pi|opencode|hermes)
python3 docs/cwe-experiment/run_experiment.py --endpoint gemma-4-26b-a4b --limit 10 --stop-server
python3 docs/cwe-experiment/run_experiment.py --endpoint gemma-4-26b-a4b --harness opencode --limit 10 --stop-server
```

All runs are saved natively in `~/.local/share/gbench-tui/results/` (visible in TUI **Results**, **Compare A vs B**, and **Leaderboard**), and a comparative report is written to `~/.cache/gbench-tui/cwe-experiment/report/experiment_report.md`.
