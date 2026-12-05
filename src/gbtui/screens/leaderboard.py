"""Leaderboard screen: verbatim `gbench` rankings by official gbench pillars, LoRA/quant variants & HTML/MD/JSON export."""
from __future__ import annotations

import contextlib
import curses
import subprocess
import sys

from .. import leaderboard, report, results as R
from .. import theme as T
from ..ui import ESC, SIGINT
from .common import ENTER, _adapter_color, _clamp_top, _quant_color, _short


class LeaderboardMixin:
    def _model_breakdown(self, row: dict, benches: list, perf: list):
        c = self.ui.color
        g = row.get("active_score") if "active_score" in row else row.get("gscore")
        q = row.get("quant", "")
        qb = row.get("quant_bits")
        ad = row.get("adapter", "")
        q_seg = [(f"  [{q}" + (f" · ~{qb:.1f} bpw" if qb else "") + "]", c(_quant_color(q), None, True))] if q else []
        ad_seg = [(f"  [{ad}]", c(_adapter_color(ad), None, True))] if ad else []
        lines = [
            [("model   ", c(T.DIM)), (row.get("base_model") or row["model"], c(T.LIGHT, None, True)), *q_seg, *ad_seg],
            [("mean %  ", c(T.DIM)), (f"{g:.2f}%" if g is not None else "—", c(T.score_color(g), None, True)),
             (f"  · {row['runs']} run(s) · {row['n_bench']} benchmarks · updated {row['when']}", c(T.MUTED))],
            [("", 0)],
            [("◆ ", c(T.PINK, None, True)), ("gbench Accuracy Benchmarks (verbatim)", c(T.LIGHT, None, True))],
        ]
        bw = 26
        for b in benches:
            s = row["scores"].get(b)
            if s is None or s.value is None:
                continue
            filled = int(round(max(0.0, min(100.0, s.value)) * bw / 100.0))
            segs = [(f"  {b:<26}", c(T.SOFT))]
            for j in range(bw):
                if j < filled:
                    col = T.grad(j, bw) if s.value >= 50 else T.score_color(s.value)
                    segs.append(("█", c(col, None, False, auto_sel=False)))
                else:
                    segs.append(("·", c(T.RULE_DIM)))
            segs.append((f"  {s.value:5.1f}%", c(T.score_color(s.value), None, True)))
            if s.n:
                segs.append((f"   n={s.n}", c(T.DIM)))
            if s.pillar:
                segs.append((f"   [{s.pillar}]", c(T.PALE)))
            lines.append(segs)
        if perf:
            lines.append([("", 0)])
            lines.append([("◆ ", c(T.GREEN, None, True)), ("gbench Performance Metrics", c(T.LIGHT, None, True))])
            for b in perf:
                s = row["scores"].get(b)
                if s is None or s.value is None:
                    continue
                lines.append([
                    (f"  {b:<26}", c(T.SOFT)),
                    (f"{s.value:.2f} {s.unit}", c(T.CYAN, None, True)),
                    (f"   n={s.n}" if s.n else "", c(T.DIM)),
                ])
        self.ui.pager(f"Model · {row['model']}", lines, sub="verbatim gbench scores for this model variant")

    def screen_leaderboard(self):
        ui = self.ui
        comparable = False
        pillar_idx = 0
        flt = ""
        left = 0
        sel, top = 0, 0
        base_lb = ui.busy("building the leaderboard…", lambda: leaderboard.build(R.list_runs(self.s.results_path), comparable))
        last_sig = self._results_signature()
        while True:
            pillar_opts = ["all", *(base_lb.get("pillars") or [])]
            pillar_idx = pillar_idx % len(pillar_opts)
            active_pil = pillar_opts[pillar_idx]
            lb = leaderboard.filter_pillar(base_lb, active_pil)
            score_lbl = lb.get("score_label", "Mean %")
            h, w = ui.size()
            self.scr.erase()
            all_models = lb["models"]
            models = [
                m for m in all_models
                if not flt or flt in f"{m['model']} {m.get('base_model', '')} {m.get('quant', '')} {m.get('adapter', '')}".lower()
            ]
            benches = lb["benches"] + lb["perf"]
            leader_g = models[0].get("active_score") if (models and models[0].get("active_score") is not None) else None
            q_cnt = len(lb.get("quants") or [])
            a_cnt = len(lb.get("adapters") or [])
            sub = (
                f"{len(models)} variant(s)"
                + (f" · {q_cnt} quant(s)" if q_cnt else "")
                + (f" · {a_cnt} LoRA/adapter(s)" if a_cnt else "")
                + f" · updated {lb['updated']}"
            )
            if flt:
                sub += f" · /{flt}"
            if active_pil != "all":
                rbadge = (f"◆ {active_pil.upper()}" + (" · COMP" if comparable else ""), T.CYAN)
            else:
                rbadge = ("★ COMPARABLE ONLY" if comparable else "ALL GBENCH RUNS", T.YELLOW if comparable else T.PINK)
            ui.header("Leaderboard", sub, right_badge=rbadge)

            preview_h = 4 if (models and h >= 18) else 0
            table_y = 3
            table_h = max(6, h - table_y - 3 - preview_h)
            rows_vis = max(1, (table_h - 3) // 2)
            sel = max(0, min(sel, len(models) - 1)) if models else 0
            top = _clamp_top(top, sel, rows_vis, len(models))
            card_r = w - 3

            x0 = 4
            cw = 12
            has_q = bool(lb.get("quants")) and w >= 78
            m_w = 18 if has_q else 22
            q_w = 9 if has_q else 0
            q_x = x0 + 6 + m_w
            g_x = q_x + q_w
            cols_x = g_x + 18
            max_cols = max(0, (w - 4 - cols_x) // cw)
            left = max(0, min(left, max(0, len(benches) - max(1, max_cols))))
            vis = benches[left: left + max_cols] if max_cols > 0 else []
            nav_badge = ""
            if len(benches) > max_cols and max_cols > 0:
                nav_badge = f"{'◀ ' if left > 0 else ''}cols {left + 1}–{left + len(vis)}/{len(benches)}{' ▶' if left + len(vis) < len(benches) else ''}"
            ui.card(table_y, 2, table_h, w - 4, title="Rankings (gbench verbatim)", color=T.RULE, title_color=T.YELLOW,
                    badge=nav_badge, badge_color=T.MUTED, icon="★")

            hy = table_y + 1
            hdr = f"{'#':<6}{'model':<{m_w}}" + (f"{'quant':<{q_w}}" if has_q else "") + f"{score_lbl:<18}"
            ui.put(hy, x0, hdr, ui.color(T.DIM), maxw=max(0, card_r - x0 - 1))
            for j, b in enumerate(vis):
                ui.put(hy, cols_x + j * cw, _short(b)[: cw - 1],
                       ui.color(T.grad(j + left, max(2, len(benches))), None, True), maxw=max(0, card_r - (cols_x + j * cw)))

            for i in range(rows_vis):
                idx = top + i
                if idx >= len(models):
                    break
                r = models[idx]
                yy = table_y + 2 + i * 2
                if yy >= table_y + table_h - 1:
                    break
                is_sel = idx == sel
                if is_sel:
                    ui.sel_bar(yy, 3, w - 6, {0: T.YELLOW, 1: T.CYAN, 2: T.CORAL}.get(idx, T.VIOLET))
                bg = T.SEL if is_sel else None
                if idx == 0:
                    ui.put(yy, x0, " ★ 1 ", ui.color(T.contrast_fg(T.YELLOW), T.YELLOW, True, auto_sel=False))
                elif idx == 1:
                    ui.put(yy, x0, " ◈ 2 ", ui.color(T.contrast_fg(T.SOFT), T.SOFT, True, auto_sel=False))
                elif idx == 2:
                    ui.put(yy, x0, " ◇ 3 ", ui.color(T.contrast_fg(T.CORAL), T.CORAL, True, auto_sel=False))
                else:
                    ui.put(yy, x0, f"  {idx + 1:<4}", ui.color(T.MUTED, bg, True))
                base_disp = (r.get("base_model") or r["model"]) if has_q else r["model"]
                ui.put(yy, x0 + 6, f"{base_disp[:m_w - 1]:<{m_w}}", ui.color(T.LIGHT, bg, True), maxw=max(0, card_r - x0 - 7))
                if has_q:
                    rq = r.get("quant", "")
                    ui.put(yy, q_x, f"{(rq or '—')[:q_w - 1]:<{q_w}}",
                           ui.color(_quant_color(rq), bg, bool(rq)), maxw=max(0, card_r - q_x - 1))
                g = r.get("active_score")
                if g is not None and g_x + 10 < card_r:
                    ui.bar(yy, g_x, 10, g / 100.0, T.score_color(g), bg=bg, gradient=(g >= 50))
                    ui.put(yy, g_x + 11, f"{g:5.1f}", ui.color(T.score_color(g), bg, True), maxw=max(0, card_r - g_x - 12))
                for j, b in enumerate(vis):
                    cx = cols_x + j * cw
                    s = r["scores"].get(b)
                    if s is None or s.value is None:
                        ui.put(yy, cx, "   –", ui.color(T.RULE, bg))
                    elif s.unit == "%":
                        ui.put(yy, cx, f"{s.value:5.1f}", ui.color(T.score_color(s.value), bg, True))
                        if s.n:
                            ui.put(yy, cx + 6, f"{s.n}", ui.color(T.DIM, bg))
                    else:
                        ui.put(yy, cx, f"{s.value:.1f}{'' if s.unit == 'tok/s' else s.unit}", ui.color(T.CYAN, bg, True))
                if yy + 1 < table_y + table_h - 1:
                    extra_bits = [x for x in (r.get("quant") if not has_q else "", r.get("adapter") or "") if x]
                    tag_note = (" · " + " ".join(extra_bits)) if extra_bits else ""
                    ui.put(yy + 1, x0 + 6, f"{r['when']}{tag_note} · {r['runs']} run(s) · {r['n_bench']} benchmarks",
                           ui.color(T.DIM), maxw=max(0, card_r - x0 - 7))
            ui.scrollbar(table_y + 2, w - 3, max(1, table_h - 3), top, rows_vis, len(models))

            if not models:
                msg = "No models match that filter (press / to clear)." if flt else "No gbench results yet. Press 2 to run gbench."
                ui.put(table_y + 3, 5, msg, ui.color(T.MUTED), maxw=max(0, card_r - 6))
            elif preview_h:
                r = models[sel]
                py = table_y + table_h
                pct_scores = [(b, s.value) for b, s in r["scores"].items() if s.unit == "%" and s.value is not None]
                perf_scores = [f"{_short(b)} {s.value:.1f}{'' if s.unit == 'tok/s' else s.unit}"
                               for b, s in r["scores"].items() if s.unit != "%" and s.value is not None]
                r_sc = r.get("active_score")
                if r_sc is not None and leader_g is not None:
                    delta = "★ leader" if sel == 0 else f"{r_sc - leader_g:+.1f} vs #1"
                    g_badge = f"{score_lbl} {r_sc:.1f} · {delta}"
                else:
                    g_badge = "no % scores"
                ui.card(py, 2, preview_h, w - 4, title=f"#{sel + 1} · {r['model']}", color=T.RULE,
                        title_color={0: T.YELLOW, 1: T.CYAN, 2: T.CORAL}.get(sel, T.VIOLET),
                        badge=g_badge, badge_color=T.score_color(r_sc))
                if pct_scores:
                    best = max(pct_scores, key=lambda kv: kv[1])
                    worst = min(pct_scores, key=lambda kv: kv[1])
                    cx = 4
                    cx += ui.put(py + 1, cx, "best ", ui.color(T.DIM))
                    cx += ui.put(py + 1, cx, f"{best[0]} {best[1]:.1f}%", ui.color(T.score_color(best[1]), None, True))
                    cx += ui.put(py + 1, cx, "   ·   lowest ", ui.color(T.DIM))
                    ui.put(py + 1, cx, f"{worst[0]} {worst[1]:.1f}%", ui.color(T.score_color(worst[1]), None, True),
                           maxw=max(0, w - cx - 4))
                if perf_scores:
                    ui.put(py + 2, 4, "perf  " + "  ·  ".join(perf_scores), ui.color(T.CYAN), maxw=max(0, w - 8))
                else:
                    ui.put(py + 2, 4, "press Enter for full benchmark breakdown · R for Markdown/HTML report", ui.color(T.DIM), maxw=max(0, w - 8))

            p = leaderboard.paths(self.s)
            ui.put(h - 3, 3, f"files: {p['md']} · .html · .json", ui.color(T.DIM), maxw=max(0, w - 6))
            ui.footer("Enter breakdown · b base vs LoRA · p pillar · ←→ cols · / filter · c comp · R report · w write · o HTML · q back")
            ui.flush()
            k = ui.key(800)
            if k is None:
                sig = self._results_signature()
                if sig != last_sig:
                    last_sig = sig
                    base_lb = leaderboard.build(R.list_runs(self.s.results_path), comparable)
                    ui.notify("✦ synced updated leaderboard", T.CYAN, 2.0)
                continue
            if k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return
            if k in ("p", "d"):
                pillar_idx = (pillar_idx + 1) % len(pillar_opts)
                sel = top = left = 0
                ui.notify(f"pillar: {pillar_opts[pillar_idx]}", T.CYAN, 1.6)
                continue
            if k == "R":
                md_p, html_p = report.write_report(self.s)
                ui.notify(f"✔ wrote {md_p.name} & {html_p.name}", T.GREEN, 3.0)
                continue
            if k == "/":
                f = ui.edit("Filter leaderboard", flt, hint="matches model, quant or LoRA adapter; empty clears")
                if f is not None:
                    flt = f.lower().strip()
                    sel = top = 0
                continue
            if k == curses.KEY_RIGHT and benches:
                left = min(max(0, len(benches) - 1), left + 1)
            elif k == curses.KEY_LEFT:
                left = max(0, left - 1)
            elif k in (curses.KEY_UP, "k") and models:
                sel = (sel - 1) % len(models)
            elif k in (curses.KEY_DOWN, "j") and models:
                sel = (sel + 1) % len(models)
            elif k == curses.KEY_PPAGE and models:
                sel = max(0, sel - rows_vis)
            elif k == curses.KEY_NPAGE and models:
                sel = min(len(models) - 1, sel + rows_vis)
            elif k in ENTER and models:
                self._model_breakdown(models[sel], lb["benches"], lb["perf"])
            elif k == "b" and models:
                r_sel = models[sel]
                all_r = R.list_runs(self.s.results_path)
                match = next(
                    (
                        run for run in all_r
                        if run.base_model.lower() == (r_sel.get("base_model") or "").lower()
                        and run.quant == (r_sel.get("quant") or "")
                        and (run.adapter or "base") == (r_sel.get("adapter") or "base")
                    ),
                    None,
                )
                if match:
                    self._compare_base_vs_lora(match, all_r)
                else:
                    ui.notify("no backing run found for selected row", T.YELLOW, 2.0)
            elif k == "c":
                comparable = not comparable
                base_lb = leaderboard.build(R.list_runs(self.s.results_path), comparable)
                sel = top = 0
                ui.notify("comparable-only mode " + ("ON" if comparable else "OFF"), T.YELLOW, 1.8)
            elif k == "w":
                leaderboard.write(self.s, comparable, pillar=active_pil)
                ui.notify("✔ wrote leaderboard.md / .html / .json", T.GREEN)
            elif k == "o":
                leaderboard.write(self.s, comparable, pillar=active_pil)
                opener = "open" if sys.platform == "darwin" else "xdg-open"
                with contextlib.suppress(OSError):
                    subprocess.Popen([opener, str(p["html"])], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                ui.notify("opened leaderboard.html in browser", T.CYAN)
