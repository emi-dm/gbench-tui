"""Comprehensive tests for Agentic Roadmap features (Phases 1–5):
- Phase 1: `gbt traces`, `gbt compare --details`, `gbt gate`, async jobs, NDJSON events, hooks & JSON parity
- Phase 2: Native MCP stdio server (`gbt mcp`), `gbt install-mcp`, `gbt export-plugin`, upgraded `SKILL.md`
- Phase 3: Split-Pane Mission Control (`effective_snapshot`, active run registry, `_results_signature`, TUI hooks)
- Phase 4: Hardware x hf-mem x verbatim gbench recommender (`gbt recommend` + `--emit-config`)
- Phase 5: Curated workflow playbooks & `agentic.html` offline docs page
"""
from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

from conftest import make_sample_run

from gbtui import (
    agent_skill,
    cli,
    config,
    jobs,
    mcp_server,
    recommend,
    runner,
    tui,
)


def _make_divergent_runs(res_dir: Path) -> tuple[Path, Path]:
    """Create baseline (run-a: pass idx 0 & 1, 100%) and candidate (run-b: pass idx 0, fail idx 1, 50%)."""
    ra = make_sample_run(res_dir, "run-a", model="qwen3-8b-Q4_K_M", score=100.0, scaffold_id="scaf-same")
    # Make both samples pass in run-a
    ev_a = ra / "eval_gsm8k_gemma.json"
    d_a = json.loads(ev_a.read_text(encoding="utf-8"))
    for tr in d_a["sample_traces"]:
        tr["correct"] = True
        tr["response"] = "42"
    ev_a.write_text(json.dumps(d_a, indent=2), encoding="utf-8")

    rb = make_sample_run(res_dir, "run-b", model="qwen3-8b-Q4_K_M", score=50.0, scaffold_id="scaf-same")
    ev_b = rb / "eval_gsm8k_gemma.json"
    d_b = json.loads(ev_b.read_text(encoding="utf-8"))
    d_b["sample_traces"][0]["correct"] = True
    d_b["sample_traces"][1]["correct"] = False
    d_b["sample_traces"][1]["response"] = "wrong answer " * 40
    ev_b.write_text(json.dumps(d_b, indent=2), encoding="utf-8")
    return ra, rb


