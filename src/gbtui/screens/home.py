"""Home screen: redesigned visual command center with categorized navigation dock, hero telemetry tiles,
podium snapshot, smooth 30fps aurora shimmer, and instant non-hanging quit.
"""
from __future__ import annotations

import contextlib
import curses
import subprocess
import sys
import time
from pathlib import Path

import gbench

from .. import __version__, db as DB, docs_web, harness_lens as HL, results as R, runner, servers, sysmem
from .. import theme as T
from ..ui import ESC, PULSE, SIGINT, SPIN, UI, dur
from .common import ENTER, _clamp_top


class HomeMixin:
    # (key, icon, name, description, group)
    MENU = [
        ("1", "◎", "Endpoints", "Providers (llama.cpp, Ollama, Docker, LM Studio, vLLM): Load (s), Unload (u), Pull (P), hf-mem (m) & LoRAs (l)", "BENCHMARK"),
        ("2", "▸", "Run", "Launch gbench evals (default), Golden Set, perf, quality, dry-run, preflight & tier guide", "BENCHMARK"),
        ("3", "⊞", "Arena", "Contenders Arena (models/quants/LoRAs) or LoRA Scale Arena (0.0 → 1.25)", "BENCHMARK"),
        ("4", "◉", "Live run", "Follow the live gbench pipeline, Arena step, ProgressTracker & streamed logs", "BENCHMARK"),
        ("5", "≡", "Results", "Verbatim gbench scores, traces, Compare A/B (d), Base vs LoRA (b), Shard Merge (M) & web (o)", "ANALYZE"),
        ("6", "★", "Leaderboard", "Rankings by official gbench pillars, LoRA variants & interactive Radar/Pareto HTML (o)", "ANALYZE"),
        ("7", "❖", "Suites", "Browse all live gbench eval suites & Golden Set tasks with quick queue (Space)", "ANALYZE"),
        ("8", "∑", "Metrics", "Exact per-benchmark gbench metrics extracted directly from gbench sources", "ANALYZE"),
        ("l", "◫", "Harness Lens", "Compare 47 coding-agent harnesses side-by-side (system prompts, tools, compaction) & LoRA checks", "ANALYZE"),
        ("9", "↓", "Export", "Package gbench runs as Hugging Face datasets (JSONL / native pyarrow Parquet) & reports", "ANALYZE"),
        ("g", "◇", "gbench & DB", "Hardware snapshot, SQLite DB & Datasette-charts (S), HF Space (H) & GBENCH_* knobs (e)", "SYSTEM"),
        ("s", "✦", "Settings", "17 live-preview color themes (t/T), Reference DB, memory guard & results folder", "SYSTEM"),
        ("h", "▤", "Docs (web)", "Open multi-page interactive gbench-tui documentation site in browser (Quickstart, Tiers, Suites, CLI)", "SYSTEM"),
    ]

    def _intro_reveal(self):
        """Silky-smooth, immediately-skippable eased aurora prism sweep over the wordmark on launch."""
        h, w = self.ui.size()
        if w < 92 or h < 24:
            return
        self._refresh_summary(force=True)
        steps = 20
        for step in range(1, steps + 1):
            self.tick = self.ui.anim_phase(7.5)
            self.draw_home(0, reveal=T.ease_out_cubic(step / steps))
            k = self.ui.key(16)
            if k is not None and k != "RESIZE":
                with contextlib.suppress(curses.error, TypeError, ValueError, OverflowError):
                    if isinstance(k, int):
                        curses.ungetch(k)
                    elif isinstance(k, str) and len(k) == 1:
                        curses.unget_wch(k)
                return

    def main(self):
        sel = 0
        actions = [
            self.screen_endpoints,
            self.screen_run,
            self.screen_arena,
            self.screen_live,
            self.screen_results,
            self.screen_leaderboard,
            self.screen_suites,
            self.screen_metrics,
            self.screen_harness_lens,
            self.screen_export,
            self.screen_sandbox,
            self.screen_settings,
            self.open_docs_web,
        ]
        key_idx = {item[0]: idx for idx, item in enumerate(self.MENU)}
        key_idx["m"] = key_idx["8"]   # Metrics alias
        key_idx["0"] = key_idx["9"]   # Export alias
        key_idx["d"] = key_idx["g"]   # gbench & DB alias
        key_idx["L"] = key_idx["l"]   # Harness Lens alias
        key_idx["H"] = key_idx["h"]   # Docs alias
        self._intro_reveal()
        while True:
            self._refresh_summary()
            self.tick = self.ui.anim_phase(7.5)
            self.draw_home(sel)
            k = self.ui.key(33)       # ~30 FPS smooth animations
            if k is None or k == "RESIZE":
                continue
            if k in (curses.KEY_UP, "k"):
                sel = (sel - 1) % len(self.MENU)
            elif k in (curses.KEY_DOWN, "j"):
                sel = (sel + 1) % len(self.MENU)
            elif isinstance(k, str) and k in key_idx:
                sel = key_idx[k]
                actions[sel]()
                self.invalidate_cache()
            elif k in ENTER:
                actions[sel]()
                self.invalidate_cache()
            elif k == "t":
                new_t = T.cycle_theme()
                self.s.theme = new_t
                self.save()
                info = T.theme_info(new_t)
                self.ui.notify(
                    f"✦ Theme ({T.THEME_ORDER.index(new_t) + 1}/{len(T.THEME_ORDER)}): {info['label']} — {info['desc']}",
                    T.PINK,
                    2.8,
                )
            elif k == "T":
                prev_t = T.current_theme()
                items = [(name, T.THEMES[name]["label"], T.THEMES[name]["desc"]) for name in T.THEME_ORDER]
                cur_idx = T.THEME_ORDER.index(prev_t) if prev_t in T.THEME_ORDER else 0
                picked = self.ui.choose(
                    f"Select Color Theme ({len(T.THEME_ORDER)} palettes · live preview)",
                    items,
                    sel=cur_idx,
                    hint="↑↓ preview live · Enter apply · Esc restore",
                    on_move=T.set_theme,
                    on_redraw=lambda: self.draw_home(sel),
                )
                if picked:
                    T.set_theme(picked)
                    self.s.theme = picked
                    self.save()
                    info = T.theme_info(picked)
                    self.ui.notify(f"✦ Theme: {info['label']} — {info['desc']}", T.PINK, 2.8)
                else:
                    T.set_theme(prev_t)
            elif k == "?":
                self.show_help()
            elif k == "W":
                self.launch_gbench_web()
            elif k == "S":
                self.screen_database()
            elif k == "r":
                snap = runner.effective_snapshot()
                if not snap["active"] and snap["result_dir"]:
                    run = R.load_run(Path(snap["result_dir"]))
                    if run:
                        self.run_detail(run)
                        self.invalidate_cache()
            elif k in ("q", ESC, SIGINT):
                if self.quit():
                    return

    def _menu_badge(self, num: str, live: dict) -> tuple[str, int]:
        ep = self.s.endpoint()
        if num == "1":
            if not ep:
                return ("setup", T.YELLOW)
            pr = self.st.ep_ok.get(ep.name)
            return ("● up" if pr and pr["ok"] else "○ off" if pr else "…", T.GREEN if pr and pr["ok"] else T.DIM)
        if num == "2":
            return (self.s.run.tier, T.tier_color(self.s.run.tier))
        if num == "3":
            return (f"{len(self.s.endpoints)} eps", T.PINK if len(self.s.endpoints) > 1 else T.DIM)
        if num == "4":
            sp = SPIN[int(self.tick) % len(SPIN)]
            if live["active"]:
                d, t = live["progress"]
                orig = f"{str(live.get('origin') or 'cli').upper()} " if live.get("external") else ""
                return (f"{sp} {orig}{d}/{t}" if t else f"{sp} {orig}{live['phase']}", T.PINK)
            if live["phase"] in ("done", "failed", "cancelled"):
                return (live["phase"], T.status_color(live["phase"]))
            return ("idle", T.DIM)
        if num == "5":
            n = len(self._runs_cache)
            return (f"{n} run{'s' if n != 1 else ''}", T.SKY if n else T.DIM)
        if num == "6":
            top = self._lb_cache["models"][0] if self._lb_cache["models"] else None
            if top and top.get("gscore") is not None:
                return (f"★ {top['gscore']:.1f}%", T.score_color(top["gscore"]))
            return ("—", T.DIM)
        if num == "7" and self._cat_count and (self._cat_count[0] or self._cat_count[1]):
            return (f"{self._cat_count[0]}+{self._cat_count[1]}", T.VIOLET)
        if num == "8":
            return ("exact", T.CORAL)
        if num == "l":
            hl_n = len({HL.resolve_harness_id(e) for e in self.s.endpoints} - {""})
            return (f"★ {hl_n} match" if hl_n else "47 HF", T.PINK if hl_n else T.CYAN)
        if num == "9":
            return ("HF/pq", T.CYAN)
        if num == "g":
            has_db = DB.db_path(self.s).is_file()
            return ("● DB" if has_db else f"v{getattr(gbench, '__version__', '?')}", T.GREEN)
        if num == "s":
            return (f"✦ {T.current_theme()}", T.PALE)
        if num == "h":
            return (f"{len(docs_web.PAGES)} pages", T.CYAN)
        return ("", T.DIM)

    def _build_dock_rows(self) -> list[tuple[str, int | str]]:
        """Interleave subtle group headers with menu indices for a structured visual navigation dock."""
        rows: list[tuple[str, int | str]] = []
        last_group = ""
        for idx, item in enumerate(self.MENU):
            grp = item[4]
            if grp != last_group:
                rows.append(("hdr", grp))
                last_group = grp
            rows.append(("item", idx))
        return rows

    def draw_home(self, sel: int, reveal: float = 1.0):
        ui = self.ui
        h, w = ui.size()
        self.scr.erase()
        ui.header("Home", tick=self.tick)
        live = runner.effective_snapshot()
        gb_ver = str(getattr(gbench, "__version__", "?"))
        y = 2
        wm = T.WORDMARK
        wm_w = len(wm[0])
        two_col = w >= 84
        show_wm = w >= wm_w + 10 and h >= 26

        # --- Hero Banner (Wordmark + Version/Theme pills + Live KPI Deck) ---
        if show_wm:
            x0 = 3
            cols_shown = max(1, int(wm_w * reveal))
            for i, row in enumerate(wm):
                for j, ch in enumerate(row[:cols_shown]):
                    if ch == " ":
                        continue
                    shade = ch in "╗╔╝╚═║"
                    col = T.shimmer_2d(i, j, len(wm), len(row), self.tick) if reveal >= 1.0 else T.grad(j, len(row))
                    ui.put(y + i, x0 + j, ch, ui.color(col, None, not shade, shade))
            py = y + len(wm)
            px = x0
            px += ui.pill(py, px, f"gbench {gb_ver}", fg=T.INK, bg=T.GREEN, bold=True) + 1
            px += ui.soft_pill(py, px, f"gbt v{__version__}", fg=T.CYAN, bg=T.BAR_ALT, bold=True) + 1
            px += ui.soft_pill(py, px, f"✦ {T.theme_info()['label']}", fg=T.PINK, bg=T.BAR_ALT, bold=False) + 1
            if live["active"] and live.get("external"):
                orig = str(live.get("origin") or "cli").upper()
                px += ui.pill(py, px, f"⚡ {orig} RUN", fg=T.INK, bg=T.PINK, bold=True) + 1
            elif px + 18 < x0 + wm_w + 12:
                ui.put(py, px + 1, "verbatim gbench TUI", ui.color(T.DIM))
            sx = x0 + wm_w + 4
            sw = w - sx - 2
            if sw >= 34:
                self._draw_kpi_tiles(y, sx, sw, len(wm) + 1)
            y += len(wm) + 2
        else:
            px = 3
            px += ui.pill(y, px, "◆ g·bench", fg=T.INK, bg=T.CYAN, bold=True) + 1
            px += ui.soft_pill(y, px, f"gbench {gb_ver}", fg=T.GREEN, bg=T.BAR_ALT, bold=True) + 1
            ui.soft_pill(y, px, f"✦ {T.current_theme()}", fg=T.PINK, bg=T.BAR_ALT, bold=False)
            y += 2

        # --- Left Column: Categorized Navigation Dock + Action Inspector ---
        left_w = min(48, max(34, int(w * 0.42))) if two_col else max(10, w - 4)
        dock_rows = self._build_dock_rows()
        use_groups = h >= 28
        render_rows = dock_rows if use_groups else [("item", i) for i in range(len(self.MENU))]
        sel_row_idx = next((ri for ri, (kind, val) in enumerate(render_rows) if kind == "item" and val == sel), 0)

        inspector_h = 4 if h >= 24 else 0
        max_menu_h = max(4, h - y - 2 - inspector_h)
        menu_h = min(len(render_rows) + 2, max_menu_h)
        view_m = max(1, menu_h - 2)
        m_top = _clamp_top(0, sel_row_idx, view_m, len(render_rows))
        card_y = y

        ui.card(
            card_y, 2, menu_h, left_w,
            title="Command Center",
            color=T.RULE,
            title_color=T.VIOLET,
            badge="1–9 · l · g · s · h",
            badge_color=T.DIM,
            icon="◈",
        )
        grp_colors = {"BENCHMARK": T.CYAN, "ANALYZE": T.PINK, "SYSTEM": T.YELLOW}
        for i in range(view_m):
            r_idx = m_top + i
            if r_idx >= len(render_rows):
                break
            kind, val = render_rows[r_idx]
            ry = card_y + 1 + i
            if kind == "hdr":
                gcol = grp_colors.get(str(val), T.DIM)
                lbl = f" {val} "
                ui.put(ry, 4, "──", ui.color(T.RULE_DIM))
                lw = ui.put(ry, 6, lbl, ui.color(gcol, None, True))
                rem = max(0, left_w - 8 - lw)
                if rem > 0:
                    ui.put(ry, 6 + lw, "─" * rem, ui.color(T.RULE_DIM))
                continue
            idx = int(val)
            num, icon, name, _desc, _grp = self.MENU[idx]
            is_sel = idx == sel
            item_col = T.menu_color(idx)
            if is_sel:
                ui.sel_bar(ry, 3, left_w - 2, item_col)
            bg = T.SEL if is_sel else None
            live_icon = SPIN[int(self.tick) % len(SPIN)] if (num == "4" and live["active"]) else icon
            if is_sel:
                ui.put(ry, 4, "▎", ui.color(item_col, bg, True))
                ui.put(ry, 6, f"[{num}]", ui.color(item_col, bg, True))
                ui.put(ry, 10, live_icon, ui.color(item_col, bg, True))
                ui.put(ry, 12, name, ui.color(T.LIGHT, bg, True), maxw=max(0, left_w - 24))
            else:
                ui.put(ry, 6, f" {num} ", ui.color(item_col, bg, True))
                ui.put(ry, 10, live_icon, ui.color(item_col if (num == "4" and live["active"]) else T.DIM, bg, False))
                ui.put(ry, 12, name, ui.color(T.SOFT, bg, False), maxw=max(0, left_w - 24))
            btxt, bcol = self._menu_badge(num, live)
            if btxt and left_w > 26:
                bx = 2 + left_w - len(btxt) - 2
                if bx > 24:
                    ui.put(ry, bx, btxt, ui.color(bcol, bg, is_sel or (num == "4" and live["active"])))
        ui.scrollbar(card_y + 1, 2 + left_w - 1, view_m, m_top, view_m, len(render_rows))

        # Contextual Action Inspector card right under the navigation dock
        dy = card_y + menu_h
        if inspector_h and dy + inspector_h <= h - 2:
            num, icon, name, desc, grp = self.MENU[sel]
            accent = T.menu_color(sel)
            ui.card(
                dy, 2, inspector_h, left_w,
                title=f"{name}",
                color=accent,
                title_color=accent,
                badge=f"key {num}",
                badge_color=T.MUTED,
                icon=icon,
            )
            for li, line in enumerate(UI.wrap(desc, max(12, left_w - 6))[: inspector_h - 2]):
                ui.put(dy + 1 + li, 4, line, ui.color(T.SOFT), maxw=max(0, left_w - 6))

        # --- Right Column: Live Telemetry, Podium & Recent Runs ---
        if two_col:
            px = left_w + 4
            pw = w - px - 2
            self.draw_status(card_y, px, pw, max_y=h - 2, live=live)
        elif dy + inspector_h + 4 <= h - 2:
            self.draw_status(dy + inspector_h, 2, w - 4, max_y=h - 2, live=live)

        hints = "↑↓ move · Enter open · 1–9/l/g/s/h jump · S SQLite · W web · t/T themes · ? help"
        if not live["active"] and live["result_dir"]:
            hints += " · r last run"
        hints += " · q quit"
        ui.footer(hints)
        ui.flush()

    def open_docs_web(self):
        """Generate multi-page offline interactive docs site (`docs/index.html`) and open in browser."""
        try:
            out = self.ui.busy("generating multi-page docs site…", docs_web.write, self.s)
        except Exception as exc:  # noqa: BLE001
            self.ui.message(f"Could not generate docs site:\n\n{exc}", title="Docs", color=T.RED)
            return
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        opened = False
        with contextlib.suppress(OSError):
            subprocess.Popen([opener, str(out)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            opened = True
        if opened:
            self.ui.notify(f"✔ opened {out.parent.name}/{out.name} in browser", T.GREEN, 3.0)
        else:
            self.ui.message(f"Multi-page Docs site generated at:\n\n{out}", title="Docs (web)", color=T.CYAN)

    def _draw_kpi_tiles(self, y: int, x: int, w: int, hh: int):
        """3 elevated KPI telemetry tiles aligned next to the GBENCH wordmark."""
        ui = self.ui
        runs = self._runs_cache
        n_runs = len(runs)
        ok_runs = sum(1 for r in runs if r.status == "ok")
        n_models = len(self._lb_cache["models"])
        top = self._lb_cache["models"][0] if n_models else None
        top_g = top["gscore"] if top else None
        ep = self.s.endpoint()

        if w >= 54:
            t1_w = max(16, (w - 2) // 3 - 1)
            t2_w = max(19, (w - 2) // 3 + 2)
            t3_w = w - t1_w - t2_w - 2

            # Tile 1: Runs & DB status
            ui.card(y, x, hh, t1_w, title="Runs", color=T.RULE, title_color=T.VIOLET, icon="≡")
            ui.put(y + 1, x + 2, f"{n_runs}", ui.color(T.LIGHT, None, True))
            ui.put(y + 1, x + 3 + len(str(n_runs)), "total", ui.color(T.DIM), maxw=max(0, t1_w - 5 - len(str(n_runs))))
            ui.put(y + 2, x + 2, f"{n_models} variant{'s' if n_models != 1 else ''}", ui.color(T.PALE), maxw=t1_w - 4)
            ok_pct = int(round(ok_runs * 100 / n_runs)) if n_runs else 0
            ui.put(y + 3, x + 2, f"✔ {ok_pct}% ok" if n_runs else "ready", ui.color(T.GREEN if n_runs else T.DIM), maxw=t1_w - 4)
            if hh >= 6:
                sm_ok = ui.smooth("kpi_ok", ok_runs / n_runs if n_runs else 0.0, speed=10.0)
                ui.bar(y + 4, x + 2, max(4, t1_w - 4), sm_ok, T.GREEN)
            if hh >= 7:
                has_db = DB.db_path(self.s).is_file()
                ui.put(y + 5, x + 2, "● SQLite synced" if has_db else "S sync SQLite", ui.color(T.CYAN if has_db else T.DIM), maxw=t1_w - 4)

            # Tile 2: Leader
            x2 = x + t1_w + 1
            ui.card(y, x2, hh, t2_w, title="Leader", color=T.RULE, title_color=T.YELLOW, icon="★")
            if top and top_g is not None:
                ui.put(y + 1, x2 + 2, f"{top_g:5.1f}%", ui.color(T.score_color(top_g), None, True))
                ui.put(y + 1, x2 + 9, "mean", ui.color(T.DIM), maxw=max(0, t2_w - 11))
                ui.put(y + 2, x2 + 2, top["model"], ui.color(T.LIGHT, None, True), maxw=t2_w - 4)
                ui.put(y + 3, x2 + 2, f"{top['n_bench']} bench · {top['runs']} run(s)", ui.color(T.MUTED), maxw=t2_w - 4)
                if hh >= 6:
                    sm_g = ui.smooth("kpi_top", top_g / 100.0, speed=10.0)
                    ui.bar(y + 4, x2 + 2, max(6, t2_w - 4), sm_g, T.score_color(top_g), gradient=True)
                if hh >= 7:
                    ad = top.get("adapter") or "base"
                    ui.put(y + 5, x2 + 2, f"adapter: {ad}", ui.color(T.PINK if ad != "base" else T.DIM), maxw=t2_w - 4)
            else:
                ui.put(y + 2, x2 + 2, "no scores yet", ui.color(T.MUTED), maxw=t2_w - 4)
                ui.put(y + 3, x2 + 2, "press 2 to run", ui.color(T.DIM), maxw=t2_w - 4)

            # Tile 3: Active Target & hf-mem
            x3 = x2 + t2_w + 1
            ui.card(y, x3, hh, t3_w, title="Target", color=T.RULE, title_color=T.CYAN, icon="◎")
            if ep:
                pr = self.st.ep_ok.get(ep.name)
                up = bool(pr and pr["ok"])
                dot = PULSE[int(self.tick * 0.5) % len(PULSE)] if up else "○"
                ui.put(y + 1, x3 + 2, f"{dot} {ep.name}", ui.color(T.GREEN if up else T.YELLOW, None, True), maxw=t3_w - 4)
                ad_s = f" · {ep.effective_adapter}" if ep.effective_adapter else ""
                ui.put(
                    y + 2, x3 + 2,
                    (f"● {pr['latency_ms']}ms{ad_s}" if up else (f"GGUF{ad_s} · stopped" if ep.gguf else "○ offline")),
                    ui.color(T.GREEN if up else T.MUTED),
                    maxw=t3_w - 4,
                )
                ui.put(y + 3, x3 + 2, f"tier: {self.s.run.tier}", ui.color(T.tier_color(self.s.run.tier)), maxw=t3_w - 4)
                if hh >= 6:
                    mem_s = f"hf-mem: {ep.est_mem_gb:.1f} GiB" if ep.est_mem_gb else "1 → m for hf-mem"
                    ui.put(y + 4, x3 + 2, mem_s, ui.color(T.CYAN if ep.est_mem_gb else T.DIM), maxw=t3_w - 4)
                if hh >= 7:
                    ui.put(y + 5, x3 + 2, "● native gbench", ui.color(T.GREEN), maxw=t3_w - 4)
            else:
                ui.put(y + 2, x3 + 2, "none (press 1)", ui.color(T.YELLOW), maxw=t3_w - 4)
        else:
            ui.card(y, x, hh, w, title="Snapshot", color=T.RULE, title_color=T.PINK,
                    badge=f"{n_runs} runs" if n_runs else "new")
            ui.put(y + 1, x + 2, f"{'models':<10}", ui.color(T.DIM))
            ui.put(y + 1, x + 12, f"{n_models} ranked · {n_runs} runs", ui.color(T.SOFT), maxw=max(0, w - 14))
            ui.put(y + 2, x + 2, f"{'leader':<10}", ui.color(T.DIM))
            ui.put(y + 2, x + 12, top["model"] if top else "—", ui.color(T.LIGHT, None, True), maxw=max(0, w - 14))
            ui.put(y + 3, x + 2, f"{'mean %':<10}", ui.color(T.DIM))
            if top_g is not None:
                bw = max(6, min(14, w - 22))
                ui.bar(y + 3, x + 12, bw, top_g / 100.0, T.score_color(top_g), gradient=True)
                ui.put(y + 3, x + 13 + bw, f"{top_g:5.1f}", ui.color(T.score_color(top_g), None, True))
            else:
                ui.put(y + 3, x + 12, "—", ui.color(T.DIM))
            if hh >= 6:
                ui.put(y + 4, x + 2, f"{'active':<10}", ui.color(T.DIM))
                ui.put(y + 4, x + 12, ep.name if ep else "none", ui.color(T.CYAN if ep else T.YELLOW), maxw=max(0, w - 14))

    def draw_status(self, y: int, x: int, w: int, max_y: int, live: dict):
        ui = self.ui
        if w < 24 or y + 4 > max_y:
            return
        ep = self.s.endpoint()
        gpu_hw = sysmem.host_gpu_info()
        env_rows = 4 + (1 if gpu_hw else 0) + (1 if ep and ep.gguf else 0) + (1 if ep and ep.est_mem_gb else 0)
        env_h = min(env_rows + 2, max(4, max_y - y))
        pr = self.st.ep_ok.get(ep.name) if ep else None
        up = bool(pr and pr["ok"])
        badge_txt = f"● {pr['latency_ms']}ms" if up else (f"gbench {getattr(gbench, '__version__', '')}")
        badge_col = T.GREEN if up else T.CYAN
        ui.card(y, x, env_h, w, title="Target & Host Telemetry", color=T.RULE, title_color=T.GREEN,
                badge=badge_txt, badge_color=badge_col, icon="◎")
        ry = y + 1

        def row(label, text, color, bold=False):
            nonlocal ry
            if ry >= y + env_h - 1:
                return
            ui.put(ry, x + 2, f"{label:<9}", ui.color(T.DIM))
            ui.put(ry, x + 12, text, ui.color(color, None, bold), maxw=max(0, w - 14))
            ry += 1

        if ep:
            state = (f"● up ({pr['latency_ms']}ms)" if up else "○ down" if pr else f"{SPIN[int(self.tick) % len(SPIN)]} probing")
            ad_lbl = f" [{ep.effective_adapter}]" if ep.effective_adapter else ""
            row("endpoint", f"{ep.name}{ad_lbl}  {state}", T.GREEN if up else T.YELLOW, bold=up)
            row("url", ep.base_url, T.CYAN)
            if ep.est_mem_gb:
                row("hf-mem", f"{ep.est_mem_gb:.2f} GiB estimated inference footprint", T.PINK)
            if ep.gguf:
                pid = servers.server_pid(ep)
                row("llama", f"pid {pid} · {sysmem.fmt(sysmem.rss_bytes(pid))} RSS" if pid else "stopped (1 → s to start)",
                    T.SOFT if pid else T.MUTED)
        else:
            row("endpoint", "none configured — press 1 → D to auto-discover", T.YELLOW)

        tot = self.st.mem_total or 1
        av = self.st.mem_avail
        used_frac = max(0.0, min(1.0, 1.0 - av / tot))
        if gpu_hw:
            row("gpu", gpu_hw["summary"], T.PINK)
        mem_txt = f"{sysmem.fmt(av)} free of {sysmem.fmt(tot)}" + (f" · swap {sysmem.fmt(self.st.swap)}" if self.st.swap else "")
        row("memory", mem_txt, T.SOFT)
        if ry < y + env_h - 1:
            pct_s = f"{int(used_frac * 100):2d}% used"
            hist = self.st.mem_hist[-10:]
            sp_w = (len(hist) + 2) if (len(hist) >= 2 and w >= 52) else 0
            bw = max(6, min(28, w - 16 - len(pct_s) - sp_w))
            sm_ram = ui.smooth("home_ram", used_frac, speed=8.0)
            ui.heat_bar(ry, x + 12, bw, sm_ram)
            px_pct = x + 13 + bw
            ui.put(ry, px_pct, pct_s, ui.color(T.mem_color(used_frac), None, True), maxw=max(0, x + w - 2 - px_pct))
            if sp_w and px_pct + len(pct_s) + 2 + len(hist) < x + w - 1:
                ui.sparkline(ry, px_pct + len(pct_s) + 2, hist)
            ry += 1

        y += env_h + 1
        # Live / Last Run Spotlight Card
        if (live["active"] or live["phase"] != "idle") and y + 4 <= max_y:
            run_h = min(5, max_y - y)
            col = T.status_color(live["phase"])
            el = (live["finished"] or time.time()) - live["started"] if live["started"] else 0
            ui.card(
                y, x, run_h, w,
                title="Active gbench Run" if live["active"] else "Last Run",
                color=T.PINK if live["active"] else T.RULE,
                title_color=col,
                badge=f"⏱ {dur(el)}",
                badge_color=T.MUTED,
                icon="◉",
            )
            ry = y + 1
            ph = (f"{SPIN[int(self.tick) % len(SPIN)]} " if live["active"] else "✔ " if live["phase"] == "done" else "✗ ") + live["phase"].upper()
            ui.put(ry, x + 2, ph, ui.color(col, None, True))
            ui.put(ry, x + 16, live["run_id"], ui.color(T.SOFT), maxw=max(0, w - 18))
            ry += 1
            if ry < y + run_h - 1:
                d, t = live["progress"]
                if live["active"] and t:
                    sm = ui.smooth("home_run_prog", d / t, speed=12.0)
                    ui.progress(ry, x + 2, max(8, w - 22), sm, f"{d}/{t}", show_pct=True)
                elif live["active"]:
                    ui.wave_bar(ry, x + 2, max(8, min(30, w - 22)), self.tick, label=(live["current"] or live["phase"])[:18])
                else:
                    hint = "press r for full results · 4 for log" if live["result_dir"] else "press 4 for log"
                    ui.put(ry, x + 2, hint, ui.color(T.MUTED), maxw=max(0, w - 4))
            y += run_h + 1

        # Podium Spotlight (Top 3 Leaderboard) when space permits
        lb_models = [m for m in (self._lb_cache.get("models") or []) if m.get("gscore") is not None]
        if lb_models and y + 5 <= max_y - 5:
            pod_n = min(3, len(lb_models))
            pod_h = pod_n + 2
            ui.card(y, x, pod_h, w, title="Leaderboard Podium", color=T.RULE, title_color=T.YELLOW,
                    badge="press 6", badge_color=T.DIM, icon="★")
            medals = [("★ 1", T.YELLOW), ("◈ 2", T.SOFT), ("◇ 3", T.CORAL)]
            for idx in range(pod_n):
                m = lb_models[idx]
                ry = y + 1 + idx
                m_lbl, m_col = medals[idx]
                ui.put(ry, x + 2, m_lbl, ui.color(m_col, None, True))
                name_w = max(12, min(26, w - 28))
                ui.put(ry, x + 7, f"{m['model'][:name_w - 1]:<{name_w}}", ui.color(T.LIGHT if idx == 0 else T.SOFT, None, idx == 0))
                bx = x + 7 + name_w
                bw = max(6, min(14, x + w - bx - 10))
                sc = float(m["gscore"])
                if bx + bw + 8 < x + w:
                    ui.bar(ry, bx, bw, sc / 100.0, T.score_color(sc), gradient=(sc >= 50))
                    ui.put(ry, bx + bw + 1, f"{sc:5.1f}%", ui.color(T.score_color(sc), None, True))
            y += pod_h + 1

        # Recent Runs or Quickstart Guide
        runs = self._runs_cache
        if runs and y + 4 <= max_y:
            avail_rows = max(1, min(5, max_y - y - 2))
            rc_h = avail_rows + 2
            ui.card(y, x, rc_h, w, title="Recent gbench Runs", color=T.RULE, title_color=T.CYAN,
                    badge=f"{len(runs)} total", badge_color=T.DIM, icon="≡")
            for i, r in enumerate(runs[:avail_rows]):
                ry = y + 1 + i
                when_s = r.when[5:]
                model_w = 12 if w < 62 else 14
                tier_tag = r.tier[:6].upper()
                ui.put(ry, x + 2, when_s, ui.color(T.DIM))
                ui.put(ry, x + 14, f"{r.model[:model_w - 1]:<{model_w}}", ui.color(T.LIGHT))
                tx = x + 14 + model_w
                ui.soft_pill(ry, tx, f"{tier_tag:<6}", fg=T.tier_color(r.tier), bg=T.BAR_ALT, bold=True)
                hx = tx + 9
                hroom = max(0, x + w - 2 - hx)
                htxt = r.headline
                if len(htxt) > hroom and hroom > 2:
                    htxt = htxt[: hroom - 1].rstrip(" ·") + "…"
                ui.segs(ry, hx, self._headline_segs(htxt, failed=(r.status == "failed")), maxw=hroom)
        elif not runs and y + 5 <= max_y:
            qh = min(6, max_y - y)
            ui.card(y, x, qh, w, title="Quickstart Checklist", color=T.RULE, title_color=T.PALE, icon="▸")
            steps = [
                ("1", "Discover local servers (1 → D: Ollama / Docker Model Runner / llama-server) or import GGUFs (F)", T.CYAN),
                ("2", "Estimate VRAM/RAM with hf-mem (1 → m) and optionally attach a LoRA (1 → l)", T.PINK),
                ("3", "Run gbench (2) or Arena (3), then inspect Leaderboard (6 → o) & SQLite DB (S)", T.GREEN),
            ]
            for i, (num_s, txt, col) in enumerate(steps[: max(1, qh - 2)]):
                ui.put(y + 1 + i, x + 2, f" {num_s} ", ui.color(T.contrast_fg(col), col, True, auto_sel=False))
                ui.put(y + 1 + i, x + 6, txt, ui.color(T.SOFT), maxw=max(0, w - 8))

    def quit(self) -> bool:
        """Fast, non-hanging exit: immediately wakes Status poller and stops servers in parallel."""
        if runner.snapshot()["active"]:
            if not self.ui.confirm("A gbench run is in progress. Quit and cancel it?"):
                return False
            runner.cancel()
            self.ui.busy("cancelling the active gbench run…", runner.wait, 15.0)
        if hasattr(self.st, "stop"):
            self.st.stop()
        else:
            self.st._stop = True
            if hasattr(self.st, "_kick"):
                self.st._kick.set()
        started = servers.started_servers(self.s.endpoints)
        if started and self.s.stop_server_on_exit:
            self.ui.busy(f"stopping {len(started)} llama-server(s)…", servers.stop_all_servers, started)
        return True
