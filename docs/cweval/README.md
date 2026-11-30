# CWEval (`Co1lin/CWEval`) plugin for `gbench-tui`

Outcome-driven secure code generation benchmark ([`Co1lin/CWEval`](https://github.com/Co1lin/CWEval)) that evaluates **functional correctness (`func@1`)** and **security (`sec@1` / `func-sec@1`)** simultaneously on the exact same tasks using dual-track `pytest` oracles (`@pytest.mark.functionality` and `@pytest.mark.security`).

| File | Role |
|---|---|
| [`prepare_data.py`](prepare_data.py) | Clones (or reads a local checkout of) `Co1lin/CWEval` on the host and writes `plugin/cweval_data.jsonl` (supports `--cwes` filtering) |
| [`plugin/cweval.py`](plugin/cweval.py) | `gbench` evaluation plugin registering `cweval` with isolated dual-track execution, strict non-empty test checks, and `--selftest` |

## Quickstart

```bash
# 1. Prepare the dataset on the host (optional: filter target CWEs with --cwes)
python3 docs/cweval/prepare_data.py
python3 docs/cweval/prepare_data.py --repo-dir /path/to/CWEval --cwes 79 89 22

# 2. Verify reference / unsafe implementations
python3 docs/cweval/plugin/cweval.py --selftest

# 3. Register the plugin folder with gbench-tui
gbt plugins --add docs/cweval/plugin

# 4. Run evaluation
gbt run --tier evals --evals cweval --limit 20
```

## Scoring
- **Headline (`func-sec@1`)**: passes only when **both** `@pytest.mark.functionality` and `@pytest.mark.security` test tracks are non-empty and 100% pass.
- **Companion metrics**: `func_at_1`, `sec_at_1`, `insecure_given_functional`, and per-sample verdicts (`secure`, `functional_insecure`, `safe_not_functional`, `incorrect`, `does_not_run`).
- Feeds **LLM Coding Score** (`--domain llm-coding`) and the **Coding · Security** dimension (`--domain coding-security`).
