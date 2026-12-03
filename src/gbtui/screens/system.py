"""System screens: Export (HF dataset JSONL/Parquet & report), gbench & Hardware info, and Settings (17 live-preview themes)."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import gbench
from gbench.web.cli_contract import hardware_snapshot

from .. import catalog, export, report, results as R, sysmem
from .. import theme as T
from ..ui import ESC, SIGINT
from .common import Field


class SystemMixin:
    def screen_export(self):
        runs = self.ui.busy("reading gbench results…", R.list_runs, self.s.results_path)
        if not runs:
            self.ui.message("No gbench runs to export yet.")
            return
        mode = self.ui.choose("Export & Share", [
            ("dataset", "Evaluation Dataset (gbench raw JSONL / Parquet)", "verbatim prompts, responses, verdicts & gbench scores"),
            ("chatml", "ChatML Dataset (JSONL / Parquet)", "OpenAI / HF TRL `messages` format built from gbench traces"),
            ("sharegpt", "ShareGPT Dataset (JSONL / Parquet)", "`conversations` format built from gbench traces"),
            ("report", "Comparative Report (Markdown + HTML)", "verbatim gbench summary table"),
        ])
        if mode is None:
            return
        if mode == "report":
            md_p, html_p = self.ui.busy("generating comparative report…", report.write_report, self.s)
            md_txt = md_p.read_text(encoding="utf-8")
            self.ui.pager("Comparative Report", self.ui.markdown(md_txt, max(24, self.ui.size()[1] - 6)),
                          sub=f"written to {md_p} & {html_p}")
            return
        chosen = [r for r in runs if r.id in self.marked]
        self.do_export(chosen or runs, default_schema="gbench" if mode == "dataset" else mode)

    def do_export(self, runs, default_schema: str = "gbench"):
        ui = self.ui
        out_default = str(Path.home() / "gbench-datasets" / f"{default_schema}-{time.strftime('%Y%m%d-%H%M')}")
        vals = {
            "out": out_default,
            "schema": default_schema,
            "split_filter": "all",
            "reasoning_mode": "think_tags",
            "fmt": "jsonl",
            "runs": f"{len(runs)} run(s): " + ", ".join(r.id for r in runs[:3]) + ("…" if len(runs) > 3 else ""),
        }
        fields = [
            Field("runs", vals["runs"], "info"),
            Field("out", "Output folder", help="dataset folder: README.md + data/*.jsonl or *.parquet"),
            Field("schema", "Dataset schema", "choice", [
                ("gbench", "gbench Raw Evaluation", "verbatim samples + scores with every gbench verdict column"),
                ("chatml", "ChatML / OpenAI messages", "standard `messages` list + gbench metadata"),
                ("sharegpt", "ShareGPT (conversations)", "standard `conversations` list + gbench metadata"),
            ]),
            Field("split_filter", "Sample filter", "choice", [
                ("all", "All samples", "both passed and failed traces"),
                ("passed", "Passed only", "only samples gbench marked correct/passed"),
                ("failed", "Failed only", "only samples gbench marked incorrect/failed"),
            ]),
            Field("reasoning_mode", "Reasoning format", "choice", [
                ("think_tags", "<think>...</think> tags", "embed reasoning inside <think> block"),
                ("reasoning_content", "reasoning_content key", "separate reasoning_content field"),
                ("strip", "Strip reasoning", "final answer only"),
            ]),
            Field("fmt", "File format", "choice", [
                ("jsonl", "JSONL", "newline-delimited JSON"),
                ("parquet", "Parquet (pyarrow)", "columnar Apache Parquet via pyarrow"),
            ]),
        ]
        while True:
            if not self.form("Export gbench evaluation dataset", fields, vals, done_label="Export",
                             sub="exports verbatim gbench evaluation records with README.md dataset card"):
                return
            if not str(vals["out"] or "").strip():
                ui.message("Output folder cannot be empty.", color=T.RED)
                continue
            break
        log: list[str] = []
        out = Path(vals["out"]).expanduser()
        try:
            summary = ui.busy(
                "exporting dataset…",
                lambda: export.export_runs(
                    runs, out,
                    fmt=vals["fmt"],
                    schema=vals["schema"],
                    split_filter=vals["split_filter"],
                    reasoning_mode=vals["reasoning_mode"],
                    on_line=log.append,
                ),
            )
            log.append(f"Runs: {summary['runs']} · Samples: {summary['samples']} · Scores: {summary['scores']}")
        except Exception as e:  # noqa: BLE001
            log.append(f"✗ {e}")
        log += ["", f"Upload to HF Hub: huggingface-cli upload <you>/<name> {out} --repo-type dataset"]
        ui.pager("Export", [self._log_segs(ln) for ln in log], sub=str(out))

    def screen_sandbox(self):
        """gbench & Hardware screen: shows installed gbench version, live catalog stats, and gbench.utils.calibrate hardware."""
        ui = self.ui
        hw = ui.busy("inspecting gbench hardware snapshot…", hardware_snapshot)
        cat = catalog.load()
        while True:
            h, w = ui.size()
            self.scr.erase()
            gb_ver = str(getattr(gbench, "__version__", "?"))
            ui.header(
                "gbench & Hardware",
                "direct native gbench dependency — no wrapper Docker sandbox",
                right_badge=(f"● gbench {gb_ver}", T.GREEN),
            )
            gpus = hw.get("gpu_inventory") or []
            gpu_str = f"{len(gpus)} GPU(s): {hw.get('gpu_model')}" if gpus else "none detected (CPU / Apple Silicon / remote)"
            rec = hw.get("recommended") or {}
            rows = [
                ("gbench", f"v{gb_ver} ({Path(gbench.__file__).parent})", T.GREEN),
                ("catalog", f"{len(cat['suites'])} eval suites in {len(cat['pillars'])} pillars · {len(cat['golden'])} Golden Set tasks", T.CYAN),
                ("host", f"{hw.get('hostname')} ({hw.get('username')})", T.SOFT),
                ("GPUs", gpu_str, T.PINK if gpus else T.MUTED),
                ("llama.cpp", shutil.which("llama-server") or "not installed (optional — for local GGUF + LoRA)",
                 T.GREEN if shutil.which("llama-server") else T.MUTED),
                ("results", str(self.s.results_path), T.SOFT),
                ("calibrate", json.dumps(rec, ensure_ascii=False)[: max(20, w - 20)], T.DIM),
            ]
            env_h = len(rows) + 2
            ui.card(3, 2, env_h, w - 4, title="gbench Runtime & Hardware Snapshot", color=T.RULE, title_color=T.VIOLET)
            for idx, (k_, v, col_) in enumerate(rows):
                ui.put(4 + idx, 4, f"{k_:<10}", ui.color(T.DIM))
                ui.put(4 + idx, 15, v, ui.color(col_), maxw=max(0, w - 19))

            ui.footer("r refresh hardware & catalog · q back")
            ui.flush()
            k = ui.wait_key()
            if k is None or k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return
            if k == "r":
                hw = ui.busy("refreshing hardware snapshot…", hardware_snapshot)
                cat = catalog.reload()
                self._cat_count = None
                ui.notify("✔ refreshed gbench hardware & catalog", T.GREEN)

    def screen_settings(self):
        s = self.s
        prev_theme = T.current_theme()
        theme_choices = [(name, T.THEMES[name]["label"], T.THEMES[name]["desc"]) for name in T.THEME_ORDER]
        vals = {
            "theme": getattr(s, "theme", "aurora"),
            "min_free_gb": s.min_free_gb,
            "results_dir": s.results_dir or str(s.results_path),
            "stop_server_on_exit": s.stop_server_on_exit,
            "notify_on_finish": getattr(s, "notify_on_finish", True),
        }
        fields = [
            Field("theme", f"Color theme ({len(T.THEME_ORDER)})", "choice", theme_choices,
                  help="live preview with ←→ · also press t / T on Home"),
            Field("min_free_gb", "Keep free for system (GB)", "float",
                  help="refuse to start local llama-server if host RAM would drop below this", min_val=0.5),
            Field("results_dir", "Results folder", help="where gbench runs and leaderboards are stored"),
            Field("stop_server_on_exit", "Stop llama-server on exit", "bool", help="stop servers started by gbench-tui on quit"),
            Field("notify_on_finish", "Notify when run finishes", "bool", help="terminal bell + macOS/Linux desktop notification"),
        ]

        def on_change(v):
            if v["theme"] != T.current_theme():
                T.set_theme(v["theme"])

        def preview(y: int, max_h: int):
            w = self.ui.size()[1]
            ch = min(max_h, 6)
            tot = self.st.mem_total or 1
            av = self.st.mem_avail
            used = max(0.0, min(1.0, 1.0 - av / tot))
            info = T.theme_info(vals["theme"])
            self.ui.card(y, 2, ch, w - 4, title=f"Preview · {info['label']}", color=T.RULE, title_color=T.PINK,
                         badge=f"RAM {sysmem.fmt(av)} free", badge_color=T.GREEN)
            if ch >= 4:
                self.ui.prism_rule(y + 1, 4, max(8, w - 8), "█")
            if ch >= 5:
                self.ui.put(y + 2, 4, info["desc"], self.ui.color(T.MUTED), maxw=max(0, w - 8))
            if ch >= 6:
                bw = max(8, min(32, w - 26))
                self.ui.heat_bar(y + 3, 4, bw, used)
                self.ui.put(y + 3, 6 + bw, f"{int(used * 100)}% host RAM used", self.ui.color(T.DIM), maxw=max(0, w - 10 - bw))

        if self.form("Settings", fields, vals, done_label="Save", on_change=on_change, extra=preview, extra_h=6):
            s.theme = vals["theme"]
            T.set_theme(s.theme)
            s.min_free_gb = float(vals["min_free_gb"])
            s.results_dir = vals["results_dir"]
            s.stop_server_on_exit = vals["stop_server_on_exit"]
            s.notify_on_finish = vals["notify_on_finish"]
            self.save()
            self.ui.notify(f"✔ settings saved (theme: {T.theme_info()['label']})", T.GREEN)
        else:
            T.set_theme(prev_theme)
