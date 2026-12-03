"""Multi-page offline interactive HTML documentation site for `gbench-tui` (`gbt`).

Generates a clean, self-contained multi-page docs website (`docs/index.html`, `runs.html`,
`categories.html`, `providers.html`, `database.html`, `tui.html`, `cli.html` + shared `style.css`
and `app.js`) with a persistent navigation sidebar, Dark/Light theme switcher, copy-to-clipboard
code blocks, live `gbench` catalog categories & exact per-benchmark metrics, and zero external CDNs.
"""
from __future__ import annotations

import html
from pathlib import Path

import gbench

from . import __version__, catalog, config, metrics, runner, theme as T

PAGES: tuple[tuple[str, str, str, str], ...] = (
    ("index.html", "Quickstart", "Start", "5-minute tutorial & Command Center overview"),
    ("runs.html", "Runs & Tiers", "Core", "How a complete gbench run works, tiers & presets"),
    ("categories.html", "Eval Categories", "Core", "Live gbench suites grouped by pillar & exact metrics"),
    ("providers.html", "Providers & hf-mem", "Core", "llama.cpp, Ollama, Docker, MLX/GGUF, LoRA Arena & hf-mem"),
    ("database.html", "DB, Datasette & Web", "Analyze", "SQLite, datasette-charts, HF Spaces & offline dashboards"),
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
  <link rel="stylesheet" href="style.css">
</head>
<body>
<div class="shell">
  <aside class="sidebar" id="sidebar">
    <div class="brand-row">
      <a class="brand" href="index.html">
        <span class="brand-mark">g</span>
        <span>gbench-tui</span>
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
        rows_html: list[str] = []
        for s in suites:
            m = met_map.get(s["name"])
            mtag = m.metric_tag if m else "—"
            mfull = m.metric_full if m else ""
            fast_pill = ' <span class="pill accent">★ fast local</span>' if s.get("light") else ""
            needs_html = "".join(f'<span class="pill warn">{_esc(n)}</span> ' for n in (s.get("needs") or []))
            rows_html.append(
                f'<tr data-fast="{"1" if s.get("light") else "0"}">'
                f'<td><code>{_esc(s["name"])}</code>{fast_pill}</td>'
                f'<td><span class="pill">{_esc(mtag)}</span><br><small style="color:var(--muted)">{_esc(mfull[:120])}</small></td>'
                f'<td>{needs_html or "<span class=pill>HTTP only</span>"}</td>'
                f"</tr>"
            )
        sections.append(
            f'<section data-filter-group="{_esc(pillar)}">'
            f'<h2>{_esc(pillar)} <span class="pill">{len(suites)} suites</span></h2>'
            f'<div class="table-wrap"><table>'
            f'<thead><tr><th style="width:28%">Suite</th><th style="width:48%">Exact gbench Metric</th><th style="width:24%">Requirements</th></tr></thead>'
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
<h2>SQLite Results Database (<code>gbench_results.db</code>)</h2>
<p>Press <kbd>S</kbd> from Home (or run <code>uv run gbt db sync</code>) to index all local runs, verbatim scores, performance metrics, official <code>gbench</code> benchmark definitions, and an optional <strong>Reference Community DB</strong> into a portable SQLite database.</p>

<div class="table-wrap">
  <table>
    <thead><tr><th>Table / View</th><th>Purpose</th></tr></thead>
    <tbody>
      <tr><td><code>runs</code></td><td>One row per run (<code>source</code> = <code>local</code>|<code>reference</code>, model, quant, adapter, <code>lora_scale</code>, <code>est_mem_gb</code>, tier, status, <code>gbench_commit</code>)</td></tr>
      <tr><td><code>scores</code></td><td>One row per <code>(run_id, kind, suite)</code> with exact <code>metric_tag</code>, <code>metric_full</code>, verbatim value, unit, sample count, and <code>scaffold_id</code></td></tr>
      <tr><td><code>benchmarks</code></td><td>Official <code>gbench</code> suite catalog with live-extracted scoring metrics and requirements</td></tr>
      <tr><td><code>v_leaderboard</code></td><td>Latest non-failed score per <code>(source, base_model, quant, adapter, suite)</code></td></tr>
      <tr><td><code>v_model_summary</code></td><td>Aggregated model ranking (<code>mean_pct</code>, <code>n_benchmarks</code>, <code>decode_tok_s</code>, <code>ttft_ms</code>, <code>est_mem_gb</code>)</td></tr>
    </tbody>
  </table>
</div>

<h2>Datasette + <code>datasette-charts</code> &amp; Hugging Face Spaces</h2>
<div class="card">
  <pre><code># Sync local runs + optional reference DB
uv run gbt db sync

# Launch Datasette + datasette-charts locally on http://127.0.0.1:8001
uv run gbt db explore

# Generate a serverless Datasette Lite browser URL for a publicly hosted DB
uv run gbt db lite-url https://example.com/gbench_results.db --query leaderboard_summary

# Scaffold a ready-to-push Hugging Face Docker Space (Datasette + charts + HTML dashboards)
uv run gbt db init-space -o ./hf-gbench-space --title "My gbench Results Hub"</code></pre>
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


def render_site() -> dict[str, str]:
    """Return mapping of `{filename: contents}` for the complete multi-page offline docs site."""
    return {
        "style.css": _style_css(),
        "app.js": _app_js(),
        "index.html": _page_index(),
        "runs.html": _page_runs(),
        "categories.html": _page_categories(),
        "providers.html": _page_providers(),
        "database.html": _page_database(),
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
    if entry_name != "index.html":
        (site_dir / entry_name).write_text(files["index.html"], encoding="utf-8")
    return site_dir / entry_name
