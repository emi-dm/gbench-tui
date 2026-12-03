"""Offline interactive HTML documentation hub (`docs.html`) launchable from Home (`h`), Run, or `gbt docs`.

Shares the glassmorphic Dark/Light design language of `leaderboard.html` and `results.html`, and embeds
live `gbench` catalog categories & exact per-benchmark metrics from the installed `gbench` package.
"""
from __future__ import annotations

import html
from pathlib import Path

import gbench

from . import __version__, catalog, config, metrics, runner


def _esc(s: object) -> str:
    return html.escape(str(s or ""), quote=True)


def render_html() -> str:
    gb_ver = str(getattr(gbench, "__version__", "?"))
    cat = catalog.load()
    pillar_order = list(cat.get("pillars") or [])
    by_pillar: dict[str, list[dict]] = {}
    for s in cat.get("suites") or []:
        by_pillar.setdefault(s.get("pillar") or "OTHER", []).append(s)
    ordered_pillars = [p for p in pillar_order if p in by_pillar] + sorted(
        p for p in by_pillar if p not in pillar_order
    )
    met_map = {m.name: m for m in metrics.suite_metrics()}

    cat_cards: list[str] = []
    for pillar in ordered_pillars:
        suites = sorted(by_pillar[pillar], key=lambda x: (not x.get("light"), x["name"]))
        rows_html: list[str] = []
        for s in suites:
            m = met_map.get(s["name"])
            mtag = m.metric_tag if m else "—"
            mfull = m.metric_full if m else ""
            star = '<span class="badge accent">★ fast</span>' if s.get("light") else ""
            needs = "".join(f'<span class="badge warn">{_esc(n)}</span>' for n in (s.get("needs") or []))
            rows_html.append(
                f"<tr><td><code>{_esc(s['name'])}</code> {star}</td>"
                f"<td><span class='badge' title='{_esc(mfull)}'>{_esc(mtag)}</span></td>"
                f"<td>{needs or '<span class=muted>standard</span>'}</td></tr>"
            )
        cat_cards.append(
            f"<div class='card cat-card' data-search='{_esc(pillar.lower())} {_esc(' '.join(s['name'] for s in suites))}'>"
            f"<div class='cat-head'><h3>{_esc(pillar)}</h3><span class='pill'>{len(suites)} suites</span></div>"
            f"<table><thead><tr><th>Suite</th><th>Metric</th><th>Requirements</th></tr></thead>"
            f"<tbody>{''.join(rows_html)}</tbody></table></div>"
        )

    tier_rows = []
    for k, desc in runner.TIERS.items():
        default_badge = " <span class='badge ok'>DEFAULT</span>" if k == "evals" else ""
        detail = runner.TIER_SHORT_GUIDE.get(k, desc)
        tier_rows.append(
            f"<tr><td><code>{_esc(k)}</code>{default_badge}</td>"
            f"<td>{_esc(desc)}</td><td>{_esc(detail)}</td></tr>"
        )

    preset_rows = []
    for pk, pv in config.PRESETS.items():
        steps = " → ".join(st.get("tier", "") for st in (pv.get("steps") or []))
        preset_rows.append(
            f"<tr><td><code>{_esc(pk)}</code></td><td>{_esc(pv.get('label', pk))}</td>"
            f"<td><code>{_esc(steps)}</code></td><td>{_esc(pv.get('desc', ''))}</td></tr>"
        )

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>gbench-tui (gbt) · Interactive Guide &amp; Docs</title>
<style>
:root {{
  --bg: #0b0f1a; --bg2: #111829; --card: rgba(18, 25, 43, 0.78); --border: rgba(148, 163, 184, 0.18);
  --text: #e2e8f0; --muted: #94a3b8; --accent: #38bdf8; --accent2: #c084fc; --ok: #4ade80; --warn: #fbbf24; --pink: #f472b6;
  --code-bg: rgba(15, 23, 42, 0.9);
}}
[data-theme="light"] {{
  --bg: #f1f5f9; --bg2: #ffffff; --card: rgba(255, 255, 255, 0.88); --border: rgba(15, 23, 42, 0.12);
  --text: #0f172a; --muted: #475569; --accent: #0284c7; --accent2: #7c3aed; --ok: #16a34a; --warn: #d97706; --pink: #db2777;
  --code-bg: #e2e8f0;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
  background: radial-gradient(circle at 15% 10%, rgba(56,189,248,0.14), transparent 38%),
              radial-gradient(circle at 85% 20%, rgba(192,132,252,0.13), transparent 40%), var(--bg);
  color: var(--text); line-height: 1.6;
}}
.layout {{ display: grid; grid-template-columns: 260px 1fr; min-height: 100vh; }}
aside {{
  position: sticky; top: 0; height: 100vh; overflow-y: auto; padding: 24px 18px;
  background: var(--bg2); border-right: 1px solid var(--border);
}}
.brand {{ font-size: 1.15rem; font-weight: 800; letter-spacing: 0.02em; display: flex; align-items: center; gap: 8px; }}
.brand span {{ background: linear-gradient(135deg, var(--accent), var(--accent2)); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }}
.ver-pills {{ display: flex; gap: 6px; flex-wrap: wrap; margin: 10px 0 16px; }}
.pill {{ font-size: 0.72rem; font-weight: 600; padding: 3px 9px; border-radius: 999px; border: 1px solid var(--border); background: var(--card); color: var(--muted); }}
.pill.ok {{ color: var(--ok); border-color: rgba(74,222,128,0.35); }}
nav a {{
  display: block; padding: 8px 11px; margin: 3px 0; border-radius: 9px; color: var(--muted);
  text-decoration: none; font-size: 0.9rem; font-weight: 500; transition: 0.15s;
}}
nav a:hover {{ background: rgba(56,189,248,0.12); color: var(--text); }}
.nav-group {{ font-size: 0.7rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); margin: 16px 0 6px 8px; opacity: 0.8; }}
.ext-links {{ margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--border); display: flex; flex-direction: column; gap: 6px; }}
.btn {{
  cursor: pointer; border: 1px solid var(--border); background: var(--card); color: var(--text);
  padding: 7px 12px; border-radius: 9px; font-size: 0.82rem; font-weight: 600; text-decoration: none; text-align: center;
}}
.btn:hover {{ border-color: var(--accent); color: var(--accent); }}
main {{ padding: 32px 44px 72px; max-width: 1120px; }}
.topbar {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 24px; }}
.search {{
  flex: 1; min-width: 240px; max-width: 440px; padding: 10px 14px; border-radius: 11px;
  border: 1px solid var(--border); background: var(--card); color: var(--text); font-size: 0.92rem;
}}
h1 {{ font-size: 2rem; margin: 0 0 8px; }}
h2 {{ font-size: 1.38rem; margin: 34px 0 12px; padding-bottom: 6px; border-bottom: 1px solid var(--border); }}
h3 {{ font-size: 1.05rem; margin: 0 0 8px; }}
.lead {{ color: var(--muted); font-size: 1rem; margin: 0 0 22px; }}
.card {{
  background: var(--card); border: 1px solid var(--border); border-radius: 14px;
  padding: 18px 20px; margin-bottom: 16px; backdrop-filter: blur(12px);
}}
.grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px; }}
.pipeline {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; margin: 14px 0 20px; }}
.step {{
  background: var(--card); border: 1px solid var(--border); border-radius: 13px; padding: 14px 16px;
  border-top: 3px solid var(--accent);
}}
.step:nth-child(2) {{ border-top-color: var(--accent2); }}
.step:nth-child(3) {{ border-top-color: var(--pink); }}
.step:nth-child(4) {{ border-top-color: var(--ok); }}
.step-num {{ font-size: 0.72rem; font-weight: 800; text-transform: uppercase; letter-spacing: 0.08em; color: var(--accent); }}
code, pre {{ font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }}
code {{ background: var(--code-bg); padding: 2px 6px; border-radius: 6px; font-size: 0.85em; }}
pre {{ background: var(--code-bg); padding: 14px 16px; border-radius: 11px; overflow-x: auto; border: 1px solid var(--border); font-size: 0.86rem; }}
table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
th, td {{ text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }}
th {{ font-size: 0.76rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }}
.badge {{ display: inline-block; font-size: 0.72rem; font-weight: 600; padding: 2px 7px; border-radius: 6px; background: var(--code-bg); color: var(--muted); margin-right: 4px; }}
.badge.ok {{ background: rgba(74,222,128,0.16); color: var(--ok); }}
.badge.accent {{ background: rgba(56,189,248,0.16); color: var(--accent); }}
.badge.warn {{ background: rgba(251,191,36,0.16); color: var(--warn); }}
.cat-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }}
.muted {{ color: var(--muted); }}
kbd {{
  display: inline-block; padding: 2px 7px; font-size: 0.8rem; font-weight: 700; border-radius: 6px;
  border: 1px solid var(--border); background: var(--code-bg); color: var(--accent);
}}
.hidden {{ display: none !important; }}
@media (max-width: 860px) {{
  .layout {{ grid-template-columns: 1fr; }}
  aside {{ position: static; height: auto; }}
  main {{ padding: 20px; }}
}}
</style>
</head>
<body>
<div class="layout">
  <aside>
    <div class="brand">◆ <span>gbench-tui</span></div>
    <div class="ver-pills">
      <span class="pill ok">gbench {_esc(gb_ver)}</span>
      <span class="pill">gbt v{_esc(__version__)}</span>
    </div>
    <nav>
      <div class="nav-group">Start</div>
      <a href="#quickstart">5-Minute Quickstart</a>
      <a href="#how-runs-work">How a Full Run Works</a>
      <a href="#tiers">Tiers &amp; Presets</a>
      <div class="nav-group">Core Features</div>
      <a href="#categories">Eval Categories ({len(cat.get('suites') or [])})</a>
      <a href="#providers">Providers &amp; Load/Unload</a>
      <a href="#hf-mem">hf-mem &amp; LoRA Arena</a>
      <a href="#db-web">SQLite, Datasette &amp; Spaces</a>
      <div class="nav-group">Reference</div>
      <a href="#shortcuts">TUI Shortcuts</a>
      <a href="#cli">CLI Reference</a>
    </nav>
    <div class="ext-links">
      <a class="btn" href="leaderboard.html">★ Open Leaderboard</a>
      <a class="btn" href="results.html">≡ Open Results &amp; Traces</a>
      <button class="btn" id="themeBtn">◐ Toggle Dark / Light</button>
    </div>
  </aside>

  <main>
    <div class="topbar">
      <div>
        <h1>gbench-tui (<code>gbt</code>) Guide</h1>
        <p class="lead">Faithful TUI, CLI, SQLite DB &amp; offline web dashboards backed directly by Google DeepMind's <code>gbench {_esc(gb_ver)}</code>.</p>
      </div>
      <input class="search" id="searchInput" type="search" placeholder="Filter suites, tiers, shortcuts, commands…">
    </div>

    <section id="quickstart" class="searchable" data-search="quickstart tutorial install discover run">
      <h2>1. 5-Minute Quickstart</h2>
      <div class="card">
        <pre><code># Install gbt + gbench + hf-mem
