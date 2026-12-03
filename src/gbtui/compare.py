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
