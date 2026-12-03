"""Leaderboard: latest verbatim `gbench` results for every (base_model, quant, LoRA adapter), ranked.

Variants with distinct quantizations (`Q4_K_M`, `Q8_0`) and LoRA adapters (`base`, custom LoRA names)
stay separate so you can compare them side by side. Benchmarks are grouped using `gbench`'s own
pillars from `catalog.load()`. Every cell displays the exact score reported by `gbench`.
"""
from __future__ import annotations

import html
import json
import time
from pathlib import Path

from . import config, results as R, theme as T
from .config import Settings


def _quant_sort_key(q: str) -> tuple[float, str]:
    bits = config.quant_bits(q)
    return (bits if bits is not None else 999.0, q)


def _adapter_sort_key(a: str) -> tuple[int, str]:
    low = (a or "").lower()
    if low in ("", "base"):
        return (0, "")
    return (1, low)


def _variant_label(base: str, fallback_model: str, quant: str, adapter: str, show_base: bool) -> str:
    ad_disp = adapter or ("base" if show_base else "")
    parts = [p for p in (quant, ad_disp) if p]
    return f"{base} ({' · '.join(parts)})" if parts else fallback_model


def build(runs: list[R.Run], comparable_only: bool = False, pillar: str = "all") -> dict:
    """Build leaderboard structure strictly from verbatim gbench scores."""
    ordered = sorted(runs, key=lambda r: r.started)  # later runs overwrite earlier ones
    any_adapter = any(r.adapter for r in ordered if r.status in ("ok", "unknown"))
    table: dict = {}

    for run in ordered:
        if run.status not in ("ok", "unknown"):
            continue
        kept = []
        for s in run.scores:
            if s.value is None:
                continue
            if comparable_only and s.kind == "eval" and s.comparable is not True:
                continue
            kept.append(s)
        if not kept:
            continue
        base = run.base_model
        quant = run.quant
        adapter = run.adapter
        key = (base.lower(), quant, adapter)
        label = _variant_label(base, run.model, quant, adapter, show_base=any_adapter)
        row = table.setdefault(
            key,
            {
                "model": label,
                "base_model": base,
                "quant": quant,
                "quant_bits": config.quant_bits(quant),
                "adapter": adapter or ("base" if any_adapter else ""),
                "raw_adapter": adapter,
                "scores": {},
                "runs": 0,
                "when": "",
                "endpoint": run.endpoint,
            },
        )
        row["runs"] += 1
        row["when"] = run.when
        for s in kept:
            row["scores"][s.name] = s

    benches_pct = sorted(
        {b for r in table.values() for b, s in r["scores"].items() if s.unit == "%"},
        key=lambda b: (b != "golden_set", b),
    )
    benches_perf = sorted({b for r in table.values() for b, s in r["scores"].items() if s.unit != "%"})
    bench_pillars: dict[str, str] = {}
    for b in benches_pct:
        sample_s = next((r["scores"][b] for r in table.values() if b in r["scores"]), None)
        bench_pillars[b] = (sample_s.pillar if sample_s and sample_s.pillar else "Other")

    pillars_present = sorted({p for p in bench_pillars.values() if p})

    rows = []
    for r in table.values():
        pct = [s.value for s in r["scores"].values() if s.unit == "%" and s.value is not None]
        r["mean_score"] = (sum(pct) / len(pct)) if pct else None
        r["gscore"] = r["mean_score"]  # alias for TUI compatibility
        r["n_bench"] = len(pct)
        r["active_score"] = r["mean_score"]
        rows.append(r)

    rows.sort(key=lambda r: (r["mean_score"] is None, -(r["mean_score"] or 0.0)))
    quants = sorted({r["quant"] for r in rows if r["quant"]}, key=_quant_sort_key)
    adapters = sorted({r["adapter"] for r in rows if r["adapter"]}, key=_adapter_sort_key) if any_adapter else []
    families = list(dict.fromkeys(r["base_model"] for r in rows))

    lb = {
        "models": rows,
        "benches": benches_pct,
        "perf": benches_perf,
        "bench_pillars": bench_pillars,
        "pillars": pillars_present,
        "pillar": "all",
        "score_label": "Mean %",
        "quants": quants,
        "adapters": adapters,
        "families": families,
        "updated": time.strftime("%Y-%m-%d %H:%M"),
    }
    return filter_pillar(lb, pillar)


def filter_pillar(lb: dict, pillar: str = "all") -> dict:
    """Filter leaderboard columns & ranking to a single gbench pillar (or 'all')."""
    pil = str(pillar or "all")
    if pil.lower() == "all":
        rows = [dict(r, active_score=r.get("mean_score")) for r in lb["models"]]
        rows.sort(key=lambda r: (r["active_score"] is None, -(r["active_score"] or 0.0)))
        return {**lb, "pillar": "all", "score_label": "Mean %", "models": rows}

    bp = lb.get("bench_pillars") or {}
    vis_benches = [b for b in lb["benches"] if bp.get(b) == pil]
    rows = []
    for r in lb["models"]:
        vals = [r["scores"][b].value for b in vis_benches if b in r["scores"] and r["scores"][b].value is not None]
        if not vals:
            continue
        rows.append(dict(r, active_score=sum(vals) / len(vals)))
    rows.sort(key=lambda r: (r["active_score"] is None, -(r["active_score"] or 0.0)))
    return {
        **lb,
        "pillar": pil,
        "score_label": f"{pil} %",
        "benches": vis_benches,
        "models": rows,
    }


