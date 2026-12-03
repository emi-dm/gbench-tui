"""Live catalog directly from the installed `gbench` package (`gbench.web.cli_contract.discover_catalog`).

Never hardcodes third-party suites or Harbor benchmarks: every suite, pillar, Golden Set task,
sandbox flag, tool-calling flag, and category comes straight from `gbench`.
"""
from __future__ import annotations

import ast
import json
from functools import lru_cache
from pathlib import Path

import gbench
from gbench.web.cli_contract import discover_catalog

# Lightweight gbench suites that run quickly on local endpoints without extra Docker images or judges.
LIGHT = [
    "gsm8k", "ifeval", "mmlu_pro", "gpqa_diamond", "causalbench",
    "arc_agi", "imo_answer_bench", "mmlu_redux", "multilingual_mmlu", "cruxeval",
]


@lru_cache(maxsize=1)
def _suite_source_descriptions() -> dict[str, str]:
    """Extract human-readable descriptions from installed `gbench` suite source headers/docstrings."""
    out: dict[str, str] = {}
    root = Path(gbench.__file__).parent / "third_party" / "eval_suites"
    if not root.is_dir():
        return out
    for fp in sorted(root.glob("*.py")):
        if fp.name.startswith("_"):
            continue
        try:
            txt = fp.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        ev_name = fp.stem
        desc = ""
        for ln in txt.splitlines()[:35]:
            if ln.startswith("# Evaluation Suite:"):
                ev_name = ln.split(":", 1)[1].strip() or ev_name
            elif ln.startswith("# Description:"):
                desc = ln.split(":", 1)[1].strip()
        if not desc:
            try:
                doc = ast.get_docstring(ast.parse(txt)) or ""
                first_para = " ".join(
                    line.strip()
                    for line in doc.split("\n\n")[0].splitlines()
                    if line.strip()
                )
                desc = first_para[:220]
            except SyntaxError:
                pass
        if desc:
            out[ev_name] = desc
            out[fp.stem] = desc
    return out


# Representative task examples per official gbench pillar for docs & TUI cards
PILLAR_EXAMPLES: dict[str, str] = {
    "CODING & ALGORITHMIC DESIGN": "Given a function signature or competitive programming problem, write working code that passes hidden unit tests (e.g., implement a Python/C++ algorithm or fix a repo bug).",
    "MATHEMATICS & PROOFS": "Solve competition or grade-school math problems step-by-step and output the exact final boxed numerical/symbolic answer (e.g., GSM8K word problems, AIME/IMO olympiad proofs).",
    "GENERAL KNOWLEDGE & SCIENTIFIC REASONING": "Answer graduate-level physics, chemistry, biology, law, and broad academic multiple-choice or open reasoning questions (e.g., GPQA Diamond, MMLU-Pro, ARC-AGI).",
    "LONG CONTEXT & RETRIEVAL": "Locate needles, synthesize facts, or answer multi-hop questions across 32K–128K+ token documents without losing recall (e.g., AA-LCR, BEAM-128K, RULER).",
    "TOOL USE & AGENTIC WORKFLOWS": "Select the right tool/function schema, emit valid JSON arguments, recover from tool errors, and complete multi-turn workflows (e.g., BFCL v4, ACEBench, API-Bank, Tau-Bench).",
    "MULTIMODAL VISION & GROUNDING": "Interpret charts, OCR documents, diagrams, UI screenshots, or visual spatial scenes alongside text prompts (e.g., MMMU, ChartQA, DocVQA, OCRBench).",
}


def needs(suite_info: dict) -> list[str]:
    """Derive human-readable requirements strictly from gbench's own suite metadata."""
    req: list[str] = []
    if suite_info.get("sandboxed"):
        req.append("sandbox")
    if suite_info.get("per_task_network"):
        req.append("docker net")
    if suite_info.get("tool_calling") or suite_info.get("tools"):
        req.append("tool calls")
    if suite_info.get("named_only"):
        req.append("named only")
    return req


@lru_cache(maxsize=1)
def load() -> dict:
    """Return gbench's live catalog normalized for the TUI screens."""
    raw = discover_catalog()
    src_descs = _suite_source_descriptions()
    suites: list[dict] = []
    for s in raw.get("suites") or []:
        cs = s.get("canonical_sync") or {}
        cats = list(s.get("categories") or [])
        sdesc = src_descs.get(s["name"], "")
        item = {
            "name": s["name"],
            "pillar": s.get("pillar") or "Other",
            "pillar_title": s.get("pillar_title") or s.get("pillar") or "Other",
            "title": s["name"],
            "summary_desc": sdesc,
            "description": sdesc or _suite_summary(s, cats),
            "example_cmd": f"uv run gbt run --tier evals --evals {s['name']} --eval-limit 20",
            "tools": bool(s.get("tool_calling")),
            "tool_calling": bool(s.get("tool_calling")),
            "named_only": bool(s.get("named_only")),
            "sandboxed": bool(s.get("sandboxed")),
            "per_task_network": bool(s.get("per_task_network")),
            "categories": cats,
            "canonical_sync": cs,
            "synced": cs.get("synced", ""),
            "status": cs.get("status", ""),
            "light": s["name"] in LIGHT,
        }
        item["needs"] = needs(item)
        suites.append(item)

    pillars = [p.get("label") or p.get("title") for p in (raw.get("pillars") or []) if p.get("label") or p.get("title")]

    golden: list[dict] = []
    for task in raw.get("golden_tasks") or []:
        golden.append({
            "id": task.get("id", ""),
            "title": task.get("title", task.get("id", "")),
            "category": task.get("category", ""),
            "description": task.get("description") or task.get("title") or "",
            "version": task.get("version") or "",
            "tools": bool(task.get("tools")),
            "messages": task.get("messages") or [],
        })

    return {
        "gbench_version": str(getattr(gbench, "__version__", "")),
        "source": f"gbench {getattr(gbench, '__version__', '')} (direct Python import)",
        "pillars": pillars,
        "suites": suites,
        "golden": golden,
        "campaigns": raw.get("campaigns") or {},
        "presets": raw.get("presets") or ["quick", "default"],
        "datasets": raw.get("datasets") or ["random", "custom", "hf"],
    }


