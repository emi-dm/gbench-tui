"""Textual TUI for Google DeepMind's gbench.

Every catalog entry, run validation, dry-run, preflight, execution, progress update,
result view, trace view, comparison, and hardware snapshot comes directly from `gbench`.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, ClassVar

from gbench.web.schemas import JobProgress, JobSpec
from pydantic import ValidationError
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    ProgressBar,
    RichLog,
    Select,
    SelectionList,
    Static,
    Switch,
    TabbedContent,
    TabPane,
)

from . import __version__
from .config import AppConfig, EndpointProfile, load_config, save_config
from .discovery import DiscoveredEndpoint, discover_local, verify_endpoint
from .export import FILTER_MODES, FORMATS, REASONING_MODES, SCHEMAS, export_dataset
from .gbench_bridge import (
    GbenchRunner,
    ResultsStore,
    command_preview,
    dry_run,
    gbench_version,
    get_catalog,
    get_hardware,
    preflight,
    validate_spec,
)

CSS = """
Screen {
    layout: vertical;
}

TabbedContent {
    height: 1fr;
}

TabPane {
    padding: 1;
}

.split {
    layout: horizontal;
    height: 1fr;
}

.left-pane {
    width: 48%;
    height: 1fr;
    padding-right: 1;
}

.right-pane {
    width: 52%;
    height: 1fr;
    padding-left: 1;
    border-left: solid $surface-lighten-2;
}

.section-title {
    text-style: bold;
    color: $accent;
    margin-top: 1;
    margin-bottom: 0;
}

.row {
    layout: horizontal;
    height: auto;
    align-vertical: middle;
    margin-bottom: 1;
}

.row > Label {
    width: 20;
    padding-right: 1;
    content-align: right middle;
}

.row > Input, .row > Select {
    width: 1fr;
}

.switches {
    layout: horizontal;
    height: auto;
    margin-bottom: 1;
}

.switch-item {
    layout: horizontal;
    width: auto;
    height: auto;
    margin-right: 2;
    align-vertical: middle;
}

.switch-item > Label {
    margin-left: 1;
}

.btn-bar {
    layout: horizontal;
    height: auto;
    margin-top: 1;
    margin-bottom: 1;
}

.btn-bar > Button {
    margin-right: 1;
}

#cmd-preview {
    background: $surface-darken-1;
    color: $text;
    border: round $primary;
    padding: 0 1;
    margin-bottom: 1;
    height: auto;
}

#run-log {
    height: 1fr;
    border: round $surface-lighten-2;
}

#progress-status {
    margin-bottom: 1;
    color: $text-muted;
}

DataTable {
    height: 1fr;
    margin-bottom: 1;
}

#discovered-table, #saved-table {
    height: 10;
}

#trace-view {
    height: 1fr;
    border: round $surface-lighten-2;
}

#compare-banner {
    padding: 0 1;
    border: round $primary;
    margin-bottom: 1;
    height: auto;
}

#compare-runs-list, #export-runs-list {
    height: 10;
    border: round $surface-lighten-2;
    margin-bottom: 1;
}

