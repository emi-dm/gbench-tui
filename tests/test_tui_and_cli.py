"""Tests for smooth animation primitives, TUI App composition, and CLI subcommands."""
from __future__ import annotations

import json
from pathlib import Path

from conftest import make_sample_run

from gbtui import cli, theme as T, tui


def test_smooth_theme_animations() -> None:
    assert T.ease_out_cubic(0.0) == 0.0
    assert T.ease_out_cubic(1.0) == 1.0
    assert T.ease_out_cubic(0.5) > 0.5
    assert 0.49 < T.ease_in_out_sine(0.5) < 0.51

    # Float phase support across all themes
    for name in T.THEME_ORDER:
        T.set_theme(name)
        col = T.shimmer_2d(1, 5, 4, 30, 12.345)
        assert isinstance(col, int)
        ch, wcol = T.wave_cell(10, 30, 7.89)
        assert ch in "█▓▒░─"
        assert isinstance(wcol, int)
    T.set_theme("aurora")


def test_tui_app_methods_present() -> None:
    for attr in (
        "main",
        "screen_endpoints",
        "screen_run",
        "screen_arena",
        "screen_sweep",
        "screen_live",
        "screen_results",
        "screen_leaderboard",
        "screen_suites",
        "screen_metrics",
        "screen_export",
        "screen_sandbox",
        "screen_database",
        "screen_settings",
    ):
        assert hasattr(tui.App, attr), f"missing {attr} on tui.App"


def test_home_dock_structure() -> None:
    app = object.__new__(tui.App)
    assert len(app.MENU) == 12
    assert any(item[0] == "h" and item[4] == "SYSTEM" for item in app.MENU)
    assert not any(item[0] == "l" for item in app.MENU)
    for item in app.MENU:
        assert len(item) == 5
        key, icon, name, desc, grp = item
        assert key and icon and name and desc and grp in {"BENCHMARK", "ANALYZE", "SYSTEM"}
    dock_rows = app._build_dock_rows()
    headers = [val for kind, val in dock_rows if kind == "hdr"]
    items = [val for kind, val in dock_rows if kind == "item"]
    assert headers == ["BENCHMARK", "ANALYZE", "SYSTEM"]
    assert items == list(range(len(app.MENU)))


def test_provider_grouping_evals_default_and_docs_web(tmp_path: Path, capsys, monkeypatch) -> None:
    from gbtui import config, docs_web, runner

    # Default tier is evals
    assert config.RunDefaults().tier == "evals"
    assert runner.RunSpec(endpoint=config.Endpoint(name="ep")).tier == "evals"

    # Provider auto-detection and grouping
    eps = [
        config.Endpoint(name="ol-gemma", base_url="http://127.0.0.1:11434/v1", model="gemma3:4b"),
        config.Endpoint(name="dmr-qwen", base_url="http://127.0.0.1:12434/engines/v1", model="ai/qwen2.5"),
        config.Endpoint(name="gguf-local", base_url="http://127.0.0.1:8080/v1", gguf="/tmp/m.gguf"),
    ]
    assert [e.provider_key for e in eps] == ["ollama", "docker-model-runner", "llama.cpp"]
    rows = tui.App._group_endpoints_by_provider(eps)
    headers = [pk for ep, pk, _lbl in rows if ep is None]
    assert headers == ["llama.cpp", "ollama", "docker-model-runner"]

    # Multi-page offline docs site generation + CLI command
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    site_dir = tmp_path / "docs-site"
    assert cli.main(["docs", "--out", str(site_dir)]) == 0
    for fname in ("index.html", "runs.html", "categories.html", "providers.html", "contract.html", "agentic.html", "database.html", "recipes.html", "tui.html", "cli.html", "llms.txt", "style.css", "app.js", "logo-gbt.png", "db-schema.png"):
        assert (site_dir / fname).is_file(), f"missing {fname}"
    db_html = (site_dir / "database.html").read_text(encoding="utf-8")
    assert "db-schema.png" in db_html
    assert "score_per_gib" in db_html
    assert "delta_pct" in db_html
    contract_html = (site_dir / "contract.html").read_text(encoding="utf-8")
    assert "gbench.web.schemas.JobSpec" in contract_html
    assert "Google+Sans+Code" in contract_html
    assert "Google Sans Code" in (site_dir / "style.css").read_text(encoding="utf-8")
    assert not (site_dir / "harnesses.html").exists()
    cats_html = (site_dir / "categories.html").read_text(encoding="utf-8")
    runs_html = (site_dir / "runs.html").read_text(encoding="utf-8")
    assert "CODING &amp; ALGORITHMIC DESIGN" in cats_html
    assert "GENERAL KNOWLEDGE &amp; SCIENTIFIC REASONING" in cats_html
    assert "How a Complete" in runs_html
    assert docs_web.write(out_path=tmp_path / "docs2").name == "index.html"
    capsys.readouterr()


