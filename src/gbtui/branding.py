"""Branding helpers for embedding the official `gbench-tui` logo in offline HTML dashboards & docs."""
from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

_ASSETS = Path(__file__).resolve().parent / "assets"


def logo_path(*, small: bool = False) -> Path | None:
    """Return path to the bundled `logo-tui.png` (or compact 360px variant)."""
    cands = (
        [_ASSETS / "logo-tui-sm.png", _ASSETS / "logo-tui.png"]
        if small
        else [_ASSETS / "logo-tui.png", _ASSETS / "logo-tui-sm.png"]
    )
    for p in cands:
        if p.is_file():
            return p
    return None


def db_schema_path() -> Path | None:
    """Return path to the bundled relational schema diagram `db-schema.png`."""
    p = _ASSETS / "db-schema.png"
    return p if p.is_file() else None


@lru_cache(maxsize=2)
def logo_data_uri(*, small: bool = True) -> str:
    """Return a `data:image/png;base64,...` URI for zero-dependency single-file HTML dashboards."""
    p = logo_path(small=small)
    if not p:
        return ""
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b64}"
