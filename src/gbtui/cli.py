"""CLI entrypoint for gbench-tui (`gbt`, `gbtui`, `gbench-tui`).

Launches the Textual TUI by default, or provides thin CLI subcommands that delegate directly
to `gbench`, local endpoint discovery (Ollama / Docker Model Runner / llama-server), and
faithful dataset export.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .config import load_config, save_config
from .discovery import discover_local
from .export import FILTER_MODES, FORMATS, REASONING_MODES, SCHEMAS, export_dataset
from .gbench_bridge import (
    ResultsStore,
    gbench_version,
    get_catalog,
    get_hardware,
)


def _cmd_discover(args: argparse.Namespace) -> int:
    found = discover_local(include_secondary=not args.primary_only, timeout=args.timeout)
    if args.add and found:
        cfg = load_config()
        added = 0
        for ep in found:
            for prof in ep.to_profiles():
                cfg.upsert_endpoint(prof)
                added += 1
        save_config(cfg)
        if not args.json:
            print(f"Saved {added} endpoint profile(s) to config.")
    if args.json:
        print(json.dumps([ep.to_dict() for ep in found], indent=2, ensure_ascii=False))
        return 0
    if not found:
        print("No local endpoints found (checked Ollama, Docker Model Runner, llama-server).")
        return 0
    for ep in found:
        models = ", ".join(ep.models) if ep.models else "(none listed)"
        print(f"[{ep.provider}] {ep.base_url} ({ep.latency_ms} ms) -> {models}")
    return 0


def _cmd_catalog(args: argparse.Namespace) -> int:
    cat = get_catalog()
    if args.json:
        print(json.dumps(cat, indent=2, ensure_ascii=False))
        return 0
    if args.golden:
        for task in cat.get("golden_tasks") or []:
            print(f"{task['id']:34s}  {task['category']:16s}  {task['title']}")
        return 0
    for suite in cat.get("suites") or []:
        if args.pillar and args.pillar.lower() not in str(suite.get("pillar", "")).lower():
            continue
        flags = [
            f
            for f, on in (
                ("named-only", suite.get("named_only")),
                ("tools", suite.get("tool_calling")),
                ("sandboxed", suite.get("sandboxed")),
            )
            if on
        ]
        suffix = f"  [{', '.join(flags)}]" if flags else ""
        print(f"{suite['name']:28s}  {suite.get('pillar', ''):26s}{suffix}")
    return 0


def _cmd_runs(args: argparse.Namespace) -> int:
    cfg = load_config()
    res_dir = Path(args.results_dir).expanduser().resolve() if args.results_dir else cfg.resolved_results_dir
    store = ResultsStore(res_dir)
    runs = store.list_runs()
    if args.json:
        print(json.dumps(runs, indent=2, ensure_ascii=False, default=str))
        return 0
    if not runs:
        print(f"No gbench runs found in {res_dir}")
        return 0
    for run in runs:
        models = ", ".join(str(m) for m in (run.get("models") or [])) or "-"
        print(
            f"{run['run_id']:36s}  {run.get('benchmark_mode') or '-'!s:12s}  "
            f"{str(run.get('gbench_commit') or '-')[:8]:8s}  {models}"
        )
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    cfg = load_config()
    res_dir = Path(args.results_dir).expanduser().resolve() if args.results_dir else cfg.resolved_results_dir
    store = ResultsStore(res_dir)
    cmp_data = store.compare_runs(args.run_ids)
    if args.json:
        print(json.dumps(cmp_data, indent=2, ensure_ascii=False, default=str))
        return 0
    print(f"Comparable : {cmp_data.get('comparable')}")
    print(f"Scaffolds  : {', '.join(cmp_data.get('scaffold_ids') or []) or '-'}")
    print(f"Divergences: {', '.join(cmp_data.get('divergences') or []) or 'none'}")
    for d in cmp_data.get("runs") or []:
        print(f"\nRun: {d['run_id']}")
        for m in store.extract_metrics(d):
            print(f"  {m.kind:11s} {m.name:24s} {m.value}{m.unit}  (n={m.n}, status={m.status})")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    cfg = load_config()
    res_dir = Path(args.results_dir).expanduser().resolve() if args.results_dir else cfg.resolved_results_dir
    summary = export_dataset(
        res_dir,
        args.run_ids,
        args.out,
        schema=args.schema,
        fmt=args.format,
        split_filter=args.filter,
        reasoning_mode=args.reasoning,
        title=args.title,
    )
    print(
        f"Exported {summary.n_samples} sample(s) and {summary.n_scores} score(s) "
        f"from {summary.n_runs} run(s) -> {summary.output_dir}"
    )
    return 0


def _cmd_hardware(args: argparse.Namespace) -> int:
    hw = get_hardware()
    if args.json:
        print(json.dumps(hw, indent=2, ensure_ascii=False, default=str))
        return 0
    print(f"gbench     : {gbench_version()}")
    print(f"Host       : {hw.get('hostname')} ({hw.get('username')})")
    print(f"GPUs       : {len(hw.get('gpu_inventory') or [])} ({hw.get('gpu_model') or 'none'})")
    print(f"Recommended: {hw.get('recommended')}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    extra = list(args.gbench_args)
    if extra and extra[0] == "--":
        extra = extra[1:]
    proc = subprocess.run([sys.executable, "-m", "gbench.cli", *extra], check=False)
    return proc.returncode


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gbt",
        description=f"gbench-tui v{__version__} — faithful Textual TUI & CLI for gbench {gbench_version()}",
    )
    p.add_argument("--version", action="version", version=f"gbench-tui {__version__} (gbench {gbench_version()})")
    p.add_argument("--results-dir", default=None, help="Override gbench results directory")

    sub = p.add_subparsers(dest="command")

    p_disc = sub.add_parser("discover", help="Auto-discover Ollama, Docker Model Runner, and llama-server endpoints")
    p_disc.add_argument("--add", action="store_true", help="Save discovered endpoints to config")
    p_disc.add_argument("--primary-only", action="store_true", help="Only probe Ollama, Docker Model Runner, llama-server")
    p_disc.add_argument("--timeout", type=float, default=1.0, help="Probe timeout in seconds")
    p_disc.add_argument("--json", action="store_true", help="Output JSON")
    p_disc.set_defaults(func=_cmd_discover)

    p_cat = sub.add_parser("catalog", help="Show gbench's native eval suites and Golden Set tasks")
    p_cat.add_argument("--pillar", default="", help="Filter suites by pillar substring")
    p_cat.add_argument("--golden", action="store_true", help="List Golden Set tasks instead of eval suites")
    p_cat.add_argument("--json", action="store_true", help="Output JSON")
    p_cat.set_defaults(func=_cmd_catalog)

    p_runs = sub.add_parser("runs", help="List gbench runs in the results directory")
    p_runs.add_argument("--results-dir", default=None, help="Override gbench results directory")
    p_runs.add_argument("--json", action="store_true", help="Output JSON")
    p_runs.set_defaults(func=_cmd_runs)

    p_cmp = sub.add_parser("compare", help="Compare gbench runs using gbench's compare_runs")
    p_cmp.add_argument("run_ids", nargs="+", help="Two or more run IDs")
    p_cmp.add_argument("--results-dir", default=None, help="Override gbench results directory")
    p_cmp.add_argument("--json", action="store_true", help="Output JSON")
    p_cmp.set_defaults(func=_cmd_compare)

    p_exp = sub.add_parser("export", help="Export gbench evaluation runs as a dataset (JSONL/Parquet)")
    p_exp.add_argument("run_ids", nargs="+", help="Run IDs to export")
    p_exp.add_argument("--out", "-o", required=True, help="Output dataset directory")
    p_exp.add_argument("--schema", choices=SCHEMAS, default="gbench", help="Dataset schema")
    p_exp.add_argument("--format", choices=FORMATS, default="jsonl", help="Output file format")
    p_exp.add_argument("--filter", choices=FILTER_MODES, default="all", help="Filter samples by gbench verdict")
    p_exp.add_argument("--reasoning", choices=REASONING_MODES, default="think_tags", help="Reasoning format")
    p_exp.add_argument("--title", default="gbench Evaluation Dataset", help="Dataset card title")
    p_exp.add_argument("--results-dir", default=None, help="Override gbench results directory")
    p_exp.set_defaults(func=_cmd_export)

    p_hw = sub.add_parser("hardware", help="Show gbench hardware & calibration snapshot")
    p_hw.add_argument("--json", action="store_true", help="Output JSON")
    p_hw.set_defaults(func=_cmd_hardware)

    p_run = sub.add_parser("run", help="Run gbench directly (pass gbench flags after --)")
    p_run.add_argument("gbench_args", nargs=argparse.REMAINDER, help="Arguments forwarded verbatim to gbench")
    p_run.set_defaults(func=_cmd_run)

    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "func", None) is not None:
        return int(args.func(args))
    from .app import run_tui

    run_tui(results_dir=args.results_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