# ------------------------------------------------------------------------------------------------
# Phase 1: traces, compare --details, gate, JSON parity
# ------------------------------------------------------------------------------------------------
def test_traces_compare_details_and_gate(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    res_dir = tmp_path / "results"
    _make_divergent_runs(res_dir)

    # 1. `gbt traces --failed --truncate 30 --json`
    assert cli.main(["traces", "run-b", "--failed", "--benchmark", "gsm8k", "--truncate", "30", "--results-dir", str(res_dir), "--json"]) == 0
    tr_out = json.loads(capsys.readouterr().out)["data"]
    assert tr_out["count"] == 1
    samp = tr_out["samples"][0]
    assert samp["passed"] is False
    assert samp["idx"] == 1
    assert samp.get("truncated") is True
    assert "truncated" in samp["response"]

    # Sample ref lookup (`gsm8k:0`)
    assert cli.main(["traces", "run-b", "--sample", "gsm8k:0", "--results-dir", str(res_dir), "--json"]) == 0
    tr_ref = json.loads(capsys.readouterr().out)["data"]
    assert tr_ref["count"] == 1
    assert tr_ref["samples"][0]["passed"] is True

    # 2. `gbt compare --details --json` exposes sample regression diffs
    assert cli.main(["compare", "run-a", "run-b", "--details", "--results-dir", str(res_dir), "--json"]) == 0
    cmp_out = json.loads(capsys.readouterr().out)["data"]
    assert cmp_out["regressions"] == 1
    assert len(cmp_out["regression_samples"]) == 1
    assert cmp_out["regression_samples"][0]["a"]["passed"] is True
    assert cmp_out["regression_samples"][0]["b"]["passed"] is False

    # 3. `gbt gate`: fail (exit 1) when candidate drops 50 pts > max_regression 2.0
    rc_fail = cli.main(["gate", "--baseline", "run-a", "--candidate", "run-b", "--max-regression", "2.0", "--results-dir", str(res_dir), "--json"])
    assert rc_fail == 1
    gate_fail_env = json.loads(capsys.readouterr().out)
    assert gate_fail_env["ok"] is False and gate_fail_env["error"]["code"] == "gate_failed"
    gate_fail = gate_fail_env["data"]
    assert gate_fail["verdict"] == "fail"
    assert gate_fail["passed"] is False
    assert len(gate_fail["failed_benchmarks"]) == 1
    assert gate_fail["regressed_samples_count"] == 1

    # `gbt gate`: pass (exit 0) when comparing candidate -> baseline (+50 pts improvement)
    rc_pass = cli.main(["gate", "--baseline", "run-b", "--candidate", "run-a", "--max-regression", "2.0", "--results-dir", str(res_dir), "--json"])
    assert rc_pass == 0
    gate_pass = json.loads(capsys.readouterr().out)["data"]
    assert gate_pass["verdict"] == "pass"
    assert gate_pass["passed"] is True

    # `gbt gate`: not comparable (exit 2) when scaffolds diverge & --require-comparable is set
    make_sample_run(res_dir, "run-c", model="qwen3-8b-Q4_K_M", score=100.0, scaffold_id="scaf-OTHER")
    rc_nc = cli.main([
        "gate", "--baseline", "run-a", "--candidate", "run-c",
        "--require-comparable", "--results-dir", str(res_dir), "--json",
    ])
    assert rc_nc == 2
    gate_nc_env = json.loads(capsys.readouterr().out)
    assert gate_nc_env["ok"] is False and gate_nc_env["error"]["code"] == "not_comparable"
    gate_nc = gate_nc_env["data"]
    assert gate_nc["verdict"] == "not_comparable"

    # 4. JSON parity on report & export
    assert cli.main(["report", "--results-dir", str(res_dir), "--json"]) == 0
    rep_j = json.loads(capsys.readouterr().out)["data"]
    assert Path(rep_j["html"]).is_file()

    out_ds = tmp_path / "exp-json"
    assert cli.main(["export", "run-b", "-o", str(out_ds), "--filter", "failed", "--results-dir", str(res_dir), "--json"]) == 0
    exp_j = json.loads(capsys.readouterr().out)["data"]
    assert exp_j["samples"] == 1


# ------------------------------------------------------------------------------------------------
# Phase 1.3 & Phase 3: Active runs, Jobs, Events, Hooks & Mission Control TUI
# ------------------------------------------------------------------------------------------------
def test_jobs_events_hooks_and_mission_control(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    res_dir = tmp_path / "results"
    res_dir.mkdir()

    # Active run registry + stale PID pruning
    jobs.write_active_run({
        "run_id": "20261205-ext-mcp",
        "job_id": "run-test-1",
        "origin": "mcp",
        "pid": os.getpid(),
        "phase": "running",
        "progress": [7, 20],
        "current": "gsm8k",
        "endpoint_name": "qwen3-q4",
        "endpoint_url": "http://127.0.0.1:8080/v1",
        "tier": "evals",
        "result_dir": str(res_dir / "20261205-ext-mcp"),
        "recent_lines": ["Running eval: gsm8k", "api_key=sk-secret-1234567890abcdef"],
    })
    # Write a stale run with a dead PID
    jobs.write_active_run({
        "run_id": "20261205-stale",
        "pid": 99999999,
        "phase": "running",
    })
    active = jobs.list_active_runs(prune_stale=True)
    assert len(active) == 1
    assert active[0]["run_id"] == "20261205-ext-mcp"

    # Mission Control: runner.effective_snapshot() auto-attaches to external active run
    monkeypatch.setattr(jobs, "list_active_runs", lambda prune_stale=True, exclude_pid=None: active)
    snap = runner.effective_snapshot()
    assert snap["active"] is True
    assert snap["external"] is True
    assert snap["origin"] == "mcp"
    assert snap["progress"] == (7, 20)
    assert snap["endpoint_name"] == "qwen3-q4"

    # Home badge reflects external MCP origin
    app = object.__new__(tui.App)
    app.tick = 1.0
    app.s = config.Settings(results_dir=str(res_dir))
    badge_txt, _ = app._menu_badge("4", snap)
    assert "MCP" in badge_txt and "7/20" in badge_txt

    # Results signature changes when a new run lands in results_dir
    sig1 = app._results_signature()
    make_sample_run(res_dir, "run-new", score=88.0)
    sig2 = app._results_signature()
    assert sig2 != sig1

    # Restore real list_active_runs and clean up
    monkeypatch.undo()
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    jobs.remove_active_run("20261205-ext-mcp")
    assert jobs.list_active_runs(prune_stale=True) == []

    # Structured NDJSON events + CLI `gbt events`
    buf = io.StringIO()
    jobs.emit_event("run_started", {"run_id": "r-ev-1", "tier": "evals"}, origin="mcp", job_id="job-1", stream=buf)
    jobs.emit_event("run_finished", {"run_id": "r-ev-1", "status": "ok"}, origin="mcp", job_id="job-1", stream=buf)
    streamed = [json.loads(ln) for ln in buf.getvalue().splitlines()]
    assert [e["event"] for e in streamed] == ["run_started", "run_finished"]

    assert cli.main(["events", "--event", "run_finished", "--json"]) == 0
    evs = json.loads(capsys.readouterr().out)["data"]["events"]
    assert len(evs) == 1 and evs[0]["run_id"] == "r-ev-1"

    # Completion hook execution
    marker = tmp_path / "hook_out.txt"
    hres = jobs.run_on_complete_hook(
        f"{sys.executable} -c \"import os, pathlib; pathlib.Path({str(marker)!r}).write_text(os.environ['GBTUI_RUN_ID'] + ':' + os.environ['GBTUI_STATUS'])\"",
        {"run_id": "r-hook-1", "status": "ok", "exit_code": 0},
    )
    assert hres is not None and hres["ok"] is True
    assert marker.read_text(encoding="utf-8") == "r-hook-1:ok"

    # Job registry & CLI `gbt jobs` / `gbt status`
    rec = jobs.register_job("job-test-1", kind="run", cmd=["gbt", "run"], origin="mcp", status="ok")
    jobs.update_job("job-test-1", append_run_id="r-ev-1", exit_code=0)
    assert cli.main(["jobs", "--json"]) == 0
    j_out = json.loads(capsys.readouterr().out)["data"]
    assert any(j["job_id"] == rec["job_id"] for j in j_out["jobs"])
    assert cli.main(["status", "job-test-1", "--json"]) == 0
    st_out = json.loads(capsys.readouterr().out)["data"]
    assert st_out["run_ids"] == ["r-ev-1"]


# ------------------------------------------------------------------------------------------------
# Phase 2: Native MCP server, install-mcp, export-plugin & upgraded SKILL.md
# ------------------------------------------------------------------------------------------------
def test_mcp_server_protocol_tools_resources_prompts_and_stdio(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    res_dir = tmp_path / "results"
    _make_divergent_runs(res_dir)
    s = config.Settings(
        endpoints=[config.Endpoint(name="qwen3-8b-q4", base_url="http://127.0.0.1:8080/v1", model="qwen3-8b-Q4_K_M", est_mem_gb=6.5)],
        active="qwen3-8b-q4",
        results_dir=str(res_dir),
    )
    config.save(s)

    # 1. Initialize & ping
    init_resp = mcp_server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})
    assert init_resp is not None
    assert init_resp["result"]["protocolVersion"] == "2025-03-26"
    assert init_resp["result"]["serverInfo"]["name"] == "gbench-tui"
    assert mcp_server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert mcp_server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"] == {}

    # 2. tools/list
    tools_resp = mcp_server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    tool_names = [t["name"] for t in tools_resp["result"]["tools"]]
    assert len(tool_names) == len(set(tool_names)), "duplicate MCP tool names"
    assert {
        "get_environment", "configure_env", "configure_endpoint", "estimate_memory",
        "list_suites", "plan_job", "preflight_run", "start_run", "start_arena",
        "view_screen", "get_job_status", "cancel_job", "inspect_traces", "compare_runs",
        "check_gate", "query_results_db", "recommend_model",
    } <= set(tool_names)
    assert "harness_inspect" not in tool_names and "harness_check" not in tool_names

    # 3. tools/call: inspect_traces, compare_runs, check_gate, query_results_db, recommend_model
    tr_resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
        "params": {"name": "inspect_traces", "arguments": {"run_id": "run-b", "failed_only": True, "results_dir": str(res_dir)}},
    })
    assert tr_resp["result"]["isError"] is False
    tr_data = json.loads(tr_resp["result"]["content"][0]["text"])
    assert tr_data["count"] == 1

    gate_resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 5, "method": "tools/call",
        "params": {"name": "check_gate", "arguments": {"baseline": "run-a", "candidate": "run-b", "max_regression": 2.0, "results_dir": str(res_dir)}},
    })
    gate_data = json.loads(gate_resp["result"]["content"][0]["text"])
    assert gate_data["verdict"] == "fail"

    db_resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 6, "method": "tools/call",
        "params": {"name": "query_results_db", "arguments": {"sql": "SELECT run_id FROM runs ORDER BY run_id", "results_dir": str(res_dir)}},
    })
    db_data = json.loads(db_resp["result"]["content"][0]["text"])
    assert db_data["count"] == 2

    rec_resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 7, "method": "tools/call",
        "params": {"name": "recommend_model", "arguments": {"harness": "claude-code", "pillar": "all", "emit_config": True, "results_dir": str(res_dir)}},
    })
    rec_data = json.loads(rec_resp["result"]["content"][0]["text"])
    assert rec_data["recommended"] is not None
    assert rec_data["emitted_config"]["harness"] == "claude-code"

    # Unknown tool returns structured isError=True without crashing
    err_resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 8, "method": "tools/call",
        "params": {"name": "nonexistent_tool", "arguments": {}},
    })
    assert err_resp["result"]["isError"] is True

    # 4. resources/list & resources/read
    res_list = mcp_server.handle_message({"jsonrpc": "2.0", "id": 9, "method": "resources/list"})
    uris = {r["uri"] for r in res_list["result"]["resources"]}
    assert {"gbt://context", "gbt://hardware", "gbt://endpoints", "gbt://leaderboard", "gbt://runs/latest"} == uris
    for uri in uris:
        rr = mcp_server.handle_message({"jsonrpc": "2.0", "id": 10, "method": "resources/read", "params": {"uri": uri}})
        parsed = json.loads(rr["result"]["contents"][0]["text"])
        assert isinstance(parsed, dict)

    # 5. prompts/list & prompts/get
    pr_list = mcp_server.handle_message({"jsonrpc": "2.0", "id": 11, "method": "prompts/list"})
    pnames = {p["name"] for p in pr_list["result"]["prompts"]}
    assert {"gbench-smoke", "gbench-arena", "gbench-diagnose", "gbench-gate"} == pnames
    pg = mcp_server.handle_message({"jsonrpc": "2.0", "id": 12, "method": "prompts/get", "params": {"name": "gbench-diagnose"}})
    assert "gbt traces" in pg["result"]["messages"][0]["content"]["text"]

    # 6. Stdio framing: NDJSON + Content-Length LSP framing
    nd_in = io.BytesIO((json.dumps({"jsonrpc": "2.0", "id": 100, "method": "ping"}) + "\n").encode("utf-8"))
    nd_out = io.BytesIO()
    assert mcp_server.serve_stdio(stdin=nd_in, stdout=nd_out) == 0
    assert json.loads(nd_out.getvalue().decode("utf-8").strip())["id"] == 100

    lsp_body = json.dumps({"jsonrpc": "2.0", "id": 101, "method": "ping"}).encode("utf-8")
    lsp_in = io.BytesIO(f"Content-Length: {len(lsp_body)}\r\n\r\n".encode("ascii") + lsp_body)
    lsp_out = io.BytesIO()
    assert mcp_server.serve_stdio(stdin=lsp_in, stdout=lsp_out) == 0
    raw_lsp = lsp_out.getvalue()
    assert raw_lsp.startswith(b"Content-Length:")
    assert json.loads(raw_lsp.split(b"\r\n\r\n", 1)[1].decode("utf-8"))["id"] == 101


