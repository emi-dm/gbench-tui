"""Run, Batch & Live screens: direct native `gbench` execution with smooth 30fps live progress & logs."""
from __future__ import annotations

import curses
import sys
import time
from pathlib import Path

from .. import catalog, config, docker_runtime, jobs, results as R, runner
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
            "runtime": docker_runtime.normalize_runtime(d.runtime),
            "dry_run": False,
        }

        ep_choices = [
            (
                e.name,
                e.name,
                e.base_url + (f" · {e.model}" if e.model else ""),
            )
            for e in self.s.endpoints
        ]
        presets = self.s.all_presets()
        preset_choices = [("", "(custom — configure below)", "run a single gbench tier")] + [
            (k, p.get("label", k), p.get("desc", "")) for k, p in presets.items()
        ]
        tier_choices = [(k, k, desc) for k, desc in runner.TIERS.items()]
        runtime_choices = [
            ("auto", "auto (recommended)", "macOS: Linux Docker for cruxeval/lcb/codeforces/nestful/acebench/scicode · Linux/sbx: native"),
            ("docker", "docker (Linux container)", "always run gbench inside gbench-tui/gbench:latest (avoid for bigcodebench/swe_bench_*)"),
            ("host", "host (native Python)", "always run gbench directly on this machine"),
        ]

        def effective_ep(v) -> config.Endpoint:
            return self.s.endpoint(v["endpoint"]) or ep

        def ensure_docker_if_needed(cur_rt: str, cur_tier: str, cur_evals: list[str]) -> bool:
            use_dk, _ = docker_runtime.resolve_runtime(cur_rt, cur_tier, cur_evals, self.s)
            if not use_dk:
                return True
            st = docker_runtime.runtime_status(self.s)
            if not st["running"]:
                self.ui.message(
                    f"Docker daemon is not running ({st['error']}).\nStart Docker Desktop / dockerd or switch Runtime back to host.",
                    title="Docker runtime not ready",
                    color=T.RED,
                )
                return False
            if st["image_ready"]:
                return True
            ans = self.ui.choose(
                f"Docker image '{st['image']}' is not built yet",
                [
                    ("build", "Build gbench Linux Docker image now (one-time ~2-4 min)", f"runs docker build -f {st['dockerfile']}"),
                    ("cancel", "Cancel", "build later with `gbt docker build`"),
                ],
            )
            if ans != "build":
                return False

            def _do_build(say):
                res = docker_runtime.build_image(settings=self.s, on_line=say)
                return bool(res.get("ok"))

            ok = self.live_task(f"Build {st['image']}", _do_build)
            if not ok:
                self.ui.message("Docker build failed. Check the log or run `gbt docker build` in a terminal.", title="Docker build", color=T.RED)
                return False
            self.ui.notify(f"✔ built {st['image']}", T.GREEN, 3.0)
            return True

        def do_build_docker_image():
            st = docker_runtime.runtime_status(self.s)
            if not st["running"]:
                self.ui.message(f"Docker daemon is not running ({st['error']}).", title="Docker", color=T.RED)
                return

            def _do_build(say):
                res = docker_runtime.build_image(settings=self.s, on_line=say)
                return bool(res.get("ok"))

            ok = self.live_task(f"Build {st['image']}", _do_build)
            if ok:
                self.ui.notify(f"✔ built {st['image']}", T.GREEN, 3.0)

        def do_probe(flag: str):
            cur_ep = effective_ep(vals)
            if not self._ensure_tokenizer(cur_ep):
                return
            if not ensure_docker_if_needed(vals["runtime"], vals["tier"], list(vals.get("evals") or [])):
                return
            sp = self.spec_from(vals, cur_ep)
            res = self.ui.busy(f"running gbench {flag}…", runner.run_probe, sp, self.s, flag)
            status_s = "✔ OK (exit 0)" if res["ok"] else f"✗ exit {res['exit_code']}"
            lines = [f"$ gbench {' '.join(res['argv'])}", f"Runtime: {res.get('runtime', 'host')} · Status: {status_s}", ""]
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
                    "1. **Server / Model check**: If your endpoint is a local GGUF, `gbt` starts `llama-server` and waits for `/health`. For Ollama, Docker Model Runner, LM Studio, vLLM or APIs, it probes `/v1/models`.\n"
                    "2. **Execution**: `gbench` sends evaluation prompts to `--remote-endpoint`, tracks live progress via `ProgressTracker`, and streams logs to **4 · Live run**.\n"
                    "3. **Verbatim Artifacts**: `gbench` writes exact JSON summaries, per-sample traces, scaffold fingerprints, and hardware metadata into a timestamped folder inside `results_dir`.\n"
                    "4. **Analysis**: Inspect scores & traces in **5 · Results**, rank variants in **6 · Leaderboard** (Radar + Pareto HTML), or sync to **SQLite (`S`)**.\n\n"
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
            fs = [
                Field("endpoint", "Endpoint", "choice", ep_choices, help="↑↓ or ←→ to switch endpoint"),
                Field("runtime", "Runtime", "choice", runtime_choices,
                      help="host = native Python · docker = Linux container (cruxeval/lcb on macOS) · auto = smart"),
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
                    Field("__dry_run", "◇ Dry Run preview (--dry-run)", "action", [lambda: do_probe("--dry-run")],
                          help="validate flags & inspect gbench's exact execution plan without running"),
                    Field("__preflight", "◇ Preflight check (--preflight)", "action", [lambda: do_probe("--preflight")],
                          help="verify suite prerequisites & tokenizers without calling the model"),
                    Field("__build_docker", "◇ Build Linux gbench Docker image", "action", [do_build_docker_image],
                          help="build gbench-tui/gbench:latest (unlocks cruxeval/lcb/nestful on macOS)"),
                    Field("__guide", "? Run & Tiers Guide (TUI / Web Docs)", "action", [show_run_guide],
                          help="learn what evals, golden, perf, quality & preflight do + full run lifecycle"),
                ]
            else:
                fs += [
                    Field("__build_docker", "◇ Build Linux gbench Docker image", "action", [do_build_docker_image],
                          help="build gbench-tui/gbench:latest (unlocks cruxeval/lcb/nestful on macOS)"),
                    Field("__guide", "? Run & Tiers Guide (TUI / Web Docs)", "action", [show_run_guide],
                          help="learn what presets, tiers & a complete gbench run do"),
                ]
            return fs

        def preview(y: int, max_h: int):
            w = self.ui.size()[1]
            cur_ep = effective_ep(vals)
            ch = min(max_h, 7)
            cur_tier = vals.get("tier", "evals")
            badge = f"tier: {cur_tier}"
            self.ui.card(
                y, 2, ch, w - 4,
                title="Tier Info & gbench Command Preview",
                color=T.RULE,
                title_color=T.CYAN,
                badge=badge,
                badge_color=T.tier_color(cur_tier),
            )
            if vals.get("preset"):
                specs = runner.specs_for_preset(cur_ep, vals["preset"], self.s, runtime=vals.get("runtime"))
                pinfo = presets.get(vals["preset"], {})
                guide_txt = f"Preset: {pinfo.get('desc', '')}  (steps: {' → '.join(s.tier for s in specs)})"
                cmd = f"Multi-step preset '{vals['preset']}' ({len(specs)} steps · runtime={vals.get('runtime', 'host')}): " + " → ".join(s.tier for s in specs)
            else:
                sp = self.spec_from(vals, cur_ep)
                guide_txt = f"[{cur_tier.upper()}] {runner.TIER_SHORT_GUIDE.get(cur_tier, '')}"
                cmd = runner.command_preview(sp, results_dir=str(self.s.results_path / "<run_id>"), settings=self.s)
                eta, src = runner.estimate_duration_seconds(sp, self._runs_cache)
                if eta and ch >= 7:
                    self.ui.put(y + ch - 2, 4, f"est. ~{dur(eta)} (from prior {src})", self.ui.color(T.DIM), maxw=max(0, w - 8))
            self.ui.put(y + 1, 4, guide_txt, self.ui.color(T.PALE), maxw=max(0, w - 8))
            eff_tok = runner.effective_tokenizer(cur_ep)
            tok_err = runner.validate_tokenizer_path(eff_tok) if eff_tok else ""
            needs_linux_tip = (
                sys.platform == "darwin"
                and vals.get("runtime", "host") == "host"
                and not vals.get("preset")
                and docker_runtime.spec_needs_linux_container(cur_tier, list(vals.get("evals") or []))
            )
            if not eff_tok or tok_err:
                sug = "" if eff_tok else runner.suggest_local_tokenizer(cur_ep.model)
                warn_s = (
                    f"⚠ {tok_err}"
                    if tok_err
                    else "⚠ Missing --tokenizer (required by gbench; will prompt before run)"
                    + (f" · cache: {sug}" if sug else "")
                )
                self.ui.put(y + 2, 4, warn_s, self.ui.color(T.YELLOW, None, True), maxw=max(0, w - 8))
                self._draw_cmd_highlighted(y + 3, 4, cmd, max(20, w - 8), max(1, ch - 5))
            elif needs_linux_tip:
                self.ui.put(
                    y + 2, 4,
                    "💡 Linux-only suite on macOS — switch Runtime to docker or auto to run in Linux container",
                    self.ui.color(T.CYAN, None, True),
                    maxw=max(0, w - 8),
                )
                self._draw_cmd_highlighted(y + 3, 4, cmd, max(20, w - 8), max(1, ch - 5))
            else:
                self._draw_cmd_highlighted(y + 2, 4, cmd, max(20, w - 8), max(1, ch - 4))

        if not self.form("Run gbench", lambda: fields_for(vals), vals, done_label="Start gbench", extra=preview, extra_h=7):
            return

        cur_ep = effective_ep(vals)
        if not self._ensure_tokenizer(cur_ep):
            return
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
        d.runtime = docker_runtime.normalize_runtime(vals.get("runtime"))
        self.save()

        if vals.get("preset"):
            specs = runner.specs_for_preset(cur_ep, vals["preset"], self.s, runtime=d.runtime)
            for st_sp in specs:
                if not ensure_docker_if_needed(st_sp.runtime, st_sp.tier, list(st_sp.evals)):
                    return
            err = runner.start_batch(specs, self.s, label=f"Preset {vals['preset']}")
        else:
            sp_run = self.spec_from(vals, cur_ep)
            if not ensure_docker_if_needed(sp_run.runtime, sp_run.tier, list(sp_run.evals)):
                return
            err = runner.start(sp_run, self.s)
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
            max_output_tokens=int(v.get("max_output_tokens", 32768)),
            thinking=bool(v.get("thinking", False)),
            temperature=str(v.get("temperature", "")).strip(),
            concurrency=int(v.get("concurrency", 2)),
            suite_timeout=int(v.get("suite_timeout", 3600)),
            perf_mode=str(v.get("perf_mode", "personal")),
            shard=str(v.get("shard", "")).strip(),
            skip_existing=bool(v.get("skip_existing", False)),
            dry_run=bool(v.get("dry_run", False)),
            runtime=docker_runtime.normalize_runtime(v.get("runtime", "auto")),
        )

    def _ensure_tokenizer(self, ep: config.Endpoint) -> bool:
        """Ensure `ep` has a valid effective `--tokenizer`, prompting inline and saving it if missing."""
        eff_tok = runner.effective_tokenizer(ep)
        tok_err = runner.validate_tokenizer_path(eff_tok) if eff_tok else ""
        if eff_tok and not tok_err:
            return True
        sug = "" if eff_tok else runner.suggest_local_tokenizer(ep.model)
        default_val = ep.tokenizer if tok_err else sug
        hint = (
            tok_err
            if tok_err
            else (
                f"gbench requires --tokenizer for '{ep.model or ep.name}' (HF cache match: {sug})"
                if sug
                else f"gbench requires --tokenizer for '{ep.model or ep.name}' (HF org/model or local tokenizer dir)"
            )
        )
        chosen = self.ui.edit(f"Tokenizer for {ep.name} (--tokenizer)", default_val, hint=hint)
        if not chosen or not chosen.strip():
            self.ui.message(
                f"Endpoint '{ep.name}' needs a --tokenizer before running gbench.\n"
                f"Set it in 1 · Endpoints (e) or pass a Hugging Face org/model ID or local tokenizer directory.",
                title="Missing --tokenizer",
                color=T.YELLOW,
            )
            return False
        chosen = chosen.strip()
        path_err = runner.validate_tokenizer_path(chosen)
        if path_err:
            self.ui.message(path_err, title="Invalid tokenizer path", color=T.RED)
            return False
        ep.tokenizer = chosen
        self.save()
        self.ui.notify(f"✔ saved tokenizer {chosen} on {ep.name}", T.GREEN, 3.0)
        return True

    def screen_batch_run(self):
        """Batch run: execute the same gbench preset sequentially across several endpoints (stops llama-server between models)."""
        ui = self.ui
        if not self.s.endpoints:
            ui.message("Add endpoints first (1 · Endpoints).", color=T.YELLOW)
            return
        if runner.effective_snapshot()["active"]:
            self.screen_live()
            return
        presets = self.s.all_presets()
        items = [
            (
                e.name,
                e.name,
                " · ".join(
                    x
                    for x in (
                        e.effective_quant,
                        e.base_url,
                        ("" if runner.effective_tokenizer(e) else "⚠ needs --tokenizer"),
                    )
                    if x
                ),
            )
            for e in self.s.endpoints
        ]
        picked_names = self.multi_pick("Select endpoints for sequential batch run (Space toggles · Enter next)", items, {e.name for e in self.s.endpoints})
        if not picked_names:
            return
        p_choice = ui.choose(
            "Select gbench Preset for Batch run",
            [(k, p.get("label", k), p.get("desc", "")) for k, p in presets.items()],
        )
        if not p_choice:
            return
        eps = [e for e in self.s.endpoints if e.name in picked_names]
        for ep_item in eps:
            if not self._ensure_tokenizer(ep_item):
                return
        specs = runner.build_batch_specs(eps, p_choice, self.s, stop_between=True)
        err = runner.start_batch(specs, self.s, label=f"Batch ({p_choice})")
        if err:
            ui.message(err, title="Batch run", color=T.RED)
            return
        self.screen_live()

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

    def _screen_approvals(self) -> bool:
        """Interactive human approval queue for policy-gated agent runs. Returns True if a job was approved."""
        ui = self.ui
        approved_any = False
        while True:
            pending = jobs.list_pending_approvals()
            if not pending:
                return approved_any
            choices = [
                (
                    pj["job_id"],
                    f"⏳ {pj['job_id']} ({pj.get('origin', 'cli')} · {pj.get('kind', 'run')})",
                    "; ".join((pj.get("approval") or {}).get("reasons") or ["policy gate"]),
                )
                for pj in pending
            ]
            picked = ui.choose(
                f"Pending Agent Run Approvals ({len(pending)})",
                choices,
                hint="Enter to review & approve/deny · Esc back",
            )
            if picked is None:
                return approved_any
            pj = jobs.get_job(picked)
            if not pj:
                continue
            reasons = "\n".join(f"• {r}" for r in ((pj.get("approval") or {}).get("reasons") or []))
            meta = pj.get("meta") or {}
            summary = (
                f"Job: {pj['job_id']} (origin={pj.get('origin')})\n"
                f"Target: {meta.get('endpoint') or meta.get('model') or meta.get('label') or '—'}\n"
                f"Triggers:\n{reasons or '• policy gate'}"
            )
            action = ui.choose(
                summary,
                [
                    ("approve", "✔ Approve & Start Run", "launch worker immediately"),
                    ("deny", "✗ Deny Run", "mark job denied so agent stops waiting"),
                    ("back", "← Back", "leave awaiting approval"),
                ],
            )
            if action == "approve":
                res = jobs.approve_job(picked, approved_by="tui")
                if res.get("ok"):
                    approved_any = True
                    ui.notify(f"✔ Approved {picked} — starting worker…", T.GREEN, 2.5)
                    return True
            elif action == "deny":
                reason = ui.edit(f"Denial reason for {picked}", "Denied in TUI")
                jobs.deny_job(picked, reason=reason or "Denied in TUI", denied_by="tui")
                ui.notify(f"✗ Denied {picked}", T.YELLOW, 2.5)

    def screen_live(self):
        ui = self.ui
        init_snap = runner.effective_snapshot()
        if init_snap["phase"] == "idle":
            if jobs.list_pending_approvals():
                if not self._screen_approvals():
                    return
                time.sleep(0.3)
                init_snap = runner.effective_snapshot()
                if init_snap["phase"] == "idle":
                    return
            else:
                ui.message("No gbench run in progress. Start one in 2 · Run, 3 · Batch run, or via CLI/MCP.")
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
            tier_name = spec.tier if spec else (L.get("tier") or "")
            ext_prefix = f"[{str(L.get('origin') or 'cli').upper()} · pid {L.get('pid')}] " if L.get("external") else ""
            sub = ext_prefix + (f"{ep_name} · {tier_name}" if ep_name else tier_name) + b_str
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
            ep_info = f"endpoint: {ep_url}" if ep_url else ""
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
