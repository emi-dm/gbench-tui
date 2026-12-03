"""Self-contained offline interactive Results & Traces web dashboard (`results.html`).

Shares the exact glassmorphic design system of `leaderboard.html`, displaying verbatim `gbench`
run history, timeline scatter plot, per-run metric bars, A vs B diff, and sample trace inspector.
"""
from __future__ import annotations

import html
import json
import time
from pathlib import Path

from . import metrics, results as R, theme as T
from .config import Settings

_MAX_TRACES_PER_RUN = 120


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
                    "passed": item["passed"],
                    "prompt": item["prompt"][:1600],
                    "reasoning": item["reasoning"][:1600],
                    "response": item["response"][:1600],
                    "gold": item["gold"][:800],
                    "error": item["error"][:400],
                })
            total_traces += len(traces_out)

        out_runs.append({
            "id": r.id,
            "model": r.model_label,
            "base_model": r.base_model,
            "quant": r.quant,
            "adapter": r.adapter or "base",
            "is_lora": bool(r.adapter),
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
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>gbench Results &amp; Traces Explorer</title>
<style>
:root {{
  --bg: #070a12; --bg2: #0d1322; --card: rgba(17, 24, 42, 0.84); --card2: rgba(24, 34, 58, 0.92);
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
  margin: 0; font-family: "Inter", ui-sans-serif, system-ui, -apple-system, sans-serif;
  background:
    radial-gradient(900px circle at 10% -5%, rgba(56, 189, 248, 0.14), transparent 55%),
    radial-gradient(800px circle at 92% 0%, rgba(167, 139, 250, 0.13), transparent 52%),
    var(--bg);
  color: var(--text); padding: 20px 24px 48px; min-height: 100vh;
  font-variant-numeric: tabular-nums; transition: background 0.25s, color 0.25s;
}}
.wrap {{ max-width: 1460px; margin: 0 auto; }}
.topbar {{
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 14px;
  padding: 14px 20px; margin-bottom: 20px; border-radius: 16px;
  background: var(--card); border: 1px solid var(--border); box-shadow: var(--shadow);
  backdrop-filter: blur(14px);
}}
h1 {{
  margin: 0; font-size: 24px; font-weight: 800; letter-spacing: -0.025em;
  background: linear-gradient(95deg, var(--accent), var(--accent2) 55%, var(--pink));
  -webkit-background-clip: text; color: transparent;
}}
.sub {{ color: var(--muted); font-size: 12.5px; margin-top: 2px; }}
.nav-actions {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
.nav-pill {{
  text-decoration: none; color: var(--muted); font-size: 13px; font-weight: 600;
  padding: 7px 13px; border-radius: 999px; border: 1px solid var(--border); background: var(--card2);
  transition: all 0.18s ease;
}}
.nav-pill:hover {{ color: var(--text); border-color: var(--border-hi); }}
.nav-pill.active {{ color: #070a12; border-color: transparent; background: linear-gradient(95deg, var(--accent), var(--accent2)); }}
.kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 14px; margin-bottom: 18px; }}
.kpi {{
  background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 15px 18px;
  box-shadow: var(--shadow); position: relative; overflow: hidden;
}}
.kpi::before {{ content: ""; position: absolute; top: 0; left: 0; right: 0; height: 2px; background: linear-gradient(90deg, var(--accent), var(--pink), transparent); opacity: 0.7; }}
.kpi .lbl {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }}
.kpi .val {{ font-size: 25px; font-weight: 800; margin-top: 5px; }}
.kpi .val.good {{ color: var(--good); }}
.controls {{
  display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 18px;
  padding: 12px 14px; border-radius: 12px; background: var(--card); border: 1px solid var(--border);
}}
select, input, button {{
  background: var(--card2); color: var(--text); border: 1px solid var(--border);
  border-radius: 9px; padding: 7px 12px; font-size: 13px; outline: none;
}}
select:hover, input:hover, button:hover {{ border-color: var(--border-hi); }}
button {{ cursor: pointer; font-weight: 600; }}
input {{ min-width: 220px; flex: 1 1 220px; max-width: 340px; }}
.grid-2 {{ display: grid; grid-template-columns: 1.05fr 1.25fr; gap: 16px; margin-bottom: 18px; }}
.panel {{
  background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 18px 20px;
  box-shadow: var(--shadow); overflow: hidden;
}}
.panel-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 12px; }}
.panel-title {{ font-size: 15px; font-weight: 700; }}
.run-list {{ display: flex; flex-direction: column; gap: 8px; max-height: 560px; overflow-y: auto; padding-right: 4px; }}
.run-card {{
  padding: 12px 14px; border-radius: 12px; background: var(--card2); border: 1px solid var(--border);
  cursor: pointer; transition: all 0.15s ease;
}}
.run-card:hover {{ border-color: var(--border-hi); transform: translateX(2px); }}
.run-card.sel {{ border-color: var(--accent); box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.22); }}
.run-top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
.run-id {{ font-weight: 700; font-size: 13.5px; }}
.badge {{
  display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700;
  text-transform: uppercase; letter-spacing: 0.04em;
}}
.b-ok {{ background: rgba(52, 211, 153, 0.16); color: var(--good); }}
.b-fail {{ background: rgba(251, 113, 133, 0.16); color: var(--bad); }}
.b-tier {{ background: rgba(167, 139, 250, 0.16); color: var(--accent2); }}
.b-lora {{ background: rgba(244, 114, 182, 0.18); color: var(--pink); }}
table {{ width: 100%; border-collapse: collapse; margin-top: 8px; }}
th, td {{ padding: 9px 11px; border-bottom: 1px solid var(--border); text-align: left; font-size: 12.5px; }}
th {{ background: var(--card2); color: var(--accent); font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; }}
.trace-item {{
  background: var(--card2); border: 1px solid var(--border); border-radius: 11px; padding: 11px 13px; margin-bottom: 10px;
}}
.trace-item summary {{ cursor: pointer; font-weight: 600; font-size: 13px; display: flex; justify-content: space-between; gap: 10px; }}
pre {{
  white-space: pre-wrap; word-break: break-word; background: var(--bg2); border: 1px solid var(--border);
  border-radius: 8px; padding: 10px; font-size: 12px; margin: 6px 0; max-height: 260px; overflow-y: auto;
}}
.svg-box {{ width: 100%; min-height: 220px; }}
svg {{ width: 100%; height: auto; max-height: 240px; overflow: visible; }}
.diff-pos {{ color: var(--good); font-weight: 700; }}
.diff-neg {{ color: var(--bad); font-weight: 700; }}
.tooltip {{
  position: fixed; pointer-events: none; z-index: 999; display: none;
  background: rgba(7, 10, 18, 0.96); color: #f1f5f9; border: 1px solid var(--accent);
  border-radius: 10px; padding: 9px 12px; font-size: 12px; box-shadow: 0 12px 30px rgba(0, 0, 0, 0.5);
}}
@media (max-width: 960px) {{ .grid-2 {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<div class="wrap">
  <header class="topbar">
    <div>
      <h1>≡ gbench Results &amp; Traces Explorer</h1>
      <div class="sub">Verbatim <code>gbench</code> runs, per-suite scores, A vs B diff &amp; sample traces · theme: {t_label} · updated <span id="upd"></span></div>
    </div>
    <nav class="nav-actions">
      <a class="nav-pill" href="leaderboard.html">★ Leaderboard</a>
      <a class="nav-pill active" href="results.html">≡ Results &amp; Traces</a>
      <button id="modeBtn" type="button">◐ Light / Dark</button>
    </nav>
  </header>

  <section class="kpis" id="kpis"></section>

  <section class="panel" style="margin-bottom:18px">
    <div class="panel-head">
      <div class="panel-title">◉ Run Score Timeline (Dot Plot)</div>
      <div class="sub">Chronological gbench runs · ● base · ◆ LoRA · click any dot to inspect</div>
    </div>
    <div class="svg-box" id="timelineBox"></div>
  </section>

  <div class="controls">
    <input id="qBox" placeholder="Filter run ID, model, LoRA, tag, note...">
    <select id="tierSel"><option value="all">All tiers</option><option value="golden">golden</option><option value="evals">evals</option><option value="perf">perf</option><option value="quality">quality</option></select>
    <select id="statusSel"><option value="all">All statuses</option><option value="ok">ok</option><option value="failed">failed</option><option value="cancelled">cancelled</option></select>
    <select id="cmpA"></select>
    <select id="cmpB"></select>
    <button id="cmpBtn" type="button">⇄ Diff A vs B</button>
  </div>

  <section class="panel" id="diffPanel" style="display:none;margin-bottom:18px"></section>

  <section class="grid-2">
    <div class="panel">
      <div class="panel-head">
        <div class="panel-title">Runs History</div>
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

<script>
const DATA = {data_json};
const $ = id => document.getElementById(id);
const tip = $("tip");
let selectedId = DATA.runs[0]?.id || null;
let traceFilter = "all";

$("upd").textContent = DATA.updated || "";
$("modeBtn").onclick = () => document.body.classList.toggle("light");

function esc(s) {{ return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }}
function showTip(ev, h) {{ tip.innerHTML = h; tip.style.display = "block"; tip.style.left = Math.min(window.innerWidth-300, ev.clientX+12)+"px"; tip.style.top = Math.min(window.innerHeight-110, ev.clientY+12)+"px"; }}
function hideTip() {{ tip.style.display = "none"; }}

function filteredRuns() {{
  const q = ($("qBox").value || "").toLowerCase();
  const tier = $("tierSel").value;
  const st = $("statusSel").value;
  return (DATA.runs || []).filter(r => {{
    if (tier !== "all" && r.tier !== tier) return false;
    if (st !== "all" && r.status !== st) return false;
    if (q && !(r.id + " " + r.model + " " + r.adapter + " " + r.headline + " " + (r.notes||"") + " " + (r.tags||[]).join(" ")).toLowerCase().includes(q)) return false;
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
  const loras = new Set(runs.filter(r => r.is_lora).map(r => r.adapter)).size;
  $("kpis").innerHTML = `
    <div class="kpi"><div class="lbl">Total Runs</div><div class="val">${{runs.length}}</div><div class="sub">${{ok}} completed ok</div></div>
    <div class="kpi"><div class="lbl">Success Rate</div><div class="val good">${{runs.length ? Math.round(ok * 100 / runs.length) : 0}}%</div><div class="sub">gbench exit 0 / verdict</div></div>
    <div class="kpi"><div class="lbl">Models &amp; LoRAs</div><div class="val">${{models}}</div><div class="sub">${{loras}} LoRA adapter(s)</div></div>
    <div class="kpi"><div class="lbl">Embedded Traces</div><div class="val">${{DATA.total_traces || 0}}</div><div class="sub">verbatim sample_traces</div></div>
  `;
}}

function renderTimeline(runs) {{
  const box = $("timelineBox");
  const pts = [...runs].filter(r => typeof r.mean_pct === "number").reverse();
  if (!pts.length) {{ box.innerHTML = '<div class="sub">No percentage-scored runs to plot yet.</div>'; return; }}
  const W = 1100, H = 220, padL = 48, padR = 24, padT = 18, padB = 34;
  const pw = W - padL - padR, ph = H - padT - padB;
  const sx = i => padL + (pts.length === 1 ? pw / 2 : (i / (pts.length - 1)) * pw);
  const sy = v => padT + ph - (Math.max(0, Math.min(100, v)) / 100) * ph;
  let svg = `<svg viewBox="0 0 ${{W}} ${{H}}">`;
  for (const lv of [0, 25, 50, 75, 100]) {{
    const yy = sy(lv);
    svg += `<line x1="${{padL}}" y1="${{yy}}" x2="${{W - padR}}" y2="${{yy}}" stroke="var(--border)" stroke-dasharray="3 3"/>`;
    svg += `<text x="${{padL - 8}}" y="${{yy + 3}}" fill="var(--muted)" font-size="10" text-anchor="end">${{lv}}%</text>`;
  }}
  if (pts.length >= 2) {{
    const d = pts.map((r, i) => `${{i ? "L" : "M"}}${{sx(i).toFixed(1)}},${{sy(r.mean_pct).toFixed(1)}}`).join(" ");
    svg += `<path d="${{d}}" fill="none" stroke="var(--accent)" stroke-width="2" opacity="0.55"/>`;
  }}
  pts.forEach((r, i) => {{
    const cx = sx(i), cy = sy(r.mean_pct);
    const col = r.is_lora ? "var(--pink)" : "var(--accent)";
    const tt = `<strong>${{esc(r.id)}}</strong><br>${{esc(r.model)}}<br>Mean: <strong>${{r.mean_pct.toFixed(1)}}%</strong> · ${{esc(r.when)}}`;
    if (r.is_lora) {{
      svg += `<polygon points="${{cx}},${{cy-6}} ${{cx+6}},${{cy}} ${{cx}},${{cy+6}} ${{cx-6}},${{cy}}" fill="${{col}}" stroke="var(--bg)" stroke-width="1.5" style="cursor:pointer" data-id="${{esc(r.id)}}" data-tip="${{tt.replace(/"/g,'&quot;')}}"/>`;
    }} else {{
      svg += `<circle cx="${{cx.toFixed(1)}}" cy="${{cy.toFixed(1)}}" r="5.8" fill="${{col}}" stroke="var(--bg)" stroke-width="1.5" style="cursor:pointer" data-id="${{esc(r.id)}}" data-tip="${{tt.replace(/"/g,'&quot;')}}"/>`;
    }}
  }});
  svg += "</svg>";
  box.innerHTML = svg;
  box.querySelectorAll("[data-id]").forEach(el => {{
    el.onclick = () => {{ selectedId = el.getAttribute("data-id"); renderAll(); }};
    el.onmousemove = ev => showTip(ev, el.getAttribute("data-tip"));
    el.onmouseleave = hideTip;
  }});
}}

function renderDetail(run) {{
  const pane = $("detailPane");
  if (!run) {{ pane.innerHTML = '<div class="sub">No run selected.</div>'; return; }}
  const sRows = (run.scores || []).map(s => `
    <tr>
      <td><span class="badge b-tier">${{esc(s.kind)}}</span></td>
      <td><strong>${{esc(s.name)}}</strong><div class="sub">${{esc(s.pillar)}}</div></td>
      <td><code>${{esc(s.metric_tag)}}</code></td>
      <td><strong>${{s.value != null ? Number(s.value).toFixed(2) + esc(s.unit) : "–"}}</strong></td>
      <td>${{s.n || "–"}}</td>
      <td>${{esc(s.status || "–")}}</td>
      <td><code>${{esc((s.scaffold_id || "–").slice(0, 14))}}</code></td>
    </tr>
  `).join("");

  const traces = (run.traces || []).filter(t => {{
    if (traceFilter === "passed") return t.passed === true;
    if (traceFilter === "failed") return t.passed === false;
    return true;
  }});
  const tHtml = traces.length ? traces.map(t => `
    <details class="trace-item">
      <summary>
        <span>${{t.passed === true ? "✔" : (t.passed === false ? "✗" : "·")}} <strong>${{esc(t.suite)}}</strong> #${{esc(t.idx)}} — ${{esc(t.prompt.slice(0, 80))}}</span>
        <span class="badge ${{t.passed === true ? 'b-ok' : 'b-fail'}}">${{t.passed === true ? 'PASS' : (t.passed === false ? 'FAIL' : 'N/A')}}</span>
      </summary>
      <div class="sub" style="margin-top:8px">Prompt</div><pre>${{esc(t.prompt)}}</pre>
      ${{t.reasoning ? `<div class="sub">Reasoning</div><pre>${{esc(t.reasoning)}}</pre>` : ""}}
      <div class="sub">Response</div><pre>${{esc(t.response)}}</pre>
      ${{t.gold ? `<div class="sub">Gold</div><pre>${{esc(t.gold)}}</pre>` : ""}}
      ${{t.error ? `<div class="sub">Error</div><pre>${{esc(t.error)}}</pre>` : ""}}
    </details>
  `).join("") : '<div class="sub">No traces match this filter for this run.</div>';

  pane.innerHTML = `
    <div class="panel-head">
      <div>
        <div class="panel-title">${{esc(run.id)}}</div>
        <div class="sub">${{esc(run.model)}} · ${{esc(run.when)}} · ${{run.duration}}s${{run.gbench_commit ? ' · commit ' + esc(run.gbench_commit.slice(0,8)) : ''}}</div>
      </div>
      <span class="badge ${{run.status === 'ok' ? 'b-ok' : 'b-fail'}}">${{esc(run.status)}}</span>
    </div>
    ${{run.notes ? `<div class="sub" style="margin-bottom:8px">✎ ${{esc(run.notes)}}</div>` : ""}}
    <table><thead><tr><th>Kind</th><th>Benchmark</th><th>Metric</th><th>Value</th><th>N</th><th>Status</th><th>Scaffold</th></tr></thead><tbody>${{sRows || '<tr><td colspan="7" class="sub">No scores</td></tr>'}}</tbody></table>
    <div class="panel-head" style="margin-top:18px">
      <div class="panel-title">Sample Traces (${{traces.length}}/${{(run.traces||[]).length}})</div>
      <div style="display:flex;gap:6px">
        <button type="button" onclick="setTraceFilter('all')">All</button>
        <button type="button" onclick="setTraceFilter('passed')">Passed ✔</button>
        <button type="button" onclick="setTraceFilter('failed')">Failed ✗</button>
      </div>
    </div>
    <div style="max-height:420px;overflow-y:auto">${{tHtml}}</div>
  `;
}}

window.setTraceFilter = f => {{ traceFilter = f; renderAll(); }};

$("cmpBtn").onclick = () => {{
  const idA = $("cmpA").value, idB = $("cmpB").value;
  const panel = $("diffPanel");
  if (!idA || !idB || idA === idB) {{ panel.style.display = "none"; return; }}
  const rA = DATA.runs.find(r => r.id === idA), rB = DATA.runs.find(r => r.id === idB);
  if (!rA || !rB) return;
  const mapA = Object.fromEntries(rA.scores.map(s => [s.name, s]));
  const mapB = Object.fromEntries(rB.scores.map(s => [s.name, s]));
  const names = [...new Set([...Object.keys(mapA), ...Object.keys(mapB)])].sort();
  const rows = names.map(n => {{
    const a = mapA[n], b = mapB[n];
    const va = a?.value, vb = b?.value;
    const unit = (a || b)?.unit || "";
    const d = (typeof va === "number" && typeof vb === "number") ? (vb - va) : null;
    const cls = d == null ? "" : (d > 0 ? "diff-pos" : (d < 0 ? "diff-neg" : ""));
    return `<tr><td><strong>${{esc(n)}}</strong></td><td>${{va != null ? va.toFixed(2)+esc(unit) : "–"}}</td><td>${{vb != null ? vb.toFixed(2)+esc(unit) : "–"}}</td><td class="${{cls}}">${{d != null ? (d >= 0 ? "+" : "") + d.toFixed(2) + esc(unit) : "–"}}</td></tr>`;
  }}).join("");
  panel.style.display = "block";
  panel.innerHTML = `<div class="panel-head"><div class="panel-title">⇄ Compare A vs B: ${{esc(rA.model)}} vs ${{esc(rB.model)}}</div><button type="button" onclick="document.getElementById('diffPanel').style.display='none'">✕ Close</button></div><table><thead><tr><th>Benchmark</th><th>Run A (${{esc(rA.id)}})</th><th>Run B (${{esc(rB.id)}})</th><th>Delta (B − A)</th></tr></thead><tbody>${{rows}}</tbody></table>`;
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
      <div class="sub" style="margin-top:4px">${{esc(r.model)}} · <span class="badge b-tier">${{esc(r.tier)}}</span> ${{r.is_lora ? `<span class="badge b-lora">${{esc(r.adapter)}}</span>` : ""}}</div>
      <div class="sub" style="margin-top:4px;color:var(--text)">${{esc(r.headline)}}</div>
    </div>
  `).join("") || '<div class="sub">No runs match your filters.</div>';
  $("runList").querySelectorAll("[data-rid]").forEach(el => {{
    el.onclick = () => {{ selectedId = el.getAttribute("data-rid"); renderAll(); }};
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
