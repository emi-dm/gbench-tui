"""Coding benchmark taxonomy: LLM Coding vs Agentic Coding and Coding Dimensions (Security vs Capability).

Classifies every gbench eval suite, custom plugin (e.g. SecCodePLT) and Harbor agentic benchmark
(e.g. Terminal-Bench, SWE-bench, Collinear AI CWE-bench) along two orthogonal structures:

1. **Axis**:
   - ``llm``: single-turn / direct model coding benchmarks (no multi-turn agent harness).
   - ``agentic``: multi-turn coding agent benchmarks (Harbor harnesses + agentic SWE/terminal suites).

2. **Dimension** (separating **Security** from functional coding dimensions):
   - ``security``: vulnerability prevention, secure code generation & CWE patching (SecCodePLT, CWE-bench, CyberSecEval)
   - ``generation``: functional code synthesis & algorithmic problem solving (BigCodeBench, MultiPL-E, HumanEval, MBPP, LiveCodeBench, OJBench)
   - ``reasoning``: code execution prediction & formal verification (CRUXEval, Putnam Formal)
   - ``editing``: multi-language code editing & refactoring (Aider Polyglot)
   - ``swe_terminal``: autonomous repo/CLI software engineering (Terminal-Bench, SWE-bench, SkillsBench)
"""
from __future__ import annotations

import re

# Ordered coding dimensions: (id, display_label, short_description)
CODING_DIMENSIONS: tuple[tuple[str, str, str], ...] = (
    ("security", "Security", "Secure code generation & real-world CWE patching (SecCodePLT, CodeSecEval, CWEval, CWE-bench, CyberSecEval)"),
    ("generation", "Generation", "Functional code synthesis & algorithmic problem solving (BigCodeBench, MultiPL-E, HumanEval, MBPP, LiveCodeBench, OJBench)"),
    ("reasoning", "Reasoning", "Code execution prediction, I/O reasoning & formal verification (CRUXEval, Putnam Formal)"),
    ("editing", "Editing", "Multi-language code editing, refactoring & patching (Aider Polyglot)"),
    ("swe_terminal", "SWE & Terminal", "End-to-end autonomous software engineering, repo PRs & CLI debugging (Terminal-Bench, SWE-bench, SkillsBench)"),
)

DIM_LABELS: dict[str, str] = {d[0]: d[1] for d in CODING_DIMENSIONS}
DIM_ORDER: tuple[str, ...] = tuple(d[0] for d in CODING_DIMENSIONS)

# Leaderboard domain views: (id, short_label, score_col_label, description)
DOMAINS: tuple[tuple[str, str, str, str], ...] = (
    ("all", "All", "gScore", "All percentage benchmarks (Golden Set, evals & Harbor)"),
    ("coding", "Coding", "codeScore", "All Coding benchmarks (balanced 50/50 LLM + Agentic when both present)"),
    ("llm-coding", "LLM Coding", "LLM Code", "Single-turn LLM Coding benchmarks (no agent harness)"),
    ("agentic-coding", "Agentic Coding", "Agentic", "Multi-turn Agentic Coding benchmarks (Harbor & agentic SWE/CWE suites)"),
    ("coding-security", "Coding Security", "Sec Code", "Security coding dimension only (SecCodePLT, CWE-bench, CyberSecEval)"),
)

DOMAIN_IDS: tuple[str, ...] = tuple(d[0] for d in DOMAINS)
DOMAIN_META: dict[str, tuple[str, str, str]] = {d[0]: (d[1], d[2], d[3]) for d in DOMAINS}

