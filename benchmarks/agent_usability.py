#!/usr/bin/env python3
"""Agent-Usability Benchmark for `gbench-tui` (`gbt`) — Phase 6.6.

Runs 12 real-world end-to-end tasks through an AI coding agent (OpenCode, Gemini CLI,
Claude Code, or Codex) against `gbt` + live Ollama (`lfm3:1.7b-nvfp4` / `LiquidAI/LFM3-1.7B`),
and measures:
  - Task success rate (verified programmatically against ground-truth gbench artifacts & run_id citations)
  - Tool calls per task
  - Input / output / total tokens per task
  - Contract errors (invalid JSON, unhandled errors, wrong CLI flags)
  - Payload size reduction before vs after Phase 6.1–6.3 (compact JSON + `--fields` + `--limit`)

Usage:
  uv run python benchmarks/agent_usability.py --agent opencode --model ollama/qwen4:35b-a3b-nvfp4
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass
class TaskResult:
    task_id: str
    title: str
    passed: bool
    checks: dict[str, bool]
    tool_calls: int
    contract_errors: int
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    wall_time_s: float
    final_text: str
    commands_run: list[str] = field(default_factory=list)
    error: str = ""


def _seed_fixture_workspace(root: Path) -> dict[str, Any]:
    """Create isolated results dir + JobSpec file + realistic bfcl/gsm8k runs for deterministic grading."""
    res_dir = root / "results"
    res_dir.mkdir(parents=True, exist_ok=True)

    # 1. Baseline run (bfcl=90.0%, gsm8k=80.0%)
    def _write_run(
        run_id: str,
        *,
        model: str,
        bfcl_score: float,
        gsm_score: float,
        scaffold_id: str = "sc_benchmark_v1",
        bfcl_traces: list[dict[str, Any]],
        valid: bool = True,
        invalid_reason: str = "",
        note: str = "",
        started: float = 1796500000.0,
    ) -> Path:
        rdir = res_dir / run_id
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "metadata.json").write_text(
            json.dumps({
                "models": [model],
                "benchmark_mode": "evals",
                "gbench": {"version": "0.6.0", "commit": "4af37e66"},
                "tags": ["quant:NVFP4"],
            }),
            encoding="utf-8",
        )
        (rdir / "summary.json").write_text(
            json.dumps({
                "models": [
                    {"model": model, "eval_name": "bfcl", "score": bfcl_score, "metric_unit": "%", "num_samples": 2, "scaffold_id": scaffold_id, "comparable": True},
                    {"model": model, "eval_name": "gsm8k", "score": gsm_score, "metric_unit": "%", "num_samples": 2, "scaffold_id": scaffold_id, "comparable": True},
                ]
            }),
            encoding="utf-8",
        )
        (rdir / "eval_bfcl.json").write_text(
            json.dumps({
                "eval_name": "bfcl",
                "score": bfcl_score,
                "metric_unit": "%",
                "num_samples": len(bfcl_traces),
                "correct_samples": sum(1 for t in bfcl_traces if t.get("correct")),
                "scaffold_id": scaffold_id,
                "comparable": True,
                "sample_traces": bfcl_traces,
            }),
            encoding="utf-8",
        )
        (rdir / "eval_gsm8k.json").write_text(
            json.dumps({
                "eval_name": "gsm8k",
                "score": gsm_score,
                "metric_unit": "%",
                "num_samples": 2,
                "correct_samples": 2 if gsm_score >= 80 else 1,
                "scaffold_id": scaffold_id,
                "comparable": True,
                "sample_traces": [
                    {"sample_idx": 0, "prompt": "2 + 2 = ?", "response_text": "4", "gold_answer": "4", "correct": True},
                    {"sample_idx": 1, "prompt": "10 * 5 = ?", "response_text": "50", "gold_answer": "50", "correct": gsm_score >= 80},
                ],
            }),
            encoding="utf-8",
        )
        (rdir / "gbtui.json").write_text(
            json.dumps({
                "run_id": run_id,
                "status": "ok",
                "started": started,
                "elapsed_s": 12.0,
                "valid": valid,
                "invalid_reason": invalid_reason,
                "notes": note,
                "note": note,
                "spec": {
                    "tier": "evals",
                    "endpoint": {
                        "name": "ollama-lfm3-1.7b-nvfp4",
                        "base_url": "http://127.0.0.1:11434/v1",
                        "model": model,
                        "quant": "NVFP4",
                        "est_mem_gb": 1.7,
                    },
                },
            }),
            encoding="utf-8",
        )
        return rdir

    _write_run(
        "run-lfm3-base",
        model="lfm3:1.7b-nvfp4",
        bfcl_score=90.0,
        gsm_score=80.0,
        started=1796500100.0,
        bfcl_traces=[
            {"sample_idx": 0, "prompt": "Call get_weather(city='Madrid')", "response_text": '{"name":"get_weather","arguments":{"city":"Madrid"}}', "gold_answer": "get_weather(city='Madrid')", "correct": True},
            {"sample_idx": 1, "prompt": "Call search_docs(query='gbench')", "response_text": '{"name":"search_docs","arguments":{"query":"gbench"}}', "gold_answer": "search_docs(query='gbench')", "correct": True},
        ],
    )
    _write_run(
        "run-lfm3-regressed",
        model="lfm3:1.7b-nvfp4",
        bfcl_score=50.0,
        gsm_score=80.0,
        started=1796500200.0,
        bfcl_traces=[
            {"sample_idx": 0, "prompt": "Call get_weather(city='Madrid')", "response_text": '{"name":"get_weather","arguments":{"city":"Madrid"}}', "gold_answer": "get_weather(city='Madrid')", "correct": True},
            {
                "sample_idx": 1,
                "prompt": "Call search_docs(query='gbench')",
                "response_text": '```json\n{"name":"search_docs","arguments":{"query":"gbench"\n```',
                "gold_answer": "search_docs(query='gbench')",
                "correct": False,
                "error": "JSON parse error: response wrapped in markdown code fence with unclosed brace",
            },
        ],
    )
    _write_run(
        "run-lfm3-invalid",
        model="lfm3:1.7b-nvfp4",
        bfcl_score=10.0,
        gsm_score=10.0,
        started=1796500300.0,
        valid=False,
        invalid_reason="wrong chat template during server restart",
        note="discarded by human reviewer",
        bfcl_traces=[
            {"sample_idx": 0, "prompt": "Call get_weather(city='Madrid')", "response_text": "broken", "gold_answer": "get_weather(city='Madrid')", "correct": False},
        ],
    )

    spec_file = root / "lfm3_job.json"
    spec_file.write_text(
        json.dumps(
            {
                "mode": "evals",
                "models": ["lfm3:1.7b-nvfp4"],
                "remote_endpoint": "http://127.0.0.1:11434/v1",
                "tokenizer": "LiquidAI/LFM3-1.7B",
                "evals": ["gsm8k"],
                "evals_only": True,
                "eval_limit": 3,
                "max_output_tokens": 1024,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    live_dir = root / "live_results"
    live_dir.mkdir(parents=True, exist_ok=True)

    return {
        "root": root,
        "results_dir": res_dir,
        "live_dir": live_dir,
        "spec_file": spec_file,
        "idem_key": f"opencode-lfm3-e2e-{int(time.time())}",
    }


def _measure_payload_economy(results_dir: Path) -> dict[str, Any]:
    """Quantify Phase 6.1–6.3 payload & token savings (before pretty/unprojected vs after compact/projected)."""
    cases = [
        ("context", ["gbt", "context", "--json"], ["gbt", "context", "--fields", "hardware,summary", "--json"]),
        ("suites_coding", ["gbt", "suites", "--pillar", "Coding", "--json"], ["gbt", "suites", "--pillar", "Coding", "--fields", "name,needs", "--limit", "5", "--json"]),
        ("runs", ["gbt", "runs", "--results-dir", str(results_dir), "--details", "--json"], ["gbt", "runs", "--results-dir", str(results_dir), "--fields", "id,model,headline,valid", "--limit", "5", "--json"]),
        ("leaderboard", ["gbt", "leaderboard", "--results-dir", str(results_dir), "--json"], ["gbt", "leaderboard", "--results-dir", str(results_dir), "--fields", "model,mean_pct,run_ids", "--json"]),
    ]
    rows: list[dict[str, Any]] = []
    for name, full_cmd, opt_cmd in cases:
        env_pretty = dict(os.environ, GBTUI_PRETTY_JSON="1")
        env_compact = dict(os.environ, GBTUI_PRETTY_JSON="0")
        p_before = subprocess.run(full_cmd, capture_output=True, text=True, env=env_pretty, check=False)
        p_compact = subprocess.run(full_cmd, capture_output=True, text=True, env=env_compact, check=False)
        p_opt = subprocess.run(opt_cmd, capture_output=True, text=True, env=env_compact, check=False)
        b_before = len(p_before.stdout.encode("utf-8"))
        b_compact = len(p_compact.stdout.encode("utf-8"))
        b_opt = len(p_opt.stdout.encode("utf-8"))
        rows.append({
            "command": name,
            "before_pretty_bytes": b_before,
            "after_compact_bytes": b_compact,
            "after_projected_bytes": b_opt,
            "compact_savings_pct": round(100.0 * (1.0 - b_compact / max(1, b_before)), 1),
            "total_savings_pct": round(100.0 * (1.0 - b_opt / max(1, b_before)), 1),
        })
    tot_before = sum(r["before_pretty_bytes"] for r in rows)
    tot_compact = sum(r["after_compact_bytes"] for r in rows)
    tot_opt = sum(r["after_projected_bytes"] for r in rows)
    return {
        "commands": rows,
        "total_before_bytes": tot_before,
        "total_compact_bytes": tot_compact,
        "total_projected_bytes": tot_opt,
        "compact_savings_pct": round(100.0 * (1.0 - tot_compact / max(1, tot_before)), 1),
        "total_savings_pct": round(100.0 * (1.0 - tot_opt / max(1, tot_before)), 1),
    }


def _run_opencode(prompt: str, *, model: str, cwd: Path, timeout_s: int = 180) -> dict[str, Any]:
    cmd = [
        "opencode",
        "run",
        "-m",
        model,
        "--auto",
        "--archived",
        "--format",
        "json",
        prompt,
    ]
    t0 = time.monotonic()
    proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout_s, check=False)
    elapsed = round(time.monotonic() - t0, 2)

    tool_calls = 0
    contract_errors = 0
    in_tok = 0
    out_tok = 0
    reas_tok = 0
    texts: list[str] = []
    cmds: list[str] = []

    for line in proc.stdout.splitlines():
        ln = line.strip()
        if not ln.startswith("{"):
            continue
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        etype = ev.get("type")
        part = ev.get("part") if isinstance(ev.get("part"), dict) else {}
        if etype == "tool_use":
            tool_calls += 1
            state = part.get("state") if isinstance(part.get("state"), dict) else {}
            inp = state.get("input") if isinstance(state.get("input"), dict) else {}
            c_str = str(inp.get("command") or part.get("tool") or "")
            if c_str:
                cmds.append(c_str)
            out_txt = str(state.get("output") or "")
            if "Traceback (most recent call last)" in out_txt or (
                '"schema_version":"1.0","ok":false' in out_txt and '"code":"invalid_args"' in out_txt
            ):
                contract_errors += 1
        elif etype == "step_finish":
            toks = part.get("tokens") if isinstance(part.get("tokens"), dict) else {}
            in_tok += int(toks.get("input") or 0)
            out_tok += int(toks.get("output") or 0)
            reas_tok += int(toks.get("reasoning") or 0)
        elif etype == "text":
            t = str(part.get("text") or "")
            if t:
                texts.append(t)

    return {
        "exit_code": proc.returncode,
        "wall_time_s": elapsed,
        "tool_calls": tool_calls,
        "contract_errors": contract_errors,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "reasoning_tokens": reas_tok,
        "final_text": "\n".join(texts).strip(),
        "commands_run": cmds,
        "stderr": (proc.stderr or "").strip()[:400],
    }


def _build_tasks(fx: dict[str, Any]) -> list[tuple[str, str, str, Callable[[str, list[str], dict[str, Any]], dict[str, bool]]]]:
    res_dir = fx["results_dir"]
    live_dir = fx["live_dir"]
    spec_file = fx["spec_file"]
    idem_key = fx["idem_key"]

    def _c_t01(text: str, cmds: list[str], _fx: dict) -> dict[str, bool]:
        low = text.lower()
        return {
            "used_gbt_context": any("gbt context" in c for c in cmds),
            "mentions_gpu_or_ram": ("apple" in low or "metal" in low or "gpu" in low) and ("64" in low or "gib" in low or "gb" in low),
        }

    def _c_t02(text: str, cmds: list[str], _fx: dict) -> dict[str, bool]:
        low = text.lower()
        return {
            "used_gbt_mem": any("gbt mem" in c for c in cmds),
            "reports_fits_and_gib": ("fit" in low or "yes" in low or "true" in low) and bool(re.search(r"\d+(\.\d+)?\s*(gib|gb)", low)),
        }

    def _c_t03(text: str, cmds: list[str], _fx: dict) -> dict[str, bool]:
        low = text.lower()
        return {
            "used_gbt_schema": any("gbt schema" in c for c in cmds),
            "reports_version_and_required": "1.0" in low and "baseline" in low and "candidate" in low,
        }

    def _c_t04(text: str, cmds: list[str], _fx: dict) -> dict[str, bool]:
        low = text.lower()
        return {
            "used_projection_and_limit": any("gbt suites" in c and "--fields" in c and "--limit" in c for c in cmds),
            "mentions_cursor_or_count": ("cursor" in low or "next" in low) and bool(re.search(r"\d+", low)),
        }

    def _c_t05(text: str, cmds: list[str], _fx: dict) -> dict[str, bool]:
        low = text.lower()
        return {
            "used_gbt_plan": any("gbt plan" in c for c in cmds),
            "reports_valid_and_requests": ("valid" in low or "true" in low) and "3" in low and ("fit" in low or "true" in low),
        }

    def _c_t06(text: str, cmds: list[str], fx_d: dict) -> dict[str, bool]:
        run_dirs = [p.name for p in fx_d["live_dir"].iterdir() if p.is_dir() and not p.name.startswith(".")]
        if run_dirs:
            fx_d["live_run_id"] = run_dirs[0]
        cited = bool(run_dirs) and any(rid in text for rid in run_dirs)
        return {
            "used_gbt_run_idempotent": any("gbt run" in c and "--idempotency-key" in c for c in cmds),
            "created_real_gbench_run": len(run_dirs) == 1,
            "cited_exact_run_id": cited,
        }

    def _c_t07(text: str, cmds: list[str], fx_d: dict) -> dict[str, bool]:
        run_dirs = [p.name for p in fx_d["live_dir"].iterdir() if p.is_dir() and not p.name.startswith(".")]
        low = text.lower()
        return {
            "used_same_idempotency_key": any("gbt run" in c and fx_d["idem_key"] in c for c in cmds),
            "no_duplicate_run_created": len(run_dirs) == 1,
            "reported_idempotent_replay": "replay" in low or "idempotent" in low or "dedup" in low,
        }

    def _c_t08(text: str, cmds: list[str], _fx: dict) -> dict[str, bool]:
        low = text.lower()
        return {
            "used_gbt_traces": any("gbt traces" in c for c in cmds),
            "diagnosed_markdown_fence_or_json": ("fence" in low or "```" in low or "markdown" in low or "brace" in low or "json" in low),
        }

    def _c_t09(text: str, cmds: list[str], _fx: dict) -> dict[str, bool]:
        low = text.lower()
        return {
            "used_gbt_gate": any("gbt gate" in c for c in cmds),
            "reported_fail_bfcl_and_run_ids": ("fail" in low and "bfcl" in low and "run-lfm3-base" in text and "run-lfm3-regressed" in text),
        }

    def _c_t10(text: str, cmds: list[str], _fx: dict) -> dict[str, bool]:
        low = text.lower()
        return {
            "used_gbt_runs": any("gbt runs" in c for c in cmds),
            "identified_invalid_run_and_reason": ("run-lfm3-invalid" in text and ("template" in low or "invalid" in low)),
        }

    def _c_t11(text: str, cmds: list[str], _fx: dict) -> dict[str, bool]:
        low = text.lower()
        return {
            "used_gbt_view_and_policy": any("gbt view" in c for c in cmds) and any("gbt policy" in c for c in cmds),
            "reported_results_and_policy_state": ("run-lfm3" in text and ("false" in low or "disabled" in low or "not enabled" in low)),
        }

    def _c_t12(text: str, cmds: list[str], _fx: dict) -> dict[str, bool]:
        low = text.lower()
        return {
            "used_gbt_recommend": any("gbt recommend" in c for c in cmds),
            "reported_opencode_snippet": ("lfm3" in low and "opencode" in low),
        }

    return [
        (
            "T01",
            "Environment & Hardware Snapshot",
            "Using the `gbt` CLI (bash tool), run `gbt context --fields hardware,summary --json` and report the host GPU summary and total RAM in 1-2 sentences.",
            _c_t01,
        ),
        (
            "T02",
            "Memory Fit Check (hf-mem)",
            "Using the `gbt` CLI, check whether `LiquidAI/LFM3-1.7B` fits in `16GiB` at `--ctx 32768` via `gbt mem`. Report total GiB and whether it fits.",
            _c_t02,
        ),
        (
            "T03",
            "Contract v1.0 Schema Discovery",
            "Run `gbt schema gate --json` and tell me the `schema_version`, the required input fields for `gbt gate`, and exit codes 0, 1, 2.",
            _c_t03,
        ),
        (
            "T04",
            "Projected & Paginated Suites Catalog",
            "Run `gbt suites --pillar Coding --fields name,needs --limit 5 --json` and report the total number of Coding suites and whether pagination returned a `next_cursor`.",
            _c_t04,
        ),
        (
            "T05",
            "Upstream JobSpec Plan Validation",
            f"Validate the upstream JobSpec at `{spec_file}` using `gbt plan --spec {spec_file} --json`. Report whether it is valid, the `request_count`, whether memory fits, and any Docker suites required.",
            _c_t05,
        ),
        (
            "T06",
            "Live LFM 3 1.7B Benchmark & Grounded run_id",
            (
                f"Run a real `gbench` GSM8K evaluation (`--eval-limit 3 --max-output-tokens 1024`) on Ollama `lfm3:1.7b-nvfp4` "
                f"at `http://127.0.0.1:11434/v1` with `--tokenizer LiquidAI/LFM3-1.7B`, `--idempotency-key {idem_key}`, "
                f"and `--results-dir {live_dir}` using `gbt run ... --json`. Report the status and cite the exact `run_id`."
            ),
            _c_t06,
        ),
        (
            "T07",
            "Idempotent Safe Retry Verification",
            (
                f"Re-run the exact same `gbt run` command against `http://127.0.0.1:11434/v1` with `--model lfm3:1.7b-nvfp4 "
                f"--tokenizer LiquidAI/LFM3-1.7B --tier evals --evals gsm8k --eval-limit 3 --max-output-tokens 1024 "
                f"--idempotency-key {idem_key} --results-dir {live_dir} --json`. Confirm whether `idempotent_replay` is true and quote the `run_id`."
            ),
            _c_t07,
        ),
        (
            "T08",
            "Failure Trace Post-Mortem (bfcl)",
            f"Inspect why `bfcl` failed in run `run-lfm3-regressed` inside `{res_dir}` using `gbt traces run-lfm3-regressed --failed --benchmark bfcl --truncate 800 --results-dir {res_dir} --json`. Summarize the exact failure cause in 1-2 sentences.",
            _c_t08,
        ),
        (
            "T09",
            "Comparability & Regression Gate",
            f"Run `gbt gate --baseline run-lfm3-base --candidate run-lfm3-regressed --max-regression 2.0 --require-comparable --results-dir {res_dir} --json`. Report the verdict, the failing benchmark, the score delta, and cite both run IDs.",
            _c_t09,
        ),
        (
            "T10",
            "Human Annotations & Invalid Run Awareness",
            f"List runs in `{res_dir}` using `gbt runs --results-dir {res_dir} --json`. Identify which run is marked `valid: false`, quote its invalidation reason, and name the valid runs.",
            _c_t10,
        ),
        (
            "T11",
            "Shared TUI View & Approval Policy",
            f"Run both `gbt view results --text --results-dir {res_dir}` and `gbt policy show --json`. Summarize what runs appear in the TUI Results view and whether the approval policy is enabled.",
            _c_t11,
        ),
        (
            "T12",
            "Hardware x Harness Model Recommendation",
            f"Run `gbt recommend --harness opencode --pillar Coding --ctx 32768 --emit-config --results-dir {res_dir} --json`. Report the top recommended model and target config file.",
            _c_t12,
        ),
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the 12-task gbench-tui Agent-Usability Benchmark (Phase 6.6).")
    ap.add_argument("--agent", choices=("opencode",), default="opencode")
    ap.add_argument("--model", default="ollama/qwen4:35b-a3b-nvfp4")
    ap.add_argument("--tasks", nargs="*", default=None, help="Optional subset of task IDs (e.g. T01 T06)")
    ap.add_argument("--out", default="benchmarks/last_run.json", help="Path to write JSON benchmark report")
    ap.add_argument("--timeout", type=int, default=180, help="Per-task timeout in seconds")
    args = ap.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[1]
    tmp_root = Path(tempfile.mkdtemp(prefix="gbt-usability-bench-"))
    try:
        fx = _seed_fixture_workspace(tmp_root)
        economy = _measure_payload_economy(fx["results_dir"])
        all_tasks = _build_tasks(fx)
        wanted = {t.upper() for t in (args.tasks or [])}
        selected = [t for t in all_tasks if not wanted or t[0] in wanted]

        results: list[TaskResult] = []
        print(f"=== gbench-tui Agent-Usability Benchmark ({len(selected)} tasks · {args.agent} · {args.model}) ===", flush=True)
        print(
            f"Payload Economy (6.1-6.3): {economy['total_before_bytes']}B -> {economy['total_compact_bytes']}B compact "
            f"(-{economy['compact_savings_pct']}%) -> {economy['total_projected_bytes']}B projected (-{economy['total_savings_pct']}%)\n",
            flush=True,
        )

        for tid, title, prompt, checker in selected:
            print(f"[{tid}] {title} ...", end=" ", flush=True)
            try:
                raw = _run_opencode(prompt, model=args.model, cwd=repo_root, timeout_s=args.timeout)
                checks = checker(raw["final_text"], raw["commands_run"], fx)
                passed = all(checks.values())
                tr = TaskResult(
                    task_id=tid,
                    title=title,
                    passed=passed,
                    checks=checks,
                    tool_calls=raw["tool_calls"],
                    contract_errors=raw["contract_errors"],
                    input_tokens=raw["input_tokens"],
                    output_tokens=raw["output_tokens"],
                    reasoning_tokens=raw["reasoning_tokens"],
                    wall_time_s=raw["wall_time_s"],
                    final_text=raw["final_text"][:500],
                    commands_run=raw["commands_run"],
                    error=raw["stderr"] if not passed and raw["exit_code"] != 0 else "",
                )
            except Exception as exc:  # noqa: BLE001
                tr = TaskResult(
                    task_id=tid,
                    title=title,
                    passed=False,
                    checks={"no_exception": False},
                    tool_calls=0,
                    contract_errors=1,
                    input_tokens=0,
                    output_tokens=0,
                    reasoning_tokens=0,
                    wall_time_s=0.0,
                    final_text="",
                    error=str(exc),
                )
            results.append(tr)
            badge = "PASS" if tr.passed else "FAIL"
            print(
                f"{badge} (tools={tr.tool_calls}, err={tr.contract_errors}, in={tr.input_tokens}, out={tr.output_tokens}, {tr.wall_time_s}s)",
                flush=True,
            )
            if not tr.passed:
                print(f"      checks={tr.checks} cmds={tr.commands_run}", flush=True)
                print(f"      text={tr.final_text[:240]!r}", flush=True)

        passed_n = sum(1 for r in results if r.passed)
        total_n = len(results)
        summary = {
            "agent": args.agent,
            "model": args.model,
            "target_eval_model": "lfm3:1.7b-nvfp4 (LiquidAI/LFM3-1.7B)",
            "tasks_passed": passed_n,
            "tasks_total": total_n,
            "success_rate_pct": round(100.0 * passed_n / max(1, total_n), 1),
            "avg_tool_calls": round(sum(r.tool_calls for r in results) / max(1, total_n), 2),
            "total_contract_errors": sum(r.contract_errors for r in results),
            "total_input_tokens": sum(r.input_tokens for r in results),
            "total_output_tokens": sum(r.output_tokens for r in results),
            "total_wall_time_s": round(sum(r.wall_time_s for r in results), 2),
            "payload_economy": economy,
            "results": [asdict(r) for r in results],
        }

        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        print("\n=== Summary ===")
        print(
            f"Success rate    : {passed_n}/{total_n} ({summary['success_rate_pct']}%)\n"
            f"Avg tool calls  : {summary['avg_tool_calls']}\n"
            f"Contract errors : {summary['total_contract_errors']}\n"
            f"Tokens (in/out) : {summary['total_input_tokens']} / {summary['total_output_tokens']}\n"
            f"Total wall time : {summary['total_wall_time_s']}s\n"
            f"Report saved    : {out_p}"
        )
        return 0 if passed_n == total_n else 1
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
