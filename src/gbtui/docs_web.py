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

from . import __version__, agent_skill, branding, catalog, config, contract as C, mcp_server, metrics, runner, theme as T

PAGES: tuple[tuple[str, str, str, str], ...] = (
    ("index.html", "Quickstart", "Start", "Install, first benchmark, TUI & coding agents in 5 minutes"),
    ("runs.html", "Runs & Tiers", "Core", "How a complete gbench run works, tiers & presets"),
    ("categories.html", "Eval Categories", "Core", "Live gbench suites grouped by pillar, metrics & CLI examples"),
    ("providers.html", "Providers & hf-mem", "Core", "llama.cpp, Ollama, Docker, MLX/GGUF, Batch run & hf-mem"),
    ("contract.html", "gbench ↔ gbt Contract", "Core", "Upstream gbench APIs, artifact fidelity boundary & CLI Contract v1.0"),
    ("agentic.html", "Agents: CLI, Skill & MCP", "Core", "CLI + Agent Skill (default), optional MCP server, traces, gates & Mission Control"),
    ("database.html", "SQLite DB & Dashboards", "Analyze", "SQLite ER schema, SQL analytical recipes & offline HTML dashboards"),
    ("recipes.html", "Recipes & FAQ", "Analyze", "Real-world workflows, architecture diagram & troubleshooting FAQ"),
    ("tui.html", "TUI & Shortcuts", "Reference", "All 12 Command Center items, keybindings & 17 themes"),
    ("cli.html", "CLI Reference", "Reference", "Every gbt subcommand, flag & raw gbench pass-through"),
)


def _esc(s: object) -> str:
    return html.escape(str(s or ""), quote=True)


def _style_css() -> str:
    return """/* gbench-tui documentation — Gemma.ai-inspired studio design with Google Sans & Google Sans Code */
:root {
  color-scheme: dark;
  --bg: #060913;
  --bg-elev: #0b1120;
  --bg-card: #0f1629;
  --bg-subtle: #151f38;
  --bg-hover: #1b2846;
  --border: rgba(138, 180, 248, 0.14);
  --border-strong: rgba(138, 180, 248, 0.28);
  --text: #f1f5ff;
  --text-soft: #b8c6e0;
  --muted: #8496b8;
  --accent: #8ab4f8;
  --accent-deep: #4285f4;
  --accent-ink: #041024;
  --violet: #c58af9;
  --pink: #f48fb1;
  --green: #81c995;
  --amber: #fdd663;
  --red: #f28b82;
  --accent-soft: color-mix(in srgb, var(--accent) 14%, transparent);
  --accent-line: color-mix(in srgb, var(--accent) 36%, transparent);
  --green-soft: color-mix(in srgb, var(--green) 14%, transparent);
  --amber-soft: color-mix(in srgb, var(--amber) 14%, transparent);
  --code-bg: #090e1c;
  --hero-glow: radial-gradient(92% 130% at 8% 0%, rgba(66, 133, 244, 0.24) 0%, rgba(168, 199, 250, 0.08) 42%, transparent 74%),
               radial-gradient(65% 95% at 96% 100%, rgba(197, 138, 249, 0.14) 0%, transparent 66%);
  --shadow: 0 1px 2px rgba(0, 0, 0, 0.24), 0 8px 28px rgba(2, 6, 18, 0.34);
  --shadow-lift: 0 4px 12px rgba(0, 0, 0, 0.32), 0 18px 42px rgba(2, 6, 18, 0.44);
  --radius-hero: 24px;
  --radius: 18px;
  --radius-sm: 12px;
  --radius-pill: 999px;
  --sidebar-w: 274px;
  --topbar-h: 62px;
  --mono: "Google Sans Code", ui-monospace, "SF Mono", SFMono-Regular, "JetBrains Mono", Menlo, Consolas, monospace;
  --sans: "Google Sans", "Google Sans Flex", -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
}

[data-theme="light"] {
  color-scheme: light;
  --bg: #f8fafd;
  --bg-elev: #ffffff;
  --bg-card: #ffffff;
  --bg-subtle: #eef3fb;
  --bg-hover: #e3ecfa;
  --border: rgba(26, 115, 232, 0.13);
  --border-strong: rgba(26, 115, 232, 0.28);
  --text: #0d1321;
  --text-soft: #3c485e;
  --muted: #5f6e86;
  --accent: #1a73e8;
  --accent-deep: #1558d6;
  --accent-ink: #ffffff;
  --violet: #6558f5;
  --pink: #c2185b;
  --green: #188038;
  --amber: #b06000;
  --red: #c5221f;
  --code-bg: #f2f6fc;
  --hero-glow: radial-gradient(88% 125% at 8% 0%, rgba(66, 133, 244, 0.14) 0%, rgba(168, 199, 250, 0.10) 45%, transparent 74%),
               radial-gradient(60% 90% at 96% 100%, rgba(101, 88, 245, 0.08) 0%, transparent 66%);
  --shadow: 0 1px 2px rgba(13, 19, 33, 0.04), 0 6px 20px rgba(26, 115, 232, 0.05);
  --shadow-lift: 0 4px 12px rgba(13, 19, 33, 0.06), 0 16px 34px rgba(26, 115, 232, 0.11);
}

*, *::before, *::after { box-sizing: border-box; }

html { scroll-padding-top: calc(var(--topbar-h) + 20px); }
html, body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font-family: var(--sans);
  font-size: 15.5px;
  line-height: 1.68;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
  text-rendering: optimizeLegibility;
}

::selection { background: color-mix(in srgb, var(--accent) 28%, transparent); }

a { color: var(--accent); text-decoration: none; text-underline-offset: 3px; }
a:hover { text-decoration: underline; }

:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
  border-radius: 8px;
}

* { scrollbar-width: thin; scrollbar-color: var(--border-strong) transparent; }
::-webkit-scrollbar { width: 9px; height: 9px; }
::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 999px; border: 2px solid transparent; background-clip: padding-box; }
::-webkit-scrollbar-track { background: transparent; }

/* App Shell */
.shell { display: flex; min-height: 100vh; }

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
  padding: 22px 16px 24px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.brand-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.brand-logo-wrap {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  text-decoration: none;
  background: var(--hero-glow), var(--bg-card);
  border-radius: 16px;
  padding: 10px 13px;
  border: 1px solid var(--border);
  box-shadow: var(--shadow);
  transition: transform 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease;
}
.brand-logo-wrap:hover { transform: translateY(-1px); border-color: var(--accent-line); box-shadow: var(--shadow-lift); }
.brand-logo { display: block; width: 46px; height: 46px; object-fit: contain; flex-shrink: 0; filter: drop-shadow(0 3px 8px rgba(2, 6, 18, 0.28)); }
.brand-text { display: flex; flex-direction: column; min-width: 0; line-height: 1.18; }
.brand-title { font-size: 1.05rem; font-weight: 700; letter-spacing: -0.025em; color: var(--text); }
.brand-sub { font-size: 0.74rem; color: var(--muted); font-family: var(--mono); margin-top: 2px; }

.schema-figure {
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 14px;
  margin: 16px 0 20px;
  box-shadow: var(--shadow);
}
.schema-figure img { display: block; width: 100%; height: auto; border-radius: 10px; }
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

.meta-pills { display: flex; flex-wrap: wrap; gap: 6px; }

.pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 10px;
  border-radius: var(--radius-pill);
  font-family: var(--mono);
  font-size: 0.72rem;
  font-weight: 500;
  line-height: 1.7;
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  color: var(--text-soft);
  white-space: nowrap;
  vertical-align: middle;
}
.pill.ok { color: var(--green); background: var(--green-soft); border-color: color-mix(in srgb, var(--green) 32%, transparent); }
.pill.accent { color: var(--accent); background: var(--accent-soft); border-color: var(--accent-line); }
.pill.pink { color: var(--pink); background: color-mix(in srgb, var(--pink) 14%, transparent); border-color: color-mix(in srgb, var(--pink) 32%, transparent); }
.pill.warn { color: var(--amber); background: var(--amber-soft); border-color: color-mix(in srgb, var(--amber) 32%, transparent); }
.pill.sm { font-size: 0.68rem; padding: 0 8px; }

.nav-section {
  font-size: 0.74rem;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--muted);
  margin: 14px 0 5px 14px;
}
.nav-list { display: flex; flex-direction: column; gap: 3px; }
.nav-link {
  position: relative;
  display: flex;
  align-items: center;
  padding: 8px 14px;
  border-radius: var(--radius-pill);
  color: var(--text-soft);
  font-size: 0.91rem;
  font-weight: 500;
  transition: background 0.16s ease, color 0.16s ease;
}
.nav-link:hover { background: var(--bg-subtle); color: var(--text); text-decoration: none; }
.nav-link.active {
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.sidebar-footer {
  margin-top: auto;
  padding-top: 14px;
  border-top: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 8px 14px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border);
  background: var(--bg-card);
  color: var(--text);
  font: inherit;
  font-size: 0.83rem;
  font-weight: 500;
  line-height: 1.3;
  cursor: pointer;
  white-space: nowrap;
  transition: border-color 0.16s ease, color 0.16s ease, background 0.16s ease;
}
.btn:hover { border-color: var(--accent-line); background: var(--accent-soft); color: var(--accent); text-decoration: none; }

/* Main Content Area */
.content-wrap { flex: 1; min-width: 0; display: flex; flex-direction: column; }

.topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  min-height: var(--topbar-h);
  background: color-mix(in srgb, var(--bg-elev) 82%, transparent);
  -webkit-backdrop-filter: saturate(170%) blur(14px);
  backdrop-filter: saturate(170%) blur(14px);
  border-bottom: 1px solid var(--border);
  padding: 10px 36px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}
.topbar-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
.menu-toggle { display: none; padding: 6px 12px; }
.crumb { font-size: 0.86rem; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.crumb strong { color: var(--text); font-weight: 600; }
.topbar-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }

main {
  width: 100%;
  max-width: 1040px;
  margin: 0 auto;
  padding: 34px 40px 80px;
}

/* Signature Gemma-inspired Editorial Hero */
.page-hero {
  position: relative;
  overflow: hidden;
  margin-bottom: 34px;
  padding: 32px 34px 30px;
  border-radius: var(--radius-hero);
  background: var(--hero-glow), var(--bg-card);
  border: 1px solid var(--border);
  box-shadow: var(--shadow);
}
.page-hero h1 {
  margin: 0 0 10px;
  font-size: clamp(1.85rem, 1.35rem + 1.6vw, 2.55rem);
  line-height: 1.12;
  letter-spacing: -0.03em;
  font-weight: 600;
  color: var(--text);
}
.page-hero p {
  margin: 0;
  color: var(--text-soft);
  font-size: 1.06rem;
  line-height: 1.62;
  max-width: 68ch;
}

h2 {
  position: relative;
  margin: 46px 0 16px;
  font-size: 1.42rem;
  line-height: 1.26;
  letter-spacing: -0.02em;
  font-weight: 600;
  color: var(--text);
}
h2 code, h3 code { font-size: 0.86em; }
h2 .pill { margin-left: 8px; }
h3 { margin: 0 0 8px; font-size: 1.05rem; line-height: 1.38; color: var(--text); font-weight: 600; }
.card h3 + pre, .card h3 + .code-wrap { margin-top: 10px; }
.card > h3:not(:first-child) { margin-top: 24px; }
p { margin: 0 0 13px; color: var(--text-soft); max-width: 76ch; }
.card p, td p { max-width: none; }
ul, ol { margin: 0 0 15px; padding-left: 22px; color: var(--text-soft); }
li { margin-bottom: 7px; }
li::marker { color: var(--accent); }
em { color: var(--text); }

.anchor {
  margin-left: 8px;
  opacity: 0;
  color: var(--muted);
  font-family: var(--mono);
  font-weight: 500;
  font-size: 0.86em;
  text-decoration: none;
  transition: opacity 0.15s;
}
h2:hover .anchor, .anchor:focus-visible { opacity: 1; }
.anchor:hover { color: var(--accent); text-decoration: none; }

/* Quiet Material-3 Cards & Grids */
.card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 22px 24px;
  margin-bottom: 18px;
  min-width: 0;
}
.card.flush { padding: 12px; }
.card > :last-child { margin-bottom: 0; }

.grid-2, .grid-3, .grid-4 { display: grid; gap: 16px; margin-bottom: 18px; }
.grid-2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.grid-3 { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; }
.grid-4 { grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 20px; }
.grid-2 > .card, .grid-3 > .card { margin-bottom: 0; }
.align-start { align-items: start; }

.nav-card {
  position: relative;
  display: block;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px 42px 20px 22px;
  transition: border-color 0.16s ease, background 0.16s ease;
}
.nav-card::after {
  content: "↗";
  position: absolute;
  right: 18px;
  top: 19px;
  font-family: var(--mono);
  font-size: 0.92rem;
  color: var(--muted);
  transition: color 0.16s ease, transform 0.16s ease;
}
.nav-card:hover { border-color: var(--accent-line); background: var(--bg-subtle); text-decoration: none; }
.nav-card:hover::after { color: var(--accent); transform: translate(2px, -2px); }
.nav-card h3 { color: var(--text); margin-bottom: 6px; }
.nav-card p { margin: 0; font-size: 0.89rem; line-height: 1.56; color: var(--muted); }

.step-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px 22px;
}
.step-card p { font-size: 0.91rem; margin: 0; }
.step-card.s2 .step-tag { color: var(--violet); }
.step-card.s3 .step-tag { color: var(--pink); }
.step-card.s4 .step-tag { color: var(--green); }
.step-tag {
  font-family: var(--mono);
  font-size: 0.76rem;
  font-weight: 600;
  color: var(--accent);
  margin-bottom: 8px;
}

/* Numbered steps (Quickstart) */
.steps { counter-reset: step; display: flex; flex-direction: column; gap: 14px; margin-bottom: 18px; }
.step {
  counter-increment: step;
  position: relative;
  padding: 20px 24px 20px 66px;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
}
.step::before {
  content: counter(step);
  position: absolute;
  left: 20px;
  top: 20px;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  font-family: var(--mono);
  font-size: 0.84rem;
  font-weight: 700;
  color: var(--accent-ink);
  background: var(--accent);
}
.step > :last-child { margin-bottom: 0; }

/* Callouts */
.callout {
  border-radius: var(--radius);
  padding: 16px 20px;
  margin: 18px 0;
  border: 1px solid var(--accent-line);
  background: color-mix(in srgb, var(--accent) 7%, var(--bg-card));
}
.callout.warn {
  border-color: color-mix(in srgb, var(--amber) 34%, transparent);
  background: color-mix(in srgb, var(--amber) 7%, var(--bg-card));
}
.callout.ok {
  border-color: color-mix(in srgb, var(--green) 34%, transparent);
  background: color-mix(in srgb, var(--green) 7%, var(--bg-card));
}
.callout strong { color: var(--text); }
.callout ul { margin: 8px 0 0; }
.callout > :last-child { margin-bottom: 0; }

/* Code & Google Sans Code Typography */
code {
  font-family: var(--mono);
  font-size: 0.86em;
  font-feature-settings: "liga" 0;
  background: var(--code-bg);
  border: 1px solid var(--border);
  padding: 0.12em 0.44em;
  border-radius: 7px;
  color: var(--text);
  overflow-wrap: break-word;
}
td code, th code { white-space: nowrap; }
.code-wrap { position: relative; margin: 12px 0 18px; }
pre {
  margin: 0;
  padding: 18px 20px;
  background: var(--code-bg);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  overflow-x: auto;
  font-family: var(--mono);
  font-size: 0.855rem;
  line-height: 1.66;
  color: var(--text);
  tab-size: 2;
}
pre code { background: transparent; border: 0; padding: 0; font-size: inherit; overflow-wrap: normal; }
.copy-btn {
  position: absolute;
  top: 10px;
  right: 10px;
  padding: 4px 11px;
  font-family: var(--mono);
  font-size: 0.72rem;
  font-weight: 500;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-strong);
  background: var(--bg-elev);
  color: var(--text-soft);
  cursor: pointer;
  transition: opacity 0.15s, border-color 0.15s, color 0.15s, background 0.15s;
}
.copy-btn:hover { border-color: var(--accent); background: var(--accent-soft); color: var(--accent); }
.copy-btn.done { color: var(--green); border-color: var(--green); }
@media (hover: hover) {
  .copy-btn { opacity: 0; }
  .code-wrap:hover .copy-btn, .copy-btn:focus-visible, .copy-btn.done { opacity: 1; }
}

details.cli-example { margin-top: 6px; }
details.cli-example summary { cursor: pointer; font-size: 0.8rem; color: var(--accent); width: fit-content; }
details.cli-example pre { margin-top: 6px; padding: 10px 12px; font-size: 0.8rem; }
.cell-desc { margin-top: 4px; font-size: 0.84rem; color: var(--text-soft); }
.cell-note { margin-top: 4px; font-size: 0.79rem; color: var(--muted); }

/* Tables */
.table-wrap {
  width: 100%;
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--bg-card);
  margin-bottom: 20px;
}
table { width: 100%; border-collapse: collapse; font-size: 0.89rem; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 12px 16px; border-bottom: 1px solid var(--border); vertical-align: top; }
tr:last-child td { border-bottom: 0; }
th {
  background: var(--bg-subtle);
  font-size: 0.77rem;
  font-weight: 600;
  color: var(--muted);
  white-space: nowrap;
}
tbody tr { transition: background 0.12s; }
tbody tr:hover { background: color-mix(in srgb, var(--bg-subtle) 58%, transparent); }
td { color: var(--text-soft); }
td strong { color: var(--text); }

/* Keyboard badges */
kbd {
  display: inline-block;
  min-width: 1.65em;
  padding: 0 7px;
  font-family: var(--mono);
  font-size: 0.76rem;
  font-weight: 600;
  line-height: 1.65;
  text-align: center;
  color: var(--accent);
  background: var(--code-bg);
  border: 1px solid var(--border-strong);
  border-radius: 7px;
}

/* Toolbar, search & pill tabs */
.toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 16px; }
.search-input {
  flex: 1;
  min-width: 220px;
  padding: 10px 16px 10px 38px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border);
  background: var(--bg-card) no-repeat 13px center / 16px 16px;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%238496b8' stroke-width='2' stroke-linecap='round'%3E%3Ccircle cx='11' cy='11' r='7'/%3E%3Cpath d='m20 20-3.5-3.5'/%3E%3C/svg%3E");
  color: var(--text);
  font: inherit;
  font-size: 0.9rem;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.search-input.narrow { max-width: 340px; }
.search-input::placeholder { color: var(--muted); }
.search-input:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }

.tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 18px; }
.tab {
  padding: 6px 14px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border);
  background: var(--bg-card);
  color: var(--text-soft);
  font: inherit;
  font-size: 0.82rem;
  font-weight: 500;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s, background 0.15s;
}
.tab:hover { border-color: var(--accent-line); color: var(--text); }
.tab.active { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); font-weight: 600; }
.tab.violet.active { background: var(--violet); border-color: var(--violet); color: #0b0618; font-weight: 600; }
.tab.green.active { background: var(--green); border-color: var(--green); color: #041d0f; font-weight: 600; }
[data-theme="light"] .tab.violet.active,
[data-theme="light"] .tab.green.active { color: #ffffff; }

.check-label { gap: 8px; cursor: pointer; }
.check-label input { accent-color: var(--accent); }

/* Agentic page widgets */
.panel-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
.panel-head h3 { margin: 0; }
.field-label {
  font-size: 0.76rem;
  font-weight: 600;
  color: var(--muted);
  margin: 14px 0 6px;
}
.field-label:first-child { margin-top: 0; }
.tool-list { display: flex; flex-direction: column; gap: 6px; max-height: 480px; overflow-y: auto; padding-right: 2px; }
.tool-item {
  text-align: left;
  width: 100%;
  padding: 10px 13px;
  border-radius: var(--radius-sm);
  cursor: pointer;
  border: 1px solid var(--border);
  background: var(--bg-subtle);
  color: var(--text);
  font: inherit;
  transition: border-color 0.15s, background 0.15s;
}
.tool-item:hover { border-color: var(--accent-line); }
.tool-item.active { border-color: var(--accent); background: var(--accent-soft); }
.tool-item-head { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
.tool-item-head code { font-weight: 600; color: var(--accent); background: transparent; border: 0; padding: 0; }
.tool-item-desc { font-size: 0.81rem; line-height: 1.48; color: var(--muted); margin-top: 3px; }
.empty-note { padding: 16px; color: var(--muted); }
.diagram { overflow-x: auto; }
.diagram svg { display: block; width: 100%; max-width: 920px; height: auto; margin: 0 auto; }

/* Theme Swatches */
.swatch-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(168px, 1fr)); gap: 10px; }
.swatch { background: var(--bg-card); border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 11px 14px; }
.swatch-name { font-weight: 600; font-size: 0.88rem; color: var(--text); }
.swatch-desc { font-size: 0.78rem; color: var(--muted); }

/* Prev / Next Page Footer */
.pager-nav {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin-top: 52px;
  padding-top: 24px;
  border-top: 1px solid var(--border);
}
.pager-link {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 16px 20px;
  border-radius: var(--radius);
  border: 1px solid var(--border);
  background: var(--bg-card);
  transition: border-color 0.16s ease, background 0.16s ease;
}
.pager-link:hover { border-color: var(--accent-line); background: var(--bg-subtle); text-decoration: none; }
.pager-link.next { text-align: right; }
.pager-dir { font-size: 0.76rem; font-weight: 500; color: var(--muted); }
.pager-title { font-size: 0.98rem; font-weight: 600; color: var(--text); }

.sidebar-backdrop { display: none; }
.hidden { display: none !important; }

/* Responsive Breakpoints */
@media (max-width: 1080px) {
  .grid-4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 960px) {
  .grid-3 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 820px) {
  .sidebar {
    position: fixed;
    left: 0;
    top: 0;
    z-index: 40;
    transform: translateX(-105%);
    transition: transform 0.22s ease;
    box-shadow: 0 0 40px rgba(0, 0, 0, 0.5);
  }
  .sidebar.open { transform: none; }
  .sidebar-backdrop.open {
    display: block;
    position: fixed;
    inset: 0;
    z-index: 30;
    background: rgba(2, 6, 16, 0.55);
  }
  .menu-toggle { display: inline-flex; }
  .topbar { padding: 10px 16px; }
  main { padding: 26px 18px 56px; }
  .page-hero { padding: 24px 22px; border-radius: 18px; }
  .grid-2, .grid-3, .grid-4, .pager-nav { grid-template-columns: 1fr; }
  .search-input.narrow { max-width: none; }
}
@media (max-width: 560px) {
  .topbar-actions .hide-sm { display: none; }
  .step { padding: 16px 16px 16px 54px; }
  .step::before { left: 14px; }
  .card { padding: 16px; }
}

@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { transition: none !important; scroll-behavior: auto !important; }
}

@media print {
  .sidebar, .topbar, .pager-nav, .copy-btn, .toolbar, .tabs { display: none !important; }
  main { max-width: none; padding: 0; }
  .card, .table-wrap, pre, .page-hero { box-shadow: none; break-inside: avoid; }
}
"""


