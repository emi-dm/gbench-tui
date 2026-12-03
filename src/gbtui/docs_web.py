"""Multi-page offline interactive HTML documentation site for `gbench-tui` (`gbt`).

Generates a clean, self-contained multi-page docs website (`docs/index.html`, `runs.html`,
`categories.html`, `providers.html`, `database.html`, `tui.html`, `cli.html` + shared `style.css`
and `app.js`) with a persistent navigation sidebar, Dark/Light theme switcher, copy-to-clipboard
code blocks, live `gbench` catalog categories & exact per-benchmark metrics, and zero external CDNs.
"""
from __future__ import annotations

import html
import json
import shutil
from pathlib import Path

import gbench

from . import __version__, branding, catalog, config, harness_lens as HL, metrics, runner, theme as T

PAGES: tuple[tuple[str, str, str, str], ...] = (
    ("index.html", "Quickstart", "Start", "5-minute tutorial, launch aliases & Agent Skill"),
    ("runs.html", "Runs & Tiers", "Core", "How a complete gbench run works, tiers & presets"),
    ("categories.html", "Eval Categories", "Core", "Live gbench suites grouped by pillar, metrics & CLI examples"),
    ("providers.html", "Providers & hf-mem", "Core", "llama.cpp, Ollama, Docker, MLX/GGUF, LoRA Arena & hf-mem"),
    ("harnesses.html", "Harness Lens", "Core", "Side-by-side coding-agent harness comparator & LoRA compatibility"),
    ("database.html", "DB & Datasette Charts", "Analyze", "SQLite ER schema, 9 Datasette-charts recipes, HF Spaces & web dashboards"),
    ("recipes.html", "Recipes & FAQ", "Analyze", "Real-world workflows, architecture diagram & troubleshooting FAQ"),
    ("tui.html", "TUI & Shortcuts", "Reference", "All 12 Command Center items, keybindings & 17 themes"),
    ("cli.html", "CLI Reference", "Reference", "Every gbt subcommand, flag & raw gbench pass-through"),
)


def _esc(s: object) -> str:
    return html.escape(str(s or ""), quote=True)


def _style_css() -> str:
    return """/* gbench-tui offline multi-page documentation — clean responsive layout, zero overflows */
:root {
  --bg: #0a0e1a;
  --bg-elev: #111827;
  --bg-card: #131c2e;
  --bg-subtle: #182338;
  --border: #24324a;
  --border-strong: #334666;
  --text: #e6edf7;
  --text-soft: #b8c6db;
  --muted: #8294b0;
  --accent: #38bdf8;
  --accent-soft: rgba(56, 189, 248, 0.14);
  --violet: #a78bfa;
  --pink: #f472b6;
  --green: #4ade80;
  --green-soft: rgba(74, 222, 128, 0.14);
  --amber: #fbbf24;
  --amber-soft: rgba(251, 191, 36, 0.14);
  --code-bg: #0c1322;
  --shadow: 0 8px 28px rgba(0, 0, 0, 0.28);
  --radius: 12px;
  --sidebar-w: 264px;
}

[data-theme="light"] {
  --bg: #f6f8fb;
  --bg-elev: #ffffff;
  --bg-card: #ffffff;
  --bg-subtle: #eef2f7;
  --border: #dbe3ee;
  --border-strong: #c2cfe0;
  --text: #0f172a;
  --text-soft: #334155;
  --muted: #64748b;
  --accent: #0284c7;
  --accent-soft: rgba(2, 132, 199, 0.10);
  --violet: #7c3aed;
  --pink: #db2777;
  --green: #16a34a;
  --green-soft: rgba(22, 163, 74, 0.12);
  --amber: #d97706;
  --amber-soft: rgba(217, 119, 6, 0.12);
  --code-bg: #f1f5f9;
  --shadow: 0 4px 18px rgba(15, 23, 42, 0.06);
}

*, *::before, *::after { box-sizing: border-box; }

html, body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
  font-size: 15px;
  line-height: 1.65;
  -webkit-font-smoothing: antialiased;
}

a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }

/* App Shell */
.shell {
  display: flex;
  min-height: 100vh;
}

/* Sidebar Navigation */
.sidebar {
  width: var(--sidebar-w);
  flex-shrink: 0;
  position: sticky;
  top: 0;
  height: 100vh;
  overflow-y: auto;
  background: var(--bg-elev);
  border-right: 1px solid var(--border);
  padding: 22px 16px 28px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.brand-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.brand {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  font-size: 1.1rem;
  font-weight: 800;
  color: var(--text);
  letter-spacing: -0.01em;
}
.brand:hover { text-decoration: none; }
.brand-logo-wrap {
  display: block;
  background: #ffffff;
  border-radius: 12px;
  padding: 7px 10px;
  border: 1px solid rgba(15, 23, 42, 0.08);
  box-shadow: 0 3px 10px rgba(0, 0, 0, 0.14);
}
.brand-logo {
  display: block;
  width: 100%;
  max-width: 210px;
  height: auto;
}
.schema-figure {
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 12px;
  margin: 14px 0 18px;
  box-shadow: var(--shadow);
}
.schema-figure img {
  display: block;
  width: 100%;
  height: auto;
  border-radius: 8px;
}
.schema-caption {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
  font-size: 0.82rem;
  color: #475569;
}
.brand-mark {
  width: 26px;
  height: 26px;
  border-radius: 7px;
  background: linear-gradient(135deg, var(--accent), var(--violet));
  color: #fff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 0.85rem;
  font-weight: 900;
}

.meta-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 0.72rem;
  font-weight: 600;
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  color: var(--text-soft);
  white-space: nowrap;
}
.pill.ok { color: var(--green); background: var(--green-soft); border-color: rgba(74, 222, 128, 0.30); }
.pill.accent { color: var(--accent); background: var(--accent-soft); border-color: rgba(56, 189, 248, 0.30); }
.pill.pink { color: var(--pink); background: rgba(244, 114, 182, 0.14); border-color: rgba(244, 114, 182, 0.32); }
.pill.warn { color: var(--amber); background: var(--amber-soft); border-color: rgba(251, 191, 36, 0.30); }

.nav-section {
  font-size: 0.7rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--muted);
  margin: 10px 0 4px 10px;
}

.nav-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.nav-link {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 11px;
  border-radius: 9px;
  color: var(--text-soft);
  font-size: 0.9rem;
  font-weight: 500;
  border: 1px solid transparent;
  transition: background 0.15s, color 0.15s, border-color 0.15s;
}
.nav-link:hover {
  background: var(--bg-subtle);
  color: var(--text);
  text-decoration: none;
}
.nav-link.active {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: rgba(56, 189, 248, 0.30);
  font-weight: 600;
}

.sidebar-footer {
  margin-top: auto;
  padding-top: 14px;
  border-top: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 8px 12px;
  border-radius: 9px;
  border: 1px solid var(--border);
  background: var(--bg-card);
  color: var(--text);
  font-size: 0.82rem;
  font-weight: 600;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.btn:hover {
  border-color: var(--accent);
  color: var(--accent);
  text-decoration: none;
}

/* Main Content Area */
.content-wrap {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  background: var(--bg-elev);
  border-bottom: 1px solid var(--border);
  padding: 12px 32px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.menu-toggle {
  display: none;
  padding: 6px 10px;
}

.crumb {
  font-size: 0.85rem;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.crumb strong { color: var(--text); }

.topbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

main {
  width: 100%;
  max-width: 980px;
  margin: 0 auto;
  padding: 34px 32px 64px;
}

/* Typography */
.page-hero {
  margin-bottom: 28px;
  padding-bottom: 20px;
  border-bottom: 1px solid var(--border);
}
.page-hero h1 {
  margin: 0 0 8px;
  font-size: 2rem;
  line-height: 1.2;
  letter-spacing: -0.02em;
}
.page-hero p {
  margin: 0;
  color: var(--text-soft);
  font-size: 1.02rem;
}

h2 {
  margin: 34px 0 12px;
  font-size: 1.32rem;
  letter-spacing: -0.01em;
  display: flex;
  align-items: center;
  gap: 10px;
}
h3 {
  margin: 0 0 8px;
  font-size: 1.02rem;
  color: var(--text);
}
p { margin: 0 0 12px; color: var(--text-soft); }
ul, ol { margin: 0 0 14px; padding-left: 22px; color: var(--text-soft); }
li { margin-bottom: 5px; }

/* Cards & Grids */
.card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px 22px;
  margin-bottom: 16px;
  box-shadow: var(--shadow);
  min-width: 0;
}

.grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  margin-bottom: 16px;
}

.grid-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 16px;
}

.grid-4 {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 18px;
}

.nav-card {
  display: block;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 18px 20px;
  transition: transform 0.15s, border-color 0.15s;
}
.nav-card:hover {
  transform: translateY(-2px);
  border-color: var(--accent);
  text-decoration: none;
}
.nav-card h3 { color: var(--text); margin-bottom: 5px; }
.nav-card p { margin: 0; font-size: 0.88rem; color: var(--muted); }

.step-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-top: 3px solid var(--accent);
  border-radius: var(--radius);
  padding: 16px 18px;
}
.step-card.s2 { border-top-color: var(--violet); }
.step-card.s3 { border-top-color: var(--pink); }
.step-card.s4 { border-top-color: var(--green); }
.step-tag {
  font-size: 0.72rem;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--accent);
  margin-bottom: 6px;
}

/* Callouts */
.callout {
  border-radius: var(--radius);
  padding: 14px 18px;
  margin: 16px 0;
  border: 1px solid var(--border);
  border-left: 4px solid var(--accent);
  background: var(--bg-subtle);
}
.callout.warn { border-left-color: var(--amber); }
.callout.ok { border-left-color: var(--green); }
.callout strong { color: var(--text); }

/* Code Blocks with Copy button */
code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.86em;
  background: var(--code-bg);
  border: 1px solid var(--border);
  padding: 1px 6px;
  border-radius: 6px;
  color: var(--text);
}

.code-wrap {
  position: relative;
  margin: 10px 0 16px;
}
pre {
  margin: 0;
  padding: 16px 18px;
  background: var(--code-bg);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow-x: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.86rem;
  line-height: 1.55;
  color: var(--text);
}
pre code {
  background: transparent;
  border: 0;
  padding: 0;
  font-size: inherit;
}
.copy-btn {
  position: absolute;
  top: 10px;
  right: 10px;
  padding: 4px 10px;
  font-size: 0.74rem;
  font-weight: 600;
  border-radius: 7px;
  border: 1px solid var(--border-strong);
  background: var(--bg-elev);
  color: var(--text-soft);
  cursor: pointer;
}
.copy-btn:hover { border-color: var(--accent); color: var(--accent); }

/* Tables — always full-width with safe horizontal scroll wrapper */
.table-wrap {
  width: 100%;
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--bg-card);
  margin-bottom: 18px;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.88rem;
}
th, td {
  text-align: left;
  padding: 11px 14px;
  border-bottom: 1px solid var(--border);
  vertical-align: top;
}
tr:last-child td { border-bottom: 0; }
th {
  background: var(--bg-subtle);
  font-size: 0.74rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--muted);
  white-space: nowrap;
}
td { color: var(--text-soft); }
td strong { color: var(--text); }

/* Keyboard badges */
kbd {
  display: inline-block;
  padding: 1px 7px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.78rem;
  font-weight: 700;
  color: var(--accent);
  background: var(--code-bg);
  border: 1px solid var(--border-strong);
  border-radius: 6px;
  box-shadow: inset 0 -1px 0 var(--border-strong);
}

/* Filter Bar & Category Tabs */
.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 16px;
}
.search-input {
  flex: 1;
  min-width: 220px;
  padding: 9px 14px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--bg-card);
  color: var(--text);
  font-size: 0.9rem;
}
.search-input:focus {
  outline: none;
  border-color: var(--accent);
}
.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-bottom: 18px;
}
.tab {
  padding: 6px 12px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--bg-card);
  color: var(--text-soft);
  font-size: 0.8rem;
  font-weight: 600;
  cursor: pointer;
}
.tab:hover { border-color: var(--accent); color: var(--text); }
.tab.active {
  background: var(--accent-soft);
  border-color: var(--accent);
  color: var(--accent);
}

/* Theme Swatches */
.swatch-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 10px;
}
.swatch {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 12px;
}
.swatch-name { font-weight: 700; font-size: 0.86rem; color: var(--text); }
.swatch-desc { font-size: 0.76rem; color: var(--muted); }

/* Prev / Next Page Footer */
.pager-nav {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin-top: 42px;
  padding-top: 22px;
  border-top: 1px solid var(--border);
}
.pager-link {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 14px 18px;
  border-radius: var(--radius);
  border: 1px solid var(--border);
  background: var(--bg-card);
}
.pager-link:hover { border-color: var(--accent); text-decoration: none; }
.pager-link.next { text-align: right; }
.pager-dir { font-size: 0.74rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }
.pager-title { font-size: 0.96rem; font-weight: 700; color: var(--text); }

.hidden { display: none !important; }

/* Responsive Breakpoints */
@media (max-width: 960px) {
  .grid-4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .grid-3 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 820px) {
  .sidebar {
    position: fixed;
    left: -100%;
    top: 0;
    z-index: 40;
    transition: left 0.2s ease;
    box-shadow: 0 0 40px rgba(0, 0, 0, 0.5);
  }
  .sidebar.open { left: 0; }
  .menu-toggle { display: inline-flex; }
  .topbar { padding: 10px 16px; }
  main { padding: 24px 18px 48px; }
  .grid-2, .grid-3, .grid-4, .pager-nav { grid-template-columns: 1fr; }
}
"""


