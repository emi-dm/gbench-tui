"""CLI entrypoint for gbench-tui (`gbt`, `gbtui`, `gbench-tui`).

Launches the curses TUI by default, or executes thin CLI commands backed directly by `gbench`.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict, replace
from pathlib import Path


def _find_repo_venv_python() -> Path | None:
    """Locate a sibling `.venv/bin/python` (or Windows `Scripts/python.exe`) for self-healing re-exec."""
    roots = [Path(__file__).resolve().parents[2], Path.cwd()]
    for root in roots:
        for rel in (Path(".venv/bin/python"), Path(".venv/Scripts/python.exe")):
            cand = root / rel
            if cand.is_file() and os.access(cand, os.X_OK):
                return cand
    return None


try:
    import gbench
    from gbench.web.cli_contract import hardware_snapshot
except ModuleNotFoundError:
    _venv_py = _find_repo_venv_python()
    if (
        _venv_py is not None
        and Path(sys.executable) != _venv_py
        and not os.environ.get("_GBTUI_REEXEC")
    ):
        os.environ["_GBTUI_REEXEC"] = "1"
        os.execv(str(_venv_py), [str(_venv_py), "-m", "gbtui", *sys.argv[1:]])
    raise

from . import (  # noqa: E402
    __version__,
    agent_skill,
    catalog,
    compare as CMP,
    config,
    context as CTX,
    db as DB,
    docs_web,
    export,
    gguf_meta,
    harness_lens,
    jobs,
    leaderboard,
    mcp_server,
    mem_estimate,
    metrics,
    onboarding,
    recommend,
    report,
    results as R,
    results_web,
    runner,
    sysmem,
)


def _gb_ver() -> str:
    return str(getattr(gbench, "__version__", "unknown"))


def _fail(msg: str, *, as_json: bool = False, code: int = 2, hint: str = "", extra: dict | None = None) -> int:
    """Emit a clean error (valid JSON when `--json` is requested) and return exit code without tracebacks."""
    if as_json:
        payload: dict[str, object] = {"ok": False, "error": str(msg)}
        if hint:
            payload["hint"] = hint
        if extra:
            payload.update(extra)
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(f"Error: {msg}", file=sys.stderr)
        if hint:
            print(f"Hint: {hint}", file=sys.stderr)
    return code


def _cmd_setup(args: argparse.Namespace) -> int:
    res = onboarding.run_setup(
        agents_mode=args.agents,
        timeout=args.timeout,
        command_bin=args.command_bin,
        with_mcp=args.with_mcp,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
        return 0
    print(f"gbench-tui v{res['version']} (gbench {res['gbench_version']}) setup complete!")
    if res["skills_installed"]:
        print("  Agent Skill    : " + ", ".join(x["key"] for x in res["skills_installed"]))
    if res["mcp_registered"]:
        print("  MCP registered : " + ", ".join(x["key"] for x in res["mcp_registered"]) + f" -> {' '.join(res['mcp_command'])}")
    elif res["with_mcp"]:
        print("  MCP registered : none (no agent config detected)")
    else:
        print("  MCP            : skipped (opt-in: --with-mcp)")
    if res["next_steps"]:
        print("\nNext steps:")
        for st in res["next_steps"]:
            print(f"  • {st}")
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    res = onboarding.run_doctor(timeout=args.timeout)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
        return 0 if res["ok"] else 1
    icons = {"ok": "✔", "warn": "⚠", "fail": "✗", "info": "◈"}
    for c in res["checks"]:
        ic = icons.get(c["level"], "·")
        print(f"  {ic} {c['title']}")
        if c["detail"]:
            print(f"      {c['detail']}")
        if c.get("fix"):
            print(f"      Fix: {c['fix']}")
    print(f"\nSummary: {res['fails']} fail(s), {res['warnings']} warning(s).")
    return 0 if res["ok"] else 1


def _cmd_context(args: argparse.Namespace) -> int:
    s = config.load()
    snap = CTX.get_environment_context(s, timeout=args.timeout)
    if args.json:
        print(json.dumps(snap, indent=2, ensure_ascii=False, default=str))
        return 0
    hw = snap["hardware"]
    dk = snap["docker"]
    rt = snap["runtime"]
    print(f"Hardware : {hw['gpu_summary']} · RAM {hw['available_ram_gib']}/{hw['total_ram_gib']} GiB free")
    dk_s = f"running (v{dk['version']})" if dk["running"] else ("installed (daemon stopped)" if dk["installed"] else "not installed")
    print(f"Docker   : {dk_s}")
    sbx_s = "bwrap available" if rt["bwrap_available"] else f"no bwrap (GBENCH_SANDBOX={rt['gbench_sandbox']})"
    print(f"Sandbox  : {sbx_s}")
    if rt.get("linux_only_suites"):
        print(f"Platform : {rt['platform']} (Linux-only suites: {', '.join(rt['linux_only_suites'])})")
    print(f"\nSaved Endpoints (active={snap['active_endpoint'] or 'none'}):")
    if not snap["endpoints"]:
        print("  (none — pass `--base-url <url> --model <id>` to `gbt run`, or save one with `gbt endpoint add`)")
    for ep in snap["endpoints"]:
        star = "★" if ep["active"] else " "
        rdy = "✔ ready" if ep["ready_for_gbench"] else "⚠ " + "; ".join(ep["missing_requirements"])
        print(f"  {star} {ep['name']:30s}  [{ep['status']}]  {ep['base_url']} · {ep['model'] or '—'}  {rdy}")
    print("\nPresets:")
    for p in snap["presets"]:
        tags = []
        if p["requires_docker"]:
            tags.append("Docker")
        if not p.get("platform_compatible", True):
            tags.append("partial on macOS")
        tag_s = f" [{', '.join(tags)}]" if tags else ""
        print(f"  {p['name']:16s}  {p['desc']}{tag_s}")
    return 0


def _cmd_presets(args: argparse.Namespace) -> int:
    s = config.load()
    items = CTX.list_presets(s)
    if args.json:
        print(json.dumps(items, indent=2, ensure_ascii=False))
        return 0
    for p in items:
        tags = []
        if p["requires_docker"]:
            tags.append("requires Docker")
        if not p.get("platform_compatible", True):
            tags.append("partial on macOS")
        tag_s = f" [{', '.join(tags)}]" if tags else ""
        print(f"{p['name']:16s}  {p['label']:18s}  {p['desc']}{tag_s}")
    return 0


def _cmd_import_gguf(args: argparse.Namespace) -> int:
    folder = Path(args.folder).expanduser()
    if not folder.is_dir():
        print(f"Not a directory: {folder}", file=sys.stderr)
        return 2
    bases, loras = gguf_meta.scan_folder(folder, recursive=args.recursive)
    added_names: list[str] = []
    if args.add:
        with config.edit_settings() as s:
            for g in bases:
                base, fn_quant = config.split_model_quant(g.path.stem)
                quant = g.quant or fn_quant
                base_slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", (g.name or base).lower()).strip(".-") or "gguf-model"
                name = f"{base_slug}-{quant.lower()}" if quant and quant.lower() not in base_slug else base_slug
                if any(e.name == name for e in s.endpoints):
                    continue
                ctx = min(65536, g.context_length) if g.context_length else 16384
                ep = config.Endpoint(
                    name=name,
                    base_url="http://127.0.0.1:8080/v1",
                    model=name,
                    quant=quant,
                    gguf=str(g.path),
                    ctx=max(8192, ctx),
                    notes=g.summary,
                )
                s.endpoints.append(ep)
                s.active = s.active or ep.name
                added_names.append(name)
    if getattr(args, "json", False):
        print(json.dumps({
            "folder": str(folder),
            "bases": [{"path": str(g.path), "name": g.name, "quant": g.quant, "context_length": g.context_length, "summary": g.summary} for g in bases],
            "loras": [{"path": str(g.path), "name": g.name} for g in loras],
            "added": added_names,
        }, indent=2, ensure_ascii=False))
        return 0
    if not getattr(args, "quiet", False):
        print(f"Found {len(bases)} base GGUF(s) and {len(loras)} LoRA GGUF(s) in {folder}")
        if not args.add:
            for g in bases:
                print(f"  BASE  {g.path.name}  ({g.summary})")
            for g in loras:
                print(f"  LORA  {g.path.name}")
        else:
            print(f"Added {len(added_names)} GGUF endpoint(s).")
    return 0


def _compact_suite(s: dict) -> dict:
    return {
        "name": s.get("name", ""),
        "pillar": s.get("pillar", ""),
        "summary_desc": s.get("summary_desc", s.get("description", "")),
        "sandboxed": bool(s.get("sandboxed", False)),
        "tool_calling": bool(s.get("tool_calling", False)),
        "named_only": bool(s.get("named_only", False)),
        "light": bool(s.get("light", False)),
        "needs": list(s.get("needs") or []),
        "example_cmd": s.get("example_cmd", ""),
    }


def _compact_golden(g: dict) -> dict:
    return {
        "id": g.get("id", ""),
        "title": g.get("title", ""),
        "category": g.get("category", ""),
        "tools": bool(g.get("tools", False)),
        "description": g.get("description", ""),
    }


def _cmd_suites(args: argparse.Namespace) -> int:
    cat = catalog.load()
    pillar_q = str(args.pillar or "").strip().lower()
    verbose = bool(getattr(args, "verbose", False))
    if args.golden:
        golden_rows = cat.get("golden") or []
        if args.json:
            payload = {
                "gbench_version": cat.get("gbench_version"),
                "count": len(golden_rows),
                "golden": golden_rows if verbose else [_compact_golden(g) for g in golden_rows],
            }
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 0
        for g in golden_rows:
            print(f"{g['id']:34s}  {g.get('category', ''):16s}  {g.get('description', '')}")
        return 0
    filtered = [
        s for s in (cat.get("suites") or [])
        if not pillar_q or pillar_q in str(s.get("pillar", "")).lower()
    ]
    if args.json:
        payload = {
            "gbench_version": cat.get("gbench_version"),
            "pillars": cat.get("pillars") or [],
            "filter_pillar": args.pillar or "",
            "count": len(filtered),
            "suites": filtered if verbose else [_compact_suite(s) for s in filtered],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    for s in filtered:
        req = f"  [{', '.join(s['needs'])}]" if s.get("needs") else ""
        print(f"{s['name']:28s}  {s.get('pillar', ''):26s}{req}")
    return 0


def _cmd_runs(args: argparse.Namespace) -> int:
    s = config.load()
    res_dir = Path(args.results_dir).expanduser().resolve() if args.results_dir else s.results_path
    runs = R.load_runs(res_dir, include_archived=args.all)
    if args.json:
        out = [
            {
                "id": r.id,
                "model": r.model_label,
                "quant": r.quant,
                "adapter": r.adapter or "base",
                "tier": r.tier,
                "status": r.status,
                "when": r.when,
                "headline": r.headline,
                "gbench_commit": r.gbench_commit,
            }
            for r in runs
        ]
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    if not runs:
        print(f"No gbench runs in {res_dir}")
        return 0
    for r in runs:
        print(f"{r.id:40s}  {r.tier:9s}  {r.status:9s}  {r.headline}")
    return 0


def _cmd_leaderboard(args: argparse.Namespace) -> int:
    s = config.load()
    if args.results_dir:
        s.results_dir = str(Path(args.results_dir).expanduser().resolve())
    runs = R.load_runs(s.results_path)
    lb = leaderboard.build(runs, comparable_only=args.comparable, pillar=args.pillar)
    if args.write:
        md_p, json_p, html_p = leaderboard.write_files(runs, s, comparable_only=args.comparable, pillar=args.pillar)
        print(f"Wrote {md_p}, {json_p}, {html_p}")
    if args.json:
        print(json.dumps(leaderboard.to_json_dict(lb), indent=2, ensure_ascii=False))
    else:
        print(leaderboard.to_markdown(lb))
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    s = config.load()
    res_dir = Path(args.results_dir).expanduser().resolve() if args.results_dir else s.results_path
    ra = R.load_run(res_dir / args.run_a)
    rb = R.load_run(res_dir / args.run_b)
    if not ra or not rb:
        return _fail("Could not locate one or both run directories.", as_json=args.json, code=2)
    res = CMP.compare_runs(ra, rb, results_dir=res_dir)
    details = bool(getattr(args, "details", False))
    limit = int(getattr(args, "limit", 20) or 20)
    truncate = getattr(args, "truncate", 1200)
    if args.json:
        print(json.dumps(
            CMP.compare_to_dict(res, details=details, limit=limit, truncate=truncate),
            indent=2,
            ensure_ascii=False,
        ))
        return 0
    print(f"Run A: {ra.id} ({ra.model_label})")
    print(f"Run B: {rb.id} ({rb.model_label})")
    print(f"Comparable (gbench): {res.comparable} · scaffolds={res.scaffold_ids} · divergences={res.divergences}")
    for b in res.benchmarks:
        print(f"  {b.name:26s}  A={b.a}  B={b.b}  delta={b.delta}")
    print(f"Matched samples: {res.matched_samples} · +{len(res.improvements)} improved · -{len(res.regressions)} regressed")
    if details and res.regressions:
        print(f"\nTop regressions (showing up to {limit}):")
        for ia, ib in res.regressions[:limit]:
            sa = R.serialize_sample(ia, truncate=200)
            sb = R.serialize_sample(ib, truncate=200)
            print(f"  ✗ {sa['suite']}:{sa['idx']}  prompt={sa['prompt']!r}")
            print(f"      A(pass): {sa['response']!r}")
            print(f"      B(fail): {sb['response']!r}")
    return 0


def _cmd_traces(args: argparse.Namespace) -> int:
    s = config.load()
    res_dir = Path(args.results_dir).expanduser().resolve() if args.results_dir else s.results_path
    run = R.load_run(res_dir / args.run_id)
    if not run:
        return _fail(f"Run '{args.run_id}' not found in {res_dir}", as_json=args.json, code=2)
    rows = R.filter_samples(
        run,
        suite=args.benchmark or None,
        failed_only=args.failed,
        passed_only=args.passed,
        sample_ref=args.sample or None,
        limit=args.limit,
        truncate=args.truncate,
        include_raw=args.include_raw,
    )
    if args.json:
        print(json.dumps({
            "run_id": run.id,
            "model": run.model_label,
            "adapter": run.adapter or "base",
            "count": len(rows),
            "samples": rows,
        }, indent=2, ensure_ascii=False))
        return 0
    if not rows:
        print(f"No matching traces in {run.id}.")
        return 0
    for tr in rows:
        badge = "✔ PASS" if tr["passed"] is True else ("✗ FAIL" if tr["passed"] is False else "· N/A")
        print(f"[{badge}] {tr['suite']}:{tr['idx']}  {tr.get('sample_key', '')}")
        if tr.get("prompt"):
            print(f"  prompt  : {tr['prompt'][:240]}")
        if tr.get("response"):
            print(f"  response: {tr['response'][:240]}")
        if tr.get("gold"):
            print(f"  gold    : {tr['gold'][:160]}")
        if tr.get("error"):
            print(f"  error   : {tr['error'][:160]}")
    return 0


def _cmd_gate(args: argparse.Namespace) -> int:
    s = config.load()
    res_dir = Path(args.results_dir).expanduser().resolve() if args.results_dir else s.results_path
    ra = R.load_run(res_dir / args.baseline)
    rb = R.load_run(res_dir / args.candidate)
    if not ra or not rb:
        msg = "Could not locate one or both run directories for gate."
        if args.json:
            print(json.dumps({"verdict": "error", "passed": False, "exit_code": 2, "error": msg}, indent=2))
        else:
            print(msg, file=sys.stderr)
        return 2
    verdict = CMP.gate_runs(
        ra,
        rb,
        results_dir=res_dir,
        max_regression=args.max_regression,
        require_comparable=args.require_comparable,
        benchmarks=args.benchmarks,
        sample_limit=args.limit,
        truncate=args.truncate,
    )
    if not verdict["passed"]:
        jobs.emit_event(
            "gate_failed",
            {"baseline": ra.id, "candidate": rb.id, "verdict": verdict["verdict"], "summary": verdict["summary"]},
            origin="cli",
        )
    if args.json:
        print(json.dumps(verdict, indent=2, ensure_ascii=False))
    elif not args.quiet:
        print(verdict["summary"])
        for b in verdict["checked_benchmarks"]:
            ic = "✔" if b["passed"] else "✗"
            print(f"  {ic} {b['name']:24s}  base={b['baseline']}  cand={b['candidate']}  delta={b['delta']:+.2f}{b['unit']}")
    return int(verdict["exit_code"])


def _cmd_jobs(args: argparse.Namespace) -> int:
    items = jobs.list_jobs(active_only=args.active, limit=args.limit)
    active_runs = jobs.list_active_runs(prune_stale=True)
    if args.json:
        print(json.dumps({"jobs": items, "active_runs": active_runs}, indent=2, ensure_ascii=False, default=str))
        return 0
    if not items and not active_runs:
        print("No gbench-tui jobs found.")
        return 0
    for j in items:
        prog = j.get("progress") or [0, 0]
        p_s = f"{prog[0]}/{prog[1]}" if prog[1] else (j.get("current") or "—")
        print(f"{j['job_id']:28s}  {j['status']:10s}  {j.get('origin', 'cli'):5s}  pid={str(j.get('pid') or '-'):7s}  {p_s}")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    rec = jobs.get_job(args.job_id)
    if not rec:
        ar = jobs.get_active_run(args.job_id)
        if ar:
            if args.json:
                print(json.dumps(ar, indent=2, ensure_ascii=False, default=str))
            else:
                print(f"{ar['run_id']}  phase={ar.get('phase')}  progress={ar.get('progress')}  pid={ar.get('pid')}")
            return 0
        if args.json:
            print(json.dumps({"ok": False, "error": f"job '{args.job_id}' not found"}, indent=2))
        else:
            print(f"Job '{args.job_id}' not found.", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rec, indent=2, ensure_ascii=False, default=str))
        return 0
    print(f"Job     : {rec['job_id']} ({rec.get('kind')} · origin={rec.get('origin')})")
    print(f"Status  : {rec['status']}  pid={rec.get('pid')}  alive={rec.get('alive')}")
    print(f"Progress: {rec.get('progress')}  current={rec.get('current') or '—'}")
    if rec.get("run_ids"):
        print(f"Runs    : {', '.join(rec['run_ids'])}")
    if rec.get("error"):
        print(f"Error   : {rec['error']}")
    return 0


def _cmd_wait(args: argparse.Namespace) -> int:
    res = jobs.wait_job(args.job_id, timeout=args.timeout)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    elif not args.quiet:
        if res.get("error"):
            print(res["error"], file=sys.stderr)
        elif res.get("timed_out"):
            print(f"Timed out waiting for {args.job_id} (status={res['job'].get('status')}).", file=sys.stderr)
        else:
            j = res["job"]
            print(f"Job {args.job_id} finished: status={j.get('status')} exit_code={j.get('exit_code')}")
    if res.get("error"):
        return 2
    if res.get("timed_out"):
        return 124
    return 0 if res.get("ok") else 1


def _cmd_cancel(args: argparse.Namespace) -> int:
    res = jobs.cancel_job(args.job_id)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    elif not res.get("ok"):
        print(res.get("error", "cancel failed"), file=sys.stderr)
    else:
        print(f"Cancelled {args.job_id} (killed={res.get('killed')})")
    return 0 if res.get("ok") else 2


def _cmd_events(args: argparse.Namespace) -> int:
    jid = getattr(args, "job_id", None) or None
    evs = jobs.tail_events(limit=args.limit, event_type=args.event or None, job_id=jid)
    if args.json:
        print(json.dumps(evs, indent=2, ensure_ascii=False, default=str))
        return 0
    for e in evs:
        print(f"{e.get('ts', '')}  [{e.get('origin', 'cli')}]  {e.get('event', '')}  {e.get('run_id', e.get('job_id', ''))}")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    s = config.load()
    res_dir = Path(args.results_dir).expanduser().resolve() if args.results_dir else s.results_path
    if args.run_ids:
        runs = [r for rid in args.run_ids if (r := R.load_run(res_dir / rid)) is not None]
    else:
        runs = R.load_runs(res_dir)
    if not runs:
        print("No matching runs found to export.", file=sys.stderr)
        return 2
    summary = export.export_runs(
        runs,
        Path(args.out),
        fmt=args.format,
        schema=args.schema,
        split_filter=args.filter,
        reasoning_mode=args.reasoning,
        title=args.title,
    )
    if getattr(args, "json", False):
        print(json.dumps(summary, indent=2, ensure_ascii=False, default=str))
        return 0
    if not getattr(args, "quiet", False):
        print(
            f"Exported {summary['samples']} sample(s) and {summary['scores']} score(s) "
            f"from {summary['runs']} run(s) -> {summary['out_dir']}"
        )
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    s = config.load()
    if args.results_dir:
        s.results_dir = str(Path(args.results_dir).expanduser().resolve())
    md_p, html_p = report.write_report(s, title=args.title)
    if getattr(args, "json", False):
        print(json.dumps({"markdown": str(md_p), "html": str(html_p), "title": args.title}, indent=2))
        return 0
    if not getattr(args, "quiet", False):
        print(f"Wrote {md_p} and {html_p}")
    return 0


def _cmd_hardware(args: argparse.Namespace) -> int:
    hw = dict(hardware_snapshot())
    gpus = hw.get("gpu_inventory") or []
    apple_gpu = None if gpus else sysmem.host_gpu_info()
    if apple_gpu:
        hw["apple_gpu"] = apple_gpu
    if args.json:
        print(json.dumps(hw, indent=2, ensure_ascii=False, default=str))
        return 0
    print(f"gbench     : {_gb_ver()}")
    print(f"Host       : {hw.get('hostname')} ({hw.get('username')})")
    if gpus:
        print(f"GPUs       : {len(gpus)} ({hw.get('gpu_model')})")
    elif apple_gpu:
        print(f"GPUs       : 1 ({apple_gpu['summary']})")
    else:
        print("GPUs       : 0 (none)")
    print(f"Recommended: {hw.get('recommended')}")
    return 0


def _cmd_mem(args: argparse.Namespace) -> int:
    s = config.load()
    ep = s.find_endpoint(args.target)
    try:
        if ep is not None and not Path(args.target).expanduser().exists() and "/" not in args.target:
            rep = mem_estimate.estimate_endpoint(
                ep,
                kv_cache_dtype=args.kv_cache_dtype,
                gpu_memory=args.gpu_memory,
            )
            with config.edit_settings() as locked_s:
                locked_ep = locked_s.find_endpoint(ep.name)
                if locked_ep is not None:
                    locked_ep.est_mem_gb = rep.total_gib
        else:
            rep = mem_estimate.estimate_model(
                args.target,
                max_model_len=args.ctx,
                batch_size=args.batch_size,
                kv_cache_dtype=args.kv_cache_dtype,
                gpu_memory=args.gpu_memory,
                file=args.file,
                lora_path=args.lora,
            )
    except (ValueError, RuntimeError, FileNotFoundError, OSError) as exc:
        hint = (
            f"Pass an HF repo ID (`org/name`), a local `.gguf` file path, or configure a tokenizer with "
            f"`gbt endpoint set {ep.name} --tokenizer <hf_repo>`."
            if ep is not None
            else "Pass an HF repo ID (`org/name`), a local `.gguf` path, or a saved endpoint name."
        )
        return _fail(str(exc), as_json=args.json, code=2, hint=hint)
    if args.json:
        print(json.dumps(rep.to_dict(), indent=2, ensure_ascii=False))
        return 0
    print(rep.markdown)
    return 0


def _cmd_merge(args: argparse.Namespace) -> int:
    s = config.load()
    res_dir = Path(args.results_dir).expanduser().resolve() if args.results_dir else s.results_path
    out_dir = (
        Path(args.out).expanduser().resolve()
        if args.out
        else res_dir / f"merged-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    )
    dirs = [Path(d).expanduser() for d in args.dirs]
    res = runner.merge_shards(dirs, out_dir, dry_run=args.dry_run)
    if getattr(args, "json", False):
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
        return 0
    if not getattr(args, "quiet", False):
        print(f"{'Verified' if args.dry_run else 'Merged'} {len(dirs)} shard(s) -> {res['out_dir']}")
    return 0


def _cmd_web(args: argparse.Namespace) -> int:
    if importlib.util.find_spec("fastapi") is None or importlib.util.find_spec("uvicorn") is None:
        print("gbench web requires optional extras: run `uv sync --extra web` first.", file=sys.stderr)
        return 2
    s = config.load()
    res_dir = Path(args.results_dir).expanduser().resolve() if args.results_dir else s.results_path
    return subprocess.run(
        [sys.executable, "-m", "gbench.web", "--results-dir", str(res_dir), "--port", str(args.port)],
        check=False,
    ).returncode


def _cmd_metrics(args: argparse.Namespace) -> int:
    all_m = metrics.suite_metrics()
    rows = [m for m in all_m if not args.pillar or args.pillar.lower() in m.pillar.lower()]
    if args.json:
        print(json.dumps([
            {"name": m.name, "pillar": m.pillar, "metric_tag": m.metric_tag, "metric_full": m.metric_full, "source_file": m.source_file}
            for m in rows
        ], indent=2, ensure_ascii=False))
        return 0
    for m in rows:
        print(f"{m.name:26s}  {m.pillar:22s}  {m.metric_tag:14s}  {m.metric_full[:90]}")
    return 0


def _cmd_results_web(args: argparse.Namespace) -> int:
    s = config.load()
    if args.results_dir:
        s.results_dir = str(Path(args.results_dir).expanduser().resolve())
    out = results_web.write(s, include_traces=not args.no_traces)
    print(f"Wrote {out}")
    if args.open:
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        with contextlib.suppress(OSError):
            subprocess.Popen([opener, str(out)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 0


def _cmd_docs(args: argparse.Namespace) -> int:
    s = config.load()
    if args.results_dir:
        s.results_dir = str(Path(args.results_dir).expanduser().resolve())
    out = docs_web.write(s, out_path=Path(args.out).expanduser() if args.out else None)
    print(f"Wrote {out}")
    if args.open:
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        with contextlib.suppress(OSError):
            subprocess.Popen([opener, str(out)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 0


def _cmd_harness_lens(args: argparse.Namespace) -> int:
    act = args.hl_action
    if act == "open":
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        print(harness_lens.SPACE_URL)
        with contextlib.suppress(OSError):
            subprocess.Popen([opener, harness_lens.SPACE_URL], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return 0
    if act == "list":
        rows = harness_lens.list_harnesses(sync_remote=args.sync)
        if args.json:
            print(json.dumps(rows, indent=2, ensure_ascii=False))
            return 0
        for x in rows:
            tag = "●" if x["cached"] else "○"
            print(f"{tag} {x['id']:24s}  {x['language']:12s}  {x['tagline'][:78]}")
        return 0
    if act == "show":
        prof = harness_lens.load_harness(args.harness, refresh=args.refresh)
        if not prof:
            return _fail(f"Harness '{args.harness}' not found.", as_json=args.json, code=2)
        if args.json:
            print(json.dumps(prof, indent=2, ensure_ascii=False))
            return 0
        print(f"{prof['name']} ({prof['id']}) · {prof.get('language')} · {prof.get('ref')} · {prof.get('repo')}")
        print(prof.get("tagline", ""))
        print()
        for key, label in harness_lens.DIMENSIONS:
            d = (prof.get("dimensions") or {}).get(key) or {}
            if d.get("headline"):
                print(f"  {label:22s}: {d['headline']}")
        return 0
    if act == "compare":
        try:
            cmp_d = harness_lens.compare_harnesses(args.harness_a, args.harness_b)
        except (ValueError, OSError) as exc:
            return _fail(str(exc), as_json=args.json, code=2)
        if args.json:
            print(json.dumps(cmp_d, indent=2, ensure_ascii=False))
            return 0
        print(f"{cmp_d['a']['name']}  vs  {cmp_d['b']['name']}  ({cmp_d['source']})")
        for row in cmp_d["dimensions"]:
            print(f"\n[{row['label']}]")
            print(f"  A ({cmp_d['a']['id']}): {row['a_headline']}")
            print(f"  B ({cmp_d['b']['id']}): {row['b_headline']}")
        return 0
    if act == "check":
        s = config.load()
        ep = s.find_endpoint(args.endpoint)
        if not ep:
            return _fail(f"Endpoint '{args.endpoint}' not found in config.", as_json=args.json, code=2)
        res = harness_lens.compatibility_check(ep, suites=args.evals or s.run.evals, harness_id=args.harness)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        print(f"Compatibility: {res['endpoint']} × {res['harness_name'] or 'base'} ({res['warnings']} warning(s))")
        for c in res["checks"]:
            ic = {"ok": "✔", "warn": "⚠", "info": "◈"}.get(c["level"], "·")
            print(f"  {ic} {c['title']}\n      {c['detail']}")
        return 0
    return 2


def _cmd_install_skill(args: argparse.Namespace) -> int:
    if args.print_md:
        print(agent_skill.render_skill_md())
        return 0
    if args.status:
        inst = agent_skill.installed_targets()
        if not inst:
            print("gbench-tui Agent Skill is not installed in any standard directory.")
        else:
            for t in inst:
                print(f"✔ {t['key']:8s}  {t['dir'] / 'SKILL.md'}")
        return 0
    if args.dir:
        p = agent_skill.install_skill(Path(args.dir))
        print(f"Installed gbench-tui Agent Skill -> {p}")
        return 0
    targets = agent_skill.skill_targets()
    if args.target == "all":
        for t in targets:
            p = agent_skill.install_skill(t["dir"])
            print(f"Installed gbench-tui Agent Skill -> {p}")
        return 0
    t = next((x for x in targets if x["key"] == args.target), targets[0])
    p = agent_skill.install_skill(t["dir"])
    print(f"Installed gbench-tui Agent Skill -> {p}")
    return 0


def _cmd_install_mcp(args: argparse.Namespace) -> int:
    if args.status:
        inst = agent_skill.installed_mcp_targets()
        if args.json:
            print(json.dumps([{"key": t["key"], "path": str(t["path"]), "schema": t["schema"]} for t in inst], indent=2))
            return 0
        if not inst:
            print("gbench-tui MCP server is not registered in any standard config.")
        else:
            for t in inst:
                print(f"✔ {t['key']:8s}  {t['path']}")
        return 0
    if args.file:
        p = Path(args.file)
        if args.uninstall:
            ok = agent_skill.uninstall_mcp(p, schema=args.schema)
            if args.json:
                print(json.dumps({"ok": ok, "path": str(p)}, indent=2))
            else:
                print(f"{'Removed' if ok else 'Not found'} gbench-tui MCP entry in {p}")
            return 0
        out = agent_skill.install_mcp(p, command=args.command_bin, schema=args.schema)
        resolved_cmd, resolved_args = (
            agent_skill.default_mcp_command()
            if (not args.command_bin or args.command_bin == "auto")
            else (args.command_bin, ["mcp"])
        )
        if args.json:
            print(json.dumps({"ok": True, "path": str(out), "command": resolved_cmd, "args": resolved_args}, indent=2))
        else:
            print(f"Registered gbench-tui MCP server -> {out} ({resolved_cmd} {' '.join(resolved_args)})")
        return 0
    targets = agent_skill.mcp_targets()
    chosen = targets if args.target == "all" else [next((x for x in targets if x["key"] == args.target), targets[0])]
    results_list: list[dict] = []
    for t in chosen:
        if args.uninstall:
            ok = agent_skill.uninstall_mcp(t["path"], schema=t["schema"])
            results_list.append({"key": t["key"], "path": str(t["path"]), "removed": ok})
            if not args.json:
                print(f"{'Removed' if ok else 'Not present'}: {t['key']} ({t['path']})")
        else:
            out = agent_skill.install_mcp(t["path"], command=args.command_bin, schema=t["schema"])
            results_list.append({"key": t["key"], "path": str(out), "installed": True})
            if not args.json:
                print(f"Registered gbench-tui MCP server ({t['key']}) -> {out}")
    if args.json:
        print(json.dumps(results_list, indent=2, ensure_ascii=False))
    return 0


def _cmd_export_plugin(args: argparse.Namespace) -> int:
    info = agent_skill.export_plugin(Path(args.out), target=args.target, command=args.command_bin)
    if args.json:
        print(json.dumps(info, indent=2, ensure_ascii=False))
    else:
        print(f"Exported {info['count']} plugin file(s) ({', '.join(info['targets'])}) -> {info['out_dir']}")
    return 0


def _cmd_mcp(args: argparse.Namespace) -> int:
    return mcp_server.serve_stdio()


def _cmd_recommend(args: argparse.Namespace) -> int:
    s = config.load()
    res_dir = Path(args.results_dir).expanduser().resolve() if args.results_dir else s.results_path
    rec = recommend.recommend_models(
        s,
        harness=args.harness or "",
        pillar=args.pillar or "all",
        ctx=args.ctx,
        max_mem_pct=args.max_mem_pct,
        kv_cache_dtype=args.kv_cache_dtype,
        include_unbenchmarked=not args.benchmarked_only,
        emit_config=args.emit_config,
        results_dir=res_dir,
    )
    if args.json:
        print(json.dumps(rec, indent=2, ensure_ascii=False, default=str))
        return 0
    hw = rec["hardware"]
    print(f"Hardware : {hw['summary']} (usable cap {rec['max_mem_pct']:.0f}% = {rec['usable_gib'] or '?'} GiB · ctx={rec['ctx']})")
    if rec.get("harness"):
        print(f"Harness  : {rec['harness']['name'] or rec['harness']['id']} · pillar={rec['pillar']}")
    else:
        print(f"Pillar   : {rec['pillar']}")
    cands = rec["candidates"]
    if not cands:
        print("No endpoints or benchmark runs found. Run `gbt discover --add` first.")
        return 0
    print()
    for c in cands:
        p_s = f"{c['pillar_score']:.1f}%" if c["pillar_score"] is not None else "unbench"
        m_s = f"{c['mem_gib']:.1f}GiB" if c["mem_gib"] is not None else "?"
        sp_s = f"{c['decode_tok_s']:.1f}t/s" if c["decode_tok_s"] is not None else "—"
        star = "★" if c.get("pareto_optimal") else " "
        fit = "✔" if c["fits_memory"] is True else ("✗" if c["fits_memory"] is False else "·")
        print(f" #{c['rank']:<2d} {star} {fit} {c['model']:30s}  score={p_s:8s}  mem={m_s:8s}  speed={sp_s:9s}  adapter={c['adapter']}")
        if c["reasons"]:
            print(f"        + {'; '.join(c['reasons'][:3])}")
        if c["warnings"]:
            print(f"        ⚠ {'; '.join(c['warnings'][:3])}")
    if rec.get("suggested_benchmark_cmd"):
        print(f"\nFill coverage gaps:\n  {rec['suggested_benchmark_cmd']}")
    if rec.get("emitted_config"):
        em = rec["emitted_config"]
        print(f"\nProvider snippet ({em['harness']} -> {em['target_file']}):\n{em['snippet']}")
    return 0


def _cmd_db(args: argparse.Namespace) -> int:
    s = config.load()
    if getattr(args, "results_dir", None):
        s.results_dir = str(Path(args.results_dir).expanduser().resolve())
    action = args.db_action
    if action == "sync":
        ref = args.reference_db or s.reference_db or None
        res = DB.sync(s.results_path, out_db=Path(args.out) if args.out else None, reference_db=ref)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"Synced {res['db_path']} ({res['local_runs']} local + {res['reference_runs']} ref runs, {res['scores']} scores)")
        return 0
    if action == "query":
        dbf = Path(args.db) if args.db else DB.db_path(s)
        cols, rows = DB.query(dbf, args.sql)
        if args.json:
            print(json.dumps([dict(zip(cols, row)) for row in rows], indent=2, ensure_ascii=False, default=str))
        else:
            print(" | ".join(cols))
            print("-" * max(10, len(" | ".join(cols))))
            for row in rows:
                print(" | ".join("" if v is None else str(v) for v in row))
        return 0
    if action == "export-submission":
        runs = R.load_runs(s.results_path)
        res = DB.export_submission(runs, Path(args.out))
        if getattr(args, "json", False):
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"Exported {res['runs']} redacted run(s) -> {res['out_dir']}")
        return 0
    return 2


_SECRET_ENV_RE = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL|AUTH", re.IGNORECASE)


def _cmd_env(args: argparse.Namespace) -> int:
    act = args.env_action
    if act == "list":
        s = config.load()
        knobs = dict(s.gbench_env or {})
        if args.json:
            print(json.dumps({"gbench_env": knobs}, indent=2, ensure_ascii=False))
            return 0
        if not knobs:
            print("No GBENCH_* env knobs saved in config.json.")
            return 0
        for k, v in sorted(knobs.items()):
            print(f"{k}={v}")
        return 0
    if act == "set":
        key = str(args.key or "").strip().upper()
        val = str(args.value or "").strip()
        if not key.startswith("GBENCH_") or _SECRET_ENV_RE.search(key):
            return _fail(
                f"Refused to save `{key}`: only non-secret `GBENCH_*` variables may be persisted in config.json.",
                as_json=args.json,
                code=2,
                hint="Export API keys/tokens in your shell environment instead (e.g. `export GEMINI_API_KEY=...`).",
            )
        if not val:
            return _fail(f"Value for `{key}` cannot be empty.", as_json=args.json, code=2)
        with config.edit_settings() as s:
            s.gbench_env[key] = val
            knobs = dict(s.gbench_env)
        if args.json:
            print(json.dumps({"ok": True, "key": key, "value": val, "gbench_env": knobs}, indent=2))
        else:
            print(f"Saved {key}={val} in config.json.")
        return 0
    if act == "unset":
        key = str(args.key or "").strip().upper()
        with config.edit_settings() as s:
            removed = s.gbench_env.pop(key, None) is not None
            knobs = dict(s.gbench_env)
        if args.json:
            print(json.dumps({"ok": True, "key": key, "removed": removed, "gbench_env": knobs}, indent=2))
        else:
            print(f"{'Removed' if removed else 'Not set'}: {key}")
        return 0
    return 2


def _cmd_endpoint(args: argparse.Namespace) -> int:
    act = args.ep_action
    if act == "list":
        s = config.load()
        rows = [
            {
                "name": e.name,
                "active": e.name == s.active,
                "provider": e.provider_key,
                "base_url": e.base_url,
                "model": e.model,
                "api_key_env": e.api_key_env,
                "tokenizer": e.tokenizer,
                "effective_tokenizer": runner.effective_tokenizer(e),
                "quant": e.effective_quant,
                "adapter": e.effective_adapter or "base",
                "ctx": e.ctx,
                "est_mem_gb": e.est_mem_gb,
            }
            for e in s.endpoints
        ]
        if args.json:
            print(json.dumps({"active": s.active, "endpoints": rows}, indent=2, ensure_ascii=False))
            return 0
        if not rows:
            print("No saved endpoints. Pass `--base-url` + `--model` to `gbt run` or add one with `gbt endpoint add`.")
            return 0
        for r in rows:
            star = "★" if r["active"] else " "
            tok_s = r["effective_tokenizer"] or "(needs --tokenizer)"
            print(f"{star} {r['name']:30s}  {r['base_url']}  model={r['model'] or '—'}  tok={tok_s}")
        return 0
    if act == "add":
        name = str(args.name or "").strip()
        base_url = str(args.base_url or "").strip()
        model = str(args.model or "").strip()
        if not name or not base_url or not model:
            return _fail("`gbt endpoint add` requires <name>, --base-url, and --model.", as_json=args.json, code=2)
        with config.edit_settings() as s:
            existing = next((e for e in s.endpoints if e.name == name), None)
            if existing is not None:
                ep = existing
                ep.base_url = base_url
                ep.model = model
                ep.served_model_id = model
                if args.tokenizer is not None:
                    ep.tokenizer = args.tokenizer.strip()
                if args.api_key_env is not None:
                    ep.api_key_env = args.api_key_env.strip()
                if args.ctx is not None:
                    ep.ctx = int(args.ctx)
                if args.lora is not None:
                    ep.lora = args.lora.strip()
                    ep.adapter_name = config.detect_adapter(ep.lora) if ep.lora else ""
                if args.lora_scale is not None:
                    ep.lora_scale = float(args.lora_scale)
                if args.target_harness is not None:
                    ep.target_harness = args.target_harness.strip()
                created = False
            else:
                lora = (args.lora or "").strip()
                ep = config.Endpoint(
                    name=name,
                    base_url=base_url,
                    model=model,
                    served_model_id=model,
                    tokenizer=(args.tokenizer or "").strip(),
                    api_key_env=(args.api_key_env or "").strip(),
                    quant=config.detect_quant(model),
                    lora=lora,
                    lora_scale=float(args.lora_scale) if args.lora_scale is not None else 1.0,
                    adapter_name=config.detect_adapter(lora) if lora else "",
                    target_harness=(args.target_harness or "").strip(),
                    ctx=int(args.ctx) if args.ctx is not None else 16384,
                )
                s.endpoints.append(ep)
                created = True
            if args.active or not s.active:
                s.active = ep.name
            out = {
                "ok": True,
                "created": created,
                "active": s.active,
                "endpoint": {**asdict(ep), "effective_tokenizer": runner.effective_tokenizer(ep)},
            }
        if args.json:
            print(json.dumps(out, indent=2, ensure_ascii=False))
        else:
            print(f"{'Added' if created else 'Updated'} endpoint '{ep.name}' ({ep.base_url} · {ep.model})")
        return 0
    if act == "rm":
        name = str(args.name or "").strip()
        with config.edit_settings() as s:
            before = len(s.endpoints)
            s.endpoints = [e for e in s.endpoints if e.name != name]
            removed = len(s.endpoints) < before
            if s.active == name:
                s.active = s.endpoints[0].name if s.endpoints else ""
            active_now = s.active
        if not removed:
            return _fail(f"Endpoint '{name}' not found in config.", as_json=args.json, code=2)
        if args.json:
            print(json.dumps({"ok": True, "removed": name, "active": active_now}, indent=2, ensure_ascii=False))
        else:
            print(f"Removed endpoint '{name}'.")
        return 0
    if act == "set":
        with config.edit_settings() as s:
            ep = s.find_endpoint(args.name)
            if not ep:
                return _fail(f"Endpoint '{args.name}' not found in config.", as_json=args.json, code=2)
            if getattr(args, "base_url", None) is not None:
                ep.base_url = args.base_url.strip()
            if getattr(args, "model", None) is not None:
                ep.model = args.model.strip()
                ep.served_model_id = ep.model
            if getattr(args, "api_key_env", None) is not None:
                ep.api_key_env = args.api_key_env.strip()
            if args.tokenizer is not None:
                ep.tokenizer = args.tokenizer.strip()
            if args.ctx is not None:
                ep.ctx = int(args.ctx)
            if args.lora is not None:
                ep.lora = args.lora.strip()
                ep.adapter_name = config.detect_adapter(ep.lora) if ep.lora else ""
            if args.lora_scale is not None:
                ep.lora_scale = float(args.lora_scale)
            if args.target_harness is not None:
                ep.target_harness = args.target_harness.strip()
            if args.active:
                s.active = ep.name
            out = {
                "ok": True,
                "active": s.active,
                "endpoint": {**asdict(ep), "effective_tokenizer": runner.effective_tokenizer(ep)},
            }
        if args.json:
            print(json.dumps(out, indent=2, ensure_ascii=False))
        else:
            print(f"Updated endpoint '{ep.name}' (tokenizer={ep.tokenizer or '—'}, ctx={ep.ctx})")
        return 0
    return 2


def _ad_hoc_endpoint(base_url: str, model: str, *, api_key_env: str = "", tokenizer: str = "") -> config.Endpoint:
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", model.lower()).strip(".-")[:40] or "ad-hoc"
    return config.Endpoint(
        name=slug,
        base_url=base_url.strip(),
        model=model.strip(),
        served_model_id=model.strip(),
        tokenizer=tokenizer.strip(),
        api_key_env=api_key_env.strip(),
        quant=config.detect_quant(model),
    )


def _resolve_run_endpoint(s: config.Settings, args: argparse.Namespace) -> config.Endpoint | None:
    base_url = str(getattr(args, "base_url", "") or "").strip()
    model = str(getattr(args, "model", "") or "").strip()
    api_key_env = str(getattr(args, "api_key_env", "") or "").strip()
    tok = str(getattr(args, "tokenizer", "") or "").strip()
    ep_name = getattr(args, "endpoint", None)
    if base_url and model and not ep_name:
        return _ad_hoc_endpoint(base_url, model, api_key_env=api_key_env, tokenizer=tok)
    ep = s.find_endpoint(ep_name)
    if ep is None:
        if base_url and model:
            return _ad_hoc_endpoint(base_url, model, api_key_env=api_key_env, tokenizer=tok)
        return None
    if base_url:
        ep = replace(ep, base_url=base_url)
    if model:
        ep = replace(ep, model=model, served_model_id=model, quant=config.detect_quant(model) or ep.quant)
    if api_key_env:
        ep = replace(ep, api_key_env=api_key_env)
    if tok:
        ep = replace(ep, tokenizer=tok)
    return ep


def _tokenizer_error_hint(ep: config.Endpoint) -> str:
    sug = runner.suggest_local_tokenizer(ep.model)
    sug_part = f" Local HF cache match: `--tokenizer {sug}`." if sug else ""
    return (
        f"gbench --remote-endpoint requires --tokenizer when `--model` ({ep.model or ep.name}) is not a valid "
        f"Hugging Face `org/model` repo ID or local tokenizer dir. Pass `--tokenizer <hf_repo_or_path>`." + sug_part
    )


def _arena_bg_argv(args: argparse.Namespace) -> list[str]:
    argv = ["arena", "--preset", args.preset]
    if args.endpoints:
        argv += ["--endpoints", *args.endpoints]
    if args.endpoint:
        argv += ["--endpoint", args.endpoint]
    if getattr(args, "base_url", ""):
        argv += ["--base-url", args.base_url]
    if getattr(args, "model", ""):
        argv += ["--model", args.model]
    if getattr(args, "api_key_env", ""):
        argv += ["--api-key-env", args.api_key_env]
    if args.lora:
        argv += ["--lora", args.lora, "--scales", *[str(x) for x in args.scales]]
    if getattr(args, "eval_limit", None) is not None:
        argv += ["--eval-limit", str(args.eval_limit)]
    if getattr(args, "max_output_tokens", None) is not None:
        argv += ["--max-output-tokens", str(args.max_output_tokens)]
    if getattr(args, "thinking", False):
        argv += ["--thinking"]
    if getattr(args, "tokenizer", ""):
        argv += ["--tokenizer", args.tokenizer]
    if getattr(args, "dry_run", False):
        argv += ["--dry-run"]
    if args.results_dir:
        argv += ["--results-dir", args.results_dir]
    if args.on_complete:
        argv += ["--on-complete", args.on_complete]
    return argv


def _cmd_arena(args: argparse.Namespace) -> int:
    s = config.load()
    if args.results_dir:
        s.results_dir = str(Path(args.results_dir).expanduser().resolve())
    tok_override = str(getattr(args, "tokenizer", "") or "").strip()
    dry_run = bool(getattr(args, "dry_run", False))
    eval_limit = getattr(args, "eval_limit", None)
    max_out = getattr(args, "max_output_tokens", None)
    thinking = True if getattr(args, "thinking", False) else None
    if args.lora:
        ep = _resolve_run_endpoint(s, args)
        if not ep:
            return _fail(
                "No endpoint configured for LoRA Scale Arena.",
                as_json=args.json,
                code=2,
                hint="Pass `--base-url <url> --model <id>` or configure a saved endpoint with `gbt endpoint add`.",
            )
        if not runner.effective_tokenizer(ep):
            return _fail(
                f"Endpoint '{ep.name}' has no --tokenizer set (required by gbench with --remote-endpoint).",
                as_json=args.json,
                code=2,
                hint=_tokenizer_error_hint(ep),
            )
        scales = [float(x) for x in args.scales]
        specs = runner.build_lora_scale_arena_specs(
            ep,
            args.lora,
            scales,
            args.preset,
            s,
            dry_run=dry_run,
            eval_limit=eval_limit,
            max_output_tokens=max_out,
            thinking=thinking,
        )
        label = f"LoRA Arena ({Path(args.lora).stem})"
    else:
        if args.endpoints:
            eps = [e for e in s.endpoints if e.name in set(args.endpoints)]
        else:
            eps = list(s.endpoints)
        if not eps:
            return _fail(
                "No endpoints selected for Arena.",
                as_json=args.json,
                code=2,
                hint="Add endpoints via `gbt endpoint add <name> --base-url <url> --model <id>` first.",
            )
        if tok_override:
            eps = [replace(e, tokenizer=tok_override) for e in eps]
        missing_tok = [e.name for e in eps if not runner.effective_tokenizer(e)]
        if missing_tok:
            return _fail(
                f"Endpoint(s) missing --tokenizer (required by gbench with --remote-endpoint): {', '.join(missing_tok)}",
                as_json=args.json,
                code=2,
                hint="Pass --tokenizer <hf_repo_or_path> or set it per endpoint with `gbt endpoint set <name> --tokenizer <id>`.",
            )
        specs = runner.build_arena_specs(
            eps,
            args.preset,
            s,
            stop_between=True,
            dry_run=dry_run,
            eval_limit=eval_limit,
            max_output_tokens=max_out,
            thinking=thinking,
        )
        label = f"Arena ({args.preset})"
    if args.background:
        lock = runner.active_lock_info()
        if lock is not None:
            return _fail(
                f"Another gbench-tui run is already active (pid {lock.get('pid')}, {lock.get('run_id', '?')}).",
                as_json=args.json,
                code=2,
                hint="Wait for the active run to finish (`gbt jobs --active`) or cancel it (`gbt cancel <job_id>`).",
                extra={"code": "run_active", "active_pid": lock.get("pid"), "active_run_id": lock.get("run_id", "")},
            )
        job = jobs.spawn_background_job(
            "arena",
            _arena_bg_argv(args),
            origin="cli",
            meta={"label": label, "preset": args.preset, "steps": len(specs), "dry_run": dry_run},
        )
        if args.json:
            print(json.dumps(job, indent=2, ensure_ascii=False, default=str))
        elif not args.quiet:
            print(f"Started background arena job {job['job_id']} (pid={job.get('pid')}, steps={len(specs)})")
        return 0
    events_stream = sys.stdout if args.events_jsonl else None
    on_line = None if (args.quiet or args.json or args.events_jsonl) else print
    res = runner.run_batch_sync(
        specs,
        s,
        label=label,
        on_line=on_line,
        origin="cli",
        events_stream=events_stream,
        on_complete=args.on_complete or "",
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    return int(res["exit_code"])


def _run_bg_argv(args: argparse.Namespace) -> list[str]:
    argv = ["run"]
    if args.endpoint:
        argv += ["--endpoint", args.endpoint]
    if getattr(args, "base_url", ""):
        argv += ["--base-url", args.base_url]
    if getattr(args, "model", ""):
        argv += ["--model", args.model]
    if getattr(args, "api_key_env", ""):
        argv += ["--api-key-env", args.api_key_env]
    if args.preset:
        argv += ["--preset", args.preset]
    else:
        argv += ["--tier", args.tier]
        if args.evals:
            argv += ["--evals", *args.evals]
    if args.eval_limit is not None:
        argv += ["--eval-limit", str(args.eval_limit)]
    if args.max_output_tokens is not None:
        argv += ["--max-output-tokens", str(args.max_output_tokens)]
    if args.thinking:
        argv += ["--thinking"]
    if args.dry_run:
        argv += ["--dry-run"]
    if getattr(args, "tokenizer", ""):
        argv += ["--tokenizer", args.tokenizer]
    if args.lora:
        argv += ["--lora", args.lora, "--lora-scale", str(args.lora_scale)]
    if args.results_dir:
        argv += ["--results-dir", args.results_dir]
    if args.on_complete:
        argv += ["--on-complete", args.on_complete]
    return argv


def _cmd_run(args: argparse.Namespace) -> int:
    if args.gbench_args:
        extra = list(args.gbench_args)
        if extra and extra[0] == "--":
            extra = extra[1:]
        return subprocess.run([sys.executable, "-m", "gbench.cli", *extra], check=False).returncode
    s = config.load()
    if args.results_dir:
        s.results_dir = str(Path(args.results_dir).expanduser().resolve())
    ep = _resolve_run_endpoint(s, args)
    if not ep:
        return _fail(
            "No target endpoint specified.",
            as_json=args.json,
            code=2,
            hint="Pass `--base-url <url> --model <id> [--api-key-env <VAR>] [--tokenizer <hf_id>]` or save an endpoint via `gbt endpoint add`.",
        )
    if args.lora:
        ep = replace(
            ep,
            lora=args.lora,
            lora_scale=args.lora_scale,
            adapter_name=config.detect_adapter(args.lora),
        )
    if not runner.effective_tokenizer(ep):
        return _fail(
            f"Endpoint '{ep.name}' has no --tokenizer set (required by gbench with --remote-endpoint).",
            as_json=args.json,
            code=2,
            hint=_tokenizer_error_hint(ep),
        )
    if args.background:
        lock = runner.active_lock_info()
        if lock is not None:
            return _fail(
                f"Another gbench-tui run is already active (pid {lock.get('pid')}, {lock.get('run_id', '?')}).",
                as_json=args.json,
                code=2,
                hint="Wait for the active run to finish (`gbt jobs --active`) or cancel it (`gbt cancel <job_id>`).",
                extra={"code": "run_active", "active_pid": lock.get("pid"), "active_run_id": lock.get("run_id", "")},
            )
        job = jobs.spawn_background_job(
            "run",
            _run_bg_argv(args),
            origin="cli",
            meta={
                "endpoint": ep.name,
                "base_url": ep.base_url,
                "model": ep.model,
                "preset": args.preset or "",
                "tier": args.tier,
                "evals": args.evals or [],
                "eval_limit": args.eval_limit,
                "dry_run": bool(args.dry_run),
            },
        )
        if args.json:
            print(json.dumps(job, indent=2, ensure_ascii=False, default=str))
        elif not args.quiet:
            print(f"Started background run job {job['job_id']} (pid={job.get('pid')})")
        return 0
    events_stream = sys.stdout if args.events_jsonl else None
    on_line = None if (args.quiet or args.json or args.events_jsonl) else print
    if args.preset:
        specs = runner.specs_for_preset(
            ep,
            args.preset,
            s,
            dry_run=bool(args.dry_run),
            eval_limit=args.eval_limit,
            max_output_tokens=args.max_output_tokens,
            thinking=True if args.thinking else None,
        )
        res = runner.run_batch_sync(
            specs,
            s,
            label=f"Preset {args.preset}",
            on_line=on_line,
            origin="cli",
            events_stream=events_stream,
            on_complete=args.on_complete or "",
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
        return int(res["exit_code"])
    sp = runner.RunSpec(
        endpoint=ep,
        tier=args.tier,
        evals=args.evals or s.run.evals,
        eval_limit=args.eval_limit if args.eval_limit is not None else s.run.eval_limit,
        max_output_tokens=args.max_output_tokens or s.run.max_output_tokens,
        thinking=args.thinking,
        dry_run=args.dry_run,
    )
    res = runner.run_sync_detailed(
        sp,
        s,
        on_line=on_line,
        origin="cli",
        events_stream=events_stream,
        on_complete=args.on_complete or "",
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    return int(res["exit_code"])


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gbt",
        description=f"gbench-tui v{__version__} — faithful TUI & CLI for gbench {_gb_ver()}",
    )
    p.add_argument("--version", action="version", version=f"gbench-tui {__version__} (gbench {_gb_ver()})")
    sub = p.add_subparsers(dest="command")

    p_set = sub.add_parser("setup", help="One-command onboarding: initialize config & install Agent Skill (MCP opt-in)")
    p_set.add_argument("--agents", choices=("auto", "all", "none"), default="auto",
                       help="Which coding agents to configure (default: auto-detect installed agents)")
    p_set.add_argument("--timeout", type=float, default=0.8)
    p_set.add_argument("--command", dest="command_bin", default="auto",
                       help="MCP executable command, used with --with-mcp (default: auto -> active venv gbt)")
    p_set.add_argument("--with-mcp", action="store_true",
                       help="Also register the optional native MCP server (`gbt mcp`) in the selected agents")
    p_set.add_argument("--json", action="store_true")
    p_set.set_defaults(func=_cmd_setup)

    p_doc = sub.add_parser("doctor", help="Audit PATH, gbench runtime, transformers, Docker, sandbox, Skill & MCP")
    p_doc.add_argument("--timeout", type=float, default=0.8)
    p_doc.add_argument("--json", action="store_true")
    p_doc.set_defaults(func=_cmd_doctor)

    p_ctx = sub.add_parser("context", help="One-shot environment snapshot (hardware, Docker, sandbox, saved endpoints & presets)")
    p_ctx.add_argument("--timeout", type=float, default=0.8)
    p_ctx.add_argument("--json", action="store_true")
    p_ctx.set_defaults(func=_cmd_context)

    p_pre = sub.add_parser("presets", help="List built-in and custom gbench presets with steps & platform requirements")
    p_pre.add_argument("--json", action="store_true")
    p_pre.set_defaults(func=_cmd_presets)

    p_imp = sub.add_parser("import-gguf", help="Import local GGUF models via binary header scan")
    p_imp.add_argument("folder", help="Folder to scan")
    p_imp.add_argument("--recursive", action="store_true")
    p_imp.add_argument("--add", action="store_true")
    p_imp.add_argument("--json", action="store_true")
    p_imp.add_argument("-q", "--quiet", action="store_true")
    p_imp.set_defaults(func=_cmd_import_gguf)

    p_su = sub.add_parser("suites", help="List gbench eval suites & Golden Set tasks")
    p_su.add_argument("--pillar", default="")
    p_su.add_argument("--golden", action="store_true")
    p_su.add_argument("--verbose", action="store_true", help="Include full canonical_sync & Golden messages in --json")
    p_su.add_argument("--json", action="store_true")
    p_su.set_defaults(func=_cmd_suites)

    p_runs = sub.add_parser("runs", help="List gbench runs")
    p_runs.add_argument("--results-dir", default=None)
    p_runs.add_argument("--all", action="store_true", help="Include archived runs")
    p_runs.add_argument("--json", action="store_true")
    p_runs.set_defaults(func=_cmd_runs)

    p_lb = sub.add_parser("leaderboard", help="Display or write verbatim gbench leaderboard")
    p_lb.add_argument("--results-dir", default=None)
    p_lb.add_argument("--pillar", default="all")
    p_lb.add_argument("--comparable", action="store_true")
    p_lb.add_argument("--write", action="store_true", help="Write leaderboard.md, .json and .html")
    p_lb.add_argument("--json", action="store_true")
    p_lb.set_defaults(func=_cmd_leaderboard)

    p_cmp = sub.add_parser("compare", help="Compare two gbench runs (A vs B)")
    p_cmp.add_argument("run_a")
    p_cmp.add_argument("run_b")
    p_cmp.add_argument("--results-dir", default=None)
    p_cmp.add_argument("--details", "--regressions-detail", dest="details", action="store_true",
                       help="Include sample-level regression & improvement diffs")
    p_cmp.add_argument("--limit", type=int, default=20, help="Max sample diffs to include with --details")
    p_cmp.add_argument("--truncate", type=int, default=1200, help="Max chars per trace field (0 = no truncation)")
    p_cmp.add_argument("--json", action="store_true")
    p_cmp.set_defaults(func=_cmd_compare)

    p_tr = sub.add_parser("traces", help="Inspect verbatim per-sample traces from a gbench run")
    p_tr.add_argument("run_id")
    p_tr.add_argument("--benchmark", "--suite", dest="benchmark", default="", help="Filter by benchmark/suite name")
    p_tr.add_argument("--failed", action="store_true", help="Only failed/incorrect samples")
    p_tr.add_argument("--passed", action="store_true", help="Only passed/correct samples")
    p_tr.add_argument("--sample", default="", help="Specific sample ref, e.g. bfcl:3 or 3")
    p_tr.add_argument("--limit", type=int, default=20, help="Max samples to return (0 = all)")
    p_tr.add_argument("--truncate", type=int, default=1200, help="Max chars per prompt/response/reasoning field (0 = full)")
    p_tr.add_argument("--include-raw", action="store_true", help="Include raw redacted gbench trace object")
    p_tr.add_argument("--results-dir", default=None)
    p_tr.add_argument("--json", action="store_true")
    p_tr.set_defaults(func=_cmd_traces)

    p_gate = sub.add_parser("gate", help="Deterministic pass/fail regression gate between baseline and candidate runs")
    p_gate.add_argument("--baseline", required=True, help="Baseline run ID")
    p_gate.add_argument("--candidate", required=True, help="Candidate run ID")
    p_gate.add_argument("--max-regression", type=float, default=2.0, help="Max allowed drop in points/units (default: 2.0)")
    p_gate.add_argument("--require-comparable", action="store_true",
                        help="Return exit code 2 if gbench flags scaffold/config divergence")
    p_gate.add_argument("--benchmarks", nargs="+", default=None, help="Restrict gate to specific benchmark names")
    p_gate.add_argument("--limit", type=int, default=10, help="Max worst regressed samples to include")
    p_gate.add_argument("--truncate", type=int, default=800, help="Max chars per sample field")
    p_gate.add_argument("--results-dir", default=None)
    p_gate.add_argument("--json", action="store_true")
    p_gate.add_argument("-q", "--quiet", action="store_true")
    p_gate.set_defaults(func=_cmd_gate)

    p_jobs = sub.add_parser("jobs", help="List background gbench-tui jobs and active runs")
    p_jobs.add_argument("--active", action="store_true", help="Show only active/running jobs")
    p_jobs.add_argument("--limit", type=int, default=50)
    p_jobs.add_argument("--json", action="store_true")
    p_jobs.set_defaults(func=_cmd_jobs)

    p_stat = sub.add_parser("status", help="Inspect live status of a background job or active run")
    p_stat.add_argument("job_id")
    p_stat.add_argument("--json", action="store_true")
    p_stat.set_defaults(func=_cmd_status)

    p_wait = sub.add_parser("wait", help="Wait for a background job to finish")
    p_wait.add_argument("job_id")
    p_wait.add_argument("--timeout", type=float, default=None, help="Timeout in seconds (exit 124 on timeout)")
    p_wait.add_argument("--json", action="store_true")
    p_wait.add_argument("-q", "--quiet", action="store_true")
    p_wait.set_defaults(func=_cmd_wait)

    p_can = sub.add_parser("cancel", help="Cancel a running background job")
    p_can.add_argument("job_id")
    p_can.add_argument("--json", action="store_true")
    p_can.set_defaults(func=_cmd_cancel)

    p_ev = sub.add_parser("events", help="Inspect recent structured lifecycle events (events.jsonl)")
    p_ev.add_argument("job_id", nargs="?", default=None, help="Optional job ID to filter events")
    p_ev.add_argument("--limit", type=int, default=30)
    p_ev.add_argument("--event", default="", help="Filter by event type (e.g. run_finished, gate_failed)")
    p_ev.add_argument("--json", action="store_true")
    p_ev.set_defaults(func=_cmd_events)

    p_exp = sub.add_parser("export", help="Export gbench evaluation runs as JSONL/Parquet dataset")
    p_exp.add_argument("run_ids", nargs="*", help="Run IDs (empty = all non-archived runs)")
    p_exp.add_argument("--out", "-o", required=True)
    p_exp.add_argument("--schema", choices=export.SCHEMAS, default="gbench")
    p_exp.add_argument("--format", choices=("jsonl", "parquet"), default="jsonl")
    p_exp.add_argument("--filter", choices=export.FILTER_MODES, default="all")
    p_exp.add_argument("--reasoning", choices=export.REASONING_MODES, default="think_tags")
    p_exp.add_argument("--title", default="gbench Evaluation Dataset")
    p_exp.add_argument("--results-dir", default=None)
    p_exp.add_argument("--json", action="store_true")
    p_exp.add_argument("-q", "--quiet", action="store_true")
    p_exp.set_defaults(func=_cmd_export)

    p_rep = sub.add_parser("report", help="Generate Markdown & HTML report")
    p_rep.add_argument("--results-dir", default=None)
    p_rep.add_argument("--title", default="gbench Evaluation Report")
    p_rep.add_argument("--json", action="store_true")
    p_rep.add_argument("-q", "--quiet", action="store_true")
    p_rep.set_defaults(func=_cmd_report)

    p_hw = sub.add_parser("hardware", help="Show gbench hardware & calibration snapshot")
    p_hw.add_argument("--json", action="store_true")
    p_hw.set_defaults(func=_cmd_hardware)

    p_mem = sub.add_parser("mem", help="Estimate model inference memory via hf-mem (no weight download)")
    p_mem.add_argument("target", help="Saved endpoint name, Hugging Face repo ID (org/name), or local .gguf path")
    p_mem.add_argument("--ctx", type=int, default=None, help="Context length (--max-model-len)")
    p_mem.add_argument("--batch-size", type=int, default=1)
    p_mem.add_argument("--kv-cache-dtype", default="auto")
    p_mem.add_argument("--gpu-memory", default=None, help="Target GPU/RAM capacity, e.g. 24GiB or 8x80GiB")
    p_mem.add_argument("--file", default=None, help="Specific file/quantization inside a Hub repo")
    p_mem.add_argument("--lora", default="", help="Optional local LoRA GGUF path to add to estimate")
    p_mem.add_argument("--json", action="store_true")
    p_mem.set_defaults(func=_cmd_mem)

    p_merge = sub.add_parser("merge", help="Merge sharded gbench eval runs via gbench.merge.merge_runs")
    p_merge.add_argument("dirs", nargs="+", help="Two or more sharded run directories")
    p_merge.add_argument("--out", "-o", default=None)
    p_merge.add_argument("--results-dir", default=None)
    p_merge.add_argument("--dry-run", action="store_true")
    p_merge.add_argument("--json", action="store_true")
    p_merge.add_argument("-q", "--quiet", action="store_true")
    p_merge.set_defaults(func=_cmd_merge)

    p_web = sub.add_parser("web", help="Launch gbench's official web UI (`python -m gbench.web`)")
    p_web.add_argument("--port", type=int, default=8765)
    p_web.add_argument("--results-dir", default=None)
    p_web.set_defaults(func=_cmd_web)

    p_met = sub.add_parser("metrics", help="Show exact per-benchmark metrics extracted from gbench")
    p_met.add_argument("--pillar", default="")
    p_met.add_argument("--json", action="store_true")
    p_met.set_defaults(func=_cmd_metrics)

    p_rw = sub.add_parser("results-web", help="Generate offline interactive results.html dashboard")
    p_rw.add_argument("--results-dir", default=None)
    p_rw.add_argument("--no-traces", action="store_true")
    p_rw.add_argument("--open", action="store_true")
    p_rw.set_defaults(func=_cmd_results_web)

    p_docs = sub.add_parser("docs", help="Generate offline interactive docs site (tiers, providers, categories, CLI)")
    p_docs.add_argument("--results-dir", default=None)
    p_docs.add_argument("--out", "-o", default=None)
    p_docs.add_argument("--open", action="store_true")
    p_docs.set_defaults(func=_cmd_docs)

    p_sk = sub.add_parser("install-skill", help="Install the `gbench-tui` Agent Skill (SKILL.md) for AI coding agents")
    p_sk.add_argument("--target", choices=("agents", "agy", "claude", "cursor", "opencode", "project", "all"), default="agents")
    p_sk.add_argument("--dir", default=None, help="Install into a custom directory")
    p_sk.add_argument("--status", action="store_true", help="Show where the Agent Skill is currently installed")
    p_sk.add_argument("--print", dest="print_md", action="store_true", help="Print SKILL.md to stdout")
    p_sk.set_defaults(func=_cmd_install_skill)

    p_mcp = sub.add_parser("mcp", help="Start the native stdio MCP server for Antigravity, Claude Code, Cursor & OpenCode")
    p_mcp.set_defaults(func=_cmd_mcp)

    p_imcp = sub.add_parser("install-mcp", help="Register `gbt mcp` in Antigravity, Claude Code, Cursor, OpenCode or project config")
    p_imcp.add_argument("--target", choices=("agy", "claude", "cursor", "opencode", "project", "all"), default="agy")
    p_imcp.add_argument("--file", default=None, help="Custom MCP config JSON file path")
    p_imcp.add_argument("--schema", choices=("mcpServers", "opencode"), default="mcpServers", help="Schema when using --file")
    p_imcp.add_argument(
        "--command",
        dest="command_bin",
        default="auto",
        help="Executable command to invoke (default: auto -> current venv gbt / python -m gbtui)",
    )
    p_imcp.add_argument("--status", action="store_true", help="Show where gbench-tui MCP server is currently registered")
    p_imcp.add_argument("--uninstall", action="store_true", help="Remove gbench-tui from the target MCP config")
    p_imcp.add_argument("--json", action="store_true")
    p_imcp.set_defaults(func=_cmd_install_mcp)

    p_plug = sub.add_parser("export-plugin", help="Export Antigravity (`plugin.json`) & Claude Code (`.claude-plugin`) bundles")
    p_plug.add_argument("--out", "-o", required=True, help="Output directory for generated plugin bundles")
    p_plug.add_argument("--target", choices=("agy", "claude", "all"), default="all")
    p_plug.add_argument("--command", dest="command_bin", default="gbt", help="Executable command for MCP config")
    p_plug.add_argument("--json", action="store_true")
    p_plug.set_defaults(func=_cmd_export_plugin)

    p_rec = sub.add_parser("recommend", help="Recommend best local model + LoRA (Hardware × hf-mem × gbench × Harness Lens)")
    p_rec.add_argument("--harness", default="", help="Target coding harness (claude-code, opencode, codex, aider, pi, hermes-agent)")
    p_rec.add_argument("--pillar", default="all", help="Benchmark pillar (e.g. Coding, Math, Tool Use, all)")
    p_rec.add_argument("--ctx", type=int, default=32768, help="Target context window length")
    p_rec.add_argument("--max-mem-pct", type=float, default=80.0, help="Max %% of host VRAM/RAM allowed (default: 80)")
    p_rec.add_argument("--kv-cache-dtype", default="auto")
    p_rec.add_argument("--benchmarked-only", action="store_true", help="Exclude unbenchmarked endpoints")
    p_rec.add_argument("--emit-config", action="store_true", help="Emit secret-free provider config snippet for top match")
    p_rec.add_argument("--results-dir", default=None)
    p_rec.add_argument("--json", action="store_true")
    p_rec.set_defaults(func=_cmd_recommend)

    p_hl = sub.add_parser("harness-lens", help="Inspect & compare coding-agent harnesses via harness-hub/harness-lens")
    hl_sub = p_hl.add_subparsers(dest="hl_action", required=True)

    p_hll = hl_sub.add_parser("list", help="List known harnesses (optionally sync all 47 from HF Space)")
    p_hll.add_argument("--sync", action="store_true")
    p_hll.add_argument("--json", action="store_true")
    p_hll.set_defaults(func=_cmd_harness_lens)

    p_hls = hl_sub.add_parser("show", help="Show all 10 verified dimensions for a harness")
    p_hls.add_argument("harness")
    p_hls.add_argument("--refresh", action="store_true")
    p_hls.add_argument("--json", action="store_true")
    p_hls.set_defaults(func=_cmd_harness_lens)

    p_hlc = hl_sub.add_parser("compare", help="Compare two coding-agent harnesses side-by-side")
    p_hlc.add_argument("harness_a")
    p_hlc.add_argument("harness_b")
    p_hlc.add_argument("--json", action="store_true")
    p_hlc.set_defaults(func=_cmd_harness_lens)

    p_hlk = hl_sub.add_parser("check", help="Run pre-run compatibility check (Endpoint × Harness × gbench suites)")
    p_hlk.add_argument("endpoint", nargs="?", default=None)
    p_hlk.add_argument("--harness", default=None)
    p_hlk.add_argument("--evals", nargs="+", default=None)
    p_hlk.add_argument("--json", action="store_true")
    p_hlk.set_defaults(func=_cmd_harness_lens)

    p_hlo = hl_sub.add_parser("open", help="Open https://huggingface.co/spaces/harness-hub/harness-lens in browser")
    p_hlo.set_defaults(func=_cmd_harness_lens)

    p_db = sub.add_parser("db", help="Manage SQLite gbench_results.db (sync, read-only SQL query & redacted submissions)")
    db_sub = p_db.add_subparsers(dest="db_action", required=True)

    p_dbs = db_sub.add_parser("sync", help="Sync local runs + optional reference DB into gbench_results.db")
    p_dbs.add_argument("--results-dir", default=None)
    p_dbs.add_argument("--out", default=None)
    p_dbs.add_argument("--reference-db", default=None)
    p_dbs.add_argument("--json", action="store_true")
    p_dbs.set_defaults(func=_cmd_db)

    p_dbq = db_sub.add_parser("query", help="Run a read-only SQL query against gbench_results.db")
    p_dbq.add_argument("sql")
    p_dbq.add_argument("--db", default=None)
    p_dbq.add_argument("--results-dir", default=None)
    p_dbq.add_argument("--json", action="store_true")
    p_dbq.set_defaults(func=_cmd_db)

    p_dbsub = db_sub.add_parser("export-submission", help="Export redacted JSON bundle for community DB")
    p_dbsub.add_argument("--out", "-o", required=True)
    p_dbsub.add_argument("--results-dir", default=None)
    p_dbsub.add_argument("--json", action="store_true")
    p_dbsub.set_defaults(func=_cmd_db)

    p_env = sub.add_parser("env", help="Manage non-secret `GBENCH_*` env knobs (e.g. `gbt env set GBENCH_SANDBOX none`)")
    env_sub = p_env.add_subparsers(dest="env_action", required=True)

    p_envl = env_sub.add_parser("list", help="List saved `GBENCH_*` env knobs")
    p_envl.add_argument("--json", action="store_true")
    p_envl.set_defaults(func=_cmd_env)

    p_envs = env_sub.add_parser("set", help="Save a non-secret `GBENCH_*` env knob (blocks KEY/TOKEN/SECRET)")
    p_envs.add_argument("key", help="Env var name starting with GBENCH_ (e.g. GBENCH_SANDBOX)")
    p_envs.add_argument("value", help="Value (e.g. none)")
    p_envs.add_argument("--json", action="store_true")
    p_envs.set_defaults(func=_cmd_env)

    p_envu = env_sub.add_parser("unset", help="Remove a saved `GBENCH_*` env knob")
    p_envu.add_argument("key")
    p_envu.add_argument("--json", action="store_true")
    p_envu.set_defaults(func=_cmd_env)

    p_ep = sub.add_parser("endpoint", help="Manage saved endpoints (add, list, set, rm)")
    ep_sub = p_ep.add_subparsers(dest="ep_action", required=True)

    p_epa = ep_sub.add_parser("add", help="Save a reusable endpoint alias (base-url, model-id, optional api-key-env/tokenizer)")
    p_epa.add_argument("name", help="Short alias name (e.g. lfm3-ollama)")
    p_epa.add_argument("--base-url", required=True, help="OpenAI-compatible base URL (e.g. http://127.0.0.1:11434/v1)")
    p_epa.add_argument("--model", required=True, help="Served model ID (e.g. Qwen/Qwen3-32B or lfm3:1.7b-nvfp4)")
    p_epa.add_argument("--api-key-env", default="", help="Env var name holding API key (never pass literal keys)")
    p_epa.add_argument("--tokenizer", default="", help="HF repo ID or local path (only needed if --model is not org/model)")
    p_epa.add_argument("--ctx", type=int, default=None, help="Context length")
    p_epa.add_argument("--lora", default=None, help="Optional local LoRA GGUF path")
    p_epa.add_argument("--lora-scale", type=float, default=None)
    p_epa.add_argument("--target-harness", default=None)
    p_epa.add_argument("--active", action="store_true", help="Set as the active default endpoint")
    p_epa.add_argument("--json", action="store_true")
    p_epa.set_defaults(func=_cmd_endpoint)

    p_epl = ep_sub.add_parser("list", help="List saved endpoints and their effective --tokenizer")
    p_epl.add_argument("--json", action="store_true")
    p_epl.set_defaults(func=_cmd_endpoint)

    p_eps = ep_sub.add_parser("set", help="Update settings on a saved endpoint (base-url, model, api-key-env, tokenizer, ctx, lora, active)")
    p_eps.add_argument("name", help="Saved endpoint name or model id")
    p_eps.add_argument("--base-url", default=None, help="OpenAI-compatible base URL")
    p_eps.add_argument("--model", default=None, help="Served model ID")
    p_eps.add_argument("--api-key-env", default=None, help="Env var name holding API key")
    p_eps.add_argument("--tokenizer", default=None, help="HF repo ID or local path for `gbench --tokenizer`")
    p_eps.add_argument("--ctx", type=int, default=None, help="Context length")
    p_eps.add_argument("--lora", default=None, help="Local LoRA GGUF path (empty string clears)")
    p_eps.add_argument("--lora-scale", type=float, default=None)
    p_eps.add_argument("--target-harness", default=None)
    p_eps.add_argument("--active", action="store_true", help="Set as the active default endpoint")
    p_eps.add_argument("--json", action="store_true")
    p_eps.set_defaults(func=_cmd_endpoint)

    p_epr = ep_sub.add_parser("rm", help="Remove a saved endpoint by name")
    p_epr.add_argument("name", help="Saved endpoint name")
    p_epr.add_argument("--json", action="store_true")
    p_epr.set_defaults(func=_cmd_endpoint)

    p_arena = sub.add_parser("arena", help="Run Contenders Arena or LoRA Scale Arena under a gbench preset")
    p_arena.add_argument("--preset", default="smoke")
    p_arena.add_argument("--endpoints", nargs="+", default=None, help="Endpoint names for Contenders Arena")
    p_arena.add_argument("--endpoint", default=None, help="Base GGUF endpoint for LoRA Scale Arena")
    p_arena.add_argument("--base-url", default="", help="Ad-hoc OpenAI-compatible base URL (for LoRA Scale Arena)")
    p_arena.add_argument("--model", default="", help="Ad-hoc served model ID (for LoRA Scale Arena)")
    p_arena.add_argument("--api-key-env", default="", help="Env var name holding API key")
    p_arena.add_argument("--tokenizer", default="", help="Override HF repo or local path for `gbench --tokenizer`")
    p_arena.add_argument("--eval-limit", type=int, default=None, help="Override preset --eval-limit")
    p_arena.add_argument("--max-output-tokens", type=int, default=None, help="Override preset --max-output-tokens")
    p_arena.add_argument("--thinking", action="store_true", help="Enable thinking mode on preset steps")
    p_arena.add_argument("--lora", default="", help="LoRA GGUF path for LoRA Scale Arena")
    p_arena.add_argument("--scales", nargs="+", default=["0.0", "0.5", "0.75", "1.0", "1.25"])
    p_arena.add_argument("--dry-run", action="store_true", help="Validate gbench execution plans without running")
    p_arena.add_argument("--results-dir", default=None)
    p_arena.add_argument("--background", action="store_true", help="Launch detached background job and return job_id")
    p_arena.add_argument("--events-jsonl", action="store_true", help="Stream NDJSON progress events to stdout")
    p_arena.add_argument("--on-complete", default="", help="Shell hook command executed on completion")
    p_arena.add_argument("--json", action="store_true")
    p_arena.add_argument("-q", "--quiet", action="store_true")
    p_arena.set_defaults(func=_cmd_arena)

    p_run = sub.add_parser("run", help="Run gbench directly (ad-hoc --base-url/--model, saved --endpoint, or raw flags after --)")
    p_run.add_argument("--endpoint", default=None, help="Saved endpoint name (omit when using --base-url + --model)")
    p_run.add_argument("--base-url", default="", help="Ad-hoc OpenAI-compatible base URL (e.g. http://127.0.0.1:11434/v1)")
    p_run.add_argument("--model", default="", help="Ad-hoc served model ID (e.g. Qwen/Qwen3-32B or lfm3:1.7b-nvfp4)")
    p_run.add_argument("--api-key-env", default="", help="Env var name holding API key (never pass literal keys)")
    p_run.add_argument("--preset", default=None)
    p_run.add_argument("--tier", choices=tuple(runner.TIERS.keys()), default="evals")
    p_run.add_argument("--evals", nargs="+", default=None)
    p_run.add_argument("--eval-limit", type=int, default=None)
    p_run.add_argument("--max-output-tokens", type=int, default=None)
    p_run.add_argument("--thinking", action="store_true")
    p_run.add_argument("--tokenizer", default="", help="HF repo ID or local path (only needed if --model is not org/model)")
    p_run.add_argument("--lora", default="")
    p_run.add_argument("--lora-scale", type=float, default=1.0)
    p_run.add_argument("--dry-run", action="store_true", help="Validate flags & preset plan without creating results/")
    p_run.add_argument("--results-dir", default=None)
    p_run.add_argument("--background", action="store_true", help="Launch detached background job and return job_id")
    p_run.add_argument("--events-jsonl", action="store_true", help="Stream NDJSON progress events to stdout")
    p_run.add_argument("--on-complete", default="", help="Shell hook command executed on completion")
    p_run.add_argument("--json", action="store_true")
    p_run.add_argument("-q", "--quiet", action="store_true")
    p_run.add_argument("gbench_args", nargs=argparse.REMAINDER)
    p_run.set_defaults(func=_cmd_run)

    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "func", None) is not None:
        try:
            return int(args.func(args))
        except (ValueError, RuntimeError, FileNotFoundError, KeyError, sqlite3.Error) as exc:
            return _fail(str(exc), as_json=bool(getattr(args, "json", False)), code=2)
    from .tui import run_tui

    run_tui()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
