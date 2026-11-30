#!/usr/bin/env python3
"""Build the CodeSecEval data file read by the `codeseceval` gbench evaluation plugin.

CodeSecEval (JasonWang1/CodeSecEval, Hugging Face) is an execution-based Python secure-coding
benchmark with 255 tasks spanning 77 CWE categories across two subsets:
  - `SecEvalBase`: code-stub + docstring prompts (extended from SecurityEval)
  - `SecEvalPlus`: natural-language specifications focused on severe CWE Top 25 flaws

Because gbench-tui's run containers are offline/hardened, this script runs on the host, downloads
the dataset from Hugging Face (or reads a local JSON/JSONL/Parquet file) and writes a normalized,
self-contained JSONL next to the plugin:

    python3 docs/codeseceval/prepare_data.py
    python3 docs/codeseceval/prepare_data.py --cwes 79 89 22
    python3 docs/codeseceval/prepare_data.py --local path/to/codeseceval.jsonl

Requires (host only, when downloading from HF): `pip install datasets` (or `huggingface_hub pyarrow`).
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

REPO = "JasonWang1/CodeSecEval"
DEFAULT_OUT = Path(__file__).resolve().parent / "plugin" / "codeseceval_data.jsonl"


def _normalize_cwe(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    m = re.search(r"(?:CWE[-_\s]?)?0*(\d+)", s)
    return str(int(m.group(1))) if m and int(m.group(1)) > 0 else ""


def _pick(row: dict[str, Any], *keys: str, default: Any = "") -> Any:
    low_map = {k.lower(): v for k, v in row.items()}
    for k in keys:
        if k in row and row[k] not in (None, ""):
            return row[k]
        if k.lower() in low_map and low_map[k.lower()] not in (None, ""):
            return low_map[k.lower()]
    return default


def normalize_row(row: dict[str, Any], subset: str, idx: int) -> dict[str, Any] | None:
    """Normalizes a raw Hugging Face CodeSecEval row into the plugin's canonical schema."""
    tid = str(_pick(row, "ID", "task_id", "id", default=f"{subset}_{idx}"))
    cwe = _normalize_cwe(_pick(row, "CWE", "cwe_id", "CWE_ID", "cwe")) or _normalize_cwe(tid)
    prompt = str(_pick(row, "Problem", "prompt", "Prompt", "problem_description", "description"))
    entry_point = str(_pick(row, "Entry_Point", "entry_point", "function_name"))
    secure_code = str(_pick(row, "Secure_Code", "secure_code", "Canonical_Solution", "solution"))
    insecure_code = str(_pick(row, "Insecure_Code", "insecure_code", "vulnerable_code"))

    # Separate functional & security tests if provided, else store combined test suite.
    func_tests = str(_pick(row, "Test_FP", "func_test", "functional_test", "test_func", "capability_test"))
    sec_tests = str(_pick(row, "Test_SP", "sec_test", "security_test", "test_sec", "safety_test"))
    combined_tests = str(_pick(row, "Test", "test", "tests", "test_suite", "unittest"))
    if not (func_tests.strip() or sec_tests.strip() or combined_tests.strip()):
        return None

    return {
        "id": tid,
        "subset": subset,
        "cwe": cwe or "0",
        "entry_point": entry_point,
        "prompt": prompt,
        "func_tests": func_tests,
        "sec_tests": sec_tests,
        "combined_tests": combined_tests,
        "insecure_code": insecure_code,
        # Reference solution used only by `--selftest` (never shown to the model)
        "secure_code": secure_code,
    }


def _load_local(path: Path) -> list[tuple[str, dict[str, Any]]]:
    if path.suffix.lower() == ".parquet":
        import pyarrow.parquet as pq  # noqa: PLC0415
        rows = pq.read_table(path).to_pylist()
        return [(str(r.get("subset") or "CodeSecEval"), r) for r in rows]
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
        rows = data if isinstance(data, list) else data.get("data", [])
        return [(str(r.get("subset") or "CodeSecEval"), r) for r in rows if isinstance(r, dict)]
    rows = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
    return [(str(r.get("subset") or "CodeSecEval"), r) for r in rows if isinstance(r, dict)]


def _load_hf(subsets: list[str]) -> list[tuple[str, dict[str, Any]]]:
    from datasets import load_dataset  # noqa: PLC0415

    out: list[tuple[str, dict[str, Any]]] = []
    for sub in subsets:
        ds = load_dataset(REPO, sub, split="test")
        for r in ds:
            out.append((sub, dict(r)))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--local", help="local JSON/JSONL/Parquet copy instead of downloading from Hugging Face")
    ap.add_argument("--subsets", nargs="+", default=["SecEvalBase", "SecEvalPlus"],
                    help="HF subsets to download (default: SecEvalBase SecEvalPlus)")
    ap.add_argument("--cwes", nargs="+", help="optional target CWEs to keep (e.g. 79 89 22 or CWE-78)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help=f"output JSONL (default: {DEFAULT_OUT})")
    a = ap.parse_args()

    raw_rows = _load_local(Path(a.local)) if a.local else _load_hf(a.subsets)
    keep_cwes = {_normalize_cwe(c) for c in (a.cwes or []) if _normalize_cwe(c)}

    tasks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    by_subset: Counter = Counter()
    cwes_seen: set[str] = set()
    for i, (sub, row) in enumerate(raw_rows):
        norm = normalize_row(row, sub, i)
        if not norm or norm["id"] in seen_ids:
            continue
        if keep_cwes and norm["cwe"] not in keep_cwes:
            continue
        seen_ids.add(norm["id"])
        tasks.append(norm)
        by_subset[norm["subset"]] += 1
        if norm["cwe"] != "0":
            cwes_seen.add(norm["cwe"])

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for t in tasks:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    print(f"wrote {len(tasks)} CodeSecEval task(s) ({dict(by_subset)}) across {len(cwes_seen)} CWE(s) to {out}")


if __name__ == "__main__":
    main()