def _app_js() -> str:
    return """(function () {
  // Persistent Dark / Light theme (initial value is applied by the inline <head> script)
  document.querySelectorAll('[data-toggle-theme]').forEach(btn => {
    btn.addEventListener('click', () => {
      const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = next;
      localStorage.setItem('gbt_docs_theme', next);
    });
  });

  // Mobile sidebar menu toggle (backdrop click, Escape and link click close it)
  const sidebar = document.getElementById('sidebar');
  const backdrop = document.getElementById('sidebarBackdrop');
  function setMenu(open) {
    if (!sidebar) return;
    sidebar.classList.toggle('open', open);
    if (backdrop) backdrop.classList.toggle('open', open);
    document.querySelectorAll('[data-toggle-menu]').forEach(b => b.setAttribute('aria-expanded', String(open)));
  }
  document.querySelectorAll('[data-toggle-menu]').forEach(btn => {
    btn.addEventListener('click', () => setMenu(!(sidebar && sidebar.classList.contains('open'))));
  });
  if (backdrop) backdrop.addEventListener('click', () => setMenu(false));
  document.addEventListener('keydown', e => { if (e.key === 'Escape') setMenu(false); });
  if (sidebar) sidebar.querySelectorAll('a').forEach(a => a.addEventListener('click', () => setMenu(false)));

  // Heading permalinks
  const used = new Set();
  document.querySelectorAll('main h2').forEach(h => {
    if (!h.id) {
      let base = (h.textContent || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'section';
      let id = base, i = 2;
      while (used.has(id) || document.getElementById(id)) id = base + '-' + i++;
      h.id = id;
    }
    used.add(h.id);
    const a = document.createElement('a');
    a.className = 'anchor';
    a.href = '#' + h.id;
    a.setAttribute('aria-label', 'Link to this section');
    a.textContent = '#';
    h.appendChild(a);
  });

  // Copy buttons on all code blocks (also used for dynamically rendered blocks)
  function addCopy(pre) {
    if (pre.parentNode && pre.parentNode.classList && pre.parentNode.classList.contains('code-wrap')) return;
    const wrap = document.createElement('div');
    wrap.className = 'code-wrap';
    pre.parentNode.insertBefore(wrap, pre);
    wrap.appendChild(pre);
    const btn = document.createElement('button');
    btn.className = 'copy-btn';
    btn.type = 'button';
    btn.textContent = 'Copy';
    btn.addEventListener('click', () => {
      const txt = pre.innerText || pre.textContent || '';
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(txt).then(() => {
          btn.textContent = 'Copied ✓';
          btn.classList.add('done');
          setTimeout(() => { btn.textContent = 'Copy'; btn.classList.remove('done'); }, 1400);
        });
      }
    });
    wrap.appendChild(btn);
  }
  window.gbtAddCopy = root => (root || document).querySelectorAll('pre').forEach(addCopy);
  window.gbtAddCopy();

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
        cur = ' aria-current="page"' if fname == active_file else ""
        nav_groups.append(f'<a class="{cls}" href="{_esc(fname)}"{cur}>{_esc(label)}</a>')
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
  <script>
    (function () {{
      var t = null;
      try {{ t = localStorage.getItem('gbt_docs_theme'); }} catch (e) {{}}
      if (t !== 'light' && t !== 'dark') t = window.matchMedia && matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
      document.documentElement.dataset.theme = t;
    }})();
  </script>
  <title>{_esc(page_title)} · gbench-tui (gbt) Docs</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Google+Sans+Code:ital,wght@0,400..700;1,400..700&family=Google+Sans:wght@400;500;600;700&display=swap">
  <link rel="icon" type="image/png" href="logo-gbt.png">
  <link rel="stylesheet" href="style.css">
</head>
<body>
<div class="shell">
  <aside class="sidebar" id="sidebar">
    <div class="brand-row">
      <a class="brand-logo-wrap" href="index.html" title="gbench-tui Home">
        <img class="brand-logo" src="logo-gbt.png" alt="gbench-tui logo">
        <span class="brand-text">
          <span class="brand-title">gbench-tui</span>
          <span class="brand-sub">gbt · docs</span>
        </span>
      </a>
    </div>
    <div class="meta-pills">
      <span class="pill ok">gbench {_esc(gb_ver)}</span>
      <span class="pill accent">gbt v{_esc(__version__)}</span>
    </div>
    <nav aria-label="Documentation">
      {''.join(nav_groups)}
    </nav>
    <div class="sidebar-footer">
      <a class="btn" href="../leaderboard.html">★ Leaderboard HTML</a>
      <a class="btn" href="../results.html">≡ Results &amp; Traces HTML</a>
      <a class="btn" href="llms.txt">◈ llms.txt (Agent Index)</a>
    </div>
  </aside>
  <div class="sidebar-backdrop" id="sidebarBackdrop"></div>

  <div class="content-wrap">
    <header class="topbar">
      <div class="topbar-left">
        <button class="btn menu-toggle" type="button" data-toggle-menu aria-controls="sidebar" aria-expanded="false" aria-label="Open navigation">☰</button>
        <div class="crumb">gbench-tui Docs / <strong>{_esc(page_title)}</strong></div>
      </div>
      <div class="topbar-actions">
        <a class="btn hide-sm" href="index.html">Home</a>
        <a class="btn hide-sm" href="categories.html">Suites</a>
        <button class="btn" type="button" data-toggle-theme aria-label="Toggle dark / light theme">◐ Theme</button>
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
<div class="steps">
  <div class="step">
    <h3>Install <code>gbt</code></h3>
    <pre><code># One-line installer: installs uv if needed, then gbt, then runs `gbt setup`
curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh

# Or with uv directly (no clone needed)
uv tool install git+https://github.com/emi-dm/gbench-tui
gbt setup</code></pre>
    <p><code>gbt setup</code> creates a clean config (no port scanning, no auto-saved endpoints) and installs the Agent Skill (<code>SKILL.md</code>) in the coding agents it detects. Add <code>--with-mcp</code> only if you also want the optional MCP server.</p>
  </div>

  <div class="step">
    <h3>Check the environment</h3>
    <pre><code>gbt doctor     # PATH, gbench, transformers, Docker, sandbox, Skill (and MCP if registered)
gbt context    # hardware, Docker, sandbox readiness, saved endpoints &amp; presets</code></pre>
  </div>

  <div class="step">
    <h3>Run a first benchmark</h3>
    <pre><code># Ad-hoc against any OpenAI-compatible server (preflight first, then a real smoke run)
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 \\
        --tokenizer LiquidAI/LFM3-1.7B --preset smoke --dry-run
gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 \\
        --tokenizer LiquidAI/LFM3-1.7B --preset smoke

# Or save it once as a reusable endpoint
gbt endpoint add lfm3 --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 \\
        --tokenizer LiquidAI/LFM3-1.7B --active
gbt run --endpoint lfm3 --preset smoke</code></pre>
    <p><code>--tokenizer</code> is only needed when <code>--model</code> is not a Hugging Face <code>org/model</code> ID (e.g. an Ollama tag).</p>
  </div>

  <div class="step">
    <h3>Explore results in the TUI</h3>
    <pre><code>gbt          # alias: gbench-tui · inside a clone: uv run gbt</code></pre>
    <ol>
      <li>Open <kbd>1</kbd> <strong>Endpoints</strong>: press <kbd>D</kbd> to discover running local providers (Ollama, Docker Model Runner, llama-server, LM Studio, vLLM). <kbd>Space</kbd> sets the active model, <kbd>s</kbd>/<kbd>u</kbd> load/unload it, <kbd>m</kbd> estimates memory with <strong>hf-mem</strong>.</li>
      <li>Open <kbd>2</kbd> <strong>Run</strong>: <code>evals</code> is the default tier. Toggle suites (<kbd>c</kbd> toggles a whole category), set <code>Samples / suite = 20</code>, and start.</li>
      <li>Open <kbd>6</kbd> <strong>Leaderboard</strong> → <kbd>o</kbd> for Radar &amp; Pareto charts, or press <kbd>S</kbd> on Home to sync <code>gbench_results.db</code>.</li>
    </ol>
  </div>
</div>

<div class="callout">
  <strong>Using a coding agent?</strong> After <code>gbt setup</code> the agent drives <code>gbt … --json</code> from its shell, guided by <code>SKILL.md</code>. Add more agents with <code>gbt install-skill --target all</code>. See <a href="agentic.html">Agents: CLI, Skill &amp; MCP</a>.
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
    <p>For local GGUFs, <code>gbt</code> starts <code>llama-server</code>. For Ollama, Docker, LM Studio, or vLLM, it probes <code>/v1/models</code>.</p>
  </div>
  <div class="step-card s2">
    <div class="step-tag">Step 2 · Execute</div>
    <h3>Run <code>gbench.cli</code></h3>
    <p>Executes <code>python -m gbench.cli --remote-endpoint ...</code> directly, tagging quant/MLX runs and streaming progress via <code>ProgressTracker</code> to <strong>4 · Live run</strong>.</p>
  </div>
  <div class="step-card s3">
    <div class="step-tag">Step 3 · Store</div>
    <h3>Verbatim Artifacts</h3>
    <p>Writes official JSON summaries, per-sample prompt/response traces, scaffold IDs, and hardware metadata into a timestamped run folder.</p>
  </div>
  <div class="step-card s4">
    <div class="step-tag">Step 4 · Analyze</div>
    <h3>Compare &amp; Rank</h3>
    <p>Diff A vs B (<kbd>d</kbd>), inspect Radar/Pareto charts (<strong>6 · Leaderboard</strong>), or query via <strong>SQLite (<code>gbt db query</code> / MCP)</strong>.</p>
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
<p>Pick a <strong>Preset</strong> in <strong>2 · Run</strong> or <strong>3 · Batch run</strong> to chain multiple tiers automatically in one launch.</p>
<div class="table-wrap">
  <table>
    <thead><tr><th>Preset</th><th>Label</th><th>Pipeline</th><th>Description</th></tr></thead>
    <tbody>{''.join(preset_rows)}</tbody>
  </table>
</div>

<h2>Using Ollama / MLX / <code>llama.cpp</code> with Coding Evals</h2>
<p>You do <em>not</em> need vLLM to run <code>evals</code>. <code>gbt</code> always calls <code>gbench --remote-endpoint &lt;url&gt;/v1</code> over OpenAI-compatible HTTP, so inference works with <strong>Ollama (MLX &amp; GGUF)</strong>, <strong>llama.cpp</strong>, <strong>Docker Model Runner</strong>, <strong>LM Studio</strong>, and remote APIs. What changes per suite is where <code>gbench</code> <em>executes the generated code</em>:</p>
<div class="table-wrap">
  <table>
    <thead><tr><th>Code execution</th><th>Suites</th><th>Requirement</th><th>macOS</th></tr></thead>
    <tbody>
      <tr><td><strong>bubblewrap / prctl</strong></td><td><code>cruxeval</code>, <code>lcb</code>, <code>codeforces</code>, <code>nestful</code>, <code>acebench</code>, <code>scicode</code></td><td>Linux with <code>bwrap</code> + <code>prctl</code> (or <code>gbt docker build</code> + <code>--runtime docker</code>)</td><td>Run <code>gbt docker build</code> once and pass <code>--runtime docker</code> / <code>auto</code> (inference stays native on Apple Silicon)</td></tr>
      <tr><td><strong>Docker sandbox</strong></td><td><code>bigcodebench</code>, <code>multipl_e</code>, <code>aider_polyglot</code>, <code>swe_bench_*</code></td><td>Docker running + locally built <code>gbench</code> images</td><td>Works with Docker Desktop</td></tr>
    </tbody>
  </table>
</div>
<div class="callout warn">
  <strong>Check before long runs:</strong> run the <code>preflight</code> tier (<code>gbt run … --tier preflight</code> or <strong>◇ Preflight check</strong> in <strong>2 · Run</strong>). It validates these prerequisites without sending a single prompt. <code>GBENCH_SANDBOX=none</code> runs model-generated code directly on your machine, so only enable it deliberately (<code>gbt env set GBENCH_SANDBOX none</code>).
</div>

<h2>Docker Sandboxes (<code>sbx</code>) &amp; Isolated Linux Runtime (<code>--runtime auto</code> / <code>docker</code>)</h2>
<p>Execute untrusted model-generated code safely on <strong>any OS (Linux, macOS, or Windows)</strong>. Run your coding agent + <code>gbt</code> inside a hardware-isolated <strong>Docker Sandbox (<code>sbx</code>)</strong> microVM (where <code>--runtime auto</code> runs <code>gbench</code> natively with real <code>bubblewrap</code> + <code>prctl</code> and zero nested Docker), or build the minimal multi-stage Linux image once (<code>gbt docker build</code>, ~0.76&nbsp;GiB; verify with <code>gbt docker check</code>) to isolate code-eval suites (<code>cruxeval</code>, <code>lcb</code>, <code>nestful</code>, <code>acebench</code>, <code>codeforces</code>, <code>scicode</code>) inside an ephemeral container while model inference stays native on your host. Containers are ephemeral (<code>docker run --rm --init</code>) and write verbatim artifacts directly to your host via <strong>bind mounts</strong> (no hidden Docker volumes):</p>
<div class="table-wrap">
  <table>
    <thead><tr><th>Host Path</th><th>Container Path</th><th>Mode</th><th>Purpose</th></tr></thead>
    <tbody>
      <tr><td><code>&lt;results_dir&gt;/&lt;run_id&gt;</code></td><td><code>/results</code></td><td><code>rw</code></td><td>Verbatim <code>gbench</code> JSON, CSV &amp; traces — immediately visible in Results, Leaderboard &amp; SQLite</td></tr>
      <tr><td><code>~/.cache/huggingface</code> (or <code>$HF_HOME</code>)</td><td><code>/root/.cache/huggingface</code></td><td><code>rw</code></td><td>Shared HF datasets, tokenizers &amp; auth cache (no duplicate downloads)</td></tr>
      <tr><td><code>&lt;local_tokenizer&gt;</code> (if local path)</td><td><code>/tokenizer</code></td><td><code>ro</code></td><td>Read-only local tokenizer directory/file</td></tr>
      <tr><td><code>&lt;plugin_dir&gt;</code> (if configured)</td><td><code>/plugins/&lt;i&gt;</code></td><td><code>ro</code></td><td>Read-only custom <code>gbench</code> eval plugins</td></tr>
    </tbody>
  </table>
</div>
<p>Loopback URLs (<code>127.0.0.1</code> / <code>localhost</code>) are rewritten automatically to <code>host.docker.internal</code>; API keys and <code>HF_TOKEN</code> are forwarded by variable name only (<code>-e VAR</code>) so secrets never appear in command logs; and <code>GBENCH_SANDBOX=required</code> stays active inside Linux even if your macOS host set <code>GBENCH_SANDBOX=none</code>.</p>
<div class="card">
  <h3>Running Inside a Docker Sandbox (<code>sbx</code>) Against a Local or Remote Endpoint</h3>
  <pre><code># 1. Create a 2 GiB microVM sandbox (Linux, macOS, or Windows)
sbx create -m 2g --cpus 2 --name gbench-eval opencode .

# 2. Allowlist ONLY your host inference port (11434=Ollama, 1234=LM Studio, 8080=llama-server), Astral (`uv`) &amp; Hugging Face (`**` covers multi-level CDNs)
sbx policy allow network --sandbox gbench-eval \
  "localhost:11434,astral.sh,**.astral.sh,huggingface.co,**.hf.co,**.huggingface.co"

# 3. Install gbt inside the sandbox and run evals via host.docker.internal (omit --tokenizer for HF org/model IDs)
sbx exec gbench-eval -- bash -lc '
  curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh
  gbt run --base-url http://host.docker.internal:11434/v1 \
          --model "&lt;MODEL_ID&gt;" --tokenizer "&lt;HF_ORG/REPO&gt;" \
          --evals cruxeval gsm8k --eval-limit 10 --max-output-tokens 32768 --json
'

# Remote endpoint alternative (allowlist API domain &amp; pass env var name, never literal keys):
sbx policy allow network --sandbox gbench-eval api.openrouter.ai
sbx exec gbench-eval -- bash -lc '
  export MY_API_KEY="&lt;your_key&gt;"
  gbt run --base-url https://api.openrouter.ai/api/v1 \
          --model "&lt;org/model&gt;" --api-key-env MY_API_KEY \
          --evals cruxeval gsm8k --eval-limit 10 --max-output-tokens 32768 --json
'</code></pre>
  <p class="cell-note">Once installed, you can also run <code>sbx run gbench-eval</code> to launch your coding agent interactively inside the sandbox.</p>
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
                f'<div class="cell-desc">{_esc(sdesc[:200])}</div>'
                f'<details class="cli-example"><summary>CLI Example</summary>'
                f'<pre><code>{_esc(cmd)}</code></pre></details>'
                f'</td>'
                f'<td><span class="pill">{_esc(mtag)}</span>'
                f'<div class="cell-note">{_esc(mfull[:150])}</div></td>'
                f'<td>{needs_html or "<span class=pill>HTTP only</span>"}</td>'
                f"</tr>"
            )
        ex_box = (
            f'<div class="callout">'
            f'<strong>Typical task example:</strong> {_esc(pillar_ex)}<br>'
            f'<span class="cell-note">Quick start: </span>'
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
  <label class="btn check-label">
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
<h2>Local Providers &amp; Model Lifecycle</h2>
<p>In <strong>1 · Endpoints</strong>, press <kbd>D</kbd> to discover providers running on localhost (the CLI and <code>gbt context</code> never scan ports; they only probe endpoints you saved). Discovered models are grouped under their provider, with a status strip at the top and memory residency badges (<code>● LOADED</code>, <code>◐ READY</code>, <code>○ OFF</code>).</p>

<div class="table-wrap">
  <table>
    <thead><tr><th>Provider</th><th>Port / Endpoint</th><th>Load (<kbd>s</kbd>)</th><th>Unload (<kbd>u</kbd>)</th><th>Pull (<kbd>P</kbd>)</th></tr></thead>
    <tbody>
      <tr><td><strong>⚙ llama.cpp (GGUF)</strong></td><td><code>:8080 / :8081</code></td><td>Starts <code>llama-server</code></td><td>Stops <code>llama-server</code> cleanly</td><td>Import local GGUFs via <kbd>g</kbd> / <kbd>F</kbd></td></tr>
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
  <p>Inspects Safetensors, GGUF, or ONNX headers via HTTP Range / local file headers without downloading weights, showing proportional bars for <strong>Weights</strong>, <strong>KV Cache</strong>, and <strong>Overhead</strong> against your GPU or Unified Memory.</p>
  <p>Recalculate live inside the screen:</p>
  <ul>
    <li><kbd>c</kbd> — change context length (<code>--max-model-len</code>)</li>
    <li><kbd>b</kbd> — change batch size / concurrent slots</li>
    <li><kbd>k</kbd> — pick a <strong>format-valid KV cache dtype</strong> (Safetensors: <code>auto, bfloat16, float16, fp8, fp8_e4m3, fp8_e5m2</code> · GGUF: <code>auto, F16, BF16, F32, Q8_0, Q4_0, …</code>)</li>
    <li><kbd>g</kbd> — simulate a different GPU capacity (e.g. <code>24GiB</code>, <code>48GiB</code>, <code>8x80GiB</code>)</li>
    <li><kbd>m</kbd> — estimate another Hugging Face repo ID or <code>.gguf</code> · <kbd>j</kbd> — view raw JSON</li>
  </ul>
</div>

<h2>Sequential Batch Runs (<kbd>3</kbd>)</h2>
<div class="grid-2">
  <div class="card">
    <h3>Same preset, several endpoints</h3>
    <p>Run the exact same <code>gbench</code> preset sequentially across multiple endpoints (e.g. Ollama MLX vs llama.cpp GGUF Q4 vs Q8). Local <code>llama-server</code> instances are stopped between endpoints to avoid OOM.</p>
  </div>
  <div class="card">
    <h3>Fine-tuned models</h3>
    <p>Merge the fine-tune into the base weights and serve it under its own model id. It is just another endpoint: run it next to the base model via <strong>3 · Batch run</strong> (or <code>gbt run --endpoints …</code>) and diff the two runs with <kbd>d</kbd> in <strong>5 · Results</strong>.</p>
  </div>
</div>
"""
    return _layout("providers.html", "Providers, MLX/GGUF & hf-mem", "Manage local runtimes, load/unload models, inspect MLX vs GGUF, and estimate VRAM/RAM.", body)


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
    <li><code>v_leaderboard</code> joins <code>scores</code> + <code>runs</code> keeping the latest non-failed run per <code>(source, base_model, quant, suite)</code>; <code>v_model_summary</code> aggregates it into Pareto-ready KPIs.</li>
    <li><strong>Indexes:</strong> <code>idx_scores_suite</code>, <code>idx_scores_model</code>, and <code>idx_runs_model</code> keep SQL queries instantaneous.</li>
  </ul>
