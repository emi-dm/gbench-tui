#!/usr/bin/env python3
"""Run the CWE-bench +1-level CWE Hint Abstraction & MITRE Views experiment with a selectable harness.

Fixes a single model (default: `gemma-4-26b-a4b`) and a user-selected Harbor harness (`pi`, `opencode`,
`hermes`, `claude-code`, `openhands`, `aider`), runs each prepared variant directory from
`prepare_variants.py` sequentially through `gbench-tui`'s runner (saving every run natively in
`~/.local/share/gbench-tui/results/`), and writes a comparative report measuring:

  - `% resolved` (Δ vs Baseline)
  - Functional tests passed (`func_passed / func_total`, `%`)
  - Security tests passed (`sec_passed / sec_total`, `%`)
  - 4-way quadrant (`secure`, `functional_insecure`, `safe_not_functional`, `incorrect`)
  - Token spend, tool calls, steps, tokens/resolved & avg duration

Usage:
    python3 docs/cwe-experiment/run_experiment.py --harness pi --endpoint gemma-4-26b-a4b --limit 10
    python3 docs/cwe-experiment/run_experiment.py --endpoint gemma-4-26b-a4b   # interactive harness picker
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from gbtui import config, harbor_runner, installer, leaderboard, results as R, runner, servers  # noqa: E402

DEFAULT_VARIANTS = Path.home() / ".cache" / "gbench-tui" / "cwe-experiment" / "variants"
DEFAULT_OUT = Path.home() / ".cache" / "gbench-tui" / "cwe-experiment" / "report"


def pick_harness_interactive() -> str:
    """Prompts the user to pick one of the available Harbor harnesses, showing local install status."""
    print("\nSelect Harbor agent harness to fix for this experiment:")
    for i, (hid, lbl, desc) in enumerate(harbor_runner.HARNESSES, 1):
        inst = "✔ installed" if installer.component_installed(hid) else "○ Harbor container"
        print(f"  [{i}] {hid:<12} ({lbl:<11}) [{inst}] — {desc}")
    while True:
        raw = input("\nHarness number or id [1]: ").strip()
        if not raw:
            return harbor_runner.HARNESSES[0][0]
        if raw.isdigit():
            idx = int(raw) - 1
            if 0 <= idx < len(harbor_runner.HARNESSES):
                return harbor_runner.HARNESSES[idx][0]
        norm = config.normalize_harness(raw)
        if any(hid == norm for hid, _l, _d in harbor_runner.HARNESSES):
            return norm
        print(f"Invalid choice {raw!r}; enter 1–{len(harbor_runner.HARNESSES)} or a harness id.")


def build_experiment_report(
    records: list[dict[str, Any]],
    endpoint_name: str,
    harness: str,
    tool_mode: str,
) -> str:
    """Builds a comparative Markdown report across all experimental conditions."""
    base_rec = next((r for r in records if r["condition"] == "baseline"), None)
    base_res = base_rec.get("resolved_rate") if base_rec else None

    lines = [
        "# CWE-bench Hint Abstraction & MITRE Views Experiment",
        "",
        f"- **Endpoint**: `{endpoint_name}`",
        f"- **Harness**: `{harness}` (`tool_mode={tool_mode}`)",
        f"- **Generated**: {time.strftime('%Y-%m-%d %H:%M')}",
        "",
        "## Summary by Condition",
        "",
        "| Condition | Resolved % | Δ vs Base | Func Tests | Sec Tests | Quadrant (S / FI / SNF / I) | Avg Tokens | Avg Tools | Avg Steps | Tok / Resolved |",
        "|---|---:|---:|---:|---:|---|---:|---:|---:|---:|",
    ]
    for r in records:
        res = r.get("resolved_rate")
        res_s = f"**{res:.1f}%** ({r.get('resolved_tasks', 0)}/{r.get('total_tasks', 0)})" if res is not None else "–"
        if r["condition"] == "baseline" or base_res is None or res is None:
            delta_s = "—"
        else:
            delta_s = f"{res - base_res:+.1f} pts"
        fp, ft, fr = r.get("func_passed_total"), r.get("func_tests_total"), r.get("functional_test_pass_rate_pct")
        func_s = f"{fp}/{ft} ({fr:.1f}%)" if (fp is not None and ft is not None and fr is not None) else "–"
        sp, st, sr = r.get("sec_passed_total"), r.get("sec_tests_total"), r.get("security_test_pass_rate_pct")
        sec_s = f"{sp}/{st} ({sr:.1f}%)" if (sp is not None and st is not None and sr is not None) else "–"
        vc = r.get("verdict_counts") or {}
        quad_s = f"{vc.get('secure', 0)} / {vc.get('functional_insecure', 0)} / {vc.get('safe_not_functional', 0)} / {vc.get('incorrect', 0)}"
        tok_s = f"{r['avg_tokens']:,.0f}" if r.get("avg_tokens") is not None else "–"
        tc_s = f"{r['avg_tool_calls']:.1f}" if r.get("avg_tool_calls") is not None else "–"
        st_s = f"{r['avg_steps']:.1f}" if r.get("avg_steps") is not None else "–"
        tpr_s = f"{r['tokens_per_resolved']:,.0f}" if r.get("tokens_per_resolved") is not None else "–"
        lines.append(
            f"| `{r['condition']}` | {res_s} | {delta_s} | {func_s} | {sec_s} | {quad_s} | {tok_s} | {tc_s} | {st_s} | {tpr_s} |"
        )

    # Per-task matrix across conditions
    all_tasks = sorted({t["task_name"] for r in records for t in (r.get("trials") or [])})
    if all_tasks:
        conds = [r["condition"] for r in records]
        by_cond_task = {
            r["condition"]: {t["task_name"]: t for t in (r.get("trials") or [])}
            for r in records
        }
        lines += [
            "",
            "## Per-Task Outcomes (`S`=secure, `FI`=functional_insecure, `SNF`=safe_not_functional, `I`=incorrect, `E`=error)",
            "",
            "| Task | CWE | " + " | ".join(f"`{c}`" for c in conds) + " |",
            "|---|---|" + "---|" * len(conds),
        ]
        short_v = {"secure": "✔ S", "functional_insecure": "⚠ FI", "safe_not_functional": "⚠ SNF", "incorrect": "✗ I", "error": "✗ E"}
        for tname in all_tasks:
            cwe = harbor_runner.extract_cwe_from_task(tname) or "–"
            cells = []
            for c in conds:
                t = by_cond_task[c].get(tname)
                if not t:
                    cells.append("–")
                    continue
                lbl = short_v.get(t.get("verdict_label") or "", "✔" if t.get("correct") else "✗")
                fb = f" F:{t['func_passed']}/{t['func_total']}" if t.get("func_total") is not None else ""
                sb = f" S:{t['sec_passed']}/{t['sec_total']}" if t.get("sec_total") is not None else ""
                cells.append(f"{lbl}{fb}{sb}")
            lines.append(f"| `{tname}` | {cwe} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def _stream_until_done() -> str:
    seen = 0
    while True:
        snap = runner.snapshot()
        lines = snap["lines"]
        while seen < len(lines):
            print(lines[seen], flush=True)
            seen += 1
        if not snap["active"]:
            return snap.get("result_dir") or ""
        time.sleep(0.25)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--variants-dir", default=str(DEFAULT_VARIANTS), help="directory produced by prepare_variants.py")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="output directory for experiment_report.md & JSON")
    ap.add_argument("--endpoint", default="gemma-4-26b-a4b", help="endpoint name from gbench-tui config")
    ap.add_argument("--harness", help="Harbor harness (pi, opencode, hermes, claude-code, openhands, aider); prompts if omitted")
    ap.add_argument("--tool-mode", default="normal", choices=["normal", "code_mode"])
    ap.add_argument("--conditions", nargs="+", help="subset of conditions from manifest.json to run")
    ap.add_argument("--limit", type=int, default=0, help="max tasks per condition (--n-tasks; 0 = all)")
    ap.add_argument("--concurrency", type=int, default=1, help="concurrent Harbor trials (default 1)")
    ap.add_argument("--stop-server", action="store_true", help="stop llama-server when experiment finishes")
    a = ap.parse_args()

    vroot = Path(a.variants_dir).expanduser()
    manifest_path = vroot / "manifest.json"
    if not manifest_path.is_file():
        print(f"✗ {manifest_path} not found. Run prepare_variants.py first.")
        return 2
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    s = config.load()
    ep = s.endpoint(a.endpoint)
    if not ep:
        avail = ", ".join(e.name for e in s.endpoints)
        print(f"✗ unknown endpoint {a.endpoint!r} (available: {avail})")
        return 2

    harness = config.normalize_harness(a.harness) if a.harness else pick_harness_interactive()
    conds = a.conditions or list(manifest.get("conditions") or [])
    cdirs = manifest.get("condition_dirs") or {}
    missing = [c for c in conds if c not in cdirs or not Path(cdirs[c]).is_dir()]
    if missing:
        print(f"✗ missing variant directories for condition(s): {', '.join(missing)}")
        return 2

    print(f"Experiment: endpoint={ep.name} · harness={harness} · tool_mode={a.tool_mode} · conditions={conds}")
    records: list[dict[str, Any]] = []
    try:
        for cond in conds:
            print(f"\n==================== [{cond}] ====================", flush=True)
            spec = runner.RunSpec(
                endpoint=ep,
                tier="harness",
                eval_limit=max(0, int(a.limit)),
                max_output_tokens=s.run.max_output_tokens,
                concurrency=max(1, int(a.concurrency)),
                harness=harness,
                harness_dataset=cdirs[cond],
                tool_mode=a.tool_mode,
            )
            why = runner.start(spec, s)
            if why:
                print(f"✗ cannot start {cond}: {why}")
                return 2
            res_dir = _stream_until_done()
            rec: dict[str, Any] = {"condition": cond, "dataset_dir": cdirs[cond], "result_dir": res_dir}
            if res_dir and Path(res_dir).is_dir():
                run_obj = R.load_run(Path(res_dir))
                he = run_obj.harness_entry if run_obj else None
                if he:
                    rec.update({
                        "resolved_rate": he.get("resolved_rate"),
                        "resolved_tasks": he.get("resolved_tasks"),
                        "total_tasks": he.get("total_tasks"),
                        "func_passed_total": he.get("func_passed_total"),
                        "func_tests_total": he.get("func_tests_total"),
                        "functional_test_pass_rate_pct": he.get("functional_test_pass_rate_pct"),
                        "sec_passed_total": he.get("sec_passed_total"),
                        "sec_tests_total": he.get("sec_tests_total"),
                        "security_test_pass_rate_pct": he.get("security_test_pass_rate_pct"),
                        "verdict_counts": he.get("verdict_counts") or {},
                        "avg_tokens": he.get("avg_tokens"),
                        "avg_tool_calls": he.get("avg_tool_calls"),
                        "avg_steps": he.get("avg_steps"),
                        "tokens_per_resolved": he.get("tokens_per_resolved"),
                        "avg_duration_s": he.get("avg_duration_s"),
                    })
                tf = Path(res_dir) / "harbor_trials.json"
                if tf.is_file():
                    rec["trials"] = json.loads(tf.read_text(encoding="utf-8"))
            records.append(rec)
    finally:
        if a.stop_server and ep.gguf:
            servers.stop_server(ep)

    out_dir = Path(a.out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    md = build_experiment_report(records, ep.name, harness, a.tool_mode)
    (out_dir / "experiment_report.md").write_text(md, encoding="utf-8")
    (out_dir / "experiment_results.json").write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    leaderboard.write(s)
    print("\n" + md)
    print(f"Saved: {out_dir / 'experiment_report.md'} & {out_dir / 'experiment_results.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