def _app_js() -> str:
    return """(function () {
  // Persistent Dark / Light theme
  const saved = localStorage.getItem('gbt_docs_theme');
  if (saved === 'light' || saved === 'dark') {
    document.documentElement.dataset.theme = saved;
  }
  document.querySelectorAll('[data-toggle-theme]').forEach(btn => {
    btn.addEventListener('click', () => {
      const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = next;
      localStorage.setItem('gbt_docs_theme', next);
    });
  });

  // Mobile sidebar menu toggle
  const sidebar = document.getElementById('sidebar');
  document.querySelectorAll('[data-toggle-menu]').forEach(btn => {
    btn.addEventListener('click', () => sidebar && sidebar.classList.toggle('open'));
  });

  // Copy buttons on all code blocks
  document.querySelectorAll('pre').forEach(pre => {
    const wrap = document.createElement('div');
    wrap.className = 'code-wrap';
    pre.parentNode.insertBefore(wrap, pre);
    wrap.appendChild(pre);
    const btn = document.createElement('button');
    btn.className = 'copy-btn';
    btn.textContent = 'Copy';
    btn.addEventListener('click', () => {
      const txt = pre.innerText || pre.textContent || '';
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(txt).then(() => {
          btn.textContent = 'Copied ✓';
          setTimeout(() => (btn.textContent = 'Copy'), 1400);
        });
      }
    });
    wrap.appendChild(btn);
  });

  // Category tabs + instant filter (Categories & CLI pages)
  const search = document.getElementById('pageSearch');
  const fastToggle = document.getElementById('fastOnlyToggle');
  let activeTab = 'ALL';

  function applyFilters() {
    const q = (search ? search.value : '').trim().toLowerCase();
    const fastOnly = fastToggle ? fastToggle.checked : false;
    document.querySelectorAll('[data-filter-group]').forEach(sec => {
      const grp = sec.dataset.filterGroup || '';
      const tabMatch = activeTab === 'ALL' || grp === activeTab;
      if (!tabMatch) {
        sec.classList.add('hidden');
        return;
      }
      const rows = sec.querySelectorAll('tbody tr');
      if (rows.length) {
        let visible = 0;
        rows.forEach(tr => {
          const isFast = tr.dataset.fast === '1';
          const textOk = !q || tr.textContent.toLowerCase().includes(q) || grp.toLowerCase().includes(q);
          const show = textOk && (!fastOnly || isFast);
          tr.classList.toggle('hidden', !show);
          if (show) visible++;
        });
        sec.classList.toggle('hidden', visible === 0);
      } else {
        const show = !q || sec.textContent.toLowerCase().includes(q);
        sec.classList.toggle('hidden', !show);
      }
    });
  }

  document.querySelectorAll('[data-tab]').forEach(tab => {
    tab.addEventListener('click', () => {
      activeTab = tab.dataset.tab;
      document.querySelectorAll('[data-tab]').forEach(t => t.classList.toggle('active', t === tab));
      applyFilters();
    });
  });
  if (search) search.addEventListener('input', applyFilters);
  if (fastToggle) fastToggle.addEventListener('change', applyFilters);
})();
"""


def _layout(active_file: str, page_title: str, subtitle: str, body_html: str) -> str:
    gb_ver = str(getattr(gbench, "__version__", "?"))
    idx = next((i for i, p in enumerate(PAGES) if p[0] == active_file), 0)
    prev_p = PAGES[idx - 1] if idx > 0 else None
    next_p = PAGES[idx + 1] if idx + 1 < len(PAGES) else None

    nav_groups: list[str] = []
    last_grp = ""
    for fname, label, grp, _desc in PAGES:
        if grp != last_grp:
            if last_grp:
                nav_groups.append("</div>")
            nav_groups.append(f'<div class="nav-section">{_esc(grp)}</div><div class="nav-list">')
            last_grp = grp
        cls = "nav-link active" if fname == active_file else "nav-link"
        nav_groups.append(f'<a class="{cls}" href="{_esc(fname)}">{_esc(label)}</a>')
    if last_grp:
        nav_groups.append("</div>")

    pager_html = '<div class="pager-nav">'
    if prev_p:
        pager_html += (
            f'<a class="pager-link prev" href="{_esc(prev_p[0])}">'
            f'<span class="pager-dir">← Previous</span>'
            f'<span class="pager-title">{_esc(prev_p[1])}</span></a>'
        )
    else:
        pager_html += "<div></div>"
    if next_p:
        pager_html += (
            f'<a class="pager-link next" href="{_esc(next_p[0])}">'
            f'<span class="pager-dir">Next →</span>'
            f'<span class="pager-title">{_esc(next_p[1])}</span></a>'
        )
    else:
        pager_html += "<div></div>"
    pager_html += "</div>"

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{_esc(page_title)} · gbench-tui (gbt) Docs</title>
  <link rel="icon" type="image/png" href="logo-tui.png">
  <link rel="stylesheet" href="style.css">
