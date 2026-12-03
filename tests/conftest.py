"""Shared test helpers for gbench-tui."""

from __future__ import annotations

import json
from pathlib import Path


def make_sample_run(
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
