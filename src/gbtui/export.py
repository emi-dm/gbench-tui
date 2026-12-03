"""Export gbench evaluation runs as datasets (JSONL or Parquet via pyarrow + HF dataset card).

Reads gbench's native run artifacts (`summary.json`, `metadata.json`, `eval_*.json`, `golden_*.json`)
and preserves gbench's exact scores, verdicts, prompts, responses, reasoning, and provenance without
re-scoring or modifying any evaluation result.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from gbench.utils.redaction import redact_secrets

from .gbench_bridge import ResultsStore, gbench_version

SCHEMAS = ("gbench", "chatml", "sharegpt")
FORMATS = ("jsonl", "parquet")
FILTER_MODES = ("all", "passed", "failed")
REASONING_MODES = ("think_tags", "reasoning_content", "strip")

_DATASET_CARD = """---
pretty_name: {yaml_title}
configs:
- config_name: {primary_config}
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


@dataclass
class ExportSummary:
    output_dir: Path
    schema: str
    fmt: str
    split_filter: str
    n_runs: int
    n_samples: int
    n_scores: int
    files: list[Path]


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _flatten_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or f"[{item.get('type', 'part')}]"))
        return "\n".join(p for p in parts if p)
    return json.dumps(value, ensure_ascii=False, default=str)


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


def _sample_passed(trace: dict[str, Any]) -> bool | None:
    for key in ("correct", "passed", "is_correct", "exact_match", "pass"):
        if key in trace and trace[key] is not None:
            return bool(trace[key])
    status = str(trace.get("status") or "").lower()
    if status in ("pass", "passed", "ok", "correct"):
        return True
    if status in ("fail", "failed", "wrong", "incorrect", "error"):
        return False
    return None


def _extract_prompt(trace: dict[str, Any]) -> str:
    for key in ("prompt", "question", "input", "instruction", "query"):
        if trace.get(key) is not None:
            return _flatten_text(trace[key])
    msgs = trace.get("messages")
    if isinstance(msgs, list):
        users = [_flatten_text(m.get("content")) for m in msgs if isinstance(m, dict) and m.get("role") == "user"]
        if users:
            return "\n\n".join(users)
    return ""


def _extract_response(trace: dict[str, Any]) -> str:
    for key in ("response", "prediction", "output", "model_output", "completion", "answer", "generated"):
        if trace.get(key) is not None:
            return _flatten_text(trace[key])
    return ""


def _extract_reasoning(trace: dict[str, Any]) -> str:
    for key in ("reasoning_content", "reasoning", "thinking", "thought"):
        if trace.get(key) is not None:
            return _flatten_text(trace[key])
    return ""


def _extract_gold(trace: dict[str, Any]) -> str:
    for key in ("gold", "reference", "target", "expected", "ground_truth", "gold_answer"):
        if trace.get(key) is not None:
            return _flatten_text(trace[key])
    return ""