uv sync
uv sync --extra datasette   # optional: Datasette + datasette-charts

# Auto-discover Ollama, Docker Model Runner, llama-server, LM Studio &amp; vLLM
uv run gbt discover --add

# Launch the interactive TUI
uv run gbt</code></pre>
        <p>Inside the TUI: press <kbd>1</kbd> to manage providers &amp; load/unload models, <kbd>m</kbd> to estimate memory with <code>hf-mem</code>, <kbd>2</kbd> to run <code>evals</code> (default), <kbd>3</kbd> for <strong>Arena</strong>, <kbd>6</kbd> for <strong>Leaderboard</strong>, and <kbd>S</kbd> for <strong>SQLite &amp; Datasette</strong>.</p>
      </div>
    </section>

    <section id="how-runs-work" class="searchable" data-search="full run lifecycle pipeline gbench steps what does a run do">
      <h2>2. How a Complete <code>gbench</code> Run Works</h2>
      <p class="muted">Every evaluation executes <code>python -m gbench.cli</code> directly — <code>gbt</code> never modifies or invents scores.</p>
      <div class="pipeline">
        <div class="step">
          <div class="step-num">Step 1 · Target Ready</div>
          <h3>Load / Probe Provider</h3>
          <p class="muted">For local GGUFs, <code>gbt</code> starts <code>llama-server</code> (with <code>--lora</code> / <code>--lora-scaled</code> if set). For Ollama, Docker Model Runner, LM Studio, vLLM, or remote APIs, it verifies <code>/v1/models</code>.</p>
        </div>
        <div class="step">
          <div class="step-num">Step 2 · Native Execution</div>
          <h3>Run <code>gbench.cli</code></h3>
          <p class="muted">Sends official prompts to <code>--remote-endpoint</code>, applies native <code>--tags lora:&lt;name&gt;</code>, and streams real-time progress via <code>ProgressTracker</code> to <strong>4 · Live run</strong>.</p>
        </div>
        <div class="step">
          <div class="step-num">Step 3 · Verbatim Artifacts</div>
          <h3>Save Scores &amp; Traces</h3>
          <p class="muted">Writes official JSON summaries, per-sample prompt/response traces, scaffold IDs, and hardware metadata into a timestamped folder inside <code>results_dir</code>.</p>
        </div>
        <div class="step">
          <div class="step-num">Step 4 · Analyze &amp; Share</div>
          <h3>Leaderboard, DB &amp; Export</h3>
          <p class="muted">Compare A vs B (<code>d</code>), diff Base vs LoRA (<code>b</code>), view Radar/Pareto charts (<code>leaderboard.html</code>), query SQLite/Datasette (<code>S</code>), or export Parquet datasets (<code>9</code>).</p>
        </div>
      </div>
    </section>

    <section id="tiers" class="searchable" data-search="tiers evals golden perf quality preflight presets smoke core coding">
      <h2>3. Tiers &amp; Presets Explained</h2>
      <div class="card">
        <h3>Execution Tiers (<code>evals</code> is the default)</h3>
        <table>
          <thead><tr><th>Tier</th><th>Summary</th><th>What it actually does</th></tr></thead>
          <tbody>{''.join(tier_rows)}</tbody>
        </table>
      </div>
      <div class="card">
        <h3>Built-in Multi-Step Presets</h3>
        <p class="muted">Pick a <strong>Preset</strong> in <strong>2 · Run</strong> or <strong>3 · Arena</strong> to run multiple tiers back-to-back automatically.</p>
        <table>
          <thead><tr><th>Preset</th><th>Label</th><th>Steps</th><th>Description</th></tr></thead>
          <tbody>{''.join(preset_rows)}</tbody>
        </table>
      </div>
    </section>

    <section id="categories">
      <h2>4. Official <code>gbench</code> Eval Categories &amp; Suites</h2>
      <p class="muted">In <strong>2 · Run → Eval suites</strong>, tasks are grouped by these exact official <code>gbench</code> categories. Press <kbd>Space</kbd> to toggle one suite or <kbd>c</kbd> to toggle an entire category.</p>
      <div class="grid-2">{''.join(cat_cards)}</div>
    </section>

    <section id="providers" class="searchable" data-search="providers llama.cpp ollama docker model runner lm studio vllm load unload pull">
      <h2>5. Providers &amp; Model Lifecycle (Load / Unload / Pull)</h2>
      <div class="card">
        <p>In <strong>1 · Endpoints</strong>, models are automatically grouped by provider with live memory residency badges (<code>● LOADED</code>, <code>◐ READY</code>, <code>○ OFF</code>).</p>
        <table>
          <thead><tr><th>Provider</th><th>Load (<kbd>s</kbd>)</th><th>Unload (<kbd>u</kbd>)</th><th>Pull (<kbd>P</kbd>)</th></tr></thead>
          <tbody>
            <tr><td><strong>llama.cpp (GGUF)</strong></td><td>Starts <code>llama-server</code> (+ <code>--lora</code> / <code>--lora-scaled</code>)</td><td>Stops <code>llama-server</code> process cleanly</td><td>Import local GGUFs via <kbd>g</kbd> / <kbd>F</kbd></td></tr>
            <tr><td><strong>Ollama</strong></td><td>Loads into VRAM/RAM (<code>/api/generate</code> <code>keep_alive</code>)</td><td>Unloads immediately (<code>keep_alive: 0</code>)</td><td>Runs live <code>ollama pull &lt;model&gt;</code></td></tr>
            <tr><td><strong>Docker Model Runner</strong></td><td>Warms model via <code>:12434/engines/v1</code></td><td>Runs <code>docker model unload &lt;model&gt;</code></td><td>Runs live <code>docker model pull &lt;model&gt;</code></td></tr>
            <tr><td><strong>LM Studio</strong></td><td>Runs <code>lms load</code> or chat warm-up</td><td>Runs <code>lms unload</code></td><td>Download inside LM Studio</td></tr>
            <tr><td><strong>vLLM / Remote API</strong></td><td>Verifies &amp; warms endpoint</td><td>Managed externally</td><td>Configured via URL + env var</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <section id="hf-mem" class="searchable" data-search="hf-mem memory vram kv cache lora arena scale sweep">
      <h2>6. Visual <code>hf-mem</code> &amp; LoRA Arena</h2>
      <div class="grid-2">
        <div class="card">
          <h3>Interactive <code>hf-mem</code> Screen (<kbd>m</kbd> / <kbd>M</kbd>)</h3>
          <p class="muted">Inspects safetensors / GGUF / ONNX headers with zero weight downloads and displays proportional memory bars for <strong>Weights</strong>, <strong>KV Cache</strong>, <strong>Overhead</strong>, and <strong>LoRA</strong> against your GPU/RAM capacity.</p>
          <p>Inside the screen, recalculate live with <kbd>c</kbd> (context length), <kbd>b</kbd> (batch size), <kbd>k</kbd> (KV cache dtype), <kbd>g</kbd> (target GPU GiB), or <kbd>m</kbd> (switch model).</p>
        </div>
        <div class="card">
          <h3>Contenders &amp; LoRA Scale Arena (<kbd>3</kbd>)</h3>
          <p class="muted">Compare multiple models/quants under one preset (stopping <code>llama-server</code> between contenders), or sweep one LoRA across scales (<code>0.0, 0.5, 0.75, 1.0, 1.25</code>) and press <kbd>b</kbd> in Results/Leaderboard for a 1-key <strong>Base vs LoRA diff</strong>.</p>
        </div>
      </div>
    </section>

    <section id="db-web" class="searchable" data-search="sqlite database datasette charts hugging face space leaderboard results html">
      <h2>7. SQLite DB, Datasette + <code>datasette-charts</code> &amp; Hugging Face Spaces</h2>
      <div class="card">
        <pre><code>uv run gbt db sync                                # sync local runs + metrics + optional reference DB
