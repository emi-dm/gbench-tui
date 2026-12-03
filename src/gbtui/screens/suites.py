"""Suites & Metrics screens: browse live gbench suites by official gbench pillars, Golden Set & tiers reference."""
from __future__ import annotations

import curses

from .. import catalog, metrics
from .. import theme as T
from ..ui import ESC, SIGINT, UI
from .common import ENTER, _clamp_top, _need_color, _skip_heading


def _build_suite_items(cat: dict) -> list[tuple]:
    """Ordered Suites list directly from gbench: Golden Set followed by gbench's official BUILTIN_PILLARS."""
    items: list[tuple] = [
        (None, f"Golden Set · {len(cat['golden'])} deterministic checks (--golden-only)", "", {"pidx": -1}),
    ]
    items += [
        ("golden:" + g["id"], "  " + g["id"], f"{g.get('category', '')} · {g.get('description', '')}",
         {"kind": "golden", "data": g})
        for g in cat["golden"]
    ]
    pidx = 0
    seen: set[str] = set()
    for p in list(cat["pillars"]) + ["Other"]:
        group = [s for s in cat["suites"] if s["pillar"] == p and s["name"] not in seen]
        if not group:
            continue
        for s in group:
            seen.add(s["name"])
        items.append((None, f"{p} · {len(group)} suite{'s' if len(group) != 1 else ''}", "", {"pidx": pidx}))
        for s in sorted(group, key=lambda x: (not x.get("light"), x["name"])):
            items.append((
                s["name"],
                ("★ " if s.get("light") else "  ") + s["name"],
                s.get("description") or s["name"],
                {"kind": "suite", "data": s, "pidx": pidx},
            ))
        pidx += 1
    return items