def test_install_mcp_export_plugin_and_skill_polish(tmp_path: Path, capsys) -> None:
    # Existing MCP config must not be clobbered!
    mcp_file = tmp_path / "mcp_config.json"
    mcp_file.write_text(json.dumps({"mcpServers": {"other-server": {"command": "foo", "args": []}}}), encoding="utf-8")

    assert cli.main(["install-mcp", "--file", str(mcp_file), "--json"]) == 0
    capsys.readouterr()
    merged = json.loads(mcp_file.read_text(encoding="utf-8"))
    assert "other-server" in merged["mcpServers"]
    exp_cmd, exp_args = agent_skill.default_mcp_command()
    assert merged["mcpServers"]["gbench-tui"] == {"command": exp_cmd, "args": exp_args}
    assert Path(exp_cmd).is_absolute()

    # OpenCode schema with explicit --command gbt
    oc_file = tmp_path / "opencode.json"
    assert cli.main(["install-mcp", "--file", str(oc_file), "--schema", "opencode", "--command", "gbt", "--json"]) == 0
    capsys.readouterr()
    oc_cfg = json.loads(oc_file.read_text(encoding="utf-8"))
    assert oc_cfg["mcp"]["gbench-tui"]["command"] == ["gbt", "mcp"]

    # Uninstall removes ONLY gbench-tui
    assert cli.main(["install-mcp", "--file", str(mcp_file), "--uninstall", "--json"]) == 0
    capsys.readouterr()
    after = json.loads(mcp_file.read_text(encoding="utf-8"))
    assert "other-server" in after["mcpServers"]
    assert "gbench-tui" not in after["mcpServers"]

    # Export Antigravity, Claude Code & Gemini CLI plugin bundles
    plug_dir = tmp_path / "plugins"
    assert cli.main(["export-plugin", "-o", str(plug_dir), "--target", "all", "--json"]) == 0
    plug_info = json.loads(capsys.readouterr().out)["data"]
    assert plug_info["count"] >= 18
    assert (plug_dir / "antigravity" / "gbench-tui" / "plugin.json").is_file()
    assert (plug_dir / "antigravity" / "gbench-tui" / "mcp_config.json").is_file()
    assert (plug_dir / "antigravity" / "gbench-tui" / "workflows" / "gbench-smoke.md").is_file()
    assert (plug_dir / "claude-code" / "gbench-tui" / ".claude-plugin" / "plugin.json").is_file()
    assert (plug_dir / "claude-code" / "gbench-tui" / "commands" / "gbench-gate.md").is_file()
    assert (plug_dir / "claude-code" / "gbench-tui" / ".mcp.json").is_file()

    # Skill polish: no duplicate `### 7.`, includes `agy` target & new commands
    sk_md = agent_skill.render_skill_md()
    assert sk_md.count("### 7.") == 1
    assert "gbt mcp" in sk_md and "gbt gate" in sk_md and "gbt traces" in sk_md and "gbt recommend" in sk_md
    assert any(t["key"] == "agy" for t in agent_skill.skill_targets())
    assert hasattr(tui.App, "screen_install_mcp")


