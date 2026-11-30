#!/usr/bin/env python3
"""Generate controlled CWE-bench variant directories (+1 level up across MITRE views) via `cwe-explorer`.

Clones (or reads a local checkout of) `collinear-ai/cwe-bench` and builds one lightweight Harbor task
directory per experimental condition, hardlinking `environment/`, `tests/`, `solution/`, and `task.toml`
(~0 extra disk space while keeping every path contained inside each task dir for Harbor's path-safety
validation) while rewriting only `instruction.md` with a neutral, controlled hint block:

  - `baseline`  : unmodified `instruction.md` (no CWE hint)
  - `exact`     : exact CWE (`CWE-<N> — <Name>`)
  - `v1000_up1` : +1 level up (`ChildOf` parent) in MITRE View 1000 (Research Concepts)
  - `v1003_up1` : +1 level up in MITRE View 1003 (NVD Simplified Mapping)
  - `v699_up1`  : +1 level up in MITRE View 699 (Software Development Concepts)
  - `owasp`     : mapped category in OWASP Top Ten (featured OWASP view in `cwe-explorer`)

Usage:
    uv run --with cwe-explorer python3 docs/cwe-experiment/prepare_variants.py
    uv run --with cwe-explorer python3 docs/cwe-experiment/prepare_variants.py --common-only --cwes web
    uv run --with cwe-explorer python3 docs/cwe-experiment/prepare_variants.py --source-dir /path/to/cwe-bench
"""
from __future__ import annotations

import argparse
import base64
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from gbtui import harbor_runner  # noqa: E402

ALL_CONDITIONS: tuple[str, ...] = ("baseline", "exact", "v1000_up1", "v1003_up1", "v699_up1", "owasp")

DEFAULT_OUT = Path.home() / ".cache" / "gbench-tui" / "cwe-experiment" / "variants"
DEFAULT_SRC = Path.home() / ".cache" / "gbench-tui" / "cwe-experiment" / "cwe-bench-src"


def _extract_cwe_num(task_name: str) -> int | None:
    cid = harbor_runner.extract_cwe_from_task(task_name)
    if not cid:
        return None
    return int(cid.split("-", 1)[1])


def _parent_one_level_up(h: Any, cid: int, view_id: int) -> tuple[int, str] | None:
    """Returns `(parent_id, parent_display_name)` one level above `cid` in `h` (excluding the view root)."""
    try:
        lin = h.primary_lineage(cid)
    except Exception:  # noqa: BLE001
        return None
    nodes = [int(x) for x in lin if int(x) != int(view_id)]
    if len(nodes) < 2:
        return None
    parent_id = nodes[-2]
    try:
        name = str(h.display_name(parent_id))
    except Exception:  # noqa: BLE001
        name = f"CWE-{parent_id}"
    return parent_id, name