</head>
<body>
<div class="shell">
  <aside class="sidebar" id="sidebar">
    <div class="brand-row">
      <a class="brand-logo-wrap" href="index.html" title="gbench-tui Home">
        <img class="brand-logo" src="logo-tui.png" alt="gbench-tui logo">
      </a>
    </div>
    <div class="meta-pills">
      <span class="pill ok">gbench {_esc(gb_ver)}</span>
      <span class="pill accent">gbt v{_esc(__version__)}</span>
    </div>
    <nav>
      {''.join(nav_groups)}
    </nav>
    <div class="sidebar-footer">
      <a class="btn" href="../leaderboard.html">★ Leaderboard HTML</a>
      <a class="btn" href="../results.html">≡ Results &amp; Traces HTML</a>
      <button class="btn" type="button" data-toggle-theme>◐ Dark / Light</button>
    </div>
  </aside>

  <div class="content-wrap">
    <header class="topbar">
      <div class="topbar-left">
        <button class="btn menu-toggle" type="button" data-toggle-menu>☰ Menu</button>
        <div class="crumb">gbench-tui Docs / <strong>{_esc(page_title)}</strong></div>
      </div>
      <div class="topbar-actions">
        <a class="btn" href="index.html">Home</a>
        <a class="btn" href="categories.html">Suites</a>
        <button class="btn" type="button" data-toggle-theme>◐ Theme</button>
      </div>
    </header>

    <main>
      <div class="page-hero">
        <h1>{_esc(page_title)}</h1>
        <p>{_esc(subtitle)}</p>
      </div>
      {body_html}
      {pager_html}
    </main>
  </div>
</div>
<script src="app.js"></script>
</body>
</html>
"""


def _page_index() -> str:
    cards = "".join(
        f'<a class="nav-card" href="{_esc(fname)}"><h3>{_esc(title)}</h3><p>{_esc(desc)}</p></a>'
        for fname, title, _grp, desc in PAGES[1:]
    )
    body = f"""
<div class="callout ok">
  <strong>100% Verbatim <code>gbench</code></strong> — <code>gbench</code> is a direct Python dependency in <code>pyproject.toml</code>.
  Every eval suite, Golden Set task, per-benchmark metric, score, trace, comparability check, and shard merge comes straight from Google DeepMind's <code>gbench</code>.
</div>

<h2>Explore the Documentation</h2>
<div class="grid-3">{cards}</div>

<h2>5-Minute Quickstart</h2>
<div class="card">
  <h3>1. Install with <code>uv</code></h3>
  <pre><code>git clone https://github.com/emi-dm/gbench-tui &amp;&amp; cd gbench-tui
uv sync                      # installs gbt + gbench + hf-mem
uv sync --extra datasette    # optional: Datasette + datasette-charts
uv sync --extra web          # optional: official gbench web UI</code></pre>

  <h3>2. Launch the TUI (all aliases)</h3>
  <pre><code># Inside the cloned repository:
uv run gbt                    # shortest alias
uv run gbtui                  # TUI alias
uv run gbench-tui             # full package name
uv run python -m gbtui        # Python module invocation

# Or install globally once to run `gbt` from any folder:
uv tool install .
gbt</code></pre>
  <p><code>gbt</code> auto-discovers your running local providers (<strong>Ollama</strong>, <strong>Docker Model Runner</strong>, <strong>llama-server</strong>, <strong>LM Studio</strong>, <strong>vLLM</strong>) in the background, detects your Apple Silicon Metal GPU on macOS, and classifies <strong>MLX</strong> vs <strong>GGUF</strong> models automatically.</p>

  <h3>3. Install the Agent Skill (<code>SKILL.md</code>)</h3>
  <pre><code>uv run gbt install-skill                 # ~/.agents/skills/gbench-tui/SKILL.md (universal)
uv run gbt install-skill --target all    # ~/.agents, ~/.claude, ~/.cursor &amp; current project</code></pre>
  <p>Or install directly inside the TUI via <kbd>g</kbd> <strong>gbench &amp; DB</strong> → <kbd>K</kbd> (or <kbd>s</kbd> <strong>Settings</strong> → <em>Install / Update Agent Skill</em>).</p>

  <h3>4. Recommended First Workflow</h3>
  <ol>
    <li>Open <kbd>1</kbd> <strong>Endpoints</strong>: see all your providers &amp; models grouped automatically. Press <kbd>Space</kbd> to set your active model, <kbd>s</kbd>/<kbd>u</kbd> to load/unload from memory, and <kbd>m</kbd> to inspect memory via <strong>hf-mem</strong>.</li>
    <li>Open <kbd>2</kbd> <strong>Run</strong>: <code>evals</code> is selected by default. Pick suites by category (press <kbd>c</kbd> to toggle a whole category), set <code>Samples / suite = 20</code>, and hit <strong>Start gbench</strong>.</li>
    <li>Open <kbd>6</kbd> <strong>Leaderboard</strong> → <kbd>o</kbd> to explore interactive <strong>Radar</strong> &amp; <strong>Pareto Frontier</strong> charts, or press <kbd>S</kbd> from Home to launch <strong>SQLite + Datasette</strong>.</li>
  </ol>
</div>
"""
    return _layout("index.html", "Quickstart & Overview", "Get up and running with gbench-tui (gbt) in five minutes.", body)


def _page_runs() -> str:
    tier_rows = []
    for k, desc in runner.TIERS.items():
        badge = ' <span class="pill ok">DEFAULT</span>' if k == "evals" else ""
        detail = runner.TIER_SHORT_GUIDE.get(k, desc)
        tier_rows.append(
            f"<tr><td><code>{_esc(k)}</code>{badge}</td>"
            f"<td><strong>{_esc(desc)}</strong></td>"
            f"<td>{_esc(detail)}</td></tr>"
        )
    preset_rows = []
    for pk, pv in config.PRESETS.items():
        steps = " → ".join(st.get("tier", "") for st in (pv.get("steps") or []))
        preset_rows.append(
            f"<tr><td><code>{_esc(pk)}</code></td>"
            f"<td><strong>{_esc(pv.get('label', pk))}</strong></td>"
            f"<td><code>{_esc(steps)}</code></td>"
            f"<td>{_esc(pv.get('desc', ''))}</td></tr>"
        )
    body = f"""
<h2>How a Complete <code>gbench</code> Run Works</h2>
<div class="grid-4">
  <div class="step-card">
    <div class="step-tag">Step 1 · Target</div>
    <h3>Load / Probe</h3>
    <p>For local GGUFs, <code>gbt</code> starts <code>llama-server</code> (with <code>--lora</code> / <code>--lora-scaled</code>). For Ollama, Docker, LM Studio, or vLLM, it probes <code>/v1/models</code>.</p>
  </div>
  <div class="step-card s2">
    <div class="step-tag">Step 2 · Execute</div>
    <h3>Run <code>gbench.cli</code></h3>
    <p>Executes <code>python -m gbench.cli --remote-endpoint ...</code> directly, tagging LoRA/MLX runs and streaming progress via <code>ProgressTracker</code> to <strong>4 · Live run</strong>.</p>
  </div>
  <div class="step-card s3">
    <div class="step-tag">Step 3 · Store</div>
    <h3>Verbatim Artifacts</h3>
    <p>Writes official JSON summaries, per-sample prompt/response traces, scaffold IDs, and hardware metadata into a timestamped run folder.</p>
  </div>
  <div class="step-card s4">
    <div class="step-tag">Step 4 · Analyze</div>
    <h3>Compare &amp; Rank</h3>
    <p>Diff A vs B (<kbd>d</kbd>), diff Base vs LoRA (<kbd>b</kbd>), inspect Radar/Pareto charts (<strong>6 · Leaderboard</strong>), or query via <strong>SQLite + Datasette</strong>.</p>
  </div>
</div>

<h2>Execution Tiers</h2>
<p>In <strong>2 · Run</strong>, leave Preset on <em>(custom)</em> to run any single tier with full control over suites, sample limits, thinking mode, temperature, and sharding.</p>
<div class="table-wrap">
  <table>
    <thead><tr><th>Tier</th><th>Summary</th><th>What It Actually Does</th></tr></thead>
    <tbody>{''.join(tier_rows)}</tbody>
  </table>
</div>

<h2>Multi-Step Presets</h2>
<p>Pick a <strong>Preset</strong> in <strong>2 · Run</strong> or <strong>3 · Arena</strong> to chain multiple tiers automatically in one launch.</p>
<div class="table-wrap">
  <table>
    <thead><tr><th>Preset</th><th>Label</th><th>Pipeline</th><th>Description</th></tr></thead>
    <tbody>{''.join(preset_rows)}</tbody>
  </table>
</div>

<h2>Using Ollama / MLX / <code>llama.cpp</code> with Coding Evals</h2>
<div class="callout warn">
  <strong>About <code>--backend vllm</code> in <code>gbench</code> notes:</strong>
  You do <em>not</em> need vLLM to run <code>evals</code>. <code>gbt</code> always calls <code>gbench --remote-endpoint &lt;url&gt;/v1</code> over standard OpenAI HTTP, so inference works with <strong>Ollama (MLX &amp; GGUF)</strong>, <strong>llama.cpp</strong>, <strong>Docker Model Runner</strong>, and <strong>LM Studio</strong>.
  <ul>
    <li><strong>Coding suites without Docker</strong>: <code>cruxeval</code> runs 100% over HTTP with zero extra setup.</li>
    <li><strong>Sandboxed Coding suites</strong> (<code>lcb</code>, <code>bigcodebench</code>, <code>codeforces</code>, <code>swe_bench_*</code>): inference still runs on Ollama / MLX / llama.cpp, while <code>gbench</code> uses a local <strong>Docker sandbox</strong> to execute the model's generated code safely against unit tests.</li>
    <li><strong>Tip</strong>: Always run <strong>◇ Preflight check (--preflight)</strong> inside <strong>2 · Run</strong> to validate prerequisites before sending a single prompt.</li>
  </ul>
