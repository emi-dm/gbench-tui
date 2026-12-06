"""Leaderboard: latest verbatim `gbench` results for every (model, quant), ranked.

Each model id is its own row; distinct quantizations (`Q4_K_M`, `Q8_0`) stay separate so you can
compare them side by side. Benchmarks are grouped using `gbench`'s own
pillars from `catalog.load()`. Every cell, radar vertex, and scatter point displays the exact score
reported by `gbench`.
"""
from __future__ import annotations

import html
import json
import time
from pathlib import Path

import gbench

from . import branding, config, results as R, theme as T
from .config import Settings


def _quant_sort_key(q: str) -> tuple[float, str]:
    bits = config.quant_bits(q)
    return (bits if bits is not None else 999.0, q)


def _variant_label(base: str, fallback_model: str, quant: str) -> str:
    return f"{base} ({quant})" if quant else fallback_model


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
                return round(gp.stat().st_size / (1024 ** 3), 2)
        except OSError:
            pass
    return None


def build(
    runs: list[R.Run],
    comparable_only: bool = False,
    pillar: str = "all",
    *,
    include_invalid: bool = False,
) -> dict:
    """Build leaderboard structure strictly from verbatim gbench scores."""
    ordered = sorted(runs, key=lambda r: r.started)  # later runs overwrite earlier ones
    table: dict = {}

    for run in ordered:
        if run.status == "cancelled" or run.tier == "preflight":
            continue
        if not include_invalid and not run.valid:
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
        key = (base.lower(), quant)
        label = _variant_label(base, run.model, quant)
        row = table.setdefault(
            key,
            {
                "model": label,
                "base_model": base,
                "quant": quant,
                "quant_bits": config.quant_bits(quant),
                "est_mem_gb": None,
                "scores": {},
                "runs": 0,
                "run_ids": [],
                "scaffold_ids": [],
                "gbench_commits": [],
                "when": "",
                "endpoint": run.endpoint,
            },
        )
        row["runs"] += 1
        if run.id not in row["run_ids"]:
            row["run_ids"].append(run.id)
        for sid in run.scaffold_ids:
            if sid not in row["scaffold_ids"]:
                row["scaffold_ids"].append(sid)
        if run.gbench_commit and run.gbench_commit not in row["gbench_commits"]:
            row["gbench_commits"].append(run.gbench_commit)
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
    cols = ["#", "Model", "Quant", "Mem (GiB)", lb.get("score_label", "Mean %"), *benches, *perf, "Updated"]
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
            "mean_score": round(m["mean_score"], 2) if m.get("mean_score") is not None else None,
            "mean_pct": round(m["mean_score"], 2) if m.get("mean_score") is not None else None,
            "pillar_scores": m.get("pillar_scores") or {},
            "runs": m["runs"],
            "run_ids": list(m.get("run_ids") or []),
            "scaffold_ids": list(m.get("scaffold_ids") or []),
            "gbench_commits": list(m.get("gbench_commits") or []),
            "when": m["when"],
            "scores": scores_out,
        })
    return {
        "gbench_version": str(getattr(gbench, "__version__", "unknown")),
        "updated": lb.get("updated", ""),
        "pillar": lb.get("pillar", "all"),
        "pillars": lb.get("pillars", []),
        "benches": lb.get("benches", []),
        "perf": lb.get("perf", []),
        "bench_pillars": lb.get("bench_pillars", {}),
        "quants": lb.get("quants", []),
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
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Google+Sans+Code:ital,wght@0,400..700;1,400..700&family=Google+Sans:wght@400;500;600;700&display=swap">
{favicon_tag}
<style>
:root {{
  color-scheme: dark;
  --bg: #060913; --bg-elev: #0b1120; --card: #0f1629; --card2: #151f38;
  --border: rgba(138, 180, 248, 0.15); --border-hi: rgba(138, 180, 248, 0.42);
  --text: #f1f5ff; --text-soft: #b8c6e0; --muted: #8496b8;
  --accent: #8ab4f8; --accent-deep: #4285f4; --accent-ink: #041024;
  --accent-soft: rgba(138, 180, 248, 0.14);
  --accent2: #c58af9; --pink: #f48fb1;
  --good: #81c995; --warn: #fdd663; --bad: #f28b82;
  --hero-glow: radial-gradient(92% 130% at 8% 0%, rgba(66, 133, 244, 0.22) 0%, rgba(168, 199, 250, 0.08) 42%, transparent 74%),
               radial-gradient(65% 95% at 96% 100%, rgba(197, 138, 249, 0.14) 0%, transparent 66%);
  --shadow: 0 1px 2px rgba(0, 0, 0, 0.24), 0 8px 28px rgba(2, 6, 18, 0.36);
  --radius-hero: 22px; --radius: 18px; --radius-sm: 12px;
  --sans: "Google Sans", "Google Sans Flex", -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
  --mono: "Google Sans Code", ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace;
}}
[data-theme="light"] {{
  color-scheme: light;
  --bg: #f8fafd; --bg-elev: #ffffff; --card: #ffffff; --card2: #eef3fb;
  --border: rgba(26, 115, 232, 0.14); --border-hi: rgba(26, 115, 232, 0.36);
  --text: #0d1321; --text-soft: #3c485e; --muted: #5f6e86;
  --accent: #1a73e8; --accent-deep: #1558d6; --accent-ink: #ffffff;
  --accent-soft: rgba(26, 115, 232, 0.10);
  --accent2: #6558f5; --pink: #c2185b;
  --good: #188038; --warn: #b06000; --bad: #c5221f;
  --hero-glow: radial-gradient(88% 125% at 8% 0%, rgba(66, 133, 244, 0.14) 0%, rgba(168, 199, 250, 0.10) 45%, transparent 74%),
               radial-gradient(60% 90% at 96% 100%, rgba(101, 88, 245, 0.08) 0%, transparent 66%);
  --shadow: 0 1px 2px rgba(13, 19, 33, 0.04), 0 6px 20px rgba(26, 115, 232, 0.06);
}}
*, *::before, *::after {{ box-sizing: border-box; }}
body {{
  margin: 0; font-family: var(--sans);
  background:
    radial-gradient(960px circle at 10% -8%, rgba(66, 133, 244, 0.16), transparent 54%),
    radial-gradient(820px circle at 92% -4%, rgba(197, 138, 249, 0.13), transparent 52%),
    var(--bg);
  color: var(--text); padding: 20px 26px 56px; min-height: 100vh;
  font-variant-numeric: tabular-nums;
  -webkit-font-smoothing: antialiased;
}}
code {{ font-family: var(--mono); }}
.wrap {{ max-width: 1480px; margin: 0 auto; }}
.topbar {{
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 14px;
  padding: 18px 22px; margin-bottom: 20px; border-radius: var(--radius-hero);
  background: var(--hero-glow), var(--bg-elev); border: 1px solid var(--border); box-shadow: var(--shadow);
}}
.brand {{ display: flex; flex-direction: column; gap: 3px; }}
.brand-row {{ display: flex; align-items: center; gap: 12px; }}
.brand-mark {{
  width: 32px; height: 32px; border-radius: 10px;
  background: linear-gradient(135deg, var(--accent-deep), var(--accent2));
  color: #fff; font-weight: 700; display: inline-flex; align-items: center; justify-content: center; font-size: 15px;
}}
.logo-pill {{
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--accent-soft); padding: 4px 6px; border-radius: 13px; border: 1px solid var(--border);
}}
.logo-pill img {{ display: block; height: 38px; width: auto; filter: drop-shadow(0 2px 6px rgba(2, 6, 18, 0.25)); }}
h1 {{ margin: 0; font-size: 22px; font-weight: 700; letter-spacing: -0.025em; color: var(--text); }}
.sub {{ color: var(--muted); font-size: 12.5px; }}
.sub code {{ background: var(--card2); padding: 2px 7px; border-radius: 6px; font-size: 11.5px; color: var(--accent); border: 1px solid var(--border); }}
.nav-actions {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
.nav-pill {{
  text-decoration: none; color: var(--text-soft); font-size: 12.5px; font-weight: 600;
  padding: 8px 15px; border-radius: 999px; border: 1px solid var(--border); background: var(--card2);
  transition: all 0.16s ease; cursor: pointer; font-family: var(--sans);
}}
.nav-pill:hover {{ color: var(--text); border-color: var(--border-hi); transform: translateY(-1px); }}
.nav-pill.active {{
  color: var(--accent-ink); border-color: transparent;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
}}

/* KPI Deck */
.kpis {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 18px; }}
.kpi {{
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px 20px;
  box-shadow: var(--shadow); position: relative; overflow: hidden;
}}
.kpi::before {{
  content: ""; position: absolute; top: 0; left: 0; right: 0; height: 3px;
  background: linear-gradient(90deg, var(--accent), var(--accent2));
}}
.kpi:nth-child(2)::before {{ background: linear-gradient(90deg, var(--pink), var(--accent2)); }}
.kpi:nth-child(3)::before {{ background: linear-gradient(90deg, var(--good), var(--accent)); }}
.kpi:nth-child(4)::before {{ background: linear-gradient(90deg, var(--warn), var(--pink)); }}
.kpi .lbl {{ font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }}
.kpi .val {{ font-size: 26px; font-weight: 700; margin-top: 6px; letter-spacing: -0.02em; font-family: var(--mono); }}
.kpi .val.good {{ color: var(--good); }}

