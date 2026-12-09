"""Contract v1.0 & Phase 6 tests (validated in CI against upstream google-deepmind/gbench@main).

Covers:
- 6.1 Stable versioned envelope (`{schema_version, ok, data}` / `{schema_version, ok: false, error: {code, message, hint}}`),
      closed ErrorCode enum, JSON argparse errors, compact non-TTY JSON, `gbt schema [command]`
- 6.2 Upstream `gbench` `JobSpec`: `gbt plan`, `gbt run --spec <file|->`
- 6.3 Token economy & grounded answers: `--fields`, `--limit`/`--cursor`, provenance, `--idempotency-key`, `--resume`
- 6.4 Human oversight layer: approval policy (`awaiting_approval`, `approve`, `deny`), human annotations (`annotate`), `gbt view <screen> --text`
- 6.5 DeepMind ecosystem integration: Gemini CLI extension (`gemini-extension.json` + `GEMINI.md`), `llms.txt`
"""
from __future__ import annotations

import io
import json
from pathlib import Path

from conftest import make_sample_run

from gbtui import (
    agent_skill,
    cli,
    config,
    contract as C,
    db as DB,
    docs_web,
    jobs,
    mcp_server,
    policy,
    tui,
    view as V,
)


def _parse_v1(raw: str) -> dict:
    obj = json.loads(raw)
    assert obj["schema_version"] == C.SCHEMA_VERSION
    assert isinstance(obj["ok"], bool)
    if obj["ok"]:
        assert "data" in obj
    else:
        assert "error" in obj
        assert obj["error"]["code"] in C.VALID_ERROR_CODES
        assert isinstance(obj["error"]["message"], str) and obj["error"]["message"]
    return obj


