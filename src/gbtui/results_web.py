"""Self-contained offline interactive Results & Traces web dashboard (`results.html`).

Shares the exact unified design system of `leaderboard.html` and `docs/`, displaying verbatim
`gbench` run history, timeline area/dot plot, score progress bars with exact metric tooltips,
Compare A vs B diff, Copy CLI button, and searchable/filterable sample trace inspector.
"""
from __future__ import annotations

import html
import json
import time
from pathlib import Path

from . import branding, metrics, results as R, theme as T
from .config import Settings

_MAX_TRACES_PER_RUN = 250


def build_payload(runs: list[R.Run], *, include_traces: bool = True) -> dict:
    """Serialize verbatim gbench runs, scores, and capped sample traces for offline HTML inspection."""
    metric_map = {m.name.lower(): m for m in metrics.suite_metrics()}
    out_runs: list[dict] = []
    total_traces = 0

    for r in runs:
        scores_out = []
        pct_vals = []
        for s in r.scores:
            bm = metric_map.get(s.name.lower())
            scores_out.append({
                "kind": s.kind,
                "name": s.name,
                "pillar": s.pillar,
                "metric_tag": bm.metric_tag if bm else s.unit,
                "metric_full": bm.metric_full if bm else "",
                "value": s.value,
                "unit": s.unit,
                "n": s.n,
                "correct": s.correct,
                "status": s.status,
                "scaffold_id": s.scaffold_id,
            })
            if s.unit == "%" and isinstance(s.value, (int, float)):
                pct_vals.append(float(s.value))

        traces_out = []
        if include_traces:
            for item in R.samples(r)[:_MAX_TRACES_PER_RUN]:
                traces_out.append({
                    "suite": item["suite"],
                    "idx": str(item["idx"]),
                    "sample_key": item.get("sample_key") or "",
                    "category": item.get("category") or "",
                    "score_detail": item.get("score_detail") or "",
                    "passed": item["passed"],
                    "prompt": item["prompt"][:4000],
                    "reasoning": item["reasoning"][:3000],
                    "response": item["response"][:4000],
                    "gold": item["gold"][:1200],
                    "tool_calls": item.get("tool_calls") or [],
                    "decode_tok_s": item.get("decode_tok_s"),
                    "completion_tokens": item.get("completion_tokens"),
                    "finish_reason": item.get("finish_reason") or "",
                    "error": item["error"][:600],
                })
            total_traces += len(traces_out)

        out_runs.append({
            "id": r.id,
            "model": r.model_label,
            "base_model": r.base_model,
            "quant": r.quant,
            "is_mlx": "backend:mlx" in (r.tags or []) or "mlx" in (r.model_label or "").lower(),
            "tier": r.tier,
            "status": r.status,
            "when": r.when,
            "started": r.started,
            "duration": round(r.elapsed, 1),
            "headline": r.headline,
            "mean_pct": round(sum(pct_vals) / len(pct_vals), 2) if pct_vals else None,
            "gbench_commit": r.gbench_commit,
            "notes": r.notes,
            "tags": r.tags,
            "valid": r.valid,
            "invalid_reason": r.invalid_reason,
            "cmd": r.cmd,
            "scores": scores_out,
            "traces": traces_out,
        })

    return {
        "updated": time.strftime("%Y-%m-%d %H:%M"),
        "total_traces": total_traces,
        "runs": out_runs,
    }


def to_html(runs: list[R.Run], *, theme_name: str | None = None, include_traces: bool = True) -> str:
    data_json = json.dumps(build_payload(runs, include_traces=include_traces), ensure_ascii=False).replace("</", "<\\/")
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
<title>gbench Results &amp; Traces Explorer</title>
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
  --code-bg: #090e1c;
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
  --code-bg: #f2f6fc;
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
h1 {{ margin: 0; font-size: 22px; font-weight: 700; letter-spacing: -0.025em; }}
.sub {{ color: var(--muted); font-size: 12.5px; margin-top: 3px; }}
.sub code {{ background: var(--card2); padding: 2px 7px; border-radius: 6px; font-size: 11.5px; color: var(--accent); border: 1px solid var(--border); }}
.nav-actions {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
.nav-pill {{
  text-decoration: none; color: var(--text-soft); font-size: 12.5px; font-weight: 600;
  padding: 8px 15px; border-radius: 999px; border: 1px solid var(--border); background: var(--card2);
  transition: all 0.16s ease; cursor: pointer; font-family: var(--sans);
}}
.nav-pill:hover {{ color: var(--text); border-color: var(--border-hi); transform: translateY(-1px); }}
.nav-pill.active {{ color: var(--accent-ink); border-color: transparent; background: linear-gradient(135deg, var(--accent), var(--accent2)); }}

.kpis {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 18px; }}
.kpi {{
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px 20px;
  box-shadow: var(--shadow); position: relative; overflow: hidden;
}}
.kpi::before {{ content: ""; position: absolute; top: 0; left: 0; right: 0; height: 3px; background: linear-gradient(90deg, var(--accent), var(--accent2)); }}
.kpi:nth-child(2)::before {{ background: linear-gradient(90deg, var(--good), var(--accent)); }}
.kpi:nth-child(3)::before {{ background: linear-gradient(90deg, var(--pink), var(--accent2)); }}
.kpi:nth-child(4)::before {{ background: linear-gradient(90deg, var(--warn), var(--pink)); }}
.kpi .lbl {{ font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }}
.kpi .val {{ font-size: 26px; font-weight: 700; margin-top: 6px; letter-spacing: -0.02em; font-family: var(--mono); }}
.kpi .val.good {{ color: var(--good); }}

