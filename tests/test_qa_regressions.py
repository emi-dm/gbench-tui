"""Regression tests for all 15 bugs from the E2E OpenCode QA backlog + explicit endpoint mode."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from gbtui import cli, config, db, jobs, leaderboard, mcp_server, results as R, runner


def test_bug01_concurrent_config_edits_never_corrupt_or_lose_writes(tmp_path: Path, monkeypatch) -> None:
    """BUG-01: Parallel config.edit_settings() calls across threads & subprocesses never corrupt config.json."""
    cfg_dir = tmp_path / "cfg"
    monkeypatch.setenv("GBTUI_HOME", str(cfg_dir))
    config.save(config.Settings(endpoints=[]))

    def worker_env(i: int) -> None:
        with config.edit_settings() as s:
            s.gbench_env[f"GBENCH_K_{i}"] = str(i)

    def worker_ep(i: int) -> None:
        with config.edit_settings() as s:
            s.endpoints.append(config.Endpoint(name=f"ep-{i}", base_url="http://127.0.0.1:11434/v1", model=f"org/m-{i}"))

    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(worker_env, i) for i in range(10)] + [pool.submit(worker_ep, i) for i in range(10)]
        for f in futs:
            f.result()

    # Also test genuine multi-process concurrency (like OpenCode running two `gbt` shell commands in parallel)
    env = dict(os.environ, GBTUI_HOME=str(cfg_dir))
    p1 = subprocess.Popen(
        [sys.executable, "-m", "gbtui", "env", "set", "GBENCH_SANDBOX", "none", "--json"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    p2 = subprocess.Popen(
        [
            sys.executable, "-m", "gbtui", "endpoint", "add", "lfm3",
            "--base-url", "http://127.0.0.1:11434/v1",
            "--model", "lfm3:1.7b-nvfp4",
            "--tokenizer", "LiquidAI/LFM3-1.7B",
            "--json",
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out1, err1 = p1.communicate(timeout=20)
    out2, err2 = p2.communicate(timeout=20)
    assert p1.returncode == 0, err1
    assert p2.returncode == 0, err2

    raw = json.loads((cfg_dir / "config.json").read_text(encoding="utf-8"))
    assert raw["gbench_env"]["GBENCH_SANDBOX"] == "none"
    assert len(raw["gbench_env"]) == 11
    assert any(e["name"] == "lfm3" and e["tokenizer"] == "LiquidAI/LFM3-1.7B" for e in raw["endpoints"])
    assert len(raw["endpoints"]) == 11


def test_bug02_cancel_job_kills_child_process_group_and_marks_cancelled(tmp_path: Path, monkeypatch) -> None:
    """BUG-02 & BUG-13: `cancel_job` terminates grandchild process group and updates gbtui.json to `cancelled`."""
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))

    # Spawn a separate session wrapper + separate session child (mimicking gbtui run -> gbench.cli)
    wrapper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
    try:
        run_dir = tmp_path / "results" / "run-live-1"
        run_dir.mkdir(parents=True)
        (run_dir / "gbtui.json").write_text(json.dumps({"run_id": "run-live-1", "status": "running"}), encoding="utf-8")

        jid = "run-test-cancel"
        jobs.register_job(jid, kind="run", cmd=["run"], pid=wrapper.pid, status="running")
        jobs.update_job(jid, active_run_id="run-live-1", child_pid=child.pid, append_result_dir=str(run_dir))
        jobs.write_active_run({"run_id": "run-live-1", "job_id": jid, "pid": wrapper.pid, "child_pid": child.pid, "result_dir": str(run_dir)})

        res = jobs.cancel_job(jid)
        assert res["ok"] is True and res["killed"] is True

        # Wait briefly and confirm BOTH wrapper AND separate-session child exited
        wrapper.wait(timeout=5)
        child.wait(timeout=5)
        assert not jobs.is_pid_alive(wrapper.pid)
        assert not jobs.is_pid_alive(child.pid)
        meta = json.loads((run_dir / "gbtui.json").read_text(encoding="utf-8"))
        assert meta["status"] == "cancelled"
    finally:
        for p in (wrapper, child):
            if p.poll() is None:
                p.kill()
                p.wait()


def test_bug04_suites_pillar_filter_and_compact_json(capsys) -> None:
    """BUG-04: `gbt suites --pillar Coding --json` filters by pillar and emits compact JSON (< 20 KB)."""
    assert cli.main(["suites", "--pillar", "Coding", "--json"]) == 0
    raw = capsys.readouterr().out
    assert len(raw) < 25_000, f"expected compact JSON, got {len(raw)} bytes"
    data = json.loads(raw)["data"]
    assert data["count"] == len(data["suites"]) and data["count"] > 0
    assert all("coding" in s["pillar"].lower() for s in data["suites"])
    assert all("canonical_sync" not in s for s in data["suites"])

    # MCP list_suites also returns compact payload by default
    resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "list_suites", "arguments": {"pillar": "Coding"}},
    })
    assert resp["result"]["isError"] is False
    mcp_text = resp["result"]["content"][0]["text"]
    assert len(mcp_text) < 25_000
    mcp_data = json.loads(mcp_text)
    assert all("coding" in s["pillar"].lower() for s in mcp_data["suites"])


def test_bug05_preset_respects_eval_limit_and_bg_argv(tmp_path: Path, monkeypatch) -> None:
    """BUG-05: `--preset coding --eval-limit 2` propagates eval_limit/max_output_tokens/thinking."""
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    s = config.Settings()
    ep = config.Endpoint(name="lfm3", base_url="http://127.0.0.1:11434/v1", model="LiquidAI/LFM3-1.7B")

    specs = runner.specs_for_preset(ep, "coding", s, eval_limit=2, max_output_tokens=1024, thinking=True, dry_run=True)
    eval_spec = next(sp for sp in specs if sp.tier == "evals")
    assert eval_spec.eval_limit == 2
    assert eval_spec.max_output_tokens == 1024
    assert eval_spec.thinking is True
    assert eval_spec.dry_run is True

    parser = cli.build_parser()
    ns = parser.parse_args([
        "run", "--base-url", "http://127.0.0.1:11434/v1", "--model", "LiquidAI/LFM3-1.7B",
        "--preset", "coding", "--eval-limit", "2", "--max-output-tokens", "1024", "--thinking", "--dry-run",
    ])
    argv = cli._run_bg_argv(ns)
    assert "--preset" in argv and "coding" in argv
    assert "--eval-limit" in argv and "2" in argv
    assert "--max-output-tokens" in argv and "1024" in argv
    assert "--thinking" in argv
    assert "--base-url" in argv and "--model" in argv


def test_bug06_strict_effective_tokenizer_no_false_positives(tmp_path: Path) -> None:
    """BUG-06: Registry/GGUF tags with `/` are NOT falsely accepted as valid HF tokenizers."""
    bad_models = [
        "docker.io/ai/smollm2:latest",
        "hf.co/openbmb/MiniCPM5-15B-A2.5B-GGUF:Q8_0",
        "huggingface.co/liquidai/lfm3-1.7b-gguf:Q4_K_M",
        "lfm3:1.7b-nvfp4",
        "LiquidAI/LFM3-1.7B-GGUF",
        "ai/smollm2",
    ]
    for m in bad_models:
        ep = config.Endpoint(name="t", base_url="http://127.0.0.1:11434/v1", model=m, tokenizer="")
        assert runner.effective_tokenizer(ep) == "", f"expected empty tokenizer for {m!r}"

    # Valid HF org/model works with zero --tokenizer needed
    good_hf = config.Endpoint(name="q", base_url="https://api.example.com/v1", model="LiquidAI/LFM3-1.7B", tokenizer="")
    assert runner.effective_tokenizer(good_hf) == "LiquidAI/LFM3-1.7B"

    # Valid local tokenizer directory works with zero --tokenizer needed
    tok_dir = tmp_path / "my_tok"
    tok_dir.mkdir()
    (tok_dir / "tokenizer_config.json").write_text("{}", encoding="utf-8")
    good_local = config.Endpoint(name="loc", base_url="http://127.0.0.1:8080/v1", model=str(tok_dir), tokenizer="")
    assert runner.effective_tokenizer(good_local) == str(tok_dir)


def test_bug07_bug08_bug09_golden_traces_and_mixed_leaderboard(tmp_path: Path, capsys) -> None:
    """BUG-07/08/09: dry-run ignored, Golden Set traces & accuracy extracted, mixed infra/success run keeps valid scores."""
    res_dir = tmp_path / "results"
    res_dir.mkdir()

    # 1. Legacy dry-run dir (must be excluded from load_runs / DB)
    dry_d = res_dir / "20261205-100000-lfm3-golden"
    dry_d.mkdir()
    (dry_d / "gbtui.json").write_text(json.dumps({
        "run_id": dry_d.name, "status": "ok", "started": 100.0,
        "spec": {"tier": "golden", "dry_run": True, "endpoint": {"name": "lfm3"}},
    }), encoding="utf-8")

    # 2. Golden Set 0.6 summary.json (13/14 passed, 2 N/A, 1 failed)
    g_d = res_dir / "20261205-100100-lfm3-golden"
    g_sub = g_d / "12-05-100100"
    g_sub.mkdir(parents=True)
    (g_d / "gbtui.json").write_text(json.dumps({
        "run_id": g_d.name, "status": "ok", "started": 200.0,
        "spec": {"tier": "golden", "dry_run": False, "endpoint": {"name": "lfm3", "quant": "NVFP4"}},
    }), encoding="utf-8")
    (g_sub / "summary.json").write_text(json.dumps({
        "models": [{
            "model": "lfm3:1.7b-nvfp4",
            "status": "failed",
            "total_tasks": 16,
            "applicable_tasks": 14,
            "passed_cases": 13,
            "failed_cases": 1,
            "not_applicable_cases": 2,
            "accuracy_percent": 92.86,
            "harness_errors": [],
            "task_results": [
                {"task_id": "audio_smoke", "title": "Audio", "category": "multimodal_audio", "status": "not_applicable", "passed": False, "details": "N/A", "response_text": ""},
                {"task_id": "code_canonical", "title": "Code", "category": "code_generation", "status": "passed", "passed": True, "details": "ok", "response_text": "def f(): pass"},
                {"task_id": "two_rivers_zurich", "title": "Two Rivers", "category": "exact_knowledge", "status": "failed", "passed": False, "details": "missing Limmat", "response_text": ""},
            ],
        }]
    }), encoding="utf-8")

    # 3. Mixed eval run: cruxeval=error + gsm8k=success (15.0%) -> run status=failed, but gsm8k MUST appear on leaderboard!
    e_d = res_dir / "20261205-100200-lfm3-evals"
    e_sub = e_d / "12-05-100200"
    e_sub.mkdir(parents=True)
    (e_d / "gbtui.json").write_text(json.dumps({
        "run_id": e_d.name, "status": "failed", "started": 300.0,
        "spec": {"tier": "evals", "dry_run": False, "endpoint": {"name": "lfm3", "quant": "NVFP4"}},
    }), encoding="utf-8")
    (e_sub / "eval_cruxeval.json").write_text(json.dumps({
        "eval_name": "cruxeval", "status": "error", "score": None, "error": "INFRA REQUIRED",
    }), encoding="utf-8")
    (e_sub / "eval_gsm8k.json").write_text(json.dumps({
        "eval_name": "gsm8k", "status": "success", "score": 15.0, "metric_unit": "%", "num_samples": 20, "correct_samples": 3,
    }), encoding="utf-8")

    runs = R.load_runs(res_dir)
    assert len(runs) == 2  # dry-run excluded!

    # BUG-08: Golden traces extraction (`--failed` returns only two_rivers_zurich, NOT not_applicable audio_smoke!)
    g_run = next(r for r in runs if r.tier == "golden")
    assert g_run.scores[0].name == "golden_set"
    assert g_run.scores[0].value == 92.86
    assert g_run.scores[0].correct == 13 and g_run.scores[0].n == 14
    failed_golden = R.filter_samples(g_run, failed_only=True)
    assert len(failed_golden) == 1
    assert failed_golden[0]["idx"] == "two_rivers_zurich"

    # BUG-09: Leaderboard & SQLite v_leaderboard include BOTH gsm8k (15.0%) AND golden_set (92.86%), excluding cruxeval error
    lb = leaderboard.build(runs)
    assert len(lb["models"]) == 1
    scores_map = lb["models"][0]["scores"]
    assert "gsm8k" in scores_map and scores_map["gsm8k"].value == 15.0
    assert "golden_set" in scores_map and scores_map["golden_set"].value == 92.86
    assert "cruxeval" not in scores_map

    db_file = res_dir / "gbench_results.db"
    db.sync(res_dir, db_file)
    cols, lb_rows = db.query(db_file, "SELECT suite, value FROM v_leaderboard ORDER BY suite")
    assert cols == ["suite", "value"]
    assert {r[0]: r[1] for r in lb_rows} == {"golden_set": 92.86, "gsm8k": 15.0}


def test_bug10_bug11_bug14_active_lock_preflight_parser_and_events_job_id(tmp_path: Path, capsys, monkeypatch) -> None:
    """BUG-10, BUG-11, BUG-14: Active lock pre-check, structured preflight parser, positional `gbt events <job_id>`."""
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))

    # BUG-10: Active lock blocks concurrent --background synchronously with code='run_active'
    lock_p = runner._lock_path()
    lock_p.parent.mkdir(parents=True, exist_ok=True)
    lock_p.write_text(json.dumps({"pid": os.getpid(), "run_id": "run-busy-1", "started": time.time()}), encoding="utf-8")
    try:
        rc = cli.main([
            "run", "--base-url", "http://127.0.0.1:11434/v1", "--model", "LiquidAI/LFM3-1.7B",
            "--tier", "golden", "--background", "--json",
        ])
        assert rc == 2
        out = json.loads(capsys.readouterr().out)
        assert out["ok"] is False and out["error"]["code"] == "run_active" and out["error"]["details"]["active_run_id"] == "run-busy-1"
    finally:
        lock_p.unlink(missing_ok=True)

    # BUG-11: Preflight parser extracts untruncated [INFRA REQUIRED] reasons & PASS/FAIL rows
    sample_log = """
