"""Zero-to-ready onboarding (`gbt setup`) and environment diagnostics (`gbt doctor`).

Designed so a brand-new user can go from nothing to a fully connected `gbench-tui` + coding-agent
setup in one step (`curl ... | sh` or `uv tool install ... && gbt setup`), and diagnose PATH,
virtualenv, Docker, tokenizer, Skill, or MCP misconfigurations in one second (`gbt doctor`).
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import gbench

from . import __version__, agent_skill, config, context as CTX, servers


def _is_placeholder_endpoint(ep: config.Endpoint) -> bool:
    return (
        ep.name == "local-llama"
        and not ep.model
        and not ep.tokenizer
        and not ep.gguf
        and not ep.lora
        and ep.base_url.rstrip("/") == "http://127.0.0.1:8080/v1"
    )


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
    if (h / ".config" / "opencode").exists():
        mcp_keys.append("opencode")

    # If no specific agent config directory exists yet, still register universal agents skill + agy/claude?
    # Better: keep MCP clean to detected agents (and tell user they can run `gbt install-mcp --target all`).
    return {"skill_keys": skill_keys, "mcp_keys": mcp_keys}


def run_setup(
    *,
    agents_mode: str = "auto",
    discover: bool = True,
    timeout: float = 0.8,
    command_bin: str = "auto",
    cwd: Path | None = None,
) -> dict[str, Any]:
    """One-command onboarding: discover engines, clean placeholder endpoint, install Skill & register MCP."""
    s = config.load()
    discovered: list[dict[str, Any]] = []
    added_endpoints = 0
    removed_placeholder = False

    if discover:
        discovered = servers.discover_local(timeout=timeout)
        if discovered:
            before = len(s.endpoints)
            added_endpoints = servers.merge_discovered_endpoints(s, discovered)
            # Remove dummy `local-llama` placeholder once real endpoints exist
            real_eps = [e for e in s.endpoints if not _is_placeholder_endpoint(e)]
            if real_eps and len(real_eps) < len(s.endpoints):
                s.endpoints = real_eps
                removed_placeholder = True
                if s.active == "local-llama" or s.active not in {e.name for e in s.endpoints}:
                    s.active = s.endpoints[0].name
            if added_endpoints > 0 or removed_placeholder or len(s.endpoints) != before:
                config.save(s)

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

    next_steps: list[str] = ["Launch interactive TUI: `gbt` (or run `gbt context` for a live summary)"]
    if not mcp_registered and agents_mode == "auto":
        next_steps.append("No agent config folder detected yet — register MCP anytime with `gbt install-mcp --target all`")
    needs_tok = env_ctx["summary"]["needs_tokenizer_endpoints"]
    if needs_tok:
        first_ep = needs_tok[0]
        next_steps.append(
            f"{len(needs_tok)} endpoint(s) need `--tokenizer` for gbench (e.g. `gbt endpoint set {first_ep} --tokenizer <hf_repo>`)"
        )
    if not env_ctx["docker"]["running"]:
        next_steps.append("Start Docker if you plan to run sandboxed Coding suites (`lcb`, `bigcodebench`); HTTP suites (`cruxeval`, `gsm8k`, `ifeval`) work without Docker")

    return {
        "ok": True,
        "version": __version__,
        "gbench_version": str(getattr(gbench, "__version__", "unknown")),
        "mcp_command": [cmd_bin, *cmd_args],
        "discovered_servers": len(discovered),
        "added_endpoints": added_endpoints,
        "removed_placeholder": removed_placeholder,
        "detected_agents": detected,
        "skills_installed": skills_installed,
        "mcp_registered": mcp_registered,
        "summary": env_ctx["summary"],
        "docker": env_ctx["docker"],
        "next_steps": next_steps,
    }


def _check_mcp_entry_command(path: Path, schema: str) -> tuple[bool, str]:
    """Verify the `gbench-tui` command registered in an MCP JSON file points to an executable binary."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return (False, f"unreadable JSON: {exc}")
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
    """Audit gbench-tui runtime, PATH shims, Docker, engines, tokenizers, Skills & MCP configs."""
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

    # 3. Environment snapshot (Docker, sandbox, engines, endpoints, tokenizers)
    s = config.load()
    ctx = CTX.get_environment_context(s, timeout=timeout)
    rt = ctx.get("runtime") or {}
    if rt.get("bwrap_available"):
        add("sandbox", "ok", "bubblewrap (`bwrap`) sandbox available", f"GBENCH_SANDBOX={rt.get('gbench_sandbox', 'required')}")
    elif rt.get("gbench_sandbox") == "none":
        add("sandbox", "ok", "GBENCH_SANDBOX=none configured (host execution opt-in)", "Allows Golden `code_canonical` and `cruxeval` on macOS/hosts without Linux bubblewrap.")
    else:
        os_note = "macOS does not support Linux `bubblewrap` (`bwrap`)." if sys.platform == "darwin" else "`bubblewrap` (`bwrap`) is not installed."
        add(
            "sandbox",
            "warn",
            "No `bubblewrap` sandbox (code-executing Golden/eval tasks will fail unless opted out)",
            f"{os_note} Golden `code_canonical` and `cruxeval` require either `bwrap` or explicit `GBENCH_SANDBOX=none`.",
            "Opt in on macOS with `gbt env set GBENCH_SANDBOX none` (only if you trust running model-written eval code on host).",
        )
    dk = ctx["docker"]
    if dk["running"]:
        add("docker", "ok", f"Docker daemon running (v{dk['version']})", dk["binary"])
    elif dk["installed"]:
        add(
            "docker",
            "warn",
            "Docker installed but daemon is stopped",
            "HTTP-only suites (`cruxeval`, `gsm8k`, `ifeval`, `bfcl`) work without Docker; sandboxed Coding suites (`lcb`, `bigcodebench`) require Docker.",
            "Start Docker Desktop / dockerd when running sandboxed Coding suites.",
        )
    else:
        add(
            "docker",
            "info",
            "Docker not installed (optional)",
            "Only needed for sandboxed Coding suites (`lcb`, `bigcodebench`, `swe_bench_*`).",
        )

    running_eng = ctx["summary"]["running_engines"]
    auto_eng = ctx["summary"]["auto_start_engines"]
    if running_eng or auto_eng:
        parts = []
        if running_eng:
            parts.append("running: " + ", ".join(running_eng))
        if auto_eng:
            parts.append("auto-start GGUF: " + ", ".join(auto_eng))
        add("engines", "ok", "Inference engines available", " · ".join(parts))
    else:
        add(
            "engines",
            "warn",
            "No local inference engines detected running",
            "Checked Ollama, llama-server, Docker Model Runner, LM Studio, and vLLM.",
            "Start Ollama / Docker Model Runner or import a local GGUF via `gbt import-gguf ~/models --add`.",
        )

    ready_eps = ctx["summary"]["ready_endpoints"]
    needs_tok = ctx["summary"]["needs_tokenizer_endpoints"]
    if ready_eps:
        add("endpoints", "ok", f"{len(ready_eps)} endpoint(s) ready for gbench", ", ".join(ready_eps[:6]))
    elif ctx["endpoints"]:
        add(
            "endpoints",
            "warn",
            "No saved endpoints are currently ready for gbench",
            f"{len(ctx['endpoints'])} endpoint(s) configured; {len(needs_tok)} missing `--tokenizer`.",
            f"Run `gbt endpoint set {needs_tok[0]} --tokenizer <hf_repo>`" if needs_tok else "Run `gbt setup` or start your local model server.",
        )
    else:
        add("endpoints", "warn", "No endpoints configured", "config.json has 0 endpoints.", "Run `gbt setup` or `gbt discover --add`.")

    if needs_tok:
        add(
            "tokenizers",
            "warn",
            f"{len(needs_tok)} endpoint(s) missing `--tokenizer`",
            ", ".join(needs_tok[:6]) + ("…" if len(needs_tok) > 6 else ""),
            f"Run `gbt endpoint set {needs_tok[0]} --tokenizer <hf_repo>` before benchmarking it.",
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
        add("mcp", "warn", "Native MCP server (`gbt mcp`) not registered in any agent", "Antigravity, Claude Code, Cursor & OpenCode won't see native tools.", "Run `gbt setup` or `gbt install-mcp --target all`.")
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