</div>

<div class="table-wrap">
  <table>
    <thead><tr><th>Object</th><th>Kind</th><th>Primary / Foreign Keys</th><th>Key Columns</th></tr></thead>
    <tbody>
      <tr><td><code>runs</code></td><td><span class="pill accent">TABLE</span></td><td><code>PK: run_id</code></td><td><code>source</code>, <code>timestamp</code>, <code>started</code>, <code>duration_s</code>, <code>model</code>, <code>base_model</code>, <code>quant</code>, <code>quant_bits</code>, <code>est_mem_gb</code>, <code>tier</code>, <code>status</code>, <code>gbench_version</code>, <code>gbench_commit</code>, <code>notes</code>, <code>tags_json</code></td></tr>
      <tr><td><code>scores</code></td><td><span class="pill accent">TABLE</span></td><td><code>PK: (run_id, kind, suite)</code><br><code>FK: run_id → runs</code></td><td><code>source</code>, <code>model</code>, <code>base_model</code>, <code>quant</code>, <code>pillar</code>, <code>metric_tag</code>, <code>metric_full</code>, <code>value</code>, <code>unit</code>, <code>n</code>, <code>correct</code>, <code>status</code>, <code>comparable</code>, <code>scaffold_id</code></td></tr>
      <tr><td><code>benchmarks</code></td><td><span class="pill accent">TABLE</span></td><td><code>PK: suite</code></td><td><code>pillar</code>, <code>metric_tag</code>, <code>metric_full</code>, <code>needs</code>, <code>source_file</code></td></tr>
      <tr><td><code>v_leaderboard</code></td><td><span class="pill ok">VIEW</span></td><td>Derived from <code>scores JOIN runs</code></td><td><code>source</code>, <code>base_model</code>, <code>quant</code>, <code>suite</code>, <code>pillar</code>, <code>metric_tag</code>, <code>value</code>, <code>unit</code>, <code>n</code>, <code>scaffold_id</code>, <code>est_mem_gb</code>, <code>quant_bits</code>, <code>updated_at</code>, <code>run_id</code></td></tr>
      <tr><td><code>v_model_summary</code></td><td><span class="pill pink">VIEW</span></td><td>Aggregated from <code>v_leaderboard</code></td><td><code>source</code>, <code>base_model</code>, <code>quant</code>, <code>mean_pct</code>, <code>n_benchmarks</code>, <code>decode_tok_s</code>, <code>ttft_ms</code>, <code>est_mem_gb</code>, <code>quant_bits</code>, <code>latest_run</code></td></tr>
    </tbody>
  </table>
</div>

<h2>Querying <code>gbench_results.db</code> (CLI, MCP, <code>sqlite3</code> &amp; DuckDB)</h2>
<div class="card">
  <pre><code># Sync local runs + optional reference DB
gbt db sync --json

# Run read-only SQL directly from CLI (or via MCP `query_results_db` from any coding agent)
gbt db query "SELECT base_model, quant, mean_pct, est_mem_gb FROM v_model_summary ORDER BY mean_pct DESC" --json

# Export a secret-redacted community submission bundle (strips sample_traces)
gbt db export-submission -o ./community-submission --json</code></pre>
  <p style="margin-bottom:0;color:var(--text-soft)"><code>gbench_results.db</code> is a standard SQLite file — open or query it with <code>gbt db query</code>, MCP <code>query_results_db</code>, <code>sqlite3</code>, DuckDB, or any SQLite viewer.</p>
</div>

<h2>SQL Analytical Recipes (Derived Columns)</h2>
<p>Run any query below via <code>gbt db query "&lt;SQL&gt;" --json</code> or ask your coding agent to execute it over MCP <code>query_results_db</code>. SQLite computes derived columns on the fly (<code>model_variant</code>, <code>score_per_gib</code>, <code>delta_pct</code>, <code>backend</code>, <code>verdict</code>) without modifying the database.</p>

<div class="grid-2">
  <div class="card">
    <h3>1. Ranking + Derived <code>model_variant</code> &amp; <code>score_per_gib</code></h3>
    <pre><code>SELECT
  base_model || ' [' || COALESCE(NULLIF(quant,''),'default') || ']' AS model_variant,
  mean_pct,
  est_mem_gb,
  ROUND(mean_pct / NULLIF(est_mem_gb, 0), 2) AS score_per_gib
FROM v_model_summary
WHERE mean_pct IS NOT NULL
ORDER BY mean_pct DESC;</code></pre>
  </div>
  <div class="card">
    <h3>2. Model A vs Model B Derived <code>delta_pct</code> &amp; <code>verdict</code></h3>
    <pre><code>-- e.g. a merged fine-tune (B) against its base model (A)
SELECT
  b.suite,
  ROUND(a.value, 2) AS a_pct,
  ROUND(b.value, 2) AS b_pct,
  ROUND(b.value - a.value, 2) AS delta_pct,
  CASE WHEN b.value - a.value &gt; 0.5 THEN 'improved'
       WHEN b.value - a.value &lt; -0.5 THEN 'regressed'
       ELSE 'neutral' END AS verdict
FROM v_leaderboard a
JOIN v_leaderboard b
  ON a.suite = b.suite AND a.source = b.source
WHERE a.base_model = 'lfm3-1.7b' AND b.base_model = 'lfm3-1.7b-opencode'
  AND a.unit = '%'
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
    <h3>4. Quantization Curve (<code>quant_bits</code> vs <code>mean_pct</code>)</h3>
    <pre><code>SELECT
  base_model,
  quant,
  quant_bits,
  mean_pct,
  decode_tok_s
FROM v_model_summary
WHERE quant_bits IS NOT NULL AND mean_pct IS NOT NULL
ORDER BY base_model, quant_bits ASC;</code></pre>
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
  base_model || ' [' || COALESCE(NULLIF(quant,''),'default') || ']' AS model_variant,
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