class CweHintResolver:
    """Resolves +1-level-up CWE hints across MITRE Views 1000, 1003, 699 and OWASP using `cwe-explorer`."""

    def __init__(self, catalog: dict | None = None):
        from cwe_explorer.data import load_catalog  # noqa: PLC0415
        from cwe_explorer.hierarchy import Hierarchy  # noqa: PLC0415

        cat = catalog if catalog is not None else load_catalog()
        self.h1000 = Hierarchy(cat, view=1000)
        self.h1003 = Hierarchy(cat, view=1003)
        self.h699 = Hierarchy(cat, view=699)
        owasp_vid = int(self.h1000.featured_views().get("owasp", 1450))
        self.owasp_vid = owasp_vid
        self.howasp = Hierarchy(cat, view=owasp_vid)

    def resolve(self, cid: int, condition: str) -> dict[str, Any] | None:
        """Returns hint metadata dict `{'id', 'name', 'view_label', 'text'}` or None if unmapped/baseline."""
        if condition == "baseline":
            return {"id": None, "name": "", "view_label": "Baseline (no CWE hint)", "text": ""}
        if condition == "exact":
            try:
                name = str(self.h1000.display_name(cid))
            except Exception:  # noqa: BLE001
                return None
            return {
                "id": f"CWE-{cid}",
                "name": name,
                "view_label": "Exact CWE",
                "text": f"Security audit scope hint (Exact CWE): CWE-{cid} — {name}.",
            }
        view_map = {
            "v1000_up1": (self.h1000, 1000, "MITRE View 1000 · Research Concepts, +1 level"),
            "v1003_up1": (self.h1003, 1003, "MITRE View 1003 · NVD Simplified Mapping, +1 level"),
            "v699_up1": (self.h699, 699, "MITRE View 699 · Software Development, +1 level"),
            "owasp": (self.howasp, self.owasp_vid, f"OWASP Top Ten · View {self.owasp_vid}"),
        }
        if condition not in view_map:
            raise ValueError(f"Unknown condition {condition!r}")
        h, vid, vlabel = view_map[condition]
        res = _parent_one_level_up(h, cid, vid)
        if not res:
            return None
        pid, pname = res
        return {
            "id": f"CWE-{pid}",
            "name": pname,
            "view_label": vlabel,
            "text": f"Security audit scope hint ({vlabel}): CWE-{pid} — {pname}.",
        }


def inject_hint(original_md: str, hint_text: str) -> str:
    """Appends a uniform, neutral hint block at the end of `instruction.md`."""
    base = original_md.rstrip()
    if not hint_text.strip():
        return base + "\n"
    return f"{base}\n\n---\n{hint_text.strip()}\n"


def clone_cwe_bench(dest: Path) -> Path:
    """Clones `collinear-ai/cwe-bench` using HF Basic Auth from `~/.cache/huggingface/token` or `HF_TOKEN`."""
    if dest.is_dir() and any(dest.rglob("instruction.md")):
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tok = harbor_runner._read_hf_token()
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if tok:
        b64 = base64.b64encode(f"hf:{tok}".encode()).decode()
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.https://huggingface.co/.extraheader"
        env["GIT_CONFIG_VALUE_0"] = f"Authorization: Basic {b64}"
    subprocess.run(
        ["git", "clone", "--depth", "1", harbor_runner.CWE_BENCH_REPO, str(dest)],
        env=env, check=True,
    )
    return dest


def find_task_dirs(source_root: Path) -> list[Path]:
    """Finds all Harbor task directories (folders containing `instruction.md` and a CWE in their name)."""
    found: list[Path] = []
    for inst in sorted(source_root.rglob("instruction.md")):
        tdir = inst.parent
        if _extract_cwe_num(tdir.name) is not None:
            found.append(tdir)
    return found


