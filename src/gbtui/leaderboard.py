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

from . import branding, config, results as R, theme as T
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
    any_adapter = any(r.adapter for r in ordered if r.status != "cancelled" and r.tier != "preflight")
    table: dict = {}

    for run in ordered:
        if run.status == "cancelled" or run.tier == "preflight":
            continue
        kept = []
        for s in run.scores:
            if s.value is None:
                continue
            if (s.status or "").lower() in ("error", "infra_required"):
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
    """Self-contained offline interactive HTML dashboard with Podium, Radar Chart, Scatter/Pareto, heatmap table & CSV export."""
    data_json = json.dumps(to_json_dict(lb), ensure_ascii=False).replace("</", "<\\/")
    t_label = html.escape(theme_name or T.current_theme())
    logo_uri = branding.logo_data_uri(small=True)
    favicon_tag = f'<link rel="icon" type="image/png" href="{logo_uri}">' if logo_uri else ""
    logo_el = (
        f'<span class="logo-pill"><img src="{logo_uri}" alt="gbench-tui"></span>'
        if logo_uri
        else '<span class="brand-mark">g</span>'
    )
    return f"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>gbench Leaderboard &amp; Analytics</title>
{favicon_tag}
<style>
:root {{
  --bg: #080c17; --bg-elev: #0f1626; --card: #121b2e; --card2: #172238;
  --border: #23314a; --border-hi: #38bdf8;
  --text: #eef4fc; --text-soft: #b8c6db; --muted: #8294b0;
  --accent: #38bdf8; --accent-soft: rgba(56, 189, 248, 0.14);
  --accent2: #a78bfa; --pink: #f472b6;
  --good: #34d399; --warn: #fbbf24; --bad: #fb7185;
  --shadow: 0 10px 30px rgba(2, 6, 23, 0.40);
  --radius: 14px;
}}
[data-theme="light"] {{
  --bg: #f4f7fb; --bg-elev: #ffffff; --card: #ffffff; --card2: #f1f5f9;
  --border: #dbe3ee; --border-hi: #0284c7;
  --text: #0f172a; --text-soft: #334155; --muted: #64748b;
  --accent: #0284c7; --accent-soft: rgba(2, 132, 199, 0.10);
  --accent2: #7c3aed; --pink: #db2777;
  --good: #059669; --warn: #d97706; --bad: #e11d48;
  --shadow: 0 6px 20px rgba(15, 23, 42, 0.06);
}}
*, *::before, *::after {{ box-sizing: border-box; }}
body {{
  margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
  background:
    radial-gradient(900px circle at 12% -8%, rgba(56, 189, 248, 0.13), transparent 52%),
    radial-gradient(800px circle at 90% -4%, rgba(167, 139, 250, 0.12), transparent 50%),
    var(--bg);
  color: var(--text); padding: 18px 24px 54px; min-height: 100vh;
  font-variant-numeric: tabular-nums;
}}
.wrap {{ max-width: 1480px; margin: 0 auto; }}
.topbar {{
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 14px;
  padding: 14px 20px; margin-bottom: 18px; border-radius: var(--radius);
  background: var(--bg-elev); border: 1px solid var(--border); box-shadow: var(--shadow);
}}
.brand {{ display: flex; flex-direction: column; gap: 3px; }}
.brand-row {{ display: flex; align-items: center; gap: 10px; }}
.brand-mark {{
  width: 28px; height: 28px; border-radius: 8px;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  color: #fff; font-weight: 900; display: inline-flex; align-items: center; justify-content: center; font-size: 14px;
}}
.logo-pill {{
  display: inline-flex; align-items: center; background: #ffffff;
  padding: 4px 10px; border-radius: 10px; border: 1px solid rgba(15, 23, 42, 0.08);
}}
.logo-pill img {{ display: block; height: 30px; width: auto; }}
h1 {{ margin: 0; font-size: 21px; font-weight: 800; letter-spacing: -0.02em; color: var(--text); }}
.sub {{ color: var(--muted); font-size: 12.5px; }}
.sub code {{ background: var(--card2); padding: 1px 6px; border-radius: 5px; font-size: 11.5px; color: var(--accent); }}
.nav-actions {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
.nav-pill {{
  text-decoration: none; color: var(--text-soft); font-size: 12.5px; font-weight: 600;
  padding: 7px 13px; border-radius: 999px; border: 1px solid var(--border); background: var(--card2);
  transition: all 0.15s ease; cursor: pointer;
}}
.nav-pill:hover {{ color: var(--text); border-color: var(--border-hi); }}
.nav-pill.active {{
  color: #fff; border-color: transparent;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
}}

/* KPI Deck */
.kpis {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 18px; }}
.kpi {{
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 15px 18px;
  box-shadow: var(--shadow); position: relative; overflow: hidden;
}}
.kpi::before {{
  content: ""; position: absolute; top: 0; left: 0; right: 0; height: 3px;
  background: linear-gradient(90deg, var(--accent), var(--accent2));
}}
.kpi:nth-child(2)::before {{ background: linear-gradient(90deg, var(--pink), var(--accent2)); }}
.kpi:nth-child(3)::before {{ background: linear-gradient(90deg, var(--good), var(--accent)); }}
.kpi:nth-child(4)::before {{ background: linear-gradient(90deg, var(--warn), var(--pink)); }}
.kpi .lbl {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }}
.kpi .val {{ font-size: 26px; font-weight: 800; margin-top: 5px; letter-spacing: -0.02em; }}
.kpi .val.good {{ color: var(--good); }}

