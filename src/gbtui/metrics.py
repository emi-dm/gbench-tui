"""Live per-benchmark metrics extracted directly from the installed `gbench` package.

Uses Python's `ast` module on `gbench`'s own `SUITES` source files to recover each suite's
exact `result["metric"]` / `metric_name` string verbatim, falling back to `gbench`'s documented
default (`accuracy = correct / scored`) for standard binary suites.
"""
from __future__ import annotations

import ast
import inspect
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import gbench
from gbench.runners.eval_suites import SUITES

from . import catalog

DEFAULT_BINARY_METRIC = "accuracy = correct / scored (gbench base.run_eval_suite binary pass-rate %)"


@dataclass(frozen=True)
class SuiteMetric:
    name: str
    pillar: str
    metric_tag: str
    metric_full: str
    source_file: str = ""
    needs: tuple[str, ...] = ()


METRIC_SECTIONS: list[dict] = [
    {
        "title": "gbench Fidelity Guarantee",
        "items": [
            ("Direct dependency", f"gbench {getattr(gbench, '__version__', '')}", "gbench-tui imports gbench directly and executes `python -m gbench.cli` without modifying scores or verdicts."),
            ("Verbatim scores", "eval_*.json / summary.json", "Every percentage, sample count (n), status, metric string, scaffold_id, and comparability check comes straight from gbench."),
            ("LoRA tagging", "--tags lora:<name>", "LoRA runs use gbench's native `--tags` metadata so Leaderboard, Compare, SQLite DB, and Export track base vs LoRA variants cleanly."),
        ],
    },
    {
        "title": "gbench Benchmark Tiers",
        "items": [
            ("Golden Set", "--golden-only", "16 deterministic capability, format, tool-calling, and chat-template smoke checks bundled in gbench/golden_dataset."),
            ("Eval Suites", "--evals-only --evals ...", "Official academic and domain suites grouped by gbench's BUILTIN_PILLARS; stratified subset via --eval-limit."),
            ("Performance", "--personal / --serving-only", "Measures single-stream decode tok/s, TTFT (ms), ITL (ms), and serving throughput."),
            ("Quality Suite", "--quality-only", "GemmaClaw agentic QA scenarios bundled in gbench."),
            ("Preflight", "--preflight", "Verifies prerequisites, tokenizers, and environment knobs for selected suites without calling the model."),
        ],
    },
    {
        "title": "gbench Exit Codes & Comparability",
        "items": [
            ("Exit 0", "All pillars succeeded", "Every selected gbench pillar produced its result."),
            ("Exit 1", "Model verdict failed", "Golden Set had failing cases — valid model verdict, saved as a completed run."),
            ("Exit 2", "Harness / endpoint error", "Server unavailable, missing dependency, invalid flag, or suite without score — not a model verdict."),
            ("compare_runs", "scaffold_id & run_shape", "gbench marks two runs comparable only when gbench_commit, scaffold_id, and run_shape match."),
        ],
    },
]