/* Top-3 Podium Spotlight */
.podium {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin-bottom: 18px; }}
.pod-card {{
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 18px 20px;
  box-shadow: var(--shadow); display: flex; flex-direction: column; gap: 9px; cursor: pointer;
  transition: transform 0.16s ease, border-color 0.16s ease;
}}
.pod-card:hover {{ transform: translateY(-2px); border-color: var(--border-hi); }}
.pod-card.p1 {{ border-top: 3px solid #fdd663; }}
.pod-card.p2 {{ border-top: 3px solid #b8c6e0; }}
.pod-card.p3 {{ border-top: 3px solid #f48fb1; }}
.pod-top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
.pod-model {{ font-size: 15px; font-weight: 700; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.pod-score {{ font-size: 24px; font-weight: 700; color: var(--good); font-family: var(--mono); }}
.pod-meta {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 12px; color: var(--muted); }}
.pod-bar {{ width: 100%; height: 6px; border-radius: 999px; background: var(--card2); overflow: hidden; }}
.pod-bar > span {{ display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--accent), var(--good)); }}

/* Controls */
.controls {{
  display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 18px;
  padding: 13px 16px; border-radius: var(--radius); background: var(--card); border: 1px solid var(--border);
}}
select, input, button {{
  background: var(--card2); color: var(--text); border: 1px solid var(--border);
  border-radius: var(--radius-sm); padding: 8px 13px; font-size: 13px; outline: none;
  font-family: var(--sans); transition: border-color 0.15s;
}}
select:hover, input:hover, button:hover {{ border-color: var(--border-hi); }}
input[type="text"], input[type="search"], input:not([type]) {{ min-width: 220px; flex: 1 1 220px; max-width: 360px; }}
button {{ cursor: pointer; font-weight: 600; }}
.mini-btn {{ padding: 5px 10px; font-size: 11.5px; border-radius: 8px; font-family: var(--mono); }}

/* Charts Grid */
.charts-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-bottom: 18px; }}
.panel {{
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 20px 22px;
  box-shadow: var(--shadow); min-width: 0;
}}
.panel-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 12px; }}
.panel-title {{ font-size: 15.5px; font-weight: 700; letter-spacing: -0.015em; display: flex; align-items: center; gap: 8px; }}
.panel-sub {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
.chart-controls {{ display: flex; flex-wrap: wrap; gap: 7px; align-items: center; }}
.chart-controls select {{ padding: 5px 9px; font-size: 12px; }}
.legend-bar {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-top: 10px; }}
.legend {{ display: flex; flex-wrap: wrap; gap: 6px; }}
.chip {{
  display: inline-flex; align-items: center; gap: 6px; padding: 4px 11px; border-radius: 999px;
  font-size: 12px; font-weight: 500; background: var(--card2); border: 1px solid var(--border);
  cursor: pointer; user-select: none; transition: all 0.14s ease;
}}
.chip:hover {{ border-color: var(--border-hi); }}
.chip.off {{ opacity: 0.34; text-decoration: line-through; }}
.chip .dot {{ width: 9px; height: 9px; border-radius: 50%; display: inline-block; }}
.svg-box {{ width: 100%; display: flex; justify-content: center; align-items: center; min-height: 345px; }}
svg {{ width: 100%; height: auto; max-height: 375px; overflow: visible; }}
svg text {{ font-family: var(--mono); }}
svg circle, svg polygon {{ transition: transform 0.14s ease; transform-box: fill-box; transform-origin: center; }}
svg circle[data-tip]:hover, svg polygon[data-tip]:hover {{ transform: scale(1.35); }}

/* Table with heatmap cells & sticky model col */
.tbl-wrap {{ overflow-x: auto; border-radius: var(--radius-sm); border: 1px solid var(--border); }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ padding: 10px 13px; border-bottom: 1px solid var(--border); text-align: left; font-size: 13px; white-space: nowrap; }}
th {{
  background: var(--card2); color: var(--accent); font-size: 11px; font-weight: 600; text-transform: uppercase;
  letter-spacing: 0.06em; cursor: pointer; user-select: none; position: sticky; top: 0; z-index: 2;
}}
th:hover {{ color: var(--text); }}
td.sticky-col, th.sticky-col {{ position: sticky; left: 0; background: var(--card); z-index: 1; }}
th.sticky-col {{ background: var(--card2); z-index: 3; }}
tbody tr {{ cursor: pointer; transition: background 0.12s ease; }}
tbody tr:hover td {{ background: var(--accent-soft); }}
tbody tr:last-child td {{ border-bottom: none; }}
.hm-hi {{ background: rgba(129, 201, 149, 0.14); color: var(--good); font-weight: 700; font-family: var(--mono); }}
.hm-mid {{ background: rgba(138, 180, 248, 0.10); color: var(--text); font-weight: 600; font-family: var(--mono); }}
.hm-low {{ background: rgba(253, 214, 99, 0.11); color: var(--warn); font-weight: 600; font-family: var(--mono); }}
.hm-bad {{ background: rgba(242, 139, 130, 0.12); color: var(--bad); font-weight: 600; font-family: var(--mono); }}

