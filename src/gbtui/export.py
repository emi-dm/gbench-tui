"""Export gbench evaluation runs as datasets (JSONL or native pyarrow Parquet + HF dataset card).

Preserves gbench's exact scores, verdicts, prompts, responses, reasoning, and provenance without
altering or re-scoring anything.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import gbench
import pyarrow as pa
import pyarrow.parquet as pq

from . import results as R

SCHEMAS = ("gbench", "chatml", "sharegpt")
FILTER_MODES = ("all", "passed", "failed")
REASONING_MODES = ("think_tags", "reasoning_content", "strip")

_CARD = """---
pretty_name: {yaml_title}
configs:
- config_name: {primary_cfg}
  data_files: data/{primary_file}
- config_name: scores
  data_files: data/scores.{ext}
tags:
- gbench
- evaluation
- llm
- {schema}
---

# {title}

Evaluation dataset exported directly from [gbench](https://github.com/google-deepmind/gbench) run artifacts by `gbench-tui`.
All scores and per-sample verdicts are reported verbatim as produced by `gbench`.

- **Schema**: `{schema}` · **Format**: `{ext}` · **Filter**: `{split_filter}`
- **Runs**: {n_runs} · **Models**: {models} · **Samples**: {n_samples} · **Scores**: {n_scores}
- **gbench version**: `{gb_version}` · **Exported**: {when}

## Provenance & Licenses

Prompts and reference answers originate from the public datasets loaded by each `gbench` suite.
Verify each underlying dataset's license before redistributing exported records.
"""


def _format_assistant(response: str, reasoning: str, mode: str) -> tuple[str, str]:
    resp = (response or "").strip()
    reas = (reasoning or "").strip()
    if mode == "strip" or not reas:
        return resp, ""
    if mode == "reasoning_content":
        return resp, reas
    if "<think>" in resp:
        return resp, ""
    content = f"<think>\n{reas}\n</think>\n\n{resp}" if resp else f"<think>\n{reas}\n</think>"
    return content, ""


def _write_file(path: Path, rows: list[dict], fmt: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "jsonl":
        with path.open("w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        return path
    if fmt == "parquet":
        if rows:
            norm = [
                {
                    k: (json.dumps(v, ensure_ascii=False, default=str) if isinstance(v, (dict, list)) else v)
                    for k, v in row.items()
                }
                for row in rows
            ]
            table = pa.Table.from_pylist(norm)
        else:
            table = pa.table({"run_id": pa.array([], type=pa.string())})
        pq.write_table(table, path)
        return path
    raise ValueError(f"Unsupported format {fmt!r} (expected 'jsonl' or 'parquet')")


def export_runs(
    runs: list[R.Run],
    out_dir: Path,
    *,
    fmt: str = "jsonl",
    schema: str = "gbench",
    split_filter: str = "all",
    reasoning_mode: str = "think_tags",
    title: str = "gbench Evaluation Dataset",
    on_line=None,
) -> dict:
    """Export selected gbench runs to `out_dir` (`data/*.{jsonl|parquet}` + `README.md`)."""
    say = on_line or (lambda _m: None)
    if schema not in SCHEMAS:
        raise ValueError(f"unknown schema {schema!r}")
    if fmt not in ("jsonl", "parquet"):
        raise ValueError(f"unknown format {fmt!r}")
    if split_filter not in FILTER_MODES:
        raise ValueError(f"unknown filter {split_filter!r}")
    if reasoning_mode not in REASONING_MODES:
        raise ValueError(f"unknown reasoning_mode {reasoning_mode!r}")

    out_dir = Path(out_dir).expanduser().resolve()
    data_dir = out_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    sample_rows: list[dict] = []
    score_rows: list[dict] = []
    models: set[str] = set()

    for run in runs:
        models.add(run.model_label)
        for s in run.scores:
            score_rows.append({
                "run_id": run.id,
                "model": run.model_label,
                "base_model": run.base_model,
                "quant": run.quant,
                "adapter": run.adapter or "base",
                "kind": s.kind,
                "name": s.name,
                "pillar": s.pillar,
                "value": s.value,
                "unit": s.unit,
                "n": s.n,
                "correct": s.correct,
                "status": s.status,
                "scaffold_id": s.scaffold_id,
                "gbench_commit": run.gbench_commit,
            })

        for item in R.samples(run):
            passed = item.get("passed")
            if split_filter == "passed" and passed is not True:
                continue
            if split_filter == "failed" and passed is not False:
                continue
            rec = {
                "run_id": run.id,
                "model": run.model_label,
                "base_model": run.base_model,
                "quant": run.quant,
                "adapter": run.adapter or "base",
                "suite": item["suite"],
                "sample_index": item["idx"],
                "prompt": item["prompt"],
                "response": item["response"],
                "reasoning": item["reasoning"],
                "gold": item["gold"],
                "passed": passed,
                "status": item["status"],
                "error": item["error"],
                "gbench_commit": run.gbench_commit,
            }
            if schema == "chatml":
                content, reas = _format_assistant(rec["response"], rec["reasoning"], reasoning_mode)
                asst: dict = {"role": "assistant", "content": content}
                if reas:
                    asst["reasoning_content"] = reas
                sample_rows.append({
                    "messages": [
                        {"role": "user", "content": rec["prompt"]},
                        asst,
                    ],
                    "metadata": {k: rec[k] for k in ("run_id", "model", "adapter", "suite", "sample_index", "passed", "gold")},
                })
            elif schema == "sharegpt":
                content, _ = _format_assistant(rec["response"], rec["reasoning"], reasoning_mode)
                sample_rows.append({
                    "conversations": [
                        {"from": "human", "value": rec["prompt"]},
                        {"from": "gpt", "value": content},
                    ],
                    "metadata": {k: rec[k] for k in ("run_id", "model", "adapter", "suite", "sample_index", "passed", "gold")},
                })
            else:
                sample_rows.append(rec)

    primary_stem = "samples" if schema == "gbench" else "train"
    primary_cfg = "samples" if schema == "gbench" else "default"
    primary_file = f"{primary_stem}.{fmt}"

    say(f"writing {len(sample_rows)} sample(s) and {len(score_rows)} score(s) as {fmt} ({schema})…")
    _write_file(data_dir / primary_file, sample_rows, fmt)
    _write_file(data_dir / f"scores.{fmt}", score_rows, fmt)

    card = _CARD.format(
        yaml_title=json.dumps(title),
        title=title,
        primary_cfg=primary_cfg,
        primary_file=primary_file,
        ext=fmt,
        schema=schema,
        split_filter=split_filter,
        n_runs=len(runs),
        models=", ".join(sorted(models)) or "n/a",
        n_samples=len(sample_rows),
        n_scores=len(score_rows),
        gb_version=str(getattr(gbench, "__version__", "")),
        when=dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC"),
    )
    (out_dir / "README.md").write_text(card, encoding="utf-8")
    say(f"✔ exported to {out_dir}")
    return {
        "out_dir": str(out_dir),
        "schema": schema,
        "format": fmt,
        "filter": split_filter,
        "runs": len(runs),
        "samples": len(sample_rows),
        "scores": len(score_rows),
    }