def _ast_to_text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for val in node.values:
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                parts.append(val.value)
            elif isinstance(val, ast.FormattedValue):
                try:
                    parts.append("{" + ast.unparse(val.value) + "}")
                except Exception:  # noqa: BLE001
                    parts.append("{…}")
        return "".join(parts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _ast_to_text(node.left)
        right = _ast_to_text(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _extract_metrics_from_source(src_path: Path) -> list[str]:
    """Parse `src_path` AST and return candidate `metric` / `metric_name` descriptions."""
    try:
        tree = ast.parse(src_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return []

    found: list[str] = []
    for node in ast.walk(tree):
        # Pattern 1: result["metric"] = "..."
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if (
                    isinstance(tgt, ast.Subscript)
                    and isinstance(tgt.slice, ast.Constant)
                    and tgt.slice.value == "metric"
                ):
                    txt = _ast_to_text(node.value)
                    if txt:
                        found.append(txt.strip())
        # Pattern 2: {"metric": "..."}
        elif isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if isinstance(k, ast.Constant) and k.value == "metric":
                    txt = _ast_to_text(v)
                    if txt:
                        found.append(txt.strip())
        # Pattern 3: finalize_mean_metric(..., metric_name="...")
        elif isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "metric_name":
                    txt = _ast_to_text(kw.value)
                    if txt:
                        found.append(txt.strip())
    return found


def _pick_headline_metric(candidates: list[str]) -> str:
    if not candidates:
        return DEFAULT_BINARY_METRIC
    # Prefer informative headline descriptions over withheld / infra / pooled fallbacks
    filtered = [
        c for c in candidates
        if len(c) > 6
        and "withheld" not in c.lower()
        and "infra_required" not in c.lower()
        and not c.lower().startswith("pooled ")
    ]
    pool = filtered or candidates
    # Clean whitespace
    best = re.sub(r"\s+", " ", pool[0]).strip()
    return best or DEFAULT_BINARY_METRIC


def _derive_tag(metric_full: str) -> str:
    low = metric_full.lower()
    checks = (
        ("ap@[.50:.95]", "COCO AP"),
        ("cider", "CIDEr"),
        ("sacrebleu", "BLEU"),
        ("bleu", "BLEU"),
        ("anls", "mean ANLS"),
        ("sequencematcher", "SeqMatcher"),
        ("pass@1", "pass@1"),
        ("pass_rate_0.75", "pass@0.75"),
        ("exact_match", "exact_match"),
        ("strict accuracy", "strict acc"),
        ("relaxed accuracy", "relaxed acc"),
        ("parameter f1", "param F1"),
        ("f1", "F1"),
        ("sopr", "SoPR / SoWR"),
        ("wb_score", "WB_score"),
        ("resolve rate", "resolve %"),
        ("mean reward", "mean reward"),
        ("click accuracy", "click acc"),
        ("vqa accuracy", "VQA acc"),
        ("overall score", "overall score"),
        ("overall acc", "overall acc"),
        ("macro", "macro %"),
        ("simpleqa", "SimpleQA acc"),
        ("ruler avg", "RULER avg"),
        ("win_rate", "win_rate"),
        ("rubric", "rubric score"),
        ("judge", "judge score"),
    )
    for needle, tag in checks:
        if needle in low:
            return tag
    if "accuracy" in low or "acc" in low:
        return "accuracy %"
    return "score"


def _suite_source_path(name: str) -> Path | None:
    fn = SUITES.get(name)
    if fn is not None:
        try:
            sf = inspect.getsourcefile(fn)
            if sf:
                return Path(sf)
        except (TypeError, OSError):
            pass
    cand = Path(gbench.__file__).parent / "third_party" / "eval_suites" / f"{name}.py"
    return cand if cand.is_file() else None


@lru_cache(maxsize=1)
def suite_metrics() -> list[SuiteMetric]:
    """Return exact gbench metric definitions for Golden Set, Quality, Performance, and all Eval Suites."""
    cat = catalog.load()
    out: list[SuiteMetric] = [
        SuiteMetric(
            name="golden_set",
            pillar="Golden Set",
            metric_tag="pass rate %",
            metric_full="Deterministic pass rate across gbench/golden_dataset tasks (exact/regex/JSON/tool-call match).",
            source_file="gbench/golden_dataset/",
        ),
        SuiteMetric(
            name="quality",
            pillar="Quality",
            metric_tag="scenario pass %",
            metric_full="GemmaClaw agentic QA pass rate across evaluated scenarios (--quality-only).",
            source_file="gbench/runners/",
        ),
        SuiteMetric(
            name="performance",
            pillar="Performance",
            metric_tag="tok/s · ms",
            metric_full="Serving & personal device performance: decode tok/s, output throughput tok/s, TTFT ms, ITL ms, req/s.",
            source_file="gbench/analysis/",
        ),
    ]

    pkg_root = Path(gbench.__file__).parent
    for s in cat["suites"]:
        name = s["name"]
        src = _suite_source_path(name)
        cands = _extract_metrics_from_source(src) if src else []
        full = _pick_headline_metric(cands)
        rel = ""
        if src:
            try:
                rel = str(src.relative_to(pkg_root.parent))
            except ValueError:
                rel = src.name
        out.append(
            SuiteMetric(
                name=name,
                pillar=s.get("pillar") or "Other",
                metric_tag=_derive_tag(full),
                metric_full=full,
                source_file=rel,
                needs=tuple(s.get("needs") or ()),
            )
        )
    return out


def benchmark_metric(name: str) -> SuiteMetric | None:
    low = str(name or "").strip().lower()
    for m in suite_metrics():
        if m.name.lower() == low:
            return m
    return None


def reload() -> list[SuiteMetric]:
    suite_metrics.cache_clear()
    return suite_metrics()


def render_markdown() -> str:
    cat = catalog.load()
    all_m = suite_metrics()
    lines = [
        f"# gbench Metrics & Per-Benchmark Definitions (`gbench {cat['gbench_version']}`)",
        "",
        f"Extracted directly from `gbench` ({len(cat['suites'])} eval suites across {len(cat['pillars'])} pillars + Golden Set).",
        "",
    ]
    for sec in METRIC_SECTIONS:
        lines.append(f"## {sec['title']}")
        lines.append("")
        for name, formula, desc in sec["items"]:
            lines.append(f"- **{name}** (`{formula}`): {desc}")
        lines.append("")

    lines += ["## Per-Benchmark Metrics (verbatim from `gbench`)", "", "| Benchmark | Pillar | Metric | Exact gbench definition |", "| --- | --- | --- | --- |"]
    for m in all_m:
        desc = m.metric_full.replace("|", "\\|")
        lines.append(f"| `{m.name}` | {m.pillar} | `{m.metric_tag}` | {desc} |")
    lines.append("")
    return "\n".join(lines)