def _link_or_copy(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> str:
    """Hardlinks a file (~0 extra disk space, stays inside task_dir for Harbor path-safety checks),
    falling back to `shutil.copy2` across filesystems or when hardlinks are unavailable."""
    try:
        os.link(src, dst)
        return os.fspath(dst)
    except OSError:
        return shutil.copy2(src, dst)


def build_variants(
    source_root: Path,
    out_root: Path,
    resolver: Any,
    conditions: list[str] | tuple[str, ...] = ALL_CONDITIONS,
    cwes: list[str] | None = None,
    task_globs: list[str] | None = None,
    common_only: bool = False,
) -> dict[str, Any]:
    """Generates hardlinked Harbor variant folders under `out_root` and returns the experiment manifest."""
    keep_cwes = set(harbor_runner.expand_cwe_targets(cwes)) if cwes else set()
    task_dirs = find_task_dirs(source_root)

    selected: list[tuple[Path, int]] = []
    for td in task_dirs:
        cnum = _extract_cwe_num(td.name)
        if cnum is None:
            continue
        if keep_cwes and f"CWE-{cnum}" not in keep_cwes:
            continue
        if task_globs and not any(fnmatch.fnmatch(td.name, pat) for pat in task_globs):
            continue
        selected.append((td, cnum))

    # Resolve hints for all (task, condition) pairs
    resolved_map: dict[str, dict[str, dict[str, Any] | None]] = {}
    for td, cnum in selected:
        resolved_map[td.name] = {cond: resolver.resolve(cnum, cond) for cond in conditions}

    if common_only:
        non_base = [c for c in conditions if c != "baseline"]
        selected = [
            (td, cnum) for td, cnum in selected
            if all(resolved_map[td.name].get(c) is not None for c in non_base)
        ]

    out_root.mkdir(parents=True, exist_ok=True)
    condition_dirs: dict[str, str] = {}
    coverage: dict[str, int] = {c: 0 for c in conditions}

    for cond in conditions:
        cdir = out_root / f"cwe-bench-{cond}"
        if cdir.exists():
            shutil.rmtree(cdir)
        cdir.mkdir(parents=True, exist_ok=True)
        condition_dirs[cond] = str(cdir)

        for td, _cnum in selected:
            hint_info = resolved_map[td.name].get(cond)
            if hint_info is None:
                continue  # skip unmapped task in this view when not --common-only
            coverage[cond] += 1
            dst_task = cdir / td.name
            dst_task.mkdir(parents=True, exist_ok=True)
            for child in td.iterdir():
                target = dst_task / child.name
                if child.name == "instruction.md":
                    orig = child.read_text(encoding="utf-8", errors="replace")
                    target.write_text(inject_hint(orig, hint_info["text"]), encoding="utf-8")
                elif child.is_dir() and not child.is_symlink():
                    shutil.copytree(child, target, symlinks=True, copy_function=_link_or_copy)
                elif child.is_symlink():
                    os.symlink(os.readlink(child), target)
                else:
                    _link_or_copy(child, target)

    manifest = {
        "source_root": str(source_root),
        "out_root": str(out_root),
        "conditions": list(conditions),
        "condition_dirs": condition_dirs,
        "common_only": common_only,
        "total_tasks": len(selected),
        "coverage": coverage,
        "tasks": {
            td.name: {
                "cwe": f"CWE-{cnum}",
                "hints": {
                    cond: (
                        {"id": h["id"], "name": h["name"], "view_label": h["view_label"]}
                        if h else None
                    )
                    for cond, h in resolved_map[td.name].items()
                },
            }
            for td, cnum in selected
        },
    }
    (out_root / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source-dir", help=f"local checkout of collinear-ai/cwe-bench (default: auto-clone to {DEFAULT_SRC})")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help=f"output directory for variant folders (default: {DEFAULT_OUT})")
    ap.add_argument("--conditions", nargs="+", default=list(ALL_CONDITIONS), choices=list(ALL_CONDITIONS),
                    help="experimental conditions to build")
    ap.add_argument("--cwes", nargs="+", help="optional target CWEs or groups (e.g. 79 89 22, web, injection)")
    ap.add_argument("--tasks", nargs="+", help="optional task name globs (e.g. 'python-*')")
    ap.add_argument("--common-only", action="store_true",
                    help="keep only tasks that have a valid +1-level mapping across EVERY selected view")
    a = ap.parse_args()

    src = Path(a.source_dir).expanduser() if a.source_dir else clone_cwe_bench(DEFAULT_SRC)
    resolver = CweHintResolver()
    manifest = build_variants(
        source_root=src,
        out_root=Path(a.out).expanduser(),
        resolver=resolver,
        conditions=a.conditions,
        cwes=a.cwes,
        task_globs=a.tasks,
        common_only=a.common_only,
    )
    print(f"Prepared {manifest['total_tasks']} task(s) in {manifest['out_root']}")
    for cond in manifest["conditions"]:
        print(f"  {cond:<12} {manifest['coverage'][cond]:>3} tasks -> {manifest['condition_dirs'][cond]}")
    print(f"Manifest: {Path(manifest['out_root']) / 'manifest.json'}")


if __name__ == "__main__":
    main()