class SuitesMixin:
    def screen_suites(self):
        cat = catalog.load()
        all_items = _build_suite_items(cat)

        ui, sel, top = self.ui, 1, 0
        flt = ""
        light_only = False
        while True:
            vis = []
            for it in all_items:
                v, lab, note, meta = it
                if v is None:
                    vis.append(it)
                    continue
                if light_only and (meta["kind"] == "golden" or not meta["data"].get("light")):
                    continue
                if flt:
                    hay = (lab + " " + note + " " + " ".join((meta["data"].get("needs") or []) if meta["kind"] == "suite" else [])).lower()
                    if flt not in hay:
                        continue
                vis.append(it)
            items = [
                it for idx, it in enumerate(vis)
                if it[0] is not None or (idx + 1 < len(vis) and vis[idx + 1][0] is not None)
            ]

            h, w = ui.size()
            self.scr.erase()
            queued = set(self.s.run.evals)
            sub = f"{cat['source']} · ★ laptop-friendly"
            if light_only:
                sub += " · FILTER: ★ ONLY"
            if flt:
                sub += f" · /{flt}"
            rbadge = (f"◉ {len(queued)} queued", T.GREEN) if queued else None
            ui.header("Suites", sub, right_badge=rbadge)

            preview_h = 4 if h >= 18 else 0
            view = max(1, h - 5 - preview_h)
            sel = _skip_heading(items, sel, 1) if items else 0
            top = _clamp_top(top, sel, view, len(items), items=items)

            if not items:
                ui.put(5, 4, "No suites match the current filter. Press / or l to clear.", ui.color(T.MUTED), maxw=max(0, w - 8))
            for i in range(view):
                j = top + i
                if j >= len(items):
                    break
                v, lab, note, meta = items[j]
                y = 3 + i
                if v is None:
                    pcol = T.YELLOW if meta["pidx"] < 0 else T.pillar_color(meta["pidx"])
                    ui.section(y, 2, lab, w - 5, pcol)
                    continue
                is_sel = j == sel
                if is_sel:
                    ui.sel_bar(y, 2, w - 5, T.YELLOW if meta["kind"] == "golden" else T.pillar_color(meta.get("pidx", 0)))
                bg = T.SEL if is_sel else None
                is_q = (meta["kind"] == "suite" and v in queued)
                ui.put(y, 4, "◉" if is_q else " ", ui.color(T.GREEN, bg, True))
                if lab.startswith("★ "):
                    ui.put(y, 6, "★ ", ui.color(T.YELLOW, bg, True))
                    ui.put(y, 8, lab[2:29], ui.color(T.LIGHT if (is_sel or is_q) else T.SOFT, bg, is_sel or is_q))
                else:
                    ui.put(y, 6, lab[:29], ui.color(T.LIGHT if (is_sel or is_q) else T.SOFT, bg, is_sel or is_q))
                nx = 36
                if meta["kind"] == "suite" and meta["data"].get("needs"):
                    for need in meta["data"]["needs"]:
                        chip = f"[{need}] "
                        if nx + len(chip) >= w - 4:
                            break
                        nx += ui.put(y, nx, chip, ui.color(_need_color(need), bg))
                ui.put(y, nx, note, ui.color(T.MUTED, bg), maxw=max(0, w - nx - 4))
            ui.scrollbar(3, w - 2, view, top, view, len(items))

            if preview_h and items and items[sel][0] is not None:
                v, _lab, note, meta = items[sel]
                py = 3 + view
                if meta["kind"] == "suite":
                    sd = meta["data"]
                    title = f"{sd['name']} · {sd.get('pillar', '')}"
                    badge = "★ laptop-friendly" if sd.get("light") else ("tool calls" if sd.get("tool_calling") else "gbench suite")
                    bcol = T.GREEN if sd.get("light") else T.CYAN
                    ui.card(py, 2, preview_h, w - 4, title=title, color=T.RULE,
                            title_color=T.pillar_color(meta.get("pidx", 0)), badge=badge, badge_color=bcol)
                    desc = sd.get("description") or sd["name"]
                else:
                    gd = meta["data"]
                    ui.card(py, 2, preview_h, w - 4, title=f"Golden · {gd['id']}", color=T.RULE, title_color=T.YELLOW,
                            badge=gd.get("category", ""), badge_color=T.PALE)
                    desc = gd.get("description", "")
                for li, ln in enumerate(UI.wrap(desc, max(12, w - 8))[: preview_h - 2]):
                    ui.put(py + 1 + li, 4, ln, ui.color(T.SOFT), maxw=max(0, w - 8))

            ui.footer("↑↓ move · Enter card · Space queue · / filter · l ★ only · r run · q back")
            ui.flush()
            k = ui.wait_key()
            if k is None or k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return
            if k == "/":
                f = ui.edit("Filter suites", flt, hint="matches name, pillar or requirements; empty clears")
                if f is not None:
                    flt = f.lower().strip()
                    sel = top = 0
                continue
            if k == "l":
                light_only = not light_only
                sel = top = 0
                ui.notify("showing ★ laptop-friendly suites only" if light_only else "showing all suites", T.YELLOW, 1.8)
                continue
            if k == "r":
                self.screen_run()
                continue
            if not items:
                continue
            if k in (curses.KEY_UP, "k"):
                sel = _skip_heading(items, sel - 1, -1)
            elif k in (curses.KEY_DOWN, "j"):
                sel = _skip_heading(items, sel + 1, 1)
            elif k == curses.KEY_NPAGE:
                sel = _skip_heading(items, min(len(items) - 1, sel + view), 1)
            elif k == curses.KEY_PPAGE:
                sel = _skip_heading(items, max(0, sel - view), -1)
            elif k in ("g", curses.KEY_HOME):
                sel = _skip_heading(items, 0, 1)
            elif k in ("G", curses.KEY_END):
                sel = _skip_heading(items, len(items) - 1, -1)
            elif k in ENTER:
                v = items[sel][0]
                if v and v.startswith("golden:"):
                    self.show_golden(v.split(":", 1)[1])
                elif v:
                    self.show_doc(v)
            elif k == " ":
                v = items[sel][0]
                if v and not v.startswith("golden:"):
                    ev = self.s.run.evals
                    if v in ev:
                        ev.remove(v)
                        ui.notify(f"removed {v} from next run ({len(ev)} queued)", T.YELLOW, 2.0)
                    else:
                        ev.append(v)
                        ui.notify(f"◉ queued {v} for next run ({len(ev)} total)", T.GREEN, 2.0)
                    self.s.run.tier = "evals"
                    self.save()

    def show_doc(self, name: str):
        w = self.ui.size()[1]
        self.ui.pager(f"Suite · {name}", self.ui.markdown(catalog.suite_card(name), max(20, w - 6)), sub="from gbench")

    def show_golden(self, tid: str):
        w = self.ui.size()[1]
        self.ui.pager(f"Golden Set · {tid}", self.ui.markdown(catalog.golden_card(tid), max(20, w - 6)), sub="gbench/golden_dataset")

    def screen_metrics(self, initial_tab: str = "core", focus_name: str | None = None):
        w = self.ui.size()[1]
        self.ui.pager(
            "gbench Metrics & Tiers",
            self.ui.markdown(metrics.render_markdown(), max(24, w - 6)),
            sub="direct gbench reference — no altered scoring",
        )
