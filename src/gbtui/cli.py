"""CLI entrypoint for gbench-tui (`gbt`, `gbtui`, `gbench-tui`).

Launches the curses TUI by default, or executes thin CLI commands backed directly by `gbench`.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import gbench
from gbench.web.cli_contract import hardware_snapshot

from . import (
    __version__,
    agent_skill,
    catalog,
    compare as CMP,
    config,
    db as DB,
    docs_web,
    export,
    gguf_meta,
    harness_lens,
    leaderboard,
    mem_estimate,
    metrics,
    report,
    results as R,
    results_web,
    runner,
    servers,
    sysmem,
)


def _gb_ver() -> str:
    return str(getattr(gbench, "__version__", "unknown"))


def _cmd_discover(args: argparse.Namespace) -> int:
    found = servers.discover_local(timeout=args.timeout)
    if args.add and found:
        s = config.load()
        added = 0
        for f in found:
            models = f["models"] or [""]
            for mid in models:
                slug_src = f"{f['kind']}-{mid}" if mid else f["kind"]
                slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", slug_src.lower()).strip(".-") or "local-server"
                if any(e.name == slug for e in s.endpoints):
                    continue
                pk = servers.canonical_provider_kind(f["kind"])
                ep = config.Endpoint(
                    name=slug,
                    base_url=f["base_url"],
                    model=mid,
                    served_model_id=mid,
                    quant=config.detect_quant(mid),
                    provider=pk,
                    notes=f"auto-discovered {f['provider']}",
                )
                s.endpoints.append(ep)
                s.active = s.active or ep.name
                added += 1
        config.save(s)
        if not args.json:
            print(f"Saved {added} endpoint(s) to config.")
    if args.json:
        print(json.dumps(found, indent=2, ensure_ascii=False))
        return 0
    if not found:
        print("No local servers found (checked Ollama, Docker Model Runner, llama-server, LM Studio, vLLM).")
        return 0
    for f in found:
        models = ", ".join(f["models"]) if f["models"] else "(none listed)"
        print(f"[{f['provider']}] {f['base_url']} ({f['latency_ms']} ms) -> {models}")
    return 0


def _cmd_import_gguf(args: argparse.Namespace) -> int:
    folder = Path(args.folder).expanduser()
    if not folder.is_dir():
        print(f"Not a directory: {folder}", file=sys.stderr)
        return 2
    bases, loras = gguf_meta.scan_folder(folder, recursive=args.recursive)
    print(f"Found {len(bases)} base GGUF(s) and {len(loras)} LoRA GGUF(s) in {folder}")
    if not args.add:
        for g in bases:
            print(f"  BASE  {g.path.name}  ({g.summary})")
        for g in loras:
            print(f"  LORA  {g.path.name}")
        return 0
    s = config.load()
    added = 0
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
        added += 1
    config.save(s)
    print(f"Added {added} GGUF endpoint(s).")
    return 0


def _cmd_suites(args: argparse.Namespace) -> int:
    cat = catalog.load()
    if args.json:
        print(json.dumps(cat, indent=2, ensure_ascii=False))
        return 0
    if args.golden:
        for g in cat["golden"]:
            print(f"{g['id']:34s}  {g.get('category', ''):16s}  {g.get('description', '')}")
        return 0
    for s in cat["suites"]:
        if args.pillar and args.pillar.lower() not in s.get("pillar", "").lower():
            continue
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
        print("Could not locate one or both run directories.", file=sys.stderr)
        return 2
    res = CMP.compare_runs(ra, rb, results_dir=res_dir)
    if args.json:
        print(json.dumps({
            "run_a": ra.id,
            "run_b": rb.id,
            "comparable": res.comparable,
            "scaffold_ids": res.scaffold_ids,
            "divergences": res.divergences,
            "benchmarks": [vars(b) for b in res.benchmarks],
            "matched_samples": res.matched_samples,
            "improvements": len(res.improvements),
            "regressions": len(res.regressions),
        }, indent=2, ensure_ascii=False))
        return 0
    print(f"Run A: {ra.id} ({ra.model_label})")
    print(f"Run B: {rb.id} ({rb.model_label})")
    print(f"Comparable (gbench): {res.comparable} · scaffolds={res.scaffold_ids} · divergences={res.divergences}")
    for b in res.benchmarks:
        print(f"  {b.name:26s}  A={b.a}  B={b.b}  delta={b.delta}")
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
    ep = s.endpoint(args.target)
    if ep is not None and not Path(args.target).expanduser().exists() and "/" not in args.target:
        rep = mem_estimate.estimate_endpoint(
            ep,
            kv_cache_dtype=args.kv_cache_dtype,
            gpu_memory=args.gpu_memory,
        )
        ep.est_mem_gb = rep.total_gib
        config.save(s)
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
            print(f"Harness '{args.harness}' not found.", file=sys.stderr)
            return 2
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
        cmp_d = harness_lens.compare_harnesses(args.harness_a, args.harness_b)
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
        ep = s.endpoint(args.endpoint)
        if not ep:
            print(f"Endpoint '{args.endpoint}' not found in config.", file=sys.stderr)
            return 2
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
    if action == "explore":
        if importlib.util.find_spec("datasette") is None:
            print("Datasette + datasette-charts require `uv sync --extra datasette`.", file=sys.stderr)
            return 2
        res = DB.sync(s.results_path, reference_db=s.reference_db or None)
        meta_p = s.results_path / "datasette_metadata.json"
        meta_p.write_text(json.dumps(DB.datasette_metadata(), indent=2), encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-m", "datasette", "serve", res["db_path"], "--metadata", str(meta_p), "--port", str(args.port)],
            check=False,
        ).returncode
    if action == "lite-url":
        print(DB.datasette_lite_url(args.url, query_name=args.query))
        return 0
    if action == "export-submission":
        runs = R.load_runs(s.results_path)
        res = DB.export_submission(runs, Path(args.out))
        print(f"Exported {res['runs']} redacted run(s) -> {res['out_dir']}")
        return 0
    if action == "init-space":
        sync_res = DB.sync(s.results_path, reference_db=s.reference_db or None)
        _, _, lb_h = leaderboard.write(s)
        res_h = results_web.write(s)
        info = DB.init_hf_space(
            Path(args.out),
            db_file=Path(sync_res["db_path"]),
            leaderboard_html=lb_h,
            results_html=res_h,
            title=args.title,
        )
        print(f"Initialized Hugging Face Space at {info['space_dir']} ({', '.join(info['files'])})")
        return 0
    return 2


def _cmd_arena(args: argparse.Namespace) -> int:
    s = config.load()
    if args.lora:
        ep = s.endpoint(args.endpoint)
        if not ep:
            print("No endpoint configured for LoRA Scale Arena.", file=sys.stderr)
            return 2
        scales = [float(x) for x in args.scales]
        specs = runner.build_lora_scale_arena_specs(ep, args.lora, scales, args.preset, s)
    else:
        if args.endpoints:
            eps = [e for e in s.endpoints if e.name in set(args.endpoints)]
        else:
            eps = list(s.endpoints)
        if not eps:
            print("No endpoints selected for Arena.", file=sys.stderr)
            return 2
        specs = runner.build_arena_specs(eps, args.preset, s, stop_between=True)
    rc = 0
    for sp in specs:
        rc = runner.run_sync(sp, s)
        if rc not in (0, 1):
            break
    return rc


def _cmd_run(args: argparse.Namespace) -> int:
    if args.gbench_args:
        extra = list(args.gbench_args)
        if extra and extra[0] == "--":
            extra = extra[1:]
        return subprocess.run([sys.executable, "-m", "gbench.cli", *extra], check=False).returncode
    s = config.load()
    ep = s.endpoint(args.endpoint)
    if not ep:
        print("No endpoint configured. Run `gbt discover --add` or launch `gbt`.", file=sys.stderr)
        return 2
    if args.lora:
        ep = replace(
            ep,
            lora=args.lora,
            lora_scale=args.lora_scale,
            adapter_name=config.detect_adapter(args.lora),
        )
    if args.preset:
        specs = runner.specs_for_preset(ep, args.preset, s)
        rc = 0
        for sp in specs:
            rc = runner.run_sync(sp, s)
            if rc not in (0, 1):
                break
        return rc
    sp = runner.RunSpec(
        endpoint=ep,
        tier=args.tier,
        evals=args.evals or s.run.evals,
        eval_limit=args.eval_limit if args.eval_limit is not None else s.run.eval_limit,
        max_output_tokens=args.max_output_tokens or s.run.max_output_tokens,
        thinking=args.thinking,
        dry_run=args.dry_run,
    )
    return runner.run_sync(sp, s)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gbt",
        description=f"gbench-tui v{__version__} — faithful TUI & CLI for gbench {_gb_ver()}",
    )
    p.add_argument("--version", action="version", version=f"gbench-tui {__version__} (gbench {_gb_ver()})")
    sub = p.add_subparsers(dest="command")

    p_disc = sub.add_parser("discover", help="Discover Ollama, Docker Model Runner, llama-server, LM Studio & vLLM")
    p_disc.add_argument("--add", action="store_true", help="Save discovered models to config")
    p_disc.add_argument("--timeout", type=float, default=0.8)
    p_disc.add_argument("--json", action="store_true")
    p_disc.set_defaults(func=_cmd_discover)

    p_imp = sub.add_parser("import-gguf", help="Import local GGUF models via binary header scan")
    p_imp.add_argument("folder", help="Folder to scan")
    p_imp.add_argument("--recursive", action="store_true")
    p_imp.add_argument("--add", action="store_true")
    p_imp.set_defaults(func=_cmd_import_gguf)

    p_su = sub.add_parser("suites", help="List gbench eval suites & Golden Set tasks")
    p_su.add_argument("--pillar", default="")
    p_su.add_argument("--golden", action="store_true")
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
    p_cmp.add_argument("--json", action="store_true")
    p_cmp.set_defaults(func=_cmd_compare)

    p_exp = sub.add_parser("export", help="Export gbench evaluation runs as JSONL/Parquet dataset")
    p_exp.add_argument("run_ids", nargs="*", help="Run IDs (empty = all non-archived runs)")
    p_exp.add_argument("--out", "-o", required=True)
    p_exp.add_argument("--schema", choices=export.SCHEMAS, default="gbench")
    p_exp.add_argument("--format", choices=("jsonl", "parquet"), default="jsonl")
    p_exp.add_argument("--filter", choices=export.FILTER_MODES, default="all")
    p_exp.add_argument("--reasoning", choices=export.REASONING_MODES, default="think_tags")
    p_exp.add_argument("--title", default="gbench Evaluation Dataset")
    p_exp.add_argument("--results-dir", default=None)
    p_exp.set_defaults(func=_cmd_export)

    p_rep = sub.add_parser("report", help="Generate Markdown & HTML report")
    p_rep.add_argument("--results-dir", default=None)
    p_rep.add_argument("--title", default="gbench Evaluation Report")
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
    p_sk.add_argument("--target", choices=("agents", "claude", "cursor", "project", "all"), default="agents")
    p_sk.add_argument("--dir", default=None, help="Install into a custom directory")
    p_sk.add_argument("--status", action="store_true", help="Show where the Agent Skill is currently installed")
    p_sk.add_argument("--print", dest="print_md", action="store_true", help="Print SKILL.md to stdout")
    p_sk.set_defaults(func=_cmd_install_skill)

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

    p_db = sub.add_parser("db", help="Manage SQLite gbench_results.db, Datasette + datasette-charts & HF Space")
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

    p_dbe = db_sub.add_parser("explore", help="Launch Datasette + datasette-charts on gbench_results.db")
    p_dbe.add_argument("--port", type=int, default=8001)
    p_dbe.add_argument("--results-dir", default=None)
    p_dbe.set_defaults(func=_cmd_db)

    p_dbl = db_sub.add_parser("lite-url", help="Generate serverless Datasette Lite + datasette-charts URL")
    p_dbl.add_argument("url", help="Public HTTPS URL of a hosted gbench_results.db")
    p_dbl.add_argument("--query", default="leaderboard_summary")
    p_dbl.set_defaults(func=_cmd_db)

    p_dbsub = db_sub.add_parser("export-submission", help="Export redacted JSON bundle for community DB")
    p_dbsub.add_argument("--out", "-o", required=True)
    p_dbsub.add_argument("--results-dir", default=None)
    p_dbsub.set_defaults(func=_cmd_db)

    p_dbsp = db_sub.add_parser("init-space", help="Generate a Hugging Face Docker Space (Datasette + charts + HTML)")
    p_dbsp.add_argument("--out", "-o", required=True)
    p_dbsp.add_argument("--title", default="gbench Results Hub")
    p_dbsp.add_argument("--results-dir", default=None)
    p_dbsp.set_defaults(func=_cmd_db)

    p_arena = sub.add_parser("arena", help="Run Contenders Arena or LoRA Scale Arena under a gbench preset")
    p_arena.add_argument("--preset", default="smoke")
    p_arena.add_argument("--endpoints", nargs="+", default=None, help="Endpoint names for Contenders Arena")
    p_arena.add_argument("--endpoint", default=None, help="Base GGUF endpoint for LoRA Scale Arena")
    p_arena.add_argument("--lora", default="", help="LoRA GGUF path for LoRA Scale Arena")
    p_arena.add_argument("--scales", nargs="+", default=["0.0", "0.5", "0.75", "1.0", "1.25"])
    p_arena.set_defaults(func=_cmd_arena)

    p_run = sub.add_parser("run", help="Run gbench directly (or pass raw gbench flags after --)")
    p_run.add_argument("--endpoint", default=None)
    p_run.add_argument("--preset", default=None)
    p_run.add_argument("--tier", choices=tuple(runner.TIERS.keys()), default="evals")
    p_run.add_argument("--evals", nargs="+", default=None)
    p_run.add_argument("--eval-limit", type=int, default=None)
    p_run.add_argument("--max-output-tokens", type=int, default=None)
    p_run.add_argument("--thinking", action="store_true")
    p_run.add_argument("--lora", default="")
    p_run.add_argument("--lora-scale", type=float, default=1.0)
    p_run.add_argument("--dry-run", action="store_true")
    p_run.add_argument("gbench_args", nargs=argparse.REMAINDER)
    p_run.set_defaults(func=_cmd_run)

    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "func", None) is not None:
        return int(args.func(args))
    from .tui import run_tui

    run_tui()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
