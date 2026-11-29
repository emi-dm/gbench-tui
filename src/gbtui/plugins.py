"""Custom benchmarks: gbench evaluation plugins (docs/evals/plugins.md in gbench) made visible to gbench-tui.

A plugin is a `.py` file defining `run_<name>(model_name, base_url, concurrency, enable_thinking=False, **kwargs)`
(or a module-level `SUITES = {"name": fn}`); gbench registers `<name>` as an `--evals` target. gbench-tui looks for
plugins in:

  - `~/.config/gbench-tui/plugins/` (created on demand; drop a file or a folder there),
  - every folder listed in `Settings.plugin_dirs` (config.json, `gbt plugins --add DIR`),
  - `GBTUI_PLUGINS` (folders separated by `:`).

Each folder is bind-mounted **read-only** into the run's container at `/plugins/<i>` and handed to gbench with
`--eval-plugins-dir`, so plugin code, like gbench itself, only ever runs inside the hardened Docker sandbox. On the
host the files are only *parsed* (never imported) to list their suites in the Suites screen and in `gbt plugins`.
"""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path

from .config import config_dir

CONTAINER_ROOT = "/plugins"


def default_dir() -> Path:
    return config_dir() / "plugins"


def _skip(p: Path, root: Path) -> bool:
    """gbench's own discovery rules: no `_*`, `.*`, `test_*`, `dataset_utils.py`, nor dirs starting with `.`/`__`."""
    rel = p.relative_to(root)
    if any(part.startswith((".", "__")) for part in rel.parts[:-1]):
        return True
    return p.name.startswith(("_", ".", "test_")) or p.name == "dataset_utils.py"


def dirs(extra: list | None = None) -> list[Path]:
    """Existing plugin folders (deduplicated, resolved). `extra` defaults to the saved `Settings.plugin_dirs`."""
    if extra is None:
        try:
            from .config import load
            extra = list(load().plugin_dirs or [])
        except Exception:                                  # noqa: BLE001 - a broken config never breaks a run
            extra = []
    cands = [default_dir(), *(Path(str(d)).expanduser() for d in extra)]
    cands += [Path(p).expanduser() for p in os.environ.get("GBTUI_PLUGINS", "").split(os.pathsep) if p.strip()]
    out: list[Path] = []
    for c in cands:
        try:
            r = c.resolve()
        except OSError:
            continue
        if r.is_dir() and r not in out and any(files(r)):
            out.append(r)
    return out


def files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py") if p.is_file() and not _skip(p, root))


def mounts(plugin_dirs: list[Path] | None = None) -> list[tuple[str, str]]:
    """(host folder, container path) pairs, mounted read-only."""
    return [(str(d), f"{CONTAINER_ROOT}/{i}") for i, d in enumerate(plugin_dirs if plugin_dirs is not None else dirs())]


def container_dirs(plugin_dirs: list[Path] | None = None) -> list[str]:
    return [c for _h, c in mounts(plugin_dirs)]


def _first_line(doc: str | None) -> str:
    return (doc or "").strip().split("\n\n")[0].replace("\n", " ").strip()


def parse(path: Path) -> list[dict]:
    """Suites a plugin file registers, read with `ast` (the file is never executed on the host)."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, ValueError):
        return []
    pillar = ""
    funcs: dict[str, ast.FunctionDef] = {}
    names: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            tgt = node.targets[0].id
            if tgt in ("PILLAR", "PILLAR_TITLE") and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                pillar = node.value.value
            elif tgt == "SUITES" and isinstance(node.value, ast.Dict):
                names += [k.value.lower() for k in node.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs[node.name] = node
            if node.name.startswith("run_") and len(node.name) > 4:
                names.append(node.name[4:].lower())
    pillar = re.sub(r"^\d+\.\s*", "", pillar).strip() or "Other evaluations"
    mod_doc = ast.get_docstring(tree) or ""
    out = []
    for n in dict.fromkeys(names):
        fn = funcs.get(f"run_{n}")
        desc = _first_line(ast.get_docstring(fn) if fn else "") or _first_line(mod_doc)
        out.append({"name": n, "pillar": f"Custom · {pillar.title() if pillar.isupper() else pillar}",
                    "title": n, "description": desc, "tools": False, "named_only": False, "plugin": True,
                    "file": str(path), "doc": mod_doc})
    return out


def suites(plugin_dirs: list[Path] | None = None) -> list[dict]:
    seen: dict[str, dict] = {}
    for root in plugin_dirs if plugin_dirs is not None else dirs():
        for f in files(root):
            for s in parse(f):
                seen.setdefault(s["name"], s)
    return list(seen.values())