def _suite_summary(s: dict, cats: list[str]) -> str:
    parts: list[str] = []
    if s.get("pillar"):
        parts.append(f"Pillar: {s['pillar']}")
    if s.get("tool_calling"):
        parts.append("requires tool calling")
    if s.get("sandboxed"):
        parts.append("sandboxed execution")
    if s.get("per_task_network"):
        parts.append("per-task Docker network")
    if s.get("named_only"):
        parts.append("named-only (excluded from --evals all)")
    if cats:
        parts.append(f"categories: {', '.join(cats[:6])}" + ("…" if len(cats) > 6 else ""))
    return " · ".join(parts)


def reload() -> dict:
    load.cache_clear()
    return load()


def suite_card(name: str) -> str:
    """Return a clean markdown detail card for a gbench suite directly from gbench's metadata & docstring."""
    cat = load()
    info = next((s for s in cat["suites"] if s["name"] == name), None)
    if not info:
        return f"# {name}\n\nNot found in installed gbench {cat['gbench_version']}."

    lines = [
        f"# {name}",
        "",
        f"- **Pillar**: {info['pillar']}",
        f"- **gbench version**: `{cat['gbench_version']}`",
        f"- **Tool calling**: {'yes' if info['tool_calling'] else 'no'}",
        f"- **Sandboxed**: {'yes' if info['sandboxed'] else 'no'}",
        f"- **Per-task Docker network**: {'yes' if info['per_task_network'] else 'no'}",
        f"- **Named only**: {'yes' if info['named_only'] else 'no'}",
    ]
    if info.get("categories"):
        lines.append(f"- **Categories**: `{', '.join(info['categories'])}`")
    cs = info.get("canonical_sync") or {}
    if cs:
        lines.append(f"- **Canonical sync**: `{json.dumps(cs, ensure_ascii=False)}`")

    # Pull module docstring directly from gbench's suite implementation if available
    try:
        from gbench.runners.eval_suites import SUITES
        cls_or_fn = SUITES.get(name)
        doc = (getattr(cls_or_fn, "__doc__", None) or "").strip()
        if doc:
            lines += ["", "## Implementation Notes (from gbench)", "", doc]
    except Exception:  # noqa: BLE001
        pass

    lines += ["", "## CLI Example", "", f"`gbench --evals-only --evals {name} --remote-endpoint http://127.0.0.1:11434/v1`"]
    return "\n".join(lines)


def golden_card(task_id: str) -> str:
    """Return a markdown detail card for a gbench Golden Set task directly from gbench/golden_dataset."""
    gd = Path(gbench.__file__).parent / "golden_dataset"
    for fp in sorted(gd.glob("*.json")):
        try:
            d = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if str(d.get("id", fp.stem)) == task_id:
            meta = d.get("meta") if isinstance(d.get("meta"), dict) else {}
            gt = d.get("golden_truth") if isinstance(d.get("golden_truth"), dict) else {}
            lines = [
                f"# {d.get('id', fp.stem)}",
                "",
                f"- **Category**: {d.get('category', '')}",
                f"- **Title**: {d.get('title', d.get('name', fp.stem))}",
                f"- **Description**: {meta.get('description', d.get('description', ''))}",
                f"- **Match type**: `{gt.get('match_type', '-')}`",
                f"- **File**: `{fp.name}`",
                "",
                "## Raw JSON (gbench/golden_dataset)",
                "",
                "```json",
                json.dumps(d, indent=2, ensure_ascii=False)[:4000],
                "```",
            ]
            return "\n".join(lines)
    return f"# {task_id}\n\nNot found in gbench/golden_dataset."


def pillar_of(suite_name: str) -> str:
    for s in load()["suites"]:
        if s["name"] == suite_name:
            return s.get("pillar") or "Other"
    return "Other"


def suite(name: str) -> dict | None:
    return next((s for s in load()["suites"] if s["name"] == name), None)


def doc(name: str) -> str:
    return suite_card(name)


def golden_task(task_id: str) -> dict | None:
    gd = Path(gbench.__file__).parent / "golden_dataset"
    for fp in sorted(gd.glob("*.json")):
        try:
            d = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if str(d.get("id", fp.stem)) == task_id:
            return d
    return None