# ------------------------------------------------------------------------------------------------
# Phase 4 & Phase 5: Recommend + Provider Snippets + Agentic Docs Page
# ------------------------------------------------------------------------------------------------
def test_recommend_model_and_agentic_docs(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-small", model="gemma3-4b-Q4_K_M", score=84.0)
    make_sample_run(res_dir, "run-huge", model="qwen3-72b-Q8_0", score=95.0)

    s = config.Settings(
        endpoints=[
            config.Endpoint(name="gemma3-4b-Q4_K_M", base_url="http://127.0.0.1:11434/v1", model="gemma3:4b", est_mem_gb=4.2, ctx=32768),
            config.Endpoint(name="qwen3-72b-Q8_0", base_url="http://127.0.0.1:8080/v1", model="qwen3:72b", est_mem_gb=90.0, ctx=32768),
            config.Endpoint(name="untested-8b", base_url="http://127.0.0.1:11434/v1", model="qwen3:8b", est_mem_gb=6.0, ctx=32768),
        ],
        active="gemma3-4b-Q4_K_M",
        results_dir=str(res_dir),
    )
    config.save(s)

    # Simulate a 24 GiB machine so qwen3-72b (90 GiB) exceeds cap while gemma3-4b (4.2 GiB) fits
    monkeypatch.setattr(
        recommend,
        "_detect_memory_budget",
        lambda: {"budget_gib": 24.0, "source": "gpu_vram", "summary": "1 GPU · 24.0 GiB VRAM", "gpu_count": 1, "gpu_model": "TestGPU"},
    )

    assert cli.main(["recommend", "--harness", "opencode", "--pillar", "all", "--emit-config", "--results-dir", str(res_dir), "--json"]) == 0
    rec = json.loads(capsys.readouterr().out)["data"]
    assert rec["recommended"]["endpoint"] == "gemma3-4b-Q4_K_M"
    assert rec["recommended"]["fits_memory"] is True
    assert rec["recommended"]["pareto_optimal"] is True
    assert "untested-8b" in rec["unbenchmarked_endpoints"]
    assert "gbt run --endpoint untested-8b" in rec["suggested_benchmark_cmd"]
    assert rec["emitted_config"]["harness"] == "opencode"
    assert "opencode.json" in rec["emitted_config"]["target_file"]

    # Check other harness config emitters (secret-free)
    for hid in ("claude-code", "codex", "aider"):
        em = recommend.emit_harness_config(rec["recommended"], harness=hid)
        assert em["harness"] == hid
        assert em["snippet"]

    # Phase 5: offline docs site includes interactive agentic.html (SVG diagram, MCP explorer, setup tabs & playbooks)
    site_dir = tmp_path / "docs-site"
    assert cli.main(["docs", "--out", str(site_dir)]) == 0
    capsys.readouterr()
    ag_html = (site_dir / "agentic.html").read_text(encoding="utf-8")
    assert "<svg" in ag_html
    assert "agSetupTabs" in ag_html
    assert "agToolList" in ag_html
    assert "agWfTabs" in ag_html
    assert "configure_endpoint" in ag_html
    assert "gbt mcp" in ag_html
    assert "gbench-arena" in ag_html
    assert "recommend_model" in ag_html
    cli_html = (site_dir / "cli.html").read_text(encoding="utf-8")
    assert "gbt endpoint set" in cli_html
    assert "gbt gate" in cli_html


def test_real_subprocess_mcp_stdio_and_background_run_dry_run(tmp_path: Path, monkeypatch) -> None:
    """Verify `python -m gbtui mcp` over real stdio pipes emits pure JSON-RPC with zero stdout noise,
    and `python -m gbtui run --dry-run --background --json` + `wait` completes cleanly end-to-end.
    """
    import subprocess

    cfg_dir = tmp_path / "cfg"
    cache_dir = tmp_path / "cache"
    res_dir = tmp_path / "results"
    monkeypatch.setenv("GBTUI_HOME", str(cfg_dir))
    monkeypatch.setenv("GBTUI_CACHE", str(cache_dir))

    s = config.Settings(
        endpoints=[
            config.Endpoint(
                name="smoke-ep",
                base_url="http://127.0.0.1:11434/v1",
                model="gemma3:4b",
                tokenizer="google/gemma-3-4b-it",
            )
        ],
        active="smoke-ep",
        results_dir=str(res_dir),
    )
    config.save(s)

    env = dict(os.environ)
    env["GBTUI_HOME"] = str(cfg_dir)
    env["GBTUI_CACHE"] = str(cache_dir)

    # 1. Real `python -m gbtui mcp` subprocess over stdin/stdout
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "gbt://endpoints"}},
        {"jsonrpc": "2.0", "id": 4, "method": "prompts/list"},
    ]
    wire_in = "".join(json.dumps(r) + "\n" for r in reqs)
    proc = subprocess.run(
        [sys.executable, "-m", "gbtui", "mcp"],
        input=wire_in,
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}"
    resp_lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert len(resp_lines) == 4, f"expected 4 JSON-RPC responses, got: {proc.stdout!r}"
    parsed = [json.loads(ln) for ln in resp_lines]
    assert parsed[0]["result"]["serverInfo"]["name"] == "gbench-tui"
    assert len(parsed[1]["result"]["tools"]) >= 14
    ep_payload = json.loads(parsed[2]["result"]["contents"][0]["text"])
    assert ep_payload["active"] == "smoke-ep"
    assert len(parsed[3]["result"]["prompts"]) == 4

    # 2. Real detached background run (`--dry-run --background --json`) + `wait --json`
    bg = subprocess.run(
        [
            sys.executable, "-m", "gbtui", "run",
            "--endpoint", "smoke-ep", "--tier", "evals", "--evals", "gsm8k",
            "--dry-run", "--results-dir", str(res_dir), "--background", "--json",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
        check=False,
    )
    assert bg.returncode == 0, f"stderr={bg.stderr}"
    job_info = json.loads(bg.stdout)["data"]
    jid = job_info["job_id"]
    assert jid.startswith("run-")

    wt = subprocess.run(
        [sys.executable, "-m", "gbtui", "wait", jid, "--timeout", "30", "--json"],
        capture_output=True,
        text=True,
        env=env,
        timeout=35,
        check=False,
    )
    assert wt.returncode == 0, f"stdout={wt.stdout} stderr={wt.stderr}"
    w_env = json.loads(wt.stdout)
    assert w_env["ok"] is True
    w_info = w_env["data"]
    assert w_info["job"]["status"] == "ok"
    assert len(w_info["job"]["run_ids"]) == 1
    assert (cache_dir / "events.jsonl").is_file()


def test_agent_found_regressions_preset_dry_run_tokenizer_and_clean_json_errors(tmp_path: Path, capsys, monkeypatch) -> None:
    """Regression tests for real agent-discovered issues:
    1. `--preset ... --dry-run` propagates `dry_run=True` (both sync and `--background`).
    2. Missing `--tokenizer` fails fast with actionable JSON error; `gbt endpoint set --tokenizer` & `--tokenizer` override fix it.
    3. Every `--json` CLI error path returns valid JSON with exit code 2 and zero Python tracebacks.
    """
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    res_dir = tmp_path / "results"
    res_dir.mkdir()

    s = config.Settings(
        endpoints=[config.Endpoint(name="ollama-lfm3-1.7b-nvfp4", base_url="http://127.0.0.1:11434/v1", model="lfm3:1.7b-nvfp4")],
        active="ollama-lfm3-1.7b-nvfp4",
        results_dir=str(res_dir),
    )
    config.save(s)

    # 1. `specs_for_preset(..., dry_run=True)` sets dry_run on EVERY step, and `_run_bg_argv` includes `--dry-run` with `--preset`
    ep = s.endpoints[0]
    specs = runner.specs_for_preset(ep, "smoke", s, dry_run=True)
    assert len(specs) >= 2 and all(sp.dry_run is True for sp in specs)
    p_args = cli.build_parser().parse_args(["run", "--endpoint", ep.name, "--preset", "smoke", "--dry-run", "--tokenizer", "google/gemma-3-4b-it"])
    bg_argv = cli._run_bg_argv(p_args)
    assert "--preset" in bg_argv and "--dry-run" in bg_argv and "--tokenizer" in bg_argv

    # 2. Running without tokenizer fails fast with clean JSON error + hint (never runs real golden!)
    rc_notok = cli.main(["run", "--endpoint", ep.name, "--preset", "smoke", "--dry-run", "--json"])
    assert rc_notok == 2
    err_j = json.loads(capsys.readouterr().out)
    assert err_j["ok"] is False and err_j["error"]["code"] == "tokenizer_missing" and "--tokenizer" in err_j["error"]["message"]

    # Configure tokenizer via `gbt endpoint set` and verify `gbt endpoint list --json`
    assert cli.main(["endpoint", "set", "lfm3:1.7b-nvfp4", "--tokenizer", "google/gemma-3-4b-it", "--json"]) == 0
    upd_env = json.loads(capsys.readouterr().out)
    assert upd_env["ok"] is True
    assert upd_env["data"]["endpoint"]["effective_tokenizer"] == "google/gemma-3-4b-it"

    assert cli.main(["endpoint", "list", "--json"]) == 0
    lst_j = json.loads(capsys.readouterr().out)["data"]
    assert lst_j["endpoints"][0]["effective_tokenizer"] == "google/gemma-3-4b-it"

    # Also test MCP `configure_endpoint`
    mcp_upd = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 50, "method": "tools/call",
        "params": {"name": "configure_endpoint", "arguments": {"endpoint": ep.name, "ctx": 32768}},
    })
    assert mcp_upd["result"]["isError"] is False
    assert json.loads(mcp_upd["result"]["content"][0]["text"])["endpoint"]["ctx"] == 32768

    # 3. Clean JSON errors (zero tracebacks) on bad agent inputs
    for bad_argv in (
        ["mem", "unknown-ollama:7b-q4", "--json"],
        ["mem", "nonexistent-ep", "--json"],
        ["traces", "nonexistent-run", "--results-dir", str(res_dir), "--json"],
        ["compare", "no-a", "no-b", "--results-dir", str(res_dir), "--json"],
        ["db", "query", "DROP TABLE runs", "--results-dir", str(res_dir), "--json"],
    ):
        rc = cli.main(bad_argv)
        assert rc == 2, f"expected rc=2 for {bad_argv}, got {rc}"
        out = capsys.readouterr()
        assert "Traceback" not in (out.out + out.err)
        parsed = json.loads(out.out)
        assert parsed["schema_version"] == "1.0" and parsed["ok"] is False and parsed["error"]["message"]

    # 4. One-shot `gbt context --json`, `gbt presets --json` & MCP `get_environment` (no autodiscovery)
    from gbtui import context as CTX

    monkeypatch.setattr(CTX, "docker_status", lambda timeout=2.0: {"installed": True, "running": True, "version": "29.10.1", "binary": "/usr/local/bin/docker"})

    assert cli.main(["context", "--json"]) == 0
    ctx_j = json.loads(capsys.readouterr().out)["data"]
    assert ctx_j["docker"]["running"] is True
    assert ctx_j["docker"]["version"] == "29.10.1"
    assert "engines" not in ctx_j
    assert ctx_j["agent_guidance"]["ask_before_running"] is True
    assert ctx_j["agent_guidance"]["explicit_endpoint_mode"] is True
    assert any(p["name"] == "coding" for p in ctx_j["presets"])

    assert cli.main(["presets", "--json"]) == 0
    pre_j = json.loads(capsys.readouterr().out)["data"]["presets"]
    assert any(p["name"] == "smoke" and p["requires_docker"] is False for p in pre_j)

    env_resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 60, "method": "tools/call",
        "params": {"name": "get_environment", "arguments": {}},
    })
    assert env_resp["result"]["isError"] is False
    env_data = json.loads(env_resp["result"]["content"][0]["text"])
    assert env_data["agent_guidance"]["ask_before_running"] is True
    assert "gbt context --json" in agent_skill.render_skill_md()
    assert cli._find_repo_venv_python() is None or cli._find_repo_venv_python().is_file()