uv run gbt db explore                             # launch Datasette + datasette-charts on :8001
uv run gbt db init-space -o ./hf-gbench-space     # scaffold a ready-to-push Hugging Face Docker Space
uv run gbt leaderboard --write                    # generate leaderboard.html (Radar + Pareto Frontier)
uv run gbt results-web --open                     # generate &amp; open results.html (Traces &amp; A/B diff)</code></pre>
      </div>
    </section>

    <section id="shortcuts" class="searchable" data-search="shortcuts keyboard keys home themes">
      <h2>8. Key TUI Shortcuts</h2>
      <div class="card">
        <table>
          <thead><tr><th>Screen</th><th>Essential Keys</th></tr></thead>
          <tbody>
            <tr><td><strong>Home</strong></td><td><kbd>1</kbd>–<kbd>9</kbd>, <kbd>g</kbd>, <kbd>s</kbd> open screen · <kbd>S</kbd> SQLite/Datasette · <kbd>h</kbd> Docs (web) · <kbd>W</kbd> gbench web · <kbd>t</kbd>/<kbd>T</kbd> 17 themes · <kbd>q</kbd> quit</td></tr>
            <tr><td><strong>1 · Endpoints</strong></td><td><kbd>s</kbd> Load · <kbd>u</kbd> Unload · <kbd>P</kbd> Pull · <kbd>D</kbd> Discover · <kbd>m</kbd>/<kbd>M</kbd> hf-mem · <kbd>l</kbd> LoRA · <kbd>g</kbd>/<kbd>F</kbd> GGUF · <kbd>Space</kbd> active · <kbd>t</kbd> test</td></tr>
            <tr><td><strong>2 · Run / Picker</strong></td><td><kbd>Enter</kbd> edit/pick · <kbd>Space</kbd> toggle suite · <kbd>c</kbd> toggle entire category · <kbd>/</kbd> filter · <kbd>i</kbd> suite card</td></tr>
            <tr><td><strong>5 · Results</strong></td><td><kbd>Enter</kbd> details/traces · <kbd>d</kbd> Compare A/B · <kbd>b</kbd> Base vs LoRA · <kbd>M</kbd> Merge shards · <kbd>o</kbd> results.html · <kbd>x</kbd> export</td></tr>
            <tr><td><strong>6 · Leaderboard</strong></td><td><kbd>Enter</kbd> breakdown · <kbd>p</kbd> pillar · <kbd>b</kbd> Base vs LoRA · <kbd>c</kbd> comparable · <kbd>w</kbd>/<kbd>o</kbd> write/open leaderboard.html</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <section id="cli" class="searchable" data-search="cli commands gbt discover mem run arena metrics db export docs">
      <h2>9. CLI Quick Reference</h2>
      <div class="card">
        <pre><code>uv run gbt                                    # launch curses TUI