<h2>Shared Community Results Hub on Hugging Face Spaces (Concept &amp; Benefits)</h2>
<p>Because <code>leaderboard.html</code>, <code>results.html</code>, and <code>gbench_results.db</code> are completely self-contained files, a team or community can host a <strong>Static Hugging Face Space</strong> without any database server or web framework dependencies.</p>
<div class="card" style="overflow-x:auto">
  <svg viewBox="0 0 900 220" width="100%" style="max-width:900px;height:auto;display:block;margin:0 auto" role="img" aria-label="Shared Hugging Face Space Community Hub Architecture">
    <defs>
      <marker id="dbArr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent)"/>
      </marker>
      <marker id="dbArrGreen" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--green)"/>
      </marker>
    </defs>
    <rect x="12" y="20" width="185" height="180" rx="12" fill="var(--bg-subtle)" stroke="var(--accent)" stroke-width="1.5"/>
    <text x="104" y="44" text-anchor="middle" fill="var(--accent)" font-size="12.5" font-weight="700">Local Contributors</text>
    <rect x="26" y="60" width="157" height="34" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="104" y="81" text-anchor="middle" fill="var(--text)" font-size="11">Apple Silicon (MLX / GGUF)</text>
    <rect x="26" y="104" width="157" height="34" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="104" y="125" text-anchor="middle" fill="var(--text)" font-size="11">llama.cpp GGUF Batches</text>
    <rect x="26" y="148" width="157" height="34" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="104" y="169" text-anchor="middle" fill="var(--text)" font-size="11">CUDA / vLLM / Docker MR</text>

    <rect x="236" y="45" width="188" height="130" rx="12" fill="var(--bg-subtle)" stroke="var(--amber)" stroke-width="1.5"/>
    <text x="330" y="70" text-anchor="middle" fill="var(--amber)" font-size="12" font-weight="700">Redacted Submission</text>
    <text x="330" y="94" text-anchor="middle" fill="var(--text)" font-size="11">gbt db export-submission</text>
    <text x="330" y="116" text-anchor="middle" fill="var(--muted)" font-size="10.5">• redact_secrets() applied</text>
    <text x="330" y="134" text-anchor="middle" fill="var(--muted)" font-size="10.5">• sample_traces stripped</text>
    <text x="330" y="152" text-anchor="middle" fill="var(--muted)" font-size="10.5">• scaffold_id &amp; commit kept</text>

    <rect x="464" y="20" width="205" height="180" rx="12" fill="var(--bg-subtle)" stroke="var(--violet)" stroke-width="1.5"/>
    <text x="566" y="44" text-anchor="middle" fill="var(--violet)" font-size="12.5" font-weight="700">Shared HF Space (Static)</text>
    <rect x="478" y="60" width="177" height="54" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="566" y="81" text-anchor="middle" fill="var(--text)" font-size="11.5" font-weight="600">Community gbench_results.db</text>
    <text x="566" y="100" text-anchor="middle" fill="var(--muted)" font-size="10">v_leaderboard · v_model_summary</text>
    <rect x="478" y="126" width="177" height="56" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="566" y="148" text-anchor="middle" fill="var(--text)" font-size="11.5" font-weight="600">Static HTML Dashboards</text>
    <text x="566" y="167" text-anchor="middle" fill="var(--muted)" font-size="10">leaderboard.html · results.html</text>

    <rect x="708" y="34" width="180" height="152" rx="12" fill="var(--bg-subtle)" stroke="var(--green)" stroke-width="1.5"/>
    <text x="798" y="58" text-anchor="middle" fill="var(--green)" font-size="12" font-weight="700">Users &amp; Agents</text>
    <text x="798" y="84" text-anchor="middle" fill="var(--text)" font-size="11">Attach as reference_db</text>
    <text x="798" y="106" text-anchor="middle" fill="var(--muted)" font-size="10">local vs reference SQL</text>
    <text x="798" y="128" text-anchor="middle" fill="var(--muted)" font-size="10">MCP query_results_db</text>
    <text x="798" y="150" text-anchor="middle" fill="var(--muted)" font-size="10">Zero-download pre-eval</text>
    <text x="798" y="168" text-anchor="middle" fill="var(--muted)" font-size="10">model &amp; quant discovery</text>

    <line x1="197" y1="110" x2="234" y2="110" stroke="var(--accent)" stroke-width="2" marker-end="url(#dbArr)"/>
    <line x1="424" y1="110" x2="462" y2="110" stroke="var(--accent)" stroke-width="2" marker-end="url(#dbArr)"/>
    <line x1="669" y1="110" x2="706" y2="110" stroke="var(--green)" stroke-width="2" marker-end="url(#dbArrGreen)"/>
  </svg>
</div>
<div class="grid-3" style="margin-top:12px">
  <div class="card">
    <h3>Apples-to-Apples Baselines</h3>
    <p>Compare <code>source = 'local'</code> vs <code>source = 'reference'</code> on matching <code>scaffold_id</code> &amp; <code>gbench_commit</code> to catch serving or quantization regressions immediately.</p>
  </div>
  <div class="card">
    <h3>Multi-Hardware Pareto Data</h3>
    <p>Share real Apple Silicon MLX, <code>llama.cpp</code> GGUF, and CUDA/vLLM scores, tok/s, TTFT, and <code>hf-mem</code> GiB footprints so agents pick winners before downloading weights.</p>
  </div>
  <div class="card">
    <h3>Privacy-Safe &amp; Static</h3>
    <p><code>export-submission</code> strips raw traces and redacts secrets automatically; hosting static HTML + SQLite on HF Spaces needs zero backend servers.</p>
  </div>
</div>
"""
    return _layout("database.html", "SQLite DB & Offline Web Dashboards", "Query verbatim gbench results with SQL (CLI / MCP / sqlite3 / DuckDB) or explore offline HTML dashboards.", body)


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
      <li><kbd>1</kbd> <strong>Endpoints</strong> — Providers, Load/Unload/Pull, GGUF &amp; <code>hf-mem</code></li>
      <li><kbd>2</kbd> <strong>Run</strong> — Launch <code>evals</code> (default), Golden Set, perf, quality &amp; preflight</li>
      <li><kbd>3</kbd> <strong>Batch run</strong> — one preset sequentially across several endpoints</li>
      <li><kbd>4</kbd> <strong>Live run</strong> — Real-time ProgressTracker &amp; streamed logs</li>
    </ul>
  </div>
  <div class="card">
    <h3>ANALYZE</h3>
    <ul>
      <li><kbd>5</kbd> <strong>Results</strong> — Scores, traces, Compare A/B &amp; Shard Merge</li>
      <li><kbd>6</kbd> <strong>Leaderboard</strong> — Pillars, rankings &amp; Radar/Pareto HTML</li>
      <li><kbd>7</kbd> <strong>Suites</strong> — Live <code>gbench</code> catalog &amp; quick queue</li>
      <li><kbd>8</kbd> <strong>Metrics</strong> — Exact per-benchmark scoring formulas</li>
      <li><kbd>9</kbd> <strong>Export</strong> — HF JSONL / Parquet datasets &amp; reports</li>
    </ul>
  </div>
  <div class="card">
    <h3>SYSTEM</h3>
    <ul>
      <li><kbd>g</kbd> <strong>gbench &amp; DB</strong> — Hardware/GPU, SQLite DB, Skill (<kbd>K</kbd>), MCP (<kbd>M</kbd>) &amp; <code>GBENCH_*</code></li>
      <li><kbd>s</kbd> <strong>Settings</strong> — 17 themes, Reference DB, memory guard &amp; paths</li>
      <li><kbd>h</kbd> <strong>Docs (web)</strong> — Open this multi-page documentation site</li>
    </ul>
  </div>
</div>

<div class="callout">
  <strong>Mission Control:</strong> <kbd>4</kbd> <strong>Live run</strong> also follows runs started outside the TUI, for example by a coding agent in another terminal pane, and Results/Leaderboard pick them up when they finish. See <a href="agentic.html#mission-control">What is Mission Control?</a>
</div>

<h2>Keyboard Shortcuts Reference</h2>
<div class="table-wrap">
  <table>
    <thead><tr><th>Screen</th><th>Shortcuts</th></tr></thead>
    <tbody>
      <tr><td><strong>Home</strong></td><td><kbd>↑</kbd>/<kbd>↓</kbd> move · <kbd>Enter</kbd> open · <kbd>1</kbd>–<kbd>9</kbd>/<kbd>g</kbd>/<kbd>s</kbd>/<kbd>h</kbd> jump · <kbd>S</kbd> SQLite DB · <kbd>W</kbd> gbench web · <kbd>t</kbd>/<kbd>T</kbd> themes · <kbd>?</kbd> help · <kbd>q</kbd> quit</td></tr>
      <tr><td><strong>1 · Endpoints</strong></td><td><kbd>s</kbd> Load · <kbd>u</kbd> Unload · <kbd>P</kbd> Pull · <kbd>D</kbd> Discover · <kbd>m</kbd>/<kbd>M</kbd> hf-mem · <kbd>g</kbd>/<kbd>F</kbd> GGUF · <kbd>Space</kbd> active · <kbd>Enter</kbd> edit · <kbd>t</kbd> test · <kbd>d</kbd> delete</td></tr>
      <tr><td><strong>hf-mem Screen</strong></td><td><kbd>c</kbd> ctx · <kbd>b</kbd> batch · <kbd>k</kbd> KV dtype (format-aware) · <kbd>g</kbd> GPU capacity · <kbd>m</kbd> switch model · <kbd>j</kbd> raw JSON · <kbd>q</kbd> back</td></tr>
      <tr><td><strong>2 · Run / Picker</strong></td><td><kbd>Enter</kbd> edit/pick · <kbd>Space</kbd> toggle suite · <kbd>c</kbd> toggle entire category · <kbd>/</kbd> filter · <kbd>a</kbd> all/none · <kbd>i</kbd> suite card</td></tr>
      <tr><td><strong>5 · Results</strong></td><td><kbd>Enter</kbd> details/traces · <kbd>D</kbd> delete · <kbd>d</kbd> Compare A/B · <kbd>v</kbd> valid/invalid · <kbd>n</kbd> note · <kbd>a</kbd>/<kbd>A</kbd> archive · <kbd>M</kbd> Merge · <kbd>o</kbd> results.html · <kbd>S</kbd> DB · <kbd>x</kbd> export · <kbd>?</kbd> keys</td></tr>
      <tr><td><strong>6 · Leaderboard</strong></td><td><kbd>Enter</kbd> breakdown · <kbd>p</kbd> pillar · <kbd>c</kbd> comparable · <kbd>←</kbd>/<kbd>→</kbd> columns · <kbd>w</kbd>/<kbd>o</kbd> write/open HTML</td></tr>
    </tbody>
  </table>
</div>

<h2>17 Live-Preview Color Themes (<kbd>t</kbd> / <kbd>T</kbd>)</h2>
<div class="swatch-grid">{swatches}</div>
"""
    return _layout("tui.html", "TUI Workspace, Shortcuts & Themes", "Master the Command Center, every screen's hotkeys, and all 17 live-preview color themes.", body)


def _page_cli() -> str:
    body = """
<div class="callout">
  Commands are shown as <code>gbt …</code> (installed globally). Inside a clone, prefix them with <code>uv run</code>. Every command accepts <code>--json</code> under <strong>CLI Contract v1.0</strong>: success is <code>{"schema_version":"1.0","ok":true,"data":…}</code>, errors are <code>{"schema_version":"1.0","ok":false,"error":{"code":"…","message":"…","hint":"…"}}</code>, and exit codes are <code>0</code> ok · <code>1</code> gate/doctor/run failed · <code>2</code> invalid args / config / not comparable / approval required · <code>124</code> <code>gbt wait</code> timeout. See <a href="contract.html">gbench ↔ gbt Contract →</a>.
</div>

<div class="toolbar">
  <input id="pageSearch" class="search-input" type="search" placeholder="Filter commands (e.g. endpoint, mem, run, gate, db, export)…">
</div>

<section data-filter-group="Setup">
  <h2>Setup &amp; Environment</h2>
  <pre><code>gbt setup [--agents auto|all|none] [--with-mcp] [--json] # clean config + SKILL.md (MCP opt-in)
gbt doctor [--json]                                       # PATH, gbench, transformers, Docker, sandbox, Skill/MCP
gbt context [--timeout 0.8] [--json]                      # agents: call first (hardware, Docker, endpoints, presets)
gbt presets [--json]
gbt hardware [--json]
gbt env list [--json]                                     # non-secret GBENCH_* knobs
gbt env set GBENCH_SANDBOX none [--json]                  # opt-in, runs generated code unsandboxed
gbt env unset GBENCH_SANDBOX [--json]</code></pre>
</section>

<section data-filter-group="Endpoints">
  <h2>Endpoints, GGUF &amp; <code>hf-mem</code></h2>
  <pre><code>gbt endpoint add &lt;name&gt; --base-url &lt;url&gt; --model &lt;model_id&gt; [--api-key-env &lt;VAR&gt;] [--tokenizer &lt;hf_id&gt;] [--ctx 32768] [--active] [--json]
gbt endpoint list [--json]
gbt endpoint set &lt;name&gt; [--tokenizer &lt;hf_id&gt;] [--ctx 32768] [--api-key-env &lt;VAR&gt;] [--active] [--json]
gbt endpoint rm &lt;name&gt; [--json]
gbt import-gguf ~/models [--recursive] [--add] [--json] [-q]
gbt mem google/gemma-3-4b-it --ctx 8192 --kv-cache-dtype bfloat16 --gpu-memory 24GiB [--json]</code></pre>
</section>

<section data-filter-group="Running">
  <h2>Running <code>gbench</code> &amp; Jobs</h2>
  <pre><code># Ad-hoc against any OpenAI-compatible server (no saved endpoint needed)
gbt run --base-url &lt;url&gt; --model &lt;model_id&gt; [--api-key-env &lt;VAR&gt;] [--tokenizer &lt;hf_id&gt;] --preset smoke --dry-run --json

# Saved endpoint; default tier is evals
gbt run --endpoint &lt;ep&gt; --tier preflight --evals gsm8k ifeval --json      # check prerequisites, no inference
gbt run --endpoint &lt;ep&gt; --tier evals --evals gsm8k ifeval --eval-limit 20
gbt run --endpoint &lt;ep&gt; --preset smoke [--dry-run] [--events-jsonl]
gbt run --endpoint &lt;ep&gt; --preset core --background --on-complete "echo done" --json

# Sequential batch across multiple saved endpoints (stops local llama-server between models)
gbt run --endpoints ep1 ep2 --preset smoke [--tokenizer &lt;hf_id&gt;] [--dry-run] [--background] [--json]

# Background jobs &amp; lifecycle events
gbt jobs [--active] [--json]
gbt status &lt;job_id&gt; [--json]
gbt wait &lt;job_id&gt; [--timeout 1800] [--json]
gbt cancel &lt;job_id&gt; [--json]
gbt events [job_id] [--limit 30] [--event run_finished] [--json]

# Raw gbench pass-through
gbt run -- --help</code></pre>
</section>

<section data-filter-group="Analysis">
  <h2>Traces, Regression Gates &amp; Oversight</h2>
  <pre><code># Discover CLI Contract v1.0 JSON Schemas &amp; validate JobSpec plans
gbt schema [command] --json
gbt plan [--spec job.json] --base-url &lt;url&gt; --model &lt;id&gt; --evals gsm8k --eval-limit 5 --json

# Bounded, secret-redacted failing traces &amp; sample-level A/B diffs
gbt traces &lt;run_id&gt; --failed --benchmark bfcl --limit 10 --truncate 1200 --json
gbt compare &lt;run_a&gt; &lt;run_b&gt; --details --limit 20 --json

# Deterministic pass/fail gate (exit 0 pass · 1 regression · 2 not comparable)
gbt gate --baseline &lt;run_a&gt; --candidate &lt;run_b&gt; --max-regression 2.0 --require-comparable --json

# Human oversight: annotations, approval policy &amp; shared TUI screen snapshots
gbt annotate &lt;run_id&gt; --note "ctx=16k nvfp4" [--invalid --reason "wrong template"] --json
gbt policy show|init|set|disable --json
gbt approve &lt;job_id&gt; --json
gbt deny &lt;job_id&gt; --reason "too expensive" --json
gbt view home|endpoints|live|results|leaderboard|suites --text</code></pre>
</section>

<section data-filter-group="Results">
  <h2>Catalog, Results &amp; Web Dashboards</h2>
  <pre><code>gbt suites [--pillar Coding] [--golden] [--json]
gbt metrics [--pillar Math] [--json]
gbt runs [--all] [--json]
gbt merge ./results/shard-0 ./results/shard-1 -o ./results/merged [--dry-run] [--json]
gbt leaderboard [--pillar all] [--comparable] [--write] [--json]
gbt report [--title "gbench Report"] [--json]
gbt results-web [--no-traces] [--open]
gbt docs [--out ./docs-site] [--open]
gbt web [--port 8765]                     # official gbench web UI (needs the web extra)</code></pre>
</section>

<section data-filter-group="SQLite">
  <h2>SQLite DB &amp; Dataset Export</h2>
  <pre><code>gbt db sync [--reference-db /path/to/community.db] [--json]
gbt db query "SELECT base_model, quant, mean_pct FROM v_model_summary" [--json]
gbt db export-submission -o ./community-submission [--json]
gbt export [run_id ...] -o ./dataset --schema chatml --format parquet --filter passed [--json]</code></pre>
</section>

<section data-filter-group="Agents">
  <h2>Agent Integration</h2>
  <pre><code>gbt install-skill [--target agents|agy|claude|cursor|opencode|project|all] [--status]

# Optional: MCP server, only for clients without a terminal
gbt mcp
gbt install-mcp --target agy|claude|cursor|opencode|project|all [--command auto] [--status] [--uninstall]
gbt export-plugin -o ./gbt-plugins --target all --json</code></pre>
</section>
"""
    return _layout("cli.html", "CLI Reference (gbt)", "Complete command-line reference for gbt and gbench-tui.", body)


