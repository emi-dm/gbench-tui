"""Leaderboard: latest verbatim `gbench` results for every (base_model, quant, LoRA adapter), ranked.

Variants with distinct quantizations (`Q4_K_M`, `Q8_0`) and LoRA adapters (`base`, custom LoRA names)
stay separate so you can compare them side by side. Benchmarks are grouped using `gbench`'s own
pillars from `catalog.load()`. Every cell, radar vertex, and scatter point displays the exact score
reported by `gbench`.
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


def _mem_gib_for_endpoint(ep: dict) -> float | None:
    if not isinstance(ep, dict):
        return None
    if isinstance(ep.get("est_mem_gb"), (int, float)) and ep["est_mem_gb"] > 0:
        return round(float(ep["est_mem_gb"]), 2)
    gguf = ep.get("gguf")
    if gguf:
        try:
            gp = Path(str(gguf)).expanduser()
            if gp.is_file():
                total = gp.stat().st_size
                lora = ep.get("lora")
                if lora:
                    lp = Path(str(lora)).expanduser()
                    if lp.is_file():
                        total += lp.stat().st_size
                return round(total / (1024 ** 3), 2)
        except OSError:
            pass
    return None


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
                "est_mem_gb": None,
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
        mem_gb = _mem_gib_for_endpoint(run.endpoint)
        if mem_gb is not None:
            row["est_mem_gb"] = mem_gb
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
        r["gscore"] = r["mean_score"]
        r["n_bench"] = len(pct)
        r["active_score"] = r["mean_score"]
        # Per-pillar means (strictly over official gbench pillars)
        p_scores: dict[str, float] = {}
        for p in pillars_present:
            p_vals = [
                r["scores"][b].value
                for b in benches_pct
                if bench_pillars.get(b) == p and b in r["scores"] and r["scores"][b].value is not None
            ]
            if p_vals:
                p_scores[p] = round(sum(p_vals) / len(p_vals), 2)
        r["pillar_scores"] = p_scores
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
    cols = ["#", "Model", "Quant", "LoRA", "Mem (GiB)", lb.get("score_label", "Mean %"), *benches, *perf, "Updated"]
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
        mem = f"{m['est_mem_gb']:.2f}" if m.get("est_mem_gb") is not None else "–"
        vals = [
            str(i),
            m["model"],
            m.get("quant") or "–",
            m.get("adapter") or "base",
            mem,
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
            "quant_bits": m.get("quant_bits"),
            "est_mem_gb": m.get("est_mem_gb"),
            "adapter": m["adapter"] or "base",
            "is_lora": bool(m.get("raw_adapter")),
            "mean_score": round(m["mean_score"], 2) if m.get("mean_score") is not None else None,
            "pillar_scores": m.get("pillar_scores") or {},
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
    """Self-contained offline interactive HTML dashboard with Radar Chart, Scatter/Dot Plot (Pareto) & sortable table."""
    data_json = json.dumps(to_json_dict(lb), ensure_ascii=False).replace("</", "<\\/")
    t_label = html.escape(theme_name or T.current_theme())
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>gbench Leaderboard &amp; Analytics</title>
<style>
:root {{
  --bg: #070a12; --bg2: #0d1322; --card: rgba(17, 24, 42, 0.82); --card2: rgba(24, 34, 58, 0.9);
  --border: rgba(148, 163, 184, 0.16); --border-hi: rgba(56, 189, 248, 0.45);
  --text: #f1f5f9; --muted: #94a3b8; --accent: #38bdf8; --accent2: #a78bfa; --pink: #f472b6;
  --good: #34d399; --warn: #fbbf24; --bad: #fb7185; --shadow: 0 14px 36px rgba(2, 6, 23, 0.45);
}}
body.light {{
  --bg: #f1f5f9; --bg2: #ffffff; --card: rgba(255, 255, 255, 0.92); --card2: #f8fafc;
  --border: rgba(15, 23, 42, 0.11); --border-hi: rgba(2, 132, 199, 0.45);
  --text: #0f172a; --muted: #475569; --accent: #0284c7; --accent2: #7c3aed; --pink: #db2777;
  --good: #059669; --warn: #d97706; --bad: #e11d48; --shadow: 0 10px 28px rgba(15, 23, 42, 0.08);
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; font-family: "Inter", ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, sans-serif;
  background:
    radial-gradient(900px circle at 10% -5%, rgba(56, 189, 248, 0.14), transparent 55%),
    radial-gradient(800px circle at 92% 0%, rgba(167, 139, 250, 0.13), transparent 52%),
    radial-gradient(600px circle at 50% 100%, rgba(244, 114, 182, 0.07), transparent 60%),
    var(--bg);
  color: var(--text); padding: 20px 24px 48px; min-height: 100vh;
  font-variant-numeric: tabular-nums; transition: background 0.25s ease, color 0.25s ease;
}}
.wrap {{ max-width: 1460px; margin: 0 auto; }}
.topbar {{
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 14px;
  padding: 14px 20px; margin-bottom: 20px; border-radius: 16px;
  background: var(--card); border: 1px solid var(--border); box-shadow: var(--shadow);
  backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
}}
.brand {{ display: flex; flex-direction: column; gap: 3px; }}
h1 {{
  margin: 0; font-size: 24px; font-weight: 800; letter-spacing: -0.025em;
  background: linear-gradient(95deg, var(--accent), var(--accent2) 55%, var(--pink));
  -webkit-background-clip: text; color: transparent;
}}
.sub {{ color: var(--muted); font-size: 12.5px; }}
.sub code {{ background: var(--card2); padding: 1px 6px; border-radius: 5px; font-size: 11.5px; color: var(--accent); }}
.nav-actions {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
.nav-pill {{
  text-decoration: none; color: var(--muted); font-size: 13px; font-weight: 600;
  padding: 7px 13px; border-radius: 999px; border: 1px solid var(--border); background: var(--card2);
  transition: all 0.18s ease;
}}
.nav-pill:hover {{ color: var(--text); border-color: var(--border-hi); transform: translateY(-1px); }}
.nav-pill.active {{
  color: #070a12; border-color: transparent;
  background: linear-gradient(95deg, var(--accent), var(--accent2));
}}
.kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 18px; }}
.kpi {{
  background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 16px 18px;
  box-shadow: var(--shadow); backdrop-filter: blur(12px); transition: transform 0.18s ease, border-color 0.18s ease;
  position: relative; overflow: hidden;
}}
.kpi::before {{
  content: ""; position: absolute; top: 0; left: 0; right: 0; height: 2px;
  background: linear-gradient(90deg, var(--accent), var(--accent2), transparent); opacity: 0.7;
}}
.kpi:hover {{ transform: translateY(-2px); border-color: var(--border-hi); }}
.kpi .lbl {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.09em; color: var(--muted); }}
.kpi .val {{ font-size: 26px; font-weight: 800; margin-top: 6px; letter-spacing: -0.02em; color: var(--text); }}
.kpi .val.good {{ color: var(--good); }}
.controls {{
  display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 18px;
  padding: 12px 14px; border-radius: 12px; background: var(--card); border: 1px solid var(--border);
}}
select, input, button {{
  background: var(--card2); color: var(--text); border: 1px solid var(--border);
  border-radius: 9px; padding: 8px 12px; font-size: 13px; outline: none;
  transition: border-color 0.16s, box-shadow 0.16s, transform 0.16s;
}}
select:hover, input:hover, button:hover {{ border-color: var(--border-hi); }}
select:focus, input:focus {{ border-color: var(--accent); box-shadow: 0 0 0 3px rgba(56, 189, 248, 0.15); }}
input {{ min-width: 220px; flex: 1 1 220px; max-width: 340px; }}
button {{ cursor: pointer; font-weight: 600; }}
.charts-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); gap: 16px; margin-bottom: 18px; }}
.panel {{
  background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 18px 20px;
  box-shadow: var(--shadow); backdrop-filter: blur(12px); overflow: hidden;
}}
.panel-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 12px; }}
.panel-title {{ font-size: 15.5px; font-weight: 700; letter-spacing: -0.01em; display: flex; align-items: center; gap: 8px; }}
.panel-sub {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
.chart-controls {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
.chart-controls select {{ padding: 5px 9px; font-size: 12px; }}
.legend {{ display: flex; flex-wrap: wrap; gap: 7px; margin-top: 10px; }}
.chip {{
  display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px;
  font-size: 12px; font-weight: 500; background: var(--card2); border: 1px solid var(--border);
  cursor: pointer; user-select: none; transition: all 0.15s ease;
}}
.chip:hover {{ border-color: var(--border-hi); transform: translateY(-1px); }}
.chip.off {{ opacity: 0.34; text-decoration: line-through; }}
.chip .dot {{ width: 9px; height: 9px; border-radius: 50%; display: inline-block; }}
.svg-box {{ width: 100%; display: flex; justify-content: center; align-items: center; min-height: 335px; }}
svg {{ width: 100%; height: auto; max-height: 365px; overflow: visible; }}
svg circle, svg polygon {{ transition: transform 0.15s ease, fill-opacity 0.15s ease; transform-box: fill-box; transform-origin: center; }}
svg circle[data-tip]:hover, svg polygon[data-tip]:hover {{ transform: scale(1.35); }}
.tbl-wrap {{ overflow-x: auto; border-radius: 10px; border: 1px solid var(--border); }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ padding: 11px 14px; border-bottom: 1px solid var(--border); text-align: left; font-size: 13px; white-space: nowrap; }}
th {{
  background: var(--card2); color: var(--accent); font-size: 11.5px; text-transform: uppercase;
  letter-spacing: 0.06em; cursor: pointer; user-select: none; position: sticky; top: 0; z-index: 2;
}}
th:hover {{ color: var(--text); }}
tbody tr {{ transition: background 0.12s ease; }}
tbody tr:hover td {{ background: rgba(56, 189, 248, 0.07); }}
tbody tr:last-child td {{ border-bottom: none; }}
.rank {{
  display: inline-flex; align-items: center; justify-content: center; width: 24px; height: 24px;
  border-radius: 7px; font-weight: 800; font-size: 12px; background: var(--card2); color: var(--muted);
}}
.rank.r1 {{ background: linear-gradient(135deg, #fde047, #f59e0b); color: #1e1b0a; }}
.rank.r2 {{ background: linear-gradient(135deg, #e2e8f0, #94a3b8); color: #0f172a; }}
.rank.r3 {{ background: linear-gradient(135deg, #fdba74, #ea580c); color: #1f0d04; }}
.pill {{
  display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 600;
  background: rgba(167, 139, 250, 0.14); color: var(--accent2); border: 1px solid rgba(167, 139, 250, 0.22);
}}
.pill.lora {{ background: rgba(244, 114, 182, 0.16); color: var(--pink); border-color: rgba(244, 114, 182, 0.28); }}
.score {{ font-weight: 800; color: var(--good); }}
.bar-track {{
  display: inline-block; width: 68px; height: 6px; border-radius: 999px; background: var(--card2);
  vertical-align: middle; margin-left: 8px; overflow: hidden;
}}
.bar {{ display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--accent), var(--good)); }}
.tooltip {{
  position: fixed; pointer-events: none; z-index: 999; display: none;
  background: rgba(7, 10, 18, 0.96); color: #f1f5f9; border: 1px solid var(--accent);
  border-radius: 11px; padding: 10px 13px; font-size: 12px; line-height: 1.5;
  box-shadow: 0 14px 36px rgba(0, 0, 0, 0.55); max-width: 310px; backdrop-filter: blur(8px);
}}
@media (max-width: 640px) {{
  body {{ padding: 12px; }}
  .charts-grid {{ grid-template-columns: 1fr; }}
}}
</style>
</head>
<body>
<div class="wrap">
  <header class="topbar">
    <div class="brand">
      <h1>◆ gbench Leaderboard &amp; Analytics</h1>
      <div class="sub">Verbatim results from Google DeepMind's <code>gbench</code> · theme: {t_label} · updated <span id="upd"></span></div>
    </div>
    <nav class="nav-actions">
      <a class="nav-pill active" href="leaderboard.html">★ Leaderboard</a>
      <a class="nav-pill" href="results.html">≡ Results &amp; Traces</a>
      <button id="modeBtn" type="button">◐ Light / Dark</button>
    </nav>
  </header>

  <section class="kpis" id="kpis"></section>

  <div class="controls">
    <select id="pillarSel"></select>
    <select id="adapterSel"></select>
    <input id="searchBox" placeholder="Filter model / quant / LoRA...">
  </div>

  <section class="charts-grid">
    <div class="panel">
      <div class="panel-head">
        <div>
          <div class="panel-title">◈ Radar Chart (Multi-Axis Profile)</div>
          <div class="panel-sub">Click legend chips to toggle models / LoRAs · verbatim gbench %</div>
        </div>
        <div class="chart-controls">
          <select id="radarMode">
            <option value="benches">Axes: Benchmarks</option>
            <option value="pillars">Axes: gbench Pillars</option>
          </select>
        </div>
      </div>
      <div class="svg-box" id="radarBox"></div>
      <div class="legend" id="radarLegend"></div>
    </div>

    <div class="panel">
      <div class="panel-head">
        <div>
          <div class="panel-title">◉ Scatter / Dot Plot &amp; Pareto Frontier</div>
          <div class="panel-sub">● Base model · ◆ LoRA variant · hover points for exact metrics</div>
        </div>
        <div class="chart-controls">
          <select id="scatterX"></select>
          <select id="scatterY"></select>
          <label style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:4px">
            <input type="checkbox" id="paretoToggle" checked> Pareto
          </label>
        </div>
      </div>
      <div class="svg-box" id="scatterBox"></div>
      <div class="legend" id="scatterLegend"></div>
    </div>
  </section>

  <section class="panel">
    <div class="panel-head">
      <div class="panel-title">★ Rankings Table (click any column header to sort)</div>
      <div class="panel-sub" id="tableCount"></div>
    </div>
    <div class="tbl-wrap" id="tblWrap"></div>
  </section>
</div>
<div class="tooltip" id="tip"></div>

<script>
const DATA = {data_json};
const COLORS = ["#38bdf8", "#f472b6", "#34d399", "#fbbf24", "#a78bfa", "#fb7185", "#2dd4bf", "#60a5fa", "#f97316", "#c084fc"];
const $ = id => document.getElementById(id);
const tip = $("tip");
let sortCol = "_avg", sortDir = -1;
const hiddenModels = new Set();

$("upd").textContent = DATA.updated || "";
$("modeBtn").onclick = () => document.body.classList.toggle("light");

function showTip(ev, htmlTxt) {{
  tip.innerHTML = htmlTxt;
  tip.style.display = "block";
  const x = Math.min(window.innerWidth - 310, ev.clientX + 14);
  const y = Math.min(window.innerHeight - 120, ev.clientY + 14);
  tip.style.left = Math.max(8, x) + "px";
  tip.style.top = Math.max(8, y) + "px";
}}
function hideTip() {{ tip.style.display = "none"; }}

function initSelectors() {{
  $("pillarSel").innerHTML = ['<option value="all">All gbench pillars</option>']
    .concat((DATA.pillars || []).map(p => `<option value="${{p}}">${{p}}</option>`)).join("");
  $("adapterSel").innerHTML = ['<option value="all">All adapters (base + LoRAs)</option>']
    .concat((DATA.adapters || []).map(a => `<option value="${{a}}">${{a}}</option>`)).join("");

  const xOpts = [];
  if (DATA.models.some(m => m.est_mem_gb != null)) xOpts.push(["est_mem_gb", "X: Memory (GiB · hf-mem/GGUF)", false]);
  for (const p of (DATA.perf || [])) {{
    const higherBetter = p.toLowerCase().includes("tok/s") || p.toLowerCase().includes("req/s");
    xOpts.push(["perf:" + p, "X: " + p, higherBetter]);
  }}
  if (DATA.models.some(m => m.quant_bits != null)) xOpts.push(["quant_bits", "X: Quant (bpw)", false]);
  xOpts.push(["rank", "X: Model Rank (dot plot)", false]);
  $("scatterX").innerHTML = xOpts.map(([v, l, hb]) => `<option value="${{v}}" data-hb="${{hb ? 1 : 0}}">${{l}}</option>`).join("");

  const yOpts = [["_avg", "Y: Mean %"]].concat((DATA.benches || []).map(b => ["bench:" + b, "Y: " + b]));
  $("scatterY").innerHTML = yOpts.map(([v, l]) => `<option value="${{v}}">${{l}}</option>`).join("");
}}

function activeBenches() {{
  const pil = $("pillarSel").value;
  return (DATA.benches || []).filter(b => pil === "all" || (DATA.bench_pillars || {{}})[b] === pil);
}}

function filteredModels() {{
  const ad = $("adapterSel").value;
  const q = ($("searchBox").value || "").toLowerCase();
  const benches = activeBenches();
  return (DATA.models || []).filter(m => {{
    if (ad !== "all" && (m.adapter || "base") !== ad) return false;
    if (q && !(m.model + " " + (m.quant || "") + " " + (m.adapter || "")).toLowerCase().includes(q)) return false;
    return true;
  }}).map((m, idx) => {{
    const vals = benches.map(b => m.scores[b] && m.scores[b].value).filter(v => typeof v === "number");
    const avg = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
    return {{ ...m, _avg: avg, _color: COLORS[idx % COLORS.length] }};
  }});
}}

function renderKpis(rows, benches) {{
  const sorted = [...rows].sort((a, b) => (b._avg ?? -1) - (a._avg ?? -1));
  const top = sorted[0];
  const nLoras = rows.filter(m => m.is_lora).length;
  $("kpis").innerHTML = `
    <div class="kpi"><div class="lbl">Leader (gbench)</div><div class="val good">${{top && top._avg != null ? top._avg.toFixed(1) + "%" : "–"}}</div><div class="sub">${{top ? top.model : "no runs"}}</div></div>
    <div class="kpi"><div class="lbl">Model Variants</div><div class="val">${{rows.length}}</div><div class="sub">${{nLoras}} LoRA variant(s)</div></div>
    <div class="kpi"><div class="lbl">gbench Benchmarks</div><div class="val">${{benches.length}}</div><div class="sub">${{(DATA.pillars || []).length}} official pillar(s)</div></div>
    <div class="kpi"><div class="lbl">Perf Metrics</div><div class="val">${{(DATA.perf || []).length}}</div><div class="sub">${{(DATA.perf || []).join(", ") || "run --personal"}}</div></div>
  `;
}}

function renderRadar(rows, benches) {{
  const box = $("radarBox");
  const leg = $("radarLegend");
  const mode = $("radarMode").value;
  let axes = mode === "pillars" ? (DATA.pillars || []) : benches;
  if (axes.length < 3 && mode === "pillars" && benches.length >= 3) axes = benches;
  if (!rows.length || axes.length === 0) {{
    box.innerHTML = '<div class="sub">Need evaluated benchmarks to render Radar Chart.</div>';
    leg.innerHTML = "";
    return;
  }}

  const topRows = [...rows].sort((a, b) => (b._avg ?? -1) - (a._avg ?? -1)).slice(0, 8);
  const W = 480, H = 340, cx = W / 2, cy = H / 2 + 4, R = 118;
  const N = axes.length;
  const angle = i => (Math.PI * 2 * i) / N - Math.PI / 2;
  const pt = (i, pct) => [cx + Math.cos(angle(i)) * R * (pct / 100), cy + Math.sin(angle(i)) * R * (pct / 100)];

  let svg = `<svg viewBox="0 0 ${{W}} ${{H}}">`;
  for (const level of [20, 40, 60, 80, 100]) {{
    const pts = axes.map((_, i) => pt(i, level).map(v => v.toFixed(1)).join(",")).join(" ");
    svg += `<polygon points="${{pts}}" fill="none" stroke="var(--border)" stroke-width="${{level === 100 ? 1.4 : 0.8}}" stroke-dasharray="${{level === 100 ? '' : '3 3'}}"/>`;
    svg += `<text x="${{cx + 4}}" y="${{(cy - R * level / 100 + 3).toFixed(1)}}" fill="var(--muted)" font-size="9">${{level}}%</text>`;
  }}
  axes.forEach((ax, i) => {{
    const [x2, y2] = pt(i, 100);
    const [lx, ly] = pt(i, 118);
    const anchor = Math.abs(lx - cx) < 10 ? "middle" : (lx > cx ? "start" : "end");
    svg += `<line x1="${{cx}}" y1="${{cy}}" x2="${{x2.toFixed(1)}}" y2="${{y2.toFixed(1)}}" stroke="var(--border)" stroke-width="0.9"/>`;
    svg += `<text x="${{lx.toFixed(1)}}" y="${{(ly + 3).toFixed(1)}}" fill="var(--text)" font-size="11" font-weight="600" text-anchor="${{anchor}}">${{ax.length > 16 ? ax.slice(0, 15) + "…" : ax}}</text>`;
  }});

  topRows.forEach(m => {{
    if (hiddenModels.has(m.model)) return;
    const vals = axes.map(ax => {{
      if (mode === "pillars" && (DATA.pillars || []).includes(ax)) {{
        return (m.pillar_scores || {{}})[ax] ?? 0;
      }}
      const s = (m.scores || {{}})[ax];
      return s && typeof s.value === "number" ? s.value : 0;
    }});
    const polyPts = vals.map((v, i) => pt(i, Math.max(0, Math.min(100, v))).map(n => n.toFixed(1)).join(",")).join(" ");
    svg += `<polygon points="${{polyPts}}" fill="${{m._color}}" fill-opacity="0.16" stroke="${{m._color}}" stroke-width="2.2"/>`;
    vals.forEach((v, i) => {{
      const [px, py] = pt(i, Math.max(0, Math.min(100, v)));
      const tipTxt = `<strong>${{m.model}}</strong><br>${{axes[i]}}: <strong>${{v.toFixed(1)}}%</strong>`;
      svg += `<circle cx="${{px.toFixed(1)}}" cy="${{py.toFixed(1)}}" r="4.2" fill="${{m._color}}" stroke="var(--bg)" stroke-width="1.4" style="cursor:pointer" data-tip="${{tipTxt.replace(/"/g, '&quot;')}}"/>`;
    }});
  }});
  svg += "</svg>";
  box.innerHTML = svg;

  leg.innerHTML = topRows.map(m => {{
    const off = hiddenModels.has(m.model) ? " off" : "";
    return `<span class="chip${{off}}" data-model="${{m.model.replace(/"/g, '&quot;')}}"><span class="dot" style="background:${{m._color}}"></span>${{m.model}}</span>`;
  }}).join("");

  leg.querySelectorAll(".chip").forEach(el => {{
    el.onclick = () => {{
      const nm = el.getAttribute("data-model");
      if (hiddenModels.has(nm)) hiddenModels.delete(nm); else hiddenModels.add(nm);
      renderAll();
    }};
  }});
  box.querySelectorAll("circle[data-tip]").forEach(el => {{
    el.onmousemove = ev => showTip(ev, el.getAttribute("data-tip"));
    el.onmouseleave = hideTip;
  }});
}}

function renderScatter(rows) {{
  const box = $("scatterBox");
  const leg = $("scatterLegend");
  const xSel = $("scatterX");
  const ySel = $("scatterY");
  const xKey = xSel.value;
  const yKey = ySel.value;
  const xLabel = xSel.options[xSel.selectedIndex]?.text.replace(/^X:\\s*/, "") || xKey;
  const yLabel = ySel.options[ySel.selectedIndex]?.text.replace(/^Y:\\s*/, "") || yKey;
  const xHigherBetter = xSel.options[xSel.selectedIndex]?.getAttribute("data-hb") === "1";

  const sorted = [...rows].sort((a, b) => (b._avg ?? -1) - (a._avg ?? -1));
  const pts = [];
  sorted.forEach((m, idx) => {{
    if (hiddenModels.has(m.model)) return;
    let xv = null;
    if (xKey === "rank") xv = idx + 1;
    else if (xKey === "est_mem_gb") xv = m.est_mem_gb;
    else if (xKey === "quant_bits") xv = m.quant_bits;
    else if (xKey.startsWith("perf:")) {{
      const s = (m.scores || {{}})[xKey.slice(5)];
      xv = s && typeof s.value === "number" ? s.value : null;
    }}
    let yv = null;
    if (yKey === "_avg") yv = m._avg;
    else if (yKey.startsWith("bench:")) {{
      const s = (m.scores || {{}})[yKey.slice(6)];
      yv = s && typeof s.value === "number" ? s.value : null;
    }}
    if (typeof xv === "number" && typeof yv === "number") pts.push({{ m, x: xv, y: yv }});
  }});

  if (!pts.length) {{
    box.innerHTML = '<div class="sub">No points for this X/Y pair yet. Try another axis or run hf-mem / --personal.</div>';
    leg.innerHTML = "";
    return;
  }}

  const W = 500, H = 340, padL = 52, padR = 24, padT = 20, padB = 44;
  const pw = W - padL - padR, ph = H - padT - padB;
  let minX = Math.min(...pts.map(p => p.x)), maxX = Math.max(...pts.map(p => p.x));
  if (minX === maxX) {{ minX -= 1; maxX += 1; }}
  const padX = (maxX - minX) * 0.1;
  minX = Math.max(0, minX - padX); maxX += padX;
  let minY = Math.max(0, Math.floor((Math.min(...pts.map(p => p.y)) - 8) / 10) * 10);
  let maxY = Math.min(100, Math.ceil((Math.max(...pts.map(p => p.y)) + 6) / 10) * 10);
  if (minY === maxY) {{ minY = 0; maxY = 100; }}

  const sx = v => padL + ((v - minX) / (maxX - minX)) * pw;
  const sy = v => padT + ph - ((v - minY) / (maxY - minY)) * ph;

  let svg = `<svg viewBox="0 0 ${{W}} ${{H}}">`;
  for (let i = 0; i <= 4; i++) {{
    const yv = minY + ((maxY - minY) * i) / 4;
    const yy = sy(yv);
    svg += `<line x1="${{padL}}" y1="${{yy.toFixed(1)}}" x2="${{W - padR}}" y2="${{yy.toFixed(1)}}" stroke="var(--border)" stroke-dasharray="3 3" stroke-width="0.8"/>`;
    svg += `<text x="${{padL - 8}}" y="${{(yy + 3).toFixed(1)}}" fill="var(--muted)" font-size="10" text-anchor="end">${{yv.toFixed(0)}}%</text>`;
    const xv = minX + ((maxX - minX) * i) / 4;
    const xx = sx(xv);
    svg += `<line x1="${{xx.toFixed(1)}}" y1="${{padT}}" x2="${{xx.toFixed(1)}}" y2="${{H - padB}}" stroke="var(--border)" stroke-dasharray="3 3" stroke-width="0.6"/>`;
    svg += `<text x="${{xx.toFixed(1)}}" y="${{H - padB + 16}}" fill="var(--muted)" font-size="10" text-anchor="middle">${{xv.toFixed(xv < 10 ? 1 : 0)}}</text>`;
  }}
  svg += `<line x1="${{padL}}" y1="${{padT}}" x2="${{padL}}" y2="${{H - padB}}" stroke="var(--muted)" stroke-width="1"/>`;
  svg += `<line x1="${{padL}}" y1="${{H - padB}}" x2="${{W - padR}}" y2="${{H - padB}}" stroke="var(--muted)" stroke-width="1"/>`;
  svg += `<text x="${{padL + pw / 2}}" y="${{H - 8}}" fill="var(--text)" font-size="11" font-weight="600" text-anchor="middle">${{xLabel}}</text>`;
  svg += `<text x="14" y="${{padT + ph / 2}}" fill="var(--text)" font-size="11" font-weight="600" text-anchor="middle" transform="rotate(-90 14 ${{padT + ph / 2}})">${{yLabel}}</text>`;

  // Pareto frontier (non-dominated points)
  if ($("paretoToggle").checked && xKey !== "rank" && pts.length >= 2) {{
    const front = pts.filter(p => !pts.some(o =>
      o !== p &&
      o.y >= p.y &&
      (xHigherBetter ? o.x >= p.x : o.x <= p.x) &&
      (o.y > p.y || (xHigherBetter ? o.x > p.x : o.x < p.x))
    )).sort((a, b) => a.x - b.x);
    if (front.length >= 2) {{
      const d = front.map((p, i) => `${{i ? "L" : "M"}}${{sx(p.x).toFixed(1)}},${{sy(p.y).toFixed(1)}}`).join(" ");
      svg += `<path d="${{d}}" fill="none" stroke="var(--good)" stroke-width="2" stroke-dasharray="5 4" opacity="0.85"/>`;
    }}
  }}

  pts.forEach(p => {{
    const cx = sx(p.x), cy = sy(p.y);
    const tipTxt = `<strong>${{p.m.model}}</strong><br>LoRA: ${{p.m.adapter || "base"}} · Quant: ${{p.m.quant || "–"}}<br>${{xLabel}}: <strong>${{p.x.toFixed(2)}}</strong><br>${{yLabel}}: <strong>${{p.y.toFixed(1)}}%</strong>`;
    if (p.m.is_lora) {{
      const r = 6.5;
      const dPts = `${{cx}},${{cy - r}} ${{cx + r}},${{cy}} ${{cx}},${{cy + r}} ${{cx - r}},${{cy}}`;
      svg += `<polygon points="${{dPts}}" fill="${{p.m._color}}" stroke="var(--bg)" stroke-width="1.5" style="cursor:pointer" data-tip="${{tipTxt.replace(/"/g, '&quot;')}}"/>`;
    }} else {{
      svg += `<circle cx="${{cx.toFixed(1)}}" cy="${{cy.toFixed(1)}}" r="6" fill="${{p.m._color}}" stroke="var(--bg)" stroke-width="1.5" style="cursor:pointer" data-tip="${{tipTxt.replace(/"/g, '&quot;')}}"/>`;
    }}
    svg += `<text x="${{(cx + 9).toFixed(1)}}" y="${{(cy + 3).toFixed(1)}}" fill="var(--text)" font-size="10">${{p.m.model.slice(0, 18)}}</text>`;
  }});
  svg += "</svg>";
  box.innerHTML = svg;
  leg.innerHTML = `<span class="sub">Showing ${{pts.length}} point(s) · ${{xHigherBetter ? "upper-right is best" : (xKey === "rank" ? "higher is better" : "upper-left is best")}}</span>`;
  box.querySelectorAll("[data-tip]").forEach(el => {{
    el.onmousemove = ev => showTip(ev, el.getAttribute("data-tip"));
    el.onmouseleave = hideTip;
  }});
}}

function renderTable(rows, benches) {{
  const perf = DATA.perf || [];
  const valOf = (m, col) => {{
    if (col === "_avg") return m._avg ?? -1e9;
    if (col === "est_mem_gb") return m.est_mem_gb ?? 1e9;
    if (col === "model") return m.model.toLowerCase();
    const s = (m.scores || {{}})[col];
    return s && typeof s.value === "number" ? s.value : -1e9;
  }};
  const sorted = [...rows].sort((a, b) => {{
    const va = valOf(a, sortCol), vb = valOf(b, sortCol);
    if (typeof va === "string") return va.localeCompare(vb) * sortDir;
    return (va - vb) * sortDir;
  }});

  const pil = $("pillarSel").value;
  const cols = [
    ["#", null], ["Model", "model"], ["Quant", null], ["LoRA", null], ["Mem GiB", "est_mem_gb"],
    [pil === "all" ? "Mean %" : pil + " %", "_avg"],
    ...benches.map(b => [b, b]),
    ...perf.map(p => [p, p]),
    ["Updated", null],
  ];
  const ths = cols.map(([lbl, key]) => {{
    const arrow = key && key === sortCol ? (sortDir < 0 ? " ▼" : " ▲") : "";
    return `<th ${{key ? `data-sort="${{key}}"` : ""}}>${{lbl}}${{arrow}}</th>`;
  }}).join("");

  const trs = sorted.map((m, i) => {{
    const avg = m._avg != null ? `<span class="score">${{m._avg.toFixed(1)}}%</span><span class="bar-track"><span class="bar" style="width:${{Math.min(100, Math.max(0, m._avg)).toFixed(1)}}%"></span></span>` : "–";
    const mem = m.est_mem_gb != null ? `${{m.est_mem_gb.toFixed(2)}}` : "–";
    const bCells = benches.map(b => {{
      const s = m.scores[b];
      return `<td>${{s && s.value != null ? s.value.toFixed(1) + (s.n ? ` <span style="color:var(--muted)">(${{s.n}})</span>` : "") : "–"}}</td>`;
    }}).join("");
    const pCells = perf.map(p => {{
      const s = m.scores[p];
      return `<td>${{s && s.value != null ? s.value.toFixed(2) + " " + (s.unit || "") : "–"}}</td>`;
    }}).join("");
    const adClass = m.is_lora ? "pill lora" : "pill";
    const rCls = i === 0 ? "rank r1" : (i === 1 ? "rank r2" : (i === 2 ? "rank r3" : "rank"));
    return `<tr><td><span class="${{rCls}}">${{i + 1}}</span></td><td><span class="dot" style="background:${{m._color}};width:8px;height:8px;border-radius:50%;display:inline-block;margin-right:7px"></span><strong>${{m.model}}</strong></td><td>${{m.quant || "–"}}</td><td><span class="${{adClass}}">${{m.adapter || "base"}}</span></td><td>${{mem}}</td><td>${{avg}}</td>${{bCells}}${{pCells}}<td>${{m.when || "–"}}</td></tr>`;
  }}).join("");

  $("tableCount").textContent = `${{sorted.length}} model variant(s)`;
  $("tblWrap").innerHTML = `<table><thead><tr>${{ths}}</tr></thead><tbody>${{trs}}</tbody></table>`;
  $("tblWrap").querySelectorAll("th[data-sort]").forEach(th => {{
    th.onclick = () => {{
      const k = th.getAttribute("data-sort");
      if (sortCol === k) sortDir = -sortDir; else {{ sortCol = k; sortDir = k === "est_mem_gb" ? 1 : -1; }}
      renderTable(rows, benches);
    }};
  }});
}}

function renderAll() {{
  const benches = activeBenches();
  const rows = filteredModels();
  renderKpis(rows, benches);
  renderRadar(rows, benches);
  renderScatter(rows);
  renderTable(rows, benches);
}}

initSelectors();
["pillarSel", "adapterSel", "radarMode", "scatterX", "scatterY", "paretoToggle"].forEach(id => $(id).onchange = renderAll);
$("searchBox").oninput = renderAll;
renderAll();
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
    """Write `leaderboard.md`, `leaderboard.json`, `leaderboard.html` (and companion `results.html`)."""
    from . import results_web

    out = settings.results_path
    out.mkdir(parents=True, exist_ok=True)
    lb = build(runs, comparable_only=comparable_only, pillar=pillar)
    md_p = out / "leaderboard.md"
    json_p = out / "leaderboard.json"
    html_p = out / "leaderboard.html"
    md_p.write_text(to_markdown(lb), encoding="utf-8")
    json_p.write_text(json.dumps(to_json_dict(lb), indent=2, ensure_ascii=False), encoding="utf-8")
    html_p.write_text(to_html(lb, theme_name=settings.theme), encoding="utf-8")
    (out / "results.html").write_text(results_web.to_html(runs, theme_name=settings.theme), encoding="utf-8")
    return md_p, json_p, html_p