</div>
"""
    return _layout("runs.html", "How Runs Work & Tiers", "Understand evals, golden, perf, quality, preflight, presets, and the complete gbench lifecycle.", body)


def _page_categories() -> str:
    cat = catalog.load()
    pillar_order = list(cat.get("pillars") or [])
    by_pillar: dict[str, list[dict]] = {}
    for s in cat.get("suites") or []:
        by_pillar.setdefault(s.get("pillar") or "OTHER", []).append(s)
    ordered_pillars = [p for p in pillar_order if p in by_pillar] + sorted(
        p for p in by_pillar if p not in pillar_order
    )
    met_map = {m.name: m for m in metrics.suite_metrics()}

    tabs = ['<button class="tab active" type="button" data-tab="ALL">All Categories</button>']
    sections: list[str] = []
    for pillar in ordered_pillars:
        suites = sorted(by_pillar[pillar], key=lambda x: (not x.get("light"), x["name"]))
        short_lbl = pillar.split("&")[0].strip().title()
        tabs.append(f'<button class="tab" type="button" data-tab="{_esc(pillar)}">{_esc(short_lbl)} ({len(suites)})</button>')
        pillar_ex = catalog.PILLAR_EXAMPLES.get(pillar, "")
        sample_suite = suites[0]["name"] if suites else "gsm8k"
        rows_html: list[str] = []
        for s in suites:
            m = met_map.get(s["name"])
            mtag = m.metric_tag if m else "—"
            mfull = m.metric_full if m else ""
            sdesc = s.get("summary_desc") or s.get("description") or ""
            fast_pill = ' <span class="pill accent">★ fast local</span>' if s.get("light") else ""
            needs_html = "".join(f'<span class="pill warn">{_esc(n)}</span> ' for n in (s.get("needs") or []))
            cmd = s.get("example_cmd") or f"uv run gbt run --tier evals --evals {s['name']} --eval-limit 20"
            rows_html.append(
                f'<tr data-fast="{"1" if s.get("light") else "0"}">'
                f'<td><code>{_esc(s["name"])}</code>{fast_pill}'
                f'<div style="margin-top:4px;font-size:0.82rem;color:var(--text-soft)">{_esc(sdesc[:200])}</div>'
                f'<details style="margin-top:5px"><summary style="cursor:pointer;font-size:0.78rem;color:var(--accent)">CLI Example</summary>'
                f'<pre style="margin-top:6px;padding:8px 10px;font-size:0.78rem"><code>{_esc(cmd)}</code></pre></details>'
                f'</td>'
                f'<td><span class="pill">{_esc(mtag)}</span>'
                f'<div style="margin-top:4px;font-size:0.78rem;color:var(--muted)">{_esc(mfull[:150])}</div></td>'
                f'<td>{needs_html or "<span class=pill>HTTP only</span>"}</td>'
                f"</tr>"
            )
        ex_box = (
            f'<div class="callout" style="margin:8px 0 14px">'
            f'<strong>Typical task example:</strong> {_esc(pillar_ex)}<br>'
            f'<span style="font-size:0.84rem;color:var(--muted)">Quick start: </span>'
            f'<code>uv run gbt run --tier evals --evals {_esc(sample_suite)} --eval-limit 20</code>'
            f'</div>'
        ) if pillar_ex else ""
        sections.append(
            f'<section data-filter-group="{_esc(pillar)}">'
            f'<h2>{_esc(pillar)} <span class="pill">{len(suites)} suites</span></h2>'
            f'{ex_box}'
            f'<div class="table-wrap"><table>'
            f'<thead><tr><th style="width:46%">Suite, Description &amp; CLI Example</th><th style="width:34%">Exact gbench Metric</th><th style="width:20%">Requirements</th></tr></thead>'
            f'<tbody>{"".join(rows_html)}</tbody></table></div></section>'
        )

    body = f"""
<div class="callout">
  In <strong>2 · Run → Eval suites</strong>, these exact categories separate tasks visually. Press <kbd>Space</kbd> to toggle one suite or <kbd>c</kbd> to toggle an entire category.
</div>

<div class="toolbar">
  <input id="pageSearch" class="search-input" type="search" placeholder="Search suites, metrics, or requirements (e.g. coding, gsm8k, sandbox)…">
  <label class="btn" style="gap:8px; cursor:pointer;">
    <input id="fastOnlyToggle" type="checkbox"> ★ Fast local only (no Docker)
  </label>
</div>

<div class="tabs">{''.join(tabs)}</div>
{''.join(sections)}
"""
    return _layout(
        "categories.html",
        "Eval Categories & Exact Metrics",
        f"Live catalog of {len(cat.get('suites') or [])} official gbench evaluation suites across {len(ordered_pillars)} categories.",
        body,
    )


def _page_providers() -> str:
    body = """
<h2>Auto-Detected Local Providers &amp; Model Lifecycle</h2>
<p>When you open <strong>1 · Endpoints</strong>, <code>gbt</code> automatically detects installed and running providers on localhost, shows a live status strip at the top, and groups every model under its provider with live memory residency badges (<code>● LOADED</code>, <code>◐ READY</code>, <code>○ OFF</code>).</p>

<div class="table-wrap">
  <table>
    <thead><tr><th>Provider</th><th>Port / Endpoint</th><th>Load (<kbd>s</kbd>)</th><th>Unload (<kbd>u</kbd>)</th><th>Pull (<kbd>P</kbd>)</th></tr></thead>
    <tbody>
      <tr><td><strong>⚙ llama.cpp (GGUF)</strong></td><td><code>:8080 / :8081</code></td><td>Starts <code>llama-server</code> (+ <code>--lora</code> / <code>--lora-scaled</code>)</td><td>Stops <code>llama-server</code> cleanly</td><td>Import local GGUFs via <kbd>g</kbd> / <kbd>F</kbd></td></tr>
      <tr><td><strong>◉ Ollama</strong></td><td><code>:11434/v1</code></td><td>Loads into RAM/VRAM (<code>/api/generate</code> <code>keep_alive</code>)</td><td>Unloads immediately (<code>keep_alive: 0</code>)</td><td>Streams <code>ollama pull &lt;model&gt;</code></td></tr>
      <tr><td><strong>◫ Docker Model Runner</strong></td><td><code>:12434/engines/v1</code></td><td>Warms model via <code>/engines/v1</code></td><td>Runs <code>docker model unload &lt;model&gt;</code></td><td>Streams <code>docker model pull &lt;model&gt;</code></td></tr>
      <tr><td><strong>◈ LM Studio</strong></td><td><code>:1234/v1</code></td><td>Runs <code>lms load</code> or chat warm-up</td><td>Runs <code>lms unload</code></td><td>Download inside LM Studio</td></tr>
      <tr><td><strong>⚡ vLLM / ☁ Remote API</strong></td><td><code>:8000/v1</code> or HTTPS</td><td>Probes &amp; warms endpoint</td><td>Managed externally</td><td>Configured via URL + env var</td></tr>
    </tbody>
  </table>
</div>

<h2>Apple Silicon GPU &amp; MLX vs GGUF Differentiation</h2>
<div class="grid-2">
  <div class="card">
    <h3>Apple Silicon Metal GPU Detection</h3>
    <p>On macOS, when <code>gbench</code>'s CUDA/ROCm probe sees 0 GPUs, <code>gbt</code> reads <code>system_profiler SPDisplaysDataType</code> + Unified Memory and displays your exact Apple GPU (e.g., <code>Apple M4 Pro · 20-core Metal 4 · 64.0 GiB Unified Memory</code>) in Home, <strong>g · gbench &amp; DB</strong>, <strong>hf-mem</strong>, and <code>gbt hardware</code>.</p>
  </div>
  <div class="card">
    <h3>MLX vs GGUF Badges</h3>
    <p><code>gbt</code> reads Ollama's <code>details.runner</code> (<code>mlx</code> vs <code>llamacpp</code>), <code>details.format</code>, and <code>details.quantization_level</code> directly from <code>/api/tags</code>:</p>
    <ul>
      <li><span class="pill pink">MLX</span> — Apple MLX / Metal backend (automatically tagged <code>backend:mlx</code> in <code>gbench</code> runs).</li>
      <li><span class="pill warn">GGUF</span> — llama.cpp GGUF weights.</li>
    </ul>
  </div>
</div>