uv run gbt docs --open                        # generate &amp; open this docs.html in browser
uv run gbt discover --add                     # discover local inference providers
uv run gbt import-gguf ~/models --add         # import GGUFs via binary header scan
uv run gbt mem google/gemma-3-4b-it --ctx 8192
uv run gbt metrics --pillar Coding            # exact per-benchmark gbench metrics
uv run gbt run --tier evals --evals gsm8k cruxeval --eval-limit 20
uv run gbt arena --preset smoke --endpoints ep1 ep2
uv run gbt compare &lt;run_a&gt; &lt;run_b&gt;
uv run gbt merge shard-0 shard-1 -o merged
uv run gbt export -o ./dataset --format parquet --schema chatml</code></pre>
      </div>
    </section>
  </main>
</div>
<script>
const themeBtn = document.getElementById('themeBtn');
themeBtn.addEventListener('click', () => {{
  const el = document.documentElement;
  el.dataset.theme = el.dataset.theme === 'dark' ? 'light' : 'dark';
}});
const searchInput = document.getElementById('searchInput');
searchInput.addEventListener('input', () => {{
  const q = searchInput.value.trim().toLowerCase();
  document.querySelectorAll('.cat-card, .searchable').forEach(el => {{
    if (!q) {{ el.classList.remove('hidden'); return; }}
    const hay = ((el.dataset.search || '') + ' ' + el.textContent).toLowerCase();
    el.classList.toggle('hidden', !hay.includes(q));
  }});
}});
</script>
</body>
</html>
"""


def write(s: config.Settings | None = None, out_path: Path | None = None) -> Path:
    """Write self-contained interactive `docs.html` into `results_dir` (or `out_path`)."""
    if out_path is None:
        settings = s or config.load()
        base = settings.results_path
        base.mkdir(parents=True, exist_ok=True)
        out_path = base / "docs.html"
    else:
        out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_html(), encoding="utf-8")
    return out_path
