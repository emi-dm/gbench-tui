"""Direct facade over Google DeepMind's `gbench` package.

Every catalog entry, CLI validation, dry-run, preflight, execution, live progress update,
result listing, trace inspection, run comparison, and shard merge delegates directly to
`gbench`'s own modules without modifying `gbench`'s scoring or data semantics.
"""

from __future__ import annotations

import asyncio
import os
import signal
import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import gbench
from gbench.merge import merge_runs as gbench_merge_runs
from gbench.web.cli_contract import (
    build_argv as gbench_build_argv,
)
from gbench.web.cli_contract import (
    build_subprocess_env,
    discover_catalog,
    hardware_snapshot,
    run_dry_run,
    run_preflight,
    validate_job_spec,
)
from gbench.web.gcs_sync import GcsSyncManager
from gbench.web.progress import ProgressTracker
from gbench.web.schemas import JobProgress, JobSpec
from gbench.web.security import redact_log_line


def gbench_version() -> str:
    return str(getattr(gbench, "__version__", "unknown"))


@lru_cache(maxsize=1)
def get_catalog() -> dict[str, Any]:
    """Return gbench's live catalog (pillars, eval suites, golden tasks, campaigns, presets)."""
    return discover_catalog()


def get_hardware() -> dict[str, Any]:
    """Return gbench's hardware & GPU snapshot and calibration recommendations."""
    return hardware_snapshot()


def validate_spec(spec: JobSpec) -> list[str]:
    """Validate a gbench JobSpec against gbench.cli's parser and post-parse rules."""
    return validate_job_spec(spec)


def build_argv(spec: JobSpec, results_dir: Path | str | None = None) -> list[str]:
    """Convert a validated JobSpec into exact gbench CLI arguments."""
    override = str(Path(results_dir).expanduser().resolve()) if results_dir else None
    return gbench_build_argv(spec, results_dir_override=override)


def command_preview(spec: JobSpec, results_dir: Path | str | None = None) -> str:
    """Human-readable `gbench ...` command preview."""
    return "gbench " + " ".join(build_argv(spec, results_dir=results_dir))


async def dry_run(
    spec: JobSpec,
    results_dir: Path | str | None = None,
    timeout_s: int = 45,
) -> dict[str, Any]:
    override = str(Path(results_dir).expanduser().resolve()) if results_dir else None
    return await run_dry_run(spec, timeout_s=timeout_s, results_dir_override=override)


async def preflight(
    spec: JobSpec,
    results_dir: Path | str | None = None,
    timeout_s: int = 90,
) -> dict[str, Any]:
    override = str(Path(results_dir).expanduser().resolve()) if results_dir else None
    return await run_preflight(spec, timeout_s=timeout_s, results_dir_override=override)


def merge_shards(
    dirs: list[Path],
    out_dir: Path,
    *,
    dry_run_only: bool = False,
) -> Any:
    """Merge sharded gbench eval runs using `gbench.merge.merge_runs`."""
    return gbench_merge_runs(dirs, out_dir, dry_run=dry_run_only)


@dataclass
class RunResult:
    exit_code: int
    argv: list[str]
    cancelled: bool = False
    progress: JobProgress | None = None


class GbenchRunner:
    """Runs `python -m gbench.cli` asynchronously and feeds lines to gbench's ProgressTracker."""

    def __init__(self) -> None:
        self._proc: asyncio.subprocess.Process | None = None
        self._cancelled: bool = False

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def cancel(self) -> None:
        self._cancelled = True
        proc = self._proc
        if proc is None or proc.returncode is not None:
            return
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.terminate()
            except ProcessLookupError:
                return
        try:
            await asyncio.wait_for(proc.wait(), timeout=3.0)
        except TimeoutError:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            await proc.wait()

    async def run(
        self,
        spec: JobSpec,
        results_dir: Path | str,
        *,
        on_line: Callable[[str], None] | None = None,
        on_progress: Callable[[JobProgress], None] | None = None,
    ) -> RunResult:
        res_path = Path(results_dir).expanduser().resolve()
        res_path.mkdir(parents=True, exist_ok=True)
        argv = build_argv(spec, results_dir=res_path)
        cmd = [sys.executable, "-m", "gbench.cli", *argv]
        tracker = ProgressTracker(spec, results_dir=res_path)
        self._cancelled = False

        if on_progress:
            on_progress(tracker.snapshot())

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=build_subprocess_env(),
            start_new_session=True,
        )
        self._proc = proc
        try:
            assert proc.stdout is not None
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                clean = redact_log_line(text)
                tracker.feed_line(clean)
                if on_line:
                    on_line(clean)
                if on_progress:
                    on_progress(tracker.snapshot())
            rc = await proc.wait()
            if rc == 0 and not self._cancelled:
                tracker.mark_completed()
            snap = tracker.snapshot()
            if on_progress:
                on_progress(snap)
            return RunResult(
                exit_code=rc,
                argv=argv,
                cancelled=self._cancelled,
                progress=snap,
            )
        finally:
            self._proc = None


@dataclass
class MetricRow:
    """A single faithful metric row as reported directly by gbench."""

    run_id: str
    model: str
    kind: str
    name: str
    value: Any
    unit: str = ""
    n: int | None = None
    status: str = ""
    scaffold_id: str = ""