<h2>Interactive <code>hf-mem</code> Memory Estimator (<kbd>m</kbd> / <kbd>M</kbd>)</h2>
<div class="card">
  <p>Inspects Safetensors, GGUF, or ONNX headers via HTTP Range / local file headers without downloading weights, showing proportional bars for <strong>Weights</strong>, <strong>KV Cache</strong>, <strong>Overhead</strong>, and <strong>LoRA</strong> against your GPU or Unified Memory.</p>
  <p>Recalculate live inside the screen:</p>
  <ul>
    <li><kbd>c</kbd> — change context length (<code>--max-model-len</code>)</li>
    <li><kbd>b</kbd> — change batch size / concurrent slots</li>
    <li><kbd>k</kbd> — pick a <strong>format-valid KV cache dtype</strong> (Safetensors: <code>auto, bfloat16, float16, fp8, fp8_e4m3, fp8_e5m2</code> · GGUF: <code>auto, F16, BF16, F32, Q8_0, Q4_0, …</code>)</li>
    <li><kbd>g</kbd> — simulate a different GPU capacity (e.g. <code>24GiB</code>, <code>48GiB</code>, <code>8x80GiB</code>)</li>
    <li><kbd>m</kbd> — estimate another Hugging Face repo ID or <code>.gguf</code> · <kbd>j</kbd> — view raw JSON</li>
  </ul>
</div>

<h2>LoRAs &amp; Arena (<kbd>3</kbd>)</h2>
<div class="grid-2">
  <div class="card">
    <h3>Contenders Arena</h3>
    <p>Run the exact same <code>gbench</code> preset across multiple endpoints (e.g. Ollama MLX vs llama.cpp GGUF Q4 vs Q8). Local <code>llama-server</code> instances are stopped between contenders to avoid OOM.</p>
  </div>
  <div class="card">
    <h3>LoRA Scale Arena</h3>
    <p>Attach a local LoRA <code>.gguf</code> and sweep scales (<code>0.0, 0.5, 0.75, 1.0, 1.25</code>) via <code>--lora-scaled</code> + <code>--tags lora:&lt;name&gt;</code>, then press <kbd>b</kbd> in Results or Leaderboard for a 1-key <strong>Base vs LoRA diff</strong>.</p>
  </div>
</div>
"""
    return _layout("providers.html", "Providers, MLX/GGUF, LoRAs & hf-mem", "Manage local runtimes, load/unload models, inspect MLX vs GGUF, and estimate VRAM/RAM.", body)


def _page_database() -> str:
    body = """
<h2>SQLite Relational Schema (<code>gbench_results.db</code>)</h2>
<p>Press <kbd>S</kbd> from Home (or run <code>uv run gbt db sync</code>) to index all local runs, verbatim scores, performance metrics, official <code>gbench</code> benchmark definitions, and an optional <strong>Reference Community DB</strong> into a portable SQLite 3 database.</p>

<figure class="schema-figure">
  <a href="db-schema.png" target="_blank" title="Open full-resolution schema PNG">
    <img src="db-schema.png" alt="gbench_results.db Relational Database Schema">
  </a>
  <figcaption class="schema-caption">
    <span><strong>gbench_results.db</strong> · 3 core tables (<code>runs</code>, <code>scores</code>, <code>benchmarks</code>), 3 indexes &amp; 2 derived SQL views</span>
    <a class="btn" href="db-schema.png" target="_blank">⤢ Open full-size PNG</a>
  </figcaption>
</figure>

<div class="callout">
  <strong>Relationships &amp; Integrity:</strong>
  <ul>
    <li><code>runs.run_id (1) ──&lt; (0..N) scores.run_id</code> — enforced <code>FOREIGN KEY ... ON DELETE CASCADE</code>.</li>
    <li><code>benchmarks.suite (1) - - -&lt; (0..N) scores.suite</code> — links every score to its official <code>gbench</code> pillar &amp; exact metric formula.</li>
    <li><code>v_leaderboard</code> joins <code>scores</code> + <code>runs</code> keeping the latest non-failed run per <code>(source, base_model, quant, adapter, suite)</code>; <code>v_model_summary</code> aggregates it into Pareto-ready KPIs.</li>
    <li><strong>Indexes:</strong> <code>idx_scores_suite</code>, <code>idx_scores_model</code>, and <code>idx_runs_model</code> keep Datasette queries instantaneous.</li>
  </ul>
</div>

<div class="table-wrap">
  <table>
    <thead><tr><th>Object</th><th>Kind</th><th>Primary / Foreign Keys</th><th>Key Columns</th></tr></thead>
    <tbody>
      <tr><td><code>runs</code></td><td><span class="pill accent">TABLE</span></td><td><code>PK: run_id</code></td><td><code>source</code>, <code>timestamp</code>, <code>started</code>, <code>duration_s</code>, <code>model</code>, <code>base_model</code>, <code>quant</code>, <code>quant_bits</code>, <code>adapter</code>, <code>lora_scale</code>, <code>est_mem_gb</code>, <code>tier</code>, <code>status</code>, <code>gbench_version</code>, <code>gbench_commit</code>, <code>notes</code>, <code>tags_json</code></td></tr>
      <tr><td><code>scores</code></td><td><span class="pill accent">TABLE</span></td><td><code>PK: (run_id, kind, suite)</code><br><code>FK: run_id → runs</code></td><td><code>source</code>, <code>model</code>, <code>base_model</code>, <code>quant</code>, <code>adapter</code>, <code>pillar</code>, <code>metric_tag</code>, <code>metric_full</code>, <code>value</code>, <code>unit</code>, <code>n</code>, <code>correct</code>, <code>status</code>, <code>comparable</code>, <code>scaffold_id</code></td></tr>
      <tr><td><code>benchmarks</code></td><td><span class="pill accent">TABLE</span></td><td><code>PK: suite</code></td><td><code>pillar</code>, <code>metric_tag</code>, <code>metric_full</code>, <code>needs</code>, <code>source_file</code></td></tr>
      <tr><td><code>v_leaderboard</code></td><td><span class="pill ok">VIEW</span></td><td>Derived from <code>scores JOIN runs</code></td><td><code>source</code>, <code>base_model</code>, <code>quant</code>, <code>adapter</code>, <code>suite</code>, <code>pillar</code>, <code>metric_tag</code>, <code>value</code>, <code>unit</code>, <code>n</code>, <code>scaffold_id</code>, <code>est_mem_gb</code>, <code>quant_bits</code>, <code>updated_at</code>, <code>run_id</code></td></tr>
      <tr><td><code>v_model_summary</code></td><td><span class="pill pink">VIEW</span></td><td>Aggregated from <code>v_leaderboard</code></td><td><code>source</code>, <code>base_model</code>, <code>quant</code>, <code>adapter</code>, <code>mean_pct</code>, <code>n_benchmarks</code>, <code>decode_tok_s</code>, <code>ttft_ms</code>, <code>est_mem_gb</code>, <code>quant_bits</code>, <code>latest_run</code></td></tr>
    </tbody>
  </table>
</div>

<h2>Datasette + <code>datasette-charts</code> &amp; Hugging Face Spaces</h2>
<div class="card">
  <pre><code># Sync local runs + optional reference DB
uv run gbt db sync

# Launch Datasette + datasette-charts locally on http://127.0.0.1:8001/gbench_results
uv run gbt db explore

# Generate a serverless Datasette Lite browser URL for a publicly hosted DB
uv run gbt db lite-url https://example.com/gbench_results.db --query leaderboard_summary

# Scaffold a ready-to-push Hugging Face Docker Space (Datasette + charts + HTML dashboards)
uv run gbt db init-space -o ./hf-gbench-space --title "My gbench Results Hub"</code></pre>
</div>

<h2>Creating Custom Columns &amp; Charts in Datasette (<code>charts.datasette.io</code>)</h2>
<p>Open <strong>gbench_results → View and edit SQL</strong>, paste any query below, run it, and click <strong>Show chart options</strong>. SQLite lets you compute derived columns on the fly (<code>model_variant</code>, <code>score_per_gib</code>, <code>delta_pct</code>, <code>backend</code>, <code>verdict</code>) without altering the database.</p>

<div class="table-wrap">
  <table>
    <thead><tr><th>Chart Goal</th><th>Chart Type</th><th>X Column</th><th>Y Column</th><th>Color Column</th></tr></thead>
    <tbody>
      <tr><td><strong>Model Ranking / Efficiency</strong></td><td><code>Bar</code></td><td><code>model_variant</code></td><td><code>mean_pct</code> or <code>score_per_gib</code></td><td><code>adapter</code></td></tr>
      <tr><td><strong>Memory vs Score (Pareto)</strong></td><td><code>Scatter</code></td><td><code>est_mem_gb</code></td><td><code>mean_pct</code></td><td><code>quant_group</code></td></tr>
      <tr><td><strong>Speed vs Quality</strong></td><td><code>Scatter</code></td><td><code>decode_tok_s</code></td><td><code>mean_pct</code></td><td><code>base_model</code></td></tr>
      <tr><td><strong>Base vs LoRA Delta</strong></td><td><code>Bar</code></td><td><code>suite</code></td><td><code>delta_pct</code></td><td><code>verdict</code></td></tr>
      <tr><td><strong>LoRA Scale Arena Curve</strong></td><td><code>Line</code></td><td><code>scale</code></td><td><code>avg_pct</code></td><td><code>suite</code></td></tr>
      <tr><td><strong>MLX vs GGUF Backend</strong></td><td><code>Bar</code></td><td><code>base_model</code></td><td><code>mean_pct</code> or <code>avg_tok_s</code></td><td><code>backend</code></td></tr>
      <tr><td><strong>Pillar Breakdown</strong></td><td><code>Bar</code></td><td><code>pillar</code></td><td><code>pillar_mean_pct</code></td><td><code>model_variant</code></td></tr>
      <tr><td><strong>Run Progress Timeline</strong></td><td><code>Line</code></td><td><code>timestamp</code></td><td><code>run_mean_pct</code></td><td><code>model_label</code></td></tr>
      <tr><td><strong>Local vs Community DB</strong></td><td><code>Bar</code></td><td><code>base_model</code></td><td><code>best_mean_pct</code></td><td><code>source</code></td></tr>
    </tbody>
  </table>
