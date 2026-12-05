"""Run, Arena & Live screens: direct native `gbench` execution with smooth 30fps live progress & logs."""
from __future__ import annotations

import curses
import time
from dataclasses import replace
from pathlib import Path

from .. import catalog, config, results as R, runner
from .. import theme as T
from ..ui import ESC, SIGINT, SPIN, UI, dur
from .common import Field


class RunMixin:
    def screen_run(self):
        if not self.s.endpoints:
            self.ui.message("Add an endpoint first (1 · Endpoints).", color=T.YELLOW)
            return
        if runner.effective_snapshot()["active"]:
            self.screen_live()
            return

        ep = self.s.endpoint() or self.s.endpoints[0]
        d = self.s.run
        vals = {
            "endpoint": ep.name,
            "lora": ep.lora,
            "lora_scale": ep.lora_scale,
            "tier": d.tier if d.tier in runner.TIERS else "evals",
            "preset": "",
            "evals": list(d.evals),
            "golden_tasks": list(d.golden_tasks),
            "scenarios": list(d.scenarios),
            "eval_limit": d.eval_limit,
            "max_output_tokens": d.max_output_tokens,
            "thinking": d.thinking,
            "temperature": d.temperature,
            "concurrency": d.concurrency,
            "suite_timeout": d.suite_timeout,
            "perf_mode": d.perf_mode,
            "shard": d.shard,
            "skip_existing": d.skip_existing,
            "dry_run": False,
        }

        ep_choices = [
            (
                e.name,
                e.name + (f" [{e.effective_adapter}]" if e.effective_adapter else ""),
                e.base_url + (f" · {e.model}" if e.model else ""),
            )
            for e in self.s.endpoints
        ]
        presets = self.s.all_presets()
        preset_choices = [("", "(custom — configure below)", "run a single gbench tier")] + [
            (k, p.get("label", k), p.get("desc", "")) for k, p in presets.items()
        ]
        tier_choices = [(k, k, desc) for k, desc in runner.TIERS.items()]

        def effective_ep(v) -> config.Endpoint:
            base = self.s.endpoint(v["endpoint"]) or ep
            lora_p = str(v.get("lora") or "").strip()
            scale = float(v.get("lora_scale") if v.get("lora_scale") is not None else base.lora_scale)
            if lora_p != base.lora or abs(scale - base.lora_scale) > 1e-6:
                ad = config.detect_adapter(lora_p) if lora_p else ""
                return replace(base, lora=lora_p, lora_scale=scale, adapter_name=ad)
            return base

        def on_change(v):
            chosen = self.s.endpoint(v["endpoint"])
            if chosen and v.get("_last_ep") != chosen.name:
                v["_last_ep"] = chosen.name
                v["lora"] = chosen.lora
                v["lora_scale"] = chosen.lora_scale

        def do_probe(flag: str):
            cur_ep = effective_ep(vals)
            sp = self.spec_from(vals, cur_ep)
            res = self.ui.busy(f"running gbench {flag}…", runner.run_probe, sp, self.s, flag)
            status_s = "✔ OK (exit 0)" if res["ok"] else f"✗ exit {res['exit_code']}"
            lines = [f"$ gbench {' '.join(res['argv'])}", f"Status: {status_s}", ""]
            lines += (res["output"] or "(no output)").splitlines()
            self.ui.pager(f"gbench {flag}", [self._log_segs(ln) for ln in lines], sub=status_s)

        def show_run_guide():
            choice = self.ui.choose(
                "How gbench Runs & Tiers Work",
                [
                    ("tui", "Read quick guide here in TUI", "explains evals, golden, perf, quality, preflight & full run lifecycle"),
                    ("web", "Open interactive Docs in browser (docs.html)", "full visual documentation, tutorial, CLI & provider guide"),
                ],
            )
            if choice == "web":
                self.open_docs_web()
            elif choice == "tui":
                md = (
                    "# How a Complete `gbench` Run Works\n\n"
                    "Every run executes Google DeepMind's `python -m gbench.cli` directly against your chosen endpoint:\n\n"
                    "1. **Server / Model check**: If your endpoint is a local GGUF, `gbt` starts `llama-server` (with `--lora` / `--lora-scaled` if attached) and waits for `/health`. For Ollama, Docker Model Runner, LM Studio, vLLM or APIs, it probes `/v1/models`.\n"
                    "2. **Execution**: `gbench` sends evaluation prompts to `--remote-endpoint`, tracks live progress via `ProgressTracker`, and streams logs to **4 · Live run**.\n"
                    "3. **Verbatim Artifacts**: `gbench` writes exact JSON summaries, per-sample traces, scaffold fingerprints, and hardware metadata into a timestamped folder inside `results_dir`.\n"
                    "4. **Analysis**: Inspect scores & traces in **5 · Results**, rank variants in **6 · Leaderboard** (Radar + Pareto HTML), or sync to **SQLite & Datasette (`S`)**.\n\n"
                    "## What Each Tier Does\n\n"
                    "- **`evals` (default)**: Runs official academic & coding benchmark suites grouped by category (**Coding**, **Math**, **General Knowledge**, **Long Context**, **Tool Use**, **Multimodal**). Set `Samples / suite` to e.g. `20` for a fast stratified check, or `0` for the full benchmark.\n"
                    "- **`golden`**: Runs the **16-task Golden Set** — fast deterministic sanity tests covering chat templates, JSON formatting, math, code, tool calling, and safety. Great for verifying a new serving config.\n"
                    "- **`perf`**: Measures real-world inference speed (**decode tok/s**, **prompt tok/s**, **TTFT ms**) via `--personal` (single stream) or `--serving-only --preset quick`.\n"
                    "- **`quality`**: Runs end-to-end **GemmaClaw** agentic quality scenarios testing multi-turn reasoning and tool reliability.\n"
                    "- **`preflight`**: Checks suite dependencies, datasets, and tokenizer access locally without sending prompts to the model.\n\n"
                    "## Presets vs Single Tier\n\n"
                    "- Pick a **Preset** (e.g. `Smoke`, `Core ★`, `Coding & Math`) to chain multiple tiers automatically (e.g. `golden` → `evals` → `perf`) in one click.\n"
                    "- Leave Preset on `(custom)` to run a single tier with full control over suites, sample limits, thinking mode, temperature, and sharding.\n"
                )
                w = max(24, self.ui.size()[1] - 6)
                self.ui.pager("gbench Run & Tiers Guide", self.ui.markdown(md, w), sub="press h from Home anytime to open Docs in browser")

        def fields_for(v):
            cur_ep = self.s.endpoint(v["endpoint"]) or ep
            fs = [
                Field("endpoint", "Endpoint", "choice", ep_choices, help="↑↓ or ←→ to switch endpoint"),
            ]
            if cur_ep.gguf:
                fs += [
                    Field("lora", "LoRA GGUF (override)", "picker", [self.pick_lora_path],
                          help="optional LoRA .gguf adapter passed via llama-server --lora / --lora-scaled + gbench --tags"),
                    Field("lora_scale", "LoRA scale", "float", help="1.0 = --lora; other values pass --lora-scaled", min_val=0.0),
                ]
            fs += [
                Field("preset", "Preset (optional)", "choice", preset_choices, help="run a multi-step gbench preset"),
            ]
            if not v.get("preset"):
                fs.append(Field("tier", "gbench tier", "choice", tier_choices))
                t = v["tier"]
                if t == "golden":
                    fs.append(Field("golden_tasks", "Golden tasks", "picker", [self.pick_golden],
                                    help="empty = all 16 Golden Set tasks"))
                elif t in ("evals", "preflight"):
                    fs += [
                        Field("evals", "Eval suites", "picker", [self.pick_suites],
                              help="Enter to pick from gbench's live catalog"),
                        Field("max_output_tokens", "Max output tokens", "int", min_val=64),
                    ]
                    if t == "evals":
                        fs += [
                            Field("eval_limit", "Samples / suite (0 = all)", "int", min_val=0),
                            Field("concurrency", "Concurrency", "int", min_val=1),
                            Field("suite_timeout", "Suite timeout (s)", "int", min_val=30),
                            Field("shard", "Shard (optional i/N)", "text", help="e.g. 1/4 for distributed sharding"),
                        ]
                elif t == "perf":
                    fs.append(Field("perf_mode", "Perf mode", "choice", [
                        ("personal", "--personal", "single-stream decode tok/s & TTFT on this device"),
                        ("quick", "--serving-only --preset quick", "quick serving benchmark"),
                    ]))
                elif t == "quality":
                    fs.append(Field("scenarios", "Scenarios (optional)", "text", help="space/comma separated GemmaClaw scenarios"))
                if t != "perf":
                    fs += [
                        Field("thinking", "Thinking (--eval-thinking)", "bool"),
                        Field("temperature", "Temperature (empty = default)", "text"),
                    ]
                fs += [
                    Field("skip_existing", "Skip existing (--skip-existing)", "bool"),
                    Field("__compat", "◈ Compatibility Check (gbench × Harness Lens)", "action",
                          [lambda: self.show_compatibility_check(effective_ep(vals), suites=vals.get("evals") or [])],
                          help="verify ctx, tool calls, Docker sandbox & target harness dimensions before running"),
                    Field("__dry_run", "◇ Dry Run preview (--dry-run)", "action", [lambda: do_probe("--dry-run")],
                          help="validate flags & inspect gbench's exact execution plan without running"),
                    Field("__preflight", "◇ Preflight check (--preflight)", "action", [lambda: do_probe("--preflight")],
                          help="verify suite prerequisites & tokenizers without calling the model"),
                    Field("__guide", "? Run & Tiers Guide (TUI / Web Docs)", "action", [show_run_guide],
                          help="learn what evals, golden, perf, quality & preflight do + full run lifecycle"),
                ]
            else:
                fs.append(
                    Field("__guide", "? Run & Tiers Guide (TUI / Web Docs)", "action", [show_run_guide],
                          help="learn what presets, tiers & a complete gbench run do")
                )
            return fs

        def preview(y: int, max_h: int):
            w = self.ui.size()[1]
            cur_ep = effective_ep(vals)
            ch = min(max_h, 7)
            ad = cur_ep.effective_adapter
            cur_tier = vals.get("tier", "evals")
            badge = f"LoRA: {ad}" if ad else f"tier: {cur_tier}"
            self.ui.card(
                y, 2, ch, w - 4,
                title="Tier Info & gbench Command Preview",
                color=T.RULE,
                title_color=T.CYAN,
                badge=badge,
                badge_color=T.PINK if ad else T.tier_color(cur_tier),
            )
            if vals.get("preset"):
                specs = runner.specs_for_preset(cur_ep, vals["preset"], self.s)
                pinfo = presets.get(vals["preset"], {})
                guide_txt = f"Preset: {pinfo.get('desc', '')}  (steps: {' → '.join(s.tier for s in specs)})"
                cmd = f"Multi-step preset '{vals['preset']}' ({len(specs)} steps): " + " → ".join(s.tier for s in specs)
            else:
                sp = self.spec_from(vals, cur_ep)
                guide_txt = f"[{cur_tier.upper()}] {runner.TIER_SHORT_GUIDE.get(cur_tier, '')}"
                cmd = runner.command_preview(sp, results_dir=str(self.s.results_path / "<run_id>"))
                eta, src = runner.estimate_duration_seconds(sp, self._runs_cache)
                if eta and ch >= 7:
                    self.ui.put(y + ch - 2, 4, f"est. ~{dur(eta)} (from prior {src})", self.ui.color(T.DIM), maxw=max(0, w - 8))
            self.ui.put(y + 1, 4, guide_txt, self.ui.color(T.PALE), maxw=max(0, w - 8))
            self._draw_cmd_highlighted(y + 2, 4, cmd, max(20, w - 8), max(1, ch - 4))

        vals["_last_ep"] = ep.name
        if not self.form("Run gbench", lambda: fields_for(vals), vals, done_label="Start gbench", on_change=on_change, extra=preview, extra_h=7):
            return

        cur_ep = effective_ep(vals)
        self.s.active = cur_ep.name if self.s.endpoint(cur_ep.name) else ep.name
        d.tier = vals["tier"]
        d.evals = list(vals["evals"])
        d.golden_tasks = list(vals["golden_tasks"])
        d.eval_limit = int(vals["eval_limit"])
        d.max_output_tokens = int(vals["max_output_tokens"])
        d.thinking = bool(vals["thinking"])
        d.temperature = str(vals["temperature"]).strip()
        d.concurrency = int(vals["concurrency"])
        d.suite_timeout = int(vals["suite_timeout"])
        d.perf_mode = vals["perf_mode"]
        d.shard = str(vals["shard"]).strip()
        d.skip_existing = bool(vals["skip_existing"])
        self.save()

        if vals.get("preset"):
            specs = runner.specs_for_preset(cur_ep, vals["preset"], self.s)
            err = runner.start_batch(specs, self.s, label=f"Preset {vals['preset']}")
        else:
            err = runner.start(self.spec_from(vals, cur_ep), self.s)
        if err:
            self.ui.message(err, title="Could not start gbench", color=T.RED)
            return
        self.screen_live()

    @staticmethod
    def spec_from(v: dict, ep: config.Endpoint) -> runner.RunSpec:
        sc_raw = v.get("scenarios") or []
        if isinstance(sc_raw, str):
            sc_list = [x.strip() for x in sc_raw.replace(",", " ").split() if x.strip()]
        else:
            sc_list = list(sc_raw)
        return runner.RunSpec(
            endpoint=ep,
            tier=v["tier"],
            evals=list(v.get("evals") or ["gsm8k"]),
            golden_tasks=list(v.get("golden_tasks") or []),
            scenarios=sc_list,
            eval_limit=int(v.get("eval_limit", 20)),
            max_output_tokens=int(v.get("max_output_tokens", 4096)),
            thinking=bool(v.get("thinking", False)),
            temperature=str(v.get("temperature", "")).strip(),
            concurrency=int(v.get("concurrency", 2)),
            suite_timeout=int(v.get("suite_timeout", 3600)),
            perf_mode=str(v.get("perf_mode", "personal")),
            shard=str(v.get("shard", "")).strip(),
            skip_existing=bool(v.get("skip_existing", False)),
            dry_run=bool(v.get("dry_run", False)),
        )

    def screen_arena(self):
        """Arena: Contenders comparison (models/quants/LoRAs) OR LoRA Scale Arena (0.0, 0.5, 0.75, 1.0, 1.25)."""
        ui = self.ui
        if not self.s.endpoints:
            ui.message("Add endpoints first (1 · Endpoints).", color=T.YELLOW)
            return
        if runner.effective_snapshot()["active"]:
            self.screen_live()
            return
        mode = ui.choose("Arena Mode", [
            ("contenders", "Contenders Arena (Models / Quants / LoRAs)", "run the same gbench preset across multiple selected endpoints"),
            ("lora_scale", "LoRA Scale Arena (Base + Scale Sweep)", "test 1 GGUF model + LoRA across scales (e.g. 0.0, 0.5, 0.75, 1.0, 1.25)"),
        ])
        if mode is None:
            return
        presets = self.s.all_presets()
        if mode == "lora_scale":
            gguf_eps = [e for e in self.s.endpoints if e.gguf]
            if not gguf_eps:
                ui.message("LoRA Scale Arena requires a local GGUF endpoint (llama-server).\nAdd one in 1 · Endpoints (g or F).",
                           title="LoRA Scale Arena", color=T.YELLOW)
                return
            ep = ui.choose(
                "Select base GGUF endpoint",
                [(e, e.name, f"{e.effective_quant or 'GGUF'} · {Path(e.gguf).name}") for e in gguf_eps],
            )
            if ep is None:
                return
            lora_path = self.pick_lora_path(ep.lora)
            if not lora_path:
                return
            scales_raw = ui.edit(
                "LoRA scales (comma/space separated; 0.0 = base)",
                "0.0, 0.5, 0.75, 1.0, 1.25",
                hint="runs llama-server --lora-scaled for each scale & tags runs in gbench",
            )
            if not scales_raw:
                return
            try:
                scales = [float(x) for x in scales_raw.replace(",", " ").split() if x.strip()]
            except ValueError:
                ui.message("Invalid scale numbers. Example: 0.0, 0.5, 0.75, 1.0", title="LoRA Scale Arena", color=T.RED)
                return
            if not scales:
                return
            p_choice = ui.choose(
                "Select gbench Preset for LoRA Scale Arena",
                [(k, p.get("label", k), p.get("desc", "")) for k, p in presets.items()],
            )
            if not p_choice:
                return
            specs = runner.build_lora_scale_arena_specs(ep, lora_path, scales, p_choice, self.s)
            err = runner.start_batch(specs, self.s, label=f"LoRA Arena ({Path(lora_path).stem})")
            if err:
                ui.message(err, title="LoRA Scale Arena", color=T.RED)
                return
            self.screen_live()
            return

        items = [
            (
                e.name,
                e.name + (f" [{e.effective_adapter}]" if e.effective_adapter else ""),
                " · ".join(x for x in (e.effective_quant, e.base_url) if x),
            )
            for e in self.s.endpoints
        ]
        picked_names = self.multi_pick("Select contenders for Arena (Space toggles · Enter next)", items, {e.name for e in self.s.endpoints})
        if not picked_names:
            return
        p_choice = ui.choose(
            "Select gbench Preset for Arena",
            [(k, p.get("label", k), p.get("desc", "")) for k, p in presets.items()],
        )
        if not p_choice:
            return
        eps = [e for e in self.s.endpoints if e.name in picked_names]
        specs = runner.build_arena_specs(eps, p_choice, self.s, stop_between=True)
        err = runner.start_batch(specs, self.s, label=f"Arena ({p_choice})")
        if err:
            ui.message(err, title="Arena", color=T.RED)
            return
        self.screen_live()

    screen_sweep = screen_arena

    def pick_golden(self, current):
        cat = catalog.load()
        groups: dict[str, list[dict]] = {}
        for g in cat["golden"]:
            cat_name = (g.get("category") or "other").replace("_", " ").upper()
            groups.setdefault(cat_name, []).append(g)
        items: list[tuple[str | None, str, str]] = []
        for cat_name in sorted(groups.keys()):
            grp = sorted(groups[cat_name], key=lambda x: x["id"])
            items.append((None, f"{cat_name} ({len(grp)})", ""))
            for g in grp:
                items.append((g["id"], g["id"], g.get("description") or g.get("title") or ""))
        return self.multi_pick("Select Golden Set Tasks by Category (empty = all 16)", items, set(current or []))

    def pick_suites(self, current):
        cat = catalog.load()
        pillar_order = list(cat.get("pillars") or [])
        groups: dict[str, list[dict]] = {}
        for s in cat["suites"]:
            p = s.get("pillar") or "OTHER"
            groups.setdefault(p, []).append(s)
        ordered_pillars = [p for p in pillar_order if p in groups] + sorted(
            p for p in groups if p not in pillar_order
        )
        items: list[tuple[str | None, str, str]] = []
        for p in ordered_pillars:
            grp = sorted(groups[p], key=lambda x: (not x.get("light"), x["name"]))
            items.append((None, f"{p.upper()} ({len(grp)})", ""))
            for s in grp:
                req = f" [{', '.join(s['needs'])}]" if s.get("needs") else ""
                desc = s.get("description", "")
                if desc.startswith("Pillar:"):
                    parts = [x.strip() for x in desc.split(" · ") if not x.strip().startswith("Pillar:")]
                    desc = " · ".join(parts)
                note = f"{desc}{req}".strip() or p
                items.append((s["name"], ("★ " if s.get("light") else "  ") + s["name"], note))
        picked = self.multi_pick("Select gbench Eval Suites by Category (★ = fast local · c = toggle category)", items, set(current or []))
        return picked if picked is not None else current

    def _draw_pipeline(self, y: int, x: int, w: int, phase: str):
        ui = self.ui
        stages = [("server", "Server"), ("running", "gbench"), ("done", "Done")]
        order = {k: i for i, (k, _) in enumerate(stages)}
        cur_idx = order.get(phase, 2 if phase in ("failed", "cancelled") else 1)
        cx = x
        for i, (_key, label) in enumerate(stages):
            if cx >= x + w - 10:
                break
            if i:
                conn_col = T.GREEN if i <= cur_idx and phase not in ("failed", "cancelled") else T.RULE_DIM
                cx += ui.put(y, cx, " ─── ", ui.color(conn_col))
            if phase in ("failed", "cancelled") and i == 2:
                icon = "✗" if phase == "failed" else "■"
                col = T.RED if phase == "failed" else T.YELLOW
                lab = "Failed" if phase == "failed" else "Cancelled"
                cx += ui.soft_pill(y, cx, f"{icon} {lab}", fg=col, bg=T.BAR_ALT, bold=True)
            elif i < cur_idx or (phase == "done" and i == 2):
                cx += ui.soft_pill(y, cx, f"✔ {label}", fg=T.GREEN, bg=T.BAR_ALT, bold=(i == 2))
            elif i == cur_idx:
                cx += ui.pill(y, cx, f"{SPIN[int(self.tick) % len(SPIN)]} {label}", fg=T.INK, bg=T.PINK, bold=True)
            else:
                cx += ui.put(y, cx, f"○ {label}", ui.color(T.DIM))

    def screen_live(self):
        ui = self.ui
        init_snap = runner.effective_snapshot()
        if init_snap["phase"] == "idle":
            ui.message("No gbench run in progress. Start one in 2 · Run, 3 · Arena, or via CLI/MCP.")
            return
        follow = True
        wrap_lines = False
        top = 0
        left = 0
        prev_dropped = init_snap["dropped"]
        attached_ext: dict | None = dict(init_snap) if init_snap.get("external") else None
        while True:
            self.tick = ui.anim_phase(9.0)
            L = runner.effective_snapshot()
            if L.get("external") and L["active"]:
                attached_ext = dict(L)
            elif attached_ext is not None and not L["active"] and L["phase"] == "idle":
                # The external CLI/MCP run we were watching has completed — load final verdict from gbtui.json!
                fin = dict(attached_ext)
                fin["active"] = False
                fin["phase"] = "done"
                fin["finished"] = fin.get("finished") or time.time()
                rdir = fin.get("result_dir") or ""
                if rdir:
                    meta_p = Path(rdir) / "gbtui.json"
                    if meta_p.is_file():
                        try:
                            import json as _json
                            meta_d = _json.loads(meta_p.read_text(encoding="utf-8"))
                            st = str(meta_d.get("status") or "ok")
                            fin["phase"] = "done" if st == "ok" else st
                            fin["finished"] = float(meta_d.get("finished") or fin["finished"])
                            fin["rc"] = meta_d.get("exit_code")
                        except (OSError, ValueError):
                            pass
                L = fin
            h, w = ui.size()
            self.scr.erase()
            spec = L["spec"]
            batch = L.get("batch") or {}
            b_str = f" · {batch['label']} {batch['index']}/{batch['total']}" if batch.get("total", 0) > 1 else ""
            ep_name = spec.endpoint.name if spec else (L.get("endpoint_name") or "")
            ep_url = spec.endpoint.base_url if spec else (L.get("endpoint_url") or "")
            ad_name = (spec.endpoint.effective_adapter if spec else (L.get("adapter") or ""))
            tier_name = spec.tier if spec else (L.get("tier") or "")
            ad_str = f" [{ad_name}]" if ad_name else ""
            ext_prefix = f"[{str(L.get('origin') or 'cli').upper()} · pid {L.get('pid')}] " if L.get("external") else ""
            sub = ext_prefix + (f"{ep_name}{ad_str} · {tier_name}" if ep_name else tier_name) + b_str
            el = (L["finished"] or time.time()) - L["started"] if L["started"] else 0
            ui.header("Live run", sub, right_badge=(f"⏱ {dur(el)}", T.PINK if L["active"] else T.MUTED), tick=self.tick)

            top_h = 6
            pcol = T.VIOLET if L["active"] else T.status_color(L["phase"])
            card_badge = (
                f"{str(L.get('origin') or 'cli').upper()} · {L['phase'].upper()}"
                if L.get("external")
                else L["phase"].upper()
            )
            ui.card(3, 2, top_h, w - 4, title=L["run_id"] or "gbench", color=pcol, title_color=T.PINK if L["active"] else pcol,
                    badge=card_badge, badge_color=T.status_color(L["phase"]))
            self._draw_pipeline(4, 4, w - 8, L["phase"])
            ep_info = f"endpoint: {ep_url}" + (f" · LoRA: {ad_name}" if ad_name else "") if ep_url else ""
            ui.put(5, 4, ep_info, ui.color(T.MUTED), maxw=max(0, w - 10))

            d, t = L["progress"]
            if L["active"]:
                if t:
                    rate_s = ""
                    if d > 0 and d <= t and el > 2:
                        rate = d / el
                        rem = (el / d) * (t - d)
                        rate_s = f" · {rate:.2f}/s · ETA {dur(rem)}"
                    lbl = f"{d}/{t} {L['current']}{rate_s}"
                    sm = ui.smooth("live_prog", d / t, speed=12.0)
                    ui.progress(6, 4, max(8, w - len(lbl) - 16), sm, lbl[: max(10, w - 24)], show_pct=True)
                else:
                    lbl = L["current"] or {"server": "starting llama-server…", "running": "running gbench…"}.get(L["phase"], "")
                    ui.wave_bar(6, 4, max(8, min(44, w - len(lbl) - 14)), self.tick, label=lbl[: max(10, w - 24)])
            else:
                if L["run_id"] != self._last_live_id:
                    self._last_live_id = L["run_id"]
                    self._last_live_headline = ""
                    if L["result_dir"]:
                        run_obj = R.load_run(Path(L["result_dir"]))
                        self._last_live_headline = run_obj.headline if run_obj else ""
                verdict = self._last_live_headline or L["error"] or f"finished ({L['phase']})"
                ui.put(6, 4, ("✔ " if L["phase"] == "done" else "✗ " if L["phase"] == "failed" else "■ ") + verdict,
                       ui.color(T.status_color(L["phase"]), None, True), maxw=max(0, w - 28))
                if L["result_dir"]:
                    ui.pill(6, max(6, w - 23), "r ▸ inspect", fg=T.INK, bg=T.GREEN, bold=True)

            oy = 3 + top_h + 1
            oh = max(4, h - oy - 2)
            raw_lines = L["lines"]
            if not follow and L["dropped"] > prev_dropped:
                top = max(0, top - (L["dropped"] - prev_dropped))
            prev_dropped = L["dropped"]
            lines = [part for ln in raw_lines for part in UI.wrap(ln, max(20, w - 8))] if wrap_lines else raw_lines
            view = max(1, oh - 2)
            max_top = max(0, len(lines) - view)
            top = max_top if follow else max(0, min(top, max_top))
            max_lw = max((len(ln) for ln in lines[top: top + view]), default=0)
            left = max(0, min(left, max(0, max_lw - max(10, w - 10))))
            obadge = f"● FOLLOW · {len(raw_lines)} lines" if follow else f"PAUSED {top + 1}/{max(1, len(lines))}"
            ui.card(oy, 2, oh, w - 4, title="gbench Output", color=T.RULE, title_color=T.CYAN,
                    badge=obadge, badge_color=T.GREEN if follow else T.YELLOW)
            for i in range(view):
                j = top + i
                if j >= len(lines):
                    break
                ui.segs(oy + 1 + i, 4, self._log_segs(lines[j]), maxw=max(0, w - 8), skip=0 if wrap_lines else left)
            ui.scrollbar(oy + 1, w - 3, view, top, view, len(lines))

            if L["active"]:
                hint = "c cancel · b back (keeps running) · ↑↓ scroll · ←→ pan · w wrap · f follow"
            else:
                hint = ("r results · " if L["result_dir"] else "") + "b back · ↑↓ scroll · ←→ pan · w wrap"
            ui.footer(hint)
            ui.flush()
            k = ui.key(33 if L["active"] else 250)  # ~30 FPS while running
            if k is None or k == "RESIZE":
                continue
            if k in ("b", "q", ESC, SIGINT):
                return
            if k == "c" and L["active"]:
                if ui.confirm("Cancel the active gbench run?"):
                    runner.cancel_active()
                    ui.notify("■ cancelling gbench…", T.YELLOW)
            elif k in (curses.KEY_UP, "k"):
                follow, top = False, max(0, top - 1)
            elif k in (curses.KEY_DOWN, "j"):
                top = min(max_top, top + 1)
                if top >= max_top:
                    follow = True
            elif k == curses.KEY_PPAGE:
                follow, top = False, max(0, top - view)
            elif k == curses.KEY_NPAGE:
                top = min(max_top, top + view)
                if top >= max_top:
                    follow = True
            elif k in ("g", curses.KEY_HOME):
                follow, top = False, 0
            elif k == curses.KEY_LEFT and not wrap_lines:
                left = max(0, left - 8)
            elif k == curses.KEY_RIGHT and not wrap_lines:
                left += 8
            elif k == "w":
                wrap_lines = not wrap_lines
                left = 0
                ui.notify("line wrap " + ("ON" if wrap_lines else "OFF"), T.CYAN, 1.5)
            elif k in ("f", "G", curses.KEY_END):
                follow = True
            elif k == "r" and not L["active"] and L["result_dir"]:
                run = R.load_run(Path(L["result_dir"]))
                if run:
                    self.run_detail(run)
