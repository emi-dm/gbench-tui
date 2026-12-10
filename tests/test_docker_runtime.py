"""Tests for the Linux Docker gbench execution runtime (`docker/Dockerfile.gbench`, `docker_runtime`, CLI/runner/planner)."""
from __future__ import annotations

import json
from pathlib import Path

from gbtui import cli, config, docker_runtime, planner, runner


def test_dockerfile_exists_and_installs_bwrap_and_gbench() -> None:
    df = docker_runtime.dockerfile_path()
    assert df.is_file()
    txt = df.read_text(encoding="utf-8")
    assert "bubblewrap" in txt
    assert "google-deepmind/gbench.git" in txt
    assert 'ENTRYPOINT ["python", "-m", "gbench.cli"]' in txt


def test_rewrite_url_for_docker() -> None:
    assert docker_runtime.rewrite_url_for_docker("http://127.0.0.1:11434/v1") == "http://host.docker.internal:11434/v1"
    assert docker_runtime.rewrite_url_for_docker("http://localhost:8080/v1") == "http://host.docker.internal:8080/v1"
    assert docker_runtime.rewrite_url_for_docker("http://0.0.0.0:12434/engines/v1") == "http://host.docker.internal:12434/engines/v1"
    assert docker_runtime.rewrite_url_for_docker("http://[::1]:1234/v1") == "http://host.docker.internal:1234/v1"
    # Remote APIs must stay untouched
    assert docker_runtime.rewrite_url_for_docker("https://api.openai.com/v1") == "https://api.openai.com/v1"


def test_resolve_runtime_modes(monkeypatch) -> None:
    assert config.RunDefaults().runtime == "auto"
    assert docker_runtime.normalize_runtime(None) == "auto"
    assert docker_runtime.resolve_runtime("host", "evals", ["cruxeval"])[0] is False
    assert docker_runtime.resolve_runtime("docker", "evals", ["gsm8k"])[0] is True
    monkeypatch.setattr(docker_runtime.sys, "platform", "darwin")
    assert docker_runtime.resolve_runtime("auto", "evals", ["cruxeval"])[0] is True
    assert docker_runtime.resolve_runtime("auto", "evals", ["lcb"])[0] is True
    assert docker_runtime.resolve_runtime("auto", "evals", ["codeforces"])[0] is True
    assert docker_runtime.resolve_runtime("auto", "evals", ["scicode"])[0] is True
    assert docker_runtime.resolve_runtime("auto", "evals", ["gsm8k"])[0] is False
    assert docker_runtime.resolve_runtime("auto", "evals", ["bigcodebench"])[0] is False
    monkeypatch.setattr(docker_runtime.sys, "platform", "linux")
    assert docker_runtime.resolve_runtime("auto", "evals", ["cruxeval"])[0] is False
    assert docker_runtime.resolve_runtime("auto", "evals", ["scicode"])[0] is False