</div>

<div class="grid-2">
  <div class="card">
    <h3>1. Ranking + Derived <code>model_variant</code> &amp; <code>score_per_gib</code></h3>
    <pre><code>SELECT
  base_model || ' [' || COALESCE(NULLIF(quant,''),'default') || ' · ' || adapter || ']' AS model_variant,
  adapter,
  mean_pct,
  est_mem_gb,
  ROUND(mean_pct / NULLIF(est_mem_gb, 0), 2) AS score_per_gib
FROM v_model_summary
WHERE mean_pct IS NOT NULL
ORDER BY mean_pct DESC;</code></pre>
  </div>
  <div class="card">
    <h3>2. Base vs LoRA Derived <code>delta_pct</code> &amp; <code>verdict</code></h3>
    <pre><code>SELECT
  l.base_model,
  l.adapter AS lora_adapter,
  l.suite,
  ROUND(b.value, 2) AS base_pct,
  ROUND(l.value, 2) AS lora_pct,
  ROUND(l.value - b.value, 2) AS delta_pct,
  CASE WHEN l.value - b.value &gt; 0.5 THEN 'improved'
       WHEN l.value - b.value &lt; -0.5 THEN 'regressed'
       ELSE 'neutral' END AS verdict
FROM v_leaderboard l
JOIN v_leaderboard b
  ON LOWER(l.base_model) = LOWER(b.base_model)
 AND COALESCE(l.quant,'') = COALESCE(b.quant,'')
 AND l.suite = b.suite AND l.source = b.source
WHERE l.adapter != 'base' AND b.adapter = 'base' AND l.unit = '%'
ORDER BY delta_pct DESC;</code></pre>
  </div>
</div>

<div class="grid-2">
  <div class="card">
    <h3>3. Apple MLX vs GGUF Derived <code>backend</code> Column</h3>
    <pre><code>SELECT
  CASE WHEN r.tags_json LIKE '%backend:mlx%' OR LOWER(r.model) LIKE '%mlx%'
       THEN 'Apple MLX' ELSE 'GGUF / Standard' END AS backend,
  r.base_model,
  ROUND(AVG(CASE WHEN s.unit = '%' THEN s.value END), 2) AS mean_pct,
  ROUND(AVG(CASE WHEN s.suite = 'decode tok/s' THEN s.value END), 1) AS avg_tok_s
FROM runs r JOIN scores s ON s.run_id = r.run_id
WHERE r.status = 'ok'
GROUP BY backend, r.base_model
ORDER BY mean_pct DESC;</code></pre>
  </div>
  <div class="card">
    <h3>4. LoRA Scale Arena Curve (<code>scale</code> vs <code>avg_pct</code>)</h3>
    <pre><code>SELECT
  COALESCE(r.lora_scale, 0.0) AS scale,
  s.suite,
  ROUND(AVG(s.value), 2) AS avg_pct,
  COUNT(*) AS runs_n
FROM runs r JOIN scores s ON s.run_id = r.run_id
WHERE s.unit = '%' AND r.status = 'ok'
GROUP BY COALESCE(r.lora_scale, 0.0), s.suite
ORDER BY scale ASC;</code></pre>
  </div>
</div>

<div class="grid-2">
  <div class="card">
    <h3>5. Memory vs Score Pareto (<code>est_mem_gb</code> vs <code>mean_pct</code>)</h3>
    <pre><code>SELECT
  base_model || ' (' || COALESCE(quant, 'base') || ')' AS label,
  est_mem_gb,
  mean_pct,
  COALESCE(NULLIF(quant, ''), 'unspecified') AS quant_group
FROM v_model_summary
WHERE est_mem_gb IS NOT NULL AND mean_pct IS NOT NULL
ORDER BY est_mem_gb ASC;</code></pre>
  </div>
  <div class="card">
    <h3>6. Pillar Breakdown &amp; Local vs Reference DB</h3>
    <pre><code>SELECT
  COALESCE(NULLIF(pillar, ''), 'Other') AS pillar,
  base_model || ' [' || adapter || ']' AS model_variant,
  source,
  ROUND(AVG(value), 2) AS pillar_mean_pct
FROM v_leaderboard
WHERE unit = '%'
GROUP BY pillar, model_variant, source
ORDER BY pillar, pillar_mean_pct DESC;</code></pre>
  </div>
</div>

<h2>Offline Web Dashboards &amp; Dataset Export</h2>
<div class="grid-2">
  <div class="card">
    <h3><code>leaderboard.html</code> (Radar + Pareto)</h3>
    <p>Interactive SVG <strong>Radar Chart</strong> (Benchmarks or <code>gbench</code> Pillars), <strong>Scatter / Dot Plot with Pareto Frontier</strong> (<code>hf-mem</code> GiB / tok/s / TTFT / bpw vs Score), pillar tabs, and Dark/Light theme.</p>
    <p><a class="btn" href="../leaderboard.html">★ Open leaderboard.html</a></p>
  </div>
  <div class="card">
    <h3><code>results.html</code> (Results &amp; Traces)</h3>
    <p>Chronological score timeline, full run inspector, sample trace viewer (All / Passed / Failed), and browser-side Compare A vs B diff.</p>
    <p><a class="btn" href="../results.html">≡ Open results.html</a></p>
  </div>
</div>

<div class="card">
  <h3>Hugging Face Dataset Export (<kbd>9</kbd> / <code>gbt export</code>)</h3>
  <p>Export evaluation traces &amp; scores in <code>gbench</code>, <code>chatml</code>, or <code>sharegpt</code> schema as <strong>JSONL</strong> or native <strong><code>pyarrow</code> Parquet</strong> with an auto-generated <code>README.md</code> dataset card.</p>
  <pre><code>uv run gbt export -o ./my-dataset --format parquet --schema chatml --filter passed</code></pre>
</div>
"""
    return _layout("database.html", "SQLite DB, Datasette & Web Dashboards", "Query results with SQL, plot with datasette-charts, publish a Hugging Face Space, or explore offline HTML dashboards.", body)


def _page_tui() -> str:
    swatches = "".join(
        f'<div class="swatch"><div class="swatch-name">{_esc(T.THEMES[name]["label"])}</div>'
        f'<div class="swatch-desc"><code>{_esc(name)}</code> · {_esc(T.THEMES[name]["desc"])}</div></div>'
        for name in T.THEME_ORDER
    )
    body = f"""
<h2>Command Center Map</h2>
<div class="grid-3">
  <div class="card">
    <h3>BENCHMARK</h3>
    <ul>
      <li><kbd>1</kbd> <strong>Endpoints</strong> — Providers, Load/Unload/Pull, GGUF, LoRAs &amp; <code>hf-mem</code></li>
      <li><kbd>2</kbd> <strong>Run</strong> — Launch <code>evals</code> (default), Golden Set, perf, quality &amp; preflight</li>
      <li><kbd>3</kbd> <strong>Arena</strong> — Contenders Arena &amp; LoRA Scale Arena</li>
      <li><kbd>4</kbd> <strong>Live run</strong> — Real-time ProgressTracker &amp; streamed logs</li>
    </ul>
  </div>
  <div class="card">
    <h3>ANALYZE</h3>
    <ul>
      <li><kbd>5</kbd> <strong>Results</strong> — Scores, traces, Compare A/B, Base vs LoRA &amp; Shard Merge</li>
      <li><kbd>6</kbd> <strong>Leaderboard</strong> — Pillars, rankings &amp; Radar/Pareto HTML</li>
      <li><kbd>7</kbd> <strong>Suites</strong> — Live <code>gbench</code> catalog &amp; quick queue</li>
      <li><kbd>8</kbd> <strong>Metrics</strong> — Exact per-benchmark scoring formulas</li>
      <li><kbd>l</kbd> <strong>Harness Lens</strong> — Compare 47 coding-agent harnesses side-by-side &amp; LoRA checks</li>
      <li><kbd>9</kbd> <strong>Export</strong> — HF JSONL / Parquet datasets &amp; reports</li>
    </ul>
  </div>
  <div class="card">
    <h3>SYSTEM</h3>
    <ul>
      <li><kbd>g</kbd> <strong>gbench &amp; DB</strong> — Hardware/GPU, SQLite/Datasette, HF Space &amp; <code>GBENCH_*</code></li>
      <li><kbd>s</kbd> <strong>Settings</strong> — 17 themes, Reference DB, memory guard &amp; paths</li>
      <li><kbd>h</kbd> <strong>Docs (web)</strong> — Open this multi-page documentation site</li>
    </ul>
  </div>
</div>

