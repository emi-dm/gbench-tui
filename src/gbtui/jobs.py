"""Shared active-run registry, background job lifecycle manager, NDJSON event log, and completion hooks.

Used across CLI (`gbt run --background`, `gbt jobs`, `gbt status`, `gbt wait`, `gbt cancel`, `--events-jsonl`),
the native MCP server (`gbt mcp`), and the TUI's Split-Pane Mission Control mode (`[4] Live run` auto-attaching
to external CLI/MCP runs).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, TextIO

from gbench.utils.redaction import redact_secrets
from gbench.web.security import redact_log_line

from . import config

_IO_LOCK = threading.Lock()


def active_runs_dir() -> Path:
    d = config.cache_dir() / "active_runs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def jobs_dir() -> Path:
    d = config.cache_dir() / "jobs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def events_log_path() -> Path:
    return config.cache_dir() / "events.jsonl"


def idempotency_path() -> Path:
    return config.cache_dir() / "idempotency.json"


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def is_pid_alive(pid: int | None) -> bool:
    if not pid or int(pid) <= 0:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _safe_id(raw: str) -> str:
    return "".join(ch if (ch.isalnum() or ch in "._-") else "-" for ch in str(raw or "unknown"))[:120]


# ------------------------------------------------------------------------------------------------
# Active Run Registry (~/.cache/gbench-tui/active_runs/<run_id>.json)
# ------------------------------------------------------------------------------------------------
def write_active_run(state: dict[str, Any]) -> Path:
    run_id = _safe_id(str(state.get("run_id") or "run"))
    payload = dict(state)
    payload["run_id"] = str(state.get("run_id") or run_id)
    payload["pid"] = int(state.get("pid") or os.getpid())
    payload["updated_at"] = time.time()
    lines = payload.get("recent_lines") or payload.get("lines") or []
    if isinstance(lines, list):
        payload["recent_lines"] = [redact_log_line(str(ln)) for ln in lines[-120:]]
        payload.pop("lines", None)
    p = active_runs_dir() / f"{run_id}.json"
    with _IO_LOCK:
        _atomic_write_json(p, payload)
    return p


def remove_active_run(run_id: str) -> None:
    if not run_id:
        return
    p = active_runs_dir() / f"{_safe_id(run_id)}.json"
    with _IO_LOCK:
        p.unlink(missing_ok=True)


def list_active_runs(*, prune_stale: bool = True, exclude_pid: int | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    d = active_runs_dir()
    for fp in sorted(d.glob("*.json")):
        data = _read_json(fp)
        if not data:
            if prune_stale:
                fp.unlink(missing_ok=True)
            continue
        pid = int(data.get("pid") or 0)
        if not is_pid_alive(pid):
            if prune_stale:
                fp.unlink(missing_ok=True)
            continue
        if exclude_pid is not None and pid == exclude_pid:
            continue
        out.append(data)
    out.sort(key=lambda x: float(x.get("started") or x.get("updated_at") or 0.0), reverse=True)
    return out


def get_active_run(run_id: str) -> dict[str, Any] | None:
    p = active_runs_dir() / f"{_safe_id(run_id)}.json"
    data = _read_json(p)
    if not data:
        return None
    if not is_pid_alive(int(data.get("pid") or 0)):
        p.unlink(missing_ok=True)
        return None
    return data


# ------------------------------------------------------------------------------------------------
# Structured Lifecycle Event Log (~/.cache/gbench-tui/events.jsonl)
# ------------------------------------------------------------------------------------------------
def emit_event(
    event_type: str,
    payload: dict[str, Any],
    *,
    origin: str = "cli",
    job_id: str = "",
    stream: TextIO | None = None,
) -> dict[str, Any]:
    """Append a structured NDJSON lifecycle event to events.jsonl (and optional stream/job event log)."""
    clean_payload = redact_secrets(payload) if isinstance(payload, dict) else {"value": redact_log_line(str(payload))}
    record: dict[str, Any] = {
        "ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds"),
        "epoch": round(time.time(), 3),
        "event": event_type,
        "origin": origin or os.environ.get("GBTUI_RUN_ORIGIN") or "cli",
    }
    jid = job_id or os.environ.get("GBTUI_JOB_ID", "")
    if jid:
        record["job_id"] = jid
    record.update(clean_payload)
    line = json.dumps(record, ensure_ascii=False, default=str)

    with _IO_LOCK:
        try:
            p = events_log_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
        if jid:
            try:
                jp = jobs_dir() / f"{_safe_id(jid)}.events.jsonl"
                with jp.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError:
                pass
        if stream is not None:
            try:
                stream.write(line + "\n")
                stream.flush()
            except OSError:
                pass
    return record


def tail_events(
    limit: int = 50,
    *,
    event_type: str | None = None,
    job_id: str | None = None,
) -> list[dict[str, Any]]:
    jid = str(job_id or "").strip()
    p = (jobs_dir() / f"{_safe_id(jid)}.events.jsonl") if jid else events_log_path()
    if jid and not p.is_file():
        p = events_log_path()
    if not p.is_file():
        return []
    try:
        raw_lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for ln in reversed(raw_lines):
        if not ln.strip():
            continue
        try:
            obj = json.loads(ln)
        except ValueError:
            continue
        if jid and obj.get("job_id") != jid:
            continue
        if event_type and obj.get("event") != event_type:
            continue
        out.append(obj)
        if len(out) >= limit:
            break
    out.reverse()
    return out


# ------------------------------------------------------------------------------------------------
# Background Job Registry (~/.cache/gbench-tui/jobs/<job_id>.json)
# ------------------------------------------------------------------------------------------------
def new_job_id(prefix: str = "job") -> str:
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{prefix}-{ts}-{secrets.token_hex(2)}"


def job_path(job_id: str) -> Path:
    return jobs_dir() / f"{_safe_id(job_id)}.json"


def register_job(
    job_id: str,
    *,
    kind: str,
    cmd: list[str],
    origin: str = "cli",
    meta: dict[str, Any] | None = None,
    pid: int | None = None,
    status: str = "starting",
) -> dict[str, Any]:
    now = time.time()
    jdir = jobs_dir()
    rec: dict[str, Any] = {
        "job_id": job_id,
        "kind": kind,
        "origin": origin,
        "status": status,
        "pid": pid,
        "child_pid": None,
        "cmd": list(cmd),
        "created_at": now,
        "updated_at": now,
        "finished_at": None,
        "exit_code": None,
        "run_ids": [],
        "result_dirs": [],
        "active_run_id": "",
        "progress": [0, 0],
        "current": "",
        "error": "",
        "log_path": str(jdir / f"{_safe_id(job_id)}.log"),
        "events_path": str(jdir / f"{_safe_id(job_id)}.events.jsonl"),
        "meta": redact_secrets(meta or {}),
    }
    with _IO_LOCK:
        _atomic_write_json(job_path(job_id), rec)
    return rec


def update_job(job_id: str, **updates: Any) -> dict[str, Any] | None:
    if not job_id:
        return None
    p = job_path(job_id)
    with _IO_LOCK:
        rec = _read_json(p)
        if rec is None:
            return None
        for k, v in updates.items():
            if k == "append_run_id" and v:
                rids = list(rec.get("run_ids") or [])
                if v not in rids:
                    rids.append(v)
                rec["run_ids"] = rids
            elif k == "append_result_dir" and v:
                rds = list(rec.get("result_dirs") or [])
                if v not in rds:
                    rds.append(v)
                rec["result_dirs"] = rds
            else:
                rec[k] = v
        rec["updated_at"] = time.time()
        _atomic_write_json(p, rec)
        return rec


def _reconcile_job(rec: dict[str, Any]) -> dict[str, Any]:
    """Enrich a job record with live active-run progress and reconcile unexpected process exit."""
    st = str(rec.get("status") or "")
    pid = rec.get("pid")
    active_runs = list_active_runs(prune_stale=True)
    matched = next(
        (
            ar for ar in active_runs
            if (ar.get("job_id") and ar.get("job_id") == rec.get("job_id"))
            or (pid and int(ar.get("pid") or 0) == int(pid))
        ),
        None,
    )
    if matched:
        rec["active_run_id"] = matched.get("run_id", rec.get("active_run_id", ""))
        if matched.get("child_pid"):
            rec["child_pid"] = matched.get("child_pid")
        rec["progress"] = matched.get("progress", rec.get("progress", [0, 0]))
        rec["current"] = matched.get("current", rec.get("current", ""))
        rec["phase"] = matched.get("phase", "running")
        rec["recent_lines"] = matched.get("recent_lines", [])[-20:]
        rec["alive"] = True
        return rec

    if st in ("awaiting_approval", "denied"):
        rec["alive"] = False
        return rec
    alive = is_pid_alive(pid)
    rec["alive"] = alive
    if st in ("starting", "running") and pid and not alive:
        # Process exited without final status update (e.g. SIGKILL or unhandled crash)
        rec["status"] = "ok" if rec.get("exit_code") == 0 else "failed"
        if rec["status"] == "failed" and not rec.get("error"):
            rec["error"] = "worker process exited unexpectedly without reporting final status"
        if not rec.get("finished_at"):
            rec["finished_at"] = time.time()
        update_job(rec["job_id"], status=rec["status"], error=rec.get("error", ""), finished_at=rec["finished_at"])
    return rec


def get_job(job_id: str) -> dict[str, Any] | None:
    rec = _read_json(job_path(job_id))
    if not rec:
        return None
    return _reconcile_job(rec)


def list_jobs(*, active_only: bool = False, limit: int = 50) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for fp in sorted(jobs_dir().glob("*.json")):
        rec = _read_json(fp)
        if not rec or not rec.get("job_id"):
            continue
        rec = _reconcile_job(rec)
        if active_only and rec.get("status") not in ("starting", "running", "awaiting_approval"):
            continue
        out.append(rec)
    out.sort(key=lambda x: float(x.get("created_at") or 0.0), reverse=True)
    return out[:limit]


def spawn_background_job(
    kind: str,
    cli_args: list[str],
    *,
    origin: str = "cli",
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Launch a detached `python -m gbtui ...` worker and track it in `~/.cache/gbench-tui/jobs/`."""
    job_id = new_job_id(prefix=kind)
    full_cmd = [sys.executable, "-m", "gbtui", *cli_args]
    rec = register_job(job_id, kind=kind, cmd=full_cmd, origin=origin, meta=meta, status="starting")
    env = dict(os.environ)
    env["GBTUI_JOB_ID"] = job_id
    env["GBTUI_RUN_ORIGIN"] = origin
    log_p = Path(rec["log_path"])
    log_p.parent.mkdir(parents=True, exist_ok=True)
    with log_p.open("wb") as logf:
        proc = subprocess.Popen(
            full_cmd,
            stdout=logf,
            stderr=subprocess.STDOUT,
            env=env,
            start_new_session=True,
        )
    with _IO_LOCK:
        cur = _read_json(job_path(job_id)) or rec
        cur["pid"] = proc.pid
        if cur.get("status") == "starting":
            cur["status"] = "running"
        cur["updated_at"] = time.time()
        _atomic_write_json(job_path(job_id), cur)
        updated = cur
    emit_event("job_started", {"kind": kind, "pid": proc.pid, "cmd": cli_args, "meta": meta or {}}, origin=origin, job_id=job_id)
    return updated


