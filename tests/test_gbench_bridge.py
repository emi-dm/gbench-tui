"""Tests for gbench_bridge: catalog, JobSpec validation, argv building, ResultsStore & compare."""

from __future__ import annotations

import json
from pathlib import Path

from gbench.web.schemas import JobSpec

from gbtui.gbench_bridge import (
    ResultsStore,
    build_argv,
    command_preview,
    gbench_version,
    get_catalog,
    get_hardware,
    validate_spec,
)


def _make_sample_run(
    root: Path,
    run_id: str,
    *,
    model: str = "google/gemma-4-E4B-it",
    score: float = 85.0,
    scaffold_id: str = "scaf-v1",
    commit: str = "abc1234",
) -> Path:
    rdir = root / run_id
    rdir.mkdir(parents=True, exist_ok=True)
    (rdir / "metadata.json").write_text(
        json.dumps(
            {
                "timestamp": "2026-12-03T10:00:00Z",
                "host": "test-host",
                "benchmark_mode": "evals",
                "models": [model],
                "gbench": {"commit": commit},
                "conditions": [{"scaffold_id": scaffold_id}],
            }
        ),
        encoding="utf-8",
    )
    (rdir / "summary.json").write_text(
        json.dumps(
            {
                "timestamp": "2026-12-03T10:00:00Z",
                "models": [
                    {
                        "model": model,
                        "eval_name": "gsm8k",
                        "score": score,
                        "num_samples": 2,
                        "status": "success",
                        "scaffold_id": scaffold_id,
                        "run_shape": {"eval_limit": 2, "temperature": 0.0},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (rdir / "eval_gsm8k_gemma.json").write_text(
        json.dumps(
            {
                "eval_name": "gsm8k",
                "model": model,
                "score": score,
                "num_samples": 2,
                "status": "success",
                "scaffold_id": scaffold_id,
                "sample_traces": [
                    {
                        "idx": 0,
                        "prompt": "What is 2 + 2?",
                        "response": "4",
                        "gold": "4",
                        "correct": True,
                        "status": "pass",
                    },
                    {
                        "idx": 1,
                        "prompt": "What is 3 * 7?",
                        "response": "20",
                        "gold": "21",
                        "correct": False,
                        "status": "fail",
                        "reasoning_content": "3 times 7 is about 20",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    return rdir


def test_gbench_version_and_catalog() -> None:
    ver = gbench_version()
    assert ver and ver != "unknown"
    cat = get_catalog()
    assert cat["total_suites_count"] > 50
    assert len(cat["pillars"]) >= 5
    assert len(cat["golden_tasks"]) >= 10
    suite_names = {s["name"] for s in cat["suites"]}
    assert "gsm8k" in suite_names


def test_hardware_snapshot() -> None:
    hw = get_hardware()
    assert "hostname" in hw
    assert "recommended" in hw


def test_job_spec_validation_and_argv(tmp_path: Path) -> None:
    spec = JobSpec(
        mode="evals",
        models=["gemma3:4b"],
        remote_endpoint="http://127.0.0.1:11434/v1",
        tokenizer="google/gemma-3-4b-it",
        evals=["gsm8k"],
        evals_only=True,
        eval_limit=10,
        max_output_tokens=4096,
    )
    assert validate_spec(spec) == []
    argv = build_argv(spec, results_dir=tmp_path)
    assert "--evals-only" in argv
    assert "gsm8k" in argv
    assert f"--results-dir={tmp_path.resolve()}" in argv
    assert command_preview(spec, results_dir=tmp_path).startswith("gbench ")

    bad = JobSpec(
        mode="evals",
        models=["gemma3:4b"],
        remote_endpoint="http://127.0.0.1:11434/v1",
        tokenizer="google/gemma-3-4b-it",
        evals=["nonexistent_suite_xyz"],
        evals_only=True,
        max_output_tokens=4096,
    )
    assert validate_spec(bad)


def test_results_store_list_detail_traces_compare(tmp_path: Path) -> None:
    _make_sample_run(tmp_path, "run-a", score=80.0, scaffold_id="scaf-1")
    _make_sample_run(tmp_path, "run-b", score=90.0, scaffold_id="scaf-1")

    store = ResultsStore(tmp_path)
    runs = store.list_runs()
    assert {r["run_id"] for r in runs} == {"run-a", "run-b"}

    detail = store.get_run_detail("run-a")
    assert detail is not None
    metrics = store.extract_metrics(detail)
    assert len(metrics) == 1
    assert metrics[0].name == "gsm8k"
    assert metrics[0].value == 80.0
    assert metrics[0].n == 2

    traces = store.get_run_traces("run-a", "gsm8k", offset=0, limit=10)
    assert traces["total"] == 2
    assert len(traces["traces"]) == 2

    cmp_data = store.compare_runs(["run-a", "run-b"])
    assert cmp_data["comparable"] is True
    assert cmp_data["divergences"] == []
    assert cmp_data["scaffold_ids"] == ["scaf-1"]