def test_setup_and_doctor_clean_onboarding(tmp_path: Path, capsys, monkeypatch) -> None:
    """Verify `gbt setup` initializes clean config (zero autodiscovery), installs detected agent Skills only by
    default, registers MCP only with `--with-mcp` (including OpenCode `opencode.jsonc` precedence &
    `~/.opencode/skills`), and `gbt doctor --json` passes.
    """
    from gbtui import context as CTX, onboarding

    fake_home = tmp_path / "home"
    (fake_home / ".gemini" / "config").mkdir(parents=True)
    (fake_home / ".config" / "opencode").mkdir(parents=True)
    (fake_home / ".config" / "opencode" / "opencode.jsonc").write_text(
        '// OpenCode v2 JSONC config\n{\n  "providers": {},\n}\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("GBTUI_HOME", str(fake_home / ".config" / "gbench-tui"))
    monkeypatch.setenv("GBTUI_CACHE", str(fake_home / ".cache" / "gbench-tui"))

    monkeypatch.setattr(CTX, "docker_status", lambda timeout=2.0: {"installed": True, "running": True, "version": "29.10.1", "binary": "/usr/local/bin/docker"})

    # Default: CLI + Skill only — MCP is opt-in, no agent MCP config is touched
    assert cli.main(["setup", "--agents", "auto", "--json"]) == 0
    setup_env = json.loads(capsys.readouterr().out)
    assert setup_env["ok"] is True
    setup_out = setup_env["data"]
    assert setup_out["with_mcp"] is False
    assert setup_out["mcp_registered"] == []
    assert {x["key"] for x in setup_out["skills_installed"]} == {"agents", "agy", "opencode"}
    assert not (fake_home / ".gemini" / "config" / "mcp_config.json").exists()
    assert "gbench-tui" not in (agent_skill.load_json_config(fake_home / ".config" / "opencode" / "opencode.jsonc").get("mcp") or {})

    # Unregistered MCP is optional info, not a warning
    assert cli.main(["doctor", "--json"]) == 0
    doc_out = json.loads(capsys.readouterr().out)["data"]
    assert next(c for c in doc_out["checks"] if c["id"] == "mcp")["level"] == "info"

    # Opt-in: `--with-mcp` registers the native MCP server in detected agents
    assert cli.main(["setup", "--agents", "auto", "--with-mcp", "--json"]) == 0
    setup_out = json.loads(capsys.readouterr().out)["data"]
    assert setup_out["with_mcp"] is True
    assert {x["key"] for x in setup_out["mcp_registered"]} == {"agy", "opencode"}
    assert (fake_home / ".gemini" / "config" / "mcp_config.json").is_file()
    assert (fake_home / ".opencode" / "skills" / "gbench-tui" / "SKILL.md").is_file()
    # OpenCode v2 `opencode.jsonc` must receive the `mcp.gbench-tui` entry (not ignored `opencode.json`)
    oc_cfg = agent_skill.load_json_config(fake_home / ".config" / "opencode" / "opencode.jsonc")
    assert "gbench-tui" in (oc_cfg.get("mcp") or {})

    # Clean slate: zero auto-saved or dummy placeholder endpoints
    saved = config.load()
    assert saved.endpoints == []
    assert saved.active == ""

    # `gbt doctor --json` verifies the registered MCP binaries & reports zero failures
    rc_doc = cli.main(["doctor", "--json"])
    assert rc_doc == 0
    doc_env = json.loads(capsys.readouterr().out)
    assert doc_env["ok"] is True
    doc_out = doc_env["data"]
    mcp_chk = next(c for c in doc_out["checks"] if c["id"] == "mcp")
    assert mcp_chk["level"] == "ok"
    assert onboarding.detect_installed_agents(home=fake_home)["mcp_keys"] == ["agy", "opencode"]

    # `gbt env set/list/unset` + security guard refusing secrets
    assert cli.main(["env", "set", "GBENCH_SANDBOX", "none", "--json"]) == 0
    env_set = json.loads(capsys.readouterr().out)
    assert env_set["ok"] is True and env_set["data"]["gbench_env"]["GBENCH_SANDBOX"] == "none"

    assert cli.main(["env", "set", "GBENCH_API_KEY", "secret", "--json"]) == 2
    env_bad = json.loads(capsys.readouterr().out)
    assert env_bad["ok"] is False and env_bad["error"]["code"] == "secret_rejected"

    assert cli.main(["env", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["gbench_env"]["GBENCH_SANDBOX"] == "none"

    assert cli.main(["env", "unset", "GBENCH_SANDBOX", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["removed"] is True