def _fmt_metric_rows_from_entry(run_id: str, item: dict[str, Any]) -> list[MetricRow]:
    """Extract exact reported fields from a gbench summary/result dict without altering values."""
    rows: list[MetricRow] = []
    model = str(
        item.get("model_short")
        or item.get("model")
        or item.get("model_name")
        or item.get("served_model_id")
        or "?"
    )
    status = str(item.get("status") or "")
    scaffold_id = str(item.get("scaffold_id") or "")

    # 1. Eval suite result (eval_*.json or summary entry with eval_name)
    if item.get("eval_name"):
        name = str(item["eval_name"])
        score = item.get("score")
        if score is None:
            score = item.get("accuracy")
        n = item.get("num_samples")
        if n is None:
            n = item.get("total_samples")
        if n is None:
            n = item.get("total")
        unit = str(item.get("metric_unit") or item.get("unit") or "")
        rows.append(
            MetricRow(
                run_id=run_id,
                model=model,
                kind="eval",
                name=name,
                value=score,
                unit=unit,
                n=int(n) if isinstance(n, (int, float)) else None,
                status=status,
                scaffold_id=scaffold_id,
            )
        )
        return rows

    # 2. Golden Set result
    if item.get("benchmark_type") == "golden" or "pass_rate" in item or "tasks_passed" in item:
        val = item.get("pass_rate")
        if val is None:
            val = item.get("score")
        total = item.get("tasks_total") or item.get("total_tasks") or item.get("total")
        rows.append(
            MetricRow(
                run_id=run_id,
                model=model,
                kind="golden",
                name="golden_set",
                value=val,
                unit="%",
                n=int(total) if isinstance(total, (int, float)) else None,
                status=status,
                scaffold_id=scaffold_id,
            )
        )
        return rows

    # 3. Quality (GemmaClaw) result
    if item.get("benchmark_type") == "quality" or "scenarios_passed" in item:
        val = item.get("pass_rate") if item.get("pass_rate") is not None else item.get("score")
        total = item.get("scenarios_total") or item.get("total")
        rows.append(
            MetricRow(
                run_id=run_id,
                model=model,
                kind="quality",
                name="quality",
                value=val,
                unit="%",
                n=int(total) if isinstance(total, (int, float)) else None,
                status=status,
                scaffold_id=scaffold_id,
            )
        )
        return rows

    # 4. Serving / throughput / personal performance metrics (verbatim keys reported by gbench)
    perf_keys = (
        ("output_throughput_tok_s", "output_throughput", "tok/s"),
        ("decode_tok_s", "decode", "tok/s"),
        ("tokens_per_second", "tokens_per_second", "tok/s"),
        ("mean_ttft_ms", "mean_ttft", "ms"),
        ("ttft_ms", "ttft", "ms"),
        ("median_ttft_ms", "median_ttft", "ms"),
        ("mean_itl_ms", "mean_itl", "ms"),
        ("median_itl_ms", "median_itl", "ms"),
        ("request_throughput_req_s", "request_throughput", "req/s"),
    )
    for key, label, unit in perf_keys:
        if key in item and item[key] is not None:
            rows.append(
                MetricRow(
                    run_id=run_id,
                    model=model,
                    kind="performance",
                    name=label,
                    value=item[key],
                    unit=unit,
                    status=status,
                    scaffold_id=scaffold_id,
                )
            )
    return rows


class ResultsStore:
    """Faithful reader over a gbench results directory powered by `gbench.web.gcs_sync.GcsSyncManager`."""

    def __init__(self, results_dir: Path | str) -> None:
        self.results_dir = Path(results_dir).expanduser().resolve()
        self._manager = GcsSyncManager(self.results_dir)

    def list_runs(self) -> list[dict[str, Any]]:
        return self._manager.list_runs()

    def get_run_detail(self, run_id: str) -> dict[str, Any] | None:
        return self._manager.get_run_detail(run_id)

    def get_run_traces(
        self,
        run_id: str,
        suite: str,
        *,
        model: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        return self._manager.get_run_traces(
            run_id,
            suite,
            model=model,
            offset=offset,
            limit=limit,
        )

    def compare_runs(self, run_ids: list[str]) -> dict[str, Any]:
        return self._manager.compare_runs(run_ids)

    def extract_metrics(self, detail: dict[str, Any]) -> list[MetricRow]:
        """Extract exact metrics reported by gbench in `detail` (results files + summary.json)."""
        run_id = str(detail.get("run_id") or "")
        rows: list[MetricRow] = []
        seen: set[tuple[str, str, str]] = set()

        for res in detail.get("results") or []:
            if not isinstance(res, dict):
                continue
            for row in _fmt_metric_rows_from_entry(run_id, res):
                key = (row.model, row.kind, row.name)
                if key not in seen:
                    seen.add(key)
                    rows.append(row)

        summary = detail.get("summary") or {}
        if isinstance(summary, dict):
            for entry in summary.get("models") or []:
                if not isinstance(entry, dict):
                    continue
                for row in _fmt_metric_rows_from_entry(run_id, entry):
                    key = (row.model, row.kind, row.name)
                    if key not in seen:
                        seen.add(key)
                        rows.append(row)

        return rows