def _page_recipes() -> str:
    body = """
<h2>Real-World Recipes</h2>
<div class="grid-2">
  <div class="card">
    <h3>A. Compare Ollama MLX vs <code>llama.cpp</code> GGUF on Mac</h3>
    <ol>
      <li>Open <kbd>1</kbd> <strong>Endpoints</strong> and press <kbd>D</kbd>: Ollama models appear with <span class="pill pink">MLX</span> vs <span class="pill warn">GGUF</span> badges next to your imported GGUFs (<kbd>F</kbd>).</li>
      <li>Open <kbd>3</kbd> <strong>Batch run</strong>, select both models, and pick the <strong>Core ★</strong> or <strong>Smoke</strong> preset.</li>
      <li>Inspect results in <kbd>6</kbd> <strong>Leaderboard</strong> (<kbd>o</kbd>) or run the <em>MLX vs GGUF</em> SQL recipe via <code>gbt db query</code> / MCP.</li>
    </ol>
  </div>
  <div class="card">
    <h3>B. Check a Fine-Tune Against Its Base Model</h3>
    <ol>
      <li>Merge the fine-tune into the base weights and serve it under its own model id (e.g. <code>lfm3-1.7b-opencode</code>).</li>
      <li>Save both as endpoints and open <kbd>3</kbd> <strong>Batch run</strong> with the same preset.</li>
      <li>Press <kbd>d</kbd> in <strong>5 · Results</strong> to diff the two runs, or gate it with <code>gbt gate --baseline &lt;base_run&gt; --candidate &lt;tuned_run&gt;</code>.</li>
    </ol>
  </div>
  <div class="card">
    <h3>C. Pre-Check VRAM/RAM Before Downloading a Model</h3>
    <pre><code>uv run gbt mem google/gemma-3-27b-it --ctx 32768 --kv-cache-dtype fp8 --gpu-memory 48GiB</code></pre>
    <p>Inside the TUI (<kbd>1</kbd> → <kbd>M</kbd>), press <kbd>c</kbd>, <kbd>b</kbd>, <kbd>k</kbd>, or <kbd>g</kbd> to simulate context, batch, format-valid KV cache dtypes, and GPU capacities live.</p>
  </div>
  <div class="card">
    <h3>D. Connect AI Coding Agents (CLI + Skill)</h3>
    <pre><code>gbt install-skill --target all        # SKILL.md for every standard agent location
gbt endpoint set &lt;ep&gt; --tokenizer &lt;hf_repo&gt;
gbt install-mcp --target &lt;agent&gt;      # optional: only for clients without a terminal</code></pre>
    <p>Agents drive <code>gbt … --json</code> from their shell, guided by <code>SKILL.md</code>. Open <code>gbt</code> in a split pane to watch their runs live in <strong>4 · Live run</strong>. See <a href="agentic.html">Agents: CLI, Skill &amp; MCP →</a>.</p>
  </div>
</div>

<h2>System Architecture</h2>
<div class="card">
  <pre><code>gbench-tui (12-item Mission Control TUI + Agent-First CLI v1.0 &amp; Skill + optional {n_tools}-tool MCP Server)
 ├── Providers (/v1)  → llama.cpp GGUF · Ollama MLX/GGUF · Docker MR · LM Studio · vLLM
 ├── Direct gbench    → python -m gbench.cli · JobSpec · validate_job_spec() · discover_catalog() · ProgressTracker · merge_runs()
 ├── Memory &amp; Planning → hf-mem (zero-download) · Apple Silicon Metal GPU · gbt plan
 └── Outputs          → results_dir/ &amp; ~/.cache/gbench-tui/
      ├── &lt;run_id&gt;/           (verbatim gbench JSON scores &amp; sample_traces + isolated gbtui.json sidecar)
      ├── active_runs/*.json  (live heartbeats &amp; approval queue for Split-Pane Mission Control TUI)
      ├── gbench_results.db   → standard SQLite (`gbt db query`, MCP `query_results_db`, sqlite3, DuckDB)
      ├── leaderboard.html    (Podium, Radar, Scatter/Pareto, Heatmap table, CSV export)
      ├── results.html        (Timeline, score bars, searchable Trace Inspector, A/B diff)
      └── docs/               (10-page offline interactive documentation site + llms.txt)</code></pre>
</div>

<h2>Troubleshooting &amp; FAQ</h2>
<div class="card">
  <h3>Why does <code>gbench</code> say <code>--tokenizer</code> is required with Ollama / remote endpoints?</h3>
  <p><code>gbench</code> requires <code>--tokenizer &lt;hf_repo_or_local_path&gt;</code> whenever <code>--remote-endpoint</code> is used. Set it once via <code>gbt endpoint set &lt;name&gt; --tokenizer &lt;hf_repo&gt;</code> (or pass <code>--tokenizer</code> per run). Once configured, both <code>gbt run</code> and <code>gbt mem &lt;ollama-tag&gt;</code> resolve it automatically.</p>

  <h3>Why does <code>hf-mem</code> reject <code>fp16</code> on some models?</h3>
  <p><code>hf-mem</code> expects backend-specific KV cache dtypes: <code>auto, bfloat16, float16, fp8, fp8_e4m3, fp8_e5m2</code> for Safetensors/vLLM; <code>auto, F16, BF16, F32, Q8_0, Q4_0, …</code> for GGUF; and <code>auto</code> for ONNX. Pressing <kbd>k</kbd> inside the TUI <code>hf-mem</code> screen shows only valid options for the active format.</p>

  <h3>My Ollama or Docker Model Runner provider isn't showing models</h3>
  <p>Discovery only runs when you press <kbd>D</kbd> in <strong>1 · Endpoints</strong>. Check the <strong>Providers strip</strong> at the top: <code>○ off</code> means the daemon is stopped. Start Ollama or Docker Desktop, then press <kbd>D</kbd> again.</p>

  <h3>Can I run <code>lcb</code>, <code>cruxeval</code> or <code>bigcodebench</code> safely with Ollama / MLX / <code>llama.cpp</code>?</h3>
  <p>Inference always goes over <code>--remote-endpoint</code> on your host. For executing untrusted model-generated code safely on <strong>Linux, macOS, or Windows</strong>: <code>bigcodebench</code>, <code>multipl_e</code>, <code>aider_polyglot</code> and <code>swe_bench_*</code> use their own Docker sandboxes, while <code>cruxeval</code>, <code>lcb</code>, <code>nestful</code>, <code>acebench</code>, <code>codeforces</code> and <code>scicode</code> use Linux <code>prctl</code>/<code>bubblewrap</code>. Run your agent + <code>gbt</code> inside a <strong>Docker Sandbox (<code>sbx</code>)</strong> microVM, or build the minimal Linux image once (<code>gbt docker build</code>) and use <code>--runtime auto</code> / <code>--runtime docker</code> — inference remains native on your host via <code>host.docker.internal</code>.</p>

  <h3>How do I run <code>gbt</code> from any folder?</h3>
  <pre><code>curl -fsSL https://raw.githubusercontent.com/emi-dm/gbench-tui/main/install.sh | sh
# Or via uv tool directly:
uv tool install --force .</code></pre>
  <p>Then <code>gbt</code> and <code>gbench-tui</code> work everywhere.</p>
</div>
"""
    body = body.replace("{n_tools}", str(len(mcp_server.TOOLS)))
    return _layout("recipes.html", "Recipes, Architecture & FAQ", "End-to-end benchmarking recipes, architecture overview, and troubleshooting answers.", body)