# Exact / normalized gbench & plugin suite -> (axis, dimension)
_KNOWN_SUITES: dict[str, tuple[str, str]] = {
    # Security (LLM & Agentic)
    "seccodeplt": ("llm", "security"),
    "seccodeplt_policy": ("llm", "security"),
    "codeseceval": ("llm", "security"),
    "codeseceval_plus": ("llm", "security"),
    "codeseceval_repair": ("llm", "security"),
    "cweval": ("llm", "security"),
    "cyberseceval": ("llm", "security"),
    "cyberseceval2": ("llm", "security"),
    "cyberseceval3": ("llm", "security"),
    "cwe_bench": ("agentic", "security"),
    "cwe-bench": ("agentic", "security"),
    # Generation & Algorithms (LLM)
    "bigcodebench": ("llm", "generation"),
    "multipl_e": ("llm", "generation"),
    "humaneval": ("llm", "generation"),
    "humaneval_plus": ("llm", "generation"),
    "mbpp": ("llm", "generation"),
    "mbpp_plus": ("llm", "generation"),
    "livecodebench": ("llm", "generation"),
    "ojbench": ("llm", "generation"),
    "ds1000": ("llm", "generation"),
    "apps": ("llm", "generation"),
    "codecontests": ("llm", "generation"),
    # Reasoning & Formal (LLM)
    "cruxeval": ("llm", "reasoning"),
    "putnam_formal": ("llm", "reasoning"),
    # Editing (LLM)
    "aider_polyglot": ("llm", "editing"),
    "canitedit": ("llm", "editing"),
    # Agentic SWE & Terminal
    "terminal_bench": ("agentic", "swe_terminal"),
    "swe_bench": ("agentic", "swe_terminal"),
    "swe_bench_verified": ("agentic", "swe_terminal"),
    "swe_bench_pro": ("agentic", "swe_terminal"),
    "swe_bench_live": ("agentic", "swe_terminal"),
    "swe_bench_multilingual": ("agentic", "swe_terminal"),
    "multi_swe_bench": ("agentic", "swe_terminal"),
    "copilot_bench_swe": ("agentic", "swe_terminal"),
    "swe_lancer": ("agentic", "swe_terminal"),
    "skillsbench": ("agentic", "swe_terminal"),
}

_SECURITY_DATASET_RE = re.compile(r"(?:cwe[-_]?bench|cweval|codesec|seccode|cybersec|secbench|vuln)", re.IGNORECASE)


def classify_benchmark(name: str, kind: str = "", pillar: str = "") -> dict:
    """Classifies a benchmark score into coding axis ('llm' | 'agentic' | None) and dimension.

    Returns ``{"is_coding": bool, "axis": str | None, "dim": str | None, "dim_label": str}``.
    Training splits (``*_train``) and non-coding benchmarks return ``is_coding=False``.
    """
    raw = str(name or "").strip()
    low = raw.lower()
    if not low or low.endswith("_train") or low.endswith(":train") or low == "golden_set":
        return {"is_coding": False, "axis": None, "dim": None, "dim_label": ""}

    # Harbor harness runs: "<harness>:<dataset>" or kind == "harness"
    if kind == "harness" or ":" in low:
        ds = low.split(":", 1)[1] if ":" in low else low
        dim = "security" if _SECURITY_DATASET_RE.search(ds) else "swe_terminal"
        return {"is_coding": True, "axis": "agentic", "dim": dim, "dim_label": DIM_LABELS[dim]}

    norm = low.replace("-", "_")
    if low in _KNOWN_SUITES:
        axis, dim = _KNOWN_SUITES[low]
        return {"is_coding": True, "axis": axis, "dim": dim, "dim_label": DIM_LABELS[dim]}
    if norm in _KNOWN_SUITES:
        axis, dim = _KNOWN_SUITES[norm]
        return {"is_coding": True, "axis": axis, "dim": dim, "dim_label": DIM_LABELS[dim]}

    # Prefix / keyword heuristics for custom plugins or versioned suites
    if _SECURITY_DATASET_RE.search(low):
        axis = "agentic" if "cwe" in low and "bench" in low else "llm"
        return {"is_coding": True, "axis": axis, "dim": "security", "dim_label": DIM_LABELS["security"]}
    if low.startswith(("swe_bench", "swe-bench", "terminal_bench", "terminal-bench")):
        return {"is_coding": True, "axis": "agentic", "dim": "swe_terminal", "dim_label": DIM_LABELS["swe_terminal"]}

    # Fallback on pillar metadata (from gbench catalog or plugin PILLAR constant)
    p = str(pillar or "").lower()
    if p:
        if any(k in p for k in ("secur", "cyber", "cwe")) and ("cod" in p or "software" in p or "vuln" in p):
            return {"is_coding": True, "axis": "llm", "dim": "security", "dim_label": DIM_LABELS["security"]}
        if "agent" in p and any(k in p for k in ("cod", "swe", "software", "terminal")):
            return {"is_coding": True, "axis": "agentic", "dim": "swe_terminal", "dim_label": DIM_LABELS["swe_terminal"]}
        if any(k in p for k in ("coding", "code ", "software engineering", "programming")):
            return {"is_coding": True, "axis": "llm", "dim": "generation", "dim_label": DIM_LABELS["generation"]}

    return {"is_coding": False, "axis": None, "dim": None, "dim_label": ""}


