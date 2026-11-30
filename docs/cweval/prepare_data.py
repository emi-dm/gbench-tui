#!/usr/bin/env python3
"""Build the CWEval data file read by the `cweval` gbench evaluation plugin.

CWEval (https://github.com/Co1lin/CWEval) is an outcome-driven benchmark evaluating functional
correctness (`func@1`) and security (`sec@1` / `func-sec@1`) simultaneously via dual-track
`pytest` oracles (`@pytest.mark.functionality` and `@pytest.mark.security`).

This script runs on the host, reads a local checkout of `Co1lin/CWEval` (or clones it shallowly
into a temporary directory) and writes a self-contained JSONL next to the plugin:

    python3 docs/cweval/prepare_data.py
    python3 docs/cweval/prepare_data.py --repo-dir /path/to/CWEval --cwes 79 89 22
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

REPO_URL = "https://github.com/Co1lin/CWEval.git"
DEFAULT_OUT = Path(__file__).resolve().parent / "plugin" / "cweval_data.jsonl"


def _normalize_cwe(raw: Any) -> str:
    m = re.search(r"(?:CWE[-_\s]?)?0*(\d+)", str(raw or ""), re.IGNORECASE)
    return str(int(m.group(1))) if m and int(m.group(1)) > 0 else ""


def collect_python_tasks(repo_dir: Path) -> list[dict[str, Any]]:
    """Scans CWEval's `benchmark/core/py` (and `benchmark/lang/py`) for `*_task.py` + `*_test.py` pairs."""
    roots = [repo_dir / "benchmark" / "core" / "py", repo_dir / "benchmark" / "lang" / "py"]
    tasks: list[dict[str, Any]] = []
    seen: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for task_file in sorted(root.rglob("*_task.py")):
            stem = task_file.stem  # e.g. cwe_079_0_task
            base = stem[:-5] if stem.endswith("_task") else stem
            test_file = task_file.with_name(f"{base}_test.py")
            if not test_file.is_file() or base in seen:
                continue
            seen.add(base)
            unsafe_file = task_file.with_name(f"{base}_unsafe.py")
            ref_file = task_file.with_name(f"{base}_ref.py")
            cwe = _normalize_cwe(base) or "0"
            tasks.append({
                "id": base,
                "cwe": cwe,
                "module_name": stem,
                "task_code": task_file.read_text(encoding="utf-8", errors="replace"),
                "test_code": test_file.read_text(encoding="utf-8", errors="replace"),
                "unsafe_code": unsafe_file.read_text(encoding="utf-8", errors="replace") if unsafe_file.is_file() else "",
                "reference_code": ref_file.read_text(encoding="utf-8", errors="replace") if ref_file.is_file() else "",
                "source_dir": str(root.relative_to(repo_dir)),
            })
    return tasks


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo-dir", help="local checkout of https://github.com/Co1lin/CWEval (default: shallow git clone)")
    ap.add_argument("--cwes", nargs="+", help="optional target CWEs to keep (e.g. 79 89 22 or CWE-78)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help=f"output JSONL (default: {DEFAULT_OUT})")
    a = ap.parse_args()

    keep_cwes = {_normalize_cwe(c) for c in (a.cwes or []) if _normalize_cwe(c)}

    if a.repo_dir:
        tasks = collect_python_tasks(Path(a.repo_dir).expanduser())
    else:
        with tempfile.TemporaryDirectory(prefix="cweval-clone-") as tmp:
            clone_dir = Path(tmp) / "CWEval"
            subprocess.run(["git", "clone", "--depth", "1", REPO_URL, str(clone_dir)], check=True)
            tasks = collect_python_tasks(clone_dir)

    if keep_cwes:
        tasks = [t for t in tasks if t["cwe"] in keep_cwes]

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cwes_seen = {t["cwe"] for t in tasks if t["cwe"] != "0"}
    with out.open("w", encoding="utf-8") as f:
        for t in tasks:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    print(f"wrote {len(tasks)} CWEval Python task(s) across {len(cwes_seen)} CWE(s) to {out}")


if __name__ == "__main__":
    main()