def _page_contract() -> str:
    err_rows = "".join(
        f"<tr><td><code>{_esc(ec.value)}</code></td><td>{_esc(ec.name)}</td></tr>"
        for ec in C.ErrorCode
    )
    exit_rows = "".join(
        f"<tr><td><span class='pill accent'>{code}</span></td><td>{_esc(desc)}</td></tr>"
        for code, desc in sorted(C.EXIT_CODES.items())
    )
    body = f"""
<div class="callout ok">
  <strong>Architectural Guarantee:</strong> <code>gbench-tui</code> (<code>gbt</code>) is a faithful operational companion to Google DeepMind's <code>gbench</code> — never a fork or re-implementation.
  Every benchmark execution, prompt template, scoring formula, <code>scaffold_id</code>, <code>comparable</code> check, and sample trace originates <strong>100% verbatim from upstream <code>gbench</code></strong> (installed: <code>{_esc(getattr(gbench, '__version__', 'unknown'))}</code>).
</div>

<h2>Visual Contract Overview</h2>
<div class="card flush" style="padding:20px;overflow-x:auto">
  <svg viewBox="0 0 960 520" width="100%" style="max-width:960px;display:block;margin:0 auto" role="img" aria-label="gbench to gbench-tui visual architecture and fidelity contract diagram">
    <defs>
      <marker id="cArrViolet" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 Z" fill="#7c3aed"/></marker>
      <marker id="cArrCyan" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 Z" fill="#0284c7"/></marker>
      <marker id="cArrBlue" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 Z" fill="#2563eb"/></marker>
      <marker id="cArrGreen" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 Z" fill="#059669"/></marker>
      <marker id="cArrAmber" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 Z" fill="#d97706"/></marker>
    </defs>

    <!-- Band 1: Operators & Coding Agents (Violet) -->
    <rect x="20" y="12" width="860" height="84" rx="12" fill="rgba(124,58,237,0.10)" stroke="#7c3aed" stroke-width="1.6"/>
    <text x="36" y="31" fill="#7c3aed" font-size="11" font-weight="700" letter-spacing="0.4">1 · OPERATORS &amp; CODING AGENTS</text>
    <rect x="36" y="40" width="404" height="44" rx="8" fill="#6d28d9" stroke="#8b5cf6"/>
    <text x="238" y="59" text-anchor="middle" fill="#ffffff" font-size="11.5" font-weight="700">AI Coding Agents (CLI + SKILL.md · optional MCP · sbx)</text>
    <text x="238" y="75" text-anchor="middle" fill="#ede9fe" font-size="10">OpenCode · Claude Code · Antigravity · Gemini CLI · Codex · Cursor</text>
    <rect x="460" y="40" width="404" height="44" rx="8" fill="#7c3aed" stroke="#a78bfa"/>
    <text x="662" y="59" text-anchor="middle" fill="#ffffff" font-size="11.5" font-weight="700">Human Operator</text>
    <text x="662" y="75" text-anchor="middle" fill="#ede9fe" font-size="10">Split-Pane Mission Control TUI · Approval Gates · CLI</text>

    <!-- Gap 1 -> 2 connectors (zero overlap with band titles) -->
    <line x1="238" y1="96" x2="238" y2="132" stroke="#7c3aed" stroke-width="2" marker-end="url(#cArrViolet)"/>
    <rect x="148" y="104" width="180" height="19" rx="9" fill="#f5f3ff" stroke="#c4b5fd"/>
    <text x="238" y="117" text-anchor="middle" fill="#5b21b6" font-size="9.5" font-weight="600">CLI + SKILL.md / optional MCP</text>

    <line x1="662" y1="96" x2="662" y2="132" stroke="#7c3aed" stroke-width="2" marker-end="url(#cArrViolet)"/>
    <rect x="594" y="104" width="136" height="19" rx="9" fill="#f5f3ff" stroke="#c4b5fd"/>
    <text x="662" y="117" text-anchor="middle" fill="#5b21b6" font-size="9.5" font-weight="600">TUI · CLI · Approvals</text>

    <!-- Band 2: gbench-tui Layer (Cyan) -->
    <rect x="20" y="134" width="860" height="94" rx="12" fill="rgba(2,132,199,0.10)" stroke="#0284c7" stroke-width="1.6"/>
    <text x="36" y="153" fill="#0284c7" font-size="11" font-weight="700" letter-spacing="0.4">2 · gbench-tui (gbt) — AGENT CONTRACT v1.0, PLANNING &amp; RUNTIME LAYER</text>
    <rect x="36" y="164" width="264" height="52" rx="8" fill="#0369a1" stroke="#38bdf8"/>
    <text x="168" y="185" text-anchor="middle" fill="#ffffff" font-size="11.5" font-weight="700">CLI Contract v1.0 (--json)</text>
    <text x="168" y="203" text-anchor="middle" fill="#e0f2fe" font-size="10">21 ErrorCodes · gbt schema · --fields/--limit</text>
    <rect x="318" y="164" width="264" height="52" rx="8" fill="#0284c7" stroke="#38bdf8"/>
    <text x="450" y="185" text-anchor="middle" fill="#ffffff" font-size="11.5" font-weight="700">Planning &amp; Oversight</text>
    <text x="450" y="203" text-anchor="middle" fill="#e0f2fe" font-size="10">gbt plan · hf-mem fit · Policy · Idempotency</text>
    <rect x="600" y="164" width="264" height="52" rx="8" fill="#0e7490" stroke="#22d3ee"/>
    <text x="732" y="185" text-anchor="middle" fill="#ffffff" font-size="11.5" font-weight="700">Runtime Router (--runtime auto)</text>
    <text x="732" y="203" text-anchor="middle" fill="#cffafe" font-size="10">Host · Ephemeral Linux Docker · sbx · -e VAR</text>

    <!-- Gap 2 -> 3 connectors -->
    <line x1="168" y1="228" x2="168" y2="264" stroke="#0284c7" stroke-width="2" marker-end="url(#cArrCyan)"/>
    <rect x="104" y="236" width="128" height="19" rx="9" fill="#f0f9ff" stroke="#7dd3fc"/>
    <text x="168" y="249" text-anchor="middle" fill="#0369a1" font-size="9.5" font-weight="600">validated JobSpec</text>

    <line x1="450" y1="228" x2="450" y2="264" stroke="#0284c7" stroke-width="2" marker-end="url(#cArrCyan)"/>
    <rect x="382" y="236" width="136" height="19" rx="9" fill="#f0f9ff" stroke="#7dd3fc"/>
    <text x="450" y="249" text-anchor="middle" fill="#0369a1" font-size="9.5" font-weight="600">verbatim CLI exec</text>

    <line x1="732" y1="228" x2="732" y2="264" stroke="#0284c7" stroke-width="1.8" stroke-dasharray="4 3" marker-end="url(#cArrCyan)"/>
    <rect x="660" y="236" width="144" height="19" rx="9" fill="#f0f9ff" stroke="#7dd3fc"/>
    <text x="732" y="249" text-anchor="middle" fill="#0369a1" font-size="9.5" font-weight="600">progress &amp; redaction</text>

    <!-- Band 3: Google DeepMind gbench (Blue) -->
    <rect x="20" y="266" width="860" height="94" rx="12" fill="rgba(37,99,235,0.10)" stroke="#2563eb" stroke-width="2"/>
    <text x="36" y="285" fill="#1d4ed8" font-size="11" font-weight="700" letter-spacing="0.4">3 · GOOGLE DEEPMIND gbench — SOURCE OF TRUTH (100% VERBATIM)</text>
    <rect x="36" y="296" width="264" height="52" rx="8" fill="#1d4ed8" stroke="#60a5fa"/>
    <text x="168" y="317" text-anchor="middle" fill="#ffffff" font-size="11.5" font-weight="700">Direct Python APIs</text>
    <text x="168" y="335" text-anchor="middle" fill="#dbeafe" font-size="10">JobSpec · validate_job_spec · discover_catalog</text>
    <rect x="318" y="296" width="264" height="52" rx="8" fill="#1e40af" stroke="#60a5fa"/>
    <text x="450" y="317" text-anchor="middle" fill="#ffffff" font-size="11.5" font-weight="700">python -m gbench.cli</text>
    <text x="450" y="335" text-anchor="middle" fill="#dbeafe" font-size="10">Official Prompts · Suites · bwrap/Docker · Scoring</text>
    <rect x="600" y="296" width="264" height="52" rx="8" fill="#1d4ed8" stroke="#60a5fa"/>
    <text x="732" y="317" text-anchor="middle" fill="#ffffff" font-size="11.5" font-weight="700">Verbatim Primitives</text>
    <text x="732" y="335" text-anchor="middle" fill="#dbeafe" font-size="10">ProgressTracker · compare_runs · redact_secrets</text>

    <!-- Gap 3 -> 4 connector (verbatim JSON only into Read-Only artifacts) -->
    <line x1="186" y1="360" x2="186" y2="396" stroke="#2563eb" stroke-width="2.2" marker-end="url(#cArrBlue)"/>
    <rect x="114" y="368" width="144" height="19" rx="9" fill="#eff6ff" stroke="#93c5fd"/>
    <text x="186" y="381" text-anchor="middle" fill="#1d4ed8" font-size="9.5" font-weight="600">writes verbatim JSON</text>

    <!-- Dedicated right-gutter dashed amber connector: Band 2 (gbt) -> Band 4 (gbtui.json sidecar), zero box crossings -->
    <path d="M880,190 L920,190 L920,459 L882,459" fill="none" stroke="#d97706" stroke-width="2" stroke-dasharray="5 3" marker-end="url(#cArrAmber)"/>
    <text x="936" y="324" text-anchor="middle" fill="#b45309" font-size="10" font-weight="700" transform="rotate(90 936 324)">isolated sidecar only (gbtui.json)</text>

    <!-- Band 4: Strict Artifact Boundary (Emerald Read-Only -> Pink Derived Views <- Amber Sidecar) -->
    <rect x="20" y="398" width="860" height="108" rx="12" fill="rgba(5,150,105,0.09)" stroke="#059669" stroke-width="1.6" stroke-dasharray="6 3"/>
    <text x="36" y="417" fill="#047857" font-size="11" font-weight="700" letter-spacing="0.4">4 · STRICT ARTIFACT &amp; FIDELITY BOUNDARY (ZERO SCORE MUTATION)</text>

    <!-- Card 4A: Read-Only gbench Artifacts -->
    <rect x="36" y="428" width="300" height="62" rx="8" fill="#047857" stroke="#34d399" stroke-width="1.8"/>
    <text x="186" y="447" text-anchor="middle" fill="#ffffff" font-size="11.5" font-weight="700">gbench Artifacts (READ-ONLY in gbt)</text>
    <text x="186" y="463" text-anchor="middle" fill="#d1fae5" font-size="10">summary.json · eval_*.json · golden_*.json · perf_*.json</text>
    <text x="186" y="478" text-anchor="middle" fill="#a7f3d0" font-size="9.5">verbatim scores · traces · scaffold_id · comparable</text>

    <!-- Clean horizontal arrow 4A -> 4B (read-only) -->
    <line x1="336" y1="459" x2="362" y2="459" stroke="#059669" stroke-width="2" marker-end="url(#cArrGreen)"/>

    <!-- Card 4B: Derived Views & Exports -->
    <rect x="364" y="428" width="234" height="62" rx="8" fill="#be185d" stroke="#f472b6" stroke-width="1.6"/>
    <text x="481" y="447" text-anchor="middle" fill="#ffffff" font-size="11.5" font-weight="700">Derived Views &amp; Exports</text>
    <text x="481" y="463" text-anchor="middle" fill="#fce7f3" font-size="10">gbench_results.db (SQLite)</text>
    <text x="481" y="478" text-anchor="middle" fill="#fbcfe8" font-size="9.5">leaderboard.html · results.html · Parquet</text>

    <!-- Clean horizontal arrow 4C -> 4B (notes & valid filter) -->
    <line x1="626" y1="459" x2="600" y2="459" stroke="#d97706" stroke-width="2" marker-end="url(#cArrAmber)"/>

    <!-- Card 4C: Isolated gbtui.json Sidecar -->
    <rect x="626" y="428" width="238" height="62" rx="8" fill="#b45309" stroke="#fbbf24" stroke-width="1.6"/>
    <text x="745" y="447" text-anchor="middle" fill="#ffffff" font-size="11.5" font-weight="700">gbtui.json (Isolated Sidecar)</text>
    <text x="745" y="463" text-anchor="middle" fill="#fef3c7" font-size="10">endpoint meta · hf-mem GiB</text>
    <text x="745" y="478" text-anchor="middle" fill="#fde68a" font-size="9.5">human notes · valid: false oversight</text>
  </svg>
</div>

<h2>1. Division of Responsibilities</h2>
<div class="grid-2">
  <div class="card">
    <h3>What <code>gbench</code> Owns (Source of Truth)</h3>
    <ul>
      <li><strong>Execution &amp; Scoring:</strong> Running benchmarks (<code>python -m gbench.cli</code>), prompt construction, sandboxes (Docker / bubblewrap), scoring logic, and exit codes.</li>
      <li><strong>Catalog &amp; Schemas:</strong> Authoritative <code>SUITES</code>, Golden Set, <code>JobSpec</code> schema, CLI argument building, and <code>--dry-run</code> validation.</li>
      <li><strong>Comparability &amp; Merging:</strong> <code>scaffold_id</code>, exact comparability checks (<code>GcsSyncManager.compare_runs</code>), and shard merging (<code>gbench.merge.merge_runs</code>).</li>
      <li><strong>Redaction &amp; Progress:</strong> Secret redaction (<code>redact_secrets</code>, <code>redact_log_line</code>) and structured progress parsing (<code>ProgressTracker</code>).</li>
    </ul>
  </div>
  <div class="card">
    <h3>What <code>gbench-tui</code> (<code>gbt</code>) Owns (UX &amp; Operations)</h3>
    <ul>
      <li><strong>Mission Control TUI &amp; Web Dashboards:</strong> Interactive terminal workspace, live log streaming, <code>results.html</code>, <code>leaderboard.html</code>, and offline docs.</li>
      <li><strong>Versioned Agent CLI (v1.0):</strong> Compact JSON envelope, closed error enums, Draft 2020-12 <code>gbt schema</code>, token-economy flags (<code>--fields</code>, <code>--limit</code>/<code>--cursor</code>).</li>
      <li><strong>Planning &amp; Memory Fit:</strong> Zero-download <code>hf-mem</code> estimation, Apple Silicon Metal GPU detection, and <code>gbt plan</code> (<code>JobSpec</code> + policy + memory).</li>
      <li><strong>Human Oversight &amp; Analytics:</strong> Approval gates (<code>gbt policy</code>/<code>approve</code>), run validity annotations (<code>gbtui.json</code> sidecar), SQLite <code>gbench_results.db</code>, and Parquet/JSONL export.</li>
    </ul>
  </div>
</div>

<h2>2. Direct Upstream <code>gbench</code> Python API Contract</h2>
<p>Rather than scraping unstable CLI text or duplicating suite lists, <code>gbt</code> imports and calls upstream <code>gbench</code> Python primitives directly. Every PR is verified in CI against <code>google-deepmind/gbench@main</code>.</p>
<div class="table-wrap">
  <table>
    <thead><tr><th>Upstream <code>gbench</code> Symbol</th><th>Consumed By</th><th>Contract Role</th></tr></thead>
    <tbody>
      <tr><td><code>gbench.web.schemas.JobSpec</code></td><td><code>planner.py</code>, <code>runner.py</code></td><td>Canonical job payload accepted by <code>gbt plan --spec</code> and <code>gbt run --spec</code></td></tr>
      <tr><td><code>gbench.web.cli_contract.validate_job_spec</code></td><td><code>planner.py</code></td><td>Validates job specifications identically to <code>gbench web</code> before launch</td></tr>
      <tr><td><code>gbench.web.cli_contract.build_argv</code></td><td><code>planner.py</code>, <code>runner.py</code></td><td>Translates a validated <code>JobSpec</code> into exact <code>python -m gbench.cli</code> flags</td></tr>
      <tr><td><code>gbench.web.cli_contract.run_dry_run</code></td><td><code>planner.py</code></td><td>Runs <code>gbench --dry-run</code> for pre-flight suite &amp; request validation</td></tr>
      <tr><td><code>gbench.web.cli_contract.planned_per_task_network_suites</code></td><td><code>planner.py</code></td><td>Detects suites requiring per-task network access during planning</td></tr>
      <tr><td><code>gbench.web.cli_contract.discover_catalog</code></td><td><code>catalog.py</code></td><td>Live discovery of official suites, pillars, requirements, and Golden Set tasks</td></tr>
      <tr><td><code>gbench.web.cli_contract.build_subprocess_env</code></td><td><code>runner.py</code></td><td>Constructs clean subprocess environments with safe <code>GBENCH_*</code> knobs</td></tr>
      <tr><td><code>gbench.web.cli_contract.hardware_snapshot</code></td><td><code>context.py</code>, <code>mcp_server.py</code></td><td>Standardized host CPU/RAM/GPU hardware telemetry</td></tr>
      <tr><td><code>gbench.runners.eval_suites.SUITES</code> / <code>SANDBOXED_SUITES</code></td><td><code>catalog.py</code>, <code>metrics.py</code>, <code>planner.py</code></td><td>Exact per-benchmark scoring metrics, docstrings, and sandbox classifications</td></tr>
      <tr><td><code>gbench.web.progress.ProgressTracker</code></td><td><code>runner.py</code></td><td>Parses live <code>(done, total)</code> and active suite progress from <code>gbench</code> output</td></tr>
      <tr><td><code>gbench.web.gcs_sync.GcsSyncManager.compare_runs</code></td><td><code>results.py</code>, <code>compare.py</code></td><td>Authoritative comparability verdict (<code>comparable</code>, reasons, <code>scaffold_id</code>)</td></tr>
      <tr><td><code>gbench.merge.merge_runs</code></td><td><code>runner.py</code></td><td>Deterministic sharded run merging without score recomputation</td></tr>
      <tr><td><code>gbench.core.config.normalize_endpoint</code></td><td><code>runner.py</code>, <code>servers.py</code></td><td>Canonical OpenAI-compatible <code>/v1</code> URL normalization</td></tr>
      <tr><td><code>gbench.utils.endpoint.{{list_served_models, verify_endpoint_functional}}</code></td><td><code>servers.py</code></td><td>Live endpoint verification and served model discovery</td></tr>
      <tr><td><code>gbench.utils.redaction.redact_secrets</code> &amp; <code>gbench.web.security.redact_log_line</code></td><td><code>runner.py</code>, <code>results.py</code>, <code>jobs.py</code>, <code>db.py</code></td><td>Zero-leak redaction across logs, traces, DB exports, and JSON payloads</td></tr>
    </tbody>
  </table>
</div>

<h2>3. Artifact &amp; Fidelity Boundary (Zero Score Mutation)</h2>
<div class="card">
  <pre><code>&lt;results_dir&gt;/&lt;run_id&gt;/
 ├── summary.json          ← Owned by gbench (READ-ONLY in gbt; never modified)
 ├── eval_*.json           ← Owned by gbench (verbatim scores, n, metric, sample_traces)
 ├── golden_*.json         ← Owned by gbench (verbatim Golden Set scores &amp; traces)
 ├── perf_*.json           ← Owned by gbench (verbatim tok/s, TTFT, latency percentiles)
 └── gbtui.json            ← Owned by gbt (strictly isolated sidecar: endpoint metadata,
                             hf-mem estimate, human notes, valid/invalid oversight flag)</code></pre>
  <ul>
    <li><strong>Never fabricate, rescale, or mutate scores:</strong> Every percentage, sample count (<code>n</code>), status, and trace shown in TUI, CLI, SQLite, <code>results.html</code>, and <code>leaderboard.html</code> is read directly from <code>gbench</code>'s files.</li>
    <li><strong>Provenance citations:</strong> All analytical JSON outputs carry a <code>provenance</code> block (<code>run_id</code>, <code>gbench_version</code>, <code>scaffold_id</code>, <code>comparable</code>) so coding agents ground every claim in an auditable artifact.</li>
    <li><strong>Human oversight without mutating artifacts:</strong> Marking a run <code>--invalid</code> writes only to <code>gbtui.json</code>; the underlying <code>gbench</code> files stay untouched, while <code>leaderboard</code>, <code>db</code>, and agent <code>runs --json</code> respect <code>valid: false</code>.</li>
  </ul>
</div>

<h2>4. Agent CLI Contract v1.0 (<code>--json</code>)</h2>
<p>Every <code>gbt … --json</code> command emits a versioned envelope (compact single-line JSON on pipes/agents; pretty JSON only in an interactive TTY). Even <code>argparse</code> errors return a valid JSON error envelope with <code>code: "invalid_args"</code>.</p>
<div class="grid-2">
  <div class="card">
    <h3>Success Envelope</h3>
    <pre><code>{{"schema_version":"1.0","ok":true,"data":{{...}}}}</code></pre>
    <h3>Error Envelope</h3>
    <pre><code>{{"schema_version":"1.0","ok":false,"error":{{"code":"invalid_args","message":"...","hint":"..."}}}}</code></pre>
    <h3>Schema Introspection</h3>
    <pre><code>gbt schema --json            # full command catalog
gbt schema plan --json       # Draft 2020-12 input/output schema
gbt plan --spec job.json --json</code></pre>
  </div>
  <div class="card">
    <h3>Documented Exit Codes</h3>
    <div class="table-wrap" style="margin:0">
      <table>
        <thead><tr><th>Code</th><th>Meaning</th></tr></thead>
        <tbody>{exit_rows}</tbody>
      </table>
    </div>
  </div>
</div>

<h3>Closed <code>ErrorCode</code> Enum</h3>
<div class="table-wrap">
  <table>
    <thead><tr><th>Wire Value (<code>error.code</code>)</th><th>Enum Member</th></tr></thead>
    <tbody>{err_rows}</tbody>
  </table>
</div>
"""
    return _layout("contract.html", "gbench ↔ gbt Contract", "Exact Python API boundary, verbatim artifact guarantees, JobSpec planning, and CLI Contract v1.0.", body)


