"""Harness Lens TUI screens: browse 47 verified coding-agent harnesses, compare 2 side-by-side across
all 10 Harness Lens dimensions, and run pre-run compatibility checks (`gbench` × Harness × Endpoint).
"""
from __future__ import annotations

import contextlib
import curses
import subprocess
import sys

from .. import config, harness_lens as HL
from .. import theme as T
from ..ui import ESC, SIGINT, UI
from .common import ENTER, _clamp_top


class HarnessLensMixin:
    def open_harness_lens_space(self):
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        opened = False
        with contextlib.suppress(OSError):
            subprocess.Popen([opener, HL.SPACE_URL], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            opened = True
        if opened:
            self.ui.notify("✔ opened harness-hub/harness-lens in browser", T.GREEN, 3.0)
        else:
            self.ui.message(f"Harness Lens Space:\n\n{HL.SPACE_URL}", title="Harness Lens", color=T.CYAN)

    def screen_harness_lens(self, focus_id: str | None = None):
        """Interactive Harness Lens browser with live HF Space sync (`S`) and Side-by-Side compare (`c`)."""
        ui = self.ui
        if focus_id:
            self.show_harness_detail(focus_id)
            return

        harnesses = HL.list_harnesses(sync_remote=False)
        ep_harnesses = {HL.resolve_harness_id(e) for e in self.s.endpoints} - {""}
        sel, top, flt = 0, 0, ""

        while True:
            vis = [
                x for x in harnesses
                if not flt or flt in f"{x['id']} {x['name']} {x['vendor']} {x['language']} {x['tagline']}".lower()
            ]
            # Sort harnesses targeted by saved endpoints first, then cached, then alphabetical
            vis.sort(key=lambda x: (x["id"] not in ep_harnesses, not x["cached"], x["id"]))
            h, w = ui.size()
            self.scr.erase()
            ui.header(
                "Harness Lens (harness-hub)",
                f"{len(harnesses)} harnesses · verified system prompts, tools, compaction & permissions",
                right_badge=(f"★ {len(ep_harnesses)} in endpoints" if ep_harnesses else "HF Space", T.PINK if ep_harnesses else T.CYAN),
            )

            preview_h = 6 if (h >= 22 and vis) else 0
            list_y = 3
            list_h = max(5, h - list_y - preview_h - 3)
            view = max(1, list_h - 2)
            sel = max(0, min(sel, len(vis) - 1)) if vis else 0
            top = _clamp_top(top, sel, view, len(vis))

            ui.card(
                list_y, 2, list_h, w - 4,
                title="Coding-Agent Harnesses" + (f" (filter: '{flt}')" if flt else ""),
                color=T.RULE,
                title_color=T.CYAN,
                badge="S sync 47 from HF Space",
                badge_color=T.DIM,
                icon="◈",
            )
            if not vis:
                ui.put(list_y + 2, 5, "No harnesses match filter. Press / to clear or S to sync all 47 from HF Space.", ui.color(T.MUTED), maxw=max(0, w - 10))
            for i in range(view):
                j = top + i
                if j >= len(vis):
                    break
                x = vis[j]
                yy = list_y + 1 + i
                is_sel = j == sel
                if is_sel:
                    ui.sel_bar(yy, 3, w - 6, T.PINK if x["id"] in ep_harnesses else T.CYAN)
                bg = T.SEL if is_sel else None
                star = "★" if x["id"] in ep_harnesses else ("●" if x["cached"] else "○")
                scol = T.PINK if x["id"] in ep_harnesses else (T.GREEN if x["cached"] else T.DIM)
                ui.put(yy, 4, star, ui.color(scol, bg, is_sel or x["id"] in ep_harnesses))
                ui.put(yy, 6, f"{x['id'][:22]:<23}", ui.color(T.LIGHT if is_sel else T.SOFT, bg, is_sel))
                ui.put(yy, 29, f"{(x['language'] or '–')[:11]:<12}", ui.color(T.PALE, bg))
                ui.put(yy, 41, x["tagline"] or x["name"], ui.color(T.MUTED, bg), maxw=max(0, w - 45))
            ui.scrollbar(list_y + 1, w - 3, view, top, view, len(vis))

            if preview_h and vis:
                cur = vis[sel]
                py = list_y + list_h + 1
                ui.card(
                    py, 2, preview_h, w - 4,
                    title=f"{cur['name']} ({cur['id']})",
                    color=T.PINK if cur["id"] in ep_harnesses else T.RULE,
                    title_color=T.PINK if cur["id"] in ep_harnesses else T.CYAN,
                    badge=cur["language"] or ("cached" if cur["cached"] else "remote HF"),
                    badge_color=T.CYAN,
                )
                ui.put(py + 1, 4, cur["tagline"], ui.color(T.SOFT), maxw=max(0, w - 8))
                if cur.get("tools_headline"):
                    ui.put(py + 2, 4, "Tools: ", ui.color(T.DIM))
                    ui.put(py + 2, 11, cur["tools_headline"], ui.color(T.PALE), maxw=max(0, w - 15))
                ui.put(py + 3, 4, "Source: harness-hub/harness-lens (Enter = all 10 verified dimensions · c = side-by-side compare)", ui.color(T.DIM), maxw=max(0, w - 8))

            ui.footer("Enter inspect · c compare 2 side-by-side · S sync 47 from HF · / filter · o open HF Space · q back")
            ui.flush()
            k = ui.wait_key()
            if k is None or k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return
            if k == "S":
                harnesses = ui.busy("syncing harness index from huggingface.co/spaces/harness-hub/harness-lens…", lambda: HL.list_harnesses(sync_remote=True))
                ui.notify(f"✔ synced {len(harnesses)} harnesses from Harness Lens", T.GREEN, 3.0)
            elif k == "/":
                v = ui.edit("Filter harnesses", flt, hint="empty clears filter")
                if v is not None:
                    flt = v.strip().lower()
                    sel = top = 0
            elif k == "o":
                self.open_harness_lens_space()
            elif not vis:
                continue
            elif k in (curses.KEY_UP, "k"):
                sel = (sel - 1) % len(vis)
            elif k in (curses.KEY_DOWN, "j"):
                sel = (sel + 1) % len(vis)
            elif k == curses.KEY_PPAGE:
                sel = max(0, sel - view)
            elif k == curses.KEY_NPAGE:
                sel = min(len(vis) - 1, sel + view)
            elif k in ENTER:
                self.show_harness_detail(vis[sel]["id"])
                harnesses = HL.list_harnesses(sync_remote=False)
            elif k == "c":
                id_a = vis[sel]["id"]
                other_items = [(x["id"], f"{x['id']} ({x['name']})", x["tagline"][:60]) for x in vis if x["id"] != id_a]
                if not other_items:
                    continue
                id_b = ui.choose(f"Compare '{id_a}' side-by-side with…", other_items)
                if id_b:
                    self.screen_harness_compare(id_a, id_b)
                    harnesses = HL.list_harnesses(sync_remote=False)

    def show_harness_detail(self, hid: str):
        """Interactive split-pane Harness Lens profile: Hero card + 10-dimension navigator + structured inspector."""
        ui = self.ui
        prof = ui.busy(f"loading Harness Lens profile for {hid}…", HL.load_harness, hid)
        if not prof:
            ui.message(f"Could not load harness '{hid}' from cache or HF Space.", title="Harness Lens", color=T.RED)
            return

        dim_icons = {
            "system_prompt": ("✦", T.CYAN),
            "tools": ("⚙", T.YELLOW),
            "edit_format": ("✎", T.GREEN),
            "agent_loop": ("↻", T.SKY),
            "compaction": ("▤", T.VIOLET),
            "subagents": ("⊞", T.PINK),
            "permissions": ("◈", T.CORAL),
            "instructions_memory": ("◇", T.PALE),
            "extensibility": ("❖", T.CYAN),
            "providers": ("☁", T.GREEN),
        }
        dim_list = list(HL.DIMENSIONS)
        sel = 0
        scroll = 0
        matched_eps = [e.name for e in self.s.endpoints if HL.resolve_harness_id(e) == prof["id"]]

        def _fmt_field_val(v) -> str:
            if isinstance(v, bool):
                return "yes" if v else "no"
            if isinstance(v, list):
                return ", ".join(str(x) for x in v[:6]) + ("…" if len(v) > 6 else "")
            if isinstance(v, dict):
                return ", ".join(f"{k}={val}" for k, val in list(v.items())[:4])
            return str(v)

        while True:
            h, w = ui.size()
            self.scr.erase()
            dims = prof.get("dimensions") or {}
            cur_key, cur_label = dim_list[sel]
            cur_dim = dims.get(cur_key) or {}
            cur_icon, cur_col = dim_icons.get(cur_key, ("◆", T.CYAN))

            ui.header(
                f"Harness Lens · {prof['name']}",
                f"{prof.get('vendor') or prof['id']} · verified snapshot {prof.get('snapshot_date') or 'live'}",
                right_badge=(f"★ {len(matched_eps)} endpoint(s)" if matched_eps else (prof.get("language") or "harness"), T.PINK if matched_eps else T.CYAN),
            )

            # 1. Hero Identity Banner Card
            hy = 3
            hero_h = 5
            ui.card(
                hy, 2, hero_h, w - 4,
                title=f"{prof['name']} ({prof['id']})",
                color=T.PINK if matched_eps else T.CYAN,
                title_color=T.LIGHT,
                badge=prof.get("ref") or "latest",
                badge_color=T.GREEN,
                icon="◫",
            )
            px = 4
            if prof.get("language"):
                px += ui.pill(hy + 1, px, prof["language"], fg=T.INK, bg=T.CYAN, bold=True) + 1
            if prof.get("license"):
                px += ui.soft_pill(hy + 1, px, prof["license"], fg=T.YELLOW, bg=T.BAR_ALT, bold=True) + 1
            if prof.get("repo"):
                px += ui.soft_pill(hy + 1, px, f"repo: {prof['repo']}", fg=T.PALE, bg=T.BAR_ALT, bold=False) + 1
            surfs = prof.get("surfaces") or []
            if surfs and px + 18 < w - 4:
                px += ui.soft_pill(hy + 1, px, " · ".join(str(s) for s in surfs[:4]), fg=T.VIOLET, bg=T.BAR_ALT, bold=False) + 1
            if matched_eps and px + 18 < w - 4:
                ui.soft_pill(hy + 1, px, f"★ {', '.join(matched_eps[:2])}", fg=T.PINK, bg=T.BAR_ALT, bold=True)

            tagline = prof.get("tagline") or ""
            ui.put(hy + 2, 4, tagline, ui.color(T.SOFT), maxw=max(0, w - 8))
            if len(tagline) > max(20, w - 8):
                ui.put(hy + 3, 4, tagline[max(20, w - 8):], ui.color(T.MUTED), maxw=max(0, w - 8))
            else:
                src_line = f"Verified by harness-hub/harness-lens · {prof.get('homepage') or HL.SPACE_URL}"
                ui.put(hy + 3, 4, src_line, ui.color(T.DIM), maxw=max(0, w - 8))

            # 2. Split-Pane Body: Left = 10 Dimensions Dock | Right = Structured Dimension Inspector
            by = hy + hero_h + 1
            bh = max(7, h - by - 2)
            two_col = w >= 88
            left_w = min(34, max(26, int(w * 0.30))) if two_col else w - 4
            left_h = bh if two_col else min(len(dim_list) + 2, max(5, bh // 2))

            ui.card(
                by, 2, left_h, left_w,
                title="Dimensions (1–9, 0)",
                color=T.RULE,
                title_color=T.VIOLET,
                badge=f"{sel + 1}/{len(dim_list)}",
                badge_color=T.DIM,
            )
            l_view = max(1, left_h - 2)
            l_top = _clamp_top(0, sel, l_view, len(dim_list))
            for i in range(l_view):
                j = l_top + i
                if j >= len(dim_list):
                    break
                dk, dlbl = dim_list[j]
                dic, dcol = dim_icons.get(dk, ("◆", T.CYAN))
                is_sel = j == sel
                ry = by + 1 + i
                if is_sel:
                    ui.sel_bar(ry, 3, left_w - 2, dcol)
                bg = T.SEL if is_sel else None
                num_k = str((j + 1) % 10)
                has_data = bool((dims.get(dk) or {}).get("headline"))
                if is_sel:
                    ui.put(ry, 4, "▎", ui.color(dcol, bg, True))
                    ui.put(ry, 6, f"[{num_k}]", ui.color(dcol, bg, True))
                    ui.put(ry, 10, dic, ui.color(dcol, bg, True))
                    ui.put(ry, 12, dlbl, ui.color(T.LIGHT, bg, True), maxw=max(0, left_w - 15))
                else:
                    ui.put(ry, 6, f" {num_k} ", ui.color(dcol if has_data else T.DIM, bg, False))
                    ui.put(ry, 10, dic, ui.color(dcol if has_data else T.DIM, bg, False))
                    ui.put(ry, 12, dlbl, ui.color(T.SOFT if has_data else T.DIM, bg, False), maxw=max(0, left_w - 15))
            ui.scrollbar(by + 1, 2 + left_w - 1, l_view, l_top, l_view, len(dim_list))

            # Right Panel (or bottom panel on narrow terminals): Rich Inspector for selected dimension
            rx = (left_w + 4) if two_col else 2
            ry_card = by if two_col else (by + left_h + 1)
            rw = (w - rx - 2) if two_col else (w - 4)
            rh = bh if two_col else max(5, h - ry_card - 2)

            if rh >= 5 and rw >= 24:
                inner_w = max(20, rw - 6)
                c = ui.color
                r_lines: list = []

                headline = cur_dim.get("headline") or "(no headline recorded for this dimension)"
                r_lines.append([(f"{cur_icon} HEADLINE", c(cur_col, None, True))])
                for ln in UI.wrap(headline, inner_w):
                    r_lines.append([(ln, c(T.LIGHT, None, True))])
                r_lines.append([("", 0)])

                fields = cur_dim.get("fields") or {}
                if isinstance(fields, dict) and fields:
                    r_lines.append([("━━ Structured Attributes ", c(T.CYAN, None, True)), ("━" * max(4, inner_w - 26), c(T.RULE_DIM))])
                    for fk, fv in fields.items():
                        val_s = _fmt_field_val(fv)
                        lbl_s = f"{str(fk).replace('_', ' '):<18}"
                        wrapped = UI.wrap(val_s, max(12, inner_w - 20))
                        if wrapped:
                            r_lines.append([(lbl_s, c(T.PALE, None, True)), (" ", 0), (wrapped[0], c(T.SOFT))])
                            for extra in wrapped[1:]:
                                r_lines.append([(" " * 19, 0), (extra, c(T.SOFT))])
                    r_lines.append([("", 0)])

                summary = cur_dim.get("summary") or ""
                if summary:
                    r_lines.append([("━━ Verified Technical Analysis ", c(T.PINK, None, True)), ("━" * max(4, inner_w - 32), c(T.RULE_DIM))])
                    for para in summary.splitlines():
                        if not para.strip():
                            r_lines.append([("", 0)])
                            continue
                        for ln in UI.wrap(para.strip(), inner_w):
                            r_lines.append([(ln, c(T.SOFT))])
                    r_lines.append([("", 0)])

                refs = cur_dim.get("refs") or []
                if refs:
                    r_lines.append([("━━ Source-Code Citations ", c(T.GREEN, None, True)), ("━" * max(4, inner_w - 26), c(T.RULE_DIM))])
                    for rf in refs:
                        if not isinstance(rf, dict):
                            continue
                        pth = rf.get("path") or ""
                        lns = f":{rf['lines']}" if rf.get("lines") else ""
                        anc = f"  ({rf['anchor'][:50]})" if rf.get("anchor") else ""
                        for ln in UI.wrap(f"• {pth}{lns}{anc}", inner_w):
                            r_lines.append([(ln, c(T.CYAN))])

                r_view = max(1, rh - 2)
                max_scroll = max(0, len(r_lines) - r_view)
                scroll = max(0, min(scroll, max_scroll))
                ui.card(
                    ry_card, rx, rh, rw,
                    title=cur_label,
                    color=cur_col,
                    title_color=cur_col,
                    badge=f"PgUp/PgDn · {scroll + 1}/{max(1, len(r_lines))}",
                    badge_color=T.DIM,
                    icon=cur_icon,
                )
                for i in range(r_view):
                    j = scroll + i
                    if j >= len(r_lines):
                        break
                    ui.segs(ry_card + 1 + i, rx + 2, r_lines[j], maxw=inner_w)
                ui.scrollbar(ry_card + 1, rx + rw - 1, r_view, scroll, r_view, len(r_lines))

            ui.footer("↑↓ / 1-9,0 switch dimension · PgUp/PgDn scroll detail · c compare side-by-side · t compat check · r refresh HF · o Space · q back")
            ui.flush()
            k = ui.wait_key()
            if k is None or k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return
            if k in (curses.KEY_UP, "k"):
                sel = (sel - 1) % len(dim_list)
                scroll = 0
            elif k in (curses.KEY_DOWN, "j"):
                sel = (sel + 1) % len(dim_list)
                scroll = 0
            elif isinstance(k, str) and k in "1234567890":
                target_i = 9 if k == "0" else int(k) - 1
                if 0 <= target_i < len(dim_list):
                    sel = target_i
                    scroll = 0
            elif k in (curses.KEY_NPAGE, "]", curses.KEY_RIGHT):
                scroll = min(max(0, scroll + 6), 10000)
            elif k in (curses.KEY_PPAGE, "[", curses.KEY_LEFT):
                scroll = max(0, scroll - 6)
            elif k == "c":
                hs = HL.list_harnesses(sync_remote=False)
                other = ui.choose(
                    f"Compare '{prof['id']}' side-by-side with…",
                    [(x["id"], f"{x['id']} ({x['name']})", x["tagline"][:55]) for x in hs if x["id"] != prof["id"]],
                )
                if other:
                    self.screen_harness_compare(prof["id"], other)
            elif k == "t":
                ep = self.s.endpoint() or (self.s.endpoints[0] if self.s.endpoints else None)
                if ep:
                    self.show_compatibility_check(ep, suites=self.s.run.evals)
                else:
                    ui.message("Add an endpoint first (1 · Endpoints) to run a compatibility check.", color=T.YELLOW)
            elif k == "r":
                fresh = ui.busy(f"refreshing {prof['id']} from harness-hub/harness-lens…", lambda: HL.load_harness(prof["id"], refresh=True))
                if fresh:
                    prof = fresh
                    scroll = 0
                    ui.notify(f"✔ refreshed {prof['name']} from HF Space", T.GREEN, 2.5)
            elif k == "o":
                self.open_harness_lens_space()

    def screen_harness_compare(self, id_a: str, id_b: str):
        """True 2-column Side-by-Side comparison of two coding-agent harnesses across all 10 dimensions."""
        ui = self.ui
        cur_a, cur_b = id_a, id_b
        top = 0

        def load_cmp():
            return ui.busy(f"loading {cur_a} vs {cur_b} from Harness Lens…", HL.compare_harnesses, cur_a, cur_b)

        try:
            cmp_data = load_cmp()
        except Exception as exc:  # noqa: BLE001
            ui.message(f"Compare failed:\n\n{exc}", title="Harness Lens Compare", color=T.RED)
            return

        while True:
            h, w = ui.size()
            self.scr.erase()
            a_meta, b_meta = cmp_data["a"], cmp_data["b"]
            ui.header(
                f"Harness Lens Compare: {a_meta['name']}  vs  {b_meta['name']}",
                "side-by-side verified dimensions from harness-hub/harness-lens",
                right_badge=("10 dimensions", T.PINK),
            )
            col_w = max(20, (w - 9) // 2)
            right_x = 4 + col_w + 2

            # Build synchronized wrapped rows for left & right columns
            render_rows: list[tuple[str, str, str]] = []
            render_rows.append(("hdr", f"Meta · {a_meta['name']} ({a_meta.get('language') or '?'})", f"Meta · {b_meta['name']} ({b_meta.get('language') or '?'})"))
            a_tag = UI.wrap(f"{a_meta.get('repo') or ''} · {a_meta.get('ref') or ''} · {a_meta.get('tagline') or ''}", col_w - 2)
            b_tag = UI.wrap(f"{b_meta.get('repo') or ''} · {b_meta.get('ref') or ''} · {b_meta.get('tagline') or ''}", col_w - 2)
            for idx in range(max(len(a_tag), len(b_tag))):
                render_rows.append(("meta", a_tag[idx] if idx < len(a_tag) else "", b_tag[idx] if idx < len(b_tag) else ""))

            for row in cmp_data["dimensions"]:
                render_rows.append(("dim", row["label"], row["label"]))
                la = UI.wrap(row["a_headline"] or "—", col_w - 2)
                lb = UI.wrap(row["b_headline"] or "—", col_w - 2)
                for idx in range(max(len(la), len(lb))):
                    render_rows.append(("txt", la[idx] if idx < len(la) else "", lb[idx] if idx < len(lb) else ""))
                render_rows.append(("sep", "", ""))

            box_y = 3
            box_h = max(6, h - box_y - 2)
            view = max(1, box_h - 2)
            max_top = max(0, len(render_rows) - view)
            top = max(0, min(top, max_top))

            ui.card(box_y, 2, box_h, w - 4, title=f"{a_meta['name']}  │  {b_meta['name']}", color=T.RULE, title_color=T.CYAN,
                    badge=f"{top + 1}/{max(1, len(render_rows))}", badge_color=T.DIM)
            for i in range(view):
                j = top + i
                if j >= len(render_rows):
                    break
                kind, left_s, right_s = render_rows[j]
                yy = box_y + 1 + i
                ui.put(yy, right_x - 2, "│", ui.color(T.RULE_DIM))
                if kind == "dim":
                    ui.put(yy, 4, f"◆ {left_s}", ui.color(T.PINK, None, True), maxw=col_w - 1)
                    ui.put(yy, right_x, f"◆ {right_s}", ui.color(T.PINK, None, True), maxw=col_w - 1)
                elif kind == "hdr":
                    ui.put(yy, 4, left_s, ui.color(T.CYAN, None, True), maxw=col_w - 1)
                    ui.put(yy, right_x, right_s, ui.color(T.YELLOW, None, True), maxw=col_w - 1)
                elif kind == "meta":
                    ui.put(yy, 4, left_s, ui.color(T.PALE), maxw=col_w - 1)
                    ui.put(yy, right_x, right_s, ui.color(T.PALE), maxw=col_w - 1)
                elif kind == "txt":
                    ui.put(yy, 4, left_s, ui.color(T.SOFT), maxw=col_w - 1)
                    ui.put(yy, right_x, right_s, ui.color(T.SOFT), maxw=col_w - 1)
            ui.scrollbar(box_y + 1, w - 3, view, top, view, len(render_rows))

            ui.footer("↑↓/PgUp/PgDn scroll · a change left · b change right · o open HF Space · q back")
            ui.flush()
            k = ui.wait_key()
            if k is None or k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return
            if k in (curses.KEY_UP, "k"):
                top = max(0, top - 1)
            elif k in (curses.KEY_DOWN, "j"):
                top = min(max_top, top + 1)
            elif k == curses.KEY_PPAGE:
                top = max(0, top - view)
            elif k == curses.KEY_NPAGE:
                top = min(max_top, top + view)
            elif k in ("a", "b"):
                hs = HL.list_harnesses(sync_remote=False)
                picked = ui.choose(f"Select harness {'A (left)' if k == 'a' else 'B (right)'}", [(x["id"], x["name"], x["tagline"][:55]) for x in hs])
                if picked:
                    if k == "a":
                        cur_a = picked
                    else:
                        cur_b = picked
                    top = 0
                    try:
                        cmp_data = load_cmp()
                    except Exception as exc:  # noqa: BLE001
                        ui.message(f"Could not load '{picked}': {exc}", color=T.RED)
            elif k == "o":
                self.open_harness_lens_space()

    def show_compatibility_check(self, ep: config.Endpoint, suites: list[str] | None = None):
        """Show pre-run `gbench` × Harness Lens × Endpoint compatibility checklist."""
        res = HL.compatibility_check(ep, suites=suites)
        c = self.ui.color
        w = max(28, self.ui.size()[1] - 8)
        lines = [
            [("Endpoint ", c(T.DIM)), (ep.name, c(T.CYAN, None, True)),
             ("  · Harness ", c(T.DIM)), (res["harness_name"] or "(none / base)", c(T.PINK if res["harness_name"] else T.MUTED, None, True)),
             ("  · Warnings ", c(T.DIM)), (str(res["warnings"]), c(T.YELLOW if res["warnings"] else T.GREEN, None, True))],
            [("", 0)],
        ]
        for chk in res["checks"]:
            lvl = chk["level"]
            icon, col = {"ok": ("✔", T.GREEN), "warn": ("⚠", T.YELLOW), "info": ("◈", T.CYAN)}.get(lvl, ("·", T.SOFT))
            lines.append([(f"{icon} {chk['title']}", c(col, None, True))])
            for ln in UI.wrap(chk["detail"], w - 4):
                lines.append([(f"    {ln}", c(T.SOFT))])
            lines.append([("", 0)])
        lines.append([(f"Harness Lens reference: {HL.SPACE_URL}", c(T.DIM))])
        self.ui.pager(f"Pre-Run Compatibility · {ep.name}", lines, sub="gbench × Harness Lens checklist")

    def open_harness_menu_for_endpoint(self, ep: config.Endpoint):
        """Context-aware Harness Lens entry from `1 · Endpoints` (`L`)."""
        hid = HL.resolve_harness_id(ep)
        if not hid:
            self.screen_harness_lens()
            return
        choice = self.ui.choose(f"Harness Lens · {ep.name} (target: {hid})", [
            ("check", f"Pre-run compatibility check ({ep.name} × {hid})", "verify ctx, tools, edit format & compaction"),
            ("detail", f"Inspect '{hid}' profile (10 verified dimensions)", "system prompt, tools, compaction, permissions"),
            ("compare", f"Compare '{hid}' side-by-side with another harness…", "2-column diff from harness-hub/harness-lens"),
            ("browse", "Browse all harnesses (Harness Lens)", "47 coding-agent harnesses from Hugging Face Space"),
            ("web", "Open harness-hub/harness-lens in browser", HL.SPACE_URL),
        ])
        if choice == "check":
            self.show_compatibility_check(ep, suites=self.s.run.evals)
        elif choice == "detail":
            self.show_harness_detail(hid)
        elif choice == "compare":
            hs = HL.list_harnesses(sync_remote=False)
            other = self.ui.choose(f"Compare '{hid}' with…", [(x["id"], x["name"], x["tagline"][:55]) for x in hs if x["id"] != hid])
            if other:
                self.screen_harness_compare(hid, other)
        elif choice == "browse":
            self.screen_harness_lens()
        elif choice == "web":
            self.open_harness_lens_space()