<h2>Keyboard Shortcuts Reference</h2>
<div class="table-wrap">
  <table>
    <thead><tr><th>Screen</th><th>Shortcuts</th></tr></thead>
    <tbody>
      <tr><td><strong>Home</strong></td><td><kbd>↑</kbd>/<kbd>↓</kbd> move · <kbd>Enter</kbd> open · <kbd>1</kbd>–<kbd>9</kbd>/<kbd>g</kbd>/<kbd>s</kbd>/<kbd>h</kbd> jump · <kbd>S</kbd> SQLite/Datasette · <kbd>W</kbd> gbench web · <kbd>t</kbd>/<kbd>T</kbd> themes · <kbd>?</kbd> help · <kbd>q</kbd> quit</td></tr>
      <tr><td><strong>1 · Endpoints</strong></td><td><kbd>s</kbd> Load · <kbd>u</kbd> Unload · <kbd>P</kbd> Pull · <kbd>D</kbd> Discover · <kbd>m</kbd>/<kbd>M</kbd> hf-mem · <kbd>l</kbd> LoRA · <kbd>g</kbd>/<kbd>F</kbd> GGUF · <kbd>Space</kbd> active · <kbd>Enter</kbd> edit · <kbd>t</kbd> test · <kbd>d</kbd> delete</td></tr>
      <tr><td><strong>hf-mem Screen</strong></td><td><kbd>c</kbd> ctx · <kbd>b</kbd> batch · <kbd>k</kbd> KV dtype (format-aware) · <kbd>g</kbd> GPU capacity · <kbd>m</kbd> switch model · <kbd>j</kbd> raw JSON · <kbd>q</kbd> back</td></tr>
      <tr><td><strong>2 · Run / Picker</strong></td><td><kbd>Enter</kbd> edit/pick · <kbd>Space</kbd> toggle suite · <kbd>c</kbd> toggle entire category · <kbd>/</kbd> filter · <kbd>a</kbd> all/none · <kbd>i</kbd> suite card</td></tr>
      <tr><td><strong>5 · Results</strong></td><td><kbd>Enter</kbd> details/traces · <kbd>f</kbd> failures · <kbd>d</kbd> Compare A/B · <kbd>b</kbd> Base vs LoRA · <kbd>M</kbd> Merge shards · <kbd>o</kbd> results.html · <kbd>S</kbd> DB · <kbd>x</kbd> export</td></tr>
      <tr><td><strong>6 · Leaderboard</strong></td><td><kbd>Enter</kbd> breakdown · <kbd>p</kbd> pillar · <kbd>b</kbd> Base vs LoRA · <kbd>c</kbd> comparable · <kbd>←</kbd>/<kbd>→</kbd> columns · <kbd>w</kbd>/<kbd>o</kbd> write/open HTML</td></tr>
    </tbody>
  </table>
</div>

<h2>17 Live-Preview Color Themes (<kbd>t</kbd> / <kbd>T</kbd>)</h2>
<div class="swatch-grid">{swatches}</div>
"""
    return _layout("tui.html", "TUI Workspace, Shortcuts & Themes", "Master the Command Center, every screen's hotkeys, and all 17 live-preview color themes.", body)


def _page_cli() -> str:
    body = """
<div class="toolbar">
  <input id="pageSearch" class="search-input" type="search" placeholder="Filter CLI commands (e.g. discover, mem, arena, db, export)…">
</div>

<section data-filter-group="Discovery &amp; Models">
  <h2>Discovery, GGUF &amp; <code>hf-mem</code></h2>
  <pre><code>uv run gbt discover [--add] [--timeout 0.8] [--json]
uv run gbt import-gguf ~/models [--recursive] [--add]
uv run gbt mem google/gemma-3-4b-it --ctx 8192 --kv-cache-dtype bfloat16 --gpu-memory 24GiB
uv run gbt hardware [--json]</code></pre>
</section>

<section data-filter-group="Running gbench &amp; Arena">
  <h2>Running <code>gbench</code> &amp; Arena</h2>
  <pre><code># Default tier is evals
uv run gbt run --tier evals --evals gsm8k cruxeval --eval-limit 20
uv run gbt run --preset smoke
uv run gbt run --endpoint base-ep --lora ~/loras/a.gguf --lora-scale 0.75 --preset smoke

# Raw gbench pass-through
uv run gbt run -- --help

# Contenders Arena &amp; LoRA Scale Arena
uv run gbt arena --preset smoke --endpoints ep1 ep2
uv run gbt arena --endpoint base-ep --lora ~/loras/a.gguf --scales 0.0 0.5 1.0 --preset smoke</code></pre>
</section>

<section data-filter-group="Catalog, Results &amp; Web">
  <h2>Catalog, Metrics, Results &amp; Web Dashboards</h2>
  <pre><code>uv run gbt suites [--pillar Coding] [--golden] [--json]
uv run gbt metrics [--pillar Math] [--json]
uv run gbt runs [--all] [--json]
uv run gbt compare &lt;run_a&gt; &lt;run_b&gt; [--json]
uv run gbt merge ./results/shard-0 ./results/shard-1 -o ./results/merged [--dry-run]
uv run gbt leaderboard [--pillar all] [--comparable] [--write] [--json]
uv run gbt results-web [--no-traces] [--open]
uv run gbt docs [--out ./docs-site] [--open]
uv run gbt install-skill [--target agents|claude|cursor|project|all] [--status]
uv run gbt web [--port 8765]</code></pre>
</section>

<section data-filter-group="SQLite, Datasette &amp; Export">
  <h2>SQLite DB, Datasette, HF Space &amp; Export</h2>
  <pre><code>uv run gbt db sync [--reference-db /path/to/community.db] [--json]
uv run gbt db query "SELECT base_model, quant, adapter, mean_pct FROM v_model_summary"
uv run gbt db explore [--port 8001]
uv run gbt db lite-url https://example.com/gbench_results.db --query leaderboard_summary
uv run gbt db export-submission -o ./community-submission
uv run gbt db init-space -o ./hf-gbench-space --title "gbench Results Hub"
uv run gbt export [run_id ...] -o ./dataset --schema chatml --format parquet --filter passed</code></pre>
</section>
"""
    return _layout("cli.html", "CLI Reference (gbt)", "Complete command-line reference for gbt, gbtui, and gbench-tui.", body)


def _page_recipes() -> str:
    body = """
<h2>Real-World Recipes</h2>
<div class="grid-2">
  <div class="card">
    <h3>A. Compare Ollama MLX vs <code>llama.cpp</code> GGUF on Mac</h3>
    <ol>
      <li>Open <kbd>1</kbd> <strong>Endpoints</strong>: Ollama models appear automatically with <span class="pill pink">MLX</span> vs <span class="pill warn">GGUF</span> badges alongside your imported GGUFs (<kbd>F</kbd>).</li>
      <li>Open <kbd>3</kbd> <strong>Arena → Contenders Arena</strong>, select both models, and pick the <strong>Core ★</strong> or <strong>Smoke</strong> preset.</li>
      <li>Inspect results in <kbd>6</kbd> <strong>Leaderboard</strong> (<kbd>o</kbd>) or plot the <em>MLX vs GGUF</em> query in Datasette (<kbd>S</kbd>).</li>
    </ol>
  </div>
  <div class="card">
    <h3>B. Find Optimal LoRA Scale Without Hurting Base Skills</h3>
    <ol>
      <li>Attach or pick a local LoRA <code>.gguf</code> on a base GGUF endpoint.</li>
      <li>Open <kbd>3</kbd> <strong>Arena → LoRA Scale Arena</strong> and sweep <code>0.0, 0.5, 0.75, 1.0, 1.25</code>.</li>
      <li>Press <kbd>b</kbd> in <strong>5 · Results</strong> for a 1-key <strong>Base vs LoRA diff</strong>, or plot the scale curve in Datasette.</li>
    </ol>
  </div>
  <div class="card">
    <h3>C. Pre-Check VRAM/RAM Before Downloading a Model</h3>
    <pre><code>uv run gbt mem google/gemma-3-27b-it --ctx 32768 --kv-cache-dtype fp8 --gpu-memory 48GiB</code></pre>
    <p>Inside the TUI (<kbd>1</kbd> → <kbd>M</kbd>), press <kbd>c</kbd>, <kbd>b</kbd>, <kbd>k</kbd>, or <kbd>g</kbd> to simulate context, batch, format-valid KV cache dtypes, and GPU capacities live.</p>
  </div>
  <div class="card">
    <h3>D. Let AI Coding Agents Operate <code>gbt</code></h3>
    <pre><code>uv run gbt install-skill --target all</code></pre>
    <p>Installs <code>SKILL.md</code> to <code>~/.agents/skills</code>, <code>~/.claude/skills</code>, <code>~/.cursor/skills</code>, and your current repo so Antigravity, Claude Code, Cursor, OpenCode, Codex, Pi, and Hermes know every <code>gbt</code> flag and JSON workflow.</p>
  </div>
</div>

<h2>System Architecture</h2>
<div class="card">
  <pre><code>gbench-tui (TUI 12-item Command Center + non-interactive CLI)
 ├── Providers (/v1)  → llama.cpp GGUF+LoRA · Ollama MLX/GGUF · Docker MR · LM Studio · vLLM
 ├── Direct gbench    → python -m gbench.cli · discover_catalog() · ProgressTracker · merge_runs()
 ├── Memory &amp; HW      → hf-mem (zero-download) · Apple Silicon Metal GPU · RAM guard
 └── Outputs          → results_dir/
      ├── &lt;run_id&gt;/           (verbatim gbench JSON scores &amp; sample_traces)
      ├── gbench_results.db   → Datasette + datasette-charts / Datasette Lite / HF Space
      ├── leaderboard.html    (Podium, Radar, Scatter/Pareto, Heatmap table, CSV export)
      ├── results.html        (Timeline, score bars, searchable Trace Inspector, A/B diff)
      └── docs/               (8-page offline interactive documentation site)</code></pre>
</div>