def _page_agentic() -> str:
    cat_map = {
        "get_environment": "Context & Config",
        "configure_env": "Context & Config",
        "configure_endpoint": "Context & Config",
        "estimate_memory": "Context & Config",
        "list_suites": "Context & Config",
        "plan_job": "Execution & Jobs",
        "preflight_run": "Execution & Jobs",
        "start_run": "Execution & Jobs",
        "view_screen": "Oversight & Views",
        "get_job_status": "Execution & Jobs",
        "cancel_job": "Execution & Jobs",
        "inspect_traces": "Traces & Gates",
        "compare_runs": "Traces & Gates",
        "check_gate": "Traces & Gates",
        "query_results_db": "SQLite & DB",
        "manage_docker": "Context & Config",
    }
    cli_map = {
        "get_environment": "gbt context --json",
        "configure_env": "gbt env set GBENCH_SANDBOX none --json",
        "configure_endpoint": "gbt endpoint add my-ep --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --active --json",
        "estimate_memory": "gbt mem <endpoint_or_hf_id> --ctx 32768 --json",
        "list_suites": "gbt suites --pillar Coding --json",
        "plan_job": "gbt plan --spec job.json --json",
        "preflight_run": "gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --tier preflight --evals scicode --json",
        "start_run": "gbt run --base-url http://127.0.0.1:11434/v1 --model lfm3:1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --preset smoke --eval-limit 5 --background --json",
        "view_screen": "gbt view home --text",
        "get_job_status": "gbt status <job_id> --json",
        "cancel_job": "gbt cancel <job_id> --json",
        "inspect_traces": "gbt traces <run_id> --failed --limit 10 --truncate 1200 --json",
        "compare_runs": "gbt compare <run_a> <run_b> --details --limit 15 --json",
        "check_gate": "gbt gate --baseline <run_a> --candidate <run_b> --max-regression 2.0 --require-comparable --json",
        "query_results_db": 'gbt db query "SELECT base_model, quant, mean_pct FROM v_model_summary" --json',
        "manage_docker": "gbt docker status --json  # or: gbt docker build / gbt docker check",
    }
    tools_payload = [
        {
            "name": t["name"],
            "category": cat_map.get(t["name"], "Other"),
            "description": t["description"],
            "schema": t.get("inputSchema") or {},
            "cli": cli_map.get(t["name"], f"gbt {t['name']}"),
        }
        for t in mcp_server.TOOLS
    ]
    workflows_payload = [
        {"id": wf_id, "title": wf["title"], "description": wf["description"], "body": wf["body"]}
        for wf_id, wf in agent_skill.WORKFLOWS.items()
    ]
    agent_setups = [
        {
            "id": "agy",
            "label": "Antigravity (agy)",
            "skill_cmd": "gbt install-skill --target agy",
            "mcp_cmd": "gbt install-mcp --target agy",
            "config_path": "~/.gemini/config/mcp_config.json",
            "snippet": json.dumps({"mcpServers": {"gbench-tui": {"command": "/path/to/.venv/bin/gbt", "args": ["mcp"]}}}, indent=2),
            "note": "MCP: `--command auto` pins your active virtualenv `gbt` binary so Antigravity always finds `gbench`.",
        },
        {
            "id": "claude",
            "label": "Claude Code",
            "skill_cmd": "gbt install-skill --target claude",
            "mcp_cmd": "gbt install-mcp --target claude",
            "config_path": "~/.claude.json (or ./.mcp.json)",
            "snippet": json.dumps({"mcpServers": {"gbench-tui": {"command": "/path/to/.venv/bin/gbt", "args": ["mcp"]}}}, indent=2),
            "note": "Plugin bundle (Skill + playbooks as slash commands): `gbt export-plugin -o ./gbt-plugins --target claude`.",
        },
        {
            "id": "opencode",
            "label": "OpenCode",
            "skill_cmd": "gbt install-skill --target opencode",
            "mcp_cmd": "gbt install-mcp --target opencode",
            "config_path": "~/.config/opencode/opencode.jsonc (or opencode.json)",
            "snippet": json.dumps({"mcp": {"gbench-tui": {"type": "local", "command": ["/path/to/.venv/bin/gbt", "mcp"], "enabled": True}}}, indent=2),
            "note": "MCP: writes OpenCode's native `mcp.<name>.type = local` schema.",
        },
        {
            "id": "cursor",
            "label": "Cursor",
            "skill_cmd": "gbt install-skill --target cursor",
            "mcp_cmd": "gbt install-mcp --target cursor",
            "config_path": "~/.cursor/mcp.json",
            "snippet": json.dumps({"mcpServers": {"gbench-tui": {"command": "/path/to/.venv/bin/gbt", "args": ["mcp"]}}}, indent=2),
            "note": "MCP: merges into `~/.cursor/mcp.json` without touching other configured servers.",
        },
        {
            "id": "gemini",
            "label": "Gemini CLI",
            "skill_cmd": "gbt export-plugin -o ./gbt-plugins --target gemini",
            "mcp_cmd": "gbt install-mcp --target agy",
            "config_path": "GEMINI.md (@AGENTS.md) + gemini-extension.json",
            "snippet": json.dumps({"name": "gbench-tui", "contextFileName": "GEMINI.md", "mcpServers": {"gbench-tui": {"command": "/path/to/.venv/bin/gbt", "args": ["mcp"]}}}, indent=2),
            "note": "Repo root ships `GEMINI.md` referencing universal `AGENTS.md`; `export-plugin --target gemini` bundles `gemini-extension.json` and slash commands.",
        },
        {
            "id": "claude-desktop",
            "label": "Claude Desktop (No Shell)",
            "skill_cmd": "# No terminal — use optional MCP server below",
            "mcp_cmd": 'gbt install-mcp --file "$HOME/Library/Application Support/Claude/claude_desktop_config.json" --command auto',
            "config_path": "~/Library/Application Support/Claude/claude_desktop_config.json",
            "snippet": json.dumps({"mcpServers": {"gbench-tui": {"command": "/path/to/.venv/bin/gbt", "args": ["mcp"]}}}, indent=2),
            "note": "Primary use case for optional `gbt mcp`: gives terminal-less desktop clients typed access to gbench, hf-mem, traces, gates & SQLite.",
        },
        {
            "id": "project",
            "label": "Project (.mcp.json)",
            "skill_cmd": "gbt install-skill --target project",
            "mcp_cmd": "gbt install-mcp --target project",
            "config_path": "./.mcp.json + ./.agents/skills/gbench-tui/SKILL.md",
            "snippet": json.dumps({"mcpServers": {"gbench-tui": {"command": "/path/to/.venv/bin/gbt", "args": ["mcp"]}}}, indent=2),
            "note": "Workspace-scoped: picked up by Antigravity, Claude Code, Cursor and Codex when opened in this project.",
        },
    ]
    ag_data_json = json.dumps(
        {"tools": tools_payload, "workflows": workflows_payload, "setups": agent_setups},
        ensure_ascii=False,
    ).replace("</", "<\\/")

    res_rows = "".join(
        f"<tr><td><code>{_esc(r['uri'])}</code></td><td>{_esc(r['name'])}</td><td>{_esc(r['description'])}</td></tr>"
        for r in mcp_server.RESOURCES
    )

    body = f"""
<div class="callout ok">
  <strong>Default: CLI + Agent Skill.</strong> <code>gbt setup</code> installs <code>SKILL.md</code>, and the agent runs <code>gbt … --json</code> from its shell. No MCP registration is needed.
</div>

<div class="grid-2">
  <div class="card">
    <h3>Why CLI + Skill is the default</h3>
    <ul>
      <li><strong>Zero context overhead</strong>: no tool schemas are injected into chats that have nothing to do with benchmarking.</li>
      <li><strong>No idle processes</strong>: nothing like a <code>gbt mcp</code> server stays running between sessions.</li>
      <li><strong>Fewer breakages</strong>: it doesn't depend on each agent's MCP config format (e.g. <code>opencode.json</code> vs <code>opencode.jsonc</code>).</li>
    </ul>
  </div>
  <div class="card">
    <h3>When to add MCP (Opt-in)</h3>
    <p>Use the optional <code>gbt mcp</code> server ({len(mcp_server.TOOLS)} typed tools, {len(mcp_server.RESOURCES)} resources, {len(agent_skill.WORKFLOWS)} prompts over stdio JSON-RPC) for <strong>terminal-less clients</strong> (e.g. <strong>Claude Desktop</strong> or GUI apps without shell access) or strict tool-allowlist environments.</p>
    <pre><code>gbt setup --with-mcp            # or
gbt install-mcp --target &lt;agent&gt;
# Claude Desktop (macOS):
gbt install-mcp --file "$HOME/Library/Application Support/Claude/claude_desktop_config.json"</code></pre>
  </div>
</div>

<h2>Real-World Use Cases: CLI + Skill vs. MCP</h2>
<div class="grid-2">
  <div class="card">
    <h3>Use <strong>CLI + Skill</strong> (<span class="pill ok">Default</span>) when…</h3>
    <ul>
      <li><strong>Autonomous local dev &amp; tuning loop</strong> (<em>OpenCode, Antigravity, Claude Code, Gemini CLI, Codex, Cursor</em>): tweak a chat template, quantization, or runtime flag → <code>gbt plan</code> → <code>gbt run --background</code> → <code>gbt gate</code> → <code>gbt traces --failed</code> in one shell session, with zero schema tokens spent during regular coding.</li>
      <li><strong>CI/CD gates &amp; reproducible scripting</strong> (<em>GitHub Actions, pre-merge checks, nightly jobs</em>): pipe <code>gbt run --spec job.json --idempotency-key "$GITHUB_SHA"</code> and enforce pass/fail regressions via <code>gbt gate --require-comparable</code> exit codes (<code>0</code>/<code>1</code>/<code>2</code>) without running an MCP server.</li>
      <li><strong>Local models with tight context budgets</strong> (e.g. Ollama Qwen/Gemma/LFM): avoid injecting 17 JSON tool schemas into every turn, and keep CLI outputs concise and non-verbose using compact JSON, <code>--fields</code>, <code>--limit</code>/<code>--cursor</code>, and <code>gbt view --text</code>.</li>
      <li><strong>Human-in-the-loop Split-Pane Mission Control</strong>: the coding agent runs <code>gbt</code> commands in the left pane while you monitor live progress, approve queued jobs, and inspect results in the <code>gbt</code> TUI on the right.</li>
    </ul>
  </div>
  <div class="card">
    <h3>Use <strong>MCP (<code>gbt mcp</code>)</strong> (<span class="pill accent">Opt-in</span>) when…</h3>
    <ul>
      <li><strong>Terminal-less desktop &amp; GUI clients</strong> (<em>Claude Desktop, chat apps with MCP</em>): ask in natural language to check VRAM fit (<code>estimate_memory</code>), browse <code>gbt://leaderboard</code>, query <code>gbench_results.db</code> (<code>query_results_db</code>), or launch a smoke run without opening a terminal.</li>
      <li><strong>Locked-down / policy-governed environments</strong>: organizations that forbid arbitrary bash execution can allowlist individual typed MCP tools (for example read-only analytics: <code>get_environment</code>, <code>estimate_memory</code>, <code>inspect_traces</code>, <code>query_results_db</code>).</li>
      <li><strong>Multi-agent MCP orchestrators</strong>: pipelines that discover tools dynamically via <code>tools/list</code>, subscribe to structured JSON resources (<code>gbt://context</code>, <code>gbt://hardware</code>, <code>gbt://runs/latest</code>), or invoke built-in prompt templates (<code>gbench-smoke</code>, <code>gbench-gate</code>) without generating shell strings.</li>
    </ul>
  </div>
</div>
<div class="callout">
  <strong>Rule of thumb:</strong> If your agent already has a terminal (<code>bash</code>/<code>shell</code>), start with <strong>CLI + Skill</strong> (<code>gbt setup</code>). Add <strong>MCP</strong> (<code>gbt setup --with-mcp</code> or <code>gbt install-mcp</code>) only for clients without a terminal or environments that require typed per-tool allowlists.
</div>

<h2>Architecture &amp; Split-Pane Mission Control</h2>
<div class="card diagram">
  <svg viewBox="0 0 920 270" role="img" aria-label="gbench-tui agent architecture diagram">
    <defs>
      <marker id="arrAccent" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent)"/>
      </marker>
      <marker id="arrPink" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--pink)"/>
      </marker>
      <marker id="arrGreen" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--green)"/>
      </marker>
    </defs>
    <!-- Column 1: AI Coding Agents -->
    <rect x="14" y="20" width="190" height="230" rx="12" fill="var(--bg-subtle)" stroke="var(--accent)" stroke-width="1.5"/>
    <text x="109" y="45" text-anchor="middle" fill="var(--accent)" font-size="13" font-weight="700">AI Coding Agents</text>
    <rect x="28" y="62" width="162" height="36" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="109" y="85" text-anchor="middle" fill="var(--text)" font-size="12" font-weight="600">Antigravity (agy)</text>
    <rect x="28" y="108" width="162" height="36" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="109" y="131" text-anchor="middle" fill="var(--text)" font-size="12" font-weight="600">Claude Code</text>
    <rect x="28" y="154" width="162" height="36" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="109" y="177" text-anchor="middle" fill="var(--text)" font-size="12" font-weight="600">OpenCode · Cursor</text>
    <rect x="28" y="200" width="162" height="36" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="109" y="223" text-anchor="middle" fill="var(--text)" font-size="12" font-weight="600">Codex · Pi · Hermes</text>

    <!-- Column 2: Protocol Layer -->
    <rect x="252" y="20" width="215" height="230" rx="12" fill="var(--bg-subtle)" stroke="var(--violet)" stroke-width="1.5"/>
    <text x="359" y="45" text-anchor="middle" fill="var(--violet)" font-size="13" font-weight="700">Agentic Interface</text>
    <rect x="266" y="62" width="187" height="50" rx="8" fill="var(--bg-card)" stroke="var(--violet)"/>
    <text x="359" y="83" text-anchor="middle" fill="var(--text)" font-size="12" font-weight="600">Agent-First CLI (default)</text>
    <text x="359" y="100" text-anchor="middle" fill="var(--muted)" font-size="10.5">--json · events-jsonl · gate · traces</text>
    <rect x="266" y="124" width="187" height="50" rx="8" fill="var(--bg-card)" stroke="var(--violet)"/>
    <text x="359" y="145" text-anchor="middle" fill="var(--text)" font-size="12" font-weight="600">SKILL.md &amp; AGENTS.md</text>
    <text x="359" y="162" text-anchor="middle" fill="var(--muted)" font-size="10.5">Antigravity · Claude · Gemini CLI</text>
    <rect x="266" y="186" width="187" height="50" rx="8" fill="var(--bg-card)" stroke="var(--border-strong)" stroke-dasharray="4 3"/>
    <text x="359" y="207" text-anchor="middle" fill="var(--text-soft)" font-size="12" font-weight="600">gbt mcp (optional)</text>
    <text x="359" y="224" text-anchor="middle" fill="var(--muted)" font-size="10.5">{len(mcp_server.TOOLS)} Tools · {len(mcp_server.RESOURCES)} Resources · {len(agent_skill.WORKFLOWS)} Prompts</text>

    <!-- Column 3: gbench-tui Core -->
    <rect x="515" y="20" width="185" height="230" rx="12" fill="var(--bg-subtle)" stroke="var(--green)" stroke-width="1.5"/>
    <text x="607" y="45" text-anchor="middle" fill="var(--green)" font-size="13" font-weight="700">gbench-tui Core</text>
    <rect x="529" y="62" width="157" height="36" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="607" y="85" text-anchor="middle" fill="var(--text)" font-size="11.5" font-weight="600">Verbatim gbench Runner</text>
    <rect x="529" y="108" width="157" height="36" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="607" y="131" text-anchor="middle" fill="var(--text)" font-size="11.5" font-weight="600">Jobs &amp; active_runs/</text>
    <rect x="529" y="154" width="157" height="36" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="607" y="177" text-anchor="middle" fill="var(--text)" font-size="11.5" font-weight="600">Traces · Compare · Gate</text>
    <rect x="529" y="200" width="157" height="36" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="607" y="223" text-anchor="middle" fill="var(--text)" font-size="11.5" font-weight="600">plan · hf-mem · DB</text>

    <!-- Column 4: Mission Control TUI -->
    <rect x="744" y="20" width="162" height="230" rx="12" fill="var(--bg-subtle)" stroke="var(--pink)" stroke-width="1.5"/>
    <text x="825" y="45" text-anchor="middle" fill="var(--pink)" font-size="13" font-weight="700">Mission Control</text>
    <rect x="758" y="66" width="134" height="44" rx="8" fill="var(--bg-card)" stroke="var(--pink)" stroke-dasharray="4 3"/>
    <text x="825" y="85" text-anchor="middle" fill="var(--pink)" font-size="11.5" font-weight="700">⚡ CLI / MCP RUN</text>
    <text x="825" y="101" text-anchor="middle" fill="var(--muted)" font-size="10">[4] Live run auto-attach</text>
    <rect x="758" y="124" width="134" height="44" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="825" y="143" text-anchor="middle" fill="var(--text)" font-size="11.5" font-weight="600">[5] Results</text>
    <text x="825" y="159" text-anchor="middle" fill="var(--muted)" font-size="10">live mtime reload</text>
    <rect x="758" y="182" width="134" height="44" rx="8" fill="var(--bg-card)" stroke="var(--border)"/>
    <text x="825" y="201" text-anchor="middle" fill="var(--text)" font-size="11.5" font-weight="600">[6] Leaderboard</text>
    <text x="825" y="217" text-anchor="middle" fill="var(--muted)" font-size="10">live podium update</text>

    <!-- Arrows -->
    <line x1="204" y1="88" x2="250" y2="88" stroke="var(--accent)" stroke-width="2" marker-end="url(#arrAccent)"/>
    <line x1="204" y1="148" x2="250" y2="148" stroke="var(--accent)" stroke-width="2" marker-end="url(#arrAccent)"/>
    <line x1="467" y1="90" x2="513" y2="90" stroke="var(--green)" stroke-width="2" marker-end="url(#arrGreen)"/>
    <line x1="467" y1="150" x2="513" y2="150" stroke="var(--green)" stroke-width="2" marker-end="url(#arrGreen)"/>
    <line x1="700" y1="126" x2="742" y2="90" stroke="var(--pink)" stroke-width="2" stroke-dasharray="5 3" marker-end="url(#arrPink)"/>
    <line x1="700" y1="172" x2="742" y2="172" stroke="var(--pink)" stroke-width="2" stroke-dasharray="5 3" marker-end="url(#arrPink)"/>
  </svg>
</div>

<h2 id="mission-control">What is Mission Control?</h2>
<p><strong>Mission Control</strong> is how you watch, from the <code>gbt</code> TUI, the benchmarks that a coding agent launches. The agent works in one terminal pane and runs <code>gbt run …</code> (or calls the optional MCP server); you keep <code>gbt</code> open in the pane next to it and see each run live, as if you had started it yourself. You don't have to do anything to connect them: every <code>gbt</code> process on the machine shares the same local state.</p>

<div class="grid-3">
  <div class="step-card">
    <div class="step-tag">1 · Agent runs</div>
    <h3>Heartbeats</h3>
    <p>While a CLI or MCP run is active, its process keeps <code>~/.cache/gbench-tui/active_runs/&lt;run_id&gt;.json</code> up to date (on every log line, at most ~3 times per second, and on every phase change): phase, progress, current suite, endpoint, PID, origin (<code>cli</code>/<code>mcp</code>) and the last 120 log lines, with secrets redacted.</p>
  </div>
  <div class="step-card s2">
    <div class="step-tag">2 · TUI attaches</div>
    <h3>Live view</h3>
    <p>If the TUI isn't running a benchmark of its own, <kbd>4</kbd> <strong>Live run</strong> attaches to the most recent external run and shows progress, phase and the log tail. Home shows a <code>⚡ CLI RUN</code> / <code>⚡ MCP RUN</code> badge.</p>
  </div>
  <div class="step-card s4">
    <div class="step-tag">3 · Run finishes</div>
    <h3>Results refresh</h3>
    <p>The heartbeat file disappears and the verbatim <code>gbench</code> output lands in <code>results_dir/&lt;run_id&gt;/</code>. The TUI notices the new run folder and reloads <kbd>5</kbd> <strong>Results</strong> and <kbd>6</kbd> <strong>Leaderboard</strong> without a restart.</p>
  </div>
</div>

<div class="grid-2">
  <div class="card">
    <h3>Set it up</h3>
    <pre><code># Pane 1: your coding agent
claude          # or opencode, agy, cursor…

# Pane 2: the TUI
gbt</code></pre>
    <p>Then ask the agent to benchmark something, e.g. <em>"run the smoke preset against my Ollama model"</em>. Long runs work best with <code>--background</code>, so the agent can keep working and poll <code>gbt status</code> / <code>gbt wait</code> while you watch in the TUI.</p>
  </div>
  <div class="card">
    <h3>What you can do from the TUI</h3>
    <ul>
      <li><strong>Watch</strong>: phase, progress, current suite and the redacted log tail in <kbd>4</kbd> <strong>Live run</strong>.</li>
      <li><strong>Stop</strong>: <kbd>c</kbd> in Live run cancels the agent's run (it kills the job's whole process group).</li>
      <li><strong>Inspect</strong>: when it finishes, <kbd>r</kbd> jumps to the result; failing traces, A/B diffs and the leaderboard are already up to date.</li>
    </ul>
    <p class="cell-note">Without the TUI, the same information is available as text: <code>gbt jobs</code>, <code>gbt status &lt;job_id&gt;</code>, <code>gbt events</code> (NDJSON log at <code>~/.cache/gbench-tui/events.jsonl</code>).</p>
  </div>
</div>

<div class="callout">
  <strong>Good to know:</strong> it works the same with CLI + Skill and with MCP, because both write the same heartbeats. Heartbeats from dead processes are discarded automatically. If several external runs are active at once, Live run follows the most recently started one.
</div>

<h2>Agent Setup</h2>
<p>Pick your agent. The Skill is all it needs; the MCP part is optional.</p>
<div class="tabs" id="agSetupTabs"></div>
<div class="card" id="agSetupPanel"></div>

<h2>Capabilities: CLI Commands &amp; MCP Tools ({len(mcp_server.TOOLS)})</h2>
<p>Every capability is available as a CLI command; the optional MCP server exposes the same ones as typed tools. Pick one to see its CLI command, parameters and JSON-RPC call.</p>
<div class="toolbar">
  <input id="agToolSearch" class="search-input narrow" type="search" placeholder="Filter (e.g. gate, traces, tokenizer, docker)…" />
  <div id="agToolCats" class="tabs" style="margin:0"></div>
</div>
<div class="grid-2 align-start">
  <div class="card flush">
    <div id="agToolList" class="tool-list"></div>
  </div>
  <div class="card" id="agToolInspector"></div>
</div>

<h2>MCP Resources ({len(mcp_server.RESOURCES)}) &amp; JSON Error Contract</h2>
<div class="table-wrap">
  <table>
    <thead><tr><th style="width:22%">URI</th><th style="width:26%">Name</th><th>Description</th></tr></thead>
    <tbody>{res_rows}</tbody>
  </table>
</div>
<div class="grid-2">
  <div class="card">
    <h3>Ollama / Remote <code>--tokenizer</code> Quick Setup</h3>
    <pre><code>gbt endpoint list --json
gbt endpoint set ollama-lfm3-1.7b-nvfp4 --tokenizer LiquidAI/LFM3-1.7B --json
gbt run --endpoint ollama-lfm3-1.7b-nvfp4 --preset smoke --dry-run --json</code></pre>
    <p><code>--preset</code> propagates <code>--dry-run</code> cleanly across every step, and <code>gbt mem &lt;ollama-tag&gt;</code> resolves configured endpoints automatically.</p>
  </div>
  <div class="card">
    <h3>Agent Contract v1.0 &amp; Deterministic Exit Codes</h3>
    <pre><code>{{
  "schema_version": "1.0",
  "ok": false,
  "error": {{
    "code": "tokenizer_missing",
    "message": "Endpoint 'ollama-lfm3' has no --tokenizer set.",
    "hint": "Pass --tokenizer &lt;hf_repo&gt; or run `gbt endpoint set ...`"
  }}
}}</code></pre>
    <p><code>0</code> ok/queued · <code>1</code> gate regression / failed · <code>2</code> invalid args / config / not comparable / approval required · <code>124</code> wait timeout. Inspect Draft 2020-12 schemas via <code>gbt schema [cmd] --json</code> and universal agent rules via <code>AGENTS.md</code> / <code>llms.txt</code>.</p>
  </div>
</div>

<h2>Workflow Playbooks ({len(agent_skill.WORKFLOWS)})</h2>
<p>Exposed as MCP prompts (<code>prompts/list</code>) and exported as slash-command bundles via <code>gbt export-plugin -o ./gbt-plugins</code>:</p>
<div class="tabs" id="agWfTabs"></div>
<div class="card" id="agWfPanel"></div>

<script>
(function () {{
  const DATA = {ag_data_json};
  const esc = s => String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
  const md = s => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>");

  // --- 1. Interactive Agent Setup Tabs ---
  let curSetup = DATA.setups[0].id;
  const setupTabs = document.getElementById("agSetupTabs");
  const setupPanel = document.getElementById("agSetupPanel");
  function renderSetup() {{
    setupTabs.innerHTML = DATA.setups.map(s => `
      <button class="tab${{s.id === curSetup ? " active" : ""}}" type="button" data-setup="${{esc(s.id)}}">${{esc(s.label)}}</button>
    `).join("");
    const s = DATA.setups.find(x => x.id === curSetup) || DATA.setups[0];
    setupPanel.innerHTML = `
      <div class="panel-head">
        <h3>${{esc(s.label)}}</h3>
        <span class="pill ok">CLI + Skill</span>
      </div>
      <div class="field-label">Default setup</div>
      <pre><code>${{esc(s.skill_cmd)}}
gbt doctor</code></pre>
      <details class="cli-example">
        <summary>Optional: register the MCP server (${{esc(s.config_path)}})</summary>
        <div class="grid-2" style="margin-top:8px">
          <pre><code>${{esc(s.mcp_cmd)}}
gbt install-mcp --status --json</code></pre>
          <pre><code>${{esc(s.snippet)}}</code></pre>
        </div>
      </details>
      <p class="cell-note">${{md(s.note)}}</p>
    `;
    if (window.gbtAddCopy) window.gbtAddCopy(setupPanel);
    setupTabs.querySelectorAll("button").forEach(btn => btn.addEventListener("click", () => {{
      curSetup = btn.getAttribute("data-setup");
      renderSetup();
    }}));
  }}

  // --- 2. Interactive MCP Tool Explorer & JSON-RPC Payload Builder ---
  let curCat = "All";
  let curTool = DATA.tools[0].name;
  const searchEl = document.getElementById("agToolSearch");
  const catsEl = document.getElementById("agToolCats");
  const listEl = document.getElementById("agToolList");
  const inspEl = document.getElementById("agToolInspector");
  const allCats = ["All", ...Array.from(new Set(DATA.tools.map(t => t.category)))];

  function sampleArgs(schema) {{
    const props = (schema && schema.properties) || {{}};
    const req = new Set((schema && schema.required) || []);
    const out = {{}};
    Object.entries(props).forEach(([k, spec]) => {{
      if (req.has(k) || Object.keys(out).length < 2) {{
        if (spec.default !== undefined) out[k] = spec.default;
        else if (spec.enum && spec.enum.length) out[k] = spec.enum[0];
        else if (spec.type === "integer" || spec.type === "number") out[k] = 20;
        else if (spec.type === "boolean") out[k] = true;
        else if (spec.type === "array") out[k] = ["gsm8k"];
        else out[k] = "<" + k + ">";
      }}
    }});
    return out;
  }}

  function renderTools() {{
    const q = (searchEl.value || "").toLowerCase().trim();
    catsEl.innerHTML = allCats.map(c => `
      <button class="tab violet${{c === curCat ? " active" : ""}}" type="button" data-cat="${{esc(c)}}">${{esc(c)}}</button>
    `).join("");
    catsEl.querySelectorAll("button").forEach(b => b.addEventListener("click", () => {{
      curCat = b.getAttribute("data-cat");
      renderTools();
    }}));

    const vis = DATA.tools.filter(t => (curCat === "All" || t.category === curCat) && (!q || (t.name + " " + t.description + " " + t.category).toLowerCase().includes(q)));
    if (vis.length && !vis.some(t => t.name === curTool)) curTool = vis[0].name;

    listEl.innerHTML = vis.length ? vis.map(t => `
      <button class="tool-item${{t.name === curTool ? " active" : ""}}" type="button" data-tool="${{esc(t.name)}}">
        <div class="tool-item-head">
          <code>${{esc(t.name)}}</code>
          <span class="pill sm">${{esc(t.category)}}</span>
        </div>
        <div class="tool-item-desc">${{esc(t.description.slice(0, 92))}}${{t.description.length > 92 ? "…" : ""}}</div>
      </button>
    `).join("") : '<div class="empty-note">Nothing matches your filter.</div>';

    listEl.querySelectorAll("button[data-tool]").forEach(b => b.addEventListener("click", () => {{
      curTool = b.getAttribute("data-tool");
      renderTools();
    }}));

    const t = DATA.tools.find(x => x.name === curTool) || DATA.tools[0];
    const props = (t.schema && t.schema.properties) || {{}};
    const req = new Set((t.schema && t.schema.required) || []);
    const propRows = Object.entries(props).map(([k, spec]) => `
      <tr>
        <td><code>${{esc(k)}}</code>${{req.has(k) ? ' <span class="pill warn sm">req</span>' : ""}}</td>
        <td><code>${{esc(spec.type || "any")}}</code></td>
        <td>${{esc(spec.description || (spec.default !== undefined ? "default: " + JSON.stringify(spec.default) : "—"))}}</td>
      </tr>
    `).join("") || '<tr><td colspan="3">No parameters.</td></tr>';

    const rpc = JSON.stringify({{
      jsonrpc: "2.0",
      id: 1,
      method: "tools/call",
      params: {{ name: t.name, arguments: sampleArgs(t.schema) }}
    }}, null, 2);

    inspEl.innerHTML = `
      <div class="panel-head">
        <h3><code>${{esc(t.name)}}</code></h3>
        <span class="pill accent">${{esc(t.category)}}</span>
      </div>
      <p>${{md(t.description)}}</p>
      <div class="field-label">CLI command</div>
      <pre><code>${{esc(t.cli)}}</code></pre>
      <div class="field-label">Parameters</div>
      <div class="table-wrap">
        <table><thead><tr><th>Name</th><th>Type</th><th>Details</th></tr></thead><tbody>${{propRows}}</tbody></table>
      </div>
      <div class="field-label">MCP JSON-RPC call (optional server)</div>
      <pre><code>${{esc(rpc)}}</code></pre>
    `;
    if (window.gbtAddCopy) window.gbtAddCopy(inspEl);
  }}

  // --- 3. Interactive Playbook Tabs ---
  let curWf = DATA.workflows[0].id;
  const wfTabs = document.getElementById("agWfTabs");
  const wfPanel = document.getElementById("agWfPanel");
  function renderWf() {{
    wfTabs.innerHTML = DATA.workflows.map(w => `
      <button class="tab green${{w.id === curWf ? " active" : ""}}" type="button" data-wf="${{esc(w.id)}}">${{esc(w.id)}}</button>
    `).join("");
    const w = DATA.workflows.find(x => x.id === curWf) || DATA.workflows[0];
    wfPanel.innerHTML = `
      <h3><code>${{esc(w.id)}}</code> — ${{esc(w.title)}}</h3>
      <p>${{md(w.description)}}</p>
      <pre><code>${{esc(w.body.trim())}}</code></pre>
    `;
    if (window.gbtAddCopy) window.gbtAddCopy(wfPanel);
    wfTabs.querySelectorAll("button").forEach(b => b.addEventListener("click", () => {{
      curWf = b.getAttribute("data-wf");
      renderWf();
    }}));
  }}

  searchEl.addEventListener("input", renderTools);
  renderSetup();
  renderTools();
  renderWf();
}})();
</script>
"""
    return _layout("agentic.html", "Agents: CLI, Skill & MCP", "How coding agents drive gbt: CLI + Agent Skill by default, the optional MCP server, per-agent setup and workflow playbooks.", body)


