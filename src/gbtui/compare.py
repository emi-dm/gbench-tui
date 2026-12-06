"""Faithful comparison between two gbench runs: gbench's `compare_runs` + sample-by-sample A vs B diff."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import results as R


@dataclass
class BenchDiff:
    name: str
    kind: str
    unit: str
    a: float | None
    b: float | None
    delta: float | None
    n_a: int = 0
    n_b: int = 0


@dataclass
class Comparison:
    run_a: R.Run
    run_b: R.Run
    comparable: bool | None = None
    scaffold_ids: list[str] = field(default_factory=list)
    divergences: list[str] = field(default_factory=list)
    benchmarks: list[BenchDiff] = field(default_factory=list)
    improvements: list[tuple[dict, dict]] = field(default_factory=list)   # fail in A -> pass in B
    regressions: list[tuple[dict, dict]] = field(default_factory=list)    # pass in A -> fail in B
    both_pass: int = 0
    both_fail: int = 0
    matched_samples: int = 0


def compare_runs(run_a: R.Run, run_b: R.Run, results_dir: Path | None = None) -> Comparison:
    """Compare two gbench runs without modifying any gbench score or verdict."""
    cmp_meta: dict = {}
    if results_dir is not None:
        try:
            cmp_meta = R.compare_runs_gbench(results_dir, [run_a.id, run_b.id])
        except Exception:  # noqa: BLE001
            cmp_meta = {}

    by_a = {(s.kind, s.name): s for s in run_a.scores}
    by_b = {(s.kind, s.name): s for s in run_b.scores}
    keys = sorted(set(by_a) | set(by_b), key=lambda k: (k[0] != "golden", k[0] == "perf", k[1]))

    benches: list[BenchDiff] = []
    for k in keys:
        sa = by_a.get(k)
        sb = by_b.get(k)
        va = sa.value if sa else None
        vb = sb.value if sb else None
        delta = (vb - va) if (va is not None and vb is not None) else None
        benches.append(BenchDiff(
            name=k[1],
            kind=k[0],
            unit=(sa or sb).unit if (sa or sb) else "%",
            a=va,
            b=vb,
            delta=delta,
            n_a=sa.n if sa else 0,
            n_b=sb.n if sb else 0,
        ))

    # Sample-level diff (strictly matching gbench's own suite + sample idx/prompt)
    samps_a = {(s["suite"], str(s["idx"])): s for s in R.samples(run_a)}
    samps_b = {(s["suite"], str(s["idx"])): s for s in R.samples(run_b)}
    improvements: list[tuple[dict, dict]] = []
    regressions: list[tuple[dict, dict]] = []
    both_pass = 0
    both_fail = 0
    matched = 0
    for key in sorted(set(samps_a) & set(samps_b)):
        ia = samps_a[key]
        ib = samps_b[key]
        pa, pb = ia.get("passed"), ib.get("passed")
        if pa is None or pb is None:
            continue
        matched += 1
        if pa and pb:
            both_pass += 1
        elif (not pa) and (not pb):
            both_fail += 1
        elif (not pa) and pb:
            improvements.append((ia, ib))
        elif pa and (not pb):
            regressions.append((ia, ib))

    return Comparison(
        run_a=run_a,
        run_b=run_b,
        comparable=cmp_meta.get("comparable"),
        scaffold_ids=list(cmp_meta.get("scaffold_ids") or []),
        divergences=list(cmp_meta.get("divergences") or []),
        benchmarks=benches,
        improvements=improvements,
        regressions=regressions,
        both_pass=both_pass,
        both_fail=both_fail,
        matched_samples=matched,
    )


def _pair_dict(
    ia: dict,
    ib: dict,
    *,
    truncate: int | None = 1200,
) -> dict:
    sa = R.serialize_sample(ia, truncate=truncate)
    sb = R.serialize_sample(ib, truncate=truncate)
    return {
        "suite": sa["suite"],
        "idx": sa["idx"],
        "sample_key": sa.get("sample_key") or sb.get("sample_key", ""),
        "category": sa.get("category") or sb.get("category", ""),
        "prompt": sa.get("prompt") or sb.get("prompt", ""),
        "gold": sa.get("gold") or sb.get("gold", ""),
        "a": {
            "passed": sa["passed"],
            "response": sa["response"],
            "reasoning": sa["reasoning"],
            "score_detail": sa["score_detail"],
            "finish_reason": sa["finish_reason"],
            "error": sa["error"],
        },
        "b": {
            "passed": sb["passed"],
            "response": sb["response"],
            "reasoning": sb["reasoning"],
            "score_detail": sb["score_detail"],
            "finish_reason": sb["finish_reason"],
            "error": sb["error"],
        },
    }


def _pair_provenance(res: Comparison) -> dict:
    warnings: list[str] = []
    if not res.run_a.valid:
        warnings.append(f"Baseline run {res.run_a.id} is marked INVALID ({res.run_a.invalid_reason or 'human annotation'}).")
    if not res.run_b.valid:
        warnings.append(f"Candidate run {res.run_b.id} is marked INVALID ({res.run_b.invalid_reason or 'human annotation'}).")
    return {
        "run_a": R.run_provenance(res.run_a),
        "run_b": R.run_provenance(res.run_b),
        "scaffold_ids": list(res.scaffold_ids),
        "comparable": res.comparable,
        "divergences": list(res.divergences),
        "annotation_warnings": warnings,
    }


def compare_to_dict(
    res: Comparison,
    *,
    details: bool = False,
    limit: int = 20,
    truncate: int | None = 1200,
) -> dict:
    """Serialize a Comparison to an agent-friendly JSON dict (with optional sample-level diffs)."""
    out: dict = {
        "run_a": res.run_a.id,
        "run_b": res.run_b.id,
        "model_a": res.run_a.model_label,
        "model_b": res.run_b.model_label,
        "comparable": res.comparable,
        "scaffold_ids": res.scaffold_ids,
        "divergences": res.divergences,
        "benchmarks": [
            {
                "name": b.name,
                "kind": b.kind,
                "unit": b.unit,
                "a": b.a,
                "b": b.b,
                "delta": round(b.delta, 4) if b.delta is not None else None,
                "n_a": b.n_a,
                "n_b": b.n_b,
            }
            for b in res.benchmarks
        ],
        "matched_samples": res.matched_samples,
        "both_pass": res.both_pass,
        "both_fail": res.both_fail,
        "improvements": len(res.improvements),
        "regressions": len(res.regressions),
        "provenance": _pair_provenance(res),
    }
    if details:
        lim = max(1, int(limit)) if limit else len(res.regressions) + len(res.improvements)
        out["regression_samples"] = [_pair_dict(ia, ib, truncate=truncate) for ia, ib in res.regressions[:lim]]
        out["improvement_samples"] = [_pair_dict(ia, ib, truncate=truncate) for ia, ib in res.improvements[:lim]]
    return out


def gate_runs(
    run_a: R.Run,
    run_b: R.Run,
    *,
    results_dir: Path | None = None,
    max_regression: float = 2.0,
    require_comparable: bool = False,
    benchmarks: list[str] | None = None,
    sample_limit: int = 10,
    truncate: int | None = 800,
) -> dict:
    """Evaluate a deterministic pass/fail regression gate between baseline (`run_a`) and candidate (`run_b`).

    Exit codes:
      0 — gate passed
      1 — regression threshold exceeded on one or more benchmarks
      2 — runs not comparable (when `require_comparable=True`) or no overlapping benchmarks to check
    """
    res = compare_runs(run_a, run_b, results_dir=results_dir)
    prov = _pair_provenance(res)
    if require_comparable and (res.comparable is False or (res.comparable is None and bool(res.divergences))):
        return {
            "verdict": "not_comparable",
            "passed": False,
            "exit_code": 2,
            "run_a": run_a.id,
            "run_b": run_b.id,
            "comparable": res.comparable,
            "scaffold_ids": res.scaffold_ids,
            "divergences": res.divergences,
            "max_regression": max_regression,
            "checked_benchmarks": [],
            "failed_benchmarks": [],
            "regressed_samples_count": len(res.regressions),
            "worst_regressions": [_pair_dict(ia, ib, truncate=truncate) for ia, ib in res.regressions[:sample_limit]],
            "summary": f"Runs are not comparable according to gbench (divergences: {', '.join(res.divergences) or 'scaffold mismatch'}).",
            "provenance": prov,
        }

    wanted = {b.strip().lower() for b in (benchmarks or []) if b.strip()}
    checked: list[dict] = []
    failed: list[dict] = []
    for b in res.benchmarks:
        if b.a is None or b.b is None or b.delta is None:
            continue
        if wanted and b.name.lower() not in wanted:
            continue
        if not wanted and b.kind == "perf":
            # By default gate accuracy benchmarks (eval / golden / quality); perf checked if explicitly named
            continue
        lower_is_better = any(tok in b.name.lower() for tok in ("ttft", "latency", "ms")) or "ms" in (b.unit or "").lower()
        regression_mag = (b.b - b.a) if lower_is_better else (b.a - b.b)
        entry = {
            "name": b.name,
            "kind": b.kind,
            "unit": b.unit,
            "baseline": b.a,
            "candidate": b.b,
            "delta": round(b.delta, 4),
            "regression": round(regression_mag, 4),
            "passed": regression_mag <= max_regression + 1e-9,
        }
        checked.append(entry)
        if not entry["passed"]:
            failed.append(entry)

    if not checked:
        return {
            "verdict": "no_overlap",
            "passed": False,
            "exit_code": 2,
            "run_a": run_a.id,
            "run_b": run_b.id,
            "comparable": res.comparable,
            "scaffold_ids": res.scaffold_ids,
            "divergences": res.divergences,
            "max_regression": max_regression,
            "checked_benchmarks": [],
            "failed_benchmarks": [],
            "regressed_samples_count": len(res.regressions),
            "worst_regressions": [],
            "summary": "No overlapping benchmarks found between baseline and candidate.",
            "provenance": prov,
        }

    passed = len(failed) == 0
    if passed:
        summary = f"PASS: {len(checked)} benchmark(s) within {max_regression:g} max regression."
    else:
        bad = ", ".join(f"{x['name']} ({x['delta']:+.2f}{x['unit']})" for x in failed)
        summary = f"FAIL: {len(failed)}/{len(checked)} benchmark(s) exceeded {max_regression:g} regression threshold: {bad}"

    return {
        "verdict": "pass" if passed else "fail",
        "passed": passed,
        "exit_code": 0 if passed else 1,
        "run_a": run_a.id,
        "run_b": run_b.id,
        "comparable": res.comparable,
        "scaffold_ids": res.scaffold_ids,
        "divergences": res.divergences,
        "max_regression": max_regression,
        "checked_benchmarks": checked,
        "failed_benchmarks": failed,
        "regressed_samples_count": len(res.regressions),
        "improved_samples_count": len(res.improvements),
        "worst_regressions": [_pair_dict(ia, ib, truncate=truncate) for ia, ib in res.regressions[:sample_limit]],
        "summary": summary,
        "provenance": prov,
    }
