"""Human oversight approval-gate policy for agent-launched `gbench` runs (`~/.config/gbench-tui/policy.json`).

When enabled, agent-launched runs (`cli` / `mcp`) that match configured triggers — such as estimated
duration > threshold, Docker-sandboxed suites, per-task network suites, or explicitly gated suites —
enter `status: "awaiting_approval"` until a human approves or denies them via the TUI or `gbt approve` / `gbt deny`.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import config


@dataclass
class ApprovalPolicy:
    enabled: bool = False
    require_approval_for_origins: list[str] = field(default_factory=lambda: ["cli", "mcp"])
    max_estimated_minutes_auto: float = 60.0
    require_approval_for_docker: bool = True
    require_approval_for_network: bool = True
    require_approval_for_suites: list[str] = field(default_factory=list)
    blocked_suites: list[str] = field(default_factory=list)


def policy_path() -> Path:
    env_p = os.environ.get("GBTUI_POLICY", "").strip()
    if env_p:
        return Path(env_p).expanduser()
    return config.config_dir() / "policy.json"


def load_policy() -> ApprovalPolicy:
    p = policy_path()
    if not p.is_file():
        return ApprovalPolicy(enabled=False)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return ApprovalPolicy(enabled=False)
    except (OSError, ValueError):
        return ApprovalPolicy(enabled=False)
    return ApprovalPolicy(
        enabled=bool(raw.get("enabled", True)),
        require_approval_for_origins=[
            str(x).strip().lower()
            for x in (raw.get("require_approval_for_origins") or ["cli", "mcp"])
            if str(x).strip()
        ],
        max_estimated_minutes_auto=float(raw.get("max_estimated_minutes_auto", 60.0)),
        require_approval_for_docker=bool(raw.get("require_approval_for_docker", True)),
        require_approval_for_network=bool(raw.get("require_approval_for_network", True)),
        require_approval_for_suites=[
            str(x).strip().lower()
            for x in (raw.get("require_approval_for_suites") or [])
            if str(x).strip()
        ],
        blocked_suites=[
            str(x).strip().lower()
            for x in (raw.get("blocked_suites") or [])
            if str(x).strip()
        ],
    )


def save_policy(pol: ApprovalPolicy) -> Path:
    p = policy_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(asdict(pol), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def evaluate_policy(
    *,
    origin: str = "cli",
    suites: list[str] | None = None,
    docker_suites: list[str] | None = None,
    network_suites: list[str] | None = None,
    estimated_duration_s: float | None = None,
    dry_run: bool = False,
    tier: str = "evals",
    policy: ApprovalPolicy | None = None,
) -> dict[str, Any]:
    """Evaluate whether a planned run is blocked, requires human approval, or is auto-approved."""
    pol = policy if policy is not None else load_policy()
    selected = [str(s).strip().lower() for s in (suites or []) if str(s).strip()]
    dk = [str(s).strip().lower() for s in (docker_suites or []) if str(s).strip()]
    net = [str(s).strip().lower() for s in (network_suites or []) if str(s).strip()]

    out: dict[str, Any] = {
        "policy_enabled": pol.enabled,
        "policy_path": str(policy_path()),
        "blocked": False,
        "requires_approval": False,
        "reasons": [],
        "blocked_reasons": [],
    }
    if not pol.enabled or dry_run or tier == "preflight":
        return out

    eff_origin = str(origin or "cli").strip().lower()
    if eff_origin not in set(pol.require_approval_for_origins):
        return out

    blocked_set = set(pol.blocked_suites)
    hit_blocked = sorted(s for s in selected if s in blocked_set)
    if hit_blocked:
        out["blocked"] = True
        out["blocked_reasons"].append(f"Blocked suite(s) per policy: {', '.join(hit_blocked)}")

    reasons: list[str] = []
    if pol.require_approval_for_docker and dk:
        reasons.append(f"Requires Docker sandbox for suite(s): {', '.join(sorted(set(dk)))}")
    if pol.require_approval_for_network and net:
        reasons.append(f"Requires per-task network access for suite(s): {', '.join(sorted(set(net)))}")
    if estimated_duration_s is not None and pol.max_estimated_minutes_auto > 0:
        est_min = estimated_duration_s / 60.0
        if est_min > pol.max_estimated_minutes_auto:
            reasons.append(
                f"Estimated duration (~{est_min:.1f} min) exceeds auto-approval limit ({pol.max_estimated_minutes_auto:g} min)"
            )
    gated_set = set(pol.require_approval_for_suites)
    hit_gated = sorted(s for s in selected if s in gated_set)
    if hit_gated:
        reasons.append(f"Suite(s) explicitly gated by policy: {', '.join(hit_gated)}")

    out["reasons"] = reasons
    out["requires_approval"] = bool(reasons)
    return out
