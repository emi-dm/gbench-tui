"""Allow launching gbench-tui via `python -m gbtui`."""
from __future__ import annotations

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