/* Top-3 Podium Spotlight */
.podium {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin-bottom: 18px; }}
.pod-card {{
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px 18px;
  box-shadow: var(--shadow); display: flex; flex-direction: column; gap: 8px; cursor: pointer;
  transition: transform 0.15s ease, border-color 0.15s ease;
}}
.pod-card:hover {{ transform: translateY(-2px); border-color: var(--border-hi); }}
.pod-card.p1 {{ border-top: 3px solid #f59e0b; }}
.pod-card.p2 {{ border-top: 3px solid #94a3b8; }}
.pod-card.p3 {{ border-top: 3px solid #ea580c; }}
.pod-top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
.pod-model {{ font-size: 15px; font-weight: 800; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.pod-score {{ font-size: 24px; font-weight: 800; color: var(--good); }}
.pod-meta {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 12px; color: var(--muted); }}
.pod-bar {{ width: 100%; height: 6px; border-radius: 999px; background: var(--card2); overflow: hidden; }}
.pod-bar > span {{ display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--accent), var(--good)); }}

/* Controls */
.controls {{
  display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 18px;
  padding: 12px 14px; border-radius: 12px; background: var(--card); border: 1px solid var(--border);
}}
select, input, button {{
  background: var(--card2); color: var(--text); border: 1px solid var(--border);
  border-radius: 9px; padding: 7px 12px; font-size: 13px; outline: none;
  transition: border-color 0.15s;
}}
select:hover, input:hover, button:hover {{ border-color: var(--border-hi); }}
input[type="text"], input[type="search"], input:not([type]) {{ min-width: 220px; flex: 1 1 220px; max-width: 360px; }}
button {{ cursor: pointer; font-weight: 600; }}
.mini-btn {{ padding: 4px 9px; font-size: 11.5px; border-radius: 7px; }}

/* Charts Grid */
.charts-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-bottom: 18px; }}
.panel {{
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 18px 20px;
  box-shadow: var(--shadow); min-width: 0;
}}
.panel-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 12px; }}
.panel-title {{ font-size: 15px; font-weight: 700; display: flex; align-items: center; gap: 8px; }}
.panel-sub {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
.chart-controls {{ display: flex; flex-wrap: wrap; gap: 7px; align-items: center; }}
.chart-controls select {{ padding: 5px 9px; font-size: 12px; }}
.legend-bar {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-top: 10px; }}
.legend {{ display: flex; flex-wrap: wrap; gap: 6px; }}
.chip {{
  display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px;
  font-size: 12px; font-weight: 500; background: var(--card2); border: 1px solid var(--border);
  cursor: pointer; user-select: none; transition: all 0.14s ease;
}}
.chip:hover {{ border-color: var(--border-hi); }}
.chip.off {{ opacity: 0.34; text-decoration: line-through; }}
.chip .dot {{ width: 9px; height: 9px; border-radius: 50%; display: inline-block; }}
.svg-box {{ width: 100%; display: flex; justify-content: center; align-items: center; min-height: 345px; }}
svg {{ width: 100%; height: auto; max-height: 375px; overflow: visible; }}
svg circle, svg polygon {{ transition: transform 0.14s ease; transform-box: fill-box; transform-origin: center; }}
svg circle[data-tip]:hover, svg polygon[data-tip]:hover {{ transform: scale(1.35); }}

/* Table with heatmap cells & sticky model col */
.tbl-wrap {{ overflow-x: auto; border-radius: 10px; border: 1px solid var(--border); }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ padding: 10px 13px; border-bottom: 1px solid var(--border); text-align: left; font-size: 13px; white-space: nowrap; }}
th {{
  background: var(--card2); color: var(--accent); font-size: 11px; font-weight: 700; text-transform: uppercase;
  letter-spacing: 0.06em; cursor: pointer; user-select: none; position: sticky; top: 0; z-index: 2;
}}
th:hover {{ color: var(--text); }}
td.sticky-col, th.sticky-col {{ position: sticky; left: 0; background: var(--card); z-index: 1; }}
th.sticky-col {{ background: var(--card2); z-index: 3; }}
tbody tr {{ cursor: pointer; transition: background 0.12s ease; }}
tbody tr:hover td {{ background: var(--accent-soft); }}
tbody tr:last-child td {{ border-bottom: none; }}
.hm-hi {{ background: rgba(52, 211, 153, 0.13); color: var(--good); font-weight: 700; }}
.hm-mid {{ background: rgba(56, 189, 248, 0.10); color: var(--text); font-weight: 600; }}
.hm-low {{ background: rgba(251, 191, 36, 0.11); color: var(--warn); font-weight: 600; }}
.hm-bad {{ background: rgba(251, 113, 133, 0.12); color: var(--bad); font-weight: 600; }}

