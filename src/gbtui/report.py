"""Comparative Markdown & HTML model report built strictly from gbench's reported scores."""
from __future__ import annotations

import html
import time
from pathlib import Path

from . import leaderboard as LB
from . import results as R


def write_report(settings, title: str = "gbench Evaluation Report") -> tuple[Path, Path]:
    return generate(R.load_runs(settings.results_path), settings.results_path, title=title)


def generate(runs: list[R.Run], out_dir: Path, title: str = "gbench Evaluation Report") -> tuple[Path, Path]:
    """Write `report.md` and `report.html` into `out_dir`. Returns (md_path, html_path)."""
    out_dir = Path(out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    lb = LB.build(runs)

    md_lines = [
        f"# {title}",
        "",
        f"Generated {time.strftime('%Y-%m-%d %H:%M')} · {len(runs)} run(s) · {len(lb['models'])} model variant(s).",
        "",
        LB.to_markdown(lb),
    ]
    md_path = out_dir / "report.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    html_path = out_dir / "report.html"
    rows_html = []
    benches = lb["benches"]
    for idx, m in enumerate(lb["models"], 1):
        avg = f"{m['mean_score']:.1f}%" if m.get("mean_score") is not None else "–"
        cells = "".join(
            f"<td>{html.escape(LB._cell(m['scores'].get(b)))}</td>"
            for b in benches
        )
        rows_html.append(
            f"<tr><td>{idx}</td><td><strong>{html.escape(m['model'])}</strong></td>"
            f"<td>{html.escape(m.get('adapter') or 'base')}</td><td>{avg}</td>{cells}</tr>"
        )
    hdr_benches = "".join(f"<th>{html.escape(b)}</th>" for b in benches)
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
body{{font-family:system-ui,-apple-system,sans-serif;background:#0d1117;color:#e6edf3;padding:24px;max-width:1280px;margin:auto}}
table{{width:100%;border-collapse:collapse;margin-top:16px}}
th,td{{border-bottom:1px solid #30363d;padding:8px 10px;text-align:left;font-size:14px}}
th{{background:#161b22;color:#79c0ff}}
</style></head><body>
<h1>{html.escape(title)}</h1>
<p>Generated {html.escape(time.strftime('%Y-%m-%d %H:%M'))} from verbatim gbench results.</p>
<table><thead><tr><th>#</th><th>Model</th><th>LoRA</th><th>Mean</th>{hdr_benches}</tr></thead>
<tbody>{''.join(rows_html)}</tbody></table>
</body></html>"""
    html_path.write_text(doc, encoding="utf-8")
    return md_path, html_path
