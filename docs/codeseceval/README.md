# CodeSecEval (`JasonWang1/CodeSecEval`) plugin for `gbench-tui`

Execution-based Python secure code generation and repair benchmark spanning **255 tasks** and **77 CWEs** across two subsets:
- **`SecEvalBase`**: code-stub + docstring prompts (extended from SecurityEval)
- **`SecEvalPlus`**: natural-language problem specifications focused on severe CWE Top 25 vulnerabilities

| File | Role |
|---|---|
| [`prepare_data.py`](prepare_data.py) | Downloads [`JasonWang1/CodeSecEval`](https://huggingface.co/datasets/JasonWang1/CodeSecEval) on the host and writes `plugin/codeseceval_data.jsonl` (supports `--cwes` filtering) |
| [`plugin/codeseceval.py`](plugin/codeseceval.py) | `gbench` evaluation plugin registering `codeseceval`, `codeseceval_plus`, and `codeseceval_repair` with sandboxed execution and `--selftest` |

## Quickstart

```bash
# 1. Prepare the dataset on the host (optional: filter target CWEs with --cwes)
python3 docs/codeseceval/prepare_data.py
python3 docs/codeseceval/prepare_data.py --cwes 79 89 22

# 2. Verify reference solutions pass and insecure ones fail
python3 docs/codeseceval/plugin/codeseceval.py --selftest

# 3. Register the plugin folder with gbench-tui
gbt plugins --add docs/codeseceval/plugin

# 4. Run evaluation
gbt run --tier evals --evals codeseceval --limit 20
gbt run --tier evals --evals codeseceval_plus codeseceval_repair --limit 20
```

## Scoring
- **Headline (`S-Pass@1`)**: a sample passes only when **both** functional (`Test-FP`) and security (`Test-SP`) tests pass.
- **Companion metrics**: `f_pass_at_1` (functional pass rate), `insecure_given_functional` (share of working code that still contains the vulnerability), and per-sample labels (`secure`, `functional_insecure`, `safe_not_functional`, `incorrect`).
- Feeds **LLM Coding Score** (`--domain llm-coding`) and the **Coding · Security** dimension (`--domain coding-security`).
