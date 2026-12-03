"""Tests for the Textual TUI (pilot tests) and CLI subcommands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import make_sample_run
from textual.widgets import DataTable, Input, Static, TabbedContent

from gbtui import discovery
from gbtui.app import GbenchTuiApp
from gbtui.cli import main


@pytest.mark.asyncio
async def test_textual_tui_smoke(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(discovery, "discover_local", lambda **kw: [])

    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-1", score=75.0)
    make_sample_run(res_dir, "run-2", score=85.0)

    app = GbenchTuiApp(results_dir=res_dir)
    async with app.run_test(size=(140, 42)) as pilot:
        await pilot.pause()

        # Check Run tab command preview is populated
        app.query_one("#run-endpoint", Input).value = "http://127.0.0.1:11434/v1"
        app.query_one("#run-models", Input).value = "gemma3:4b"
        app.query_one("#run-tokenizer", Input).value = "google/gemma-3-4b-it"
        await pilot.pause()
        preview = str(app.query_one("#cmd-preview", Static).render())
        assert "gbench " in preview

        # Switch to Catalog tab and verify gbench suites loaded
        await pilot.press("3")
        await pilot.pause()
        assert app.query_one("#tabs", TabbedContent).active == "tab-catalog"
        cat_table = app.query_one("#catalog-table", DataTable)
        assert cat_table.row_count > 50

        # Filter catalog to gsm8k and send to Run
        app.query_one("#cat-filter", Input).value = "gsm8k"
        await pilot.pause()
        assert cat_table.row_count >= 1

        # Switch to Results tab and verify runs loaded
        await pilot.press("4")
        await pilot.pause()
        runs_table = app.query_one("#runs-table", DataTable)
        assert runs_table.row_count == 2
        metrics_table = app.query_one("#metrics-table", DataTable)
        assert metrics_table.row_count == 1


def test_cli_subcommands(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-1", score=80.0)
    make_sample_run(res_dir, "run-2", score=90.0)

    assert main(["catalog", "--golden"]) == 0
    assert "math_canonical" in capsys.readouterr().out

    assert main(["runs", "--results-dir", str(res_dir), "--json"]) == 0
    runs_json = json.loads(capsys.readouterr().out)
    assert len(runs_json) == 2

    assert main(["compare", "run-1", "run-2", "--results-dir", str(res_dir), "--json"]) == 0
    cmp_json = json.loads(capsys.readouterr().out)
    assert cmp_json["comparable"] is True

    out_ds = tmp_path / "exported"
    assert main(["export", "run-1", "--out", str(out_ds), "--results-dir", str(res_dir)]) == 0
    assert (out_ds / "data" / "samples.jsonl").is_file()
    assert "Exported 2 sample(s)" in capsys.readouterr().out

    assert main(["hardware", "--json"]) == 0
    hw_json = json.loads(capsys.readouterr().out)
    assert "hostname" in hw_json