.rank {{
  display: inline-flex; align-items: center; justify-content: center; width: 24px; height: 24px;
  border-radius: 7px; font-weight: 800; font-size: 12px; background: var(--card2); color: var(--muted);
}}
.rank.r1 {{ background: linear-gradient(135deg, #fde047, #f59e0b); color: #1e1b0a; }}
.rank.r2 {{ background: linear-gradient(135deg, #e2e8f0, #94a3b8); color: #0f172a; }}
.rank.r3 {{ background: linear-gradient(135deg, #fdba74, #ea580c); color: #1f0d04; }}
.pill {{
  display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600;
  background: rgba(167, 139, 250, 0.14); color: var(--accent2); border: 1px solid rgba(167, 139, 250, 0.24);
}}
.pill.lora {{ background: rgba(244, 114, 182, 0.16); color: var(--pink); border-color: rgba(244, 114, 182, 0.30); }}
.pill.mlx {{ background: rgba(244, 114, 182, 0.18); color: var(--pink); border-color: rgba(244, 114, 182, 0.35); }}
.score {{ font-weight: 800; color: var(--good); }}
.bar-track {{
  display: inline-block; width: 64px; height: 6px; border-radius: 999px; background: var(--card2);
  vertical-align: middle; margin-left: 7px; overflow: hidden;
}}
.bar {{ display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--accent), var(--good)); }}

/* Model Breakdown Drawer */
.drawer {{
  display: none; margin-top: 16px; background: var(--card); border: 1px solid var(--border-hi);
  border-radius: var(--radius); padding: 18px 20px; box-shadow: var(--shadow);
}}
.drawer.open {{ display: block; }}
.drawer-bars {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 10px; margin-top: 12px; }}
.dbar-card {{ background: var(--card2); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }}

.tooltip {{
  position: fixed; pointer-events: none; z-index: 999; display: none;
  background: rgba(8, 12, 23, 0.96); color: #f1f5f9; border: 1px solid var(--accent);
  border-radius: 10px; padding: 10px 13px; font-size: 12px; line-height: 1.5;
  box-shadow: 0 14px 36px rgba(0, 0, 0, 0.55); max-width: 310px;
}}
@media (max-width: 1020px) {{
  .charts-grid {{ grid-template-columns: 1fr; }}
  .kpis {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .podium {{ grid-template-columns: 1fr; }}
}}
@media (max-width: 640px) {{
  body {{ padding: 12px; }}
  .kpis {{ grid-template-columns: 1fr; }}
}}
</style>
</head>
<body>
<div class="wrap">
  <header class="topbar">
    <div class="brand">
      <div class="brand-row">
        {logo_el}
        <h1>Leaderboard &amp; Analytics</h1>
      </div>
      <div class="sub">Verbatim results from Google DeepMind's <code>gbench</code> · theme: {t_label} · updated <span id="upd"></span></div>
    </div>
    <nav class="nav-actions">
      <a class="nav-pill active" href="leaderboard.html">★ Leaderboard</a>
      <a class="nav-pill" href="results.html">≡ Results &amp; Traces</a>
      <a class="nav-pill" href="docs/index.html">▤ Docs</a>
      <button class="nav-pill" id="csvBtn" type="button">↓ CSV</button>
      <button class="nav-pill" id="modeBtn" type="button">◐ Theme</button>
    </nav>
  </header>

  <section class="kpis" id="kpis"></section>
  <section class="podium" id="podium"></section>

  <div class="controls">
    <select id="pillarSel"></select>
    <select id="adapterSel"></select>
    <input id="searchBox" type="search" placeholder="Filter model / quant / LoRA / MLX...">
  </div>

  <section class="charts-grid">
    <div class="panel">
      <div class="panel-head">
        <div>
          <div class="panel-title">◈ Radar Chart (Multi-Axis Profile)</div>
          <div class="panel-sub">Toggle models below to compare exact verbatim gbench %</div>
        </div>
        <div class="chart-controls">
          <select id="radarMode">
            <option value="benches">Axes: Benchmarks</option>
            <option value="pillars">Axes: gbench Pillars</option>
          </select>
          <button class="mini-btn" id="radTop5" type="button">Top 5</button>
          <button class="mini-btn" id="radAll" type="button">All</button>
          <button class="mini-btn" id="radNone" type="button">None</button>
        </div>
      </div>
      <div class="svg-box" id="radarBox"></div>
      <div class="legend-bar"><div class="legend" id="radarLegend"></div></div>
    </div>

    <div class="panel">
      <div class="panel-head">
        <div>
          <div class="panel-title">◉ Scatter / Dot Plot &amp; Pareto Frontier</div>
          <div class="panel-sub">● Base model · ◆ LoRA variant · hover any point for exact metrics</div>
        </div>
        <div class="chart-controls">
          <select id="scatterX"></select>
          <select id="scatterY"></select>
          <label style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:4px">
            <input type="checkbox" id="paretoToggle" checked> Pareto
          </label>
          <label style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:4px">
            <input type="checkbox" id="labelsToggle" checked> Labels
          </label>
        </div>
      </div>
      <div class="svg-box" id="scatterBox"></div>
      <div class="legend" id="scatterLegend"></div>
    </div>
  </section>

  <section class="panel">
    <div class="panel-head">
      <div>
        <div class="panel-title">★ Rankings Table</div>
        <div class="panel-sub">Click any header to sort · click any row to open full benchmark breakdown</div>
      </div>
      <div class="panel-sub" id="tableCount"></div>
    </div>
    <div class="tbl-wrap" id="tblWrap"></div>
    <div class="drawer" id="modelDrawer"></div>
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

// Persistent Dark / Light theme shared with docs & results
const savedTheme = localStorage.getItem("gbt_docs_theme");
if (savedTheme === "light" || savedTheme === "dark") document.documentElement.dataset.theme = savedTheme;
$("upd").textContent = DATA.updated || "";
$("modeBtn").onclick = () => {{
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("gbt_docs_theme", next);
}};

function esc(s) {{ return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;"); }}
function showTip(ev, htmlTxt) {{
  tip.innerHTML = htmlTxt;
  tip.style.display = "block";
  const x = Math.min(window.innerWidth - 320, ev.clientX + 14);
  const y = Math.min(window.innerHeight - 130, ev.clientY + 14);
  tip.style.left = Math.max(8, x) + "px";
  tip.style.top = Math.max(8, y) + "px";
}}
function hideTip() {{ tip.style.display = "none"; }}

function initSelectors() {{
  $("pillarSel").innerHTML = ['<option value="all">All gbench pillars</option>']
    .concat((DATA.pillars || []).map(p => `<option value="${{esc(p)}}">${{esc(p)}}</option>`)).join("");
  $("adapterSel").innerHTML = ['<option value="all">All adapters (base + LoRAs)</option>']
    .concat((DATA.adapters || []).map(a => `<option value="${{esc(a)}}">${{esc(a)}}</option>`)).join("");

  const xOpts = [];
  if (DATA.models.some(m => m.est_mem_gb != null)) xOpts.push(["est_mem_gb", "X: Memory (GiB · hf-mem/GGUF)", false]);
  for (const p of (DATA.perf || [])) {{
    const higherBetter = p.toLowerCase().includes("tok/s") || p.toLowerCase().includes("req/s");
    xOpts.push(["perf:" + p, "X: " + p, higherBetter]);
  }}
  if (DATA.models.some(m => m.quant_bits != null)) xOpts.push(["quant_bits", "X: Quant (bpw)", false]);
  xOpts.push(["rank", "X: Model Rank (dot plot)", false]);
  $("scatterX").innerHTML = xOpts.map(([v, l, hb]) => `<option value="${{esc(v)}}" data-hb="${{hb ? 1 : 0}}">${{esc(l)}}</option>`).join("");

  const yOpts = [["_avg", "Y: Mean %"]].concat((DATA.benches || []).map(b => ["bench:" + b, "Y: " + b]));
  $("scatterY").innerHTML = yOpts.map(([v, l]) => `<option value="${{esc(v)}}">${{esc(l)}}</option>`).join("");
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
    const isMlx = /\\bmlx\\b/i.test(m.model || "");
    return {{ ...m, _avg: avg, _nBench: vals.length, _isMlx: isMlx, _color: COLORS[idx % COLORS.length] }};
  }});
}}

function renderKpis(rows, benches) {{
  const sorted = [...rows].sort((a, b) => (b._avg ?? -1) - (a._avg ?? -1));
  const top = sorted[0];
  const nLoras = rows.filter(m => m.is_lora).length;
  const memModels = rows.filter(m => m.est_mem_gb != null);
  const minMem = memModels.length ? Math.min(...memModels.map(m => m.est_mem_gb)) : null;
  $("kpis").innerHTML = `
    <div class="kpi"><div class="lbl">Leader (gbench)</div><div class="val good">${{top && top._avg != null ? top._avg.toFixed(1) + "%" : "–"}}</div><div class="sub">${{top ? esc(top.model) : "no runs"}}</div></div>
    <div class="kpi"><div class="lbl">Model Variants</div><div class="val">${{rows.length}}</div><div class="sub">${{nLoras}} LoRA variant(s)</div></div>
    <div class="kpi"><div class="lbl">gbench Benchmarks</div><div class="val">${{benches.length}}</div><div class="sub">${{(DATA.pillars || []).length}} official pillar(s)</div></div>
    <div class="kpi"><div class="lbl">Smallest hf-mem</div><div class="val">${{minMem != null ? minMem.toFixed(1) + " GiB" : (DATA.perf || []).length + " perf"}}</div><div class="sub">${{memModels.length ? memModels.length + " model(s) profiled" : "run 1 → m for hf-mem"}}</div></div>
  `;
}}

function renderPodium(rows) {{
  const box = $("podium");
  const top3 = [...rows].filter(m => m._avg != null).sort((a, b) => b._avg - a._avg).slice(0, 3);
  if (!top3.length) {{ box.style.display = "none"; return; }}
  box.style.display = "grid";
  const medals = [["r1", "p1", "#1 Leader"], ["r2", "p2", "#2 Runner-up"], ["r3", "p3", "#3 Third"]];
  box.innerHTML = top3.map((m, i) => {{
    const [rCls, pCls, lbl] = medals[i];
    const adBadge = m.is_lora ? `<span class="pill lora">${{esc(m.adapter)}}</span>` : '<span class="pill">base</span>';
    const mlxBadge = m._isMlx ? '<span class="pill mlx">MLX</span>' : '';
    return `<div class="pod-card ${{pCls}}" data-inspect="${{esc(m.model)}}">
      <div class="pod-top"><span class="rank ${{rCls}}">${{i + 1}}</span><span class="sub">${{lbl}}</span><span class="pod-score">${{m._avg.toFixed(1)}}%</span></div>
      <div class="pod-model" title="${{esc(m.model)}}">${{esc(m.model)}}</div>
      <div class="pod-bar"><span style="width:${{Math.min(100, Math.max(0, m._avg)).toFixed(1)}}%"></span></div>
      <div class="pod-meta">${{adBadge}} ${{mlxBadge}} <span>${{esc(m.quant || "–")}}</span> · <span>${{m._nBench}} bench</span>${{m.est_mem_gb != null ? ` · <span>${{m.est_mem_gb.toFixed(1)}} GiB</span>` : ""}}</div>
    </div>`;
  }}).join("");
  box.querySelectorAll("[data-inspect]").forEach(el => {{
    el.onclick = () => {{
      const found = rows.find(r => r.model === el.getAttribute("data-inspect"));
      if (found) openDrawer(found, activeBenches());
    }};
  }});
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

  const topRows = [...rows].sort((a, b) => (b._avg ?? -1) - (a._avg ?? -1)).slice(0, 10);
  const W = 540, H = 365, cx = W / 2, cy = H / 2 + 4, R = 118;
  const N = axes.length;
  const angle = i => (Math.PI * 2 * i) / N - Math.PI / 2;
  const pt = (i, pct) => [cx + Math.cos(angle(i)) * R * (pct / 100), cy + Math.sin(angle(i)) * R * (pct / 100)];

  let svg = `<svg viewBox="0 0 ${{W}} ${{H}}">`;
  for (const level of [25, 50, 75, 100]) {{
    const pts = axes.map((_, i) => pt(i, level).map(v => v.toFixed(1)).join(",")).join(" ");
    svg += `<polygon points="${{pts}}" fill="none" stroke="var(--border)" stroke-width="${{level === 100 ? 1.4 : 0.85}}" stroke-dasharray="${{level === 100 ? '' : '3 3'}}"/>`;
    svg += `<text x="${{cx + 5}}" y="${{(cy - R * level / 100 + 3).toFixed(1)}}" fill="var(--muted)" font-size="9.5">${{level}}%</text>`;
  }}
  axes.forEach((ax, i) => {{
    const [x2, y2] = pt(i, 100);
    const [lx, ly] = pt(i, 122);
    const anchor = Math.abs(lx - cx) < 12 ? "middle" : (lx > cx ? "start" : "end");
    const shortAx = ax.length > 18 ? ax.slice(0, 17) + "…" : ax;
    svg += `<line x1="${{cx}}" y1="${{cy}}" x2="${{x2.toFixed(1)}}" y2="${{y2.toFixed(1)}}" stroke="var(--border)" stroke-width="0.9"/>`;
    svg += `<text x="${{lx.toFixed(1)}}" y="${{(ly + 3).toFixed(1)}}" fill="var(--text)" font-size="11" font-weight="600" text-anchor="${{anchor}}">${{esc(shortAx)}}</text>`;
  }});

  topRows.forEach(m => {{
    if (hiddenModels.has(m.model)) return;
    const vals = axes.map(ax => {{
      if (mode === "pillars" && (DATA.pillars || []).includes(ax)) return (m.pillar_scores || {{}})[ax] ?? 0;
      const s = (m.scores || {{}})[ax];
      return s && typeof s.value === "number" ? s.value : 0;
    }});
    const polyPts = vals.map((v, i) => pt(i, Math.max(0, Math.min(100, v))).map(n => n.toFixed(1)).join(",")).join(" ");
    svg += `<polygon points="${{polyPts}}" fill="${{m._color}}" fill-opacity="0.16" stroke="${{m._color}}" stroke-width="2.2"/>`;
    vals.forEach((v, i) => {{
      const [px, py] = pt(i, Math.max(0, Math.min(100, v)));
      const tipTxt = `<strong>${{esc(m.model)}}</strong><br>${{esc(axes[i])}}: <strong>${{v.toFixed(1)}}%</strong>`;
      svg += `<circle cx="${{px.toFixed(1)}}" cy="${{py.toFixed(1)}}" r="4.3" fill="${{m._color}}" stroke="var(--bg)" stroke-width="1.4" style="cursor:pointer" data-tip="${{tipTxt}}"/>`;
    }});
  }});
  svg += "</svg>";
  box.innerHTML = svg;

  leg.innerHTML = topRows.map(m => {{
    const off = hiddenModels.has(m.model) ? " off" : "";
    return `<span class="chip${{off}}" data-model="${{esc(m.model)}}"><span class="dot" style="background:${{m._color}}"></span>${{esc(m.model)}}</span>`;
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

  $("radTop5").onclick = () => {{ hiddenModels.clear(); topRows.slice(5).forEach(m => hiddenModels.add(m.model)); renderAll(); }};
  $("radAll").onclick = () => {{ hiddenModels.clear(); renderAll(); }};
  $("radNone").onclick = () => {{ topRows.forEach(m => hiddenModels.add(m.model)); renderAll(); }};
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

  const W = 540, H = 365, padL = 56, padR = 26, padT = 22, padB = 46;
  const pw = W - padL - padR, ph = H - padT - padB;
  let minX = Math.min(...pts.map(p => p.x)), maxX = Math.max(...pts.map(p => p.x));
  if (minX === maxX) {{ minX -= 1; maxX += 1; }}
  const padX = (maxX - minX) * 0.12;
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
  svg += `<text x="${{padL + pw / 2}}" y="${{H - 8}}" fill="var(--text)" font-size="11" font-weight="600" text-anchor="middle">${{esc(xLabel)}}</text>`;
  svg += `<text x="15" y="${{padT + ph / 2}}" fill="var(--text)" font-size="11" font-weight="600" text-anchor="middle" transform="rotate(-90 15 ${{padT + ph / 2}})">${{esc(yLabel)}}</text>`;

  // Pareto frontier (non-dominated points) + subtle area tint
  if ($("paretoToggle").checked && xKey !== "rank" && pts.length >= 2) {{
    const front = pts.filter(p => !pts.some(o =>
      o !== p &&
      o.y >= p.y &&
      (xHigherBetter ? o.x >= p.x : o.x <= p.x) &&
      (o.y > p.y || (xHigherBetter ? o.x > p.x : o.x < p.x))
    )).sort((a, b) => a.x - b.x);
    if (front.length >= 2) {{
      const d = front.map((p, i) => `${{i ? "L" : "M"}}${{sx(p.x).toFixed(1)}},${{sy(p.y).toFixed(1)}}`).join(" ");
      const areaD = d + ` L${{sx(front[front.length - 1].x).toFixed(1)}},${{(H - padB).toFixed(1)}} L${{sx(front[0].x).toFixed(1)}},${{(H - padB).toFixed(1)}} Z`;
      svg += `<path d="${{areaD}}" fill="var(--good)" fill-opacity="0.06"/>`;
      svg += `<path d="${{d}}" fill="none" stroke="var(--good)" stroke-width="2.2" stroke-dasharray="5 4" opacity="0.9"/>`;
    }}
  }}

  const showLabels = $("labelsToggle").checked;
  pts.forEach(p => {{
    const cx = sx(p.x), cy = sy(p.y);
    const tipTxt = `<strong>${{esc(p.m.model)}}</strong><br>Adapter: ${{esc(p.m.adapter || "base")}} · Quant: ${{esc(p.m.quant || "–")}}<br>${{esc(xLabel)}}: <strong>${{p.x.toFixed(2)}}</strong><br>${{esc(yLabel)}}: <strong>${{p.y.toFixed(1)}}%</strong>`;
    if (p.m.is_lora) {{
      const r = 7;
      const dPts = `${{cx}},${{cy - r}} ${{cx + r}},${{cy}} ${{cx}},${{cy + r}} ${{cx - r}},${{cy}}`;
      svg += `<polygon points="${{dPts}}" fill="${{p.m._color}}" stroke="var(--bg)" stroke-width="1.6" style="cursor:pointer" data-tip="${{tipTxt}}"/>`;
    }} else {{
      svg += `<circle cx="${{cx.toFixed(1)}}" cy="${{cy.toFixed(1)}}" r="6.4" fill="${{p.m._color}}" stroke="var(--bg)" stroke-width="1.6" style="cursor:pointer" data-tip="${{tipTxt}}"/>`;
    }}
    if (showLabels) {{
      svg += `<text x="${{(cx + 9).toFixed(1)}}" y="${{(cy + 3).toFixed(1)}}" fill="var(--text)" font-size="10">${{esc(p.m.model.slice(0, 18))}}</text>`;
    }}
  }});
  svg += "</svg>";
  box.innerHTML = svg;
  leg.innerHTML = `<span class="sub">Showing ${{pts.length}} point(s) · ${{xHigherBetter ? "upper-right is Pareto optimal" : (xKey === "rank" ? "higher is better" : "upper-left is Pareto optimal")}}</span>`;
  box.querySelectorAll("[data-tip]").forEach(el => {{
    el.onmousemove = ev => showTip(ev, el.getAttribute("data-tip"));
    el.onmouseleave = hideTip;
  }});
}}

function hmClass(v) {{
  if (typeof v !== "number") return "";
  if (v >= 80) return "hm-hi";
  if (v >= 60) return "hm-mid";
  if (v >= 40) return "hm-low";
  return "hm-bad";
}}

function openDrawer(m, benches) {{
  const d = $("modelDrawer");
  const cards = benches.map(b => {{
    const s = (m.scores || {{}})[b];
    const v = s && typeof s.value === "number" ? s.value : null;
    return `<div class="dbar-card">
      <div style="display:flex;justify-content:space-between;font-size:12.5px"><strong>${{esc(b)}}</strong><span class="score">${{v != null ? v.toFixed(1) + "%" : "–"}}</span></div>
      <div class="pod-bar" style="margin-top:6px"><span style="width:${{v != null ? Math.min(100, Math.max(0, v)).toFixed(1) : 0}}%"></span></div>
      <div class="sub" style="margin-top:4px">${{esc(s?.pillar || "")}}${{s?.n ? ` · n=${{s.n}}` : ""}}</div>
    </div>`;
  }}).join("");
  d.classList.add("open");
  d.innerHTML = `
    <div class="panel-head">
      <div>
        <div class="panel-title">◈ ${{esc(m.model)}} <span class="pill ${{m.is_lora ? 'lora' : ''}}">${{esc(m.adapter || 'base')}}</span></div>
        <div class="panel-sub">Quant: ${{esc(m.quant || '–')}} · Memory: ${{m.est_mem_gb != null ? m.est_mem_gb.toFixed(2) + ' GiB' : '–'}} · Runs: ${{m.runs || 0}} · Updated: ${{esc(m.when || '–')}}</div>
      </div>
      <div style="display:flex;gap:6px;align-items:center">
        ${{m.is_lora ? '<a class="mini-btn" style="text-decoration:none" href="docs/harnesses.html">◈ Harness Lens</a>' : ''}}
        <button class="mini-btn" type="button" onclick="document.getElementById('modelDrawer').classList.remove('open')">✕ Close</button>
      </div>
    </div>
    <div class="drawer-bars">${{cards || '<div class="sub">No benchmark scores recorded.</div>'}}</div>
  `;
  d.scrollIntoView({{ behavior: "smooth", block: "nearest" }});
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
    ["#", null, false], ["Model", "model", true], ["Quant", null, false], ["Adapter", null, false], ["Mem GiB", "est_mem_gb", false],
    [pil === "all" ? "Mean %" : pil + " %", "_avg", false],
    ...benches.map(b => [b, b, false]),
    ...perf.map(p => [p, p, false]),
    ["Updated", null, false],
  ];
  const ths = cols.map(([lbl, key, sticky]) => {{
    const arrow = key && key === sortCol ? (sortDir < 0 ? " ▼" : " ▲") : "";
    return `<th class="${{sticky ? 'sticky-col' : ''}}" ${{key ? `data-sort="${{esc(key)}}"` : ""}}>${{esc(lbl)}}${{arrow}}</th>`;
  }}).join("");

  const trs = sorted.map((m, i) => {{
    const avg = m._avg != null ? `<span class="score">${{m._avg.toFixed(1)}}%</span><span class="bar-track"><span class="bar" style="width:${{Math.min(100, Math.max(0, m._avg)).toFixed(1)}}%"></span></span>` : "–";
    const mem = m.est_mem_gb != null ? `${{m.est_mem_gb.toFixed(2)}}` : "–";
    const bCells = benches.map(b => {{
      const s = m.scores[b];
      const v = s && typeof s.value === "number" ? s.value : null;
      return `<td class="${{hmClass(v)}}">${{v != null ? v.toFixed(1) + (s.n ? ` <span style="opacity:0.65;font-weight:400">(${{s.n}})</span>` : "") : "–"}}</td>`;
    }}).join("");
    const pCells = perf.map(p => {{
      const s = m.scores[p];
      return `<td>${{s && s.value != null ? s.value.toFixed(2) + " " + esc(s.unit || "") : "–"}}</td>`;
    }}).join("");
    const adClass = m.is_lora ? "pill lora" : "pill";
    const mlxTag = m._isMlx ? ' <span class="pill mlx">MLX</span>' : '';
    const rCls = i === 0 ? "rank r1" : (i === 1 ? "rank r2" : (i === 2 ? "rank r3" : "rank"));
    return `<tr data-row="${{esc(m.model)}}"><td><span class="${{rCls}}">${{i + 1}}</span></td><td class="sticky-col"><span class="dot" style="background:${{m._color}};width:8px;height:8px;border-radius:50%;display:inline-block;margin-right:7px"></span><strong>${{esc(m.model)}}</strong>${{mlxTag}}</td><td>${{esc(m.quant || "–")}}</td><td><span class="${{adClass}}">${{esc(m.adapter || "base")}}</span></td><td>${{mem}}</td><td>${{avg}}</td>${{bCells}}${{pCells}}<td>${{esc(m.when || "–")}}</td></tr>`;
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
  $("tblWrap").querySelectorAll("tbody tr[data-row]").forEach(tr => {{
    tr.onclick = () => {{
      const found = sorted.find(m => m.model === tr.getAttribute("data-row"));
      if (found) openDrawer(found, benches);
    }};
  }});
}}

$("csvBtn").onclick = () => {{
  const benches = activeBenches();
  const rows = filteredModels();
  const header = ["model", "quant", "adapter", "est_mem_gb", "mean_pct", ...benches];
  const lines = [header.join(",")].concat(rows.map(m => [
    JSON.stringify(m.model), JSON.stringify(m.quant || ""), JSON.stringify(m.adapter || "base"),
    m.est_mem_gb ?? "", m._avg != null ? m._avg.toFixed(2) : "",
    ...benches.map(b => m.scores[b]?.value ?? ""),
  ].join(",")));
  const blob = new Blob([lines.join("\\n")], {{ type: "text/csv;charset=utf-8" }});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "gbench-leaderboard.csv";
  a.click();
}};

function renderAll() {{
  const benches = activeBenches();
  const rows = filteredModels();
  renderKpis(rows, benches);
  renderPodium(rows);
  renderRadar(rows, benches);
  renderScatter(rows);
  renderTable(rows, benches);
}}

initSelectors();
["pillarSel", "adapterSel", "radarMode", "scatterX", "scatterY", "paretoToggle", "labelsToggle"].forEach(id => $(id).onchange = renderAll);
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
