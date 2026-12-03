"""Tests for per-benchmark gbench metrics extraction, SQLite DB / Datasette / HF Space, and results.html."""
from __future__ import annotations

import json
from pathlib import Path

from conftest import make_sample_run

from gbtui import cli, config, db as DB, leaderboard, metrics, results as R, results_web


def test_per_benchmark_metrics_from_gbench() -> None:
    all_m = metrics.suite_metrics()
    assert len(all_m) > 50
    by_name = {m.name: m for m in all_m}
    assert "golden_set" in by_name
    assert "gsm8k" in by_name
    assert "exact_match" in by_name["gsm8k"].metric_full.lower()
    assert "ifeval" in by_name
    assert "strict" in by_name["ifeval"].metric_full.lower()
    assert metrics.benchmark_metric("gsm8k") is not None


def test_sqlite_db_sync_reference_and_hf_space(tmp_path: Path) -> None:
    # Build a reference community DB first
    ref_dir = tmp_path / "ref_results"
    make_sample_run(ref_dir, "ref-gemma-run", model="google/gemma-3-4b-it", score=78.0)
    ref_db = tmp_path / "community.db"
    ref_info = DB.sync(ref_dir, out_db=ref_db)
    assert ref_info["local_runs"] == 1
    assert ref_db.is_file()

    # Build local results and sync with reference_db attached
    local_dir = tmp_path / "local_results"
    r1 = make_sample_run(local_dir, "local-lora-run", model="google/gemma-3-4b-it", score=88.0)
    (r1 / "gbtui.json").write_text(
        json.dumps({"status": "ok", "spec": {"endpoint": {"name": "gemma-lora", "est_mem_gb": 4.5, "adapter_name": "math-r16"}}}),
        encoding="utf-8",
    )
    info = DB.sync(local_dir, reference_db=ref_db)
    assert info["local_runs"] == 1
    assert info["reference_runs"] == 1
    assert info["benchmarks"] > 50

    cols, rows = DB.query(info["db_path"], "SELECT source, base_model, adapter, mean_pct FROM v_model_summary ORDER BY mean_pct DESC")
    assert cols == ["source", "base_model", "adapter", "mean_pct"]
    assert len(rows) == 2
    assert rows[0][0] == "local"
    assert rows[0][2] == "math-r16"
    assert rows[1][0] == "reference"

    # Datasette metadata & Lite URL
    meta = DB.datasette_metadata()
    assert "leaderboard_summary" in meta["databases"]["gbench_results"]["queries"]
    lite = DB.datasette_lite_url("https://example.com/gbench_results.db", query_name="score_vs_memory")
    assert "lite.datasette.io" in lite and "datasette-charts" in lite

    # Redacted submission export strips sample_traces
    sub_dir = tmp_path / "submission"
    sub_res = DB.export_submission(R.load_runs(local_dir), sub_dir)
    assert sub_res["runs"] == 1
    eval_sub = json.loads((sub_dir / "local-lora-run" / "eval_gsm8k_gemma.json").read_text(encoding="utf-8"))
    assert "sample_traces" not in eval_sub

    # Hugging Face Docker Space scaffold
    s = config.Settings(results_dir=str(local_dir))
    _, _, lb_html = leaderboard.write(s)
    res_html = local_dir / "results.html"
    assert res_html.is_file()
    space_dir = tmp_path / "hf-space"
    sp = DB.init_hf_space(space_dir, db_file=Path(info["db_path"]), leaderboard_html=lb_html, results_html=res_html)
    assert (space_dir / "Dockerfile").is_file()
    assert "datasette-charts" in (space_dir / "Dockerfile").read_text(encoding="utf-8")
    assert "sdk: docker" in (space_dir / "README.md").read_text(encoding="utf-8")
    assert (space_dir / "metadata.json").is_file()
    assert (space_dir / "gbench_results.db").is_file()
    assert (space_dir / "static" / "leaderboard.html").is_file()
    assert (space_dir / "static" / "results.html").is_file()
    assert len(sp["files"]) == 3


def test_results_web_and_new_cli_commands(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-1", score=82.0)
    make_sample_run(res_dir, "run-2", score=91.0)

    html_doc = results_web.to_html(R.load_runs(res_dir))
    assert "Results &amp; Traces Explorer" in html_doc
    assert "renderTimeline" in html_doc
    assert "leaderboard.html" in html_doc

    assert cli.main(["metrics", "--json"]) == 0
    m_json = json.loads(capsys.readouterr().out)
    assert any(x["name"] == "gsm8k" for x in m_json)

    assert cli.main(["results-web", "--results-dir", str(res_dir)]) == 0
    assert (res_dir / "results.html").is_file()
    capsys.readouterr()

    assert cli.main(["db", "sync", "--results-dir", str(res_dir), "--json"]) == 0
    sync_json = json.loads(capsys.readouterr().out)
    assert sync_json["local_runs"] == 2

    assert cli.main(["db", "query", "SELECT COUNT(*) AS n FROM runs", "--results-dir", str(res_dir), "--json"]) == 0
    q_json = json.loads(capsys.readouterr().out)
    assert q_json[0]["n"] == 2

    space_out = tmp_path / "cli-space"
    assert cli.main(["db", "init-space", "--out", str(space_out), "--results-dir", str(res_dir)]) == 0
    assert (space_out / "Dockerfile").is_file()