def render_llms_txt() -> str:
    """Return a concise, machine-friendly `llms.txt` index for AI coding agents & LLM crawlers."""
    return f"""# gbench-tui (`gbt`)

> Faithful, canonical TUI and agent-first CLI for Google DeepMind's `gbench` (v{__version__}, gbench {getattr(gbench, '__version__', 'unknown')}). Every score, sample trace, `scaffold_id`, and comparability verdict originates verbatim from `gbench`.

## Agent Contract v1.0
- Every non-server `--json` command returns a versioned envelope:
  - Success: `{{"schema_version":"1.0","ok":true,"data":...}}`
  - Failure: `{{"schema_version":"1.0","ok":false,"error":{{"code":"<closed_enum>","message":"...","hint":"..."}}}}`
- Compact JSON is emitted automatically when stdout is not a TTY; pretty JSON is used only in an interactive terminal.
- Argparse errors and unexpected runtime errors return the same JSON error envelope (zero raw tracebacks) when `--json` is present.
- Exit codes: `0` ok (or queued `awaiting_approval`) · `1` regression gate / doctor / run failed · `2` invalid args / config / not comparable / approval required / missing dependency · `124` wait timeout.
- Inspect Draft 2020-12 input/output schemas via `gbt schema [command] --json`.
- Always cite `provenance.run_id` (and `comparable` / `scaffold_id`) for every benchmark claim.

## Core CLI Commands
- `gbt context --json`: One-shot environment snapshot (hardware, Docker, sandbox, saved endpoints, presets, pending approvals).
- `gbt schema [command] --json`: Input & output JSON Schema for CLI contract v1.0.
- `gbt docker status|build|check --json`: Inspect, build, and verify the minimal Linux `gbench` container (`--runtime docker` / `auto`, works on Linux, macOS, and Windows for isolated code-execution evals).
- `gbt plan [--spec job.json] [--runtime auto|docker|host] --json`: Validate upstream `gbench` `JobSpec`, estimate request count, duration, `hf-mem` fit, Docker/bubblewrap/network needs, and approval policy.
- `gbt run [--spec job.json | --base-url URL --model ID | --endpoints EP1 EP2] [--runtime auto|docker|host] [--idempotency-key KEY] [--resume RUN_ID] [--background] --json`: Execute `gbench` verbatim (single run or sequential batch).
- `gbt jobs --active --json` / `gbt status <job_id> --json` / `gbt wait <job_id> --json` / `gbt cancel <job_id> --json`: Async job lifecycle.
- `gbt traces <run_id> --failed --limit 10 --truncate 1200 --json`: Inspect exact failing per-sample traces.
- `gbt compare <run_a> <run_b> --details --json`: A/B diff with comparability and sample regressions/improvements.
- `gbt gate --baseline <a> --candidate <b> --max-regression 2.0 --require-comparable --json`: Deterministic CI regression gate.
- `gbt mem <target> --ctx 32768 --gpu-memory 24GiB --json`: Zero-download memory estimation via `hf-mem`.
- `gbt view <screen> --text`: Plain-text snapshot of TUI screens (`home`, `endpoints`, `live`, `results`, `leaderboard`, `suites`).
- `gbt annotate <run_id> [--note "..."] [--invalid --reason "..."] --json`: Human run annotations visible to agents.
- `gbt policy show|init|set|disable --json` / `gbt approve <job_id> --json` / `gbt deny <job_id> --json`: Human approval gates.
- `gbt db sync --json` / `gbt db query "SELECT * FROM v_model_summary" --json`: Read-only SQLite analytics (`gbench_results.db`).
- `gbt export-plugin -o ./plugins --target all --json`: Export Antigravity, Claude Code & Gemini CLI extension bundles.

## Token Economy Flags
- `--fields f1,f2`: Project specific fields on responses/rows (e.g. `gbt leaderboard --fields model,mean_pct,run_ids --json`).
- `--limit N --cursor TOKEN`: Cursor pagination on list commands (`runs`, `suites`, `traces`, `leaderboard`, `jobs`, `events`, `metrics`).

## Documentation Pages
- [index.html](index.html): Overview & Quickstart
- [contract.html](contract.html): `gbench` ↔ `gbench-tui` Contract & CLI v1.0
- [agentic.html](agentic.html): Agentic Workflows, CLI Contract, Skill & Optional MCP
- [runs.html](runs.html): Tiers, Presets & JobSpec Runs
- [categories.html](categories.html): Official gbench Suites & Metrics
- [providers.html](providers.html): Providers (Ollama, llama.cpp, vLLM, LM Studio, Docker, Remote APIs)
- [database.html](database.html): SQLite `gbench_results.db` Schema & Queries
- [cli.html](cli.html): Complete CLI Reference
- [tui.html](tui.html): Split-Pane Mission Control TUI
"""


def render_site() -> dict[str, str]:
    """Return mapping of `{filename: contents}` for the complete multi-page offline docs site."""
    return {
        "style.css": _style_css(),
        "app.js": _app_js(),
        "index.html": _page_index(),
        "runs.html": _page_runs(),
        "categories.html": _page_categories(),
        "providers.html": _page_providers(),
        "contract.html": _page_contract(),
        "agentic.html": _page_agentic(),
        "database.html": _page_database(),
        "recipes.html": _page_recipes(),
        "tui.html": _page_tui(),
        "cli.html": _page_cli(),
        "llms.txt": render_llms_txt(),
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
        shutil.copy2(logo_src, site_dir / "logo-gbt.png")
    schema_src = branding.db_schema_path()
    if schema_src and schema_src.is_file():
        shutil.copy2(schema_src, site_dir / "db-schema.png")
    if entry_name != "index.html":
        (site_dir / entry_name).write_text(files["index.html"], encoding="utf-8")
    return site_dir / entry_name
