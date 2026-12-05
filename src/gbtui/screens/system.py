"""System screens: Export (HF dataset JSONL/Parquet & report), gbench & Hardware info, and Settings (17 live-preview themes)."""
from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import gbench
from gbench.web.cli_contract import hardware_snapshot

from .. import agent_skill, catalog, config, db as DB, export, leaderboard, report, results as R, results_web, sysmem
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
            apple_gpu = None if gpus else sysmem.host_gpu_info()
            if gpus:
                gpu_str = f"{len(gpus)} GPU(s): {hw.get('gpu_model')}"
            elif apple_gpu:
                gpu_str = apple_gpu["summary"]
            else:
                gpu_str = "none detected (CPU / remote)"
            rec = hw.get("recommended") or {}
            rows = [
                ("gbench", f"v{gb_ver} ({Path(gbench.__file__).parent})", T.GREEN),
                ("catalog", f"{len(cat['suites'])} eval suites in {len(cat['pillars'])} pillars · {len(cat['golden'])} Golden Set tasks", T.CYAN),
                ("host", f"{hw.get('hostname')} ({hw.get('username')})", T.SOFT),
                ("GPUs", gpu_str, T.PINK if (gpus or apple_gpu) else T.MUTED),
                ("llama.cpp", shutil.which("llama-server") or "not installed (optional — for local GGUF + LoRA)",
                 T.GREEN if shutil.which("llama-server") else T.MUTED),
                ("skill", (
                    "✔ installed (" + ", ".join(t["key"] for t in agent_skill.installed_targets()) + ") · press K to manage"
                    if agent_skill.installed_targets()
                    else "not installed — press K to install Agent Skill (SKILL.md)"
                ), T.GREEN if agent_skill.installed_targets() else T.YELLOW),
                ("mcp", (
                    "✔ registered (" + ", ".join(t["key"] for t in agent_skill.installed_mcp_targets()) + ") · press M to manage"
                    if agent_skill.installed_mcp_targets()
                    else "not registered — press M to register `gbt mcp` for agy/Claude/Cursor"
                ), T.GREEN if agent_skill.installed_mcp_targets() else T.YELLOW),
                ("results", str(self.s.results_path), T.SOFT),
                ("calibrate", json.dumps(rec, ensure_ascii=False)[: max(20, w - 20)], T.DIM),
            ]
            env_h = len(rows) + 2
            ui.card(3, 2, env_h, w - 4, title="gbench Runtime & Hardware Snapshot", color=T.RULE, title_color=T.VIOLET)
            for idx, (k_, v, col_) in enumerate(rows):
                ui.put(4 + idx, 4, f"{k_:<10}", ui.color(T.DIM))
                ui.put(4 + idx, 15, v, ui.color(col_), maxw=max(0, w - 19))

            ui.footer("K Skill · M MCP · L Harness Lens · e GBENCH_* · S SQLite · H HF Space · W web · r refresh · q back")
            ui.flush()
            k = ui.wait_key()
            if k is None or k == "RESIZE":
                continue
            if k in ("q", ESC, SIGINT):
                return
            if k in ("K", "k"):
                self.screen_install_skill()
            elif k in ("M", "m"):
                self.screen_install_mcp()
            elif k in ("L", "l"):
                self.screen_harness_lens()
            elif k == "e":
                self.screen_env_knobs()
            elif k == "S":
                self.screen_database()
            elif k == "H":
                self._init_hf_space_dialog()
            elif k == "W":
                self.launch_gbench_web()
            elif k == "r":
                hw = ui.busy("refreshing hardware snapshot…", hardware_snapshot)
                cat = catalog.reload()
                self._cat_count = None
                ui.notify("✔ refreshed gbench hardware & catalog", T.GREEN)

    def screen_database(self):
        """Sync SQLite DB, launch Datasette + datasette-charts, attach Reference DB, or init HF Space."""
        ui = self.ui
        choice = ui.choose("Results SQLite DB & Datasette (charts.datasette.io)", [
            ("sync", "Sync gbench_results.db", "index local runs + official benchmark metrics + reference DB"),
            ("explore", "Launch Datasette + datasette-charts", "interactive SQL & charts on 127.0.0.1:8001"),
            ("space", "Generate Hugging Face Docker Space…", "ready-to-push Datasette + charts + leaderboard/results HTML"),
            ("ref", "Set / clear Reference Community DB…", f"current: {self.s.reference_db or '(none)'}"),
        ])
        if choice is None:
            return
        if choice == "sync":
            res = ui.busy(
                "syncing gbench_results.db…",
                lambda: DB.sync(self.s.results_path, reference_db=self.s.reference_db or None),
            )
            ui.message(
                f"✔ Synced SQLite database:\n{res['db_path']}\n\n"
                f"Local runs     : {res['local_runs']}\n"
                f"Reference runs : {res['reference_runs']}\n"
                f"Scores         : {res['scores']}\n"
                f"Benchmarks     : {res['benchmarks']}",
                title="gbench SQLite DB", color=T.GREEN,
            )
        elif choice == "explore":
            self._launch_datasette()
        elif choice == "space":
            self._init_hf_space_dialog()
        elif choice == "ref":
            v = ui.edit("Path to Reference SQLite .db (empty clears)", self.s.reference_db or "")
            if v is not None:
                self.s.reference_db = v.strip()
                self.save()
                ui.notify("✔ updated reference_db setting", T.GREEN)

    def _init_hf_space_dialog(self):
        ui = self.ui
        out_s = ui.edit("Output folder for Hugging Face Space", str(Path.cwd() / "hf-gbench-space"),
                        hint="creates Dockerfile, README.md (HF YAML), metadata.json, DB & HTML dashboards")
        if not out_s:
            return
        sync_res = ui.busy(
            "syncing DB & dashboards for HF Space…",
            lambda: (
                DB.sync(self.s.results_path, reference_db=self.s.reference_db or None),
                leaderboard.write(self.s),
                results_web.write(self.s),
            ),
        )
        db_f = Path(sync_res[0]["db_path"])
        lb_h = sync_res[1][2]
        res_h = sync_res[2]
        info = DB.init_hf_space(Path(out_s), db_file=db_f, leaderboard_html=lb_h, results_html=res_h)
        ui.message(
            f"✔ Hugging Face Docker Space ready at:\n{info['space_dir']}\n\n"
            f"Included: {', '.join(info['files'])}\n\n"
            "Push to a new Docker Space on huggingface.co/spaces to host Datasette + datasette-charts\n"
            "alongside /static/leaderboard.html and /static/results.html.",
            title="Hugging Face Space", color=T.GREEN,
        )

    @staticmethod
    def _pick_free_port(preferred: int, span: int = 20) -> int:
        for port in range(preferred, preferred + span):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                if sock.connect_ex(("127.0.0.1", port)) != 0:
                    return port
        return preferred

    @staticmethod
    def _wait_http_ready(proc: subprocess.Popen, url: str, log_path: Path, timeout: float = 14.0) -> tuple[bool, str]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                tail = ""
                with contextlib.suppress(OSError):
                    tail = "\n".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-10:])
                return (False, f"Server exited early (code {proc.returncode}).\n\n{tail or '(empty log)'}")
            try:
                with urllib.request.urlopen(url, timeout=0.6) as resp:
                    if 200 <= resp.status < 400:
                        return (True, "")
            except (urllib.error.URLError, OSError):
                time.sleep(0.2)
        return (False, f"Timed out waiting for {url} to respond.\nSee log: {log_path}")

    def _launch_datasette(self, preferred_port: int = 8001):
        """Sync DB, start Datasette + datasette-charts, wait until HTTP 200, then open browser."""
        ui = self.ui
        if importlib.util.find_spec("datasette") is None:
            ui.message(
                "Datasette + datasette-charts requires the optional `[datasette]` extra.\n\n"
                "Install once with:\n  uv sync --extra datasette\n\n"
                "Then run `uv run gbt db explore` or choose this option again.",
                title="Datasette + datasette-charts", color=T.YELLOW,
            )
            return
        res = ui.busy(
            "syncing gbench_results.db…",
            lambda: DB.sync(self.s.results_path, reference_db=self.s.reference_db or None),
        )
        meta_p = self.s.results_path / "datasette_metadata.json"
        meta_p.write_text(json.dumps(DB.datasette_metadata(), indent=2), encoding="utf-8")

        port = self._pick_free_port(preferred_port)
        log_dir = config.config_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_p = log_dir / "datasette.log"
        cmd = [
            sys.executable, "-m", "datasette", "serve",
            res["db_path"],
            "--metadata", str(meta_p),
            "--host", "127.0.0.1",
            "--port", str(port),
        ]
        try:
            log_f = open(log_p, "wb")
            proc = subprocess.Popen(cmd, stdout=log_f, stderr=subprocess.STDOUT, start_new_session=True)
            log_f.close()
        except OSError as exc:
            ui.message(f"Could not start Datasette:\n\n{exc}", title="Datasette", color=T.RED)
            return

        root_url = f"http://127.0.0.1:{port}/"
        db_stem = Path(res["db_path"]).stem
        target_url = f"http://127.0.0.1:{port}/{db_stem}"
        ok, err = ui.busy(
            f"starting Datasette + datasette-charts on 127.0.0.1:{port}…",
            self._wait_http_ready,
            proc,
            root_url,
            log_p,
        )
        if not ok:
            ui.message(f"Datasette failed to start:\n\n{err}", title="Datasette Error", color=T.RED)
            return
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        with contextlib.suppress(OSError):
            subprocess.Popen([opener, target_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ui.notify(f"✔ Datasette ready at {target_url}", T.GREEN, 3.8)

    def launch_gbench_web(self, port: int = 8765):
        """Launch gbench's official web UI (`python -m gbench.web`), wait for HTTP ready, then open browser."""
        ui = self.ui
        if importlib.util.find_spec("fastapi") is None or importlib.util.find_spec("uvicorn") is None:
            ui.message(
                "gbench's official web UI requires the optional `[web]` extras (fastapi + uvicorn).\n\n"
                "Install them once with:\n"
                "  uv sync --extra web\n\n"
                "Then press W again (or run `uv run gbt web`).",
                title="gbench web", color=T.YELLOW,
            )
            return
        port_s = ui.edit("Port for gbench web UI", str(self._pick_free_port(port)), hint="binds to 127.0.0.1:<port>")
        if not port_s or not port_s.strip().isdigit():
            return
        pnum = int(port_s.strip())
        res_dir = str(self.s.results_path)
        log_dir = config.config_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_p = log_dir / "gbench-web.log"
        cmd = [sys.executable, "-m", "gbench.web", "--results-dir", res_dir, "--port", str(pnum)]
        try:
            log_f = open(log_p, "wb")
            proc = subprocess.Popen(cmd, stdout=log_f, stderr=subprocess.STDOUT, start_new_session=True)
            log_f.close()
        except OSError as exc:
            ui.message(f"Could not launch gbench web:\n\n{exc}", title="gbench web", color=T.RED)
            return
        url = f"http://127.0.0.1:{pnum}/"
        ok, err = ui.busy(f"starting gbench web on 127.0.0.1:{pnum}…", self._wait_http_ready, proc, url, log_p)
        if not ok:
            ui.message(f"gbench web failed to start:\n\n{err}", title="gbench web", color=T.RED)
            return
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        with contextlib.suppress(OSError):
            subprocess.Popen([opener, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ui.notify(f"✔ gbench web ready at {url}", T.GREEN, 3.5)

    def screen_env_knobs(self):
        """Manage non-secret `GBENCH_*` env knobs & inspect masked status of API keys (secrets never saved to disk)."""
        ui = self.ui
        secret_vars = ("GEMINI_API_KEY", "HF_TOKEN", "OPENAI_API_KEY", "VLLM_API_KEY")
        secret_re = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL|AUTH", re.IGNORECASE)
        while True:
            knobs = dict(self.s.gbench_env or {})
            items = []
            for k in secret_vars:
                is_set = bool(os.environ.get(k))
                items.append((f"__secret__:{k}", f"  {k:<18} {'● set in shell env' if is_set else '○ unset'}", "read-only (never saved to disk)"))
            items.append(("__add__", "+ Add / edit GBENCH_* env knob…", "e.g. GBENCH_SANDBOX=none, GBENCH_GSM8K_TEMPERATURE=0.0"))
            for k, v in sorted(knobs.items()):
                items.append((k, f"  {k} = {v}", "Enter to edit or delete"))
            choice = ui.choose("gbench Environment Knobs & Keys", items, hint="Enter add/edit · Esc back")
            if choice is None:
                return
            if choice.startswith("__secret__:"):
                sk = choice.split(":", 1)[1]
                ui.message(f"{sk} is read from your shell environment only (never written to config.json).\n\n"
                           f"Set it before launching gbt:\n  export {sk}=...", title="Secret Env Var", color=T.CYAN)
                continue
            if choice == "__add__":
                k_name = ui.edit("Env var name (must start with GBENCH_)", "GBENCH_", hint="non-secret gbench knob only")
                if not k_name:
                    continue
                k_name = k_name.strip().upper()
                if not k_name.startswith("GBENCH_") or secret_re.search(k_name):
                    ui.message("Only non-secret `GBENCH_*` variables can be saved in config.\n"
                               "Export API keys/tokens in your shell instead.", title="Security Guard", color=T.YELLOW)
                    continue
                val = ui.edit(f"Value for {k_name}", knobs.get(k_name, ""))
                if val is not None and val.strip():
                    self.s.gbench_env[k_name] = val.strip()
                    self.save()
                    ui.notify(f"✔ saved {k_name}={val.strip()}", T.GREEN)
            else:
                act = ui.choose(f"{choice} = {knobs.get(choice, '')}", [
                    ("edit", "Edit value", ""),
                    ("del", "Remove knob", ""),
                ])
                if act == "edit":
                    val = ui.edit(f"Value for {choice}", knobs.get(choice, ""))
                    if val is not None and val.strip():
                        self.s.gbench_env[choice] = val.strip()
                        self.save()
                elif act == "del":
                    self.s.gbench_env.pop(choice, None)
                    self.save()
                    ui.notify(f"removed {choice}", T.YELLOW)

    def screen_install_skill(self):
        """Interactive installer for the `gbench-tui` Agent Skill (`SKILL.md`)."""
        ui = self.ui
        while True:
            targets = agent_skill.skill_targets()
            items = []
            for t in targets:
                installed = (t["dir"] / "SKILL.md").is_file()
                status = "✔ installed (update)" if installed else "+ install"
                items.append((t["key"], f"{status:<22} {t['label']}", t["desc"]))
            items.append(("__all__", "+ Install / update ALL standard locations", "~/.agents, ~/.claude, ~/.cursor & current project"))
            items.append(("__custom__", "+ Install to custom folder…", "write SKILL.md into any directory"))
            items.append(("__preview__", "◇ Preview SKILL.md content", "inspect exact instructions agents receive"))
            if agent_skill.installed_targets():
                items.append(("__uninstall__", "✗ Uninstall from a location…", "remove installed SKILL.md"))

            choice = ui.choose("Install Agent Skill (`gbench-tui` SKILL.md)", items, hint="Enter select · Esc back")
            if choice is None:
                return
            if choice == "__preview__":
                w = max(24, ui.size()[1] - 6)
                ui.pager("gbench-tui Agent Skill (SKILL.md)", ui.markdown(agent_skill.render_skill_md(), w))
                continue
            if choice == "__all__":
                written = [str(agent_skill.install_skill(t["dir"])) for t in targets]
                ui.message("✔ Installed `gbench-tui` Agent Skill to:\n\n" + "\n".join(f"  • {p}" for p in written),
                           title="Agent Skill Installed", color=T.GREEN)
                continue
            if choice == "__custom__":
                dest = ui.edit("Target skill directory", str(Path.home() / ".agents" / "skills" / agent_skill.SKILL_NAME))
                if dest and dest.strip():
                    p = agent_skill.install_skill(Path(dest.strip()))
                    ui.notify(f"✔ installed Agent Skill -> {p}", T.GREEN, 3.5)
                continue
            if choice == "__uninstall__":
                inst = agent_skill.installed_targets()
                pick = ui.choose("Uninstall Agent Skill from…", [(t["dir"], t["label"], str(t["dir"])) for t in inst])
                if pick and agent_skill.uninstall_skill(pick):
                    ui.notify(f"removed SKILL.md from {pick}", T.YELLOW, 2.5)
                continue
            target = next((t for t in targets if t["key"] == choice), None)
            if target:
                p = agent_skill.install_skill(target["dir"])
                ui.notify(f"✔ installed Agent Skill -> {p}", T.GREEN, 3.5)

    def screen_install_mcp(self):
        """Interactive installer for the native `gbt mcp` server & Antigravity/Claude Code plugin bundles."""
        ui = self.ui
        while True:
            targets = agent_skill.mcp_targets()
            items = []
            for t in targets:
                inst = agent_skill.is_mcp_installed(t["path"], schema=t["schema"])
                status = "✔ registered (update)" if inst else "+ register"
                items.append((t["key"], f"{status:<24} {t['label']}", t["desc"]))
            items.append(("__all__", "+ Register ALL standard MCP configs", "Antigravity, Claude Code, Cursor, OpenCode & project .mcp.json"))
            items.append(("__plugin__", "◇ Export Antigravity & Claude Code Plugin Bundles…", "generates plugin.json, .claude-plugin, skills, workflows & MCP"))
            if agent_skill.installed_mcp_targets():
                items.append(("__uninstall__", "✗ Unregister from a config…", "remove only gbench-tui entry"))

            choice = ui.choose("Native MCP Server (`gbt mcp`) & Plugins", items, hint="Enter select · Esc back")
            if choice is None:
                return
            if choice == "__all__":
                written = [str(agent_skill.install_mcp(t["path"], schema=t["schema"])) for t in targets]
                ui.message("✔ Registered `gbt mcp` in:\n\n" + "\n".join(f"  • {p}" for p in written),
                           title="MCP Registered", color=T.GREEN)
                continue
            if choice == "__plugin__":
                dest = ui.edit("Output folder for plugin bundles", str(Path.cwd() / "gbt-plugins"))
                if dest and dest.strip():
                    info = agent_skill.export_plugin(Path(dest.strip()))
                    ui.message(f"✔ Exported {info['count']} plugin files to:\n\n{info['out_dir']}",
                               title="Plugin Bundles Exported", color=T.GREEN)
                continue
            if choice == "__uninstall__":
                inst_list = agent_skill.installed_mcp_targets()
                pick = ui.choose("Unregister `gbt mcp` from…", [(t, t["label"], str(t["path"])) for t in inst_list])
                if pick and agent_skill.uninstall_mcp(pick["path"], schema=pick["schema"]):
                    ui.notify(f"removed gbench-tui from {pick['path']}", T.YELLOW, 2.5)
                continue
            target = next((t for t in targets if t["key"] == choice), None)
            if target:
                p = agent_skill.install_mcp(target["path"], schema=target["schema"])
                ui.notify(f"✔ registered gbt mcp -> {p}", T.GREEN, 3.5)

    def screen_settings(self):
        s = self.s
        prev_theme = T.current_theme()
        theme_choices = [(name, T.THEMES[name]["label"], T.THEMES[name]["desc"]) for name in T.THEME_ORDER]
        vals = {
            "theme": getattr(s, "theme", "aurora"),
            "min_free_gb": s.min_free_gb,
            "results_dir": s.results_dir or str(s.results_path),
            "reference_db": getattr(s, "reference_db", ""),
            "stop_server_on_exit": s.stop_server_on_exit,
            "notify_on_finish": getattr(s, "notify_on_finish", True),
            "on_complete_hook": getattr(s, "on_complete_hook", ""),
        }
        fields = [
            Field("theme", f"Color theme ({len(T.THEME_ORDER)})", "choice", theme_choices,
                  help="live preview with ←→ · also press t / T on Home"),
            Field("min_free_gb", "Keep free for system (GB)", "float",
                  help="refuse to start local llama-server if host RAM would drop below this", min_val=0.5),
            Field("results_dir", "Results folder", help="where gbench runs and leaderboards are stored"),
            Field("reference_db", "Reference DB (.db)", help="optional community SQLite DB merged read-only on DB sync"),
            Field("stop_server_on_exit", "Stop llama-server on exit", "bool", help="stop servers started by gbench-tui on quit"),
            Field("notify_on_finish", "Notify when run finishes", "bool", help="terminal bell + macOS/Linux desktop notification"),
            Field("on_complete_hook", "On-complete hook (shell)", help="optional command executed when a run finishes (receives GBTUI_EVENT_JSON)"),
            Field("__env_knobs", "◇ gbench Env Knobs (GBENCH_*)", "action", [self.screen_env_knobs],
                  help="view API key status (masked) & edit non-secret GBENCH_* knobs"),
            Field("__agent_skill", "✦ Install / Update Agent Skill (SKILL.md)", "action", [self.screen_install_skill],
                  help="install gbench-tui skill for Antigravity, Claude Code, Cursor, OpenCode, Codex, Pi & Hermes"),
            Field("__mcp_install", "◈ Native MCP Server (`gbt mcp`) & Plugins", "action", [self.screen_install_mcp],
                  help="register stdio MCP tools/resources or export Antigravity & Claude Code plugin bundles"),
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
            s.reference_db = str(vals.get("reference_db") or "").strip()
            s.stop_server_on_exit = vals["stop_server_on_exit"]
            s.notify_on_finish = vals["notify_on_finish"]
            s.on_complete_hook = str(vals.get("on_complete_hook") or "").strip()
            self.save()
            self.ui.notify(f"✔ settings saved (theme: {T.theme_info()['label']})", T.GREEN)
        else:
            T.set_theme(prev_theme)