# ------------------------------------------------------------------------------------------------
# 6.1 Versioned envelope, JSON argparse errors, compact non-TTY JSON, `gbt schema`
# ------------------------------------------------------------------------------------------------
def test_contract_v1_envelope_compact_and_argparse_errors(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("GBTUI_PRETTY_JSON", raising=False)

    # Compact JSON when stdout is not a TTY (pytest capsys is not a TTY)
    assert cli.main(["presets", "--json"]) == 0
    raw = capsys.readouterr().out.strip()
    assert "\n" not in raw, "Non-TTY JSON output must be single-line compact JSON"
    env = _parse_v1(raw)
    assert env["ok"] is True
    assert env["data"]["count"] >= 4

    # Pretty JSON when GBTUI_PRETTY_JSON=1 (simulating TTY)
    monkeypatch.setenv("GBTUI_PRETTY_JSON", "1")
    assert cli.main(["presets", "--json"]) == 0
    raw_pretty = capsys.readouterr().out.strip()
    assert "\n" in raw_pretty
    monkeypatch.delenv("GBTUI_PRETTY_JSON", raising=False)

    # Argparse unknown flag with `--json` emits v1.0 error envelope with code=invalid_args
    rc = cli.main(["runs", "--totally-unknown-flag", "--json"])
    assert rc == 2
    err_env = _parse_v1(capsys.readouterr().out)
    assert err_env["ok"] is False
    assert err_env["error"]["code"] == C.ErrorCode.INVALID_ARGS.value
    assert "unrecognized arguments" in err_env["error"]["message"]
    assert err_env["error"].get("hint")

    # Argparse missing required arg with `--json`
    rc2 = cli.main(["gate", "--baseline", "a", "--json"])
    assert rc2 == 2
    err_env2 = _parse_v1(capsys.readouterr().out)
    assert err_env2["ok"] is False
    assert err_env2["error"]["code"] == C.ErrorCode.INVALID_ARGS.value


def test_schema_command_validates_live_command_outputs(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-1", model="lfm3-1.7b-nvfp4", score=75.0, scaffold_id="scaf-1")
    make_sample_run(res_dir, "run-2", model="lfm3-1.7b-nvfp4", score=80.0, scaffold_id="scaf-1")

    # Top-level schema index
    assert cli.main(["schema", "--json"]) == 0
    idx_env = _parse_v1(capsys.readouterr().out)
    idx = idx_env["data"]
    assert idx["schema_version"] == "1.0"
    for cmd_name in ("run", "plan", "gate", "traces", "compare", "runs", "leaderboard", "view", "annotate", "approve", "deny"):
        assert cmd_name in idx["commands"]

    # Validate actual outputs of key commands against their own declared `output_schema`
    checks = [
        ("presets", ["presets", "--json"]),
        ("suites", ["suites", "--pillar", "Math", "--json"]),
        ("metrics", ["metrics", "--pillar", "Math", "--json"]),
        ("runs", ["runs", "--results-dir", str(res_dir), "--json"]),
        ("leaderboard", ["leaderboard", "--results-dir", str(res_dir), "--write", "--json"]),
        ("traces", ["traces", "run-1", "--results-dir", str(res_dir), "--json"]),
        ("compare", ["compare", "run-1", "run-2", "--results-dir", str(res_dir), "--json"]),
        ("gate", ["gate", "--baseline", "run-1", "--candidate", "run-2", "--results-dir", str(res_dir), "--json"]),
        ("jobs", ["jobs", "--json"]),
        ("events", ["events", "--json"]),
        ("view", ["view", "home", "--results-dir", str(res_dir), "--json"]),
    ]
    for cmd_key, argv in checks:
        assert cli.main(["schema", cmd_key, "--json"]) == 0
        sch = _parse_v1(capsys.readouterr().out)["data"]
        assert sch["command"] == cmd_key
        assert sch["input_schema"]["type"] == "object"

        rc = cli.main(argv)
        assert rc == 0
        out_raw = capsys.readouterr().out
        out_env = _parse_v1(out_raw)
        val_errs = C.validate_against_schema(out_env, sch["output_schema"])
        assert val_errs == [], f"Schema validation failed for {cmd_key}: {val_errs}"


# ------------------------------------------------------------------------------------------------
# 6.2 Upstream `JobSpec`: `gbt plan` & `gbt run --spec`
# ------------------------------------------------------------------------------------------------
def test_plan_and_run_with_upstream_jobspec(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    res_dir = tmp_path / "results"
    res_dir.mkdir()

    spec_obj = {
        "mode": "evals",
        "models": ["lfm3:1.7b-nvfp4"],
        "remote_endpoint": "http://127.0.0.1:11434/v1",
        "tokenizer": "google/gemma-3-4b-it",
        "evals": ["gsm8k"],
        "evals_only": True,
        "eval_limit": 4,
        "max_output_tokens": 1024,
    }
    spec_file = tmp_path / "job.json"
    spec_file.write_text(json.dumps(spec_obj), encoding="utf-8")

    # 1. `gbt plan --spec job.json --json`
    assert cli.main(["plan", "--spec", str(spec_file), "--results-dir", str(res_dir), "--json"]) == 0
    plan_env = _parse_v1(capsys.readouterr().out)
    plan = plan_env["data"]
    assert plan["valid"] is True
    assert plan["request_count"] == 4
    assert plan["estimated_duration_s"] > 0
    assert "--evals" in plan["argv"]
    assert plan["requirements"]["suites"] == ["gsm8k"]
    assert plan["policy"]["requires_approval"] is False

    # 2. Invalid JobSpec returns error_code == invalid_spec
    bad_file = tmp_path / "bad.json"
    bad_file.write_text(json.dumps({"mode": "evals", "remote_endpoint": "http://127.0.0.1:11434/v1"}), encoding="utf-8")
    assert cli.main(["plan", "--spec", str(bad_file), "--json"]) == 2
    bad_env = _parse_v1(capsys.readouterr().out)
    assert bad_env["ok"] is False
    assert bad_env["error"]["code"] == C.ErrorCode.INVALID_SPEC.value

    # 3. `gbt run --spec - --dry-run --json` reads JobSpec from stdin
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(spec_obj)))
    rc = cli.main(["run", "--spec", "-", "--dry-run", "--results-dir", str(res_dir), "--json"])
    assert rc == 0
    run_env = _parse_v1(capsys.readouterr().out)
    assert run_env["ok"] is True
    assert run_env["data"]["dry_run"] is True


# ------------------------------------------------------------------------------------------------
# 6.3 Token economy (--fields, --limit/--cursor), Provenance, Idempotency & Resume
# ------------------------------------------------------------------------------------------------
def test_projection_pagination_provenance_and_idempotency(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    res_dir = tmp_path / "results"
    for i in range(5):
        make_sample_run(res_dir, f"run-{i}", model=f"model-{i}-Q4_K_M", score=50.0 + i * 10.0, scaffold_id="scaf-abc")

    # Paginate runs (limit=2) with --fields projection
    collected: list[dict] = []
    cursor = None
    pages = 0
    while True:
        argv = ["runs", "--results-dir", str(res_dir), "--fields", "id,model,provenance.run_id", "--limit", "2", "--json"]
        if cursor:
            argv += ["--cursor", cursor]
        assert cli.main(argv) == 0
        env = _parse_v1(capsys.readouterr().out)
        data = env["data"]
        collected.extend(data["runs"])
        pages += 1
        cursor = data["pagination"]["next_cursor"]
        if not cursor:
            break
    assert pages == 3
    assert len(collected) == 5
    for row in collected:
        assert set(row.keys()) == {"id", "model", "provenance"}
        assert row["provenance"]["run_id"] == row["id"]

    # Leaderboard projection `--fields model,mean_pct,run_ids`
    assert cli.main(["leaderboard", "--results-dir", str(res_dir), "--fields", "model,mean_pct,run_ids", "--limit", "2", "--json"]) == 0
    lb_data = _parse_v1(capsys.readouterr().out)["data"]
    assert len(lb_data["models"]) == 2
    assert set(lb_data["models"][0].keys()) == {"model", "mean_pct", "run_ids"}
    assert lb_data["pagination"]["total"] == 5

    # Idempotency key deduplicates retries without launching a second run
    calls = []

    def _fake_run_sync(spec, settings, **kwargs):
        calls.append(spec)
        return {"ok": True, "exit_code": 0, "status": "ok", "run_id": "run-idem-1", "result_dir": str(res_dir / "run-idem-1"), "dry_run": True, "error": "", "provenance": None}

    monkeypatch.setattr("gbtui.runner.run_sync_detailed", _fake_run_sync)
    argv_run = [
        "run", "--base-url", "http://127.0.0.1:11434/v1", "--model", "lfm3:1.7b-nvfp4",
        "--tokenizer", "google/gemma-3-4b-it", "--evals", "gsm8k", "--dry-run",
        "--idempotency-key", "retry-key-42", "--results-dir", str(res_dir), "--json",
    ]
    assert cli.main(argv_run) == 0
    first = _parse_v1(capsys.readouterr().out)["data"]
    assert first["run_id"] == "run-idem-1"
    assert not first.get("idempotent_replay")
    assert len(calls) == 1

    # Second identical call with same idempotency key replays without calling runner again!
    assert cli.main(argv_run) == 0
    second = _parse_v1(capsys.readouterr().out)["data"]
    assert second["run_id"] == "run-idem-1"
    assert second["idempotent_replay"] is True
    assert len(calls) == 1

    # `--resume <run_id>` reuses run_id and forces skip_existing=True
    assert cli.main([
        "run", "--base-url", "http://127.0.0.1:11434/v1", "--model", "lfm3:1.7b-nvfp4",
        "--tokenizer", "google/gemma-3-4b-it", "--evals", "gsm8k", "--dry-run",
        "--resume", "existing-run-99", "--results-dir", str(res_dir), "--json",
    ]) == 0
    capsys.readouterr()
    assert len(calls) == 2
    assert calls[1].run_id() == "existing-run-99"
    assert calls[1].skip_existing is True


# ------------------------------------------------------------------------------------------------
# 6.4 Human Oversight: Approval Gates, Annotations & `gbt view <screen> --text`
# ------------------------------------------------------------------------------------------------
def test_approval_gates_annotations_and_tui_view(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-good", model="lfm3-1.7b-nvfp4", score=80.0, scaffold_id="scaf-1")
    make_sample_run(res_dir, "run-bad", model="lfm3-1.7b-nvfp4", score=10.0, scaffold_id="scaf-1")

    # 1. Human marks `run-bad` invalid with a reason -> visible in `gbt runs --json`, excluded from leaderboard & SQLite v_leaderboard
    assert cli.main(["annotate", "run-bad", "--invalid", "--reason", "wrong chat template", "--note", "broken stop token", "--results-dir", str(res_dir), "--json"]) == 0
    ann = _parse_v1(capsys.readouterr().out)["data"]
    assert ann["annotations"]["valid"] is False
    assert ann["annotations"]["invalid_reason"] == "wrong chat template"

    assert cli.main(["runs", "--results-dir", str(res_dir), "--json"]) == 0
    runs_data = _parse_v1(capsys.readouterr().out)["data"]["runs"]
    bad_row = next(r for r in runs_data if r["id"] == "run-bad")
    assert bad_row["valid"] is False
    assert bad_row["annotations"]["note"] == "broken stop token"

    # Leaderboard excludes invalid runs by default (so mean_score stays 80.0, not 10.0)
    assert cli.main(["leaderboard", "--results-dir", str(res_dir), "--json"]) == 0
    lb = _parse_v1(capsys.readouterr().out)["data"]
    assert lb["models"][0]["mean_score"] == 80.0

    # SQLite DB stores valid=0 and excludes invalid run from v_leaderboard
    DB.sync(res_dir)
    _, rows = DB.query(res_dir / "gbench_results.db", "SELECT run_id, valid FROM runs ORDER BY run_id")
    assert ("run-bad", 0) in rows and ("run-good", 1) in rows
    _, lb_rows = DB.query(res_dir / "gbench_results.db", "SELECT run_id FROM v_leaderboard")
    assert [r[0] for r in lb_rows] == ["run-good"]

    # 2. Approval Policy: gate `gsm8k` so agent background run enters `awaiting_approval`
    assert cli.main(["policy", "set", "--gate-suites", "gsm8k", "--json"]) == 0
    pol_data = _parse_v1(capsys.readouterr().out)["data"]
    assert pol_data["policy"]["enabled"] is True
    assert "gsm8k" in pol_data["policy"]["require_approval_for_suites"]

    # Sync run without --background is rejected with approval_required
    rc_sync = cli.main([
        "run", "--base-url", "http://127.0.0.1:11434/v1", "--model", "lfm3:1.7b-nvfp4",
        "--tokenizer", "google/gemma-3-4b-it", "--evals", "gsm8k", "--eval-limit", "2",
        "--results-dir", str(res_dir), "--json",
    ])
    assert rc_sync == 2
    sync_err = _parse_v1(capsys.readouterr().out)
    assert sync_err["error"]["code"] == C.ErrorCode.APPROVAL_REQUIRED.value

    # Background run enters `status: awaiting_approval`
    rc_bg = cli.main([
        "run", "--base-url", "http://127.0.0.1:11434/v1", "--model", "lfm3:1.7b-nvfp4",
        "--tokenizer", "google/gemma-3-4b-it", "--evals", "gsm8k", "--eval-limit", "2",
        "--background", "--results-dir", str(res_dir), "--json",
    ])
    assert rc_bg == 0
    bg_job = _parse_v1(capsys.readouterr().out)["data"]
    assert bg_job["status"] == "awaiting_approval"
    jid = bg_job["job_id"]

    # TUI Home badge surfaces awaiting approval!
    app = object.__new__(tui.App)
    app.tick = 1.0
    app.s = config.Settings(results_dir=str(res_dir))
    badge_txt, _ = app._menu_badge("4", {"active": False, "phase": "idle", "progress": (0, 0)})
    assert "approve" in badge_txt

    # `gbt view live --text` and `gbt view home --text` show the pending approval!
    for scr in V.SCREENS:
        assert cli.main(["view", scr, "--text", "--results-dir", str(res_dir)]) == 0
        txt = capsys.readouterr().out
        assert len(txt.strip()) > 10
        if scr == "live":
            assert jid in txt
        if scr == "results":
            assert "INVALID" in txt

    # Human denies the pending job -> status becomes `denied`
    assert cli.main(["deny", jid, "--reason", "not needed right now", "--json"]) == 0
    den = _parse_v1(capsys.readouterr().out)["data"]
    assert den["status"] == "denied"
    assert cli.main(["wait", jid, "--timeout", "2", "--json"]) == 2
    wait_err = _parse_v1(capsys.readouterr().out)
    assert wait_err["error"]["code"] == C.ErrorCode.APPROVAL_DENIED.value

    # Cleanly disable policy
    assert cli.main(["policy", "disable", "--json"]) == 0
    assert _parse_v1(capsys.readouterr().out)["data"]["policy"]["enabled"] is False
    assert policy.load_policy().enabled is False


# ------------------------------------------------------------------------------------------------
# 6.5 Gemini CLI Extension, `llms.txt`, and MCP `plan_job` + `view_screen`
# ------------------------------------------------------------------------------------------------
def test_gemini_extension_llms_txt_and_mcp_phase6(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-g1", model="lfm3-1.7b-nvfp4", score=82.5, scaffold_id="scaf-1")

    # 1. Gemini CLI extension export
    plug_dir = tmp_path / "plugins"
    assert cli.main(["export-plugin", "-o", str(plug_dir), "--target", "all", "--json"]) == 0
    pinfo = _parse_v1(capsys.readouterr().out)["data"]
    assert "gemini" in pinfo["targets"]
    gem_root = plug_dir / "gemini-cli" / "gbench-tui"
    assert (gem_root / "gemini-extension.json").is_file()
    assert (gem_root / "AGENTS.md").is_file()
    assert (gem_root / "GEMINI.md").is_file()
    assert (gem_root / "commands" / "gbench-smoke.toml").is_file()
    gem_manifest = json.loads((gem_root / "gemini-extension.json").read_text(encoding="utf-8"))
    assert gem_manifest["contextFileName"] == "GEMINI.md"
    assert "gbench-tui" in gem_manifest["mcpServers"]
    assert "@AGENTS.md" in (gem_root / "GEMINI.md").read_text(encoding="utf-8")
    assert "run_id" in (gem_root / "AGENTS.md").read_text(encoding="utf-8")

    # SKILL.md requires run_id citations & documents Phase 6 contract
    sk_md = agent_skill.render_skill_md()
    assert "schema_version" in sk_md
    assert "provenance.run_id" in sk_md
    assert "gbt plan" in sk_md
    assert "gbt view" in sk_md

    # 2. `llms.txt` & Gemma.ai Google Sans Code styling generated by `docs_web.write`
    site_dir = tmp_path / "site"
    docs_web.write(out_path=site_dir)
    llms_p = site_dir / "llms.txt"
    assert llms_p.is_file()
    llms_txt = llms_p.read_text(encoding="utf-8")
    assert "# gbench-tui" in llms_txt
    assert "gbt schema" in llms_txt
    assert "gbt plan" in llms_txt
    assert "Google Sans Code" in (site_dir / "style.css").read_text(encoding="utf-8")
    assert "Google+Sans+Code" in (site_dir / "index.html").read_text(encoding="utf-8")
    assert (site_dir / "contract.html").is_file()
    assert "gbench.web.schemas.JobSpec" in (site_dir / "contract.html").read_text(encoding="utf-8")
    assert not (site_dir / "harnesses.html").exists()

    # 2b. Gemma.ai + Google Sans Code styling and zero LoRA traces in results.html & leaderboard.html
    from gbtui import leaderboard as LB, results as R, results_web as RW

    assert cli.main(["annotate", "run-g1", "--invalid", "--reason", "test invalidation", "--results-dir", str(res_dir), "--json"]) == 0
    capsys.readouterr()
    runs_loaded = R.load_runs(res_dir)
    res_html = RW.to_html(runs_loaded)
    assert "Google Sans Code" in res_html
    assert "Google+Sans+Code" in res_html
    assert "lora" not in res_html.lower()
    assert "INVALID" in res_html
    assert "test invalidation" in res_html

    lb_html = LB.to_html(LB.build(runs_loaded, include_invalid=True))
    assert "Google Sans Code" in lb_html
    assert "Google+Sans+Code" in lb_html
    assert "lora" not in lb_html.lower()

    # 3. MCP tools `plan_job` and `view_screen`
    plan_resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {
            "name": "plan_job",
            "arguments": {
                "job_spec": {
                    "mode": "evals",
                    "models": ["lfm3:1.7b-nvfp4"],
                    "remote_endpoint": "http://127.0.0.1:11434/v1",
                    "tokenizer": "google/gemma-3-4b-it",
                    "evals": ["gsm8k"],
                    "evals_only": True,
                    "eval_limit": 5,
                    "max_output_tokens": 1024,
                }
            },
        },
    })
    assert plan_resp["result"]["isError"] is False
    plan_d = json.loads(plan_resp["result"]["content"][0]["text"])
    assert plan_d["valid"] is True
    assert plan_d["request_count"] == 5

    view_resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "view_screen", "arguments": {"screen": "results", "results_dir": str(res_dir)}},
    })
    assert view_resp["result"]["isError"] is False
    view_d = json.loads(view_resp["result"]["content"][0]["text"])
    assert "run-g1" in view_d["text"]

    # Clean up jobs created in tmp cache
    assert isinstance(jobs.list_jobs(), list)