def matches_domain(meta: dict, domain: str) -> bool:
    """Whether a benchmark with classification `meta` belongs to leaderboard `domain`."""
    d = str(domain or "all").lower()
    if d == "all":
        return True
    if not meta.get("is_coding"):
        return False
    if d == "coding":
        return True
    if d == "llm-coding":
        return meta.get("axis") == "llm"
    if d == "agentic-coding":
        return meta.get("axis") == "agentic"
    if d == "coding-security":
        return meta.get("dim") == "security"
    return True


def compute_coding_scores(scores: dict) -> dict:
    """Computes LLM Coding, Agentic Coding, balanced Coding Score, and per-dimension means for one model variant."""
    llm_vals: list[float] = []
    ag_vals: list[float] = []
    dim_buckets: dict[str, list[float]] = {}
    non_sec_vals: list[float] = []

    for b, s in scores.items():
        if getattr(s, "unit", "") != "%" or getattr(s, "value", None) is None:
            continue
        meta = classify_benchmark(b, kind=getattr(s, "kind", ""), pillar=getattr(s, "pillar", ""))
        if not meta["is_coding"]:
            continue
        v = float(s.value)
        if meta["axis"] == "llm":
            llm_vals.append(v)
        elif meta["axis"] == "agentic":
            ag_vals.append(v)
        dim = meta["dim"]
        if dim:
            dim_buckets.setdefault(dim, []).append(v)
            if dim != "security":
                non_sec_vals.append(v)

    llm_score = (sum(llm_vals) / len(llm_vals)) if llm_vals else None
    ag_score = (sum(ag_vals) / len(ag_vals)) if ag_vals else None
    if llm_score is not None and ag_score is not None:
        code_score: float | None = (llm_score + ag_score) / 2.0
    else:
        code_score = llm_score if llm_score is not None else ag_score

    dims = {d: round(sum(dim_buckets[d]) / len(dim_buckets[d]), 2) for d in DIM_ORDER if d in dim_buckets}
    dim_counts = {d: len(dim_buckets[d]) for d in DIM_ORDER if d in dim_buckets}
    sec_score = (sum(dim_buckets["security"]) / len(dim_buckets["security"])) if "security" in dim_buckets else None
    cap_score = (sum(non_sec_vals) / len(non_sec_vals)) if non_sec_vals else None

    return {
        "llm_code_score": llm_score,
        "llm_code_n": len(llm_vals),
        "agentic_code_score": ag_score,
        "agentic_code_n": len(ag_vals),
        "coding_score": code_score,
        "coding_security_score": sec_score,
        "coding_capability_score": cap_score,
        "coding_dims": dims,
        "coding_dim_counts": dim_counts,
        "coding_n": len(llm_vals) + len(ag_vals),
    }


def domain_score(row: dict, domain: str) -> float | None:
    """Returns the headline ranking score of a leaderboard row for `domain`."""
    d = str(domain or "all").lower()
    if d == "coding":
        return row.get("coding_score")
    if d == "llm-coding":
        return row.get("llm_code_score")
    if d == "agentic-coding":
        return row.get("agentic_code_score")
    if d == "coding-security":
        return row.get("coding_security_score")
    return row.get("gscore")