.rank {{
  display: inline-flex; align-items: center; justify-content: center; width: 25px; height: 25px;
  border-radius: 8px; font-weight: 700; font-size: 12px; font-family: var(--mono); background: var(--card2); color: var(--muted);
}}
.rank.r1 {{ background: linear-gradient(135deg, #fde047, #f59e0b); color: #1e1b0a; }}
.rank.r2 {{ background: linear-gradient(135deg, #e2e8f0, #94a3b8); color: #0f172a; }}
.rank.r3 {{ background: linear-gradient(135deg, #fdba74, #ea580c); color: #1f0d04; }}
.pill {{
  display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 10.5px; font-weight: 600;
  font-family: var(--mono); background: rgba(197, 138, 249, 0.14); color: var(--accent2); border: 1px solid rgba(197, 138, 249, 0.24);
}}
.pill.mlx {{ background: rgba(244, 143, 177, 0.18); color: var(--pink); border-color: rgba(244, 143, 177, 0.35); }}
.score {{ font-weight: 700; color: var(--good); font-family: var(--mono); }}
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
.dbar-card {{ background: var(--card2); border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 11px 13px; }}

.tooltip {{
  position: fixed; pointer-events: none; z-index: 999; display: none;
  background: rgba(6, 9, 19, 0.96); color: #f1f5ff; border: 1px solid var(--accent);
  border-radius: 12px; padding: 10px 13px; font-size: 12px; line-height: 1.5;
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
    <select id="quantSel"></select>
    <input id="searchBox" type="search" placeholder="Filter model / quant / MLX...">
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
          <div class="panel-sub">Hover any point for exact metrics</div>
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
const COLORS = ["#8ab4f8", "#f48fb1", "#81c995", "#fdd663", "#c58af9", "#f28b82", "#78d9ec", "#669df6", "#fcad70", "#d7aefb"];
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
  $("quantSel").innerHTML = ['<option value="all">All quants</option>']
    .concat((DATA.quants || []).map(a => `<option value="${{esc(a)}}">${{esc(a)}}</option>`)).join("");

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
  const qs = $("quantSel").value;
  const q = ($("searchBox").value || "").toLowerCase();
  const benches = activeBenches();
  return (DATA.models || []).filter(m => {{
    if (qs !== "all" && (m.quant || "") !== qs) return false;
    if (q && !(m.model + " " + (m.quant || "")).toLowerCase().includes(q)) return false;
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
  const memModels = rows.filter(m => m.est_mem_gb != null);
  const minMem = memModels.length ? Math.min(...memModels.map(m => m.est_mem_gb)) : null;
  $("kpis").innerHTML = `
    <div class="kpi"><div class="lbl">Leader (gbench)</div><div class="val good">${{top && top._avg != null ? top._avg.toFixed(1) + "%" : "–"}}</div><div class="sub">${{top ? esc(top.model) : "no runs"}}</div></div>
    <div class="kpi"><div class="lbl">Models</div><div class="val">${{rows.length}}</div><div class="sub">${{(DATA.quants || []).length}} quant(s)</div></div>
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
    const mlxBadge = m._isMlx ? '<span class="pill mlx">MLX</span>' : '';
    return `<div class="pod-card ${{pCls}}" data-inspect="${{esc(m.model)}}">
      <div class="pod-top"><span class="rank ${{rCls}}">${{i + 1}}</span><span class="sub">${{lbl}}</span><span class="pod-score">${{m._avg.toFixed(1)}}%</span></div>
      <div class="pod-model" title="${{esc(m.model)}}">${{esc(m.model)}}</div>
      <div class="pod-bar"><span style="width:${{Math.min(100, Math.max(0, m._avg)).toFixed(1)}}%"></span></div>
      <div class="pod-meta">${{mlxBadge}} <span>${{esc(m.quant || "–")}}</span> · <span>${{m._nBench}} bench</span>${{m.est_mem_gb != null ? ` · <span>${{m.est_mem_gb.toFixed(1)}} GiB</span>` : ""}}</div>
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
    const tipTxt = `<strong>${{esc(p.m.model)}}</strong><br>Quant: ${{esc(p.m.quant || "–")}}<br>${{esc(xLabel)}}: <strong>${{p.x.toFixed(2)}}</strong><br>${{esc(yLabel)}}: <strong>${{p.y.toFixed(1)}}%</strong>`;
    svg += `<circle cx="${{cx.toFixed(1)}}" cy="${{cy.toFixed(1)}}" r="6.4" fill="${{p.m._color}}" stroke="var(--bg)" stroke-width="1.6" style="cursor:pointer" data-tip="${{tipTxt}}"/>`;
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
        <div class="panel-title">◈ ${{esc(m.model)}}</div>
        <div class="panel-sub">Quant: ${{esc(m.quant || '–')}} · Memory: ${{m.est_mem_gb != null ? m.est_mem_gb.toFixed(2) + ' GiB' : '–'}} · Runs: ${{m.runs || 0}} · Updated: ${{esc(m.when || '–')}}</div>
      </div>
      <div style="display:flex;gap:6px;align-items:center">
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
    ["#", null, false], ["Model", "model", true], ["Quant", null, false], ["Mem GiB", "est_mem_gb", false],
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
    const mlxTag = m._isMlx ? ' <span class="pill mlx">MLX</span>' : '';
    const rCls = i === 0 ? "rank r1" : (i === 1 ? "rank r2" : (i === 2 ? "rank r3" : "rank"));
    return `<tr data-row="${{esc(m.model)}}"><td><span class="${{rCls}}">${{i + 1}}</span></td><td class="sticky-col"><span class="dot" style="background:${{m._color}};width:8px;height:8px;border-radius:50%;display:inline-block;margin-right:7px"></span><strong>${{esc(m.model)}}</strong>${{mlxTag}}</td><td>${{esc(m.quant || "–")}}</td><td>${{mem}}</td><td>${{avg}}</td>${{bCells}}${{pCells}}<td>${{esc(m.when || "–")}}</td></tr>`;
  }}).join("");

  $("tableCount").textContent = `${{sorted.length}} model(s)`;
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
  const header = ["model", "quant", "est_mem_gb", "mean_pct", ...benches];
  const lines = [header.join(",")].concat(rows.map(m => [
    JSON.stringify(m.model), JSON.stringify(m.quant || ""),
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
["pillarSel", "quantSel", "radarMode", "scatterX", "scatterY", "paretoToggle", "labelsToggle"].forEach(id => $(id).onchange = renderAll);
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