#hardware-box {
    border: round $surface-lighten-2;
    padding: 1;
    height: auto;
}
"""


def _split_tokens(raw: str) -> list[str]:
    out: list[str] = []
    for part in raw.replace(",", " ").split():
        clean = part.strip()
        if clean:
            out.append(clean)
    return out


def _opt_int(raw: str) -> int | None:
    s = raw.strip()
    return int(s) if s else None


def _opt_float(raw: str) -> float | None:
    s = raw.strip()
    return float(s) if s else None


class GbenchTuiApp(App[None]):
    """Faithful Textual TUI for Google DeepMind's gbench."""

    TITLE = "gbench-tui"
    CSS = CSS

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("1", "switch_tab('tab-run')", "Run"),
        Binding("2", "switch_tab('tab-endpoints')", "Endpoints"),
        Binding("3", "switch_tab('tab-catalog')", "Catalog"),
        Binding("4", "switch_tab('tab-results')", "Results"),
        Binding("5", "switch_tab('tab-compare')", "Compare"),
        Binding("6", "switch_tab('tab-export')", "Export/Sys"),
        Binding("r", "refresh_all", "Refresh"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, *, results_dir: Path | str | None = None) -> None:
        super().__init__()
        self.cfg: AppConfig = load_config()
        if results_dir:
            self.cfg.results_dir = str(Path(results_dir).expanduser().resolve())
        self.runner = GbenchRunner()
        self.catalog: dict[str, Any] = get_catalog()
        self.discovered: list[DiscoveredEndpoint] = []
        self._runs_cache: list[dict[str, Any]] = []
        self._selected_run_id: str = ""
        self._trace_offset: int = 0

    @property
    def store(self) -> ResultsStore:
        return ResultsStore(self.cfg.resolved_results_dir)

    def compose(self) -> ComposeResult:
        self.sub_title = f"gbench {gbench_version()} · v{__version__}"
        yield Header(show_clock=True)
        with TabbedContent(id="tabs"):
            with TabPane("1 Run", id="tab-run"):
                yield from self._compose_run()
            with TabPane("2 Endpoints", id="tab-endpoints"):
                yield from self._compose_endpoints()
            with TabPane("3 Catalog", id="tab-catalog"):
                yield from self._compose_catalog()
            with TabPane("4 Results", id="tab-results"):
                yield from self._compose_results()
            with TabPane("5 Compare", id="tab-compare"):
                yield from self._compose_compare()
            with TabPane("6 Export & System", id="tab-export"):
                yield from self._compose_export()
        yield Footer()

    # ------------------------------------------------------------------
    # Tab 1: Run
    # ------------------------------------------------------------------
    def _compose_run(self) -> ComposeResult:
        with Horizontal(classes="split"):
            with VerticalScroll(classes="left-pane"):
                yield Static("Target & Endpoint", classes="section-title")
                with Horizontal(classes="row"):
                    yield Label("Saved Profile")
                    yield Select([("(manual)", "")], value="", id="run-profile")
                with Horizontal(classes="row"):
                    yield Label("Remote Endpoint")
                    yield Input(placeholder="http://127.0.0.1:11434/v1", id="run-endpoint")
                with Horizontal(classes="row"):
                    yield Label("Models")
                    yield Input(placeholder="e.g. gemma3:4b or google/gemma-4-E4B-it", id="run-models")
                with Horizontal(classes="row"):
                    yield Label("Served Model ID")
                    yield Input(placeholder="optional --served-model-id", id="run-served-id")
                with Horizontal(classes="row"):
                    yield Label("Tokenizer")
                    yield Input(placeholder="required with --remote-endpoint (e.g. google/gemma-3-4b-it)", id="run-tokenizer")

                yield Static("gbench Mode & Options", classes="section-title")
                with Horizontal(classes="row"):
                    yield Label("Mode")
                    yield Select(
                        [
                            ("Evals (--evals-only)", "evals"),
                            ("Golden Set (--golden-only)", "golden"),
                            ("Performance (--preset / --personal)", "performance"),
                            ("Quality (--quality-only)", "quality"),
                        ],
                        value="evals",
                        id="run-mode",
                    )

                with Container(id="opts-evals"):
                    with Horizontal(classes="row"):
                        yield Label("Suites (--evals)")
                        yield Input(value="gsm8k", placeholder="gsm8k, ifeval, all", id="run-evals")
                    with Horizontal(classes="row"):
                        yield Label("Eval Limit")
                        yield Input(value="20", placeholder="e.g. 20 (empty = full)", id="run-eval-limit")
                    with Horizontal(classes="row"):
                        yield Label("Max Output Tokens")
                        yield Input(value="4096", placeholder="4096", id="run-max-tokens")
                    with Horizontal(classes="row"):
                        yield Label("Concurrency")
                        yield Input(value="2", placeholder="2", id="run-concurrency")
                    with Horizontal(classes="row"):
                        yield Label("Temperature")
                        yield Input(placeholder="optional e.g. 0.0", id="run-temperature")
                    with Horizontal(classes="row"):
                        yield Label("Shard")
                        yield Input(placeholder="optional e.g. 1/4", id="run-shard")
                    with Horizontal(classes="switches"):
                        with Horizontal(classes="switch-item"):
                            yield Switch(value=False, id="run-thinking")
                            yield Label("--eval-thinking")
                        with Horizontal(classes="switch-item"):
                            yield Switch(value=False, id="run-smoke")
                            yield Label("--smoke")
                        with Horizontal(classes="switch-item"):
                            yield Switch(value=False, id="run-skip-existing")
                            yield Label("--skip-existing")

                with Container(id="opts-golden"), Horizontal(classes="row"):
                    yield Label("Golden Tasks")
                    yield Input(placeholder="empty = all 16 tasks", id="run-golden-tasks")

                with Container(id="opts-performance"):
                    with Horizontal(classes="row"):
                        yield Label("Preset")
                        yield Select([("quick", "quick"), ("default", "default")], value="quick", id="run-preset")
                    with Horizontal(classes="row"):
                        yield Label("Campaign")
                        yield Select(
                            [
                                ("(default)", ""),
                                ("chat-like", "chat-like"),
                                ("agentic", "agentic"),
                                ("prefill-heavy", "prefill-heavy"),
                                ("decode-heavy", "decode-heavy"),
                                ("mixed", "mixed"),
                                ("long-decode", "long-decode"),
                            ],
                            value="",
                            id="run-campaign",
                        )
                    with Horizontal(classes="switches"):
                        with Horizontal(classes="switch-item"):
                            yield Switch(value=True, id="run-personal")
                            yield Label("--personal")
                        with Horizontal(classes="switch-item"):
                            yield Switch(value=False, id="run-text-only")
                            yield Label("--text-only")
                        with Horizontal(classes="switch-item"):
                            yield Switch(value=False, id="run-serving-only")
                            yield Label("--serving-only")
                        with Horizontal(classes="switch-item"):
                            yield Switch(value=False, id="run-no-stress")
                            yield Label("--no-stress-test")

                with Container(id="opts-quality"), Horizontal(classes="row"):
                    yield Label("Scenarios")
                    yield Input(placeholder="optional space/comma separated", id="run-scenarios")

                yield Static("Command Preview", classes="section-title")
                yield Static("", id="cmd-preview", markup=False)

                with Horizontal(classes="btn-bar"):
                    yield Button("Validate", id="btn-validate")
                    yield Button("Dry Run", id="btn-dry-run")
                    yield Button("Preflight", id="btn-preflight")
                    yield Button("Run gbench", variant="primary", id="btn-run")
                    yield Button("Cancel", variant="error", id="btn-cancel", disabled=True)

            with Vertical(classes="right-pane"):
                yield Static("Live gbench Progress & Output", classes="section-title")
                yield ProgressBar(total=100, show_eta=False, id="run-progress")
                yield Static("Idle", id="progress-status", markup=False)
                yield RichLog(id="run-log", highlight=True, markup=False, wrap=True)

    # ------------------------------------------------------------------
    # Tab 2: Endpoints
    # ------------------------------------------------------------------
    def _compose_endpoints(self) -> ComposeResult:
        with Horizontal(classes="btn-bar"):
            yield Button("Discover Local (Ollama · DMR · llama-server)", variant="primary", id="btn-discover")
            yield Button("Save Discovered", id="btn-save-discovered")
            yield Button("Verify Selected", id="btn-verify-ep")
            yield Button("Use in Run", variant="success", id="btn-use-ep")
            yield Button("Delete Profile", variant="error", id="btn-delete-ep")

        yield Static("Discovered Local Servers", classes="section-title")
        yield DataTable(id="discovered-table", cursor_type="row")

        yield Static("Saved Endpoint Profiles", classes="section-title")
        yield DataTable(id="saved-table", cursor_type="row")

        yield Static("Add Manual Endpoint", classes="section-title")
        with Horizontal(classes="row"):
            yield Label("Name")
            yield Input(placeholder="my-endpoint", id="ep-name")
            yield Label("Base URL")
            yield Input(placeholder="http://127.0.0.1:8080/v1", id="ep-url")
        with Horizontal(classes="row"):
            yield Label("Model")
            yield Input(placeholder="model id", id="ep-model")
            yield Label("Tokenizer")
            yield Input(placeholder="optional HF tokenizer", id="ep-tokenizer")
            yield Button("Add Profile", variant="primary", id="btn-add-ep")

    # ------------------------------------------------------------------
    # Tab 3: Catalog
    # ------------------------------------------------------------------
    def _compose_catalog(self) -> ComposeResult:
        pillars = [("(All pillars)", "")] + [
            (p["label"], p["label"]) for p in self.catalog.get("pillars") or []
        ]
        with Horizontal(classes="row"):
            yield Label("View")
            yield Select(
                [
                    (f"Eval Suites ({self.catalog.get('total_suites_count', 0)})", "suites"),
                    (f"Golden Set ({len(self.catalog.get('golden_tasks') or [])})", "golden"),
                ],
                value="suites",
                id="cat-view",
            )
            yield Label("Pillar")
            yield Select(pillars, value="", id="cat-pillar")
            yield Label("Filter")
            yield Input(placeholder="search suite or task...", id="cat-filter")
            yield Button("Send to Run", variant="primary", id="btn-cat-use")

        yield DataTable(id="catalog-table", cursor_type="row")

    # ------------------------------------------------------------------
    # Tab 4: Results
    # ------------------------------------------------------------------
    def _compose_results(self) -> ComposeResult:
        with Horizontal(classes="split"):
            with Vertical(classes="left-pane"):
                with Horizontal(classes="btn-bar"):
                    yield Button("Refresh Runs", variant="primary", id="btn-refresh-runs")
                yield Static("gbench Runs", classes="section-title")
                yield DataTable(id="runs-table", cursor_type="row")
                yield Static("Reported gbench Metrics", classes="section-title")
                yield DataTable(id="metrics-table", cursor_type="row")

            with Vertical(classes="right-pane"):
                yield Static("Sample Traces (gbench verbatim)", classes="section-title")
                with Horizontal(classes="row"):
                    yield Label("Suite")
                    yield Select([("(select run)", "")], value="", id="trace-suite")
                    yield Button("Prev", id="btn-trace-prev")
                    yield Button("Next", id="btn-trace-next")
                yield RichLog(id="trace-view", highlight=True, markup=False, wrap=True)

    # ------------------------------------------------------------------
    # Tab 5: Compare
    # ------------------------------------------------------------------
    def _compose_compare(self) -> ComposeResult:
        yield Static("Select Runs to Compare (via gbench compare_runs)", classes="section-title")
        yield SelectionList[str](id="compare-runs-list")
        with Horizontal(classes="btn-bar"):
            yield Button("Compare Selected", variant="primary", id="btn-compare")
        yield Static("Select 2 or more runs above.", id="compare-banner", markup=False)
        yield DataTable(id="compare-table", cursor_type="row")

    # ------------------------------------------------------------------
    # Tab 6: Export & System
    # ------------------------------------------------------------------
    def _compose_export(self) -> ComposeResult:
        with Horizontal(classes="split"):
            with VerticalScroll(classes="left-pane"):
                yield Static("Export gbench Evaluations as Dataset", classes="section-title")
                yield SelectionList[str](id="export-runs-list")
                with Horizontal(classes="row"):
                    yield Label("Schema")
                    yield Select([(s, s) for s in SCHEMAS], value="gbench", id="exp-schema")
                with Horizontal(classes="row"):
                    yield Label("Format")
                    yield Select([(f, f) for f in FORMATS], value="jsonl", id="exp-format")
                with Horizontal(classes="row"):
                    yield Label("Filter")
                    yield Select([(f, f) for f in FILTER_MODES], value="all", id="exp-filter")
                with Horizontal(classes="row"):
                    yield Label("Reasoning")
                    yield Select([(r, r) for r in REASONING_MODES], value="think_tags", id="exp-reasoning")
                with Horizontal(classes="row"):
                    yield Label("Output Dir")
                    yield Input(value="./exported_dataset", id="exp-out")
                with Horizontal(classes="btn-bar"):
                    yield Button("Export Dataset", variant="primary", id="btn-export")
                yield Static("", id="export-status", markup=False)

            with VerticalScroll(classes="right-pane"):
                yield Static("Results Directory", classes="section-title")
                with Horizontal(classes="row"):
                    yield Label("Results Dir")
                    yield Input(value=str(self.cfg.resolved_results_dir), id="sys-results-dir")
                    yield Button("Save", variant="primary", id="btn-save-results-dir")

                yield Static("gbench Hardware & Calibration Snapshot", classes="section-title")
                yield Static("Loading hardware snapshot...", id="hardware-box", markup=False)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def on_mount(self) -> None:
        self._init_tables()
        self._update_mode_visibility("evals")
        self._refresh_saved_endpoints()
        self._refresh_catalog_table()
        self._refresh_runs()
        self._refresh_cmd_preview()
        self._load_hardware_worker()
        self._discover_worker(silent=True)

    def _init_tables(self) -> None:
        disc = self.query_one("#discovered-table", DataTable)
        disc.add_columns("Provider", "Label", "Base URL", "Models", "Latency", "Max Ctx")

        saved = self.query_one("#saved-table", DataTable)
        saved.add_columns("Name", "Provider", "Base URL", "Model", "Served ID", "Tokenizer")

        runs = self.query_one("#runs-table", DataTable)
        runs.add_columns("Run ID", "Started", "Mode", "Models", "Commit", "Source")

        metrics = self.query_one("#metrics-table", DataTable)
        metrics.add_columns("Model", "Kind", "Name", "Value", "Unit", "N", "Status", "Scaffold")

    def action_switch_tab(self, tab_id: str) -> None:
        self.query_one("#tabs", TabbedContent).active = tab_id

    def action_refresh_all(self) -> None:
        self._refresh_runs()
        self._refresh_saved_endpoints()
        self._discover_worker(silent=False)
        self.notify("Refreshed runs and endpoints")

    # ------------------------------------------------------------------
    # Run form helpers
    # ------------------------------------------------------------------
    def _update_mode_visibility(self, mode: str) -> None:
        self.query_one("#opts-evals").display = mode == "evals"
        self.query_one("#opts-golden").display = mode == "golden"
        self.query_one("#opts-performance").display = mode == "performance"
        self.query_one("#opts-quality").display = mode == "quality"

    def _build_job_spec(self) -> JobSpec:
        mode = str(self.query_one("#run-mode", Select).value or "evals")
        endpoint = self.query_one("#run-endpoint", Input).value.strip() or None
        models = _split_tokens(self.query_one("#run-models", Input).value)
        served_id = self.query_one("#run-served-id", Input).value.strip() or None
        tokenizer = self.query_one("#run-tokenizer", Input).value.strip() or None

        kwargs: dict[str, Any] = {
            "mode": mode,
            "models": models,
            "remote_endpoint": endpoint,
            "served_model_id": served_id,
            "tokenizer": tokenizer,
        }

        if mode == "evals":
            kwargs["evals"] = _split_tokens(self.query_one("#run-evals", Input).value)
            kwargs["evals_only"] = True
            kwargs["eval_limit"] = _opt_int(self.query_one("#run-eval-limit", Input).value)
            kwargs["max_output_tokens"] = _opt_int(self.query_one("#run-max-tokens", Input).value)
            kwargs["eval_concurrency"] = _opt_int(self.query_one("#run-concurrency", Input).value)
            kwargs["temperature"] = _opt_float(self.query_one("#run-temperature", Input).value)
            kwargs["shard"] = self.query_one("#run-shard", Input).value.strip() or None
            kwargs["eval_thinking"] = bool(self.query_one("#run-thinking", Switch).value)
            kwargs["smoke"] = bool(self.query_one("#run-smoke", Switch).value)
            kwargs["skip_existing"] = bool(self.query_one("#run-skip-existing", Switch).value)
        elif mode == "golden":
            kwargs["golden_only"] = True
            kwargs["golden_tasks"] = _split_tokens(self.query_one("#run-golden-tasks", Input).value)
        elif mode == "performance":
            kwargs["preset"] = str(self.query_one("#run-preset", Select).value or "quick")
            camp = str(self.query_one("#run-campaign", Select).value or "").strip()
            if camp:
                kwargs["campaigns"] = [camp]
            kwargs["personal"] = bool(self.query_one("#run-personal", Switch).value)
            kwargs["text_only"] = bool(self.query_one("#run-text-only", Switch).value)
            kwargs["serving_only"] = bool(self.query_one("#run-serving-only", Switch).value)
            kwargs["no_stress_test"] = bool(self.query_one("#run-no-stress", Switch).value)
        elif mode == "quality":
            kwargs["quality_only"] = True
            kwargs["scenarios"] = _split_tokens(self.query_one("#run-scenarios", Input).value)

        return JobSpec(**kwargs)

    def _refresh_cmd_preview(self) -> None:
        preview = self.query_one("#cmd-preview", Static)
        try:
            spec = self._build_job_spec()
            preview.update(command_preview(spec, results_dir=self.cfg.resolved_results_dir))
        except (ValidationError, ValueError) as exc:
            preview.update(f"[invalid spec] {exc}")

    # ------------------------------------------------------------------
    # Events: Inputs, Selects, Switches
    # ------------------------------------------------------------------
    def on_select_changed(self, event: Select.Changed) -> None:
        sid = event.select.id
        if sid == "run-mode" and event.value != Select.BLANK:
            self._update_mode_visibility(str(event.value))
            self._refresh_cmd_preview()
        elif sid == "run-profile" and event.value not in (Select.BLANK, ""):
            ep = self.cfg.get_endpoint(str(event.value))
            if ep:
                self.query_one("#run-endpoint", Input).value = ep.normalized_url()
                self.query_one("#run-models", Input).value = ep.model
                self.query_one("#run-served-id", Input).value = ep.served_model_id
                self.query_one("#run-tokenizer", Input).value = ep.tokenizer
                self._refresh_cmd_preview()
        elif sid in ("run-preset", "run-campaign"):
            self._refresh_cmd_preview()
        elif sid in ("cat-view", "cat-pillar"):
            self._refresh_catalog_table()
        elif sid == "trace-suite" and event.value not in (Select.BLANK, ""):
            self._trace_offset = 0
            self._load_traces()

    def on_input_changed(self, event: Input.Changed) -> None:
        iid = event.input.id or ""
        if iid.startswith("run-"):
            self._refresh_cmd_preview()
        elif iid == "cat-filter":
            self._refresh_catalog_table()

    def on_switch_changed(self, event: Switch.Changed) -> None:
        if (event.switch.id or "").startswith("run-"):
            self._refresh_cmd_preview()

    # ------------------------------------------------------------------
    # Events: Buttons
    # ------------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "btn-validate":
            self._action_validate()
        elif bid == "btn-dry-run":
            self._probe_worker("dry-run")
        elif bid == "btn-preflight":
            self._probe_worker("preflight")
        elif bid == "btn-run":
            self._run_worker()
        elif bid == "btn-cancel":
            self._cancel_worker()
        elif bid == "btn-discover":
            self._discover_worker(silent=False)
        elif bid == "btn-save-discovered":
            self._save_discovered_profiles()
        elif bid == "btn-verify-ep":
            self._verify_selected_endpoint()
        elif bid == "btn-use-ep":
            self._use_selected_endpoint()
        elif bid == "btn-delete-ep":
            self._delete_selected_profile()
        elif bid == "btn-add-ep":
            self._add_manual_profile()
        elif bid == "btn-cat-use":
            self._send_catalog_to_run()
        elif bid == "btn-refresh-runs":
            self._refresh_runs()
        elif bid == "btn-trace-prev":
            self._trace_offset = max(0, self._trace_offset - 20)
            self._load_traces()
        elif bid == "btn-trace-next":
            self._trace_offset += 20
            self._load_traces()
        elif bid == "btn-compare":
            self._run_compare()
        elif bid == "btn-export":
            self._export_worker()
        elif bid == "btn-save-results-dir":
            self._save_results_dir()

    # ------------------------------------------------------------------
    # Run actions & workers
    # ------------------------------------------------------------------
    def _action_validate(self) -> None:
        log = self.query_one("#run-log", RichLog)
        try:
            spec = self._build_job_spec()
        except (ValidationError, ValueError) as exc:
            log.write(f"Validation error: {exc}")
            self.notify("Spec validation failed", severity="error")
            return
        errors = validate_spec(spec)
        if errors:
            for err in errors:
                log.write(f"ERROR: {err}")
            self.notify(f"{len(errors)} validation error(s)", severity="error")
        else:
            log.write(f"OK: {command_preview(spec, results_dir=self.cfg.resolved_results_dir)}")
            self.notify("gbench spec is valid")

    @work(exclusive=True, group="gbench-run")
    async def _probe_worker(self, kind: str) -> None:
        log = self.query_one("#run-log", RichLog)
        try:
            spec = self._build_job_spec()
        except (ValidationError, ValueError) as exc:
            log.write(f"Invalid spec: {exc}")
            return
        log.write(f"--- gbench --{kind} ---")
        fn = dry_run if kind == "dry-run" else preflight
        res = await fn(spec, results_dir=self.cfg.resolved_results_dir)
        for line in (res.get("output") or "").splitlines():
            log.write(line)
        status = "OK" if res.get("ok") else f"FAILED (exit {res.get('exit_code')})"
        log.write(f"--- {kind}: {status} ---")
        self.notify(f"gbench --{kind}: {status}", severity="information" if res.get("ok") else "error")

    @work(exclusive=True, group="gbench-run")
    async def _run_worker(self) -> None:
        log = self.query_one("#run-log", RichLog)
        pbar = self.query_one("#run-progress", ProgressBar)
        pstatus = self.query_one("#progress-status", Static)
        btn_run = self.query_one("#btn-run", Button)
        btn_cancel = self.query_one("#btn-cancel", Button)

        try:
            spec = self._build_job_spec()
        except (ValidationError, ValueError) as exc:
            log.write(f"Invalid spec: {exc}")
            self.notify("Invalid JobSpec", severity="error")
            return

        errors = validate_spec(spec)
        if errors:
            for err in errors:
                log.write(f"ERROR: {err}")
            self.notify("Fix validation errors before running", severity="error")
            return

        log.clear()
        log.write(f"$ {command_preview(spec, results_dir=self.cfg.resolved_results_dir)}")
        btn_run.disabled = True
        btn_cancel.disabled = False
        pbar.update(total=100, progress=0)
        pstatus.update("Starting gbench...")

        def _on_line(line: str) -> None:
            log.write(line)

        def _on_progress(prog: JobProgress) -> None:
            if prog.total and prog.total > 0:
                pbar.update(total=prog.total, progress=min(prog.completed, prog.total))
                pstatus.update(f"{prog.phase or 'running'} · {prog.completed}/{prog.total} {prog.unit}")
            else:
                pstatus.update(f"{prog.phase or 'running'} · {prog.completed} {prog.unit}")

        try:
            result = await self.runner.run(
                spec,
                self.cfg.resolved_results_dir,
                on_line=_on_line,
                on_progress=_on_progress,
            )
            if result.cancelled:
                pstatus.update("Cancelled")
                self.notify("gbench run cancelled", severity="warning")
            elif result.exit_code == 0:
                pstatus.update("Completed (exit 0)")
                self.notify("gbench run completed")
            else:
                pstatus.update(f"Finished with exit code {result.exit_code}")
                self.notify(f"gbench exited with code {result.exit_code}", severity="warning")
        finally:
            btn_run.disabled = False
            btn_cancel.disabled = True
            self._refresh_runs()

    @work(exclusive=False)
    async def _cancel_worker(self) -> None:
        await self.runner.cancel()

    # ------------------------------------------------------------------
    # Endpoints & Discovery
    # ------------------------------------------------------------------
    @work(exclusive=True, group="discover")
    async def _discover_worker(self, *, silent: bool = False) -> None:
        found = await asyncio.to_thread(discover_local)
        self.discovered = found
        table = self.query_one("#discovered-table", DataTable)
        table.clear()
        for ep in found:
            models_str = ", ".join(ep.models[:4]) + ("…" if len(ep.models) > 4 else "")
            table.add_row(
                ep.provider,
                ep.label,
                ep.base_url,
                models_str or "(none listed)",
                f"{ep.latency_ms} ms",
                str(ep.max_model_len or "-"),
            )
        if not silent:
            self.notify(f"Discovered {len(found)} local endpoint(s)")

    def _refresh_saved_endpoints(self) -> None:
        table = self.query_one("#saved-table", DataTable)
        table.clear()
        options: list[tuple[str, str]] = [("(manual)", "")]
        for ep in self.cfg.endpoints:
            table.add_row(
                ep.name,
                ep.provider or "custom",
                ep.normalized_url(),
                ep.model or "-",
                ep.served_model_id or "-",
                ep.tokenizer or "-",
            )
            options.append((f"{ep.name} ({ep.model or ep.base_url})", ep.name))
        sel = self.query_one("#run-profile", Select)
        sel.set_options(options)

    def _save_discovered_profiles(self) -> None:
        count = 0
        for ep in self.discovered:
            for prof in ep.to_profiles():
                self.cfg.upsert_endpoint(prof)
                count += 1
        if count:
            save_config(self.cfg)
            self._refresh_saved_endpoints()
            self.notify(f"Saved {count} endpoint profile(s)")
        else:
            self.notify("No discovered endpoints to save", severity="warning")

    def _add_manual_profile(self) -> None:
        name = self.query_one("#ep-name", Input).value.strip()
        url = self.query_one("#ep-url", Input).value.strip()
        model = self.query_one("#ep-model", Input).value.strip()
        tokenizer = self.query_one("#ep-tokenizer", Input).value.strip()
        if not name or not url:
            self.notify("Name and Base URL are required", severity="error")
            return
        self.cfg.upsert_endpoint(
            EndpointProfile(
                name=name,
                base_url=url,
                model=model,
                served_model_id=model,
                tokenizer=tokenizer,
                provider="custom",
            )
        )
        save_config(self.cfg)
        self._refresh_saved_endpoints()
        self.notify(f"Saved endpoint profile '{name}'")

    def _selected_endpoint_url_and_model(self) -> tuple[str, str, str] | None:
        saved_table = self.query_one("#saved-table", DataTable)
        if saved_table.has_focus and self.cfg.endpoints and 0 <= saved_table.cursor_row < len(self.cfg.endpoints):
            ep = self.cfg.endpoints[saved_table.cursor_row]
            return ep.normalized_url(), ep.model, ep.tokenizer
        disc_table = self.query_one("#discovered-table", DataTable)
        if self.discovered and 0 <= disc_table.cursor_row < len(self.discovered):
            ep = self.discovered[disc_table.cursor_row]
            return ep.base_url, (ep.models[0] if ep.models else ""), ""
        if self.cfg.endpoints and 0 <= saved_table.cursor_row < len(self.cfg.endpoints):
            ep = self.cfg.endpoints[saved_table.cursor_row]
            return ep.normalized_url(), ep.model, ep.tokenizer
        return None

    @work(exclusive=False)
    async def _verify_selected_endpoint(self) -> None:
        picked = self._selected_endpoint_url_and_model()
        if not picked:
            self.notify("Select an endpoint row first", severity="warning")
            return
        url, model, _ = picked
        res = await asyncio.to_thread(verify_endpoint, url, model_id=model or None)
        sev = "information" if res["ok"] else "error"
        self.notify(f"{res['base_url']}: {res['message']}", severity=sev)

    def _use_selected_endpoint(self) -> None:
        picked = self._selected_endpoint_url_and_model()
        if not picked:
            self.notify("Select an endpoint row first", severity="warning")
            return
        url, model, tokenizer = picked
        self.query_one("#run-endpoint", Input).value = url
        self.query_one("#run-models", Input).value = model
        self.query_one("#run-served-id", Input).value = model
        self.query_one("#run-tokenizer", Input).value = tokenizer
        self._refresh_cmd_preview()
        self.action_switch_tab("tab-run")

    def _delete_selected_profile(self) -> None:
        table = self.query_one("#saved-table", DataTable)
        if not self.cfg.endpoints or not (0 <= table.cursor_row < len(self.cfg.endpoints)):
            self.notify("Select a saved profile to delete", severity="warning")
            return
        name = self.cfg.endpoints[table.cursor_row].name
        self.cfg.remove_endpoint(name)
        save_config(self.cfg)
        self._refresh_saved_endpoints()
        self.notify(f"Deleted profile '{name}'")

    # ------------------------------------------------------------------
    # Catalog (100% from gbench discover_catalog)
    # ------------------------------------------------------------------
    def _refresh_catalog_table(self) -> None:
        view = str(self.query_one("#cat-view", Select).value or "suites")
        pillar_filter = str(self.query_one("#cat-pillar", Select).value or "")
        q = self.query_one("#cat-filter", Input).value.strip().lower()
        table = self.query_one("#catalog-table", DataTable)
        table.clear(columns=True)

        if view == "golden":
            table.add_columns("Task ID", "Category", "Title", "Tools", "Description")
            for task in self.catalog.get("golden_tasks") or []:
                hay = f"{task['id']} {task['category']} {task['title']} {task['description']}".lower()
                if q and q not in hay:
                    continue
                table.add_row(
                    task["id"],
                    task["category"],
                    task["title"],
                    "yes" if task.get("tools") else "no",
                    task["description"][:80],
                    key=task["id"],
                )
        else:
            table.add_columns("Suite", "Pillar", "Named Only", "Tools", "Sandboxed", "Per-Task Net", "Categories")
            for suite in self.catalog.get("suites") or []:
                if pillar_filter and suite.get("pillar") != pillar_filter:
                    continue
                hay = f"{suite['name']} {suite.get('pillar', '')}".lower()
                if q and q not in hay:
                    continue
                cats = ", ".join(suite.get("categories") or [])
                table.add_row(
                    suite["name"],
                    suite.get("pillar", ""),
                    "yes" if suite.get("named_only") else "no",
                    "yes" if suite.get("tool_calling") else "no",
                    "yes" if suite.get("sandboxed") else "no",
                    "yes" if suite.get("per_task_network") else "no",
                    cats[:40],
                    key=suite["name"],
                )

    def _send_catalog_to_run(self) -> None:
        table = self.query_one("#catalog-table", DataTable)
        if table.row_count == 0:
            return
        row = table.get_row_at(table.cursor_row)
        item_id = str(row[0])
        view = str(self.query_one("#cat-view", Select).value or "suites")
        if view == "golden":
            self.query_one("#run-mode", Select).value = "golden"
            self._update_mode_visibility("golden")
            inp = self.query_one("#run-golden-tasks", Input)
            existing = _split_tokens(inp.value)
            if item_id not in existing:
                existing.append(item_id)
            inp.value = ", ".join(existing)
        else:
            self.query_one("#run-mode", Select).value = "evals"
            self._update_mode_visibility("evals")
            inp = self.query_one("#run-evals", Input)
            existing = _split_tokens(inp.value)
            if item_id not in existing:
                existing.append(item_id)
            inp.value = ", ".join(existing)
        self._refresh_cmd_preview()
        self.action_switch_tab("tab-run")
        self.notify(f"Added '{item_id}' to Run")

    # ------------------------------------------------------------------
    # Results & Traces (100% from gbench GcsSyncManager)
    # ------------------------------------------------------------------
    def _refresh_runs(self) -> None:
        self._runs_cache = self.store.list_runs()
        runs_table = self.query_one("#runs-table", DataTable)
        runs_table.clear()
        cmp_list = self.query_one("#compare-runs-list", SelectionList)
        exp_list = self.query_one("#export-runs-list", SelectionList)
        cmp_list.clear_options()
        exp_list.clear_options()

        for run in self._runs_cache:
            rid = str(run["run_id"])
            models_s = ", ".join(str(m) for m in (run.get("models") or [])) or "-"
            label = f"{rid} ({run.get('benchmark_mode') or '-'} · {models_s})"
            runs_table.add_row(
                rid,
                str(run.get("started_at") or "-")[:19],
                str(run.get("benchmark_mode") or "-"),
                models_s,
                str(run.get("gbench_commit") or "-")[:8],
                str(run.get("source") or "local"),
                key=rid,
            )
            cmp_list.add_option((label, rid))
            exp_list.add_option((label, rid))

        if self._runs_cache:
            self._select_run(str(self._runs_cache[0]["run_id"]))

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "runs-table" and event.row_key.value:
            self._select_run(str(event.row_key.value))

    def _select_run(self, run_id: str) -> None:
        self._selected_run_id = run_id
        detail = self.store.get_run_detail(run_id)
        metrics_table = self.query_one("#metrics-table", DataTable)
        metrics_table.clear()
        trace_sel = self.query_one("#trace-suite", Select)

        if not detail:
            trace_sel.set_options([("(no detail)", "")])
            return

        rows = self.store.extract_metrics(detail)
        eval_suites: list[str] = []
        for m in rows:
            val_str = f"{m.value:.4g}" if isinstance(m.value, float) else str(m.value if m.value is not None else "-")
            metrics_table.add_row(
                m.model,
                m.kind,
                m.name,
                val_str,
                m.unit,
                str(m.n if m.n is not None else "-"),
                m.status or "-",
                m.scaffold_id[:12] if m.scaffold_id else "-",
            )
            if m.kind == "eval" and m.name not in eval_suites:
                eval_suites.append(m.name)

        if eval_suites:
            trace_sel.set_options([(s, s) for s in eval_suites])
            trace_sel.value = eval_suites[0]
            self._trace_offset = 0
            self._load_traces()
        else:
            trace_sel.set_options([("(no eval traces)", "")])
            tview = self.query_one("#trace-view", RichLog)
            tview.clear()
            tview.write("No eval_*.json sample_traces in this run.")

    def _load_traces(self) -> None:
        tview = self.query_one("#trace-view", RichLog)
        tview.clear()
        suite = str(self.query_one("#trace-suite", Select).value or "")
        if not self._selected_run_id or not suite:
            return
        try:
            payload = self.store.get_run_traces(
                self._selected_run_id,
                suite,
                offset=self._trace_offset,
                limit=20,
            )
        except Exception as exc:  # noqa: BLE001
            tview.write(f"Could not load traces: {exc}")
            return
        total = payload.get("total", 0)
        traces = payload.get("traces") or []
        tview.write(
            f"Run: {self._selected_run_id} · Suite: {suite} · Showing {self._trace_offset + 1}-"
            f"{self._trace_offset + len(traces)} of {total}"
        )
        tview.write("-" * 72)
        for idx, tr in enumerate(traces, start=self._trace_offset + 1):
            tview.write(f"[{idx}] {json.dumps(tr, ensure_ascii=False, default=str)[:1200]}")

    # ------------------------------------------------------------------
    # Compare (100% from gbench compare_runs)
    # ------------------------------------------------------------------
    def _run_compare(self) -> None:
        selected = list(self.query_one("#compare-runs-list", SelectionList).selected)
        banner = self.query_one("#compare-banner", Static)
        table = self.query_one("#compare-table", DataTable)
        table.clear(columns=True)

        if len(selected) < 2:
            banner.update("Select at least 2 runs to compare.")
            return

        cmp_data = self.store.compare_runs(selected)
        comparable = cmp_data.get("comparable", False)
        scaffolds = ", ".join(cmp_data.get("scaffold_ids") or []) or "-"
        divs = ", ".join(cmp_data.get("divergences") or []) or "none"
        banner.update(
            f"Comparable (gbench): {'YES' if comparable else 'NO'} · "
            f"Scaffolds: {scaffolds} · Divergences: {divs}"
        )

        runs_details = cmp_data.get("runs") or []
        run_ids = [str(d["run_id"]) for d in runs_details]
        table.add_columns("Metric", *run_ids)

        by_metric: dict[str, dict[str, str]] = {}
        for d in runs_details:
            rid = str(d["run_id"])
            for m in self.store.extract_metrics(d):
                key = f"{m.kind}:{m.name}"
                val = f"{m.value:.4g}{m.unit}" if isinstance(m.value, float) else f"{m.value}{m.unit}"
                by_metric.setdefault(key, {})[rid] = val

        for key in sorted(by_metric):
            table.add_row(key, *[by_metric[key].get(rid, "-") for rid in run_ids])

    # ------------------------------------------------------------------
    # Export & System
    # ------------------------------------------------------------------
    @work(exclusive=True, group="export")
    async def _export_worker(self) -> None:
        selected = list(self.query_one("#export-runs-list", SelectionList).selected)
        status = self.query_one("#export-status", Static)
        if not selected:
            self.notify("Select at least one run to export", severity="warning")
            return
        schema = str(self.query_one("#exp-schema", Select).value or "gbench")
        fmt = str(self.query_one("#exp-format", Select).value or "jsonl")
        flt = str(self.query_one("#exp-filter", Select).value or "all")
        reas = str(self.query_one("#exp-reasoning", Select).value or "think_tags")
        out_dir = self.query_one("#exp-out", Input).value.strip() or "./exported_dataset"

        status.update("Exporting dataset...")
        try:
            summary = await asyncio.to_thread(
                export_dataset,
                self.cfg.resolved_results_dir,
                selected,
                out_dir,
                schema=schema,
                fmt=fmt,
                split_filter=flt,
                reasoning_mode=reas,
            )
            status.update(
                f"Exported {summary.n_samples} sample(s) and {summary.n_scores} score(s) "
                f"from {summary.n_runs} run(s) -> {summary.output_dir}"
            )
            self.notify(f"Exported dataset to {summary.output_dir}")
        except Exception as exc:  # noqa: BLE001
            status.update(f"Export failed: {exc}")
            self.notify(f"Export failed: {exc}", severity="error")

    def _save_results_dir(self) -> None:
        raw = self.query_one("#sys-results-dir", Input).value.strip()
        self.cfg.results_dir = raw
        save_config(self.cfg)
        self._refresh_runs()
        self._refresh_cmd_preview()
        self.notify(f"Results directory set to {self.cfg.resolved_results_dir}")

    @work(exclusive=True, group="hardware")
    async def _load_hardware_worker(self) -> None:
        hw = await asyncio.to_thread(get_hardware)
        box = self.query_one("#hardware-box", Static)
        lines = [
            f"gbench version : {gbench_version()}",
            f"Host           : {hw.get('hostname')} ({hw.get('username')})",
            f"CPU cores      : {hw.get('cpu_count', hw.get('cpus', '-'))}",
            f"RAM (GB)       : {hw.get('ram_gb', '-')}",
            f"GPU model      : {hw.get('gpu_model') or 'none detected'}",
            f"NVIDIA GPUs    : {len(hw.get('gpu_inventory') or [])}",
            f"Recommended    : {json.dumps(hw.get('recommended') or {}, ensure_ascii=False)}",
        ]
        box.update("\n".join(lines))


def run_tui(results_dir: Path | str | None = None) -> None:
    app = GbenchTuiApp(results_dir=results_dir)
    app.run()