def test_build_docker_run_cmd_mounts_rewrites_and_never_leaks_secrets(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf_home"))
    out_dir = tmp_path / "results" / "run-1"
    tok_dir = tmp_path / "local-tok"
    tok_dir.mkdir(parents=True)
    (tok_dir / "tokenizer_config.json").write_text("{}", encoding="utf-8")
    plug_dir = tmp_path / "plugins"
    plug_dir.mkdir()

    s = config.Settings(
        sandbox_memory_gb=6,
        sandbox_cpus=4,
        gbench_env={"GBENCH_SANDBOX": "required", "HF_TOKEN": "hf_SUPER_SECRET_TOKEN"},
    )
    ep = config.Endpoint(
        name="lfm3",
        base_url="http://127.0.0.1:11434/v1",
        model="lfm3:1.7b-nvfp4",
        tokenizer=str(tok_dir),
        api_key_env="MY_SECRET_KEY",
    )
    sp = runner.RunSpec(endpoint=ep, tier="evals", evals=["cruxeval"], eval_limit=5, runtime="docker")
    cli_argv = runner.gbench_args(sp, str(out_dir), plugin_dirs=[str(plug_dir)])[1:]
    env = {
        "PYTHONUNBUFFERED": "1",
        "HF_TOKEN": "hf_SUPER_SECRET_TOKEN",
        "MY_SECRET_KEY": "sk-live-secret-999",
        "GBENCH_SANDBOX": "required",
    }

    cmd, cname = docker_runtime.build_docker_run_cmd(
        cli_argv,
        out_dir=out_dir,
        settings=s,
        env=env,
        run_id="run-1",
        api_key_env="MY_SECRET_KEY",
        local_tokenizer=str(tok_dir),
        plugin_dirs=[str(plug_dir)],
    )
    joined = " ".join(cmd)

    # Container setup & mounts
    assert cmd[:4] == ["docker", "run", "--rm", "--init"]
    assert cname.startswith("gbt-run-1-")
    assert "--memory" in cmd and "6g" in cmd
    assert "--cpus" in cmd and "4" in cmd
    assert "--add-host=host.docker.internal:host-gateway" in cmd
    assert "--cap-add=SYS_ADMIN" in cmd
    assert "--cap-add=NET_ADMIN" in cmd
    assert "--security-opt=seccomp=unconfined" in cmd
    assert f"{out_dir.resolve()}:/results" in cmd
    assert f"{tok_dir.resolve()}:/tokenizer:ro" in cmd
    assert f"{plug_dir.resolve()}:/plugins/0:ro" in cmd

    # Rewritten gbench args inside container
    assert "http://host.docker.internal:11434/v1" in cmd
    assert "http://127.0.0.1:11434/v1" not in cmd
    assert "/results" in cmd
    assert "/tokenizer" in cmd
    assert "/plugins/0" in cmd

    # Secrets passed by env var name only — NEVER literal values in argv!
    assert "hf_SUPER_SECRET_TOKEN" not in joined
    assert "sk-live-secret-999" not in joined
    assert "-e HF_TOKEN" in joined
    assert "-e MY_SECRET_KEY" in joined
    assert "-e GBENCH_SANDBOX" in joined

    # Host GBENCH_SANDBOX=none (macOS workaround) must NOT weaken bubblewrap inside Docker
    s_none = config.Settings(gbench_env={"GBENCH_SANDBOX": "none"})
    cmd_none, _ = docker_runtime.build_docker_run_cmd(
        cli_argv, out_dir=out_dir, settings=s_none, env={"GBENCH_SANDBOX": "none"}, run_id="run-2"
    )
    assert "-e GBENCH_SANDBOX" not in " ".join(cmd_none)


def test_command_preview_cli_flags_and_planner_docker_runtime(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("GBTUI_CACHE", str(tmp_path / "cache"))

    ep = config.Endpoint(name="oll", base_url="http://127.0.0.1:11434/v1", model="lfm3:1.7b-nvfp4", tokenizer="LiquidAI/LFM3-1.7B")
    sp_dk = runner.RunSpec(endpoint=ep, tier="evals", evals=["cruxeval"], eval_limit=5, runtime="docker")
    prev = runner.command_preview(sp_dk, results_dir="/tmp/r1")
    assert prev.startswith("docker run --rm --init gbench-tui/gbench:latest ")
    assert "http://host.docker.internal:11434/v1" in prev
    assert "--results-dir /results" in prev

    # CLI parser & background argv forwarding
    p_run = cli.build_parser().parse_args([
        "run", "--base-url", "http://127.0.0.1:11434/v1", "--model", "LiquidAI/LFM3-1.7B",
        "--evals", "cruxeval", "--runtime", "docker",
    ])
    assert "--runtime" in cli._run_bg_argv(p_run) and "docker" in cli._run_bg_argv(p_run)
    p_batch = cli.build_parser().parse_args(["run", "--endpoints", "oll", "--preset", "coding", "--runtime", "auto"])
    assert "--runtime" in cli._run_bg_argv(p_batch) and "auto" in cli._run_bg_argv(p_batch)

    # `gbt docker status --json` works cleanly with mocked Docker status
    monkeypatch.setattr(
        docker_runtime,
        "runtime_status",
        lambda settings=None, image=None, timeout=2.0: {
            "installed": True,
            "running": True,
            "server_version": "27.0.0",
            "error": "",
            "image": docker_runtime.DEFAULT_IMAGE,
            "image_ready": True,
            "image_info": {"exists": True, "image": docker_runtime.DEFAULT_IMAGE, "size": "1.20 GiB"},
            "dockerfile": str(docker_runtime.dockerfile_path()),
            "ready": True,
        },
    )
    assert cli.main(["docker", "status", "--json"]) == 0
    dk_out = json.loads(capsys.readouterr().out)
    assert dk_out["ok"] is True and dk_out["data"]["image_ready"] is True

    # Planner reflects Docker runtime cleanly on macOS
    monkeypatch.setattr(planner.sys, "platform", "darwin")
    monkeypatch.setattr(planner.CTX, "docker_status", lambda timeout=2.0: {"installed": True, "running": True, "version": "27.0.0", "binary": "/usr/local/bin/docker", "error": ""})
    monkeypatch.setattr(docker_runtime, "image_info", lambda image=docker_runtime.DEFAULT_IMAGE, timeout=3.0: {"exists": True, "image": image})
    js = sp_dk.to_job_spec()
    assert js is not None
    pl = planner.plan_job_spec(js, config.Settings(), runtime="docker")
    assert pl["requirements"]["runtime"] == "docker"
    assert pl["requirements"]["gbench_docker_image_ready"] is True
    assert pl["requirements"]["platform_warnings"] == []

    # Planner warns when forcing --runtime docker on a Docker-native suite like bigcodebench
    sp_bcb = runner.RunSpec(endpoint=ep, tier="evals", evals=["bigcodebench"], eval_limit=2, runtime="docker")
    js_bcb = sp_bcb.to_job_spec()
    assert js_bcb is not None
    pl_bcb = planner.plan_job_spec(js_bcb, config.Settings(), runtime="docker")
    assert any("--runtime host" in w for w in pl_bcb["requirements"]["platform_warnings"])

    # MCP manage_docker tool works cleanly
    from gbtui import mcp_server
    mcp_resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 77, "method": "tools/call",
        "params": {"name": "manage_docker", "arguments": {"action": "status"}},
    })
    assert mcp_resp is not None and mcp_resp["result"]["isError"] is False
    assert json.loads(mcp_resp["result"]["content"][0]["text"])["image_ready"] is True