def test_agent_skill_install_uninstall_and_cli(tmp_path: Path, capsys) -> None:
    from gbtui import agent_skill

    dest = tmp_path / "skills" / "gbench-tui"
    assert cli.main(["install-skill", "--dir", str(dest)]) == 0
    skill_md = dest / "SKILL.md"
    assert skill_md.is_file()
    txt = skill_md.read_text(encoding="utf-8")
    assert "name: gbench-tui" in txt
    assert "gbt endpoint add" in txt
    assert "--base-url" in txt
    assert "gbt mem" in txt
    assert "python -m gbtui" in txt
    capsys.readouterr()

    assert cli.main(["install-skill", "--print"]) == 0
    assert "name: gbench-tui" in capsys.readouterr().out

    assert agent_skill.uninstall_skill(dest) is True
    assert not skill_md.exists()
    assert hasattr(tui.App, "screen_install_skill")


def test_cli_subcommands(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-1", score=80.0)
    make_sample_run(res_dir, "run-2", score=92.0)

    assert cli.main(["suites", "--golden"]) == 0
    assert "math_canonical" in capsys.readouterr().out

    assert cli.main(["runs", "--results-dir", str(res_dir), "--json"]) == 0
    runs_json = json.loads(capsys.readouterr().out)["data"]["runs"]
    assert len(runs_json) == 2

    assert cli.main(["leaderboard", "--results-dir", str(res_dir), "--write", "--json"]) == 0
    lb_out = json.loads(capsys.readouterr().out)["data"]
    assert lb_out["written_files"]["html"].endswith("leaderboard.html")
    assert (res_dir / "leaderboard.html").is_file()

    assert cli.main(["compare", "run-1", "run-2", "--results-dir", str(res_dir), "--json"]) == 0
    cmp_json = json.loads(capsys.readouterr().out)["data"]
    assert cmp_json["comparable"] is True

    out_ds = tmp_path / "exported"
    assert cli.main(["export", "run-1", "--out", str(out_ds), "--format", "parquet", "--results-dir", str(res_dir)]) == 0
    assert (out_ds / "data" / "samples.parquet").is_file()
    capsys.readouterr()

    assert cli.main(["hardware", "--json"]) == 0
    hw_json = json.loads(capsys.readouterr().out)["data"]
    assert "hostname" in hw_json


def test_desktop_notification_uses_logo_gbt(monkeypatch) -> None:
    from gbtui import branding, notify

    logo = branding.logo_path(small=True)
    assert logo is not None and logo.name == "logo-gbt-sm.png" and logo.is_file()

    launched: list[list[str]] = []

    def fake_popen(cmd, **_kwargs):
        launched.append(list(cmd))
        return None

    monkeypatch.setattr(notify.subprocess, "Popen", fake_popen)

    # macOS (osascript JXA fallback when terminal-notifier is absent)
    monkeypatch.setattr(notify.sys, "platform", "darwin")
    monkeypatch.setattr(notify.shutil, "which", lambda name: "/usr/bin/osascript" if name == "osascript" else None)
    notify.notify("gbench-tui", "Run finished", bell=False, native=True)
    assert launched and launched[-1][0] == "osascript"
    assert str(logo) in launched[-1]

    # macOS with terminal-notifier
    monkeypatch.setattr(notify.shutil, "which", lambda name: "/opt/homebrew/bin/terminal-notifier" if name == "terminal-notifier" else None)
    notify.notify("gbench-tui", "Run finished", bell=False, native=True)
    assert launched[-1][0].endswith("terminal-notifier")
    assert "-contentImage" in launched[-1] and str(logo) in launched[-1]

    # Linux notify-send
    monkeypatch.setattr(notify.sys, "platform", "linux")
    monkeypatch.setattr(notify.shutil, "which", lambda name: "/usr/bin/notify-send" if name == "notify-send" else None)
    notify.notify("gbench-tui", "Run finished", bell=False, native=True)
    assert launched[-1][0] == "notify-send"
    assert "-i" in launched[-1] and str(logo) in launched[-1]


def test_results_screen_renders_cleanly_with_delete_hint(tmp_path: Path) -> None:
    from unittest.mock import MagicMock
    from gbtui import config, results as R

    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "20261206-005234-ollama-lfm3-1.7b-nvfp4-evals", model="ollama-lfm3-1.7b-nvfp4", score=88.5)
    runs = R.list_runs(res_dir, include_archived=True)
    assert runs

    for (h, w) in ((24, 80), (36, 120), (44, 160)):
        footers: list[str] = []
        app = object.__new__(tui.App)
        app.s = config.Settings(results_dir=str(res_dir))
        app.scr = MagicMock()
        app.marked = set()
        app.st = MagicMock()
        app._results_signature = lambda: (0, 0)
        app._headline_segs = lambda txt, bg=None, failed=False: [(txt, 0)]
        ui = MagicMock()
        ui.size.return_value = (h, w)
        ui.color.return_value = 0
        ui.put.return_value = 4
        ui.busy.side_effect = lambda _m, fn: fn()
        ui.footer.side_effect = lambda txt, **kw: footers.append(txt)
        ui.key.return_value = "q"
        ui.wait_key.return_value = "q"
        app.ui = ui

        app.screen_results()
        assert any("D delete" in f for f in footers)

        footers.clear()
        app.run_detail(runs[0])
        assert any("D delete" in f for f in footers)
