# Dataset Export & Redacted Community Submissions

`gbench-tui` supports two sharing workflows:
1. **Hugging Face Evaluation Datasets** (`9 · Export` / `gbt export`) — full prompt/response traces & scores in **JSONL** or native **`pyarrow` Parquet** with an auto-generated dataset card.
2. **Redacted Community DB Submissions** (`gbt db export-submission`) — lightweight, secret-redacted run summaries ready to merge into a shared SQLite database.

---

## 1. Hugging Face Dataset Export

### Supported Schemas (`--schema`)

| Schema | Description | Best For |
|---|---|---|
| `gbench` *(default)* | Preserves verbatim `gbench` fields (`run_id`, `model`, `quant`, `adapter`, `suite`, `pillar`, `sample_id`, `prompt`, `response`, `reasoning`, `passed`, `score`, `metric_tag`, `gbench_commit`) | Evaluation archives, analytics, reproducibility |
| `chatml` | OpenAI-style `messages` array (`[{"role": "user", ...}, {"role": "assistant", ...}]`) plus metadata | SFT / DPO training pipelines (`trl`, `axolotl`, `unsloth`) |
| `sharegpt` | `conversations` array (`[{"from": "human", ...}, {"from": "gpt", ...}]`) plus metadata | ShareGPT-compatible training scripts |

### Output Formats (`--format`)

- **`jsonl`**: Writes `data/samples.jsonl` and `data/scores.jsonl`.
- **`parquet`**: Writes native Apache Parquet files (`data/samples.parquet`, `data/scores.parquet`) using `pyarrow`.

### Filtering & Reasoning Modes

- **`--filter`**:
  - `all` *(default)* — every sample
  - `passed` — only passing samples (useful for rejection sampling / distillation)
  - `failed` — only failing samples (useful for error analysis)
- **`--reasoning`**:
  - `think_tags` *(default)* — wraps extracted reasoning in `<think>...</think>` inside assistant text
  - `separate` — keeps `reasoning` in its own column
  - `strip` — omits reasoning tokens

### Output Directory Layout

```text
my-dataset/
├── README.md              # Hugging Face dataset card with YAML metadata & summary stats
└── data/
    ├── samples.parquet    # (or samples.jsonl)
    └── scores.parquet     # (or scores.jsonl)
```

### Usage

- **TUI**: Press `9` (`Export`), or mark specific runs with `m` in `5 · Results` and press `x`.
- **CLI**:
  ```bash
  # Export all runs to Parquet in ChatML format (passing samples only)
  uv run gbt export -o ./hf-dataset --format parquet --schema chatml --filter passed

  # Export two specific runs in verbatim gbench JSONL format
  uv run gbt export run-20260401-a run-20260401-b -o ./archive --format jsonl --schema gbench
  ```

---

## 2. Redacted Community Submissions

When contributing benchmark scores to a shared team or community SQLite database, you can export a clean, secret-redacted bundle using `gbench.utils.redaction.redact_secrets()`:

- Strips API keys, tokens, and sensitive local paths while keeping verbatim scores, model/quant/adapter metadata, `gbench` version/commit, and scaffold fingerprints.

### Usage

- **TUI**: `S` (SQLite DB Hub) → **Export redacted community submission**
- **CLI**:
  ```bash
  uv run gbt db export-submission -o ./community-submission
  ```