def _cell(s: R.Score | None) -> str:
    if s is None or s.value is None:
        return "–"
    if s.unit == "%":
        return f"{s.value:.1f}" + (f" ({s.n})" if s.n else "")
    return f"{s.value:.2f} {s.unit}"


def _md_esc(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def to_markdown(lb: dict) -> str:
    benches = lb["benches"]
    perf = lb["perf"]
    cols = ["#", "Model", "Quant", "LoRA", lb.get("score_label", "Mean %"), *benches, *perf, "Updated"]
    lines = [
        f"# gbench Leaderboard ({lb.get('pillar', 'all')})",
        "",
        f"_Updated {lb.get('updated', '')} · Verbatim scores reported by Google DeepMind's `gbench`._",
        "",
        "| " + " | ".join(_md_esc(c) for c in cols) + " |",
        "| " + " | ".join("---" for _ in cols) + " |",
    ]
    for i, m in enumerate(lb["models"], 1):
        sc = f"**{m['active_score']:.1f}%**" if m.get("active_score") is not None else "–"
        vals = [
            str(i),
            m["model"],
            m.get("quant") or "–",
            m.get("adapter") or "base",
            sc,
            *[_cell(m["scores"].get(b)) for b in benches],
            *[_cell(m["scores"].get(p)) for p in perf],
            m.get("when") or "–",
        ]
        lines.append("| " + " | ".join(_md_esc(v) for v in vals) + " |")
    return "\n".join(lines) + "\n"


def to_json_dict(lb: dict) -> dict:
    models_out = []
    for m in lb["models"]:
        scores_out = {}
        for k, s in m["scores"].items():
            scores_out[k] = {
                "kind": s.kind,
                "name": s.name,
                "pillar": s.pillar,
                "value": s.value,
                "unit": s.unit,
                "n": s.n,
                "correct": s.correct,
                "status": s.status,
                "scaffold_id": s.scaffold_id,
            }
        models_out.append({
            "model": m["model"],
            "base_model": m["base_model"],
            "quant": m["quant"],
            "adapter": m["adapter"] or "base",
            "mean_score": round(m["mean_score"], 2) if m.get("mean_score") is not None else None,
            "runs": m["runs"],
            "when": m["when"],
            "scores": scores_out,
        })
    return {
        "updated": lb.get("updated", ""),
        "pillar": lb.get("pillar", "all"),
        "pillars": lb.get("pillars", []),
        "benches": lb.get("benches", []),
        "perf": lb.get("perf", []),
        "bench_pillars": lb.get("bench_pillars", {}),
        "quants": lb.get("quants", []),
        "adapters": lb.get("adapters", []),
        "models": models_out,
    }


def to_html(lb: dict, theme_name: str | None = None) -> str:
    """Self-contained offline interactive HTML leaderboard (filter by gbench pillar / LoRA / quant)."""
    data_json = json.dumps(to_json_dict(lb), ensure_ascii=False).replace("</", "<\\/")
    t_label = html.escape(theme_name or T.current_theme())
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>gbench Leaderboard</title>
<style>
:root {{
  --bg: #0b0f19; --card: #121826; --border: #253047;
  --text: #e6edf7; --muted: #8b9bb4; --accent: #38bdf8; --accent2: #a78bfa; --good: #34d399;
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font-family: ui-sans-serif, system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); padding: 24px; }}
.wrap {{ max-width: 1360px; margin: 0 auto; }}
header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 12px; margin-bottom: 18px; }}
h1 {{ margin: 0; font-size: 26px; background: linear-gradient(90deg, var(--accent), var(--accent2)); -webkit-background-clip: text; color: transparent; }}
.sub {{ color: var(--muted); font-size: 13px; }}
.controls {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 16px; }}
select, input {{ background: var(--card); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 7px 11px; font-size: 13px; }}
.panel {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; overflow: hidden; }}
.tbl-wrap {{ overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ padding: 10px 12px; border-bottom: 1px solid var(--border); text-align: left; font-size: 13px; white-space: nowrap; }}
th {{ background: #161f33; color: var(--accent); cursor: pointer; user-select: none; }}
tr:hover td {{ background: rgba(56,189,248,0.06); }}
.pill {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; background: rgba(167,139,250,0.16); color: var(--accent2); }}
.score {{ font-weight: 700; color: var(--good); }}
.bar {{ display: inline-block; height: 6px; border-radius: 4px; background: linear-gradient(90deg, var(--accent), var(--good)); vertical-align: middle; margin-left: 8px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>◆ gbench Leaderboard</h1>
      <div class="sub">Verbatim results from Google DeepMind's gbench · theme: {t_label} · updated <span id="upd"></span></div>
    </div>
  </header>
  <div class="controls">
    <select id="pillarSel"></select>
    <select id="adapterSel"></select>
    <input id="searchBox" placeholder="Filter model / quant / LoRA...">
  </div>
  <div class="panel"><div class="tbl-wrap" id="tblWrap"></div></div>
</div>
<script>
const DATA = {data_json};
document.getElementById("upd").textContent = DATA.updated || "";
const pillarSel = document.getElementById("pillarSel");
const adapterSel = document.getElementById("adapterSel");
const searchBox = document.getElementById("searchBox");

pillarSel.innerHTML = ['<option value="all">All gbench pillars</option>']
  .concat((DATA.pillars || []).map(p => `<option value="${{p}}">${{p}}</option>`)).join("");
adapterSel.innerHTML = ['<option value="all">All adapters (base + LoRAs)</option>']
  .concat((DATA.adapters || []).map(a => `<option value="${{a}}">${{a}}</option>`)).join("");

function render() {{
  const pil = pillarSel.value;
  const ad = adapterSel.value;
  const q = (searchBox.value || "").toLowerCase();
  const benches = (DATA.benches || []).filter(b => pil === "all" || (DATA.bench_pillars || {{}})[b] === pil);
  const perf = DATA.perf || [];
  let rows = (DATA.models || []).filter(m => {{
    if (ad !== "all" && (m.adapter || "base") !== ad) return false;
    if (q && !(m.model + " " + (m.quant || "") + " " + (m.adapter || "")).toLowerCase().includes(q)) return false;
    return true;
  }}).map(m => {{
    const vals = benches.map(b => m.scores[b] && m.scores[b].value).filter(v => typeof v === "number");
    const avg = vals.length ? vals.reduce((a,b) => a+b, 0) / vals.length : null;
    return {{ ...m, _avg: avg }};
  }}).sort((a,b) => (b._avg ?? -1) - (a._avg ?? -1));

  const ths = ["#", "Model", "Quant", "LoRA", pil === "all" ? "Mean %" : pil + " %", ...benches, ...perf, "Updated"]
    .map(c => `<th>${{c}}</th>`).join("");
  const trs = rows.map((m, i) => {{
    const avg = m._avg != null ? `<span class="score">${{m._avg.toFixed(1)}}%</span><span class="bar" style="width:${{Math.round(m._avg * 0.7)}}px"></span>` : "–";
    const bCells = benches.map(b => {{
      const s = m.scores[b];
      return `<td>${{s && s.value != null ? s.value.toFixed(1) + (s.n ? ` (${{s.n}})` : "") : "–"}}</td>`;
    }}).join("");
    const pCells = perf.map(p => {{
      const s = m.scores[p];
      return `<td>${{s && s.value != null ? s.value.toFixed(2) + " " + (s.unit || "") : "–"}}</td>`;
    }}).join("");
    return `<tr><td>${{i + 1}}</td><td><strong>${{m.model}}</strong></td><td>${{m.quant || "–"}}</td><td><span class="pill">${{m.adapter || "base"}}</span></td><td>${{avg}}</td>${{bCells}}${{pCells}}<td>${{m.when || "–"}}</td></tr>`;
  }}).join("");
  document.getElementById("tblWrap").innerHTML = `<table><thead><tr>${{ths}}</tr></thead><tbody>${{trs}}</tbody></table>`;
}}
pillarSel.onchange = render;
adapterSel.onchange = render;
searchBox.oninput = render;
render();
</script>
</body>
</html>
"""


def paths(settings: Settings) -> dict[str, Path]:
    out = settings.results_path
    return {"md": out / "leaderboard.md", "json": out / "leaderboard.json", "html": out / "leaderboard.html"}


def write(settings: Settings, comparable_only: bool = False, pillar: str = "all") -> tuple[Path, Path, Path]:
    return write_files(R.load_runs(settings.results_path), settings, comparable_only=comparable_only, pillar=pillar)


def write_files(runs: list[R.Run], settings: Settings, comparable_only: bool = False,
                pillar: str = "all") -> tuple[Path, Path, Path]:
    """Write `leaderboard.md`, `leaderboard.json`, and `leaderboard.html` into `settings.results_path`."""
    out = settings.results_path
    out.mkdir(parents=True, exist_ok=True)
    lb = build(runs, comparable_only=comparable_only, pillar=pillar)
    md_p = out / "leaderboard.md"
    json_p = out / "leaderboard.json"
    html_p = out / "leaderboard.html"
    md_p.write_text(to_markdown(lb), encoding="utf-8")
    json_p.write_text(json.dumps(to_json_dict(lb), indent=2, ensure_ascii=False), encoding="utf-8")
    html_p.write_text(to_html(lb, theme_name=settings.theme), encoding="utf-8")
    return md_p, json_p, html_p
