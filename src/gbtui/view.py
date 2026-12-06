"""Plain-text snapshots of `gbt` TUI screens (`gbt view <screen> --text`).

Gives AI coding agents and humans a shared, vocabulary-identical view of what is displayed
on screen in the TUI without needing curses or ANSI scraping.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import gbench

from . import catalog, config, context as CTX, jobs, leaderboard, results as R, runner

SCREENS = ("home", "endpoints", "live", "results", "leaderboard", "suites")
SCREEN_ALIASES = {
    "run": "live",
    "lb": "leaderboard",
}


def normalize_screen(name: str) -> str:
    raw = str(name or "").strip().lower()
    raw = SCREEN_ALIASES.get(raw, raw)
    if raw not in SCREENS:
        raise ValueError(f"Unknown screen {name!r}. Valid screens: {', '.join(SCREENS)}")
    return raw


def _rule(width: int, ch: str = "─") -> str:
    return ch * max(20, width)


def _clip(text: str, width: int) -> str:
    s = str(text or "")
    if len(s) <= width:
        return s
    return s[: max(1, width - 1)] + "…"


def render_view(
    screen: str,
    settings: config.Settings | None = None,
    *,
    width: int = 100,
    results_dir: Path | None = None,
) -> dict[str, Any]:
    """Render a plain-text TUI screen snapshot returning `{screen, width, text, lines, meta}`."""
    scr = normalize_screen(screen)
    s = settings or config.load()
    res_dir = results_dir.expanduser().resolve() if results_dir else s.results_path
    w = max(60, int(width or 100))
    lines: list[str] = []
    meta: dict[str, Any] = {"results_dir": str(res_dir)}

    if scr == "home":
        runs = R.load_runs(res_dir, include_archived=True)
        visible_runs = [r for r in runs if not r.archived]
        lb = leaderboard.build(visible_runs)
        snap = runner.effective_snapshot()
        pending = jobs.list_pending_approvals()
        hw = CTX.hardware_summary()
        dk = CTX.docker_status()

        lines.append(f"gbench-tui Home · Command Center (gbench {getattr(gbench, '__version__', '?')})")
        lines.append(_rule(w))
        lines.append(f"Hardware  : {hw['gpu_summary']} · RAM {hw['available_ram_gib']}/{hw['total_ram_gib']} GiB free")
        dk_s = f"running (v{dk['version']})" if dk["running"] else ("installed (stopped)" if dk["installed"] else "not installed")
        lines.append(f"Docker    : {dk_s} · Active endpoint: {s.active or 'none'}")
        lines.append(
            f"KPIs      : {len(s.endpoints)} endpoint(s) · {len(visible_runs)} run(s) · "
            f"{len(lb['models'])} ranked model(s) · {len(pending)} awaiting approval"
        )
        if snap["active"]:
            done, tot = snap["progress"]
            badge = f"[{snap['origin'].upper()}]" if snap.get("external") else "[TUI]"
            lines.append(
                f"Live Run  : {badge} {snap['run_id']} · {snap['endpoint_name']} · "
                f"{snap['current'] or snap['phase']} ({done}/{tot})"
            )
        else:
            lines.append("Live Run  : idle")
        if pending:
            lines.append("")
            lines.append("Pending Approvals (Human Oversight Queue):")
            for pj in pending[:5]:
                reasons = "; ".join((pj.get("approval") or {}).get("reasons") or [])
                lines.append(_clip(f"  ⏳ {pj['job_id']}  ({pj.get('origin')})  {reasons}", w))
        lines.append("")
        lines.append("Top Leaderboard:")
        if not lb["models"]:
            lines.append("  (no benchmark results yet)")
        else:
            for idx, m in enumerate(lb["models"][:5], 1):
                sc = f"{m['active_score']:.1f}%" if m.get("active_score") is not None else "–"
                lines.append(_clip(f"  #{idx}  {m['model']:<32}  {sc:>7}  ({m['runs']} run(s), {m['when']})", w))
        lines.append("")
        lines.append("Recent Runs:")
        for r in visible_runs[:5]:
            inv = " [INVALID]" if not r.valid else ""
            lines.append(_clip(f"  {r.when:<16}  {r.id:<34}  {r.tier:<7}  {r.status:<8}{inv}  {r.headline}", w))
        meta.update({"runs": len(visible_runs), "endpoints": len(s.endpoints), "pending_approvals": len(pending), "live_active": snap["active"]})

    elif scr == "endpoints":
        lines.append(f"Endpoints ({len(s.endpoints)} configured · active={s.active or 'none'})")
        lines.append(_rule(w))
        if not s.endpoints:
            lines.append("  (no saved endpoints)")
        else:
            lines.append(f"{'':2}{'name':<28} {'provider':<10} {'ctx':>7} {'quant':<8} {'tokenizer':<24} model")
            for ep in s.endpoints:
                star = "★" if ep.name == s.active else " "
                tok = runner.effective_tokenizer(ep) or "(needs --tokenizer)"
                lines.append(
                    _clip(
                        f"{star} {ep.name:<28} {ep.provider_key:<10} {ep.ctx:>7} {(ep.effective_quant or '—'):<8} {tok:<24} {ep.model}",
                        w,
                    )
                )
        meta["count"] = len(s.endpoints)

    elif scr == "live":
        snap = runner.effective_snapshot()
        pending = jobs.list_pending_approvals()
        lines.append("Live Run · Mission Control")
        lines.append(_rule(w))
        if snap["active"]:
            done, tot = snap["progress"]
            pct = f"{(100.0 * done / tot):.0f}%" if tot else "—"
            lines.append(f"Run ID    : {snap['run_id']}  (origin={snap.get('origin', 'tui')}, external={snap.get('external', False)})")
            lines.append(f"Endpoint  : {snap['endpoint_name']}  ({snap['endpoint_url']})")
            lines.append(f"Phase     : {snap['phase']} · Suite: {snap['current'] or '—'} · Progress: {done}/{tot} ({pct})")
            lines.append("")
            lines.append("Recent Redacted Log Tail:")
            for ln in (snap.get("lines") or [])[-15:]:
                lines.append(_clip(f"  {ln}", w))
        else:
            lines.append("No active benchmark run right now.")
        if pending:
            lines.append("")
            lines.append(f"Awaiting Human Approval ({len(pending)}):")
            for pj in pending:
                ap = pj.get("approval") or {}
                lines.append(_clip(f"  ⏳ {pj['job_id']}  kind={pj.get('kind')}  origin={pj.get('origin')}", w))
                for rsn in ap.get("reasons") or []:
                    lines.append(_clip(f"      - {rsn}", w))
                lines.append(f"      Approve: gbt approve {pj['job_id']}   |   Deny: gbt deny {pj['job_id']}")
        meta.update({"active": snap["active"], "run_id": snap.get("run_id", ""), "pending_approvals": len(pending)})

    elif scr == "results":
        runs = R.load_runs(res_dir, include_archived=True)
        lines.append(f"Results ({len(runs)} run(s) in {res_dir})")
        lines.append(_rule(w))
        if not runs:
            lines.append("  (no runs found)")
        else:
            lines.append(f"{'flag':<4} {'date':<16} {'id':<30} {'tier':<8} {'status':<9} headline")
            for r in runs[:40]:
                flag = "⊘" if not r.valid else ("▣" if r.archived else ("✎" if (r.notes or r.tags) else " "))
                lines.append(_clip(f" {flag:<3} {r.when:<16} {r.id:<30} {r.tier:<8} {r.status:<9} {r.headline}", w))
                if not r.valid or r.notes or r.tags:
                    ann_parts = []
                    if not r.valid:
                        ann_parts.append(f"INVALID({r.invalid_reason or 'marked invalid'})")
                    if r.tags:
                        ann_parts.append(" ".join(f"#{t}" for t in r.tags))
                    if r.notes:
                        ann_parts.append(f"note={r.notes}")
                    lines.append(_clip(f"      ↳ {' · '.join(ann_parts)}", w))
        meta["count"] = len(runs)

    elif scr == "leaderboard":
        runs = R.load_runs(res_dir)
        lb = leaderboard.build(runs)
        lines.append(f"Verbatim gbench Leaderboard ({len(lb['models'])} variant(s) · updated {lb.get('updated', '')})")
        lines.append(_rule(w))
        if not lb["models"]:
            lines.append("  (no ranked models yet)")
        else:
            benches = lb["benches"][:5]
            hdr = f"{'#':<3} {'model':<28} {'quant':<8} {'mean%':>7}  " + "  ".join(f"{b[:10]:>10}" for b in benches)
            lines.append(_clip(hdr, w))
            for idx, m in enumerate(lb["models"][:30], 1):
                mean_s = f"{m['active_score']:.1f}%" if m.get("active_score") is not None else "–"
                cells = []
                for b in benches:
                    sc = m["scores"].get(b)
                    cells.append(f"{sc.value:9.1f}%" if (sc and sc.value is not None) else f"{'–':>10}")
                lines.append(_clip(f"{idx:<3} {m['model'][:27]:<28} {(m.get('quant') or '—')[:7]:<8} {mean_s:>7}  " + "  ".join(cells), w))
        meta["models"] = len(lb["models"])

    elif scr == "suites":
        cat = catalog.load()
        suites = cat.get("suites") or []
        golden = cat.get("golden") or []
        lines.append(f"gbench Catalog ({len(suites)} eval suites · {len(golden)} Golden Set tasks)")
        lines.append(_rule(w))
        for st in suites:
            needs = f"[{', '.join(st['needs'])}]" if st.get("needs") else ""
            lines.append(_clip(f"  {st['name']:<26} {st.get('pillar', ''):<20} {needs}", w))
        meta.update({"suites": len(suites), "golden": len(golden)})

    text = "\n".join(lines) + "\n"
    return {
        "screen": scr,
        "width": w,
        "text": text,
        "lines": lines,
        "meta": meta,
    }
