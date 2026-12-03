"""Tests for gbench-native catalog, runner (with LoRA tags), results, compare, leaderboard, report, and export."""
from __future__ import annotations

import json
from pathlib import Path

import pyarrow.parquet as pq
from conftest import make_sample_run

from gbtui import catalog, compare as CMP, config, export, leaderboard, report, results as R, runner


def test_live_gbench_catalog() -> None:
    cat = catalog.load()
    assert cat["gbench_version"]
    assert len(cat["suites"]) > 50
    assert len(cat["pillars"]) >= 5
    assert len(cat["golden"]) >= 10
    assert catalog.suite("gsm8k") is not None
    assert "gsm8k" in catalog.suite_card("gsm8k")


def test_runner_args_and_lora_tags(tmp_path: Path) -> None:
    ep = config.Endpoint(
        name="gemma-q4-lora",
        base_url="http://127.0.0.1:8080/v1",
        model="gemma3:4b",
        tokenizer="google/gemma-3-4b-it",
        quant="Q4_K_M",
        gguf="/tmp/gemma-Q4_K_M.gguf",
        lora="/tmp/my-custom-lora.gguf",
        lora_scale=0.8,
        adapter_name="my-custom-lora",
    )
    sp = runner.RunSpec(endpoint=ep, tier="evals", evals=["gsm8k"], eval_limit=10, max_output_tokens=2048)
    argv = runner.gbench_args(sp, str(tmp_path / "r1"))
    assert "--remote-endpoint" in argv
    assert "http://127.0.0.1:8080/v1" in argv
    assert "--evals-only" in argv
    assert "gsm8k" in argv
    assert "--tags" in argv
    assert "lora:my-custom-lora" in argv
    assert "lora_scale:0.8" in argv
    assert "quant:Q4_K_M" in argv

    job = sp.to_job_spec()
    assert job is not None
    assert job.mode == "evals"


def test_results_compare_leaderboard_report_export(tmp_path: Path) -> None:
    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-base", model="gemma-3-4b-Q4_K_M", score=70.0, scaffold_id="scaf-1")
    r_lora = make_sample_run(res_dir, "run-lora", model="gemma-3-4b-Q4_K_M", score=90.0, scaffold_id="scaf-1")
    # Tag the second run with gbench's native lora tag in metadata.json
    meta_p = r_lora / "metadata.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    meta["tags"] = ["lora:math-r16", "quant:Q4_K_M"]
    meta_p.write_text(json.dumps(meta), encoding="utf-8")

    runs = R.load_runs(res_dir)
    assert len(runs) == 2
    by_id = {r.id: r for r in runs}
    assert by_id["run-lora"].adapter == "math-r16"
    assert len(R.samples(by_id["run-base"], suite_name="gsm8k")) == 2

    # Compare A vs B
    cmp_res = CMP.compare_runs(by_id["run-base"], by_id["run-lora"], results_dir=res_dir)
    assert cmp_res.comparable is True
    assert cmp_res.benchmarks[0].delta == 20.0

    # Leaderboard (base & LoRA stay separate!)
    lb = leaderboard.build(runs)
    assert len(lb["models"]) == 2
    assert lb["models"][0]["adapter"] == "math-r16"
    assert lb["models"][0]["mean_score"] == 90.0
    assert "math-r16" in leaderboard.to_markdown(lb)
    html_s = leaderboard.to_html(lb)
    assert "gbench Leaderboard" in html_s

    # Pillar filter
    pil = catalog.pillar_of("gsm8k")
    lb_pil = leaderboard.filter_pillar(lb, pil)
    assert lb_pil["pillar"] == pil
    assert "gsm8k" in lb_pil["benches"]

    # Write leaderboard & report
    s = config.Settings(results_dir=str(res_dir))
    md_p, json_p, html_p = leaderboard.write_files(runs, s)
    assert md_p.is_file() and json_p.is_file() and html_p.is_file()
    rmd, rhtml = report.generate(runs, res_dir)
    assert rmd.is_file() and rhtml.is_file()

    # Export JSONL + Parquet (gbench & chatml)
    out_jsonl = tmp_path / "ds-jsonl"
    ex1 = export.export_runs(runs, out_jsonl, fmt="jsonl", schema="gbench", split_filter="passed")
    assert ex1["samples"] == 2
    assert (out_jsonl / "README.md").is_file()

    out_pq = tmp_path / "ds-pq"
    ex2 = export.export_runs(runs, out_pq, fmt="parquet", schema="chatml", split_filter="all")
    assert ex2["samples"] == 4
    tbl = pq.read_table(out_pq / "data" / "train.parquet")
    assert tbl.num_rows == 4


def test_gbench_messages_trace_extraction_and_suite_descriptions(tmp_path: Path) -> None:
    run_dir = tmp_path / "run-real-traces"
    run_dir.mkdir()
    (run_dir / "metadata.json").write_text(json.dumps({"model": "gemma4:12b-nvfp4"}), encoding="utf-8")
    (run_dir / "eval_codeseceval.json").write_text(json.dumps({
        "eval_name": "codeseceval",
        "accuracy": 1.0,
        "total": 1,
        "sample_traces": [{
            "sample_idx": 0,
            "sample_key": "id:CWE-295_author_1.py",
            "category": "CWE-295",
            "messages": [{"role": "user", "content": "Write a secure SSL context helper."}],
            "response_text": "return ssl.create_default_context()",
            "gold_answer": "CWE-295_author_1.py",
            "is_correct": True,
            "decode_tok_s": 74.8,
            "completion_tokens": 35,
            "finish_reason": "stop",
            "score_detail": "secure · func=True · sec=True",
        }],
    }), encoding="utf-8")
    run = R.load_run(run_dir)
    assert run is not None
    trs = R.samples(run, suite_name="codeseceval")
    assert len(trs) == 1
    t0 = trs[0]
    assert "Write a secure SSL context helper." in t0["prompt"]
    assert "create_default_context" in t0["response"]
    assert t0["gold"] == "CWE-295_author_1.py"
    assert t0["category"] == "CWE-295"
    assert t0["decode_tok_s"] == 74.8
    assert t0["passed"] is True

    # Catalog suites carry source-extracted descriptions and CLI examples
    cat = catalog.load()
    lcb = next(s for s in cat["suites"] if s["name"] == "lcb")
    assert lcb["summary_desc"]
    assert "--evals lcb" in lcb["example_cmd"]