.controls {{
  display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 18px;
  padding: 13px 16px; border-radius: var(--radius); background: var(--card); border: 1px solid var(--border);
}}
select, input, button {{
  background: var(--card2); color: var(--text); border: 1px solid var(--border);
  border-radius: var(--radius-sm); padding: 8px 13px; font-size: 13px; outline: none;
  font-family: var(--sans); transition: border-color 0.15s, background 0.15s;
}}
select:hover, input:hover, button:hover {{ border-color: var(--border-hi); }}
button {{ cursor: pointer; font-weight: 600; }}
input[type="search"], input:not([type]) {{ min-width: 210px; flex: 1 1 210px; max-width: 340px; }}

.grid-2 {{ display: grid; grid-template-columns: minmax(320px, 0.95fr) minmax(0, 1.35fr); gap: 16px; margin-bottom: 18px; align-items: start; }}
.panel {{
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 20px 22px;
  box-shadow: var(--shadow); min-width: 0;
}}
.panel-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; }}
.panel-title {{ font-size: 15.5px; font-weight: 700; letter-spacing: -0.015em; display: flex; align-items: center; gap: 8px; }}

.run-list {{ display: flex; flex-direction: column; gap: 8px; max-height: 680px; overflow-y: auto; padding-right: 4px; }}
.run-card {{
  padding: 13px 15px; border-radius: var(--radius-sm); background: var(--card2); border: 1px solid var(--border);
  cursor: pointer; transition: all 0.15s ease;
}}
.run-card:hover {{ border-color: var(--border-hi); transform: translateX(2px); }}
.run-card.sel {{ border-color: var(--accent); background: var(--accent-soft); }}
.run-top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
.run-id {{ font-family: var(--mono); font-weight: 600; font-size: 12.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.badge {{
  display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 10.5px; font-weight: 600;
  font-family: var(--mono); text-transform: uppercase; letter-spacing: 0.04em;
}}
.b-ok {{ background: rgba(129, 201, 149, 0.16); color: var(--good); }}
.b-fail {{ background: rgba(242, 139, 130, 0.16); color: var(--bad); }}
.b-warn {{ background: rgba(253, 214, 99, 0.16); color: var(--warn); }}
.b-tier {{ background: rgba(197, 138, 249, 0.16); color: var(--accent2); }}
.b-mlx {{ background: rgba(138, 180, 248, 0.16); color: var(--accent); }}

.tbl-wrap {{ overflow-x: auto; border: 1px solid var(--border); border-radius: var(--radius-sm); margin-top: 8px; }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ padding: 10px 12px; border-bottom: 1px solid var(--border); text-align: left; font-size: 12.5px; }}
tr:last-child td {{ border-bottom: none; }}
th {{ background: var(--card2); color: var(--accent); font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.06em; white-space: nowrap; }}
.bar-mini {{ display: inline-block; width: 64px; height: 6px; border-radius: 999px; background: var(--card2); vertical-align: middle; margin-left: 8px; overflow: hidden; }}
.bar-mini > span {{ display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--accent), var(--good)); }}

.tab-group {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
.tab-btn {{ padding: 5px 12px; font-size: 12px; border-radius: 999px; background: var(--card2); color: var(--text-soft); border: 1px solid var(--border); }}
.tab-btn.active {{ background: var(--accent-soft); color: var(--accent); border-color: var(--accent); }}

.trace-toolbar {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 10px 0 12px; }}
.trace-item {{
  background: var(--card2); border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 11px 14px; margin-bottom: 10px;
}}
.trace-item[open] {{ border-color: var(--border-hi); }}
.trace-item summary {{ cursor: pointer; font-weight: 600; font-size: 13px; display: flex; justify-content: space-between; align-items: center; gap: 10px; }}
.trace-summary-left {{ display: flex; align-items: center; gap: 7px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.trace-summary-right {{ display: flex; align-items: center; gap: 6px; flex-shrink: 0; }}
.trace-meta-row {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin: 9px 0 6px; font-size: 11.5px; color: var(--muted); }}
.trace-split {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-top: 6px; }}
.trace-stack {{ display: flex; flex-direction: column; gap: 8px; margin-top: 6px; }}
.trace-head-row {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin: 8px 0 4px; }}
.trace-lbl {{ font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }}
.trace-lbl.prompt {{ color: var(--accent); }}
.trace-lbl.resp {{ color: var(--pink); }}
.trace-lbl.reason {{ color: var(--accent2); }}
.trace-lbl.gold {{ color: var(--good); }}
.trace-lbl.err {{ color: var(--bad); }}
.mini-copy {{ padding: 3px 9px; font-size: 11px; border-radius: 8px; font-family: var(--mono); }}
.pager-bar {{ display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-top: 10px; padding-top: 8px; border-top: 1px solid var(--border); font-size: 12px; color: var(--muted); }}
pre {{
  white-space: pre-wrap; word-break: break-word; background: var(--code-bg); border: 1px solid var(--border);
  border-radius: 10px; padding: 11px 13px; font-size: 12px; line-height: 1.55; margin: 0; max-height: 320px; overflow-y: auto;
  font-family: var(--mono);
}}
pre.reason {{ border-left: 3px solid var(--accent2); }}
pre.gold {{ border-left: 3px solid var(--good); }}
pre.err {{ border-left: 3px solid var(--bad); }}

