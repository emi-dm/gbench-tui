"""Tests for faithful gbench dataset export (JSONL and Parquet via pyarrow)."""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow.parquet as pq
from conftest import make_sample_run

from gbtui.export import export_dataset


def test_export_gbench_jsonl_and_filter(tmp_path: Path) -> None:
    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-1", score=50.0)

    out_all = tmp_path / "ds-all"
    summary = export_dataset(res_dir, ["run-1"], out_all, schema="gbench", fmt="jsonl", split_filter="all")
    assert summary.n_runs == 1
    assert summary.n_samples == 2
    assert summary.n_scores == 1
    assert (out_all / "README.md").is_file()

    lines = [json.loads(x) for x in (out_all / "data" / "samples.jsonl").read_text().splitlines()]
    assert len(lines) == 2
    assert lines[0]["passed"] is True
    assert lines[1]["passed"] is False

    out_passed = tmp_path / "ds-passed"
    s_pass = export_dataset(res_dir, ["run-1"], out_passed, schema="gbench", fmt="jsonl", split_filter="passed")
    assert s_pass.n_samples == 1


def test_export_chatml_parquet_and_sharegpt(tmp_path: Path) -> None:
    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-1", score=50.0)

    out_pq = tmp_path / "ds-pq"
    summary = export_dataset(res_dir, ["run-1"], out_pq, schema="chatml", fmt="parquet", split_filter="all")
    assert summary.n_samples == 2
    table = pq.read_table(out_pq / "data" / "train.parquet")
    assert table.num_rows == 2
    scores_tbl = pq.read_table(out_pq / "data" / "scores.parquet")
    assert scores_tbl.num_rows == 1

    out_sg = tmp_path / "ds-sg"
    s_sg = export_dataset(
        res_dir,
        ["run-1"],
        out_sg,
        schema="sharegpt",
        fmt="jsonl",
        split_filter="failed",
        reasoning_mode="think_tags",
    )
    assert s_sg.n_samples == 1
    row = json.loads((out_sg / "data" / "train.jsonl").read_text().splitlines()[0])
    assert "<think>" in row["conversations"][1]["value"]