def cancel_pid(pid: int) -> bool:
    if not is_pid_alive(pid):
        return False
    pgid: int | None = None
    try:
        pgid = os.getpgid(pid)
    except OSError:
        pgid = None
    own_pgid = os.getpgrp()
    use_pg = pgid is not None and pgid > 0 and pgid != own_pgid
    try:
        if use_pg:
            os.killpg(pgid, signal.SIGTERM)
        else:
            os.kill(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return False
    for _ in range(30):
        if not is_pid_alive(pid):
            return True
        time.sleep(0.05)
    try:
        if use_pg:
            os.killpg(pgid, signal.SIGKILL)
        else:
            os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    return True


def _mark_run_dir_cancelled(result_dir: str) -> None:
    if not result_dir:
        return
    meta_p = Path(result_dir) / "gbtui.json"
    if not meta_p.is_file():
        return
    data = _read_json(meta_p)
    if not data:
        return
    if data.get("status") in ("running", "starting", "server", "unknown", ""):
        data["status"] = "cancelled"
        data["finished"] = time.time()
        try:
            _atomic_write_json(meta_p, data)
        except OSError:
            pass


def cancel_job(job_id: str) -> dict[str, Any]:
    rec = get_job(job_id)
    if not rec:
        return {"ok": False, "error": f"job '{job_id}' not found"}
    pid = rec.get("pid")
    child_pids: list[int] = []
    if rec.get("child_pid"):
        try:
            child_pids.append(int(rec["child_pid"]))
        except (TypeError, ValueError):
            pass
    result_dirs: list[str] = [str(d) for d in (rec.get("result_dirs") or []) if d]
    for ar in list_active_runs(prune_stale=False):
        if ar.get("job_id") == job_id or (rec.get("active_run_id") and ar.get("run_id") == rec.get("active_run_id")):
            if ar.get("child_pid"):
                try:
                    cp = int(ar["child_pid"])
                    if cp not in child_pids:
                        child_pids.append(cp)
                except (TypeError, ValueError):
                    pass
            if ar.get("result_dir") and str(ar["result_dir"]) not in result_dirs:
                result_dirs.append(str(ar["result_dir"]))

    killed_child = False
    for cp in child_pids:
        if cancel_pid(cp):
            killed_child = True
    killed_parent = cancel_pid(int(pid)) if pid else False
    killed = bool(killed_child or killed_parent)

    for rd in result_dirs:
        _mark_run_dir_cancelled(rd)
    if rec.get("active_run_id"):
        remove_active_run(str(rec["active_run_id"]))
    updated = update_job(job_id, status="cancelled", finished_at=time.time()) or rec
    emit_event(
        "job_cancelled",
        {"job_id": job_id, "pid": pid, "child_pids": child_pids, "killed": killed},
        origin=str(rec.get("origin") or "cli"),
        job_id=job_id,
    )
    return {"ok": True, "killed": killed, "job": updated}


def wait_job(job_id: str, *, timeout: float | None = None, poll_s: float = 0.25) -> dict[str, Any]:
    deadline = (time.monotonic() + timeout) if timeout is not None else None
    while True:
        rec = get_job(job_id)
        if not rec:
            return {"ok": False, "timed_out": False, "error": f"job '{job_id}' not found"}
        if rec.get("status") not in ("starting", "running", "awaiting_approval"):
            return {"ok": rec.get("status") in ("ok", "done", "finished"), "timed_out": False, "job": rec}
        if deadline is not None and time.monotonic() >= deadline:
            return {"ok": False, "timed_out": True, "job": rec}
        time.sleep(poll_s)


# ------------------------------------------------------------------------------------------------
# Human Approval Queue (`awaiting_approval` -> `approve_job` / `deny_job`)
# ------------------------------------------------------------------------------------------------
def create_pending_approval_job(
    kind: str,
    cli_args: list[str],
    *,
    reasons: list[str],
    origin: str = "cli",
    meta: dict[str, Any] | None = None,
    idempotency_key: str = "",
) -> dict[str, Any]:
    """Queue a job in `awaiting_approval` without starting it until a human approves in TUI or CLI."""
    job_id = new_job_id(prefix=kind)
    full_cmd = [sys.executable, "-m", "gbtui", *cli_args]
    rec = register_job(job_id, kind=kind, cmd=full_cmd, origin=origin, meta=meta, status="awaiting_approval")
    now = time.time()
    approval_obj = {
        "required": True,
        "decision": "pending",
        "reasons": list(reasons),
        "requested_at": now,
        "decided_at": None,
        "note": "",
    }
    updated = update_job(
        job_id,
        cli_args=list(cli_args),
        approval=approval_obj,
        idempotency_key=idempotency_key,
    ) or rec
    if idempotency_key:
        record_idempotency(idempotency_key, job_id=job_id, kind=kind, status="awaiting_approval")
    emit_event(
        "approval_requested",
        {"job_id": job_id, "kind": kind, "reasons": list(reasons), "meta": meta or {}},
        origin=origin,
        job_id=job_id,
    )
    return updated


def list_pending_approvals() -> list[dict[str, Any]]:
    """Return all jobs currently waiting for human approval."""
    return [j for j in list_jobs(active_only=True, limit=100) if j.get("status") == "awaiting_approval"]


def approve_job(job_id: str, *, note: str = "", approved_by: str = "human") -> dict[str, Any]:
    """Approve a pending job and immediately launch its detached background worker."""
    rec = get_job(job_id)
    if not rec:
        return {"ok": False, "error": f"job '{job_id}' not found", "code": "job_not_found"}
    if rec.get("status") != "awaiting_approval":
        return {"ok": False, "error": f"job '{job_id}' is not awaiting approval (status={rec.get('status')})", "code": "invalid_args"}

    cli_args = list(rec.get("cli_args") or [])
    if not cli_args:
        cmd = list(rec.get("cmd") or [])
        cli_args = cmd[3:] if len(cmd) >= 3 and cmd[1:3] == ["-m", "gbtui"] else cmd
    if "--approved" not in cli_args:
        cli_args.append("--approved")
    full_cmd = [sys.executable, "-m", "gbtui", *cli_args]

    env = dict(os.environ)
    env["GBTUI_JOB_ID"] = job_id
    env["GBTUI_RUN_ORIGIN"] = str(rec.get("origin") or "cli")
    env["GBTUI_APPROVED"] = "1"
    log_p = Path(rec["log_path"])
    log_p.parent.mkdir(parents=True, exist_ok=True)
    with log_p.open("wb") as logf:
        proc = subprocess.Popen(
            full_cmd,
            stdout=logf,
            stderr=subprocess.STDOUT,
            env=env,
            start_new_session=True,
        )

    ap = dict(rec.get("approval") or {})
    ap.update({"decision": "approved", "decided_at": time.time(), "note": note.strip(), "approved_by": approved_by})
    updated = update_job(
        job_id,
        status="running",
        pid=proc.pid,
        cmd=full_cmd,
        cli_args=cli_args,
        approval=ap,
    ) or rec
    emit_event(
        "approval_granted",
        {"job_id": job_id, "pid": proc.pid, "approved_by": approved_by, "note": note.strip()},
        origin=str(rec.get("origin") or "cli"),
        job_id=job_id,
    )
    return {"ok": True, "job_id": job_id, "status": "running", "job": updated}


def deny_job(job_id: str, *, reason: str = "", denied_by: str = "human") -> dict[str, Any]:
    """Deny a pending job so it never executes."""
    rec = get_job(job_id)
    if not rec:
        return {"ok": False, "error": f"job '{job_id}' not found", "code": "job_not_found"}
    if rec.get("status") != "awaiting_approval":
        return {"ok": False, "error": f"job '{job_id}' is not awaiting approval (status={rec.get('status')})", "code": "invalid_args"}

    now = time.time()
    ap = dict(rec.get("approval") or {})
    ap.update({"decision": "denied", "decided_at": now, "reason": reason.strip(), "denied_by": denied_by})
    updated = update_job(
        job_id,
        status="denied",
        exit_code=2,
        error=reason.strip() or "Denied by human oversight policy.",
        finished_at=now,
        approval=ap,
    ) or rec
    emit_event(
        "approval_denied",
        {"job_id": job_id, "denied_by": denied_by, "reason": reason.strip()},
        origin=str(rec.get("origin") or "cli"),
        job_id=job_id,
    )
    return {"ok": True, "job_id": job_id, "status": "denied", "job": updated}


# ------------------------------------------------------------------------------------------------
# Safe Retries / Idempotency Registry (`--idempotency-key`)
# ------------------------------------------------------------------------------------------------
def _load_idempotency_map() -> dict[str, dict[str, Any]]:
    data = _read_json(idempotency_path())
    return data if isinstance(data, dict) else {}


def lookup_idempotency(key: str) -> dict[str, Any] | None:
    """Look up an existing live/completed job or sync run for `key` to prevent duplicate runs on retry."""
    k = str(key or "").strip()
    if not k:
        return None
    with _IO_LOCK:
        table = _load_idempotency_map()
        entry = table.get(k)
    if not isinstance(entry, dict):
        return None
    jid = str(entry.get("job_id") or "").strip()
    if jid:
        job_rec = get_job(jid)
        if job_rec and job_rec.get("status") in ("starting", "running", "awaiting_approval", "ok", "done", "finished"):
            return {"kind": "job", "entry": entry, "job": job_rec}
        return None
    if entry.get("status") in ("ok", "done", "finished") and entry.get("result"):
        return {"kind": "sync", "entry": entry, "result": entry["result"]}
    return None


def record_idempotency(
    key: str,
    *,
    kind: str,
    job_id: str = "",
    run_id: str = "",
    status: str = "running",
    result: dict[str, Any] | None = None,
) -> None:
    k = str(key or "").strip()
    if not k:
        return
    with _IO_LOCK:
        table = _load_idempotency_map()
        table[k] = {
            "key": k,
            "kind": kind,
            "job_id": job_id,
            "run_id": run_id,
            "status": status,
            "updated_at": time.time(),
            "result": redact_secrets(result) if isinstance(result, dict) else None,
        }
        # Bound cache size to last 500 keys
        if len(table) > 500:
            oldest = sorted(table.items(), key=lambda kv: float((kv[1] or {}).get("updated_at") or 0.0))[:-500]
            for old_k, _ in oldest:
                table.pop(old_k, None)
        _atomic_write_json(idempotency_path(), table)


# ------------------------------------------------------------------------------------------------
# Completion Hook Runner (--on-complete / Settings.on_complete_hook)
# ------------------------------------------------------------------------------------------------
def run_on_complete_hook(cmd: str, payload: dict[str, Any], *, timeout_s: float = 30.0) -> dict[str, Any] | None:
    cmd_s = str(cmd or "").strip()
    if not cmd_s:
        return None
    clean = redact_secrets(payload)
    env = dict(os.environ)
    env["GBTUI_EVENT_JSON"] = json.dumps(clean, ensure_ascii=False, default=str)
    env["GBTUI_RUN_ID"] = str(clean.get("run_id") or "")
    env["GBTUI_STATUS"] = str(clean.get("status") or "")
    env["GBTUI_RESULT_DIR"] = str(clean.get("result_dir") or "")
    env["GBTUI_EXIT_CODE"] = str(clean.get("exit_code") if clean.get("exit_code") is not None else "")
    try:
        proc = subprocess.run(
            cmd_s,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=env,
            check=False,
        )
        return {
            "ok": proc.returncode == 0,
            "exit_code": proc.returncode,
            "stdout": redact_log_line((proc.stdout or "").strip())[:1000],
            "stderr": redact_log_line((proc.stderr or "").strip())[:1000],
        }
    except (subprocess.SubprocessError, OSError) as exc:
        return {"ok": False, "exit_code": -1, "stderr": str(exc)}
