"""Run, Quantization Sweep, Adapter × Harness Matrix, and Live Run screens."""
from __future__ import annotations

import curses
from dataclasses import replace
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .. import catalog, coding, config, harbor_runner, installer, results as R, runner, servers, sysmem
from .. import theme as T
from ..ui import ESC, SIGINT, SPIN, UI, dur
from .common import ENTER, Field, _adapter_color, _clamp_top


class RunMixin:
    def screen_run(self):
        ui = self.ui
        if runner.snapshot()["active"]:
            return self.screen_live()
        if not self.s.endpoints:
            ui.message("Add an endpoint first (1 · Endpoints).")
            return
        d = self.s.run
        active_ep = self.s.endpoint() or self.s.endpoints[0]
        presets = self.s.all_presets()
        vals = {
            "mode": "agentic" if d.tier == "harness" else "llm",
            "preset": "",
            "endpoint": active_ep.name, "tier": d.tier, "evals": list(d.evals),
            "eval_cwes": list(getattr(d, "eval_cwes", None) or []),
            "golden_tasks": list(d.golden_tasks), "eval_limit": d.eval_limit, "max_output_tokens": d.max_output_tokens,
            "thinking": d.thinking, "temperature": d.temperature, "concurrency": d.concurrency,
            "suite_timeout": d.suite_timeout, "perf_mode": d.perf_mode,
            "harness": d.harness, "tool_mode": getattr(d, "tool_mode", "normal") or "normal",
            "harness_dataset": d.harness_dataset,
            "harness_tasks": " ".join(d.harness_tasks),
            "harness_cwes": list(getattr(d, "harness_cwes", None) or []),
            "harness_limit": d.harness_limit,
            "exp_conditions": ["baseline", "exact", "v1000_up1", "v1003_up1", "v699_up1", "owasp"],
            "exp_common_only": True,
            "ctx_override": 0,
            "memory": self.s.sandbox_memory_gb,
        }
        mode_choices = [
            ("llm", "LLM (Direct model · gbench)", "Single-turn eval suites, Golden Set, performance & preflight in Docker"),
            ("agentic", "Agentic (Coding agents · Harbor)", "Multi-turn harnesses (Pi, OpenCode, Hermes…) on Terminal-Bench / CWE-bench / SWE-bench"),
            ("cwe_exp", "CWE Experiment (+1 level · MITRE Views)", "Vary CWE hints (Baseline, Exact, View 1000/1003/699 +1, OWASP) via cwe-explorer"),
        ]
        llm_tiers = [(k, k, v) for k, v in runner.TIERS.items() if k != "harness"]
        tool_modes = [
            ("normal", "normal", "standard individual tool calls (read/edit/bash/...)"),
            ("code_mode", "code_mode", "batch via code execution (e.g. Hermes execute_code)"),
        ]
        # Probe harness availability once per screen_run() open
        harness_status = {hid: installer.component_installed(hid) for hid, _lbl, _desc in harbor_runner.HARNESSES}
        harness_choices = [
            (hid, f"{'✔ ' if harness_status.get(hid) else '○ '}{lbl}",
             f"{'installed locally' if harness_status.get(hid) else 'runs inside Harbor container'} · {desc}")
            for hid, lbl, desc in harbor_runner.HARNESSES
        ]
        cat_snap = catalog.load()
        llm_suite_count = sum(1 for s in cat_snap["suites"] if not s.get("harbor"))
        sec_llm_names = [
            s["name"] for s in cat_snap["suites"]
            if not s.get("harbor") and coding.classify_benchmark(s["name"], pillar=s.get("pillar", "")).get("dim") == "security"
        ]

        def _preset_is_agentic(p: dict) -> bool:
            return any(st.get("tier") == "harness" for st in (p.get("steps") or []))

        def _preset_choices_for(mode: str) -> list[tuple[str, str, str]]:
            out = [("", "Custom (manual)", "configure benchmarks & options below")]
            for k, p in presets.items():
                is_ag = _preset_is_agentic(p)
                if (mode == "agentic" and is_ag) or (mode == "llm" and not is_ag):
                    out.append((k, p["label"], p.get("desc", "")))
            return out

        def _dataset_choices(cur_ds: str) -> list[tuple[str, str, str]]:
            opts = [(did, f"{did} · {lbl}", desc) for did, lbl, desc in harbor_runner.DATASETS]
            known = {did for did, _l, _d in harbor_runner.DATASETS}
            if cur_ds and cur_ds not in known:
                opts.insert(0, (cur_ds, f"{cur_ds} (custom)", "custom Harbor dataset or local task directory"))
            opts.append(("__custom__", "Custom dataset / local path…", "type any Harbor dataset@version or local task folder"))
            return opts

        prev_mode = [vals["mode"]]

        def on_change(v):
            # Sync Evaluation mode <-> tier
            if v["mode"] != prev_mode[0]:
                prev_mode[0] = v["mode"]
                v["preset"] = ""
                if v["mode"] in ("agentic", "cwe_exp"):
                    v["tier"] = "harness"
                elif v["tier"] == "harness":
                    v["tier"] = "evals"
            if v.get("harness_dataset") == "__custom__":
                custom = ui.edit("Custom Harbor dataset or local path", d.harness_dataset or "terminal-bench@2.0",
                                 hint="e.g. terminal-bench@2.0, cwe-bench@2.0, swe-bench-verified, or /path/to/tasks")
                v["harness_dataset"] = custom.strip() if (custom and custom.strip()) else (d.harness_dataset or "terminal-bench@2.0")
            pkey = v.get("preset")
            if pkey and pkey in presets:
                p = presets[pkey]
                steps = p.get("steps") or []
                if steps:
                    s0 = steps[0]
                    v["tier"] = s0.get("tier", v["tier"])
                    if "evals" in s0:
                        v["evals"] = list(s0["evals"])
                    if "eval_limit" in s0:
                        v["eval_limit"] = s0["eval_limit"]
                    if "perf_mode" in s0:
                        v["perf_mode"] = s0["perf_mode"]
                    if "harness" in s0:
                        v["harness"] = s0["harness"]
                    if "harness_dataset" in s0:
                        v["harness_dataset"] = s0["harness_dataset"]
                    if "tool_mode" in s0:
                        v["tool_mode"] = s0["tool_mode"]

        def fields_for(v):
            ep_choices = [
                (e.name, e.name, f"{e.effective_quant or '—'} · {e.effective_adapter or 'base'} · {e.base_url}")
                for e in self.s.endpoints
            ]
            mode = v["mode"]
            fl = [
                Field("mode", "Evaluation mode", "choice", mode_choices,
                      help="switch between direct LLM (gbench), Agentic (Harbor), or CWE Hint Experiment (cwe-explorer)"),
            ]
            if mode != "cwe_exp":
                fl.append(Field("preset", "Preset profile", "choice", _preset_choices_for(mode),
                                help="ready-made recipes filtered to the active evaluation mode"))
            fl.append(Field("endpoint", "Endpoint", "choice", ep_choices,
                            help="the server gbench / Harbor measures (configure LoRAs in 1 · Endpoints)"))
            if mode == "cwe_exp":
                v["tier"] = "harness"
                v["preset"] = ""
                fl += [
                    Field("harness", "Agent harness", "choice", harness_choices,
                          help="fixed coding agent harness evaluated across every CWE hint condition"),
                    Field("tool_mode", "Tool-call mode", "choice", tool_modes,
                          help="normal tool calls vs code_mode"),
                    Field("exp_conditions", "Hint conditions", "picker", [self.pick_exp_conditions],
                          help="conditions to compare: baseline, exact, v1000_up1, v1003_up1, v699_up1, owasp"),
                    Field("harness_cwes", "Target CWEs", "picker",
                          [lambda cur: self.pick_cwes(cur, mode="agentic")],
                          help="empty = all CWEs · or restrict to specific CWEs / groups (web, injection, …)"),
                    Field("exp_common_only", "Common mapped only", "bool",
                          help="keep only tasks with valid +1-level mapping across every selected view"),
                    Field("harness_limit", "Tasks per condition", "int",
                          help="--n-tasks per condition (0 = all matching tasks)", min_val=0),
                    Field("concurrency", "Concurrent trials", "int",
                          help="1 recommended for local llama-server", min_val=1),
                ]
            elif not v.get("preset"):
                if mode == "llm":
                    if v["tier"] == "harness":
                        v["tier"] = "evals"
                    fl.append(Field("tier", "LLM benchmark type", "choice", llm_tiers, help=runner.TIERS.get(v["tier"], "")))
                    if v["tier"] == "golden":
                        fl.append(Field("golden_tasks", "Golden Set tasks", "picker", [self.pick_golden],
                                        help="empty = all 16 (vision / audio cases are N/A for a text-only model)"))
                    if v["tier"] in ("evals", "preflight"):
                        fl.append(Field("evals", "LLM benchmarks", "picker", [self.pick_suites],
                                        help=f"{llm_suite_count} suites available (Coding grouped by dimension · ★ laptop-friendly)"))
                    if v["tier"] == "evals" and any(harbor_runner.is_cwe_suite(s) for s in (v.get("evals") or [])):
                        cwe_avail = harbor_runner.discover_dataset_cwes(suites=v.get("evals") or [])
                        avail_hint = (
                            f"{len(cwe_avail)} CWEs available ({', '.join(list(cwe_avail)[:8])}{'…' if len(cwe_avail) > 8 else ''})"
                            if cwe_avail else "prepare dataset JSONL to list available CWEs · empty = all"
                        )
                        fl.append(Field("eval_cwes", "Target CWEs", "picker",
                                        [lambda cur: self.pick_cwes(cur, mode="llm", suites=v.get("evals") or [])],
                                        help=f"{avail_hint} · empty = all"))
                    if v["tier"] == "evals":
                        fl += [
                            Field("eval_limit", "Samples per suite", "int", help="--eval-limit: stratified subset (0 = all)", min_val=0),
                            Field("concurrency", "Concurrent requests", "int", help="--eval-concurrency (≤ llama-server slots)", min_val=1),
                            Field("suite_timeout", "Suite timeout (s)", "int", help="--suite-timeout: TIMEOUT instead of hanging", min_val=0),
                        ]
                    if v["tier"] in ("evals", "preflight", "golden"):
                        fl += [
                            Field("max_output_tokens", "Max output tokens", "int",
                                  help="--max-output-tokens: truncation counts as a failure", min_val=1),
                            Field("thinking", "Thinking / reasoning", "bool", help="--eval-thinking"),
                            Field("temperature", "Temperature", help="empty = gbench's default (0.0, 1.0 with thinking)"),
                        ]
                    if v["tier"] == "perf":
                        fl.append(Field("perf_mode", "Mode", "choice", [
                            ("personal", "personal", "single stream: decode tok/s, TTFT"),
                            ("quick", "quick", "serving preset quick, text only"),
                        ]))
                else:
                    v["tier"] = "harness"
                    fl += [
                        Field("harness", "Agent harness", "choice", harness_choices,
                              help="✔ = installed locally (also works for Play); Harbor runs any selected agent in Docker"),
                        Field("harness_dataset", "Harbor benchmark", "choice", _dataset_choices(v.get("harness_dataset", "")),
                              help="available Harbor benchmarks (Terminal-Bench, Collinear AI CWE-bench, SWE-bench, or custom path)"),
                    ]
                    if "cwe" in str(v.get("harness_dataset") or "").lower():
                        h_cwe_avail = harbor_runner.discover_harbor_cwes(v.get("harness_dataset", ""))
                        h_hint = (
                            f"{len(h_cwe_avail)} CWEs available ({', '.join(list(h_cwe_avail)[:8])}{'…' if len(h_cwe_avail) > 8 else ''})"
                            if h_cwe_avail else "91 CWEs in cwe-bench@2.0 (37 common + 6 groups in picker)"
                        )
                        fl.append(Field("harness_cwes", "Target CWEs", "picker",
                                        [lambda cur: self.pick_cwes(cur, mode="agentic", dataset=v.get("harness_dataset", ""))],
                                        help=f"{h_hint} · empty = all"))
                    fl += [
                        Field("tool_mode", "Tool-call mode", "choice", tool_modes,
                              help="normal tool calls vs code_mode (compare tool call counts & token economy)"),
                        Field("harness_tasks", "Task filter (glob)", help="optional space-separated --include-task-name patterns"),
                        Field("harness_limit", "Tasks limit (--n-tasks)", "int", help="manageable local subset (0 = all)", min_val=0),
                        Field("concurrency", "Concurrent trials", "int", help="1 recommended for local llama-server", min_val=1),
                        Field("max_output_tokens", "Max output tokens", "int", help="passed to agent endpoint config", min_val=256),
                    ]
            elif mode == "agentic" and v.get("preset") in ("cwe-bench", "agentic-coding"):
                h_cwe_avail = harbor_runner.discover_harbor_cwes(v.get("harness_dataset", ""))
                h_hint = (
                    f"{len(h_cwe_avail)} CWEs available ({', '.join(list(h_cwe_avail)[:8])}{'…' if len(h_cwe_avail) > 8 else ''})"
                    if h_cwe_avail else "91 CWEs in cwe-bench@2.0 (37 common + 6 groups in picker)"
                )
                fl += [
                    Field("harness", "Agent harness", "choice", harness_choices,
                          help="choose which coding agent harness to evaluate (Pi, OpenCode, Hermes, Claude Code, OpenHands, Aider)"),
                    Field("tool_mode", "Tool-call mode", "choice", tool_modes,
                          help="normal tool calls vs code_mode (compare tool calls & token economy)"),
                    Field("harness_cwes", "Target CWEs", "picker",
                          [lambda cur: self.pick_cwes(cur, mode="agentic", dataset=v.get("harness_dataset", ""))],
                          help=f"{h_hint} · empty = all"),
                    Field("harness_limit", "Tasks limit (--n-tasks)", "int",
                          help="override tasks per step (0 = all)", min_val=0),
                ]
            sel_ep = self.s.endpoint(v["endpoint"]) or self.s.endpoints[0]
            if sel_ep.gguf:
                fl.append(Field("ctx_override", "Context override", "int",
                                help=f"0 = endpoint default ({sel_ep.ctx:,} ctx / {sel_ep.parallel} slots); temporary for this run",
                                min_val=0))
            fl += [Field("memory", "Sandbox RAM (GB)", "int", help="container cap; gbench + datasets fit in 4–6 GB", min_val=2),
                   Field("sep", "", "info")]
            return fl

        def effective_ep(v):
            base_ep = self.s.endpoint(v["endpoint"]) or self.s.endpoints[0]
            ctx_ov = int(v.get("ctx_override") or 0)
            if base_ep.gguf and ctx_ov >= 512:
                return replace(base_ep, ctx=ctx_ov)
            return base_ep

        def preview(y: int, max_h: int):
            ep = effective_ep(vals)
            h, w = ui.size()
            ch = min(max_h, 9)
            pkey = vals.get("preset")
            if vals["mode"] == "cwe_exp":
                conds = vals.get("exp_conditions") or ["baseline", "exact", "v1000_up1"]
                lim = max(0, int(vals.get("harness_limit") or 0))
                title_c = f"CWE Experiment · {vals['harness']} ({len(conds)} conditions)"
                badge_txt = f"n={lim or 'all'} · {'common' if vals.get('exp_common_only') else 'all mapped'}"
                ui.card(y, 2, ch, w - 4, title=title_c, color=T.RULE, title_color=T.PINK,
                        badge=badge_txt, badge_color=T.CYAN)
                ui.put(y + 1, 4, "  →  ".join(conds), ui.color(T.SOFT), maxw=max(10, w - 8))
                if ch >= 5:
                    cw_s = ", ".join(vals.get("harness_cwes") or []) or "all CWEs"
                    ui.put(y + 2, 4, f"cwe-explorer (+1 level) · {ep.name} · harness={vals['harness']} · CWEs: {cw_s}",
                           ui.color(T.MUTED), maxw=max(10, w - 8))
                cy = y + 4
            elif pkey and pkey in presets:
                specs = runner.specs_for_preset(ep, pkey, self.s)
                if pkey in ("cwe-bench", "agentic-coding"):
                    ov_cwes = harbor_runner.expand_cwe_targets(vals.get("harness_cwes") or [])
                    ov_lim = max(0, int(vals.get("harness_limit") or 0))
                    for sp in specs:
                        if sp.tier == "harness":
                            sp.harness = str(vals.get("harness") or sp.harness)
                            sp.tool_mode = str(vals.get("tool_mode") or sp.tool_mode)
                            sp.eval_limit = ov_lim
                            if "cwe" in sp.harness_dataset.lower():
                                sp.harness_cwes = list(ov_cwes)
                est_s = sum((runner.estimate_duration_seconds(sp, self._runs_cache)[0] or 0.0) for sp in specs)
                title_c = f"Preset · {presets[pkey]['label']} ({len(specs)} steps)"
                badge_txt = f"~{dur(est_s)}" if est_s else f"{len(specs)} steps"
                ui.card(y, 2, ch, w - 4, title=title_c, color=T.RULE, title_color=T.PINK,
                        badge=badge_txt, badge_color=T.CYAN)
                step_txt = "  →  ".join(
                    f"{sp.tier}" + (f"({','.join(sp.evals[:2])}·n={sp.eval_limit})" if sp.tier == "evals" else
                                    f"({sp.harness}:{harbor_runner.dataset_short(sp.harness_dataset)}·n={sp.eval_limit})" if sp.tier == "harness" else "")
                    for sp in specs
                )
                ui.put(y + 1, 4, step_txt, ui.color(T.SOFT), maxw=max(10, w - 8))
                if ch >= 5:
                    ui.put(y + 2, 4, presets[pkey].get("desc", ""), ui.color(T.MUTED), maxw=max(10, w - 8))
                cy = y + 4
            else:
                spec = self.spec_from(vals, ep)
                est_s, _est_src = runner.estimate_duration_seconds(spec, self._runs_cache)
                tcol = T.tier_color(vals["tier"])
                title_c = "Harbor Command & Preflight" if vals["tier"] == "harness" else "Sandbox Command & Preflight"
                est_b = f" · ~{dur(est_s)}" if est_s else ""
                ui.card(y, 2, ch, w - 4, title=title_c, color=T.RULE, title_color=tcol,
                        badge=f"{vals['tier'].upper()} · {vals['memory']}GB{est_b}", badge_color=tcol)
                used = self._draw_cmd_highlighted(y + 1, 4, runner.command_preview(spec), max(10, w - 8), max(1, min(3, ch - 4)))
                cy = y + 1 + used + 1

            up = (self.st.ep_ok.get(ep.name) or {}).get("ok")
            need = max(2, int(vals["memory"])) * sysmem.GB + (0 if not ep.gguf or up or servers.server_pid(ep) else servers.estimate_bytes(ep))
            why = sysmem.check(need, self.s.min_free_gb)
            if cy < y + ch - 1:
                cx = 4
                cx += ui.soft_pill(cy, cx, f"{'✔' if not why else '✗'} RAM {sysmem.fmt(need)}",
                                   fg=T.GREEN if not why else T.RED, bg=T.BAR_ALT) + 1
                if ep.lora:
                    cx += ui.soft_pill(cy, cx, f"LoRA {ep.effective_adapter or 'on'}", fg=_adapter_color(ep.effective_adapter), bg=T.BAR_ALT) + 1
                if up:
                    cx += ui.soft_pill(cy, cx, f"● {ep.name} online", fg=T.GREEN, bg=T.BAR_ALT) + 1
                elif ep.gguf:
                    cx += ui.soft_pill(cy, cx, "▸ llama auto-start", fg=T.CYAN, bg=T.BAR_ALT) + 1
                else:
                    cx += ui.soft_pill(cy, cx, "⚠ endpoint offline", fg=T.YELLOW, bg=T.BAR_ALT) + 1
                if vals["tier"] == "harness" and not pkey:
                    hb_ok = harbor_runner.installed()
                    if cx + 16 < w - 4:
                        ui.soft_pill(cy, cx, "✔ harbor ready" if hb_ok else "⚠ uv tool install harbor",
                                     fg=T.GREEN if hb_ok else T.YELLOW, bg=T.BAR_ALT, maxw=max(0, w - cx - 4))
                else:
                    sb_ok = self.st.sbx == "ready"
                    if cx + 16 < w - 4:
                        ui.soft_pill(cy, cx, "✔ sandbox ready" if sb_ok else "⚠ sandbox setup",
                                     fg=T.GREEN if sb_ok else T.YELLOW, bg=T.BAR_ALT, maxw=max(0, w - cx - 4))
                cy += 1
            if cy < y + ch - 1:
                tot = self.st.mem_total or 1
                proj = max(0.0, min(1.0, (tot - self.st.mem_avail + need) / tot))
                bw = max(8, min(28, w - 42))
                ui.heat_bar(cy, 4, bw, proj)
                info_m = f"projected {int(proj * 100)}% RAM ({sysmem.fmt(self.st.mem_avail)} free)" if not why else why
                ui.put(cy, 6 + bw, info_m, ui.color(T.MUTED if not why else T.RED), maxw=max(0, w - 10 - bw))
                cy += 1
            if cy < y + ch - 1 and vals["mode"] == "agentic":
                inst_h = [hid for hid, _l, _d in harbor_runner.HARNESSES if harness_status.get(hid)]
                h_txt = ", ".join(inst_h) if inst_h else "none local (Harbor runs in Docker)"
                ds_txt = ", ".join(did for did, _l, _d in harbor_runner.DATASETS)
                avail_line = f"Harnesses (local): {h_txt}  ·  Benchmarks: {ds_txt}"
                ui.put(cy, 4, avail_line, ui.color(T.CYAN), maxw=max(0, w - 8))
                cy += 1
            elif cy < y + ch - 1 and vals["mode"] == "llm":
                sec_txt = f" · Security: {', '.join(sec_llm_names)}" if sec_llm_names else ""
                cwe_bit = ""
                if vals["tier"] == "evals" and any(harbor_runner.is_cwe_suite(s) for s in (vals.get("evals") or [])):
                    cwe_avail = harbor_runner.discover_dataset_cwes(suites=vals.get("evals") or [])
                    if cwe_avail:
                        sample = ", ".join(list(cwe_avail)[:6]) + ("…" if len(cwe_avail) > 6 else "")
                        cwe_bit = f" · {len(cwe_avail)} CWEs ({sample})"
                ui.put(cy, 4, f"LLM benchmarks: {llm_suite_count} suites{sec_txt}{cwe_bit}", ui.color(T.CYAN), maxw=max(0, w - 8))
                cy += 1
            if cy < y + ch - 1 and vals["tier"] == "harness" and ep.ctx_warning:
                ui.put(cy, 4, "⚠ " + ep.ctx_warning, ui.color(T.YELLOW), maxw=max(0, w - 8))
            elif cy < y + ch - 1 and vals["tier"] in ("evals", "preflight") and not pkey:
                heavy = [f"{n} ({', '.join(catalog.suite(n)['needs'])})" for n in vals["evals"]
                         if catalog.suite(n) and catalog.suite(n)["needs"]]
                if heavy:
                    ui.put(cy, 4, "⚠ extra needs: " + "; ".join(heavy) + " — try Preflight first",
                           ui.color(T.YELLOW), maxw=max(0, w - 8))

        if not self.form("Run benchmark", lambda: fields_for(vals), vals, done_label="Start run", on_change=on_change,
                         extra=preview, extra_h=10,
                         sub="choose LLM (gbench Docker) or Agentic (Harbor harnesses) · select benchmarks & target CWEs"):
            return
        saved_ep = self.s.endpoint(vals["endpoint"]) or self.s.endpoints[0]
        ep = effective_ep(vals)
        self.s.active = saved_ep.name
        self.s.sandbox_memory_gb = max(2, int(vals["memory"]))
        for k in ("tier", "evals", "golden_tasks", "eval_limit", "max_output_tokens", "thinking", "temperature",
                  "concurrency", "suite_timeout", "perf_mode", "harness", "tool_mode", "harness_dataset", "harness_limit"):
            setattr(self.s.run, k, vals[k])
        self.s.run.harness_tasks = str(vals.get("harness_tasks") or "").split()
        self.s.run.harness_cwes = harbor_runner.expand_cwe_targets(vals.get("harness_cwes") or [])
        self.s.run.eval_cwes = harbor_runner.expand_cwe_targets(vals.get("eval_cwes") or [])
        self.save()
        if vals["mode"] == "cwe_exp":
            conds = vals.get("exp_conditions") or ["baseline", "exact", "v1000_up1"]
            specs, err = self._prepare_cwe_experiment_specs(
                ep,
                harness=str(vals.get("harness") or "pi"),
                tool_mode=str(vals.get("tool_mode") or "normal"),
                conditions=conds,
                cwes=self.s.run.harness_cwes,
                common_only=bool(vals.get("exp_common_only", True)),
                limit=max(0, int(vals.get("harness_limit") or 0)),
                concurrency=max(1, int(vals.get("concurrency") or 1)),
            )
            if err:
                ui.message(err, title="CWE Experiment setup failed", color=T.RED)
                return
            why = runner.start_batch(specs, self.s)
        elif vals.get("preset") and vals["preset"] in presets:
            specs = runner.specs_for_preset(ep, vals["preset"], self.s)
            if vals["preset"] in ("cwe-bench", "agentic-coding"):
                ov_lim = max(0, int(vals.get("harness_limit") or 0))
                for sp in specs:
                    if sp.tier == "harness":
                        sp.harness = str(vals.get("harness") or sp.harness)
                        sp.tool_mode = str(vals.get("tool_mode") or sp.tool_mode)
                        sp.eval_limit = ov_lim
                        if "cwe" in sp.harness_dataset.lower():
                            sp.harness_cwes = list(self.s.run.harness_cwes)
            why = runner.start_batch(specs, self.s)
        else:
            why = runner.start(self.spec_from(vals, ep), self.s)
        if why:
            ui.message(why, title="Cannot start run", color=T.RED)
            return
        self.screen_live()

    @staticmethod
    def spec_from(v, ep):
        tier = "harness" if v.get("mode") == "agentic" else v["tier"]
        limit = max(0, int(v.get("harness_limit" if tier == "harness" else "eval_limit") or 0))
        tasks_raw = v.get("harness_tasks") or []
        tasks = tasks_raw.split() if isinstance(tasks_raw, str) else list(tasks_raw)
        cwes = harbor_runner.expand_cwe_targets(v.get("harness_cwes") or [])
        eval_cwes = harbor_runner.expand_cwe_targets(v.get("eval_cwes") or [])
        return runner.RunSpec(
            endpoint=ep, tier=tier, evals=list(v["evals"]), eval_cwes=eval_cwes if tier == "evals" else [],
            golden_tasks=list(v["golden_tasks"]),
            eval_limit=limit, max_output_tokens=max(1, int(v["max_output_tokens"] or 4096)),
            thinking=bool(v["thinking"]), temperature=str(v["temperature"] or ""),
            concurrency=max(1, int(v["concurrency"] or 1)), suite_timeout=max(0, int(v["suite_timeout"] or 0)),
            perf_mode=v["perf_mode"],
            harness=str(v.get("harness") or "pi"),
            harness_dataset=str(v.get("harness_dataset") or "terminal-bench@2.0"),
            harness_tasks=tasks,
            harness_cwes=cwes,
            tool_mode=str(v.get("tool_mode") or "normal"),
        )

    def screen_sweep(self):
        """Quantization Sweep & Adapter × Harness Matrix launcher."""
        ui = self.ui
        if runner.snapshot()["active"]:
            return self.screen_live()
        mode = ui.choose("Batch Runner · Choose Mode", [
            ("sweep", "⚡ Quantization Sweep (overnight queue)", "auto-cycle start llama-server → preset → stop llama-server across endpoints"),
            ("matrix", "◈ Adapter × Harness Matrix (Harbor)", "cross base + LoRAs × (pi, opencode, hermes) and normal vs code_mode"),
        ])
        if mode is None:
            return
        if mode == "matrix":
            return self.screen_matrix()
        if not self.s.endpoints:
            ui.message("Add endpoints (or press F in 1 · Endpoints to import a .gguf folder) first.")
            return
        ep_items = [
            (e.name, e.name, f"{e.effective_quant or '—'} · {e.effective_adapter or 'base'} · {Path(e.gguf).name if e.gguf else e.base_url}")
            for e in self.s.endpoints
        ]
        chosen_eps = self.multi_pick("Quant Sweep · Select endpoints (Space toggles)", ep_items, {e.name for e in self.s.endpoints})
        if not chosen_eps:
            return
        presets = self.s.all_presets()
        p_items = [(k, p["label"], p.get("desc", "")) for k, p in presets.items()]
        preset_key = ui.choose("Quant Sweep · Select evaluation preset", p_items)
        if not preset_key:
            return
        eps = [self.s.endpoint(n) for n in chosen_eps if self.s.endpoint(n)]
        specs = runner.build_sweep_specs(eps, preset_key, self.s, stop_between=True)
        est_total = sum((runner.estimate_duration_seconds(sp, self._runs_cache)[0] or 0.0) for sp in specs)
        est_s = f" (est. ~{dur(est_total)})" if est_total else ""
        if not ui.confirm(f"Launch Quant Sweep: {len(eps)} endpoint(s) × {presets[preset_key]['label']} = {len(specs)} run(s){est_s}?"):
            return
        why = runner.start_batch(specs, self.s)
        if why:
            ui.message(why, title="Cannot start sweep", color=T.RED)
            return
        self.screen_live()

    def screen_matrix(self):
        """Configure and launch an Adapter × Harness evaluation matrix via Harbor (supporting normal / code_mode / both)."""
        ui = self.ui
        if runner.snapshot()["active"]:
            return self.screen_live()
        if not self.s.endpoints:
            ui.message("Add endpoints (base + LoRAs) first in 1 · Endpoints.")
            return
        ep_items = [(e.name, e.name, f"{e.effective_quant or '—'} · {e.effective_adapter or 'base'}") for e in self.s.endpoints]
        chosen_eps = self.multi_pick("Select endpoints for Adapter × Harness matrix (Space toggles)", ep_items,
                                     {e.name for e in self.s.endpoints})
        if not chosen_eps:
            return
        h_items = [(h[0], h[1], h[2]) for h in harbor_runner.HARNESSES]
        chosen_h = self.multi_pick("Select harnesses to cross (Space toggles)", h_items, {"pi", "opencode", "hermes"})
        if not chosen_h:
            return
        tm = ui.choose("Tool-call mode to evaluate", [
            ("normal", "normal only", "standard per-tool calls"),
            ("code_mode", "code_mode only", "batch via code execution (Hermes execute_code / scripts)"),
            ("both", "normal + code_mode (A/B)", "run both modes to compare tool_calls & token economy"),
        ])
        if tm is None:
            return
        ds = ui.edit("Harbor dataset", self.s.run.harness_dataset or "terminal-bench@2.0",
                     hint="e.g. terminal-bench@2.0, cwe-bench@2.0, swe-bench-verified, or local task folder")
        if not ds:
            return
        cwes_sel: list[str] = []
        if "cwe" in ds.lower():
            cwe_in = ui.edit(
                "Target CWEs (optional)",
                " ".join(getattr(self.s.run, "harness_cwes", None) or []),
                hint="empty = all CWEs · e.g. 79 89 22, CWE-78, or group: web / injection / memory / auth",
            )
            if cwe_in is None:
                return
            cwes_sel = harbor_runner.expand_cwe_targets(cwe_in)
        lim_s = ui.edit("Tasks per cell (--n-tasks)", str(self.s.run.harness_limit or 2), hint="0 = all tasks")
        if lim_s is None:
            return
        try:
            lim = max(0, int(lim_s))
        except ValueError:
            lim = 2
        modes = ["normal", "code_mode"] if tm == "both" else [tm]
        specs = []
        for ep_name in chosen_eps:
            ep = self.s.endpoint(ep_name)
            if not ep:
                continue
            for h in chosen_h:
                for m in modes:
                    specs.append(runner.RunSpec(
                        endpoint=ep, tier="harness", eval_limit=lim,
                        max_output_tokens=self.s.run.max_output_tokens, concurrency=1,
                        harness=h, harness_dataset=ds, harness_tasks=list(self.s.run.harness_tasks),
                        harness_cwes=cwes_sel,
                        tool_mode=m,
                    ))
        if not specs:
            return
        if not ui.confirm(f"Launch {len(specs)} Harbor run(s) ({len(chosen_eps)} endpoints × {len(chosen_h)} harnesses × {len(modes)} mode(s)) on {ds}?"):
            return
        why = runner.start_batch(specs, self.s)
        if why:
            ui.message(why, title="Cannot start matrix", color=T.RED)
            return
        self.screen_live()

    def pick_golden(self, current):
        cat = catalog.load()
        items = [(g["id"], g["id"], f"{g.get('category', '')} · {g.get('description', '')}") for g in cat["golden"]]
        return self.multi_pick("Golden Set tasks (empty = all 16)", items, set(current))

    def pick_suites(self, current):
        cat = catalog.load()
        dim_buckets: dict[str, list[dict]] = {d: [] for d in coding.DIM_ORDER}
        non_coding: list[dict] = []
        seen: set[str] = set()
        for s in cat["suites"]:
            if s.get("harbor") or s["name"] in seen:
                continue
            seen.add(s["name"])
            cm = coding.classify_benchmark(s["name"], kind="eval", pillar=s.get("pillar", ""))
            if cm["is_coding"] and cm["dim"] in dim_buckets:
                dim_buckets[cm["dim"]].append(s)
            else:
                non_coding.append(s)
        items = []
        for dim_id, dim_lbl, _dim_desc in coding.CODING_DIMENSIONS:
            group = dim_buckets[dim_id]
            if not group:
                continue
            items.append((None, f"Coding · {dim_lbl}", ""))
            for s in sorted(group, key=lambda x: (not x["light"], x["name"])):
                badge = "★ " if s["light"] else "  "
                items.append((s["name"], badge + s["name"], " · ".join(s["needs"]) or s["title"]))
        for p in cat["pillars"] + ["Other"]:
            group = [s for s in non_coding if s["pillar"] == p]
            if not group:
                continue
            items.append((None, p, ""))
            for s in sorted(group, key=lambda s: (not s["light"], s["name"])):
                badge = "★ " if s["light"] else "  "
                items.append((s["name"], badge + s["name"], " · ".join(s["needs"]) or s["title"]))
        return self.multi_pick("LLM benchmarks (Space toggles · ★ laptop-friendly)", items, set(current))

    def pick_cwes(self, current, mode: str = "agentic", suites: list[str] | None = None, dataset: str = ""):
        """Interactive CWE multi-picker showing the exact CWEs available for the selected benchmark(s)."""
        cur_canon = set(harbor_runner.expand_cwe_targets(current))
        ds_counts = (
            harbor_runner.discover_dataset_cwes(suites=suites)
            if mode == "llm"
            else harbor_runner.discover_harbor_cwes(dataset)
        )
        items: list[tuple[str | None, str, str]] = [(None, "CWE Groups (expands to matching available CWEs)", "")]
        for grp, members in harbor_runner.CWE_GROUPS.items():
            if ds_counts:
                avail_m = [c for c in members if c in ds_counts]
                if not avail_m:
                    continue
                note = f"{len(avail_m)}/{len(members)} available · {', '.join(avail_m)}"
            else:
                note = ", ".join(members)
            items.append((f"group:{grp}", f"  group:{grp}", note))

        if ds_counts:
            ordered_cwes = sorted(set(ds_counts) | cur_canon, key=lambda c: int(c.split("-")[1]))
            sec_hdr = f"Available CWEs ({len(ds_counts)} in selected benchmark · empty = all)"
        else:
            ordered_cwes = sorted(set(harbor_runner.CWE_DESCRIPTIONS) | cur_canon, key=lambda c: int(c.split("-")[1]))
            sec_hdr = f"Target CWEs ({len(ordered_cwes)} catalogued · cwe-bench@2.0 has 91 total · empty = all)"

        items.append((None, sec_hdr, ""))
        for cid in ordered_cwes:
            desc = harbor_runner.CWE_DESCRIPTIONS.get(cid, "")
            cnt = ds_counts.get(cid)
            if ds_counts:
                note = f"{cnt} task{'s' if cnt != 1 else ''}" + (f" · {desc}" if desc else "") if cnt else f"(not in dataset) {desc}".strip()
            else:
                note = desc
            items.append((cid, f"  {cid}", note))

        picked = self.multi_pick("Target CWEs (Space toggles · empty = all)", items, cur_canon)
        if picked is None:
            return None
        raw_tokens: list[str] = []
        for tok in picked:
            if tok.startswith("group:"):
                members = harbor_runner.CWE_GROUPS.get(tok[6:], ())
                raw_tokens.extend([c for c in members if c in ds_counts] if ds_counts else list(members))
            else:
                raw_tokens.append(tok)
        return harbor_runner.expand_cwe_targets(raw_tokens)

    def pick_exp_conditions(self, current):
        """Multi-picker for the CWE-bench +1-level MITRE Views experiment conditions."""
        opts = [
            ("baseline", "baseline", "Unmodified instruction.md (no CWE hint)"),
            ("exact", "exact", "Exact CWE (CWE-N — Name) · upper-bound control"),
            ("v1000_up1", "v1000_up1", "+1 level up in MITRE View 1000 (Research Concepts)"),
            ("v1003_up1", "v1003_up1", "+1 level up in MITRE View 1003 (NVD Simplified Mapping)"),
            ("v699_up1", "v699_up1", "+1 level up in MITRE View 699 (Software Development)"),
            ("owasp", "owasp", "Mapped category in OWASP Top Ten (featured OWASP view)"),
        ]
        cur = set(current) if current else {o[0] for o in opts}
        picked = self.multi_pick("CWE Experiment conditions (Space toggles)", opts, cur)
        if picked is None:
            return None
        order = [o[0] for o in opts]
        return [c for c in order if c in picked] or ["baseline"]

    def _prepare_cwe_experiment_specs(
        self,
        ep,
        harness: str,
        tool_mode: str,
        conditions: list[str],
        cwes: list[str],
        common_only: bool,
        limit: int,
        concurrency: int,
    ) -> tuple[list[runner.RunSpec], str | None]:
        """Generates +1-level CWE-bench variant dirs with `cwe-explorer` and builds batch RunSpecs."""
        script = Path(__file__).resolve().parents[3] / "docs" / "cwe-experiment" / "prepare_variants.py"
        if not script.is_file():
            return [], f"prepare_variants.py not found at {script}"
        out_root = Path.home() / ".cache" / "gbench-tui" / "cwe-experiment" / "variants"
        cmd = (
            ["uv", "run", "--with", "cwe-explorer", "python3", str(script)]
            if shutil.which("uv")
            else [sys.executable, str(script)]
        )
        cmd += ["--out", str(out_root), "--conditions", *conditions]
        if cwes:
            cmd += ["--cwes", *cwes]
        if common_only:
            cmd.append("--common-only")

        def _gen():
            return subprocess.run(cmd, capture_output=True, text=True, timeout=300)

        try:
            res = self.ui.busy("preparing CWE-bench +1-level variants via cwe-explorer…", _gen)
        except Exception as e:  # noqa: BLE001
            return [], f"Failed to run prepare_variants.py: {e}"
        if res.returncode != 0:
            tail = (res.stderr or res.stdout or "").strip().splitlines()[-3:]
            return [], "prepare_variants.py failed:\n" + "\n".join(tail)

        manifest_p = out_root / "manifest.json"
        try:
            manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            return [], f"Could not read {manifest_p}: {e}"
        cdirs = manifest.get("condition_dirs") or {}
        specs: list[runner.RunSpec] = []
        for cond in conditions:
            cdir = cdirs.get(cond)
            if not cdir or not Path(cdir).is_dir():
                continue
            specs.append(runner.RunSpec(
                endpoint=ep,
                tier="harness",
                eval_limit=limit,
                max_output_tokens=self.s.run.max_output_tokens,
                concurrency=concurrency,
                harness=harness,
                harness_dataset=cdir,
                tool_mode=tool_mode,
            ))
        if not specs:
            return [], "No tasks matched the selected conditions / CWEs."
        return specs, None

    def _draw_pipeline(self, y: int, x: int, w: int, phase: str):
        ui = self.ui
        stages = [("server", "Server"), ("sandbox", "Sandbox"), ("running", "Running"), ("collecting", "Collect"), ("done", "Done")]
        order = {k: i for i, (k, _) in enumerate(stages)}
        cur_idx = order.get(phase, 4 if phase in ("failed", "cancelled") else 0)
        cx = x
        for i, (_key, label) in enumerate(stages):
            if cx >= x + w - 10:
                break
            if i:
                conn_col = T.GREEN if i <= cur_idx and phase not in ("failed", "cancelled") else T.RULE_DIM
                cx += ui.put(y, cx, " ── ", ui.color(conn_col))
            if phase in ("failed", "cancelled") and i == 4:
                icon = "✗" if phase == "failed" else "■"
                col = T.RED if phase == "failed" else T.YELLOW
                lab = "Failed" if phase == "failed" else "Cancelled"
                cx += ui.soft_pill(y, cx, f"{icon} {lab}", fg=col, bg=T.BAR_ALT, bold=True)
            elif i < cur_idx or (phase == "done" and i == 4):
                cx += ui.soft_pill(y, cx, f"✔ {label}", fg=T.GREEN, bg=T.BAR_ALT, bold=(i == 4))
            elif i == cur_idx:
                cx += ui.pill(y, cx, f"{SPIN[self.tick % len(SPIN)]} {label}", fg=T.INK, bg=T.PINK, bold=True)
            else:
                cx += ui.put(y, cx, f"○ {label}", ui.color(T.DIM))

    def screen_live(self):
        ui = self.ui
        if runner.snapshot()["phase"] == "idle":
            ui.message("No run in progress. Start one in 2 · Run or 3 · Sweep.")
            return
        follow = True
        wrap_lines = False
        top = 0
        left = 0
        prev_dropped = runner.snapshot()["dropped"]
        while True:
            L = runner.snapshot()
            h, w = ui.size()
            self.scr.erase()
            spec = L["spec"]
            step_bit = f" · step {L['matrix_pos']}" if L.get("matrix_pos") else ""
            sub = (f"{spec.endpoint.name} · {spec.tier}" if spec else "") + step_bit
            el = (L["finished"] or time.time()) - L["started"] if L["started"] else 0
            ui.header("Live run", sub, right_badge=(f"⏱ {dur(el)}", T.PINK if L["active"] else T.MUTED))

            top_h = 6
            pcol = T.VIOLET if L["active"] else T.status_color(L["phase"])
            badge_p = (f"STEP {L['matrix_pos']} · {L['phase'].upper()}" if L.get("matrix_pos") else L["phase"].upper())
            ui.card(3, 2, top_h, w - 4, title=L["run_id"] or "Benchmark", color=pcol, title_color=T.PINK if L["active"] else pcol,
                    badge=badge_p, badge_color=T.status_color(L["phase"]))
            self._draw_pipeline(4, 4, w - 8, L["phase"])
            sb_info = (f"sandbox {L['sandbox']}" + (" (removed)" if not L["active"] else "")) if L["sandbox"] else "preparing…"
            ui.put(5, 4, sb_info, ui.color(T.MUTED), maxw=max(0, w - 10))

            d, t = L["progress"]
            if L["active"]:
                if t:
                    rate_s = ""
                    if d > 0 and d <= t and el > 2:
                        rate = d / el
                        rem = (el / d) * (t - d)
                        rate_s = f" · {rate:.2f}/s · ETA {dur(rem)}"
                    lbl = f"{d}/{t} {L['current']}{rate_s}"
                    ui.progress(6, 4, max(8, w - len(lbl) - 16), d / t, lbl[: max(10, w - 24)], show_pct=True)
                else:
                    lbl = L["current"] or {"server": "starting llama-server…", "sandbox": "starting container…",
                                           "running": "running benchmark…", "collecting": "saving results…"}.get(L["phase"], "")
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
            obadge = (f"● FOLLOW · {len(raw_lines)} lines" if follow else f"PAUSED {top + 1}/{max(1, len(lines))}")
            ui.card(oy, 2, oh, w - 4, title="Benchmark Output", color=T.RULE, title_color=T.CYAN,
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
            self.scr.refresh()
            k = ui.key(150 if L["active"] else 500)
            self.tick += 1
            if k is None or k == "RESIZE":
                continue
            if k in ("b", "q", ESC, SIGINT):
                return
            if k == "c" and L["active"]:
                if ui.confirm("Cancel the run? The benchmark stops and its container is removed."):
                    runner.cancel()
                    ui.notify("■ cancelling run…", T.YELLOW)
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