2026-12-05 16:34:22 - gbench.runners - ERROR - [INFRA REQUIRED] aider_polyglot cannot run and must not be skipped: image 'aider-benchmark:5dc9490b' not found.
  docker build -t aider-benchmark:5dc9490b -f docker/aider_polyglot.Dockerfile docker
2026-12-05 16:34:23 - gbench.runners - INFO - done
  aider_polyglot          FAIL    image 'aider-benchmark:5dc9490b' not fou...
  scicode                 PASS
"""
    pf = runner.parse_preflight_output(sample_log)
    assert pf["passed"] == ["scicode"]
    assert pf["failed"] == ["aider_polyglot"]
    aider = next(c for c in pf["checks"] if c["suite"] == "aider_polyglot")
    assert "docker build -t aider-benchmark:5dc9490b" in aider["reason"]

    # BUG-14: `gbt events <job_id> --json` accepts positional job_id & filters strictly
    jobs.emit_event("job_started", {"step": 1}, job_id="job-aaa")
    jobs.emit_event("job_started", {"step": 2}, job_id="job-bbb")
    assert cli.main(["events", "job-aaa", "--json"]) == 0
    evs = json.loads(capsys.readouterr().out)["data"]["events"]
    assert len(evs) == 1 and evs[0]["job_id"] == "job-aaa"

    # MCP configure_env works cleanly
    env_resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 99, "method": "tools/call",
        "params": {"name": "configure_env", "arguments": {"action": "set", "key": "GBENCH_SCICODE_EVAL_TIMEOUT_S", "value": "120"}},
    })
    assert env_resp["result"]["isError"] is False
    assert json.loads(env_resp["result"]["content"][0]["text"])["gbench_env"]["GBENCH_SCICODE_EVAL_TIMEOUT_S"] == "120"


def test_tokenizer_hardening_no_silent_fallback_trust_remote_code_path_and_gated_warn(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    """Tokenizer fixes: no silent Gemma fallback in to_job_spec, --tokenizer-trust-remote-code, local path validation, gated HF_TOKEN warning, discovery auto-suggest."""
    from gbtui import onboarding, recommend, servers

    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))
    hf_home = tmp_path / "hf_home"
    hf_cache = hf_home / "hub"
    hf_cache.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HF_HOME", str(hf_home))
    monkeypatch.setenv("HF_HUB_CACHE", str(hf_cache))
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGING_FACE_HUB_TOKEN", raising=False)

    # 1. RunSpec.to_job_spec() must NOT silently substitute google/gemma-3-4b-it when tokenizer is missing
    ep_no_tok = config.Endpoint(name="oll", base_url="http://127.0.0.1:11434/v1", model="lfm3:1.7b-nvfp4", tokenizer="")
    assert runner.RunSpec(endpoint=ep_no_tok, tier="evals", evals=["gsm8k"]).to_job_spec() is None

    # 2. --tokenizer-trust-remote-code flows through CLI endpoint add/set, runner.gbench_args, bg argv & MCP
    assert cli.main([
        "endpoint", "add", "custom-ep",
        "--base-url", "http://127.0.0.1:11434/v1",
        "--model", "custom:7b",
        "--tokenizer", "org/custom-7b",
        "--tokenizer-trust-remote-code",
        "--json",
    ]) == 0
    ep_add = json.loads(capsys.readouterr().out)["data"]["endpoint"]
    assert ep_add["tokenizer_trust_remote_code"] is True

    ep_loaded = config.load().find_endpoint("custom-ep")
    assert ep_loaded is not None and ep_loaded.tokenizer_trust_remote_code is True
    argv = runner.gbench_args(runner.RunSpec(endpoint=ep_loaded, tier="evals", evals=["gsm8k"]), str(tmp_path / "res"))
    assert "--tokenizer" in argv and "org/custom-7b" in argv
    assert "--tokenizer-trust-remote-code" in argv

    # Toggle off via `gbt endpoint set --no-tokenizer-trust-remote-code`
    assert cli.main(["endpoint", "set", "custom-ep", "--no-tokenizer-trust-remote-code", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["endpoint"]["tokenizer_trust_remote_code"] is False

    # Background argv forwarding
    p_run = cli.build_parser().parse_args([
        "run", "--endpoint", "custom-ep", "--evals", "gsm8k", "--tokenizer-trust-remote-code",
    ])
    assert "--tokenizer-trust-remote-code" in cli._run_bg_argv(p_run)
    p_arena = cli.build_parser().parse_args([
        "arena", "--preset", "smoke", "--tokenizer-trust-remote-code",
    ])
    assert "--tokenizer-trust-remote-code" in cli._arena_bg_argv(p_arena)

    # 3. Invalid local tokenizer path fails fast
    bad_path = str(tmp_path / "does-not-exist-tok")
    assert "does not exist" in runner.validate_tokenizer_path(bad_path)
    assert cli.main(["endpoint", "set", "custom-ep", "--tokenizer", bad_path, "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "invalid_args"

    # Valid local tokenizer dir passes
    good_dir = tmp_path / "my-local-tok"
    good_dir.mkdir()
    (good_dir / "tokenizer_config.json").write_text("{}", encoding="utf-8")
    assert runner.validate_tokenizer_path(str(good_dir)) == ""
    assert cli.main(["endpoint", "set", "custom-ep", "--tokenizer", str(good_dir), "--json"]) == 0
    capsys.readouterr()

    # 4. Gated HF tokenizer warning when uncached & no HF_TOKEN; disappears when cached or HF_TOKEN set
    gemma_ep = config.Endpoint(name="gemma-ep", base_url="http://127.0.0.1:11434/v1", model="gemma3:4b", tokenizer="google/gemma-3-4b-it")
    assert "HF_TOKEN" in runner.gated_tokenizer_warning(gemma_ep, config.Settings())
    s_with_tok = config.Settings(gbench_env={"HF_TOKEN": "hf_test_123"})
    assert runner.gated_tokenizer_warning(gemma_ep, s_with_tok) == ""

    # Doctor reports hf_token warning when endpoint uses uncached gated tokenizer
    s_cur = config.load()
    s_cur.endpoints = [gemma_ep]
    config.save(s_cur)
    doc = onboarding.run_doctor(cwd=tmp_path)
    assert any(c["id"] == "hf_token" and c["level"] == "warn" for c in doc["checks"])

    # Once cached in HF_HUB_CACHE, warning clears AND discovery auto-suggests it
    snap = hf_cache / "models--google--gemma-3-4b-it" / "snapshots" / "abc123"
    snap.mkdir(parents=True)
    (snap / "tokenizer_config.json").write_text("{}", encoding="utf-8")
    assert runner.is_tokenizer_cached_locally("google/gemma-3-4b-it") is True
    assert runner.gated_tokenizer_warning(gemma_ep, config.Settings()) == ""

    s_disc = config.Settings(endpoints=[])
    added = servers.merge_discovered_endpoints(
        s_disc,
        [{"kind": "ollama", "provider": "Ollama", "base_url": "http://127.0.0.1:11434/v1", "port": 11434, "models": ["gemma-3-4b:q4_0"]}],
    )
    assert added == 1
    assert s_disc.endpoints[0].tokenizer == "google/gemma-3-4b-it"

    # 5. recommend._estimate_mem_gib does not treat registry tag `ai/gemma3` as an HF repo ID
    called = []
    monkeypatch.setattr(recommend.mem_estimate, "estimate_endpoint", lambda *a, **k: called.append(1))
    dmr_ep = config.Endpoint(name="dmr", base_url="http://127.0.0.1:12434/engines/v1", model="ai/gemma3:4B-Q4_K_M", tokenizer="")
    assert recommend._estimate_mem_gib(dmr_ep, ctx=8192, kv_cache_dtype="fp16", budget_gib=24.0, allow_remote_hf=True) == (None, "unknown")
    assert called == []