def test_contract_completeness_all_commands_schemas_and_exception_safety(tmp_path: Path, capsys, monkeypatch) -> None:
    """Verify every non-server leaf command supports --json, matches its schema, and never dumps tracebacks."""
    import argparse

    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("GBTUI_PRETTY_JSON", raising=False)
    res_dir = tmp_path / "results"
    make_sample_run(res_dir, "run-gsm", model="test/model-1b", score=85.0, scaffold_id="scaf-1")
    # Create a second run with a different suite (`ifeval`) to verify gate `no_overlap` schema compliance
    other_dir = res_dir / "run-if"
    other_dir.mkdir(parents=True)
    (other_dir / "metadata.json").write_text(json.dumps({"models": ["test/model-1b"], "benchmark_mode": "evals", "gbench": {"version": "0.6.0"}}), encoding="utf-8")
    (other_dir / "summary.json").write_text(json.dumps({"models": [{"model": "test/model-1b", "eval_name": "ifeval", "score": 70.0, "metric_unit": "%", "num_samples": 1, "scaffold_id": "scaf-1", "comparable": True}]}), encoding="utf-8")
    (other_dir / "eval_ifeval.json").write_text(json.dumps({"eval_name": "ifeval", "score": 70.0, "metric_unit": "%", "num_samples": 1, "correct_samples": 1, "scaffold_id": "scaf-1", "comparable": True, "sample_traces": []}), encoding="utf-8")
    (other_dir / "gbtui.json").write_text(json.dumps({"run_id": "run-if", "status": "ok", "started": 1796500100.0, "spec": {"tier": "evals"}}), encoding="utf-8")

    # 1. Every non-server leaf command accepts --json and has an output schema
    parser = cli.build_parser()
    subs = C._collect_subparsers(parser)
    server_cmds = {"mcp", "web"}
    for name, sp in subs.items():
        if any(isinstance(a, argparse._SubParsersAction) for a in sp._actions):
            continue
        if name in server_cmds:
            continue
        flags = {opt for a in sp._actions for opt in a.option_strings}
        assert "--json" in flags, f"Leaf CLI command {name!r} is missing --json"
        root = name.split(".", 1)[0]
        assert name in C.COMMAND_OUTPUT_SCHEMAS or root in C.COMMAND_OUTPUT_SCHEMAS, f"Missing schema for {name!r}"

    # 2. BooleanOptionalAction (`--tokenizer-trust-remote-code`) reports type=boolean in schema
    assert cli.main(["schema", "endpoint.set", "--json"]) == 0
    ep_set_sch = _parse_v1(capsys.readouterr().out)["data"]
    assert ep_set_sch["input_schema"]["properties"]["tokenizer_trust_remote_code"]["type"] == "boolean"

    # 3. `gate` with non-overlapping suites (`verdict=no_overlap`, exit 2) conforms to gate output_schema
    assert cli.main(["gate", "--baseline", "run-gsm", "--candidate", "run-if", "--results-dir", str(res_dir), "--json"]) == 2
    gate_env = _parse_v1(capsys.readouterr().out)
    assert gate_env["ok"] is False
    assert gate_env["error"]["code"] == C.ErrorCode.NOT_COMPARABLE.value
    assert gate_env["data"]["verdict"] == "no_overlap"
    gate_sch = C.command_schema(parser, "gate")
    assert gate_sch is not None
    assert C.validate_against_schema(gate_env, gate_sch["output_schema"]) == []

    # 4. New --json commands (`install-skill`, `docs`, `results-web`) + nested subcommands conform to their schemas
    invocations = [
        ("install-skill", ["install-skill", "--dir", str(tmp_path / "sk"), "--json"], 0),
        ("install-skill", ["install-skill", "--status", "--json"], 0),
        ("docs", ["docs", "--results-dir", str(res_dir), "-o", str(tmp_path / "site"), "--json"], 0),
        ("results-web", ["results-web", "--results-dir", str(res_dir), "--json"], 0),
        ("endpoint.add", ["endpoint", "add", "ep1", "--base-url", "http://127.0.0.1:11434/v1", "--model", "test/model-1b", "--active", "--json"], 0),
        ("endpoint.list", ["endpoint", "list", "--json"], 0),
        ("endpoint.set", ["endpoint", "set", "ep1", "--ctx", "32768", "--json"], 0),
        ("endpoint.rm", ["endpoint", "rm", "ep1", "--json"], 0),
        ("env.list", ["env", "list", "--json"], 0),
        ("db.sync", ["db", "sync", "--results-dir", str(res_dir), "--json"], 0),
        ("db.query", ["db", "query", "SELECT run_id, status FROM runs", "--fields", "run_id", "--results-dir", str(res_dir), "--json"], 0),
        ("policy.show", ["policy", "show", "--json"], 0),
        ("docker.status", ["docker", "status", "--json"], 0),
    ]
    for cmd_key, argv, expected_rc in invocations:
        rc = cli.main(argv)
        assert rc == expected_rc, f"{cmd_key} returned {rc} instead of {expected_rc}"
        raw = capsys.readouterr().out.strip()
        assert "\n" not in raw, f"{cmd_key} was not compact JSON"
        env = _parse_v1(raw)
        sch = C.command_schema(parser, cmd_key)
        assert sch is not None
        errs = C.validate_against_schema(env, sch["output_schema"])
        assert errs == [], f"{cmd_key} schema mismatch: {errs}"
        if cmd_key == "db.query":
            assert env["data"]["columns"] == ["run_id"]

    # 5. Unexpected runtime exceptions on --json NEVER dump raw tracebacks
    monkeypatch.setattr("gbtui.cli.config.load", lambda: (_ for _ in ()).throw(PermissionError("simulated read-only fs")))
    rc_err = cli.main(["runs", "--json"])
    assert rc_err == 2
    err_env = _parse_v1(capsys.readouterr().out)
    assert err_env["ok"] is False
    assert err_env["error"]["code"] == C.ErrorCode.INTERNAL_ERROR.value
    assert "read-only" in err_env["error"]["message"]
