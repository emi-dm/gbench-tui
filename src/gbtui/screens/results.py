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


class ResultsMixin:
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
                    f"{r.model} {r.base_model} {r.quant} {r.adapter} {r.tier} {r.status} "
                    f"{r.headline} {r.id} {r.notes} {' '.join(r.tags)}"
                ).lower()
            ]
            h, w = ui.size()
            self.scr.erase()
            models_n = len({(r.base_model.lower(), r.quant, r.adapter) for r in pool})
            ok_n = sum(1 for r in pool if r.status == "ok")
            arch_n = sum(1 for r in all_runs if r.archived)
            sub = f"{len(pool)} runs · {models_n} variant(s) · {ok_n} ok"
            if arch_n:
                sub += f" · {arch_n} archived" + (" (shown)" if show_archived else "")
            if flt:
                sub += f" · /{flt}"
            rbadge = (f"◉ {len(self.marked)} marked", T.PINK) if self.marked else None
            ui.header("Results", sub, right_badge=rbadge)

            preview_h = 4 if (runs and h >= 18) else 0
            table_y = 3
            table_h = max(4, h - table_y - 2 - preview_h)
            view = max(1, table_h - 3)
            sel = max(0, min(sel, len(runs) - 1)) if runs else 0
            top = _clamp_top(top, sel, view, len(runs))
            card_r = w - 3
            show_q = w >= 96
            m_w = 16 if show_q else 18
            q_w = 9 if show_q else 0
            c_m = 23
            c_q = c_m + m_w
            c_tier = c_q + q_w
            c_st = c_tier + 10
            c_tm = c_st + 10
            c_hl = c_tm + 8

            ui.card(table_y, 2, table_h, w - 4, title="gbench Run History", color=T.RULE, title_color=T.SKY,
                    badge=f"{len(runs)} shown" if flt else str(self.s.results_path), badge_color=T.DIM)
            hdr = f"{'date':<17}{'model':<{m_w}}" + (f"{'quant':<{q_w}}" if show_q else "") + f"{'tier':<10}{'status':<10}{'time':<8}headline"
            ui.put(table_y + 1, 6, hdr, ui.color(T.DIM), maxw=max(0, card_r - 7))
            if not runs:
                msg = "No runs match that filter." if flt else "No gbench runs yet — start one in 2 · Run."
                ui.put(table_y + 2, 6, msg, ui.color(T.MUTED), maxw=max(0, card_r - 7))
            for i in range(view):
                j = top + i
                if j >= len(runs):
                    break
                r = runs[j]
                yy = table_y + 2 + i
                if j == sel:
                    ui.sel_bar(yy, 3, w - 6, T.tier_color(r.tier))
                bg = T.SEL if j == sel else None
                flag = "◉" if r.id in self.marked else ("▣" if r.archived else ("✎" if (r.notes or r.tags) else " "))
                fcol = T.PINK if r.id in self.marked else (T.DIM if r.archived else T.YELLOW)
                ui.put(yy, 4, flag, ui.color(fcol, bg, True))
                ui.put(yy, 6, f"{r.when:<17}", ui.color(T.MUTED, bg), maxw=max(0, card_r - 7))
                m_disp = r.base_model if show_q else r.model_label
                ui.put(yy, c_m, f"{m_disp[:m_w - 1]:<{m_w}}", ui.color(T.LIGHT if j == sel else T.SOFT, bg, j == sel),
                       maxw=max(0, card_r - c_m - 1))
                if show_q:
                    ui.put(yy, c_q, f"{(r.quant or '—')[:q_w - 1]:<{q_w}}",
                           ui.color(_quant_color(r.quant), bg, bool(r.quant)), maxw=max(0, card_r - c_q - 1))
                ui.soft_pill(yy, c_tier, f"{r.tier[:6].upper():<6}", fg=T.tier_color(r.tier), bg=T.BAR_ALT, bold=True)
                s_icon = {"ok": "✔", "failed": "✗", "cancelled": "■"}.get(r.status, "·")
                ui.put(yy, c_st, f"{s_icon} {r.status:<8}", ui.color(T.status_color(r.status), bg), maxw=max(0, card_r - c_st - 1))
                ui.put(yy, c_tm, f"{dur(r.duration) if r.duration else '–':<8}", ui.color(T.DIM, bg), maxw=max(0, card_r - c_tm - 1))
                hroom = max(0, card_r - c_hl - 1)
                htxt = r.headline
                if len(htxt) > hroom and hroom > 2:
                    htxt = htxt[: hroom - 1].rstrip(" ·") + "…"
                ui.segs(yy, c_hl, self._headline_segs(htxt, bg=bg, failed=(r.status == "failed")), maxw=hroom)
            ui.scrollbar(table_y + 2, w - 3, view, top, view, len(runs))

            if preview_h and runs:
                r = runs[sel]
                py = table_y + table_h
                badge_p = ("ARCHIVED · " if r.archived else "") + (f"LoRA: {r.adapter} · " if r.adapter else "") + r.when
                ui.card(py, 2, preview_h, w - 4, title=r.id, color=T.RULE, title_color=T.tier_color(r.tier),
                        badge=badge_p, badge_color=T.DIM)
                ui.segs(py + 1, 4, self._headline_segs(r.headline, failed=(r.status == "failed")), maxw=max(0, w - 8))
                note_line = ""
                if r.tags:
                    note_line += " ".join(f"#{t}" for t in r.tags) + "  "
                if r.notes:
                    note_line += f"✎ {r.notes}"
                ui.put(py + 2, 4, note_line or str(r.path), ui.color(T.YELLOW if note_line else T.DIM), maxw=max(0, w - 8))

            ui.footer("Enter open · d diff · b base/LoRA · o HTML · M merge · S DB/Datasette · W web · m mark · x export · q back")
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
            if k == "/":
                f = ui.edit("Filter runs", flt, hint="matches model, quant, LoRA, tier, status, score or #tags; empty clears")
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
                self.run_detail(runs[sel])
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
            elif k == "b":
                self._compare_base_vs_lora(runs[sel], pool)
            elif k == "n":
                r = runs[sel]
                new_note = ui.edit(f"Note for {r.id}", r.notes, hint="e.g. Q4_K_M + LoRA scale 0.8")
                if new_note is not None:
                    new_tags = ui.edit("Tags (comma or space separated)", ", ".join(r.tags))
                    tags_list = [t.strip().lstrip("#") for t in new_tags.replace(",", " ").split() if t.strip()] if new_tags is not None else r.tags
                    R.save_meta(r, notes=new_note.strip(), tags=tags_list)
                    ui.notify("✔ saved note & tags", T.GREEN, 2.0)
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

    def _compare_base_vs_lora(self, target: R.Run, pool: list[R.Run]):
        """One-key regression diff between a LoRA run and the latest matching base run (or vice versa)."""
        ui = self.ui
        if target.adapter:
            cands = [
                r for r in pool
                if r.id != target.id
                and not r.adapter
                and r.base_model.lower() == target.base_model.lower()
                and (not target.quant or not r.quant or r.quant == target.quant)
            ]
            if not cands:
                ui.message(
                    f"No matching base run found for {target.base_model} ({target.quant or 'any quant'}).\n"
                    "Press d to manually choose any two runs to compare.",
                    title="Base vs LoRA", color=T.YELLOW,
                )
                return
            self.screen_compare(cands[0], target)
        else:
            cands = [
                r for r in pool
                if r.id != target.id
                and r.adapter
                and r.base_model.lower() == target.base_model.lower()
                and (not target.quant or not r.quant or r.quant == target.quant)
            ]
            if not cands:
                ui.message(
                    f"No matching LoRA run found for base {target.base_model} ({target.quant or 'any quant'}).\n"
                    "Press d to manually choose any two runs to compare.",
                    title="Base vs LoRA", color=T.YELLOW,
                )
                return
            other = cands[0] if len(cands) == 1 else ui.choose(
                f"Compare base {target.model_label} against LoRA…",
                [(r, f"{r.adapter} · {r.when}", r.headline) for r in cands],
            )
            if other is not None:
                self.screen_compare(target, other)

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
        ui, sel = self.ui, 0
        while True:
            h, w = ui.size()
            self.scr.erase()
            ad_str = f" · LoRA: {run.adapter}" if run.adapter else ""
            sub = f"{run.model_label} · {run.tier}{ad_str} · {run.when}" + (f" · commit {run.gbench_commit[:8]}" if run.gbench_commit else "")
            ui.header(run.id, sub, right_badge=(run.status.upper(), T.status_color(run.status)))

            scores = run.scores
            sel = max(0, min(sel, len(scores) - 1)) if scores else 0
            box_h = max(6, h - 6)
            ui.card(3, 2, box_h, w - 4, title="gbench Reported Scores (verbatim)", color=T.RULE, title_color=T.CYAN,
                    badge=f"{len(scores)} metric(s)", badge_color=T.DIM)
            ui.put(4, 5, f"{'kind':<10}{'benchmark':<26}{'value':<16}{'n':<8}{'status':<14}scaffold", ui.color(T.DIM), maxw=max(0, w - 9))
            if not scores:
                ui.put(6, 5, "No scores recorded in this run (press l for log).", ui.color(T.MUTED))
            for i, s in enumerate(scores[: max(1, box_h - 3)]):
                yy = 5 + i
                is_sel = i == sel
                if is_sel:
                    ui.sel_bar(yy, 3, w - 6, T.CYAN)
                bg = T.SEL if is_sel else None
                val_s = f"{s.value:.2f}{s.unit}" if isinstance(s.value, float) else (str(s.value) if s.value is not None else "–")
                vcol = T.score_color(s.value) if s.unit == "%" else T.CYAN
                ui.put(yy, 5, f"{s.kind:<10}", ui.color(T.PALE, bg))
                ui.put(yy, 15, f"{s.name[:25]:<26}", ui.color(T.LIGHT if is_sel else T.SOFT, bg, is_sel))
                ui.put(yy, 41, f"{val_s:<16}", ui.color(vcol, bg, True))
                ui.put(yy, 57, f"{str(s.n) if s.n else '–':<8}", ui.color(T.DIM, bg))
                ui.put(yy, 65, f"{(s.status or '–')[:13]:<14}", ui.color(T.status_color(s.status), bg))
                ui.put(yy, 79, s.scaffold_id[:16] or "–", ui.color(T.DIM, bg), maxw=max(0, w - 82))

            ui.footer("Enter traces · f failures · l log · x export · q back")
            ui.flush()
            k = ui.wait_key()
            if k is None or k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return
            if k == "l":
                self.show_log(run)
            elif k == "x":
                self.do_export([run])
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
