"""Endpoints screen: provider-grouped /v1 servers (llama.cpp, Ollama, Docker Model Runner, LM Studio, vLLM),
live model load/unload/pull, binary GGUF reader, LoRA picker, and dedicated visual `hf-mem` screen.
"""
from __future__ import annotations

import curses
import json
import os
import re
from pathlib import Path

from .. import config, gguf_meta, mem_estimate, servers, sysmem
from .. import theme as T
from ..ui import ESC, SIGINT, UI
from .common import ENTER, Field, _adapter_color, _clamp_top, _friendly_probe_err, _quant_color, _skip_heading

_PROVIDER_META: dict[str, tuple[str, str, int]] = {
    "llama.cpp": ("⚙", "llama.cpp (GGUF)", T.YELLOW),
    "ollama": ("◉", "Ollama", T.CYAN),
    "docker-model-runner": ("◫", "Docker Model Runner", T.SKY),
    "lm-studio": ("◈", "LM Studio", T.VIOLET),
    "vllm": ("⚡", "vLLM", T.PINK),
    "remote": ("☁", "OpenAI / Remote API", T.GREEN),
}


def _fmt_params(n: int) -> str:
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n > 0:
        return f"{n:,}"
    return ""


class EndpointsMixin:
    @staticmethod
    def _group_endpoints_by_provider(eps: list[config.Endpoint]) -> list[tuple[config.Endpoint | None, str, str]]:
        """Build visual rows grouped by provider: `(None, provider_key, label)` headings + `(Endpoint, provider_key, '')`."""
        buckets: dict[str, list[config.Endpoint]] = {k: [] for k in servers.PROVIDER_ORDER}
        for e in eps:
            buckets.setdefault(e.provider_key, []).append(e)
        rows: list[tuple[config.Endpoint | None, str, str]] = []
        for pk in servers.PROVIDER_ORDER:
            grp = buckets.get(pk) or []
            if not grp:
                continue
            icon, label, _col = _PROVIDER_META.get(pk, ("◇", pk, T.PALE))
            rows.append((None, pk, f"{icon} {label} ({len(grp)})"))
            for e in grp:
                rows.append((e, pk, ""))
        return rows

    def screen_endpoints(self):
        ui, sel_row, top = self.ui, 0, 0
        self.st.probe_all()
        while True:
            eps = self.s.endpoints
            rows = self._group_endpoints_by_provider(eps)
            h, w = ui.size()
            self.scr.erase()
            up_n = sum(1 for e in eps if (self.st.ep_ok.get(e.name) or {}).get("ok"))
            loaded_n = sum(1 for e in eps if (self.st.ep_loaded.get(e.name) or {}).get("loaded") is True)
            prov_n = sum(1 for r in rows if r[0] is None)
            badge_s = f"● {loaded_n} loaded · {up_n}/{len(eps)} online" if eps else "0 endpoints"
            ui.header(
                "Endpoints & Providers",
                f"{prov_n} provider(s) · Load / Unload / Pull models · LoRAs & hf-mem",
                right_badge=(badge_s, T.GREEN if (loaded_n or up_n) else T.MUTED),
            )

            sel_row = _skip_heading(rows, sel_row, 1) if rows else 0
            cur_ep: config.Endpoint | None = rows[sel_row][0] if (rows and sel_row < len(rows)) else None

            # Compact Provider Status Strip (shows installed/online/stopped providers at a glance)
            prov_strip = self.st.provider_summary or servers.provider_status_summary(eps, self.st.discovered)
            strip_y = 2
            if prov_strip and h >= 18:
                px = 3
                px += ui.put(strip_y, px, "Providers:", ui.color(T.DIM, None, True)) + 1
                for ps in prov_strip:
                    if px >= w - 18:
                        break
                    ic, _lbl, pcol = _PROVIDER_META.get(ps["key"], ("◇", ps["label"], T.PALE))
                    is_up = bool(ps["online"] or (ps["key"] == "llama.cpp" and ps["count"] > 0))
                    dot_s = "●" if is_up else "○"
                    txt = f"{ic} {ps['label']} {dot_s} {ps['count']}" if (is_up or ps["count"]) else f"{ic} {ps['label']} ○ off"
                    fg = pcol if is_up else T.DIM
                    px += ui.soft_pill(strip_y, px, txt, fg=fg, bg=T.BAR_ALT, bold=is_up) + 1
                table_y = 4
            else:
                table_y = 3

            detail_h = 10 if cur_ep else 0
            table_h = max(5, min(len(rows) + 3, h - detail_h - table_y - 3)) if rows else 6
            view = max(1, table_h - 3)
            top = _clamp_top(top, sel_row, view, len(rows), items=rows)
            card_r = w - 3

            ui.card(
                table_y, 2, table_h, w - 4,
                title="Providers & Models",
                color=T.RULE,
                title_color=T.CYAN,
                badge=f"★ {self.s.active}" if self.s.active else "none active",
                badge_color=T.YELLOW,
                icon="◎",
            )
            hdr_y = table_y + 1
            name_w = 18 if w < 92 else 22
            fmt_w = 6 if w >= 80 else 0
            quant_w = 9 if w >= 92 else 0
            adapt_w = 13 if w >= 114 else 0
            model_w = 16 if w < 104 else 20
            mem_w = 9 if w >= 128 else 0
            col_name = 8
            col_fmt = col_name + name_w
            col_quant = col_fmt + fmt_w
            col_adapt = col_quant + quant_w
            col_model = col_adapt + adapt_w
            col_mem = col_model + model_w
            col_url = col_mem + mem_w
            hdr_str = (
                f"{'endpoint':<{name_w}}"
                + (f"{'type':<{fmt_w}}" if fmt_w else "")
                + (f"{'quant':<{quant_w}}" if quant_w else "")
                + (f"{'adapter':<{adapt_w}}" if adapt_w else "")
                + f"{'model':<{model_w}}"
                + (f"{'hf-mem':<{mem_w}}" if mem_w else "")
                + "url / status"
            )
            ui.put(hdr_y, col_name, hdr_str, ui.color(T.DIM), maxw=max(0, card_r - col_name - 1))

            if not rows:
                ui.put(
                    table_y + 2, 5,
                    "No providers or models yet. Press D discover (Ollama/Docker/llama.cpp), P pull model, F GGUF folder, or a add.",
                    ui.color(T.MUTED),
                    maxw=max(0, card_r - 6),
                )

            for i in range(view):
                j = top + i
                if j >= len(rows):
                    break
                e, pk, h_label = rows[j]
                ry = table_y + 2 + i
                if e is None:
                    _ic, _lbl, pcol = _PROVIDER_META.get(pk, ("◇", pk, T.PALE))
                    ui.put(ry, 4, "──", ui.color(T.RULE_DIM))
                    lw = ui.put(ry, 7, f" {h_label} ", ui.color(pcol, None, True))
                    rem = max(0, card_r - (7 + lw) - 1)
                    if rem > 0:
                        ui.put(ry, 7 + lw, "─" * rem, ui.color(T.RULE_DIM))
                    continue

                active = e.name == self.s.active
                is_sel = j == sel_row
                if is_sel:
                    ui.sel_bar(ry, 3, w - 6, T.CYAN)
                bg = T.SEL if is_sel else None
                pr = self.st.ep_ok.get(e.name)
                up = bool(pr and pr["ok"])
                ld_info = self.st.ep_loaded.get(e.name) or {}
                loaded = ld_info.get("loaded")

                dot = "●" if (loaded is True or up) else "○"
                dot_col = T.GREEN if loaded is True else (T.CYAN if up else T.DIM)
                ui.put(ry, 4, dot, ui.color(dot_col, bg, loaded is True or up))
                ui.put(ry, 6, "★" if active else " ", ui.color(T.YELLOW, bg, True))
                ui.put(
                    ry, col_name, f"{e.name[:name_w - 1]:<{name_w}}",
                    ui.color(T.LIGHT if (active or is_sel) else T.SOFT, bg, active or is_sel),
                    maxw=max(0, card_r - col_name - 1),
                )
                if fmt_w:
                    fb = e.format_badge or "—"
                    fcol = T.PINK if fb == "MLX" else (T.YELLOW if fb == "GGUF" else (T.SKY if fb == "ST" else T.DIM))
                    ui.put(
                        ry, col_fmt, f"{fb:<{fmt_w}}",
                        ui.color(fcol, bg, fb == "MLX"),
                        maxw=max(0, card_r - col_fmt - 1),
                    )
                if quant_w:
                    eq = e.effective_quant
                    ui.put(
                        ry, col_quant, f"{(eq or '—')[:quant_w - 1]:<{quant_w}}",
                        ui.color(_quant_color(eq), bg, bool(eq)),
                        maxw=max(0, card_r - col_quant - 1),
                    )
                if adapt_w:
                    ea = e.effective_adapter or "base"
                    ui.put(
                        ry, col_adapt, f"{ea[:adapt_w - 1]:<{adapt_w}}",
                        ui.color(_adapter_color(ea), bg, ea != "base"),
                        maxw=max(0, card_r - col_adapt - 1),
                    )
                ui.put(
                    ry, col_model, f"{(e.model or 'auto')[:model_w - 1]:<{model_w}}",
                    ui.color(T.PALE, bg),
                    maxw=max(0, card_r - col_model - 1),
                )
                if mem_w:
                    ms = f"{e.est_mem_gb:.1f}G" if e.est_mem_gb else "—"
                    ui.put(ry, col_mem, f"{ms:<{mem_w}}", ui.color(T.CYAN if e.est_mem_gb else T.DIM, bg))

                # Right residency pill: LOADED / READY / STOPPED + LoRA indicator
                if loaded is True:
                    tag = "LoRA ●" if e.lora else "● LOADED"
                    tag_col, tag_bold = T.GREEN, True
                elif up:
                    tag = "LoRA ◐" if e.lora else "◐ READY"
                    tag_col, tag_bold = T.CYAN, False
                else:
                    tag = "LoRA ○" if e.lora else ("○ STOP" if e.gguf else "○ OFF")
                    tag_col, tag_bold = (T.PINK if e.lora else T.YELLOW if e.gguf else T.DIM), False

                tag_x = max(col_url + 2, w - len(tag) - 5)
                url_max = max(0, tag_x - col_url - 2)
                if url_max > 0:
                    ui.put(ry, col_url, e.base_url, ui.color(T.MUTED, bg), maxw=url_max)
                if tag_x + len(tag) <= card_r:
                    ui.soft_pill(ry, tag_x - 1, tag, fg=tag_col, bg=T.BAR_ALT, bold=tag_bold)

            ui.scrollbar(table_y + 2, w - 3, view, top, view, len(rows))

            # Detail Card for selected endpoint
            if cur_ep:
                e = cur_ep
                dy = table_y + table_h + 1
                dh = min(detail_h, h - dy - 2)
                if dh >= 4:
                    pr = self.st.ep_ok.get(e.name)
                    up = bool(pr and pr["ok"])
                    ld_info = self.st.ep_loaded.get(e.name) or {}
                    loaded = ld_info.get("loaded")
                    if loaded is True:
                        btxt, bcol = f"● LOADED · {ld_info.get('detail') or 'in memory'}", T.GREEN
                    elif up:
                        btxt, bcol = f"◐ READY · {pr['latency_ms']}ms", T.CYAN
                    elif pr:
                        btxt, bcol = "○ OFFLINE", T.YELLOW
                    else:
                        btxt, bcol = "probing…", T.DIM

                    ui.card(
                        dy, 2, dh, w - 4,
                        title=f"{e.name}  ({e.provider_label})",
                        color=T.VIOLET if e.name == self.s.active else T.RULE,
                        title_color=T.PINK if e.name == self.s.active else T.CYAN,
                        badge=btxt,
                        badge_color=bcol,
                    )
                    right_panel = w >= 98 and dh >= 7
                    info_maxw = (w - 48) if right_panel else max(0, w - 19)
                    eq = e.effective_quant
                    q_bits = config.quant_bits(eq)
                    q_desc = (
                        (f"{eq}" + (f" (~{q_bits:.1f} bpw)" if q_bits else "") + ("" if e.quant else " · auto"))
                        if eq else "(unspecified)"
                    )
                    ea = e.effective_adapter
                    eh = e.effective_harness
                    lora_desc = (
                        f"{Path(e.lora).name}"
                        + (f" (scale {e.lora_scale:g})" if abs(e.lora_scale - 1.0) > 1e-6 else "")
                        + (f" · {ea or 'lora'}" if ea else "")
                        + (f" → {eh}" if eh else "")
                    ) if e.lora else "none (press l to attach LoRA)"

                    backend_s = (
                        "Apple MLX (Metal)"
                        if e.is_mlx
                        else ("llama.cpp (GGUF)" if (e.gguf or e.format_badge == "GGUF") else (e.runtime_backend or "standard"))
                    )
                    info = [
                        ("provider", f"{e.provider_label}  ·  backend: {backend_s}  ·  {e.base_url}", T.PINK if e.is_mlx else T.CYAN),
                        ("model", e.model or "(auto: served model)", T.SOFT),
                        ("quant", q_desc, _quant_color(eq) if eq else T.DIM),
                        ("lora", lora_desc, _adapter_color(ea) if e.lora else T.DIM),
                        ("tokenizer", e.tokenizer or "(none — optional HF ID for chat-template / hf-mem)",
                         T.PALE if e.tokenizer else T.MUTED),
                        ("source", f"{Path(e.gguf).name} · ctx {e.ctx} · {e.parallel} slots"
                         if e.gguf else (e.notes or f"managed by {e.provider_label}"), T.SOFT if e.gguf else T.DIM),
                    ]
                    if e.ctx_warning:
                        info.append(("warning", "⚠ " + e.ctx_warning, T.YELLOW))
                    if pr:
                        if up:
                            served = ", ".join(pr["models"][:4]) or "(empty)"
                            mismatch = e.model and pr["models"] and e.model not in pr["models"]
                            p_txt = f"✔ serves {served}" + (f"  ⚠ '{e.model}' not listed" if mismatch else "")
                            info.append(("probe", p_txt, T.YELLOW if mismatch else T.GREEN))
                        else:
                            info.append(("probe", _friendly_probe_err(e, pr["error"]), T.YELLOW if e.gguf else T.RED))

                    for i, (k_, v, col_) in enumerate(info):
                        if dy + 1 + i >= dy + dh - 1:
                            break
                        ui.put(dy + 1 + i, 4, f"{k_:<10}", ui.color(T.DIM))
                        ui.put(dy + 1 + i, 15, v, ui.color(col_), maxw=max(0, info_maxw))

                    if right_panel:
                        rx = w - 31
                        for row_i in range(1, dh - 1):
                            ui.put(dy + row_i, rx - 2, "│", ui.color(T.RULE_DIM))
                        est = int(e.est_mem_gb * (1024 ** 3)) if e.est_mem_gb else (servers.estimate_bytes(e) if e.gguf else 0)
                        tot = self.st.mem_total or 1
                        ui.put(dy + 1, rx, "hf-mem & Lifecycle", ui.color(T.PALE, None, True))
                        if est > 0:
                            ui.put(dy + 2, rx, f"~{sysmem.fmt(est)} estimated", ui.color(T.CYAN, None, True))
                            ui.heat_bar(dy + 3, rx, 22, min(1.0, est / tot))
                        else:
                            ui.put(dy + 2, rx, "press m for hf-mem", ui.color(T.DIM))
                            ui.put(dy + 3, rx, f"RAM free: {sysmem.fmt(self.st.mem_avail)}", ui.color(T.MUTED))
                        ui.put(dy + 4, rx, f"host free: {sysmem.fmt(self.st.mem_avail)}", ui.color(T.MUTED))
                        if loaded is True:
                            ui.put(dy + 5, rx, "● loaded (u unload)", ui.color(T.GREEN, None, True))
                        elif e.gguf:
                            ui.put(dy + 5, rx, "○ stopped (s load)", ui.color(T.YELLOW))
                        elif e.provider_key in ("ollama", "docker-model-runner", "lm-studio"):
                            ui.put(dy + 5, rx, "s load · u unload", ui.color(T.CYAN))
                        else:
                            ui.put(dy + 5, rx, "t test chat", ui.color(T.MUTED))

            ui.footer("s load · u unload · P pull · D discover · m/M hf-mem · l LoRA · L Lens · g/F GGUF · Space active · t test · q back")
            ui.flush()
            k = ui.key(33)
            self.tick = ui.anim_phase(7.5)
            if k is None or k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return
            if k in (curses.KEY_UP, "k") and rows:
                sel_row = _skip_heading(rows, (sel_row - 1) % len(rows), -1)
            elif k in (curses.KEY_DOWN, "j") and rows:
                sel_row = _skip_heading(rows, (sel_row + 1) % len(rows), 1)
            elif k == curses.KEY_PPAGE and rows:
                sel_row = _skip_heading(rows, max(0, sel_row - view), -1)
            elif k == curses.KEY_NPAGE and rows:
                sel_row = _skip_heading(rows, min(len(rows) - 1, sel_row + view), 1)
            elif k == "a":
                self.edit_endpoint(None)
            elif k == "g":
                self.add_gguf()
            elif k == "F":
                self.import_gguf_folder()
            elif k == "D":
                self.st._ignored_pairs.clear()
                self.discover_local_servers()
            elif k == "P":
                self.pull_provider_model()
            elif k == "M":
                self.estimate_any_model_memory()
            elif k == "L":
                if cur_ep:
                    self.open_harness_menu_for_endpoint(cur_ep)
                else:
                    self.screen_harness_lens()
            elif k == "r":
                self.st.probe_all()
                ui.notify("probing all providers & loaded models…", T.CYAN, 1.8)
            elif not cur_ep:
                continue
            elif k == "l":
                self.select_lora_for_endpoint(cur_ep)
            elif k in ENTER:
                self.edit_endpoint(cur_ep)
            elif k == " ":
                self.s.active = cur_ep.name
                self.save()
                self.st.kick()
                ui.notify(f"★ active endpoint set to {cur_ep.name}", T.YELLOW)
            elif k == "d":
                if ui.confirm(f"Delete endpoint {cur_ep.name}? (its saved results stay)"):
                    servers.stop_server(cur_ep)
                    name = cur_ep.name
                    self.st._ignored_pairs.add((cur_ep.provider_key, (cur_ep.model or cur_ep.served_model_id).lower()))
                    self.s.endpoints = [x for x in self.s.endpoints if x is not cur_ep]
                    self.st.ep_ok.pop(name, None)
                    self.st.ep_loaded.pop(name, None)
                    if self.s.active not in [x.name for x in self.s.endpoints]:
                        self.s.active = self.s.endpoints[0].name if self.s.endpoints else ""
                    self.save()
                    ui.notify(f"deleted endpoint {name}", T.YELLOW)
            elif k == "s":
                ok, msg = ui.busy(
                    f"loading {cur_ep.name} ({cur_ep.provider_label})…",
                    servers.load_model,
                    cur_ep,
                    self.s.min_free_gb,
                )
                if ok:
                    ui.notify(f"✔ {msg}", T.GREEN, 3.0)
                else:
                    ui.message(msg, title=f"Load · {cur_ep.provider_label}", color=T.RED)
                self.st.probe_all()
            elif k == "u":
                ok, msg = ui.busy(
                    f"unloading {cur_ep.name} ({cur_ep.provider_label})…",
                    servers.unload_model,
                    cur_ep,
                )
                if ok:
                    ui.notify(f"■ {msg}", T.YELLOW, 3.0)
                else:
                    ui.message(msg, title=f"Unload · {cur_ep.provider_label}", color=T.YELLOW)
                self.st.probe_all()
            elif k == "t":
                self.test_endpoint(cur_ep)
            elif k == "m":
                self.estimate_endpoint_memory(cur_ep)

    def pull_provider_model(self):
        """Download / pull a new model via Ollama (`ollama pull`) or Docker Model Runner (`docker model pull`)."""
        ui = self.ui
        prov = ui.choose(
            "Download / Pull Model",
            [
                ("ollama", "Ollama (`ollama pull`)", "e.g. gemma3:4b, qwen2.5-coder:7b, llama3.2:3b"),
                ("docker-model-runner", "Docker Model Runner (`docker model pull`)", "e.g. ai/gemma3:4B-Q4_K_M, ai/qwen2.5:7B-Q4_K_M"),
            ],
        )
        if not prov:
            return
        sample = "gemma3:4b" if prov == "ollama" else "ai/gemma3:4B-Q4_K_M"
        mid = ui.edit(f"Model ID to pull ({prov})", sample, hint="runs live download and adds the model to Endpoints")
        if not mid or not mid.strip():
            return
        mid = mid.strip()

        def _do_pull(say):
            ok, msg = servers.pull_model(prov, mid, on_line=say)
            say(("✔ " if ok else "✗ ") + msg)
            return ok

        ok = self.live_task(f"Pull {mid} ({prov})", _do_pull)
        if ok:
            base_url = "http://127.0.0.1:11434/v1" if prov == "ollama" else "http://127.0.0.1:12434/engines/v1"
            slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", f"{prov}-{mid}".lower()).strip(".-") or prov
            if not any(e.name == slug for e in self.s.endpoints):
                ep = config.Endpoint(
                    name=slug,
                    base_url=base_url,
                    model=mid,
                    served_model_id=mid,
                    quant=config.detect_quant(mid),
                    provider=prov,
                    notes=f"pulled via {prov}",
                )
                self.s.endpoints.append(ep)
                self.s.active = self.s.active or ep.name
                self.save()
            self.st.probe_all()
            ui.notify(f"✔ pulled & added {mid} ({prov})", T.GREEN, 3.0)

    # --------------------------------------------------------------------------------------------
    # Dedicated Interactive Visual `hf-mem` Screen
    # --------------------------------------------------------------------------------------------
    def estimate_endpoint_memory(self, ep: config.Endpoint):
        """Estimate inference memory for `ep` using `hf-mem`, save GiB, and open visual `hf-mem` screen."""
        ui = self.ui
        try:
            rep = ui.busy(f"estimating memory with hf-mem for {ep.name}…", mem_estimate.estimate_endpoint, ep)
        except Exception as exc:  # noqa: BLE001
            target = ui.edit(
                "hf-mem model ID (org/name) or local .gguf path",
                ep.tokenizer or ep.model or ep.gguf or "google/gemma-3-4b-it",
                hint=f"{str(exc)[:80]}",
            )
            if not target:
                return
            try:
                rep = ui.busy(
                    f"estimating {target} with hf-mem…",
                    lambda: mem_estimate.estimate_model(
                        target,
                        max_model_len=ep.ctx or None,
                        batch_size=max(1, ep.parallel or 1),
                        lora_path=ep.lora,
                    ),
                )
            except Exception as exc2:  # noqa: BLE001
                ui.message(f"hf-mem failed:\n\n{exc2}", title="hf-mem", color=T.RED)
                return
        ep.est_mem_gb = rep.total_gib
        self.save()
        self.screen_hf_mem(rep, ep=ep)

    def estimate_any_model_memory(self):
        """Estimate memory for any Hugging Face repo ID or local model via `hf-mem`."""
        ui = self.ui
        target = ui.edit(
            "Model ID (org/name) or local .gguf path",
            "google/gemma-3-4b-it",
            hint="queries HF metadata via HTTP Range (no weight download)",
        )
        if not target:
            return
        ctx_s = ui.edit("Context length (--max-model-len, empty = model default)", "8192")
        max_len = int(ctx_s) if (ctx_s and ctx_s.strip().isdigit()) else None
        try:
            rep = ui.busy(
                f"estimating {target} with hf-mem…",
                lambda: mem_estimate.estimate_model(target, max_model_len=max_len),
            )
        except Exception as exc:  # noqa: BLE001
            ui.message(f"hf-mem failed:\n\n{exc}", title="hf-mem", color=T.RED)
            return
        self.screen_hf_mem(rep, ep=None)

    def screen_hf_mem(self, rep: mem_estimate.MemReport, ep: config.Endpoint | None = None):
        """Clean, structured, interactive visual `hf-mem` screen with live ctx/batch/kv/GPU recalculation."""
        ui = self.ui
        cur = rep

        def recalc(**overrides):
            nonlocal cur
            target = overrides.get("target", cur.target)
            ctx_val = overrides.get("max_model_len", cur.max_model_len)
            bs_val = overrides.get("batch_size", cur.batch_size)
            kv_val = overrides.get("kv_cache_dtype", cur.kv_cache_dtype)
            gpu_val = overrides.get("gpu_memory", cur.gpu_memory or None)
            lora_val = overrides.get("lora_path", cur.lora_path)
            try:
                new_rep = ui.busy(
                    f"recalculating hf-mem for {target}…",
                    lambda: mem_estimate.estimate_model(
                        target,
                        max_model_len=ctx_val,
                        batch_size=bs_val,
                        kv_cache_dtype=kv_val,
                        gpu_memory=gpu_val or None,
                        lora_path=lora_val,
                    ),
                )
            except Exception as exc:  # noqa: BLE001
                ui.message(f"hf-mem recalculation failed:\n\n{exc}", title="hf-mem", color=T.RED)
                return
            cur = new_rep
            if ep is not None and overrides.get("target") is None:
                ep.est_mem_gb = cur.total_gib
                self.save()
            ui.notify(f"✔ hf-mem updated: {cur.total_gib:.2f} GiB total", T.CYAN, 2.2)

        while True:
            h, w = ui.size()
            self.scr.erase()
            fit_badge = (
                ("✔ FITS", T.GREEN)
                if cur.fits is True
                else (("✗ EXCEEDS", T.RED) if cur.fits is False else ("hf-mem", T.CYAN))
            )
            sub_lbl = f"Endpoint: {ep.name}" if ep else "zero-download metadata estimator"
            ui.header("hf-mem Memory Estimator", sub_lbl, right_badge=fit_badge, tick=self.tick)

            # 1. Hero Summary Card
            y = 3
            hero_h = 6
            ui.card(
                y, 2, hero_h, w - 4,
                title=cur.target,
                color=T.GREEN if cur.fits is True else (T.RED if cur.fits is False else T.CYAN),
                title_color=T.LIGHT,
                badge=cur.fmt.upper(),
                badge_color=T.VIOLET,
                icon="◈",
            )
            # Row 1: Big Total GiB + Recommended + Capacity Fit
            px = 4
            px += ui.pill(y + 1, px, f"TOTAL {cur.total_gib:.2f} GiB", fg=T.INK, bg=T.CYAN, bold=True) + 2
            if cur.recommended_gib is not None:
                px += ui.soft_pill(y + 1, px, f"recommended {cur.recommended_gib:.2f} GiB", fg=T.YELLOW, bg=T.BAR_ALT, bold=True) + 2
            params_s = _fmt_params(cur.params_count)
            if params_s:
                px += ui.soft_pill(y + 1, px, f"{params_s} params", fg=T.PINK, bg=T.BAR_ALT, bold=False) + 2
            if cur.fits is not None:
                ft = "✔ FITS IN CAPACITY" if cur.fits else "✗ EXCEEDS CAPACITY"
                ui.soft_pill(y + 1, px, ft, fg=T.GREEN if cur.fits else T.RED, bg=T.BAR_ALT, bold=True)

            # Row 2: Active parameters pills (ctx / batch / kv dtype / target memory)
            ctx_txt = str(cur.effective_ctx) if cur.effective_ctx else "model default"
            gpu_hw = sysmem.host_gpu_info()
            cap_txt = cur.gpu_memory or (
                f"{gpu_hw['name']} ({cur.capacity_gib:.1f} GiB Unified)"
                if (gpu_hw and cur.capacity_gib)
                else (f"{cur.capacity_gib:.1f} GiB host" if cur.capacity_gib else "auto")
            )
            cfg_line = f"ctx: {ctx_txt}   ·   batch: {cur.batch_size}   ·   kv dtype: {cur.kv_cache_dtype}   ·   target: {cap_txt}"
            ui.put(y + 3, 4, cfg_line, ui.color(T.SOFT), maxw=max(0, w - 8))

            # Row 3: Capacity Gauge bar
            cap = cur.capacity_gib
            if cap and cap > 0:
                frac = min(1.0, cur.total_gib / cap)
                headroom = cap - cur.total_gib
                hr_txt = f" {cur.total_gib:.2f}/{cap:.1f} GiB ({int(frac * 100)}%" + (
                    f" · {headroom:.1f} GiB free)" if headroom >= 0 else f" · {-headroom:.1f} GiB over!)"
                )
                bw = max(10, min(42, w - len(hr_txt) - 22))
                ui.put(y + 4, 4, "capacity  ", ui.color(T.DIM))
                ui.heat_bar(y + 4, 14, bw, frac)
                ui.put(y + 4, 15 + bw, hr_txt, ui.color(T.GREEN if headroom >= 0 else T.RED, None, True), maxw=max(0, w - 18 - bw))

            # 2. Memory Breakdown Card (Weights / KV Cache / Overhead / LoRA)
            y += hero_h + 1
            rows_bd: list[tuple[str, float, int, str]] = [
                ("Weights", cur.weights_gib, T.CYAN, ", ".join(f"{dt} {gb:.2f}G" for dt, gb in cur.dtypes_breakdown[:3])),
                ("KV Cache", cur.kv_cache_gib, T.VIOLET, f"ctx {ctx_txt} × batch {cur.batch_size} ({cur.kv_cache_dtype})"),
                ("Overhead", cur.overhead_gib, T.YELLOW, "runtime buffers & activation scratchpad"),
            ]
            if cur.lora_gib > 0:
                rows_bd.append(("LoRA", cur.lora_gib, T.PINK, Path(cur.lora_path).name if cur.lora_path else "attached adapter"))

            bd_h = len(rows_bd) + 3
            if y + bd_h <= h - 2:
                ui.card(y, 2, bd_h, w - 4, title="Memory Breakdown", color=T.RULE, title_color=T.PINK, icon="▤")
                tot_den = max(0.01, cur.total_gib)
                bar_w = max(10, min(32, w - 62))
                for idx, (lbl, gib, col, note) in enumerate(rows_bd):
                    ry = y + 1 + idx
                    pct = (gib / tot_den) * 100.0
                    ui.put(ry, 4, f"{lbl:<10}", ui.color(col, None, True))
                    ui.bar(ry, 15, bar_w, min(1.0, gib / tot_den), col)
                    ui.put(ry, 16 + bar_w, f"{gib:6.2f} GiB ({pct:4.1f}%)", ui.color(T.LIGHT, None, True))
                    nx = 35 + bar_w
                    if note and nx < w - 6:
                        ui.put(ry, nx, note, ui.color(T.MUTED), maxw=max(0, w - nx - 4))
                # Summary footer inside breakdown card
                ui.put(
                    y + 1 + len(rows_bd), 4,
                    f"Sum = {cur.total_gib:.2f} GiB   (host RAM free right now: {sysmem.fmt(self.st.mem_avail)})",
                    ui.color(T.DIM),
                    maxw=max(0, w - 8),
                )
                y += bd_h + 1

            # 3. Warnings & Component Notes Card
            rem_h = h - y - 2
            if rem_h >= 4:
                notes: list[tuple[str, int]] = []
                for warn in cur.warnings:
                    notes.append((f"⚠ {warn}", T.YELLOW))
                comps = cur.raw.get("components") if isinstance(cur.raw, dict) else None
                if isinstance(comps, dict) and comps:
                    comp_txt = " · ".join(
                        f"{cname}: {round((cval.get('bytes', 0) if isinstance(cval, dict) else 0) / (1024 ** 3), 2):.2f} GiB"
                        for cname, cval in list(comps.items())[:5]
                    )
                    notes.append((f"Components: {comp_txt}", T.PALE))
                if not notes:
                    notes.append(("✔ No warnings from hf-mem. Press c/b/k/g to simulate different context, batch, KV dtype, or GPU sizes.", T.GREEN))

                ui.card(
                    y, 2, min(rem_h, len(notes) + 3), w - 4,
                    title="Notes & Capacity Simulation",
                    color=T.RULE,
                    title_color=T.YELLOW if cur.warnings else T.GREEN,
                    icon="✦",
                )
                row_y = y + 1
                max_row_y = y + min(rem_h, len(notes) + 3) - 1
                for txt, col in notes:
                    for wrapped in UI.wrap(txt, max(20, w - 8)):
                        if row_y >= max_row_y:
                            break
                        ui.put(row_y, 4, wrapped, ui.color(col), maxw=max(0, w - 8))
                        row_y += 1

            ui.footer("c ctx · b batch · k kv-dtype · g gpu-mem · m change model · j raw JSON · q back")
            ui.flush()
            k = ui.key(50)
            self.tick = ui.anim_phase(7.5)
            if k is None or k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return
            if k == "c":
                v = ui.edit("Context length (--max-model-len)", str(cur.effective_ctx or 8192), hint="e.g. 4096, 8192, 32768, 131072")
                if v and v.strip().isdigit():
                    recalc(max_model_len=int(v.strip()))
            elif k == "b":
                v = ui.edit("Batch size / concurrent slots (--batch-size)", str(cur.batch_size), hint="integer >= 1")
                if v and v.strip().isdigit() and int(v.strip()) >= 1:
                    recalc(batch_size=int(v.strip()))
            elif k == "k":
                valid = mem_estimate.valid_kv_dtypes(cur.fmt)
                if len(valid) <= 1:
                    ui.notify(f"{cur.fmt.upper()} only supports kv-cache-dtype={valid[0]}", T.YELLOW, 2.5)
                else:
                    kv_desc = {
                        "auto": "infer from model weights / runtime default",
                        "bfloat16": "BF16 KV cache (2 bytes/elem)",
                        "float16": "FP16 KV cache (2 bytes/elem)",
                        "F16": "llama.cpp F16 KV cache (2 bytes/elem)",
                        "BF16": "llama.cpp BF16 KV cache (2 bytes/elem)",
                        "F32": "llama.cpp F32 KV cache (4 bytes/elem)",
                        "Q8_0": "llama.cpp 8-bit quantized KV cache (~1 byte/elem)",
                        "Q4_0": "llama.cpp 4-bit quantized KV cache (~0.5 byte/elem)",
                        "fp8": "FP8 quantized KV cache (1 byte/elem)",
                        "fp8_e4m3": "FP8 E4M3 quantized KV cache (1 byte/elem)",
                        "fp8_e5m2": "FP8 E5M2 quantized KV cache (1 byte/elem)",
                    }
                    sel_i = valid.index(cur.kv_cache_dtype) if cur.kv_cache_dtype in valid else 0
                    picked_kv = ui.choose(
                        f"Select KV Cache Dtype ({cur.fmt.upper()})",
                        [(dt, dt, kv_desc.get(dt, f"{cur.fmt} KV cache type")) for dt in valid],
                        sel=sel_i,
                    )
                    if picked_kv:
                        recalc(kv_cache_dtype=picked_kv)
            elif k == "g":
                v = ui.edit("Target GPU / RAM capacity", cur.gpu_memory or "24GiB", hint="e.g. 16GiB, 24GiB, 48GiB, 80GiB, 8x80GiB")
                if v is not None:
                    recalc(gpu_memory=v.strip())
            elif k == "m":
                v = ui.edit("Model ID (org/name) or local .gguf path", cur.target)
                if v and v.strip():
                    recalc(target=v.strip())
            elif k == "j":
                raw_lines = json.dumps(cur.to_dict(), indent=2, ensure_ascii=False).splitlines()
                ui.pager(f"hf-mem JSON · {cur.target}", [[(ln, ui.color(T.SOFT))] for ln in raw_lines])

    # Backward-compatible helper name
    def _show_mem_report(self, rep: mem_estimate.MemReport, title: str):
        self.screen_hf_mem(rep, ep=None)

    def _local_lora_candidates(self) -> list[Path]:
        """Find local LoRA GGUF adapters in cache and common model folders."""
        seen: dict[str, Path] = {}
        lora_cache = config.cache_dir() / "loras"
        for d in (lora_cache, Path.home(), Path.home() / "Downloads", Path.home() / "models"):
            if d.is_dir():
                for pat in ("*lora*.gguf", "*adapter*.gguf"):
                    for p in d.glob(pat):
                        seen[str(p.resolve())] = p
        return sorted(seen.values(), key=lambda p: p.name.lower())

    def pick_lora_path(self, current: str = "") -> str | None:
        """Interactive LoRA selector usable both as a form picker and standalone from Endpoints."""
        ui = self.ui
        cands = self._local_lora_candidates()
        items = [("", "(none — base model weights)", "clear LoRA adapter")]
        for p in cands:
            ad = config.detect_adapter(p.name) or p.stem
            sz = f"{p.stat().st_size / 1e6:.0f} MB" if p.exists() else ""
            note = " · ".join(x for x in (ad, sz, str(p.parent)) if x)
            items.append((str(p), p.name, note))
        items.append(("__custom__", "Enter custom .gguf path…", "browse / type path manually"))
        sel_idx = next((i for i, it in enumerate(items) if it[0] == current), 0)
        choice = ui.choose("Select LoRA GGUF adapter", items, sel=sel_idx)
        if choice is None:
            return None
        if choice == "__custom__":
            v = ui.edit("LoRA GGUF path", current or str(Path.home() / "models"))
            return v.strip() if v is not None else None
        return choice

    def select_lora_for_endpoint(self, ep: config.Endpoint):
        """Attach, swap, or clear a LoRA on `ep` (or clone into a new LoRA endpoint) directly in the TUI."""
        ui = self.ui
        if not ep.gguf:
            ui.message("LoRA GGUF adapters require a local GGUF endpoint (llama.cpp / llama-server).\n"
                       "For vLLM / Ollama / Docker Model Runner, select the served LoRA model ID directly.",
                       title="LoRA Selector", color=T.YELLOW)
            return
        cands = self._local_lora_candidates()
        items = [
            ("__clear__", "(none — base weights)", "detach LoRA from this endpoint"),
        ]
        for p in cands:
            ad = config.detect_adapter(p.name) or p.stem
            sz = f"{p.stat().st_size / 1e6:.0f} MB" if p.exists() else ""
            items.append((str(p), p.name, " · ".join(x for x in (ad, sz) if x)))
        items.append(("__custom__", "Custom .gguf path…", "type path manually"))
        choice = ui.choose(f"LoRA for {ep.name}", items)
        if choice is None:
            return
        if choice == "__clear__":
            if servers.server_pid(ep):
                servers.stop_server(ep)
            ep.lora = ""
            ep.adapter_name = ""
            ep.target_harness = ""
            self.save()
            self.st.probe_all()
            ui.notify(f"✔ cleared LoRA on {ep.name} (base weights)", T.GREEN)
            return
        if choice == "__custom__":
            choice = ui.edit("LoRA GGUF path", ep.lora or str(Path.home() / "models"))
            if not choice:
                return
        ad = config.detect_adapter(choice)
        hr = config.detect_harness(choice)
        mode = ui.choose(f"Attach {Path(choice).name}", [
            ("clone", f"Create / update variant '{ep.name}-{ad or 'lora'}'", "keeps base endpoint intact (recommended for comparisons)"),
            ("inplace", f"Attach directly to '{ep.name}'", "modifies this endpoint in place"),
        ])
        if mode is None:
            return
        if mode == "clone":
            base_slug = ep.name
            new_name = f"{base_slug}-{ad}" if ad else f"{base_slug}-lora"
            existing = self.s.endpoint(new_name)
            target = existing or config.Endpoint(
                name=new_name, base_url=ep.base_url, model=new_name, tokenizer=ep.tokenizer,
                quant=ep.effective_quant, gguf=ep.gguf, ctx=max(ep.ctx, 65536), parallel=ep.parallel,
                provider="llama.cpp",
            )
            target.lora = choice
            target.adapter_name = ad
            target.target_harness = hr
            target.ctx = max(target.ctx, 65536)
            if not existing:
                self.s.endpoints.append(target)
            self.s.active = target.name
            self.save()
            self.st.probe_all()
            ui.notify(f"✔ active LoRA endpoint: {target.name} ({ad or 'lora'}, ctx {target.ctx})", T.GREEN, 3.0)
        else:
            if servers.server_pid(ep):
                servers.stop_server(ep)
            ep.lora = choice
            ep.adapter_name = ad
            ep.target_harness = hr
            if ep.ctx < 32768:
                ep.ctx = 65536
            self.save()
            self.st.probe_all()
            ui.notify(f"✔ attached {Path(choice).name} to {ep.name} (ctx {ep.ctx})", T.GREEN, 3.0)

    def discover_local_servers(self):
        """Auto-discover running Ollama, Docker Model Runner, llama-server, LM Studio & vLLM endpoints."""
        ui = self.ui
        found = ui.busy(
            "probing localhost (Ollama :11434, Docker Model Runner :12434, llama-server :8080, LM Studio :1234, vLLM :8000)…",
            servers.discover_local,
        )
        if not found:
            ui.message("No running OpenAI-compatible servers found on localhost\n"
                       "(checked Ollama :11434, Docker Model Runner :12434, llama-server :8080/:8081, LM Studio :1234, vLLM :8000).",
                       title="Auto-discover local servers", color=T.YELLOW)
            return
        candidates: list[tuple[dict, str]] = []
        items: list[tuple[int | None, str, str]] = []
        for f in found:
            models = f["models"] or [""]
            items.append((None, f"{f['provider'].upper()}  ({f['base_url']} · {f['latency_ms']}ms)", ""))
            for mid in models:
                idx = len(candidates)
                candidates.append((f, mid))
                lbl = mid or f"{f['provider']} (auto)"
                items.append((idx, lbl, f"{f['provider']} · {f['base_url']}"))
        picked = self.multi_pick("Discovered Local Providers & Models (Space toggles · Enter adds)", items, set(range(min(len(candidates), 6))))
        if not picked:
            return
        added = 0
        for idx in picked:
            f, model_id = candidates[idx]
            slug_src = f"{f['kind']}-{model_id}" if model_id else f["kind"]
            slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", slug_src.lower()).strip(".-") or "local-server"
            if any(e.name == slug for e in self.s.endpoints):
                slug = f"{slug}-{f['port']}"
            pk = servers.canonical_provider_kind(f["kind"])
            ep = config.Endpoint(
                name=slug,
                base_url=f["base_url"],
                model=model_id,
                served_model_id=model_id,
                quant=config.detect_quant(model_id),
                provider=pk,
                notes=f"auto-discovered {f['provider']}",
            )
            self.s.endpoints.append(ep)
            self.s.active = self.s.active or ep.name
            added += 1
        self.save()
        self.st.probe_all()
        ui.notify(f"✔ added {added} discovered model(s)", T.GREEN, 3.0)

    def import_gguf_folder(self):
        """Scan a folder of .gguf files using the binary GGUF header reader (arch, params, ctx, exact quant)."""
        ui = self.ui
        default_dir = str(Path.home() / "models") if (Path.home() / "models").is_dir() else str(Path.home())
        folder_s = ui.edit("Folder containing .gguf models", default_dir,
                           hint="reads binary GGUF headers (arch, params, native ctx, exact quant)")
        if not folder_s:
            return
        folder = Path(folder_s).expanduser()
        if not folder.is_dir():
            ui.message(f"Not a directory: {folder}", title="Import GGUF folder", color=T.RED)
            return
        base_models, lora_adapters = ui.busy(f"reading GGUF headers in {folder.name}…", gguf_meta.scan_folder, folder, True)
        if not base_models:
            ui.message(f"No base .gguf models found in {folder}\n(found {len(lora_adapters)} LoRA adapter(s)).",
                       title="Import GGUF folder", color=T.YELLOW)
            return
        items = [(i, g.path.name, g.summary) for i, g in enumerate(base_models)]
        picked = self.multi_pick(f"Import GGUF models from {folder.name} (Space toggles)", items, set(range(len(base_models))))
        if not picked:
            return
        added = 0
        for i in picked:
            g = base_models[i]
            base, fn_quant = config.split_model_quant(g.path.stem)
            quant = g.quant or fn_quant
            base_slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", (g.name or base).lower()).strip(".-") or "gguf-model"
            name = f"{base_slug}-{quant.lower()}" if quant and quant.lower() not in base_slug else base_slug
            if any(e.name == name for e in self.s.endpoints):
                continue
            port = 8080
            ctx = min(65536, g.context_length) if g.context_length else 16384
            ep = config.Endpoint(
                name=name,
                base_url=f"http://127.0.0.1:{port}/v1",
                model=name,
                quant=quant,
                gguf=str(g.path),
                ctx=max(8192, ctx),
                provider="llama.cpp",
                notes=g.summary,
            )
            self.s.endpoints.append(ep)
            self.s.active = self.s.active or ep.name
            added += 1
        self.save()
        self.st.probe_all()
        ui.notify(f"✔ imported {added} GGUF model(s) from {folder.name}", T.GREEN, 3.0)

    def test_endpoint(self, e):
        ui = self.ui
        pr = ui.busy(f"GET {e.base_url}/models…", servers.probe, e)
        if not pr["ok"]:
            ui.message(f"✗ {e.base_url} not reachable: {pr['error']}" + ("\n\nLoad/start with s." if e.gguf else ""),
                       title="Endpoint test", color=T.RED)
            return
        chat_model = e.model or (pr["models"][0] if pr["models"] else None)
        r = ui.busy("sending one chat completion…", servers.chat_once, e, model=chat_model)
        txt = (f"✔ serves: {', '.join(pr['models'])} ({pr['latency_ms']} ms)\n\n"
               + (f"✔ chat: “{r['text'][:200]}” ({r['seconds']}s)" if r["ok"] else f"✗ chat: {r['text']}"))
        if e.model and pr["models"] and e.model not in pr["models"]:
            txt += f"\n\n⚠ '{e.model}' is not in the served ids: gbench matches by name, or set the model to one of them."
        ui.message(txt, title=f"Endpoint test · {e.name}", color=T.GREEN if r["ok"] else T.YELLOW)

    def add_gguf(self):
        ui = self.ui
        found = sorted({str(p) for d in (Path.home(), Path.home() / "Downloads", Path.home() / "models")
                        if d.is_dir() for p in d.glob("*.gguf") if "lora" not in p.name.lower()})
        items = []
        for p in found:
            info = gguf_meta.read_gguf(p)
            if info:
                items.append((p, Path(p).name, info.summary))
            else:
                q = config.detect_quant(p)
                sz = f"{os.path.getsize(p) / 1e9:.1f} GB"
                items.append((p, Path(p).name, f"{q} · {sz}" if q else sz))
        items.append(("", "other path…", ""))
        path = ui.choose("Select GGUF file", items)
        if path is None:
            return
        if path == "":
            path = ui.edit("path to the .gguf", str(Path.home()))
            if not path:
                return
        info = gguf_meta.read_gguf(path)
        base, fn_quant = config.split_model_quant(Path(path).stem)
        quant = (info.quant if info and info.quant else fn_quant)
        base_slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", base.lower()).strip(".") or "gguf-model"
        name = f"{base_slug}-{quant.lower()}" if quant else base_slug
        port = 8080 + len([e for e in self.s.endpoints if e.gguf])
        tok = ui.edit("tokenizer (HF id, for gbench's --tokenizer)", f"LiquidAI/{base}" if base.upper().startswith("LFM") else "",
                      hint="the original model's repo, e.g. google/gemma-3-4b-it; empty = none")
        ctx = min(65536, info.context_length) if (info and info.context_length) else 16384
        ep = config.Endpoint(name=name, base_url=f"http://127.0.0.1:{port}/v1", model=name, tokenizer=tok or "",
                             quant=quant, gguf=path, ctx=max(8192, ctx), provider="llama.cpp", notes=(info.summary if info else ""))
        if any(e.name == ep.name for e in self.s.endpoints):
            ep.name += f"-{port}"
        self.s.endpoints.append(ep)
        self.s.active = self.s.active or ep.name
        self.save()
        self.st.probe_all()
        q_msg = f" ({quant})" if quant else ""
        ui.notify(f"✔ added GGUF endpoint {ep.name}{q_msg}", T.GREEN)

    def edit_endpoint(self, e):
        new = e is None
        e = e or config.Endpoint(name=f"endpoint-{len(self.s.endpoints) + 1}")
        prov_choices = [
            ("", "(auto-detect)", "infer provider from GGUF / URL / port"),
            ("llama.cpp", "llama.cpp", "local llama-server / GGUF"),
            ("ollama", "Ollama", "local Ollama (:11434)"),
            ("docker-model-runner", "Docker Model Runner", "Docker Desktop Model Runner (:12434)"),
            ("lm-studio", "LM Studio", "LM Studio local server (:1234)"),
            ("vllm", "vLLM", "vLLM OpenAI server (:8000)"),
            ("remote", "OpenAI / Remote API", "any remote OpenAI-compatible /v1 API"),
        ]
        fields = [
            Field("name", "Name", help="unique identifier (no / or ..)"),
            Field("provider", "Provider", "choice", prov_choices, help="provider group in Endpoints screen"),
            Field("runtime_backend", "Backend / Format", "choice", [
                ("", "(auto-detect)", "infer MLX / GGUF from Ollama metadata or model name"),
                ("mlx", "MLX (Apple Silicon)", "Apple MLX / Metal backend"),
                ("llamacpp", "GGUF / llama.cpp", "GGUF weights via llama.cpp"),
                ("safetensors", "Safetensors", "standard Safetensors weights"),
            ], help="differentiates Apple MLX vs GGUF / Safetensors"),
            Field("base_url", "Base URL (/v1)", help="passed to gbench as --remote-endpoint"),
            Field("model", "Model id (--models)", help="model id served by the endpoint (or HF id)"),
            Field("served_model_id", "Served model id", help="optional --served-model-id override"),
            Field("quant", "Quantization", help="e.g. Q4_K_M, Q8_0, BF16, FP8 (auto-detected if empty)"),
            Field("tokenizer", "Tokenizer (--tokenizer)", help="HF tokenizer id, e.g. google/gemma-3-4b-it"),
            Field("api_key_env", "API key env var", help="name of env var holding the API key (never the key)"),
            Field("gguf", "GGUF file (optional)", help="gbench-tui starts llama-server for it on the URL's port"),
            Field("lora", "LoRA GGUF (picker)", "picker", [self.pick_lora_path],
                  help="Enter to pick local *-lora*.gguf adapter or clear to base"),
            Field("lora_scale", "LoRA scale", "float", help="1.0 = --lora; other values pass --lora-scaled", min_val=0.0),
            Field("adapter_name", "LoRA tag / label", help="sent to gbench as --tags lora:<label> (auto if empty)"),
            Field("ctx", "llama-server ctx", "int", help="total context size for llama-server", min_val=512),
            Field("parallel", "llama-server slots", "int", help="concurrent slots (each gets ctx/slots)", min_val=1),
            Field("extra_args", "llama-server extra args"),
            Field("notes", "Notes"),
        ]
        vals = {f.key: getattr(e, f.key) for f in fields}
        old = e.name
        while self.form(("New endpoint" if new else f"Endpoint · {old}"), fields, vals, done_label="Save"):
            new_name = str(vals["name"] or "").strip()
            if not new_name or "/" in new_name or "\\" in new_name or new_name in (".", ".."):
                self.ui.message("Endpoint name must be non-empty and cannot contain '/' or '..'.", color=T.RED)
                continue
            others = {x.name for x in self.s.endpoints if x is not e}
            if new_name in others:
                self.ui.message(f"An endpoint named '{new_name}' already exists.", color=T.RED)
                continue
            vals["name"] = new_name
            vals["quant"] = config.normalize_quant(vals.get("quant", ""))
            vals["adapter_name"] = config.normalize_adapter(vals.get("adapter_name", ""))
            if not new and new_name != old and servers.server_pid(e):
                servers.stop_server(e)
            for k, v in vals.items():
                setattr(e, k, v)
            if new:
                self.s.endpoints.append(e)
            elif new_name != old:
                self.st.ep_ok.pop(old, None)
            if self.s.active in ("", old):
                self.s.active = e.name
            self.save()
            self.st.probe_all()
            self.ui.notify(f"✔ saved endpoint {e.name}", T.GREEN)
            return
