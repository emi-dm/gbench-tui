"""Zero-to-ready onboarding (`gbt setup`) and environment diagnostics (`gbt doctor`).

Designed so a brand-new user can go from nothing to a fully connected `gbench-tui` + coding-agent
setup in one step (`curl ... | sh` or `uv tool install ... && gbt setup`), and diagnose PATH,
virtualenv, Docker, sandbox, saved endpoints, Skills, or MCP misconfigurations in one second (`gbt doctor`).
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import gbench

from . import __version__, agent_skill, config, context as CTX


def detect_installed_agents(home: Path | None = None) -> dict[str, list[str]]:
    """Detect which AI coding agent ecosystems exist on this machine."""
    h = home or Path.home()
    skill_keys: list[str] = ["agents"]  # Universal ~/.agents/skills standard is always safe & recommended
    mcp_keys: list[str] = []

    if (h / ".gemini").exists():
        skill_keys.append("agy")
        mcp_keys.append("agy")
    if (h / ".claude").exists() or (h / ".claude.json").exists():
        skill_keys.append("claude")
        mcp_keys.append("claude")
    if (h / ".cursor").exists():
        skill_keys.append("cursor")
        mcp_keys.append("cursor")
    if (h / ".opencode").exists() or (h / ".config" / "opencode").exists():
        skill_keys.append("opencode")
    if (h / ".config" / "opencode").exists():
        mcp_keys.append("opencode")

    return {"skill_keys": skill_keys, "mcp_keys": mcp_keys}


def run_setup(
    *,
    agents_mode: str = "auto",
    timeout: float = 0.8,
    command_bin: str = "auto",
    cwd: Path | None = None,
    with_mcp: bool = False,
) -> dict[str, Any]:
    """One-command onboarding: initialize clean config and install the Agent Skill (`SKILL.md`).

    CLI (`--json`) + Agent Skill is the primary agent integration: zero idle processes and zero schema
    tokens injected into non-benchmark chats. The native MCP server is opt-in (`with_mcp=True`, i.e.
    `gbt setup --with-mcp` or `gbt install-mcp`) for MCP-only clients or explicitly typed tools.
    """
    s = config.load()

    detected = detect_installed_agents()
    all_skill_targets = agent_skill.skill_targets(cwd=cwd)
    all_mcp_targets = agent_skill.mcp_targets(cwd=cwd)

    if agents_mode == "none":
        chosen_skills: list[dict[str, Any]] = []
        chosen_mcps: list[dict[str, Any]] = []
    elif agents_mode == "all":
        chosen_skills = all_skill_targets
        chosen_mcps = all_mcp_targets
    else:
        sk_set = set(detected["skill_keys"])
        mc_set = set(detected["mcp_keys"])
        chosen_skills = [t for t in all_skill_targets if t["key"] in sk_set]
        chosen_mcps = [t for t in all_mcp_targets if t["key"] in mc_set]
    if not with_mcp:
        chosen_mcps = []

    skills_installed: list[dict[str, str]] = []
    for t in chosen_skills:
        p = agent_skill.install_skill(t["dir"])
        skills_installed.append({"key": t["key"], "path": str(p)})

    mcp_registered: list[dict[str, str]] = []
    for t in chosen_mcps:
        p = agent_skill.install_mcp(t["path"], command=command_bin, schema=t["schema"])
        mcp_registered.append({"key": t["key"], "path": str(p)})

    env_ctx = CTX.get_environment_context(s, timeout=timeout)
    cmd_bin, cmd_args = agent_skill.default_mcp_command() if (not command_bin or command_bin == "auto") else (command_bin, ["mcp"])

    next_steps: list[str] = [
        "Smoke test: `gbt run --base-url <url> --model <model_id> [--tokenizer <hf_id>] --preset smoke --dry-run`",
        "Save endpoint: `gbt endpoint add <name> --base-url <url> --model <model_id> --active`",
    ]
    if not with_mcp:
        next_steps.append("Optional MCP (no-terminal clients): `gbt install-mcp --target <agent>`")
    elif not mcp_registered and agents_mode == "auto":
        next_steps.append("No agent config detected; MCP: `gbt install-mcp --target <agent>`")
    needs_tok = env_ctx["summary"]["needs_tokenizer_endpoints"]
    if needs_tok:
        first_ep = needs_tok[0]
        next_steps.append(
            f"{len(needs_tok)} saved endpoint(s) need `--tokenizer` for gbench (e.g. `gbt endpoint set {first_ep} --tokenizer <hf_repo>`)"
        )
    if not env_ctx["docker"]["running"]:
        next_steps.append("Start Docker if you plan to run Docker-sandboxed Coding suites (`bigcodebench`, `multipl_e`, `swe_bench_*`)")

    return {
        "ok": True,
        "version": __version__,
        "gbench_version": str(getattr(gbench, "__version__", "unknown")),
        "mcp_command": [cmd_bin, *cmd_args],
        "with_mcp": with_mcp,
        "detected_agents": detected,
        "skills_installed": skills_installed,
        "mcp_registered": mcp_registered,
        "summary": env_ctx["summary"],
        "docker": env_ctx["docker"],
        "next_steps": next_steps,
    }


def _check_mcp_entry_command(path: Path, schema: str) -> tuple[bool, str]:
    """Verify the `gbench-tui` command registered in an MCP JSON/JSONC file points to an executable binary."""
    data = agent_skill.load_json_config(path)
    if not data:
        return (False, f"unreadable or empty JSON/JSONC: {path}")
    root_key = "mcp" if schema == "opencode" else "mcpServers"
    entry = (data.get(root_key) or {}).get(agent_skill.MCP_SERVER_NAME)
    if not isinstance(entry, dict):
        return (False, "entry missing")
    raw_cmd = entry.get("command")
    cmd = raw_cmd[0] if isinstance(raw_cmd, list) and raw_cmd else str(raw_cmd or "")
    if not cmd:
        return (False, "empty command")
    p = Path(cmd)
    if p.is_absolute():
        if p.is_file() and os.access(p, os.X_OK):
            return (True, str(p))
        return (False, f"binary not found or not executable: {p}")
    resolved = shutil.which(cmd)
    if resolved:
        return (True, f"{cmd} -> {resolved}")
    return (False, f"`{cmd}` not found in PATH")


def run_doctor(*, timeout: float = 0.8, cwd: Path | None = None) -> dict[str, Any]:
    """Audit gbench-tui runtime, PATH shims, Docker, sandbox, saved endpoints, Skills & MCP configs."""
    checks: list[dict[str, Any]] = []

    def add(check_id: str, level: str, title: str, detail: str, fix: str = "") -> None:
        checks.append({"id": check_id, "level": level, "title": title, "detail": detail, "fix": fix})

    # 1. Runtime & gbench
    gb_ver = str(getattr(gbench, "__version__", "unknown"))
    add("runtime", "ok", f"gbench-tui v{__version__} + gbench {gb_ver}", f"Python {sys.version.split()[0]} ({sys.executable})")

    # 1b. transformers (required by gbench Golden chat-template & tokenizer checks)
    if importlib.util.find_spec("transformers") is not None:
        add("transformers", "ok", "`transformers` installed", "Required for gbench Golden chat-template & --tokenizer checks.")
    else:
        add(
            "transformers",
            "fail",
            "`transformers` is missing from this Python environment",
            "gbench Golden Set chat-template cases fail with harness errors without `transformers`.",
            "Run `uv sync` (or `uv tool install --force .`) to install dependencies.",
        )

    # 2. PATH / shim health
    which_gbt = shutil.which("gbt")
    expected_cmd, _ = agent_skill.default_mcp_command()
    if not which_gbt:
        add(
            "path",
            "warn",
            "`gbt` is not on your shell PATH",
            f"Current binary: {expected_cmd}",
            "Install globally with `uv tool install --force .` or add `~/.local/bin` to your PATH.",
        )
    elif Path(which_gbt).resolve() != Path(expected_cmd).resolve():
        add(
            "path",
            "warn",
            "`gbt` on PATH differs from current virtualenv binary",
            f"PATH resolves to {which_gbt}, while current env uses {expected_cmd}.",
            "Run `uv tool install --force .` (or `gbt install-mcp --target all` to pin the working binary).",
        )
    else:
        add("path", "ok", "`gbt` on PATH matches active environment", which_gbt)

    # 3. Environment snapshot (Docker, sandbox, saved endpoints, tokenizers)
    s = config.load()
    ctx = CTX.get_environment_context(s, timeout=timeout)
    rt = ctx.get("runtime") or {}
    if rt.get("bwrap_available"):
        add("sandbox", "ok", "bubblewrap (`bwrap`) sandbox available", f"GBENCH_SANDBOX={rt.get('gbench_sandbox', 'required')}")
    elif rt.get("gbench_sandbox") == "none":
        macos_caveat = (
            " Note: on macOS, `cruxeval` and `lcb` still require Linux `prctl`/bubblewrap; Golden `code_canonical` and `scicode` work on host."
            if sys.platform == "darwin"
            else ""
        )
        add(
            "sandbox",
            "ok",
            "GBENCH_SANDBOX=none configured (host execution opt-in)",
            f"Enables Golden `code_canonical` and `scicode` without Linux bubblewrap.{macos_caveat}",
        )
    else:
        os_note = (
            "macOS does not support Linux `bubblewrap` (`bwrap`) or `prctl` (`cruxeval` and `lcb` are Linux-only; Golden `code_canonical` and `scicode` require `GBENCH_SANDBOX=none`)."
            if sys.platform == "darwin"
            else "`bubblewrap` (`bwrap`) is not installed."
        )
        add(
            "sandbox",
            "warn",
            "No `bubblewrap` sandbox (code-executing Golden/eval tasks will fail unless opted out)",
            os_note,
            "Opt in with `gbt env set GBENCH_SANDBOX none` (only if you trust running model-written eval code on host).",
        )

    dk = ctx["docker"]
    if dk["running"]:
        add("docker", "ok", f"Docker daemon running (v{dk['version']})", dk["binary"])
        if dk.get("gbench_image_ready"):
            add(
                "gbench_docker_image",
                "ok",
                f"gbench Linux Docker image ready ({dk.get('gbench_image')})",
                "Use `--runtime docker` or `--runtime auto` to run cruxeval/lcb/nestful/acebench in Linux container.",
            )
        elif sys.platform == "darwin":
            add(
                "gbench_docker_image",
                "info",
                f"gbench Linux Docker image not built yet ({dk.get('gbench_image')})",
                "Optional on macOS: unlocks `cruxeval`, `lcb`, `nestful`, and `acebench` against native Mac inference.",
                "Run `gbt docker build` once, then use `--runtime docker` or `--runtime auto`.",
            )
    elif dk["installed"]:
        add(
            "docker",
            "warn",
            "Docker installed but daemon is stopped",
            "HTTP-only suites (`gsm8k`, `ifeval`, `mmlu_pro`, `bfcl`) work without Docker; Docker-sandboxed Coding suites (`bigcodebench`, `multipl_e`, `swe_bench_*`) require Docker.",
            "Start Docker Desktop / dockerd when running Docker-sandboxed Coding suites.",
        )
    else:
        add(
            "docker",
            "info",
            "Docker not installed (optional)",
            "Only needed for Docker-sandboxed Coding suites (`bigcodebench`, `multipl_e`, `swe_bench_*`).",
        )

    ready_eps = ctx["summary"]["ready_endpoints"]
    needs_tok = ctx["summary"]["needs_tokenizer_endpoints"]
    if ready_eps:
        add("endpoints", "ok", f"{len(ready_eps)} saved endpoint(s) ready for gbench", ", ".join(ready_eps[:6]))
    elif ctx["endpoints"]:
        add(
            "endpoints",
            "warn",
            "No saved endpoints are currently ready for gbench",
            f"{len(ctx['endpoints'])} endpoint(s) configured; {len(needs_tok)} missing `--tokenizer`.",
            f"Run `gbt endpoint set {needs_tok[0]} --tokenizer <hf_repo>`" if needs_tok else "Verify the saved endpoint URL is reachable.",
        )
    else:
        add(
            "endpoints",
            "info",
            "No saved endpoints yet (ad-hoc mode ready)",
            "Pass `--base-url` + `--model` directly to `gbt run`, or save aliases with `gbt endpoint add`.",
        )

    if needs_tok:
        add(
            "tokenizers",
            "warn",
            f"{len(needs_tok)} saved endpoint(s) missing `--tokenizer`",
            ", ".join(needs_tok[:6]) + ("…" if len(needs_tok) > 6 else ""),
            f"Run `gbt endpoint set {needs_tok[0]} --tokenizer <hf_repo>` before benchmarking it.",
        )

    gated_eps = [e for e in ctx["endpoints"] if e.get("hf_token_warning")]
    if gated_eps:
        names = ", ".join(e["name"] for e in gated_eps[:4]) + ("…" if len(gated_eps) > 4 else "")
        add(
            "hf_token",
            "warn",
            f"{len(gated_eps)} endpoint(s) use a gated HF tokenizer without HF_TOKEN or local cache",
            names,
            "Set `HF_TOKEN` via `gbt env set HF_TOKEN <your_token>` or run `hf auth login`.",
        )

    # 4. Agent Skills
    inst_skills = agent_skill.installed_targets(cwd=cwd)
    if inst_skills:
        add("skills", "ok", f"Agent Skill (SKILL.md) installed ({len(inst_skills)} location(s))", ", ".join(t["key"] for t in inst_skills))
    else:
        add("skills", "warn", "Agent Skill (SKILL.md) not installed", "Coding agents won't auto-discover `gbt` workflows.", "Run `gbt setup` or `gbt install-skill --target all`.")

    # 5. MCP configs & binary validity
    inst_mcps = agent_skill.installed_mcp_targets(cwd=cwd)
    if not inst_mcps:
        add("mcp", "info", "MCP not registered (optional; CLI + Skill is default)", "", "`gbt install-mcp --target <agent>`")
    else:
        bad_mcps: list[str] = []
        good_mcps: list[str] = []
        for t in inst_mcps:
            ok_bin, detail = _check_mcp_entry_command(t["path"], t["schema"])
            if ok_bin:
                good_mcps.append(f"{t['key']} ({detail})")
            else:
                bad_mcps.append(f"{t['key']}: {detail}")
        if bad_mcps:
            add(
                "mcp",
                "fail",
                f"Broken MCP registration(s): {len(bad_mcps)}",
                "; ".join(bad_mcps),
                "Run `gbt install-mcp --target all` to re-pin the working `gbt` binary.",
            )
        else:
            add("mcp", "ok", f"Native MCP server registered & valid ({len(good_mcps)})", ", ".join(good_mcps))

    n_fail = sum(1 for c in checks if c["level"] == "fail")
    n_warn = sum(1 for c in checks if c["level"] == "warn")
    return {
        "ok": n_fail == 0,
        "healthy": n_fail == 0 and n_warn == 0,
        "fails": n_fail,
        "warnings": n_warn,
        "checks": checks,
    }