/* Full-screen Focus Modal for comfortable trace reading (←/→ prev/next, Esc close) */
.modal-backdrop {{
  position: fixed; inset: 0; z-index: 900; background: rgba(4, 7, 15, 0.78); backdrop-filter: blur(8px);
  display: none; align-items: center; justify-content: center; padding: 20px;
}}
.modal-backdrop.open {{ display: flex; }}
.modal-box {{
  width: 100%; max-width: 1180px; max-height: 90vh; overflow-y: auto;
  background: var(--bg-elev); border: 1px solid var(--border-hi); border-radius: var(--radius-hero);
  padding: 22px 26px; box-shadow: 0 24px 60px rgba(0, 0, 0, 0.6);
}}
.modal-box pre {{ max-height: 48vh; }}
@media (max-width: 900px) {{ .trace-split {{ grid-template-columns: 1fr; }} }}

.svg-box {{ width: 100%; min-height: 225px; }}
svg {{ width: 100%; height: auto; max-height: 250px; overflow: visible; }}
svg text {{ font-family: var(--mono); }}
.diff-pos {{ color: var(--good); font-weight: 700; font-family: var(--mono); }}
.diff-neg {{ color: var(--bad); font-weight: 700; font-family: var(--mono); }}
.tooltip {{
  position: fixed; pointer-events: none; z-index: 999; display: none;
  background: rgba(6, 9, 19, 0.96); color: #f1f5ff; border: 1px solid var(--accent);
  border-radius: 12px; padding: 10px 13px; font-size: 12px; box-shadow: 0 12px 30px rgba(0, 0, 0, 0.5);
}}
@media (max-width: 980px) {{
  .grid-2 {{ grid-template-columns: 1fr; }}
  .kpis {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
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
    <div>
      <div class="brand-row">
        {logo_el}
        <h1>Results &amp; Traces Explorer</h1>
      </div>
      <div class="sub">Verbatim <code>gbench</code> runs, per-suite scores, A vs B diff &amp; sample traces · theme: {t_label} · updated <span id="upd"></span></div>
    </div>
    <nav class="nav-actions">
      <a class="nav-pill" href="leaderboard.html">★ Leaderboard</a>
      <a class="nav-pill active" href="results.html">≡ Results &amp; Traces</a>
      <a class="nav-pill" href="docs/index.html">▤ Docs</a>
      <button class="nav-pill" id="modeBtn" type="button">◐ Theme</button>
    </nav>
  </header>

  <section class="kpis" id="kpis"></section>

  <section class="panel" style="margin-bottom:18px">
    <div class="panel-head">
      <div class="panel-title">◉ Run Score Timeline</div>
      <div class="sub">Chronological gbench runs · click any dot to inspect</div>
    </div>
    <div class="svg-box" id="timelineBox"></div>
  </section>

  <div class="controls">
    <input id="qBox" type="search" placeholder="Filter run ID, model, tag, note...">
    <select id="tierSel"><option value="all">All tiers</option><option value="evals">evals</option><option value="golden">golden</option><option value="perf">perf</option><option value="quality">quality</option></select>
    <select id="statusSel"><option value="all">All statuses</option><option value="ok">ok</option><option value="failed">failed</option><option value="cancelled">cancelled</option></select>
    <select id="cmpA"></select>
    <select id="cmpB"></select>
    <button id="cmpBtn" type="button">⇄ Diff A vs B</button>
  </div>

  <section class="panel" id="diffPanel" style="display:none;margin-bottom:18px"></section>

  <section class="grid-2">
    <div class="panel">
      <div class="panel-head">
        <div class="panel-title">≡ Runs History</div>
        <div class="sub" id="runCount"></div>
      </div>
      <div class="run-list" id="runList"></div>
    </div>

    <div class="panel" id="detailPane">
      <div class="sub">Select a run on the left to inspect verbatim gbench scores &amp; sample traces.</div>
    </div>
  </section>
</div>
<div class="tooltip" id="tip"></div>
<div class="modal-backdrop" id="traceModal">
  <div class="modal-box" id="traceModalBox"></div>
</div>

<script>
const DATA = {data_json};
const $ = id => document.getElementById(id);
const tip = $("tip");
let selectedId = DATA.runs[0]?.id || null;
let traceFilter = "all";
let traceSuite = "all";
let traceQuery = "";
let traceLayout = "split";   // split | stack
let tracePage = 0;
const TRACE_PAGE_SIZE = 20;
let currentTraces = [];
let modalIdx = -1;

const savedTheme = localStorage.getItem("gbt_docs_theme");
if (savedTheme === "light" || savedTheme === "dark") document.documentElement.dataset.theme = savedTheme;
$("upd").textContent = DATA.updated || "";
$("modeBtn").onclick = () => {{
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("gbt_docs_theme", next);
}};

function esc(s) {{ return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;"); }}
function showTip(ev, h) {{ tip.innerHTML = h; tip.style.display = "block"; tip.style.left = Math.min(window.innerWidth-310, ev.clientX+12)+"px"; tip.style.top = Math.min(window.innerHeight-120, ev.clientY+12)+"px"; }}
function hideTip() {{ tip.style.display = "none"; }}

function filteredRuns() {{
  const q = ($("qBox").value || "").toLowerCase();
  const tier = $("tierSel").value;
  const st = $("statusSel").value;
  return (DATA.runs || []).filter(r => {{
    if (tier !== "all" && r.tier !== tier) return false;
    if (st !== "all" && r.status !== st) return false;
    if (q && !(r.id + " " + r.model + " " + r.headline + " " + (r.notes||"") + " " + (r.tags||[]).join(" ")).toLowerCase().includes(q)) return false;
    return true;
  }});
}}

function initCompareSelects() {{
  const opts = (DATA.runs || []).map(r => `<option value="${{esc(r.id)}}">${{esc(r.id)}} (${{esc(r.model)}})</option>`).join("");
  $("cmpA").innerHTML = '<option value="">Run A…</option>' + opts;
  $("cmpB").innerHTML = '<option value="">Run B…</option>' + opts;
}}

function renderKpis(runs) {{
  const ok = runs.filter(r => r.status === "ok").length;
  const models = new Set(runs.map(r => r.model)).size;
  const best = runs.map(r => r.mean_pct).filter(v => typeof v === "number");
  const topPct = best.length ? Math.max(...best) : null;
  $("kpis").innerHTML = `
    <div class="kpi"><div class="lbl">Total Runs</div><div class="val">${{runs.length}}</div><div class="sub">${{ok}} completed ok</div></div>
    <div class="kpi"><div class="lbl">Peak Run Score</div><div class="val good">${{topPct != null ? topPct.toFixed(1) + "%" : "–"}}</div><div class="sub">${{runs.length ? Math.round(ok * 100 / runs.length) : 0}}% success rate</div></div>
    <div class="kpi"><div class="lbl">Models</div><div class="val">${{models}}</div><div class="sub">distinct model ids</div></div>
    <div class="kpi"><div class="lbl">Embedded Traces</div><div class="val">${{DATA.total_traces || 0}}</div><div class="sub">verbatim sample_traces</div></div>
  `;
}}

function renderTimeline(runs) {{
  const box = $("timelineBox");
  const pts = [...runs].filter(r => typeof r.mean_pct === "number").reverse();
  if (!pts.length) {{ box.innerHTML = '<div class="sub">No percentage-scored runs to plot yet.</div>'; return; }}
  const W = 1140, H = 230, padL = 48, padR = 26, padT = 18, padB = 34;
  const pw = W - padL - padR, ph = H - padT - padB;
  const sx = i => padL + (pts.length === 1 ? pw / 2 : (i / (pts.length - 1)) * pw);
  const sy = v => padT + ph - (Math.max(0, Math.min(100, v)) / 100) * ph;
  let svg = `<svg viewBox="0 0 ${{W}} ${{H}}"><defs><linearGradient id="tlGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--accent)" stop-opacity="0.28"/><stop offset="100%" stop-color="var(--accent)" stop-opacity="0.01"/></linearGradient></defs>`;
  for (const lv of [0, 25, 50, 75, 100]) {{
    const yy = sy(lv);
    svg += `<line x1="${{padL}}" y1="${{yy}}" x2="${{W - padR}}" y2="${{yy}}" stroke="var(--border)" stroke-dasharray="3 3"/>`;
    svg += `<text x="${{padL - 8}}" y="${{yy + 3}}" fill="var(--muted)" font-size="10" text-anchor="end">${{lv}}%</text>`;
  }}
  if (pts.length >= 2) {{
    const d = pts.map((r, i) => `${{i ? "L" : "M"}}${{sx(i).toFixed(1)}},${{sy(r.mean_pct).toFixed(1)}}`).join(" ");
    const areaD = d + ` L${{sx(pts.length - 1).toFixed(1)}},${{(H - padB).toFixed(1)}} L${{sx(0).toFixed(1)}},${{(H - padB).toFixed(1)}} Z`;
    svg += `<path d="${{areaD}}" fill="url(#tlGrad)"/>`;
    svg += `<path d="${{d}}" fill="none" stroke="var(--accent)" stroke-width="2.2" opacity="0.85"/>`;
  }}
  pts.forEach((r, i) => {{
    const cx = sx(i), cy = sy(r.mean_pct);
    const col = "var(--accent)";
    const isSel = r.id === selectedId;
    const tt = `<strong>${{esc(r.id)}}</strong><br>${{esc(r.model)}}<br>Mean: <strong>${{r.mean_pct.toFixed(1)}}%</strong> · ${{esc(r.when)}}`;
    if (isSel) {{
      svg += `<circle cx="${{cx.toFixed(1)}}" cy="${{cy.toFixed(1)}}" r="11" fill="none" stroke="var(--good)" stroke-width="2" opacity="0.8"/>`;
    }}
    svg += `<circle cx="${{cx.toFixed(1)}}" cy="${{cy.toFixed(1)}}" r="6" fill="${{col}}" stroke="var(--bg)" stroke-width="1.6" style="cursor:pointer" data-id="${{esc(r.id)}}" data-tip="${{tt}}"/>`;
  }});
  svg += "</svg>";
  box.innerHTML = svg;
  box.querySelectorAll("[data-id]").forEach(el => {{
    el.onclick = () => {{ selectedId = el.getAttribute("data-id"); traceSuite = "all"; renderAll(); }};
    el.onmousemove = ev => showTip(ev, el.getAttribute("data-tip"));
    el.onmouseleave = hideTip;
  }});
}}

function renderDetail(run) {{
  const pane = $("detailPane");
  if (!run) {{ pane.innerHTML = '<div class="sub">No run selected.</div>'; return; }}
  const sRows = (run.scores || []).map(s => {{
    const isPct = s.unit === "%" && typeof s.value === "number";
    const bar = isPct ? `<span class="bar-mini"><span style="width:${{Math.min(100, Math.max(0, s.value)).toFixed(1)}}%"></span></span>` : "";
    return `<tr>
      <td><span class="badge b-tier">${{esc(s.kind)}}</span></td>
      <td><strong>${{esc(s.name)}}</strong><div class="sub">${{esc(s.pillar)}}</div></td>
      <td><code title="${{esc(s.metric_full || s.metric_tag)}}">${{esc(s.metric_tag)}}</code></td>
      <td><strong>${{s.value != null ? Number(s.value).toFixed(2) + esc(s.unit) : "–"}}</strong>${{bar}}</td>
      <td>${{s.n || "–"}}</td>
      <td><code>${{esc((s.scaffold_id || "–").slice(0, 12))}}</code></td>
    </tr>`;
  }}).join("");

  const allTraces = run.traces || [];
  const suites = [...new Set(allTraces.map(t => t.suite))].sort();
  if (traceSuite !== "all" && !suites.includes(traceSuite)) traceSuite = "all";
  const nPass = allTraces.filter(t => t.passed === true).length;
  const nFail = allTraces.filter(t => t.passed === false).length;
  const traces = allTraces.filter(t => {{
    if (traceFilter === "passed" && t.passed !== true) return false;
    if (traceFilter === "failed" && t.passed !== false) return false;
    if (traceSuite !== "all" && t.suite !== traceSuite) return false;
    if (traceQuery) {{
      const hay = (t.suite + " " + (t.category||"") + " " + (t.sample_key||"") + " " + (t.score_detail||"") + " " + t.prompt + " " + t.response + " " + (t.error || "")).toLowerCase();
      if (!hay.includes(traceQuery.toLowerCase())) return false;
    }}
    return true;
  }});
  currentTraces = traces;
  const maxPage = Math.max(0, Math.ceil(traces.length / TRACE_PAGE_SIZE) - 1);
  if (tracePage > maxPage) tracePage = maxPage;
  const startIdx = tracePage * TRACE_PAGE_SIZE;
  const pageTraces = traces.slice(startIdx, startIdx + TRACE_PAGE_SIZE);

  function renderTraceBody(t) {{
    const metaBadges = [
      t.category ? `<span class="badge b-tier">${{esc(t.category)}}</span>` : "",
      t.sample_key ? `<code>${{esc(t.sample_key)}}</code>` : "",
      t.score_detail ? `<span>${{esc(t.score_detail)}}</span>` : "",
      t.completion_tokens ? `<span>${{t.completion_tokens}} tok</span>` : "",
      typeof t.decode_tok_s === "number" ? `<span>${{t.decode_tok_s.toFixed(1)}} tok/s</span>` : "",
      t.finish_reason ? `<span>finish: ${{esc(t.finish_reason)}}</span>` : "",
    ].filter(Boolean).join(" · ");
    const tcHtml = (t.tool_calls && t.tool_calls.length) ? `<div class="trace-head-row"><span class="trace-lbl">Tool Calls</span></div><pre>${{esc(JSON.stringify(t.tool_calls, null, 2))}}</pre>` : "";
    const layoutCls = traceLayout === "split" ? "trace-split" : "trace-stack";
    return `
      ${{metaBadges ? `<div class="trace-meta-row">${{metaBadges}}</div>` : ""}}
      <div class="${{layoutCls}}">
        <div>
          <div class="trace-head-row"><span class="trace-lbl prompt">Prompt / Messages</span><button type="button" class="mini-copy" data-copy="${{esc(t.prompt)}}">Copy</button></div>
          <pre>${{esc(t.prompt || "(empty prompt)")}}</pre>
        </div>
        <div>
          <div class="trace-head-row"><span class="trace-lbl resp">Model Response</span><button type="button" class="mini-copy" data-copy="${{esc(t.response)}}">Copy</button></div>
          <pre>${{esc(t.response || "(empty response)")}}</pre>
        </div>
      </div>
      ${{t.reasoning ? `<div class="trace-head-row"><span class="trace-lbl reason">Reasoning / &lt;think&gt;</span></div><pre class="reason">${{esc(t.reasoning)}}</pre>` : ""}}
      ${{tcHtml}}
      ${{t.gold ? `<div class="trace-head-row"><span class="trace-lbl gold">Expected / Gold</span></div><pre class="gold">${{esc(t.gold)}}</pre>` : ""}}
      ${{t.error ? `<div class="trace-head-row"><span class="trace-lbl err">Error</span></div><pre class="err">${{esc(t.error)}}</pre>` : ""}}
    `;
  }}

  window._renderTraceBody = renderTraceBody;

  const tHtml = pageTraces.length ? pageTraces.map((t, pi) => {{
    const gIdx = startIdx + pi;
    const excerpt = (t.prompt || t.score_detail || "(empty)").replace(/\\s+/g, " ").slice(0, 78);
    const catPill = t.category ? `<span class="badge b-tier">${{esc(t.category)}}</span>` : "";
    const tpsPill = typeof t.decode_tok_s === "number" ? `<span class="sub">${{t.decode_tok_s.toFixed(0)}}t/s</span>` : "";
    return `<details class="trace-item">
      <summary>
        <span class="trace-summary-left">${{t.passed === true ? "✔" : (t.passed === false ? "✗" : "·")}} <strong>${{esc(t.suite)}}</strong> #${{esc(t.idx)}} ${{catPill}} <span style="color:var(--text-soft);font-weight:400">${{esc(excerpt)}}</span></span>
        <span class="trace-summary-right">${{tpsPill}} <button type="button" class="mini-copy" data-focus="${{gIdx}}">⤢ Focus</button> <span class="badge ${{t.passed === true ? 'b-ok' : 'b-fail'}}">${{t.passed === true ? 'PASS' : (t.passed === false ? 'FAIL' : 'N/A')}}</span></span>
      </summary>
      ${{renderTraceBody(t)}}
    </details>`;
  }}).join("") : '<div class="sub">No traces match this filter for this run.</div>';

  const pagerHtml = traces.length > TRACE_PAGE_SIZE ? `<div class="pager-bar">
    <span>Showing ${{startIdx + 1}}–${{Math.min(traces.length, startIdx + TRACE_PAGE_SIZE)}} of ${{traces.length}} traces</span>
    <div style="display:flex;gap:6px">
      <button type="button" class="mini-copy" id="prevTracePage" ${{tracePage === 0 ? "disabled" : ""}}>← Prev</button>
      <span>Page ${{tracePage + 1}} / ${{maxPage + 1}}</span>
      <button type="button" class="mini-copy" id="nextTracePage" ${{tracePage >= maxPage ? "disabled" : ""}}>Next →</button>
    </div>
  </div>` : "";

  const suiteOpts = ['<option value="all">All suites</option>'].concat(suites.map(s => `<option value="${{esc(s)}}" ${{s === traceSuite ? "selected" : ""}}>${{esc(s)}}</option>`)).join("");
  const badges = [
    `<span class="badge ${{run.status === 'ok' ? 'b-ok' : 'b-fail'}}">${{esc(run.status)}}</span>`,
    run.valid === false ? `<span class="badge b-warn" title="${{esc(run.invalid_reason || 'Marked invalid by human annotation')}}">⊘ INVALID</span>` : "",
    `<span class="badge b-tier">${{esc(run.tier)}}</span>`,
    run.is_mlx ? `<span class="badge b-mlx">MLX</span>` : "",
  ].filter(Boolean).join(" ");

  pane.innerHTML = `
    <div class="panel-head">
      <div>
        <div class="panel-title">${{esc(run.id)}}</div>
        <div class="sub">${{esc(run.model)}} · ${{esc(run.when)}} · ${{run.duration}}s${{run.gbench_commit ? ' · gbench@' + esc(run.gbench_commit.slice(0,8)) : ''}}</div>
      </div>
      <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">
        ${{badges}}
        ${{run.cmd ? `<button type="button" id="copyCmdBtn" style="padding:4px 9px;font-size:11.5px">Copy CLI</button>` : ""}}
      </div>
    </div>
    ${{run.valid === false ? `<div class="sub" style="margin-bottom:8px;color:var(--warn)">⊘ Marked invalid${{run.invalid_reason ? ': ' + esc(run.invalid_reason) : ''}}</div>` : ""}}
    ${{run.notes ? `<div class="sub" style="margin-bottom:8px">✎ ${{esc(run.notes)}}</div>` : ""}}
    <div class="tbl-wrap"><table><thead><tr><th>Kind</th><th>Benchmark</th><th>Metric</th><th>Value</th><th>N</th><th>Scaffold</th></tr></thead><tbody>${{sRows || '<tr><td colspan="6" class="sub">No scores</td></tr>'}}</tbody></table></div>
    <div class="panel-head" style="margin-top:18px;margin-bottom:6px">
      <div class="panel-title">Sample Traces (${{traces.length}} / ${{allTraces.length}})</div>
      <div class="tab-group">
        <button type="button" class="tab-btn ${{traceFilter === 'all' ? 'active' : ''}}" onclick="setTraceFilter('all')">All (${{allTraces.length}})</button>
        <button type="button" class="tab-btn ${{traceFilter === 'passed' ? 'active' : ''}}" onclick="setTraceFilter('passed')">Passed (${{nPass}})</button>
        <button type="button" class="tab-btn ${{traceFilter === 'failed' ? 'active' : ''}}" onclick="setTraceFilter('failed')">Failed (${{nFail}})</button>
      </div>
    </div>
    <div class="trace-toolbar">
      <select id="traceSuiteSel" style="padding:5px 9px;font-size:12px">${{suiteOpts}}</select>
      <input id="traceSearchBox" type="search" value="${{esc(traceQuery)}}" placeholder="Search prompt / response / category / error..." style="padding:5px 10px;font-size:12px;max-width:260px">
      <button type="button" id="layoutToggleBtn" style="padding:5px 9px;font-size:12px">${{traceLayout === 'split' ? '◫ Split' : '▤ Stacked'}}</button>
      <button type="button" id="toggleAllTracesBtn" style="padding:5px 9px;font-size:12px">Expand / Collapse</button>
    </div>
    <div id="traceListWrap" style="max-height:520px;overflow-y:auto">${{tHtml}}</div>
    ${{pagerHtml}}
  `;

  if ($("copyCmdBtn")) {{
    $("copyCmdBtn").onclick = () => {{
      if (navigator.clipboard && navigator.clipboard.writeText) {{
        navigator.clipboard.writeText(run.cmd).then(() => {{
          $("copyCmdBtn").textContent = "Copied ✓";
          setTimeout(() => {{ if ($("copyCmdBtn")) $("copyCmdBtn").textContent = "Copy CLI"; }}, 1400);
        }});
      }}
    }};
  }}
  $("traceSuiteSel").onchange = e => {{ traceSuite = e.target.value; tracePage = 0; renderDetail(run); }};
  $("traceSearchBox").oninput = e => {{ traceQuery = e.target.value; tracePage = 0; renderDetail(run); $("traceSearchBox").focus(); }};
  $("layoutToggleBtn").onclick = () => {{ traceLayout = traceLayout === "split" ? "stack" : "split"; renderDetail(run); }};
  $("toggleAllTracesBtn").onclick = () => {{
    const ds = [...$("traceListWrap").querySelectorAll("details.trace-item")];
    const openAny = ds.some(d => !d.open);
    ds.forEach(d => d.open = openAny);
  }};
  if ($("prevTracePage")) $("prevTracePage").onclick = () => {{ tracePage = Math.max(0, tracePage - 1); renderDetail(run); }};
  if ($("nextTracePage")) $("nextTracePage").onclick = () => {{ tracePage = Math.min(maxPage, tracePage + 1); renderDetail(run); }};
  pane.querySelectorAll("[data-copy]").forEach(btn => {{
    btn.onclick = ev => {{
      ev.stopPropagation();
      const txt = btn.getAttribute("data-copy") || "";
      if (navigator.clipboard && navigator.clipboard.writeText) {{
        navigator.clipboard.writeText(txt).then(() => {{ btn.textContent = "Copied ✓"; setTimeout(() => btn.textContent = "Copy", 1200); }});
      }}
    }};
  }});
  pane.querySelectorAll("[data-focus]").forEach(btn => {{
    btn.onclick = ev => {{
      ev.preventDefault(); ev.stopPropagation();
      openTraceModal(Number(btn.getAttribute("data-focus")));
    }};
  }});
}}

function openTraceModal(idx) {{
  if (!currentTraces.length) return;
  modalIdx = Math.max(0, Math.min(idx, currentTraces.length - 1));
  const t = currentTraces[modalIdx];
  const box = $("traceModalBox");
  box.innerHTML = `
    <div class="panel-head">
      <div class="panel-title">Trace ${{modalIdx + 1}} / ${{currentTraces.length}} · <code>${{esc(t.suite)}}</code> #${{esc(t.idx)}} <span class="badge ${{t.passed === true ? 'b-ok' : 'b-fail'}}">${{t.passed === true ? 'PASS' : (t.passed === false ? 'FAIL' : 'N/A')}}</span></div>
      <div style="display:flex;gap:6px">
        <button type="button" class="mini-copy" id="mPrev">← Prev</button>
        <button type="button" class="mini-copy" id="mNext">Next →</button>
        <button type="button" class="mini-copy" id="mClose">✕ Esc</button>
      </div>
    </div>
    ${{window._renderTraceBody(t)}}
  `;
  $("traceModal").classList.add("open");
  $("mPrev").onclick = () => openTraceModal((modalIdx - 1 + currentTraces.length) % currentTraces.length);
  $("mNext").onclick = () => openTraceModal((modalIdx + 1) % currentTraces.length);
  $("mClose").onclick = () => $("traceModal").classList.remove("open");
  box.querySelectorAll("[data-copy]").forEach(btn => {{
    btn.onclick = () => {{
      if (navigator.clipboard && navigator.clipboard.writeText) {{
        navigator.clipboard.writeText(btn.getAttribute("data-copy") || "").then(() => {{ btn.textContent = "Copied ✓"; setTimeout(() => btn.textContent = "Copy", 1200); }});
      }}
    }};
  }});
}}

$("traceModal").onclick = ev => {{ if (ev.target === $("traceModal")) $("traceModal").classList.remove("open"); }};
document.addEventListener("keydown", ev => {{
  if (!$("traceModal").classList.contains("open")) return;
  if (ev.key === "Escape") $("traceModal").classList.remove("open");
  else if (ev.key === "ArrowRight") openTraceModal((modalIdx + 1) % currentTraces.length);
  else if (ev.key === "ArrowLeft") openTraceModal((modalIdx - 1 + currentTraces.length) % currentTraces.length);
}});

window.setTraceFilter = f => {{ traceFilter = f; tracePage = 0; renderAll(); }};

$("cmpBtn").onclick = () => {{
  const idA = $("cmpA").value, idB = $("cmpB").value;
  const panel = $("diffPanel");
  if (!idA || !idB || idA === idB) {{ panel.style.display = "none"; return; }}
  const rA = DATA.runs.find(r => r.id === idA), rB = DATA.runs.find(r => r.id === idB);
  if (!rA || !rB) return;
  const mapA = Object.fromEntries(rA.scores.map(s => [s.name, s]));
  const mapB = Object.fromEntries(rB.scores.map(s => [s.name, s]));
  const names = [...new Set([...Object.keys(mapA), ...Object.keys(mapB)])].sort();
  let wins = 0, losses = 0;
  const rows = names.map(n => {{
    const a = mapA[n], b = mapB[n];
    const va = a?.value, vb = b?.value;
    const unit = (a || b)?.unit || "";
    const d = (typeof va === "number" && typeof vb === "number") ? (vb - va) : null;
    if (d != null && d > 0) wins++; else if (d != null && d < 0) losses++;
    const cls = d == null ? "" : (d > 0 ? "diff-pos" : (d < 0 ? "diff-neg" : ""));
    return `<tr><td><strong>${{esc(n)}}</strong></td><td>${{va != null ? va.toFixed(2)+esc(unit) : "–"}}</td><td>${{vb != null ? vb.toFixed(2)+esc(unit) : "–"}}</td><td class="${{cls}}">${{d != null ? (d >= 0 ? "+" : "") + d.toFixed(2) + esc(unit) : "–"}}</td></tr>`;
  }}).join("");
  panel.style.display = "block";
  panel.innerHTML = `<div class="panel-head">
    <div class="panel-title">⇄ Compare A vs B: ${{esc(rA.model)}} vs ${{esc(rB.model)}} <span class="badge b-ok">+${{wins}} improved</span> <span class="badge b-fail">-${{losses}} regressed</span></div>
    <button type="button" onclick="document.getElementById('diffPanel').style.display='none'">✕ Close</button>
  </div>
  <div class="tbl-wrap"><table><thead><tr><th>Benchmark</th><th>Run A (${{esc(rA.id)}})</th><th>Run B (${{esc(rB.id)}})</th><th>Delta (B − A)</th></tr></thead><tbody>${{rows}}</tbody></table></div>`;
}};

function renderAll() {{
  const runs = filteredRuns();
  renderKpis(runs);
  renderTimeline(runs);
  $("runCount").textContent = `${{runs.length}} run(s)`;
  if (!runs.some(r => r.id === selectedId)) selectedId = runs[0]?.id || null;
  $("runList").innerHTML = runs.map(r => `
    <div class="run-card ${{r.id === selectedId ? 'sel' : ''}}" data-rid="${{esc(r.id)}}">
      <div class="run-top">
        <span class="run-id">${{esc(r.id)}}</span>
        <span class="badge ${{r.status === 'ok' ? 'b-ok' : 'b-fail'}}">${{esc(r.status)}}</span>
      </div>
      <div class="sub" style="margin-top:5px">${{esc(r.model)}} · <span class="badge b-tier">${{esc(r.tier)}}</span> ${{r.valid === false ? '<span class="badge b-warn">⊘ INVALID</span> ' : ""}}${{r.is_mlx ? '<span class="badge b-mlx">MLX</span>' : ""}}</div>
      <div class="sub" style="margin-top:4px;color:var(--text-soft)">${{esc(r.headline)}}</div>
    </div>
  `).join("") || '<div class="sub">No runs match your filters.</div>';
  $("runList").querySelectorAll("[data-rid]").forEach(el => {{
    el.onclick = () => {{ selectedId = el.getAttribute("data-rid"); traceSuite = "all"; renderAll(); }};
  }});
  renderDetail(runs.find(r => r.id === selectedId));
}}

initCompareSelects();
["tierSel", "statusSel"].forEach(id => $(id).onchange = renderAll);
$("qBox").oninput = renderAll;
renderAll();
</script>
</body>
</html>
"""


def write(settings: Settings, *, include_traces: bool = True) -> Path:
    """Write `results.html` into `settings.results_path`."""
    runs = R.load_runs(settings.results_path)
    out = settings.results_path / "results.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(to_html(runs, theme_name=settings.theme, include_traces=include_traces), encoding="utf-8")
    return out
