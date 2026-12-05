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
    assert len(app.MENU) == 13
    assert any(item[0] == "h" and item[4] == "SYSTEM" for item in app.MENU)
    assert any(item[0] == "l" and item[4] == "ANALYZE" for item in app.MENU)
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
    for fname in ("index.html", "runs.html", "categories.html", "providers.html", "harnesses.html", "database.html", "recipes.html", "tui.html", "cli.html", "style.css", "app.js", "logo-tui.png", "db-schema.png"):
        assert (site_dir / fname).is_file(), f"missing {fname}"
    db_html = (site_dir / "database.html").read_text(encoding="utf-8")
    assert "db-schema.png" in db_html
    assert "score_per_gib" in db_html
    assert "delta_pct" in db_html
    hl_html = (site_dir / "harnesses.html").read_text(encoding="utf-8")
    assert "harness-hub/harness-lens" in hl_html
    assert "opencode" in hl_html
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


def test_harness_lens_offline_compare_compat_and_cli(tmp_path: Path, capsys, monkeypatch) -> None:
    from gbtui import config, harness_lens as HL

    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))

    # Bundled offline seed contains 8 verified harnesses
    hs = HL.list_harnesses(sync_remote=False)
    ids = {x["id"] for x in hs}
    assert {"opencode", "pi", "hermes-agent", "claude-code", "codex", "openhands", "aider", "gemini-cli"} <= ids

    # Alias resolution from endpoint target harness
    ep = config.Endpoint(name="lfm3-tuned", gguf="/tmp/m.gguf", target_harness="hermes", ctx=16384)
    assert HL.resolve_harness_id(ep) == "hermes-agent"

    # Side-by-side compare
    cmp_d = HL.compare_harnesses("opencode", "pi", allow_remote=False)
    assert cmp_d["a"]["id"] == "opencode"
    assert cmp_d["b"]["id"] == "pi"
    assert len(cmp_d["dimensions"]) == 10

    # Pre-run compatibility check flags low ctx for an agent harness
    chk = HL.compatibility_check(ep, suites=["bfcl", "lcb"])
    assert chk["harness_id"] == "hermes-agent"
    assert chk["warnings"] >= 1

    # CLI subcommands
    assert cli.main(["harness-lens", "list", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) >= 8
    assert cli.main(["harness-lens", "compare", "opencode", "pi", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["a"]["id"] == "opencode"
    assert hasattr(tui.App, "screen_harness_lens")
    assert hasattr(tui.App, "screen_harness_compare")


def test_cli_subcommands(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-1", score=80.0)
    make_sample_run(res_dir, "run-2", score=92.0)

    assert cli.main(["suites", "--golden"]) == 0
    assert "math_canonical" in capsys.readouterr().out

    assert cli.main(["runs", "--results-dir", str(res_dir), "--json"]) == 0
    runs_json = json.loads(capsys.readouterr().out)
    assert len(runs_json) == 2

    assert cli.main(["leaderboard", "--results-dir", str(res_dir), "--write", "--json"]) == 0
    out = capsys.readouterr().out
    assert "Wrote " in out
    assert (res_dir / "leaderboard.html").is_file()

    assert cli.main(["compare", "run-1", "run-2", "--results-dir", str(res_dir), "--json"]) == 0
    cmp_json = json.loads(capsys.readouterr().out)
    assert cmp_json["comparable"] is True

    out_ds = tmp_path / "exported"
    assert cli.main(["export", "run-1", "--out", str(out_ds), "--format", "parquet", "--results-dir", str(res_dir)]) == 0
    assert (out_ds / "data" / "samples.parquet").is_file()
    capsys.readouterr()

    assert cli.main(["hardware", "--json"]) == 0
    hw_json = json.loads(capsys.readouterr().out)
    assert "hostname" in hw_json
