"""Results screen: verbatim gbench run history, per-sample traces, notes/tags, archiving, and Compare A vs B."""
from __future__ import annotations

import contextlib
import curses
import datetime as dt
import json
import shutil
import subprocess
import sys

from .. import compare as CMP, db as DB, leaderboard, results as R, results_web, runner
from .. import theme as T
from ..ui import ESC, SIGINT, UI, dur
from .common import ENTER, _clamp_top, _quant_color


def _run_mean_pct(r: R.Run) -> float | None:
    vals = [float(s.value) for s in r.scores if s.unit == "%" and isinstance(s.value, (int, float))]
    return (sum(vals) / len(vals)) if vals else None


def _short_when(when: str) -> str:
    """Compact timestamp (`MM-DD HH:MM`) from `YYYY-MM-DD HH:MM`."""
    s = str(when or "").strip()
    if len(s) >= 16 and s[4:5] == "-":
        return s[5:16]
    return s[:11]


class ResultsMixin:
    def _show_results_help(self) -> None:
        self.ui.message(
            "Navigation & Inspection\n"
            "  ↑↓ / j k   Move selection    PgUp/PgDn  Page scroll\n"
            "  Enter      Open run scores & sample traces\n"
            "  l          View raw gbench log (gbtui.log)\n"
            "  /          Filter by model, quant, tier, status, score or #tags\n\n"
            "Comparison, Oversight & Management\n"
            "  d          Compare A vs B (uses marked pair or picker)\n"
            "  D          Permanently delete highlighted (or marked) run(s)\n"
            "  a / A      Archive/restore run(s) · A toggles archived visibility\n"
            "  v          Toggle valid / ⊘ INVALID annotation (visible to agents)\n"
            "  n          Edit human note & #tags\n"
            "  m / Space  Mark / unmark run for batch diff, merge, export or delete\n"
            "  C          Clean up all failed / cancelled runs\n\n"
            "Outputs & Integrations\n"
            "  o          Generate & open results.html + leaderboard.html\n"
            "  M          Merge 2+ sharded runs (gbench.merge)\n"
            "  S          Sync local + reference runs into SQLite (gbench_results.db)\n"
            "  x          Export highlighted (or marked) runs to JSONL / Parquet\n"
            "  W          Launch official gbench web UI",
            title="Results · Keyboard Shortcuts",
            color=T.SKY,
        )

    def screen_results(self):
        ui, sel, top, flt = self.ui, 0, 0, ""
        show_archived = False
        all_runs = ui.busy("reading gbench results…", lambda: R.list_runs(self.s.results_path, include_archived=True))
        last_sig = self._results_signature()
        while True:
            pool = all_runs if show_archived else [r for r in all_runs if not r.archived]
            runs = [
                r for r in pool
                if not flt or flt in (
                    f"{r.model} {r.base_model} {r.quant} {r.tier} {r.status} "
                    f"{r.headline} {r.id} {r.notes} {' '.join(r.tags)}"
                ).lower()
            ]
            h, w = ui.size()
            self.scr.erase()
            models_n = len({(r.base_model.lower(), r.quant) for r in pool})
            ok_n = sum(1 for r in pool if r.status == "ok")
            fail_n = sum(1 for r in pool if r.status in ("failed", "cancelled"))
            inv_n = sum(1 for r in pool if not r.valid)
            arch_n = sum(1 for r in all_runs if r.archived)
            pct_series = [p for r in reversed(pool) if r.valid and (p := _run_mean_pct(r)) is not None]
            peak_pct = max(pct_series) if pct_series else None

            sub = f"{len(pool)} runs · {models_n} variant(s) · {ok_n} ok"
            if inv_n:
                sub += f" · {inv_n} invalid"
            if arch_n:
                sub += f" · {arch_n} archived" + (" (shown)" if show_archived else "")
            if flt:
                sub += f" · /{flt}"
            rbadge = (
                (f"◉ {len(self.marked)} MARKED", T.PINK)
                if self.marked
                else (f"★ PEAK {peak_pct:.1f}%", T.score_color(peak_pct))
                if peak_pct is not None
                else None
            )
            ui.header("Results", sub, right_badge=rbadge)

            # Top KPI summary strip on tall terminals
            show_kpi = h >= 24 and w >= 72
            kpi_y = 3
            if show_kpi:
                inner_w = w - 4
                gap = 1
                tile_w = max(14, (inner_w - gap * 3) // 4)
                tx = 2
                tiles = [
                    (
                        "RUNS",
                        T.SKY,
                        f"{len(pool)} total",
                        f"✔ {ok_n} ok" + (f" · ✗ {fail_n}" if fail_n else "") + (f" · ⊘ {inv_n}" if inv_n else ""),
                        T.GREEN if fail_n == 0 else T.YELLOW,
                    ),
                    (
                        "PEAK MEAN",
                        T.score_color(peak_pct) if peak_pct is not None else T.MUTED,
                        f"{peak_pct:.1f}%" if peak_pct is not None else "—",
                        "",
                        T.score_color(peak_pct) if peak_pct is not None else T.DIM,
                    ),
                    (
                        "VARIANTS",
                        T.VIOLET,
                        f"{models_n} model(s)",
                        f"▣ {arch_n} archived" + (" (on)" if show_archived and arch_n else ""),
                        T.CYAN if models_n else T.DIM,
                    ),
                    (
                        "FILTER / MARKS",
                        T.PINK if (self.marked or flt) else T.DIM,
                        f"◉ {len(self.marked)} marked" if self.marked else (f"/{flt}" if flt else "All runs"),
                        f"showing {len(runs)}/{len(pool)} · ? keys",
                        T.PINK if self.marked else (T.YELLOW if flt else T.MUTED),
                    ),
                ]
                for idx_t, (lbl, accent, val_s, sub_s, vcol) in enumerate(tiles):
                    tw = (w - 2 - tx) if idx_t == 3 else tile_w
                    ui.card(kpi_y, tx, 3, tw, title=lbl, color=T.RULE, title_color=accent, icon="◈")
                    ui.put(kpi_y + 1, tx + 2, val_s, ui.color(vcol, None, True), maxw=max(0, tw - 4))
                    if idx_t == 1 and pct_series and tw >= 22:
                        sp_w = min(len(pct_series), max(4, tw - len(val_s) - 6))
                        ui.sparkline(kpi_y + 1, tx + len(val_s) + 4, pct_series[-sp_w:], color=T.CYAN)
                    elif sub_s and tw >= len(val_s) + 8:
                        rx_sub = tx + len(val_s) + 3
                        ui.put(kpi_y + 1, rx_sub, sub_s, ui.color(T.DIM), maxw=max(0, tx + tw - rx_sub - 2))
                    tx += tw + gap

            table_y = 6 if show_kpi else 3
            preview_h = (8 if h >= 26 else 6) if (runs and h >= 20) else (4 if (runs and h >= 16) else 0)
            table_h = max(6, h - table_y - 2 - preview_h)
            view = max(1, table_h - 4)
            sel = max(0, min(sel, len(runs) - 1)) if runs else 0
            top = _clamp_top(top, sel, view, len(runs))
            card_r = w - 3

            # Responsive column geometry (generous model width, clean alignment)
            show_q = w >= 94
            show_sc = w >= 82
            show_tm = w >= 110
            q_w = 9 if show_q else 0
            sc_w = 8 if show_sc else 0
            tm_w = 7 if show_tm else 0
            tier_w = 8
            st_w = 8
            fixed_w = 19 + q_w + tier_w + st_w + sc_w + tm_w
            rem_w = max(16, card_r - fixed_w - 2)
            m_w = min(30, max(16, rem_w // 2))
            c_date = 6
            c_m = 19
            c_q = c_m + m_w
            c_tier = c_q + q_w
            c_st = c_tier + tier_w
            c_sc = c_st + st_w
            c_tm = c_sc + sc_w
            c_hl = c_tm + tm_w

            hist_badge = (
                f"{len(runs)} shown · /{flt}"
                if flt
                else (f"{len(runs)} runs · D delete · ? keys")
            )
            ui.card(
                table_y, 2, table_h, w - 4,
                title="gbench Run History",
                color=T.RULE,
                title_color=T.SKY,
                badge=hist_badge,
                badge_color=T.YELLOW if flt else T.DIM,
                icon="≡",
            )
            hdr = (
                f"{'when':<13}"
                f"{'model':<{m_w}}"
                + (f"{'quant':<{q_w}}" if show_q else "")
                + f"{'tier':<{tier_w}}"
                + f"{'status':<{st_w}}"
                + (f"{'mean':<{sc_w}}" if show_sc else "")
                + (f"{'time':<{tm_w}}" if show_tm else "")
                + "headline"
            )
            ui.put(table_y + 1, c_date, hdr, ui.color(T.DIM, None, True), maxw=max(0, card_r - c_date - 1))
            ui.hline(table_y + 2, 3, max(0, w - 6), "─", ui.color(T.RULE_DIM))

            if not runs:
                msg = "No runs match that filter (press / to clear)." if flt else "No gbench runs yet — start one in [2] Run."
                ui.put(table_y + 3, 6, msg, ui.color(T.MUTED), maxw=max(0, card_r - 7))
            for i in range(view):
                j = top + i
                if j >= len(runs):
                    break
                r = runs[j]
                yy = table_y + 3 + i
                is_sel = j == sel
                if is_sel:
                    ui.sel_bar(yy, 3, w - 6, T.RED if not r.valid else T.tier_color(r.tier))
                bg = T.SEL if is_sel else None

                flag = "◉" if r.id in self.marked else ("⊘" if not r.valid else ("▣" if r.archived else ("✎" if (r.notes or r.tags) else " ")))
                fcol = T.PINK if r.id in self.marked else (T.RED if not r.valid else (T.DIM if r.archived else T.YELLOW))
                ui.put(yy, 4, flag, ui.color(fcol, bg, True))
                ui.put(yy, c_date, f"{_short_when(r.when):<13}", ui.color(T.MUTED, bg), maxw=max(0, card_r - c_date - 1))

                m_disp = r.base_model if show_q else r.model_label
                if len(m_disp) >= m_w:
                    m_disp = m_disp[: m_w - 2] + "…"
                m_col = T.DIM if r.archived else (T.LIGHT if is_sel else T.SOFT)
                ui.put(yy, c_m, f"{m_disp:<{m_w}}", ui.color(m_col, bg, is_sel), maxw=max(0, card_r - c_m - 1))

                if show_q:
                    ui.put(
                        yy, c_q, f"{(r.quant or '—')[:q_w - 1]:<{q_w}}",
                        ui.color(_quant_color(r.quant), bg, bool(r.quant)),
                        maxw=max(0, card_r - c_q - 1),
                    )

                ui.put(
                    yy, c_tier, f"{r.tier[:6].upper():<{tier_w}}",
                    ui.color(T.tier_color(r.tier), bg, True),
                    maxw=max(0, card_r - c_tier - 1),
                )

                if not r.valid:
                    st_txt, st_col = "⊘ inv", T.RED
                else:
                    st_txt = {"ok": "✔ ok", "failed": "✗ fail", "cancelled": "■ stop"}.get(r.status, f"· {r.status[:5]}")
                    st_col = T.status_color(r.status)
                ui.put(yy, c_st, f"{st_txt:<{st_w}}", ui.color(st_col, bg, not r.valid or r.status == "failed"), maxw=max(0, card_r - c_st - 1))

                if show_sc:
                    mp = _run_mean_pct(r)
                    if mp is not None:
                        ui.put(yy, c_sc, f"{mp:5.1f}%  ", ui.color(T.score_color(mp), bg, True), maxw=max(0, card_r - c_sc - 1))
                    else:
                        ui.put(yy, c_sc, f"{'—':<8}", ui.color(T.DIM, bg), maxw=max(0, card_r - c_sc - 1))

                if show_tm:
                    ui.put(yy, c_tm, f"{dur(r.duration) if r.duration else '–':<{tm_w}}", ui.color(T.DIM, bg), maxw=max(0, card_r - c_tm - 1))

                hroom = max(0, card_r - c_hl - 1)
                if hroom > 2:
                    htxt = r.headline
                    if len(htxt) > hroom:
                        htxt = htxt[: hroom - 1].rstrip(" ·") + "…"
                    ui.segs(yy, c_hl, self._headline_segs(htxt, bg=bg, failed=(r.status == "failed")), maxw=hroom)
            ui.scrollbar(table_y + 3, w - 3, view, top, view, len(runs))

            # Rich Inspector Card (Split: Left Metadata · Right Verbatim Score Bars)
            if preview_h and runs:
                r = runs[sel]
                py = table_y + table_h
                badge_bits = []
                if not r.valid:
                    badge_bits.append("⊘ INVALID")
                if r.archived:
                    badge_bits.append("▣ ARCHIVED")
                if r.gbench_commit:
                    badge_bits.append(f"gbench@{r.gbench_commit[:8]}")
                badge_bits.append(r.when)
                ui.card(
                    py, 2, preview_h, w - 4,
                    title=r.id,
                    color=T.RED if not r.valid else T.RULE,
                    title_color=T.RED if not r.valid else T.tier_color(r.tier),
                    badge=" · ".join(badge_bits),
                    badge_color=T.RED if not r.valid else T.DIM,
                    icon="◉" if r.id in self.marked else "◆",
                )
                right_panel = w >= 98 and preview_h >= 6
                rx = w - 42
                left_maxw = (rx - 17) if right_panel else max(0, w - 17)

                meta_rows: list[tuple[str, str, object]] = [
                    (
                        "model",
                        f"{r.base_model}" + (f"  [{r.quant}]" if r.quant else "") + f"  ·  {r.tier}  ·  {dur(r.duration) if r.duration else '–'}",
                        T.LIGHT,
                    ),
                ]
                if not r.valid:
                    meta_rows.append(("validity", f"⊘ INVALID — {r.invalid_reason or 'marked invalid (excluded from leaderboard)'}", T.RED))
                else:
                    meta_rows.append(("scores", r.headline or "(no scores recorded)", T.CYAN if r.status == "ok" else T.RED))
                note_parts = []
                if r.tags:
                    note_parts.append(" ".join(f"#{t}" for t in r.tags))
                if r.notes:
                    note_parts.append(f"✎ {r.notes}")
                meta_rows.append(("notes", "  ".join(note_parts) if note_parts else "(none — press n to add note / tags)", T.YELLOW if note_parts else T.DIM))
                meta_rows.append(("path", str(r.path), T.DIM))

                max_meta = max(1, preview_h - (3 if preview_h >= 7 else 2))
                for idx_m, (mk, mv, mcol) in enumerate(meta_rows[:max_meta]):
                    ui.put(py + 1 + idx_m, 4, f"{mk:<9}", ui.color(T.DIM))
                    ui.put(py + 1 + idx_m, 14, mv, ui.color(mcol), maxw=max(0, left_maxw))

                if preview_h >= 7:
                    ui.keyhints(
                        py + preview_h - 2,
                        4,
                        "Enter scores · D delete · d diff · l log · M merge · S SQLite · C cleanup",
                        (rx - 3) if right_panel else (w - 4),
                        bg=None,
                    )

                if right_panel:
                    for row_i in range(1, preview_h - 1):
                        ui.put(py + row_i, rx - 2, "│", ui.color(T.RULE_DIM))
                    ui.put(py + 1, rx, f"◆ Verbatim Scores ({len(r.scores)})", ui.color(T.CYAN, None, True), maxw=max(0, w - rx - 4))
                    sc_slots = max(1, preview_h - 3)
                    if not r.scores:
                        ui.put(py + 2, rx, "No scores yet (press l for log)", ui.color(T.DIM), maxw=max(0, w - rx - 4))
                    else:
                        for si, s in enumerate(r.scores[:sc_slots]):
                            sy = py + 2 + si
                            ui.put(sy, rx, f"{s.name[:14]:<15}", ui.color(T.SOFT))
                            if s.unit == "%" and isinstance(s.value, (int, float)):
                                ui.bar(sy, rx + 15, 11, float(s.value) / 100.0, T.score_color(s.value), gradient=(s.value >= 50))
                                ui.put(sy, rx + 27, f"{s.value:5.1f}%", ui.color(T.score_color(s.value), None, True))
                            else:
                                vs = f"{s.value:.2f}{s.unit}" if isinstance(s.value, float) else f"{s.value}{s.unit}"
                                ui.put(sy, rx + 15, vs, ui.color(T.CYAN, None, True), maxw=max(0, w - rx - 19))

            ui.footer("Enter open · D delete · d diff · v valid · n note · a archive · / filter · m mark · o HTML · ? keys · q back")
            ui.flush()
            k = ui.key(800)
            if k is None:
                sig = self._results_signature()
                if sig != last_sig:
                    last_sig = sig
                    all_runs = R.list_runs(self.s.results_path, include_archived=True)
                    ui.notify("✦ synced updated gbench results", T.CYAN, 2.0)
                continue
            if k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return
            if k == "?":
                self._show_results_help()
                continue
            if k == "/":
                f = ui.edit("Filter runs", flt, hint="matches model, quant, tier, status, score or #tags; empty clears")
                if f is not None:
                    flt = f.lower().strip()
                    sel = top = 0
                continue
            if k == "A":
                show_archived = not show_archived
                sel = top = 0
                ui.notify("showing archived runs" if show_archived else "hiding archived runs", T.CYAN, 1.8)
                continue
            if k == "C":
                all_runs = self._cleanup_runs(all_runs)
                sel = top = 0
                continue
            if k == "M":
                self._merge_marked_shards(all_runs)
                all_runs = R.list_runs(self.s.results_path, include_archived=True)
                sel = top = 0
                continue
            if k == "W":
                self.launch_gbench_web()
                continue
            if k == "o":
                html_p = ui.busy("generating results.html…", lambda: results_web.write(self.s))
                leaderboard.write(self.s)
                opener = "open" if sys.platform == "darwin" else "xdg-open"
                with contextlib.suppress(OSError):
                    subprocess.Popen([opener, str(html_p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                ui.notify(f"opened {html_p.name} in browser", T.CYAN)
                continue
            if k == "S":
                res = ui.busy(
                    "syncing gbench_results.db…",
                    lambda: DB.sync(self.s.results_path, reference_db=self.s.reference_db or None),
                )
                ui.notify(
                    f"✔ SQLite synced ({res['local_runs']} local + {res['reference_runs']} ref runs · {res['scores']} scores)",
                    T.GREEN,
                    3.0,
                )
                continue
            if not runs:
                continue
            if k in (curses.KEY_UP, "k"):
                sel = (sel - 1) % len(runs)
            elif k in (curses.KEY_DOWN, "j"):
                sel = (sel + 1) % len(runs)
            elif k == curses.KEY_NPAGE:
                sel = min(len(runs) - 1, sel + view)
            elif k == curses.KEY_PPAGE:
                sel = max(0, sel - view)
            elif k in ENTER:
                if self.run_detail(runs[sel]) == "deleted":
                    all_runs = R.list_runs(self.s.results_path, include_archived=True)
                    sel = max(0, min(sel, len(all_runs) - 1))
            elif k == "d":
                marked_runs = [r for r in pool if r.id in self.marked]
                if len(marked_runs) == 2:
                    self.screen_compare(marked_runs[0], marked_runs[1])
                else:
                    run_a = runs[sel]
                    others = [(r, f"{r.when} · {r.model_label}", f"{r.tier} · {r.headline}") for r in pool if r.id != run_a.id]
                    if not others:
                        ui.message("Need at least 2 runs to compare A vs B.", title="Compare A vs B", color=T.YELLOW)
                    else:
                        run_b = ui.choose(f"Compare {run_a.model_label} against…", others)
                        if run_b is not None:
                            self.screen_compare(run_a, run_b)
            elif k == "n":
                r = runs[sel]
                new_note = ui.edit(f"Note for {r.id}", r.notes, hint="e.g. Q4_K_M + ctx 32k")
                if new_note is not None:
                    new_tags = ui.edit("Tags (comma or space separated)", ", ".join(r.tags))
                    tags_list = [t.strip().lstrip("#") for t in new_tags.replace(",", " ").split() if t.strip()] if new_tags is not None else r.tags
                    R.save_meta(r, notes=new_note.strip(), tags=tags_list)
                    ui.notify("✔ saved note & tags", T.GREEN, 2.0)
            elif k == "v":
                r = runs[sel]
                if r.valid:
                    reason = ui.edit(f"Mark {r.id} INVALID — reason", r.invalid_reason, hint="visible to agents via `gbt runs --json`")
                    if reason is not None:
                        R.save_meta(r, valid=False, invalid_reason=reason.strip())
                        leaderboard.write(self.s)
                        self.invalidate_cache()
                        ui.notify(f"⊘ marked {r.id} invalid", T.YELLOW, 2.2)
                else:
                    R.save_meta(r, valid=True, invalid_reason="")
                    leaderboard.write(self.s)
                    self.invalidate_cache()
                    ui.notify(f"✔ restored {r.id} as valid", T.GREEN, 2.2)
            elif k == "a":
                targets = [r for r in all_runs if r.id in self.marked] or [runs[sel]]
                new_arch = (not targets[0].archived) if len(targets) == 1 else any(not t.archived for t in targets)
                for t in targets:
                    R.save_meta(t, archived=new_arch)
                    if new_arch and not show_archived:
                        self.marked.discard(t.id)
                leaderboard.write(self.s)
                self.invalidate_cache()
                ui.notify(f"{'archived' if new_arch else 'restored'} {len(targets)} run(s)", T.YELLOW, 2.0)
            elif k in ("m", " "):
                rid = runs[sel].id
                self.marked ^= {rid}
                ui.notify(f"{'◉ marked' if rid in self.marked else 'unmarked'} {rid} ({len(self.marked)} total)", T.PINK, 1.8)
            elif k == "l":
                self.show_log(runs[sel])
            elif k == "x":
                chosen = [r for r in all_runs if r.id in self.marked] or [runs[sel]]
                self.do_export(chosen)
            elif k == "D":
                targets = [r for r in all_runs if r.id in self.marked] or [runs[sel]]
                if ui.confirm(f"Permanently delete {len(targets)} run(s) and their files?"):
                    gone = {t.id for t in targets}
                    for t in targets:
                        shutil.rmtree(t.path, ignore_errors=True)
                        self.marked.discard(t.id)
                    all_runs = [r for r in all_runs if r.id not in gone]
                    sel = max(0, min(sel, len(all_runs) - 1))
                    leaderboard.write(self.s)
                    self.invalidate_cache()
                    ui.notify(f"deleted {len(targets)} run(s)", T.YELLOW)

    def _cleanup_runs(self, all_runs: list) -> list:
        ui = self.ui
        failed = [r for r in all_runs if r.status in ("failed", "cancelled")]
        if not failed:
            ui.message("No failed or cancelled runs to clean up.", title="Cleanup", color=T.GREEN)
            return all_runs
        if not ui.confirm(f"Delete {len(failed)} failed/cancelled run(s)?"):
            return all_runs
        gone = {r.id for r in failed}
        for r in failed:
            shutil.rmtree(r.path, ignore_errors=True)
            self.marked.discard(r.id)
        leaderboard.write(self.s)
        self.invalidate_cache()
        ui.notify(f"cleaned {len(gone)} run(s)", T.YELLOW)
        return [r for r in all_runs if r.id not in gone]

    def _merge_marked_shards(self, all_runs: list[R.Run]):
        """Merge 2+ sharded gbench runs via `gbench.merge.merge_runs`."""
        ui = self.ui
        targets = [r for r in all_runs if r.id in self.marked]
        if len(targets) < 2:
            items = [(r, f"{r.id} ({r.model_label})", r.headline) for r in all_runs]
            picked = self.multi_pick("Select 2+ sharded runs to merge (Space toggles · Enter merges)", items, set())
            if not picked or len(picked) < 2:
                if picked is not None:
                    ui.message("Select at least 2 sharded runs to merge.", title="Merge Shards", color=T.YELLOW)
                return
            targets = picked
        mode = ui.choose(f"Merge {len(targets)} shard runs with gbench.merge", [
            ("dry", "Dry-run verify first (--dry-run)", "validate shards without writing output"),
            ("write", "Merge & write combined run", "creates merged-<timestamp>/ in results folder"),
        ])
        if mode is None:
            return
        out_dir = self.s.results_path / f"merged-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
        dirs = [r.root for r in targets]
        try:
            res = ui.busy(
                f"merging {len(dirs)} shards with gbench…",
                lambda: runner.merge_shards(dirs, out_dir, dry_run=(mode == "dry")),
            )
            if mode == "dry":
                ui.message(f"✔ Shards verified cleanly (dry-run).\n\nDirs: {len(dirs)}\nOutput would be: {out_dir}",
                           title="gbench Merge Dry-Run", color=T.GREEN)
            else:
                self.invalidate_cache()
                leaderboard.write(self.s)
                ui.notify(f"✔ merged {len(dirs)} shards -> {out_dir.name}", T.GREEN, 3.0)
                ui.message(f"✔ Merged {len(dirs)} shards into:\n{res['out_dir']}", title="gbench Merge", color=T.GREEN)
        except Exception as exc:  # noqa: BLE001
            ui.message(f"gbench shard merge failed:\n\n{exc}", title="gbench Merge", color=T.RED)

    def show_log(self, run: R.Run):
        p = run.path / "gbtui.log"
        if not p.is_file():
            self.ui.message("No gbtui.log recorded for this run.", color=T.YELLOW)
            return
        lines = [self._log_segs(ln) for ln in p.read_text(encoding="utf-8", errors="replace").splitlines()]
        self.ui.pager(f"Log · {run.id}", lines, sub=str(p))

    def run_detail(self, run: R.Run):
        ui, sel, top = self.ui, 0, 0
        while True:
            h, w = ui.size()
            self.scr.erase()
            sub = (
                f"{run.model_label} · {run.tier} · {run.when}"
                + (f" · {dur(run.duration)}" if run.duration else "")
                + (f" · gbench@{run.gbench_commit[:8]}" if run.gbench_commit else "")
            )
            rbadge = (
                ("⊘ INVALID", T.RED)
                if not run.valid
                else (run.status.upper(), T.status_color(run.status))
            )
            ui.header(run.id, sub, right_badge=rbadge)

            # Summary card on top
            sum_h = 4 if h >= 18 else 0
            if sum_h:
                mp = _run_mean_pct(run)
                s_badge = f"MEAN {mp:.1f}%" if mp is not None else f"{len(run.scores)} metric(s)"
                ui.card(
                    3, 2, sum_h, w - 4,
                    title=f"{run.base_model}" + (f" [{run.quant}]" if run.quant else ""),
                    color=T.RED if not run.valid else T.RULE,
                    title_color=T.RED if not run.valid else T.tier_color(run.tier),
                    badge=s_badge,
                    badge_color=T.score_color(mp) if mp is not None else T.DIM,
                    icon="◆",
                )
                if not run.valid:
                    ui.put(4, 4, f"⊘ INVALID: {run.invalid_reason or 'marked invalid'}", ui.color(T.RED, None, True), maxw=max(0, w - 8))
                else:
                    ui.segs(4, 4, self._headline_segs(run.headline, failed=(run.status == "failed")), maxw=max(0, w - 8))
                meta_l = ""
                if run.tags:
                    meta_l += " ".join(f"#{t}" for t in run.tags) + "  "
                if run.notes:
                    meta_l += f"✎ {run.notes}  "
                meta_l += str(run.path)
                ui.put(5, 4, meta_l, ui.color(T.YELLOW if (run.tags or run.notes) else T.DIM), maxw=max(0, w - 8))

            scores = run.scores
            box_y = 3 + sum_h
            box_h = max(6, h - box_y - 2)
            view = max(1, box_h - 4)
            sel = max(0, min(sel, len(scores) - 1)) if scores else 0
            top = _clamp_top(top, sel, view, len(scores))
            show_bar = w >= 94
            bar_w = 14 if show_bar else 0

            ui.card(
                box_y, 2, box_h, w - 4,
                title="gbench Reported Scores (verbatim)",
                color=T.RULE,
                title_color=T.CYAN,
                badge=f"{len(scores)} metric(s)",
                badge_color=T.DIM,
                icon="∑",
            )
            c_kind = 5
            c_name = 14
            c_bar = 38
            c_val = c_bar + bar_w
            c_n = c_val + 12
            c_st = c_n + 8
            c_scaf = c_st + 12
            hdr = (
                f"{'kind':<9}{'benchmark':<24}"
                + (f"{'score':<{bar_w}}" if show_bar else "")
                + f"{'value':<12}{'n':<8}{'status':<12}scaffold"
            )
            ui.put(box_y + 1, c_kind, hdr, ui.color(T.DIM, None, True), maxw=max(0, w - 9))
            ui.hline(box_y + 2, 3, max(0, w - 6), "─", ui.color(T.RULE_DIM))
            if not scores:
                ui.put(box_y + 3, 5, "No scores recorded in this run (press l for log).", ui.color(T.MUTED))
            for i in range(view):
                j = top + i
                if j >= len(scores):
                    break
                s = scores[j]
                yy = box_y + 3 + i
                is_sel = j == sel
                if is_sel:
                    ui.sel_bar(yy, 3, w - 6, T.CYAN)
                bg = T.SEL if is_sel else None
                val_s = f"{s.value:.2f}{s.unit}" if isinstance(s.value, float) else (str(s.value) if s.value is not None else "–")
                vcol = T.score_color(s.value) if s.unit == "%" else T.CYAN
                ui.put(yy, c_kind, f"{s.kind[:8]:<9}", ui.color(T.PALE, bg))
                ui.put(yy, c_name, f"{s.name[:23]:<24}", ui.color(T.LIGHT if is_sel else T.SOFT, bg, is_sel))
                if show_bar:
                    if s.unit == "%" and isinstance(s.value, (int, float)):
                        ui.bar(yy, c_bar, 12, float(s.value) / 100.0, vcol, bg=bg, gradient=(s.value >= 50))
                    else:
                        ui.put(yy, c_bar, "·" * 12, ui.color(T.RULE_DIM, bg))
                ui.put(yy, c_val, f"{val_s:<12}", ui.color(vcol, bg, True))
                ui.put(yy, c_n, f"{str(s.n) if s.n else '–':<8}", ui.color(T.DIM, bg))
                ui.put(yy, c_st, f"{(s.status or '–')[:11]:<12}", ui.color(T.status_color(s.status), bg))
                ui.put(yy, c_scaf, s.scaffold_id[:16] or "–", ui.color(T.DIM, bg), maxw=max(0, w - c_scaf - 4))
            ui.scrollbar(box_y + 3, w - 3, view, top, view, len(scores))

            ui.footer("Enter traces · f failures · l log · n note · v valid · D delete · x export · q back")
            ui.flush()
            k = ui.wait_key()
            if k is None or k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return None
            if k == "l":
                self.show_log(run)
            elif k == "x":
                self.do_export([run])
            elif k == "n":
                new_note = ui.edit(f"Note for {run.id}", run.notes, hint="e.g. Q4_K_M + ctx 32k")
                if new_note is not None:
                    new_tags = ui.edit("Tags (comma or space separated)", ", ".join(run.tags))
                    tags_list = [t.strip().lstrip("#") for t in new_tags.replace(",", " ").split() if t.strip()] if new_tags is not None else run.tags
                    R.save_meta(run, notes=new_note.strip(), tags=tags_list)
                    ui.notify("✔ saved note & tags", T.GREEN, 2.0)
            elif k == "v":
                if run.valid:
                    reason = ui.edit(f"Mark {run.id} INVALID — reason", run.invalid_reason, hint="visible to agents via `gbt runs --json`")
                    if reason is not None:
                        R.save_meta(run, valid=False, invalid_reason=reason.strip())
                        leaderboard.write(self.s)
                        self.invalidate_cache()
                        ui.notify(f"⊘ marked {run.id} invalid", T.YELLOW, 2.2)
                else:
                    R.save_meta(run, valid=True, invalid_reason="")
                    leaderboard.write(self.s)
                    self.invalidate_cache()
                    ui.notify(f"✔ restored {run.id} as valid", T.GREEN, 2.2)
            elif k == "D":
                if ui.confirm(f"Permanently delete {run.id} and its files?"):
                    shutil.rmtree(run.path, ignore_errors=True)
                    self.marked.discard(run.id)
                    leaderboard.write(self.s)
                    self.invalidate_cache()
                    ui.notify(f"deleted {run.id}", T.YELLOW)
                    return "deleted"
            elif not scores:
                continue
            elif k in (curses.KEY_UP, "k"):
                sel = (sel - 1) % len(scores)
            elif k in (curses.KEY_DOWN, "j"):
                sel = (sel + 1) % len(scores)
            elif k in ENTER:
                self.samples(run, scores[sel], failures=False)
            elif k == "f":
                self.samples(run, scores[sel], failures=True)

    def samples(self, run: R.Run, score: R.Score, failures: bool):
        all_its = R.samples(run, suite_name=score.name)
        if not all_its:
            self.ui.message("No sample traces found for this benchmark.", color=T.YELLOW)
            return
        ui, sel, top = self.ui, 0, 0
        flt_mode = "failed" if failures else "all"   # all | failed | passed
        query = ""
        while True:
            its = [
                it for it in all_its
                if (flt_mode == "all" or (flt_mode == "failed" and it.get("passed") is False) or (flt_mode == "passed" and it.get("passed") is True))
                and (
                    not query
                    or query in (
                        f"{it.get('idx')} {it.get('sample_key', '')} {it.get('category', '')} "
                        f"{it.get('score_detail', '')} {it.get('prompt', '')} {it.get('response', '')} {it.get('error', '')}"
                    ).lower()
                )
            ]
            h, w = ui.size()
            self.scr.erase()
            n_pass = sum(1 for x in all_its if x.get("passed") is True)
            n_fail = sum(1 for x in all_its if x.get("passed") is False)
            mode_lbl = {"all": f"ALL ({len(all_its)})", "failed": f"FAILURES ({n_fail})", "passed": f"PASSED ({n_pass})"}[flt_mode]
            mode_col = {"all": T.CYAN, "failed": T.RED, "passed": T.GREEN}[flt_mode]
            sub = f"{run.id} · ✔ {n_pass} / ✗ {n_fail}" + (f" · filter: '{query}'" if query else "")
            ui.header(f"Traces · {score.name}", sub, right_badge=(mode_lbl, mode_col))

            preview_h = 8 if (h >= 24 and its) else 0
            list_y = 3
            list_h = max(5, h - list_y - preview_h - 3)
            view = max(1, list_h - 2)
            sel = max(0, min(sel, len(its) - 1)) if its else 0
            top = _clamp_top(top, sel, view, len(its))

            ui.card(
                list_y, 2, list_h, w - 4,
                title=f"Samples ({len(its)} shown)",
                color=T.RULE,
                title_color=T.CYAN,
                badge="Enter inspect · f filter · / search",
                badge_color=T.DIM,
            )
            if not its:
                ui.put(list_y + 2, 5, "No traces match this filter. Press f to switch All/Failed/Passed or / to clear search.", ui.color(T.MUTED), maxw=max(0, w - 10))
            for i in range(view):
                j = top + i
                if j >= len(its):
                    break
                it = its[j]
                yy = list_y + 1 + i
                is_sel = j == sel
                if is_sel:
                    ui.sel_bar(yy, 3, w - 6, T.GREEN if it.get("passed") else (T.RED if it.get("passed") is False else T.CYAN))
                bg = T.SEL if is_sel else None
                mark = "✔" if it.get("passed") is True else ("✗" if it.get("passed") is False else "·")
                mcol = T.GREEN if it.get("passed") is True else (T.RED if it.get("passed") is False else T.DIM)
                ui.put(yy, 4, f"{mark} #{str(it['idx']):<5}", ui.color(mcol, bg, True))
                cat_s = (it.get("category") or it.get("sample_key") or "")[:15]
                col_x = 13
                if cat_s and w >= 88:
                    ui.put(yy, col_x, f"{cat_s:<16}", ui.color(T.PALE, bg))
                    col_x += 16
                meta_s = ""
                if it.get("completion_tokens") and w >= 100:
                    tps = f" · {it['decode_tok_s']:.0f}t/s" if isinstance(it.get("decode_tok_s"), (int, float)) else ""
                    meta_s = f"{it['completion_tokens']}tok{tps}"
                prompt_1l = " ".join((it.get("prompt") or it.get("score_detail") or "(empty)").split())
                max_p = max(8, w - col_x - len(meta_s) - 6)
                ui.put(yy, col_x, prompt_1l, ui.color(T.LIGHT if is_sel else T.SOFT, bg), maxw=max_p)
                if meta_s:
                    ui.put(yy, max(col_x + 4, w - len(meta_s) - 4), meta_s, ui.color(T.DIM, bg))
            ui.scrollbar(list_y + 1, w - 3, view, top, view, len(its))

            # Live Preview Pane for highlighted trace
            if preview_h and its:
                it = its[sel]
                py = list_y + list_h + 1
                v_txt = "✔ PASS" if it.get("passed") is True else ("✗ FAIL" if it.get("passed") is False else "· N/A")
                v_col = T.GREEN if it.get("passed") is True else (T.RED if it.get("passed") is False else T.DIM)
                detail_s = it.get("score_detail") or it.get("error") or it.get("status") or ""
                ui.card(
                    py, 2, preview_h, w - 4,
                    title=f"Preview #{it['idx']}" + (f" · {it['category']}" if it.get("category") else ""),
                    color=v_col,
                    title_color=v_col,
                    badge=f"{v_txt}" + (f" · {detail_s[:36]}" if detail_s else ""),
                    badge_color=v_col,
                )
                p_prev = " ".join((it.get("prompt") or "(no prompt)").split())
                r_prev = " ".join((it.get("response") or "(no response)").split())
                g_prev = " ".join((it.get("gold") or "").split())
                row_y = py + 1
                for lbl, txt, lcol in (("Prompt  ", p_prev, T.CYAN), ("Response", r_prev, T.PINK), ("Gold    ", g_prev, T.GREEN)):
                    if not txt or row_y >= py + preview_h - 1:
                        continue
                    ui.put(row_y, 4, lbl, ui.color(lcol, None, True))
                    ui.put(row_y, 14, txt, ui.color(T.SOFT), maxw=max(0, w - 18))
                    row_y += 1
                    if row_y < py + preview_h - 1 and len(txt) > max(20, w - 18):
                        ui.put(row_y, 14, txt[max(20, w - 18):], ui.color(T.MUTED), maxw=max(0, w - 18))
                        row_y += 1

            ui.footer("↑↓ move · Enter full inspector (n/p prev/next) · f all/fail/pass · / search · q back")
            ui.flush()
            k = ui.wait_key()
            if k is None or k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return
            if k == "f":
                flt_mode = {"all": "failed", "failed": "passed", "passed": "all"}[flt_mode]
                sel = top = 0
            elif k == "/":
                v = ui.edit("Search traces (prompt / response / category / error)", query, hint="empty clears search")
                if v is not None:
                    query = v.strip().lower()
                    sel = top = 0
            elif not its:
                continue
            elif k in (curses.KEY_UP, "k"):
                sel = (sel - 1) % len(its)
            elif k in (curses.KEY_DOWN, "j"):
                sel = (sel + 1) % len(its)
            elif k == curses.KEY_PPAGE:
                sel = max(0, sel - view)
            elif k == curses.KEY_NPAGE:
                sel = min(len(its) - 1, sel + view)
            elif k in ENTER:
                sel = self._show_trace(its, sel)

    def _show_trace(self, its: list[dict], idx: int = 0) -> int:
        """Full-screen comfortable trace inspector with direct ←/→ (p/n) navigation between samples."""
        ui = self.ui
        cur = max(0, min(idx, len(its) - 1))
        top = 0
        show_json = False

        def build_lines(it: dict, w: int) -> list:
            c = ui.color
            lines = []
            sections = [
                ("Prompt / Messages", it.get("prompt") or "", T.CYAN, T.LIGHT),
                ("Reasoning / <think>", it.get("reasoning") or "", T.VIOLET, T.PALE),
                ("Model Response", it.get("response") or "", T.PINK, T.SOFT),
                ("Tool Calls", json.dumps(it.get("tool_calls"), indent=2, ensure_ascii=False) if it.get("tool_calls") else "", T.YELLOW, T.SOFT),
                ("Expected / Gold", it.get("gold") or "", T.GREEN, T.GREEN),
                ("Score Detail", it.get("score_detail") or "", T.SKY, T.SOFT),
                ("Error", it.get("error") or "", T.RED, T.RED),
            ]
            for label, txt, hcol, bcol in sections:
                if not txt:
                    continue
                lines.append([(f"━━ ◆ {label} ", c(hcol, None, True)), ("━" * max(4, w - len(label) - 8), c(T.RULE_DIM))])
                for raw_ln in txt.splitlines() or [""]:
                    for wrapped in (UI.wrap(raw_ln, max(20, w - 4)) if raw_ln else [""]):
                        lines.append([(f"  {wrapped}", c(bcol))])
                lines.append([("", 0)])
            if show_json:
                lines.append([("━━ ◆ Raw gbench trace JSON ", c(T.DIM, None, True)), ("━" * max(4, w - 30), c(T.RULE_DIM))])
                for ln in json.dumps(it.get("raw") or {}, indent=2, ensure_ascii=False, default=str).splitlines()[:120]:
                    lines.append([(f"  {ln}", c(T.DIM))])
            return lines

        while True:
            it = its[cur]
            h, w = ui.size()
            self.scr.erase()
            v_txt = "✔ PASS" if it.get("passed") is True else ("✗ FAIL" if it.get("passed") is False else "· N/A")
            v_col = T.GREEN if it.get("passed") is True else (T.RED if it.get("passed") is False else T.DIM)
            ui.header(
                f"Trace {cur + 1}/{len(its)} · {it['suite']} #{it['idx']}",
                it.get("sample_key") or it.get("category") or "",
                right_badge=(v_txt, v_col),
            )

            # Compact Telemetry Meta Strip
            meta_y = 3
            meta_h = 3
            meta_parts = []
            if it.get("category"):
                meta_parts.append(f"category: {it['category']}")
            if it.get("score_detail"):
                meta_parts.append(it["score_detail"])
            if it.get("completion_tokens"):
                meta_parts.append(f"{it['completion_tokens']} tok")
            if isinstance(it.get("decode_tok_s"), (int, float)):
                meta_parts.append(f"{it['decode_tok_s']:.1f} tok/s")
            if it.get("finish_reason"):
                meta_parts.append(f"finish: {it['finish_reason']}")
            ui.card(meta_y, 2, meta_h, w - 4, title="Sample Metadata", color=v_col, title_color=v_col,
                    badge="JSON ON" if show_json else "J raw JSON", badge_color=T.DIM)
            ui.put(meta_y + 1, 4, "  ·  ".join(meta_parts) or "verbatim gbench trace", ui.color(T.SOFT), maxw=max(0, w - 8))

            body_y = meta_y + meta_h + 1
            body_h = max(5, h - body_y - 2)
            view = max(1, body_h - 2)
            lines = build_lines(it, max(24, w - 8))
            max_top = max(0, len(lines) - view)
            top = max(0, min(top, max_top))
            ui.card(body_y, 2, body_h, w - 4, title="Prompt, Reasoning & Response", color=T.RULE, title_color=T.CYAN,
                    badge=f"line {top + 1}/{max(1, len(lines))}", badge_color=T.DIM)
            for i in range(view):
                j = top + i
                if j >= len(lines):
                    break
                ui.segs(body_y + 1 + i, 4, lines[j], maxw=max(0, w - 8))
            ui.scrollbar(body_y + 1, w - 3, view, top, view, len(lines))

            ui.footer("↑↓/PgUp/PgDn scroll · ←/→ or p/n prev/next trace · J toggle raw JSON · g/G top/end · q back")
            ui.flush()
            k = ui.wait_key()
            if k is None or k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return cur
            if k in (curses.KEY_UP, "k"):
                top = max(0, top - 1)
            elif k in (curses.KEY_DOWN, "j"):
                top = min(max_top, top + 1)
            elif k == curses.KEY_PPAGE:
                top = max(0, top - view)
            elif k == curses.KEY_NPAGE:
                top = min(max_top, top + view)
            elif k in ("g", curses.KEY_HOME):
                top = 0
            elif k in ("G", curses.KEY_END):
                top = max_top
            elif k in (curses.KEY_RIGHT, "n"):
                cur = (cur + 1) % len(its)
                top = 0
            elif k in (curses.KEY_LEFT, "p"):
                cur = (cur - 1) % len(its)
                top = 0
            elif k == "J":
                show_json = not show_json

    def screen_compare(self, run_a: R.Run, run_b: R.Run):
        cmp_res = self.ui.busy(
            "comparing runs with gbench…",
            lambda: CMP.compare_runs(run_a, run_b, results_dir=self.s.results_path),
        )
        c = self.ui.color
        comp_str = "YES" if cmp_res.comparable is True else ("NO" if cmp_res.comparable is False else "unknown")
        divs = ", ".join(cmp_res.divergences) if cmp_res.divergences else "none"
        lines = [
            [("Run A      ", c(T.DIM)), (f"{run_a.id} ({run_a.model_label})", c(T.CYAN, None, True))],
            [("Run B      ", c(T.DIM)), (f"{run_b.id} ({run_b.model_label})", c(T.PINK, None, True))],
            [("Comparable ", c(T.DIM)), (comp_str, c(T.GREEN if cmp_res.comparable else T.YELLOW, None, True)),
             (f"  · scaffolds: {', '.join(cmp_res.scaffold_ids) or '–'} · divergences: {divs}", c(T.MUTED))],
            [("", 0)],
            [("◆ gbench Metrics Diff (B − A)", c(T.VIOLET, None, True))],
            [(f"  {'benchmark':<26}{'Run A':>12}{'Run B':>12}{'delta':>12}", c(T.DIM))],
        ]
        for b in cmp_res.benchmarks:
            sa = f"{b.a:.2f}{b.unit}" if b.a is not None else "–"
            sb = f"{b.b:.2f}{b.unit}" if b.b is not None else "–"
            sd = f"{b.delta:+.2f}{b.unit}" if b.delta is not None else "–"
            dcol = T.GREEN if (b.delta is not None and b.delta > 0) else (T.RED if (b.delta is not None and b.delta < 0) else T.MUTED)
            lines.append([(f"  {b.name[:25]:<26}", c(T.SOFT)), (f"{sa:>12}", c(T.CYAN)), (f"{sb:>12}", c(T.PINK)), (f"{sd:>12}", c(dcol, None, True))])

        if cmp_res.matched_samples:
            lines += [
                [("", 0)],
                [("◆ Sample-Level Verdicts", c(T.YELLOW, None, True))],
                [(f"  matched: {cmp_res.matched_samples} · both pass: {cmp_res.both_pass} · both fail: {cmp_res.both_fail} · "
                  f"improved (A✗→B✔): {len(cmp_res.improvements)} · regressed (A✔→B✗): {len(cmp_res.regressions)}", c(T.SOFT))],
            ]
        self.ui.pager("Compare A vs B (gbench)", lines, sub=f"{run_a.model_label} vs {run_b.model_label}")