def _iter_run_sample_records(run_id: str, run_dir: Path, meta: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    commit = ""
    gb = meta.get("gbench")
    if isinstance(gb, dict):
        commit = str(gb.get("commit") or "")

    for fp in sorted(run_dir.glob("*.json")):
        if fp.name in ("metadata.json", "summary.json") or fp.is_symlink():
            continue
        payload = _read_json(fp)
        if not payload:
            continue
        traces = payload.get("sample_traces")
        if not isinstance(traces, list):
            traces = payload.get("results") if fp.name.startswith("golden") else None
        if not isinstance(traces, list):
            continue

        suite = str(payload.get("eval_name") or ("golden_set" if fp.name.startswith("golden") else fp.stem))
        model = str(
            payload.get("model_name")
            or payload.get("model")
            or payload.get("model_short")
            or payload.get("served_model_id")
            or ""
        )
        scaffold_id = str(payload.get("scaffold_id") or "")

        for idx, raw_trace in enumerate(traces):
            if not isinstance(raw_trace, dict):
                continue
            trace = redact_secrets(raw_trace)
            passed = _sample_passed(trace)
            records.append(
                {
                    "run_id": run_id,
                    "suite": suite,
                    "model": model,
                    "sample_index": trace.get("idx", trace.get("id", idx)),
                    "prompt": _extract_prompt(trace),
                    "response": _extract_response(trace),
                    "reasoning": _extract_reasoning(trace),
                    "gold": _extract_gold(trace),
                    "passed": passed,
                    "status": str(trace.get("status") or ""),
                    "error": str(trace.get("error") or trace.get("failure_reason") or ""),
                    "scaffold_id": scaffold_id,
                    "gbench_commit": commit,
                    "source_file": fp.name,
                }
            )
    return records


def _to_chatml(rec: dict[str, Any], reasoning_mode: str) -> dict[str, Any]:
    content, reas = _format_assistant(rec["response"], rec["reasoning"], reasoning_mode)
    assistant: dict[str, Any] = {"role": "assistant", "content": content}
    if reas:
        assistant["reasoning_content"] = reas
    return {
        "messages": [
            {"role": "user", "content": rec["prompt"]},
            assistant,
        ],
        "metadata": {
            "run_id": rec["run_id"],
            "suite": rec["suite"],
            "model": rec["model"],
            "sample_index": rec["sample_index"],
            "passed": rec["passed"],
            "gold": rec["gold"],
            "scaffold_id": rec["scaffold_id"],
            "gbench_commit": rec["gbench_commit"],
        },
    }


def _to_sharegpt(rec: dict[str, Any], reasoning_mode: str) -> dict[str, Any]:
    content, _ = _format_assistant(rec["response"], rec["reasoning"], reasoning_mode)
    return {
        "conversations": [
            {"from": "human", "value": rec["prompt"]},
            {"from": "gpt", "value": content},
        ],
        "metadata": {
            "run_id": rec["run_id"],
            "suite": rec["suite"],
            "model": rec["model"],
            "sample_index": rec["sample_index"],
            "passed": rec["passed"],
            "gold": rec["gold"],
            "scaffold_id": rec["scaffold_id"],
            "gbench_commit": rec["gbench_commit"],
        },
    }


def _write_records(path: Path, rows: list[dict[str, Any]], fmt: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "jsonl":
        with path.open("w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        return path

    if fmt == "parquet":
        if rows:
            # Normalize nested/heterogeneous columns safely for Arrow tables
            normalized = [
                {
                    k: (json.dumps(v, ensure_ascii=False, default=str) if isinstance(v, (dict, list)) else v)
                    for k, v in row.items()
                }
                for row in rows
            ]
            table = pa.Table.from_pylist(normalized)
        else:
            table = pa.table({"run_id": pa.array([], type=pa.string())})
        pq.write_table(table, path)
        return path

    raise ValueError(f"Unsupported format {fmt!r}; expected one of {FORMATS}")


def export_dataset(
    results_dir: Path | str,
    run_ids: list[str],
    output_dir: Path | str,
    *,
    schema: str = "gbench",
    fmt: str = "jsonl",
    split_filter: str = "all",
    reasoning_mode: str = "think_tags",
    title: str = "gbench Evaluation Dataset",
) -> ExportSummary:
    """Export one or more gbench runs into a dataset directory (data/ + README.md)."""
    if schema not in SCHEMAS:
        raise ValueError(f"Unknown schema {schema!r}; expected one of {SCHEMAS}")
    if fmt not in FORMATS:
        raise ValueError(f"Unknown format {fmt!r}; expected one of {FORMATS}")
    if split_filter not in FILTER_MODES:
        raise ValueError(f"Unknown filter {split_filter!r}; expected one of {FILTER_MODES}")
    if reasoning_mode not in REASONING_MODES:
        raise ValueError(f"Unknown reasoning_mode {reasoning_mode!r}; expected one of {REASONING_MODES}")

    store = ResultsStore(results_dir)
    out_path = Path(output_dir).expanduser().resolve()
    data_dir = out_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    all_samples: list[dict[str, Any]] = []
    all_scores: list[dict[str, Any]] = []
    models_seen: set[str] = set()
    used_runs = 0

    for rid in run_ids:
        detail = store.get_run_detail(rid)
        if detail is None:
            continue
        used_runs += 1
        meta = detail.get("metadata") or {}
        for m in detail.get("models") or []:
            if m:
                models_seen.add(str(m))

        for metric in store.extract_metrics(detail):
            if metric.model and metric.model != "?":
                models_seen.add(metric.model)
            all_scores.append(
                {
                    "run_id": metric.run_id,
                    "model": metric.model,
                    "kind": metric.kind,
                    "name": metric.name,
                    "value": metric.value,
                    "unit": metric.unit,
                    "n": metric.n,
                    "status": metric.status,
                    "scaffold_id": metric.scaffold_id,
                }
            )

        local_path = detail.get("local_path")
        if local_path and Path(local_path).is_dir():
            for rec in _iter_run_sample_records(rid, Path(local_path), meta):
                if rec["model"]:
                    models_seen.add(rec["model"])
                if split_filter == "passed" and rec["passed"] is not True:
                    continue
                if split_filter == "failed" and rec["passed"] is not False:
                    continue
                all_samples.append(rec)

    if schema == "chatml":
        primary_rows = [_to_chatml(r, reasoning_mode) for r in all_samples]
        primary_stem = "train"
        primary_config = "default"
    elif schema == "sharegpt":
        primary_rows = [_to_sharegpt(r, reasoning_mode) for r in all_samples]
        primary_stem = "train"
        primary_config = "default"
    else:
        primary_rows = all_samples
        primary_stem = "samples"
        primary_config = "samples"

    primary_file = f"{primary_stem}.{fmt}"
    written = [
        _write_records(data_dir / primary_file, primary_rows, fmt),
        _write_records(data_dir / f"scores.{fmt}", all_scores, fmt),
    ]

    card_text = _DATASET_CARD.format(
        yaml_title=json.dumps(title),
        title=title,
        primary_config=primary_config,
        primary_file=primary_file,
        ext=fmt,
        schema=schema,
        split_filter=split_filter,
        n_runs=used_runs,
        models=", ".join(sorted(models_seen)) or "n/a",
        n_samples=len(primary_rows),
        n_scores=len(all_scores),
        gb_version=gbench_version(),
        when=dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC"),
    )
    card_path = out_path / "README.md"
    card_path.write_text(card_text, encoding="utf-8")
    written.append(card_path)

    return ExportSummary(
        output_dir=out_path,
        schema=schema,
        fmt=fmt,
        split_filter=split_filter,
        n_runs=used_runs,
        n_samples=len(primary_rows),
        n_scores=len(all_scores),
        files=written,
    )