<h2>Troubleshooting &amp; FAQ</h2>
<div class="card">
  <h3>Why does <code>hf-mem</code> reject <code>fp16</code> on some models?</h3>
  <p><code>hf-mem</code> expects backend-specific KV cache dtypes: <code>auto, bfloat16, float16, fp8, fp8_e4m3, fp8_e5m2</code> for Safetensors/vLLM; <code>auto, F16, BF16, F32, Q8_0, Q4_0, …</code> for GGUF; and <code>auto</code> for ONNX. Pressing <kbd>k</kbd> inside the TUI <code>hf-mem</code> screen shows only valid options for the active format.</p>

  <h3>My Ollama or Docker Model Runner provider isn't showing models</h3>
  <p>Check the <strong>Providers strip</strong> at the top of <strong>1 · Endpoints</strong>: <code>○ off</code> means the daemon is stopped. Start Ollama or Docker Desktop and press <kbd>r</kbd>. If you deleted an auto-discovered model, press <kbd>D</kbd> to re-discover.</p>

  <h3>Can I run <code>lcb</code> (LiveCodeBench) or <code>bigcodebench</code> with Ollama / MLX?</h3>
  <p>Yes — inference runs 100% over <code>--remote-endpoint</code> (Ollama/MLX/llama.cpp). Those sandboxed Coding suites only need Docker running locally so <code>gbench</code> can execute generated code safely against unit tests. For zero-Docker Coding evals, use <code>cruxeval</code>.</p>

  <h3>How do I run <code>gbt</code> from any folder?</h3>
  <pre><code>uv tool install .
# Or include Datasette globally:
uv tool install --with "datasette,datasette-charts" .</code></pre>
  <p>Then <code>gbt</code>, <code>gbtui</code>, and <code>gbench-tui</code> work everywhere.</p>
</div>
"""
    return _layout("recipes.html", "Recipes, Architecture & FAQ", "End-to-end benchmarking recipes, architecture overview, and troubleshooting answers.", body)


def _page_harnesses() -> str:
    loaded: dict[str, dict] = {}
    for row in HL.list_harnesses(sync_remote=False):
        if row.get("cached"):
            prof = HL.load_harness(row["id"], allow_remote=False)
            if prof:
                loaded[row["id"]] = prof
    payload = {
        "space_url": HL.SPACE_URL,
        "dimensions": [{"key": k, "label": lbl} for k, lbl in HL.DIMENSIONS],
        "harnesses": loaded,
    }
    hl_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    body = f"""
<div class="callout ok">
  <strong>Powered by <a href="{_esc(HL.SPACE_URL)}" target="_blank">harness-hub/harness-lens</a></strong> —
  verified side-by-side analysis of coding-agent harnesses (<strong>System Prompt, Tools, Edit Format, Agent Loop, Compaction, Subagents, Permissions, Memory, Extensibility &amp; Providers</strong>) linked to source code.
  In the TUI, press <kbd>L</kbd> from <strong>1 · Endpoints</strong> or <strong>g · gbench &amp; DB</strong> to sync all 47 harnesses, compare 2 side-by-side, or run a pre-run <strong>gbench × Harness compatibility check</strong>.
</div>

<h2>Interactive Side-by-Side Harness Comparator</h2>
<div class="toolbar">
  <select id="hlSelA" class="search-input" style="max-width:280px"></select>
  <strong style="color:var(--muted)">vs</strong>
  <select id="hlSelB" class="search-input" style="max-width:280px"></select>
  <a class="btn" href="{_esc(HL.SPACE_URL)}" target="_blank">↗ Open Full 47-Harness Space on HF</a>
</div>

<div id="hlMetaGrid" class="grid-2"></div>
<div class="table-wrap" id="hlCompareTable"></div>

<h2>Using Harness Lens with LoRAs &amp; <code>gbench</code></h2>
<div class="grid-2">
  <div class="card">
    <h3>1. LoRA × Harness Compatibility (<kbd>1</kbd> → <kbd>L</kbd>)</h3>
    <p>When you attach a harness-adapted LoRA (e.g. <code>opencode-lora</code>, <code>pi-lora</code>, <code>hermes-lora</code>), <code>gbt</code> maps it directly to its Harness Lens profile and verifies your <code>llama-server</code> context length, <code>--jinja</code> tool calling, edit format, and compaction assumptions before you benchmark.</p>
  </div>
  <div class="card">
    <h3>2. CLI Commands (<code>gbt harness-lens</code>)</h3>
    <pre><code>uv run gbt harness-lens list --sync
uv run gbt harness-lens show opencode
uv run gbt harness-lens compare opencode pi
uv run gbt harness-lens check &lt;endpoint&gt; --evals bfcl lcb
uv run gbt harness-lens open</code></pre>
  </div>
</div>

<script>
(function () {{
  const HL_DATA = {hl_json};
  const ids = Object.keys(HL_DATA.harnesses || {{}}).sort();
  if (!ids.length) return;
  const selA = document.getElementById("hlSelA");
  const selB = document.getElementById("hlSelB");
  const esc = s => String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
  const opts = ids.map(id => `<option value="${{esc(id)}}">${{esc(HL_DATA.harnesses[id].name || id)}} (${{esc(id)}})</option>`).join("");
  selA.innerHTML = opts;
  selB.innerHTML = opts;
  selA.value = ids.includes("opencode") ? "opencode" : ids[0];
  selB.value = ids.includes("pi") ? "pi" : (ids[1] || ids[0]);

  function render() {{
    const a = HL_DATA.harnesses[selA.value];
    const b = HL_DATA.harnesses[selB.value];
    if (!a || !b) return;
    document.getElementById("hlMetaGrid").innerHTML = [a, b].map((h, i) => `
      <div class="card">
        <h3>${{esc(h.name)}} <span class="pill accent">${{esc(h.language || "?")}}</span> <span class="pill">${{esc(h.ref || "")}}</span></h3>
        <p>${{esc(h.tagline || "")}}</p>
        <div style="font-size:0.82rem;color:var(--muted)">Repo: <code>${{esc(h.repo || "–")}}</code> · License: ${{esc(h.license || "–")}} · Snapshot: ${{esc(h.snapshot_date || "–")}}</div>
      </div>
    `).join("");

    const rows = (HL_DATA.dimensions || []).map(dim => {{
      const da = (a.dimensions || {{}})[dim.key] || {{}};
      const db = (b.dimensions || {{}})[dim.key] || {{}};
      return `<tr>
        <td><strong>${{esc(dim.label)}}</strong></td>
        <td><div><strong>${{esc(da.headline || "—")}}</strong></div><div style="font-size:0.82rem;color:var(--muted);margin-top:4px">${{esc((da.summary || "").slice(0, 260))}}</div></td>
        <td><div><strong>${{esc(db.headline || "—")}}</strong></div><div style="font-size:0.82rem;color:var(--muted);margin-top:4px">${{esc((db.summary || "").slice(0, 260))}}</div></td>
      </tr>`;
    }}).join("");

    document.getElementById("hlCompareTable").innerHTML = `<table>
      <thead><tr><th style="width:18%">Dimension</th><th style="width:41%">${{esc(a.name)}}</th><th style="width:41%">${{esc(b.name)}}</th></tr></thead>
      <tbody>${{rows}}</tbody>
    </table>`;
  }}

  selA.addEventListener("change", render);
  selB.addEventListener("change", render);
  render();
}})();
</script>
"""
    return _layout("harnesses.html", "Harness Lens", "Compare coding-agent harnesses side-by-side (system prompts, tools, compaction & permissions) and validate LoRA compatibility.", body)


def render_site() -> dict[str, str]:
    """Return mapping of `{filename: contents}` for the complete multi-page offline docs site."""
    return {
        "style.css": _style_css(),
        "app.js": _app_js(),
        "index.html": _page_index(),
        "runs.html": _page_runs(),
        "categories.html": _page_categories(),
        "providers.html": _page_providers(),
        "harnesses.html": _page_harnesses(),
        "database.html": _page_database(),
        "recipes.html": _page_recipes(),
        "tui.html": _page_tui(),
        "cli.html": _page_cli(),
    }


def render_html() -> str:
    """Backward-compatible helper returning the landing page HTML."""
    return _page_index()


def write(s: config.Settings | None = None, out_path: Path | None = None) -> Path:
    """Write the complete multi-page offline docs site into `<results_dir>/docs/` (or `out_path`).

    Returns the path to the entry `index.html` (or custom `.html` filename if `out_path` ends with `.html`).
    """
    if out_path is None:
        settings = s or config.load()
        site_dir = settings.results_path / "docs"
        entry_name = "index.html"
    elif out_path.suffix.lower() in (".html", ".htm"):
        site_dir = out_path.parent
        entry_name = out_path.name
    else:
        site_dir = out_path
        entry_name = "index.html"

    site_dir.mkdir(parents=True, exist_ok=True)
    files = render_site()
    for fname, content in files.items():
        (site_dir / fname).write_text(content, encoding="utf-8")
    logo_src = branding.logo_path(small=False)
    if logo_src and logo_src.is_file():
        shutil.copy2(logo_src, site_dir / "logo-tui.png")
    schema_src = branding.db_schema_path()
    if schema_src and schema_src.is_file():
        shutil.copy2(schema_src, site_dir / "db-schema.png")
    if entry_name != "index.html":
        (site_dir / entry_name).write_text(files["index.html"], encoding="utf-8")
    return site_dir / entry_name
