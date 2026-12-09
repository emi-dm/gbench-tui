"""Stable, versioned machine contract (v1.0) for `gbench-tui` CLI & MCP.

Provides:
- Versioned JSON output envelope:
    Success: `{"schema_version": "1.0", "ok": true, "data": ...}`
    Failure: `{"schema_version": "1.0", "ok": false, "error": {"code": "...", "message": "...", "hint": "..."}}`
- Closed enum of stable error codes (`ErrorCode`) paired with documented exit codes.
- Compact JSON serialization when stdout is not a TTY; pretty JSON only in an interactive terminal.
- Field projection (`--fields`) and cursor-based pagination (`--limit` / `--cursor`) helpers.
- Machine-readable JSON Schema (Draft 2020-12) generation for `gbt schema [command]` and stdlib schema validator.
"""
from __future__ import annotations

import argparse
import base64
import enum
import json
import os
import sys
from typing import Any, Sequence, TextIO

SCHEMA_VERSION = "1.0"
JSON_SCHEMA_DRAFT = "https://json-schema.org/draft/2020-12/schema"


class ErrorCode(str, enum.Enum):
    """Closed enum of machine-readable error codes returned by `gbt --json`."""

    INVALID_ARGS = "invalid_args"
    INVALID_SPEC = "invalid_spec"
    INVALID_SQL = "invalid_sql"
    ENDPOINT_NOT_FOUND = "endpoint_not_found"
    ENDPOINT_UNREACHABLE = "endpoint_unreachable"
    TOKENIZER_MISSING = "tokenizer_missing"
    RUN_ACTIVE = "run_active"
    RUN_NOT_FOUND = "run_not_found"
    JOB_NOT_FOUND = "job_not_found"
    NOT_COMPARABLE = "not_comparable"
    GATE_FAILED = "gate_failed"
    APPROVAL_REQUIRED = "approval_required"
    APPROVAL_DENIED = "approval_denied"
    POLICY_VIOLATION = "policy_violation"
    SECRET_REJECTED = "secret_rejected"
    TIMEOUT = "timeout"
    DEPENDENCY_MISSING = "dependency_missing"
    NOT_FOUND = "not_found"
    RUN_FAILED = "run_failed"
    DOCTOR_FAILED = "doctor_failed"
    INTERNAL_ERROR = "internal_error"


VALID_ERROR_CODES: frozenset[str] = frozenset(e.value for e in ErrorCode)

EXIT_CODES: dict[str, dict[str, Any]] = {
    "0": {
        "meaning": "Success (command succeeded, regression gate passed, or background job queued awaiting approval).",
        "codes": [],
    },
    "1": {
        "meaning": "Evaluation/check verdict failed (regression gate exceeded threshold, doctor found failures, or gbench run failed).",
        "codes": [ErrorCode.GATE_FAILED.value, ErrorCode.DOCTOR_FAILED.value, ErrorCode.RUN_FAILED.value],
    },
    "2": {
        "meaning": "Configuration, validation, comparability, policy, or resource error.",
        "codes": [
            ErrorCode.INVALID_ARGS.value,
            ErrorCode.INVALID_SPEC.value,
            ErrorCode.INVALID_SQL.value,
            ErrorCode.ENDPOINT_NOT_FOUND.value,
            ErrorCode.ENDPOINT_UNREACHABLE.value,
            ErrorCode.TOKENIZER_MISSING.value,
            ErrorCode.RUN_ACTIVE.value,
            ErrorCode.RUN_NOT_FOUND.value,
            ErrorCode.JOB_NOT_FOUND.value,
            ErrorCode.NOT_COMPARABLE.value,
            ErrorCode.APPROVAL_REQUIRED.value,
            ErrorCode.APPROVAL_DENIED.value,
            ErrorCode.POLICY_VIOLATION.value,
            ErrorCode.SECRET_REJECTED.value,
            ErrorCode.DEPENDENCY_MISSING.value,
            ErrorCode.NOT_FOUND.value,
            ErrorCode.INTERNAL_ERROR.value,
        ],
    },
    "124": {
        "meaning": "Wait timeout (`gbt wait --timeout` expired while job was still active).",
        "codes": [ErrorCode.TIMEOUT.value],
    },
}


def normalize_error_code(code: str | ErrorCode) -> str:
    val = code.value if isinstance(code, ErrorCode) else str(code or "").strip()
    if val in VALID_ERROR_CODES:
        return val
    return ErrorCode.INTERNAL_ERROR.value


def ok_envelope(data: Any) -> dict[str, Any]:
    """Wrap a successful command payload in the v1.0 contract envelope."""
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "data": data,
    }


def error_envelope(
    code: str | ErrorCode,
    message: str,
    *,
    hint: str = "",
    details: dict[str, Any] | None = None,
    data: Any = None,
) -> dict[str, Any]:
    """Wrap an error (and optional partial/verdict data) in the v1.0 contract envelope."""
    err_obj: dict[str, Any] = {
        "code": normalize_error_code(code),
        "message": str(message),
    }
    if hint:
        err_obj["hint"] = str(hint)
    if details:
        err_obj["details"] = details
    env: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "ok": False,
        "error": err_obj,
    }
    if data is not None:
        env["data"] = data
    return env


def is_pretty_stdout(stream: TextIO | None = None) -> bool:
    """Pretty-print JSON only when writing to an interactive TTY (or when GBTUI_PRETTY_JSON=1)."""
    env_override = os.environ.get("GBTUI_PRETTY_JSON", "").strip().lower()
    if env_override in ("1", "true", "yes"):
        return True
    if env_override in ("0", "false", "no"):
        return False
    target = stream if stream is not None else sys.stdout
    try:
        return bool(target.isatty())
    except Exception:  # noqa: BLE001
        return False


def dump_json(payload: Any, *, stream: TextIO | None = None, pretty: bool | None = None) -> str:
    """Serialize `payload` compactly for pipes/agents, or pretty-printed for interactive terminals."""
    use_pretty = is_pretty_stdout(stream) if pretty is None else bool(pretty)
    if use_pretty:
        return json.dumps(payload, indent=2, ensure_ascii=False, default=str)
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str)


def emit_json(payload: Any, *, stream: TextIO | None = None, pretty: bool | None = None) -> None:
    target = stream if stream is not None else sys.stdout
    target.write(dump_json(payload, stream=target, pretty=pretty) + "\n")
    target.flush()


# ------------------------------------------------------------------------------------------------
# Projection (`--fields`) and Cursor Pagination (`--limit` / `--cursor`)
# ------------------------------------------------------------------------------------------------
def parse_fields(fields_arg: str | Sequence[str] | None) -> list[str]:
    if not fields_arg:
        return []
    raw_items = [fields_arg] if isinstance(fields_arg, str) else list(fields_arg)
    out: list[str] = []
    for item in raw_items:
        for part in str(item).split(","):
            f = part.strip()
            if f and f not in out:
                out.append(f)
    return out


def _get_dotted(obj: dict[str, Any], path: str) -> tuple[bool, Any]:
    if path in obj:
        return True, obj[path]
    cur: Any = obj
    for seg in path.split("."):
        if isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        else:
            return False, None
    return True, cur


def _set_dotted(dest: dict[str, Any], path: str, value: Any) -> None:
    if "." not in path:
        dest[path] = value
        return
    parts = path.split(".")
    cur = dest
    for seg in parts[:-1]:
        nxt = cur.get(seg)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[seg] = nxt
        cur = nxt
    cur[parts[-1]] = value


def project_dict(obj: dict[str, Any], fields: Sequence[str] | None) -> dict[str, Any]:
    """Keep only requested `fields` (supports top-level and dotted keys)."""
    fs = parse_fields(fields)
    if not fs:
        return obj
    out: dict[str, Any] = {}
    for f in fs:
        found, val = _get_dotted(obj, f)
        if found:
            _set_dotted(out, f, val)
    return out


def project_items(items: Sequence[dict[str, Any]], fields: Sequence[str] | None) -> list[dict[str, Any]]:
    fs = parse_fields(fields)
    if not fs:
        return list(items)
    return [project_dict(it, fs) if isinstance(it, dict) else it for it in items]


def encode_cursor(offset: int) -> str:
    raw = json.dumps({"o": max(0, int(offset))}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None) -> int:
    if not cursor or not str(cursor).strip():
        return 0
    s = str(cursor).strip()
    if s.isdigit():
        return int(s)
    pad = "=" * (-len(s) % 4)
    try:
        raw = base64.urlsafe_b64decode((s + pad).encode("ascii"))
        obj = json.loads(raw.decode("utf-8"))
        if isinstance(obj, dict) and isinstance(obj.get("o"), int) and obj["o"] >= 0:
            return int(obj["o"])
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Invalid pagination cursor {cursor!r}.") from exc
    raise ValueError(f"Invalid pagination cursor {cursor!r}.")


def paginate(
    items: Sequence[Any],
    *,
    limit: int | None = None,
    cursor: str | None = None,
) -> tuple[list[Any], dict[str, Any]]:
    """Slice `items` by opaque cursor + limit, returning `(page, pagination_meta)`."""
    offset = decode_cursor(cursor)
    total = len(items)
    if limit is not None and limit > 0:
        page = list(items[offset : offset + limit])
        next_off = offset + len(page)
        next_cur = encode_cursor(next_off) if next_off < total else None
    else:
        page = list(items[offset:])
        next_cur = None
    meta = {
        "total": total,
        "returned": len(page),
        "offset": offset,
        "limit": limit if (limit is not None and limit > 0) else None,
        "next_cursor": next_cur,
    }
    return page, meta


# ------------------------------------------------------------------------------------------------
# JSON Schema Generation (`gbt schema [command]`) & Stdlib Validator
# ------------------------------------------------------------------------------------------------
def envelope_schema(data_schema: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return Draft 2020-12 JSON Schema for the v1.0 response envelope."""
    success_branch: dict[str, Any] = {
        "type": "object",
        "required": ["schema_version", "ok", "data"],
        "properties": {
            "schema_version": {"const": SCHEMA_VERSION},
            "ok": {"const": True},
            "data": data_schema if data_schema is not None else {},
        },
        "additionalProperties": False,
    }
    error_branch: dict[str, Any] = {
        "type": "object",
        "required": ["schema_version", "ok", "error"],
        "properties": {
            "schema_version": {"const": SCHEMA_VERSION},
            "ok": {"const": False},
            "error": {
                "type": "object",
                "required": ["code", "message"],
                "properties": {
                    "code": {"type": "string", "enum": sorted(VALID_ERROR_CODES)},
                    "message": {"type": "string"},
                    "hint": {"type": "string"},
                    "details": {"type": "object"},
                },
            },
            "data": data_schema if data_schema is not None else {},
        },
        "additionalProperties": False,
    }
    return {
        "$schema": JSON_SCHEMA_DRAFT,
        "oneOf": [success_branch, error_branch],
    }


def _provenance_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["run_id", "gbench_version"],
        "properties": {
            "run_id": {"type": "string"},
            "gbench_version": {"type": "string"},
            "gbench_commit": {"type": "string"},
            "scaffold_id": {"type": "string"},
            "scaffold_ids": {"type": "array", "items": {"type": "string"}},
            "comparable": {"type": ["boolean", "null"]},
        },
    }


def _pagination_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["total", "returned", "offset", "next_cursor"],
        "properties": {
            "total": {"type": "integer"},
            "returned": {"type": "integer"},
            "offset": {"type": "integer"},
            "limit": {"type": ["integer", "null"]},
            "next_cursor": {"type": ["string", "null"]},
        },
    }


# Per-command `data` JSON Schemas (validated in CI against live command outputs)
COMMAND_OUTPUT_SCHEMAS: dict[str, dict[str, Any]] = {
    "schema": {
        "type": "object",
        "properties": {
            "schema_version": {"type": "string"},
            "command": {"type": "string"},
            "envelope": {"type": "object"},
            "error_codes": {"type": "array", "items": {"type": "string"}},
            "exit_codes": {"type": "object"},
            "commands": {"type": "array", "items": {"type": "string"}},
            "input_schema": {"type": "object"},
            "output_schema": {"type": "object"},
        },
    },
    "context": {
        "type": "object",
        "required": ["hardware", "docker", "runtime", "endpoints", "presets", "summary"],
        "properties": {
            "hardware": {"type": "object"},
            "docker": {"type": "object"},
            "runtime": {"type": "object"},
            "active_endpoint": {"type": "string"},
            "endpoints": {"type": "array", "items": {"type": "object"}},
            "presets": {"type": "array", "items": {"type": "object"}},
            "summary": {"type": "object"},
            "agent_guidance": {"type": "object"},
            "pending_approvals": {"type": "integer"},
        },
    },
    "presets": {
        "type": "object",
        "required": ["count", "presets"],
        "properties": {
            "count": {"type": "integer"},
            "presets": {"type": "array", "items": {"type": "object"}},
            "pagination": _pagination_schema(),
        },
    },
    "hardware": {
        "type": "object",
        "properties": {
            "hostname": {"type": "string"},
            "gpu_inventory": {"type": "array"},
            "apple_gpu": {"type": ["object", "null"]},
        },
    },
    "suites": {
        "type": "object",
        "required": ["count"],
        "properties": {
            "gbench_version": {"type": ["string", "null"]},
            "pillars": {"type": "array", "items": {"type": "string"}},
            "filter_pillar": {"type": "string"},
            "count": {"type": "integer"},
            "suites": {"type": "array", "items": {"type": "object"}},
            "golden": {"type": "array", "items": {"type": "object"}},
            "pagination": _pagination_schema(),
        },
    },
    "metrics": {
        "type": "object",
        "required": ["count", "metrics"],
        "properties": {
            "count": {"type": "integer"},
            "metrics": {"type": "array", "items": {"type": "object"}},
            "pagination": _pagination_schema(),
        },
    },
    "runs": {
        "type": "object",
        "required": ["count", "runs"],
        "properties": {
            "count": {"type": "integer"},
            "runs": {"type": "array", "items": {"type": "object"}},
            "pagination": _pagination_schema(),
        },
    },
    "leaderboard": {
        "type": "object",
        "required": ["models"],
        "properties": {
            "gbench_version": {"type": "string"},
            "pillar": {"type": "string"},
            "comparable_only": {"type": "boolean"},
            "benchmarks": {"type": "array", "items": {"type": "string"}},
            "models": {"type": "array", "items": {"type": "object"}},
            "pagination": _pagination_schema(),
            "written_files": {"type": "object"},
        },
    },
    "compare": {
        "type": "object",
        "required": ["run_a", "run_b", "comparable", "benchmarks", "provenance"],
        "properties": {
            "run_a": {"type": "string"},
            "run_b": {"type": "string"},
            "model_a": {"type": "string"},
            "model_b": {"type": "string"},
            "comparable": {"type": ["boolean", "null"]},
            "scaffold_ids": {"type": "array"},
            "divergences": {"type": "array"},
            "benchmarks": {"type": "array", "items": {"type": "object"}},
            "matched_samples": {"type": "integer"},
            "improvements": {"type": "integer"},
            "regressions": {"type": "integer"},
            "provenance": {"type": "object"},
        },
    },
    "traces": {
        "type": "object",
        "required": ["run_id", "count", "samples", "provenance"],
        "properties": {
            "run_id": {"type": "string"},
            "model": {"type": "string"},
            "count": {"type": "integer"},
            "samples": {"type": "array", "items": {"type": "object"}},
            "provenance": _provenance_schema(),
            "pagination": _pagination_schema(),
        },
    },
    "gate": {
        "type": "object",
        "required": ["verdict", "passed", "exit_code", "summary", "provenance"],
        "properties": {
            "verdict": {"type": "string", "enum": ["pass", "fail", "not_comparable", "no_overlap", "error"]},
            "passed": {"type": "boolean"},
            "exit_code": {"type": "integer"},
            "summary": {"type": "string"},
            "comparable": {"type": ["boolean", "null"]},
            "checked_benchmarks": {"type": "array"},
            "failed_benchmarks": {"type": "array"},
            "provenance": {"type": "object"},
        },
    },
    "plan": {
        "type": "object",
        "required": ["valid", "job_spec", "argv", "request_count", "requirements", "policy"],
        "properties": {
            "valid": {"type": "boolean"},
            "validation_errors": {"type": "array", "items": {"type": "string"}},
            "job_spec": {"type": "object"},
            "argv": {"type": "array", "items": {"type": "string"}},
            "request_count": {"type": "integer"},
            "estimated_duration_s": {"type": ["number", "null"]},
            "estimated_duration_source": {"type": "string"},
            "memory_fit": {"type": "object"},
            "requirements": {"type": "object"},
            "policy": {"type": "object"},
            "dry_run": {"type": ["object", "null"]},
        },
    },
    "run": {
        "type": "object",
        "properties": {
            "job_id": {"type": "string"},
            "run_id": {"type": "string"},
            "status": {"type": "string"},
            "exit_code": {"type": ["integer", "null"]},
            "result_dir": {"type": "string"},
            "dry_run": {"type": "boolean"},
            "idempotent_replay": {"type": "boolean"},
            "provenance": {"type": ["object", "null"]},
            "approval": {"type": ["object", "null"]},
        },
    },
    "arena": {
        "type": "object",
        "properties": {
            "job_id": {"type": "string"},
            "status": {"type": "string"},
            "exit_code": {"type": ["integer", "null"]},
            "runs": {"type": "array"},
            "idempotent_replay": {"type": "boolean"},
        },
    },
    "jobs": {
        "type": "object",
        "required": ["jobs", "active_runs"],
        "properties": {
            "jobs": {"type": "array", "items": {"type": "object"}},
            "active_runs": {"type": "array", "items": {"type": "object"}},
            "pagination": _pagination_schema(),
        },
    },
    "status": {
        "type": "object",
        "properties": {
            "job_id": {"type": "string"},
            "run_id": {"type": "string"},
            "status": {"type": "string"},
        },
    },
    "wait": {
        "type": "object",
        "required": ["timed_out"],
        "properties": {
            "timed_out": {"type": "boolean"},
            "job": {"type": "object"},
        },
    },
    "cancel": {
        "type": "object",
        "required": ["killed", "job"],
        "properties": {
            "killed": {"type": "boolean"},
            "job": {"type": "object"},
        },
    },
    "approve": {
        "type": "object",
        "required": ["job_id", "status", "job"],
        "properties": {
            "job_id": {"type": "string"},
            "status": {"type": "string"},
            "job": {"type": "object"},
        },
    },
    "deny": {
        "type": "object",
        "required": ["job_id", "status", "job"],
        "properties": {
            "job_id": {"type": "string"},
            "status": {"type": "string"},
            "job": {"type": "object"},
        },
    },
    "annotate": {
        "type": "object",
        "required": ["run_id", "annotations"],
        "properties": {
            "run_id": {"type": "string"},
            "annotations": {"type": "object"},
            "provenance": _provenance_schema(),
        },
    },
    "view": {
        "type": "object",
        "required": ["screen", "width", "text", "lines"],
        "properties": {
            "screen": {"type": "string"},
            "width": {"type": "integer"},
            "text": {"type": "string"},
            "lines": {"type": "array", "items": {"type": "string"}},
            "meta": {"type": "object"},
        },
    },
    "events": {
        "type": "object",
        "required": ["count", "events"],
        "properties": {
            "count": {"type": "integer"},
            "events": {"type": "array", "items": {"type": "object"}},
            "pagination": _pagination_schema(),
        },
    },
    "mem": {
        "type": "object",
        "properties": {
            "target": {"type": "string"},
            "total_gib": {"type": ["number", "null"]},
        },
    },
    "recommend": {
        "type": "object",
        "required": ["hardware", "candidates"],
        "properties": {
            "hardware": {"type": "object"},
            "pillar": {"type": "string"},
            "ctx": {"type": "integer"},
            "candidates": {"type": "array", "items": {"type": "object"}},
            "recommended": {"type": ["object", "null"]},
            "pagination": _pagination_schema(),
        },
    },
    "doctor": {
        "type": "object",
        "required": ["checks", "fails", "warnings"],
        "properties": {
            "checks": {"type": "array", "items": {"type": "object"}},
            "fails": {"type": "integer"},
            "warnings": {"type": "integer"},
        },
    },
    "docker": {
        "type": "object",
        "properties": {
            "installed": {"type": "boolean"},
            "running": {"type": "boolean"},
            "image": {"type": "string"},
            "image_ready": {"type": "boolean"},
            "ready": {"type": "boolean"},
            "ok": {"type": "boolean"},
            "prctl_ok": {"type": "boolean"},
            "bwrap_ok": {"type": "boolean"},
            "cruxeval_ready": {"type": "boolean"},
            "nestful_ready": {"type": "boolean"},
        },
    },
    "setup": {
        "type": "object",
        "required": ["version", "gbench_version"],
        "properties": {
            "version": {"type": "string"},
            "gbench_version": {"type": "string"},
            "skills_installed": {"type": "array"},
            "mcp_registered": {"type": "array"},
        },
    },
    "export": {
        "type": "object",
        "required": ["runs", "samples", "out_dir"],
        "properties": {
            "runs": {"type": "integer"},
            "samples": {"type": "integer"},
            "scores": {"type": "integer"},
            "out_dir": {"type": "string"},
        },
    },
    "report": {
        "type": "object",
        "required": ["markdown", "html"],
        "properties": {
            "markdown": {"type": "string"},
            "html": {"type": "string"},
            "title": {"type": "string"},
        },
    },
    "merge": {
        "type": "object",
        "required": ["out_dir", "dry_run"],
        "properties": {
            "out_dir": {"type": "string"},
            "dry_run": {"type": "boolean"},
            "result": {},
        },
    },
    "import-gguf": {
        "type": "object",
        "required": ["folder", "bases", "added"],
        "properties": {
            "folder": {"type": "string"},
            "bases": {"type": "array"},
            "added": {"type": "array"},
        },
    },
    "install-mcp": {
        "type": "object",
        "properties": {
            "targets": {"type": "array"},
            "path": {"type": "string"},
        },
    },
    "export-plugin": {
        "type": "object",
        "required": ["out_dir", "targets", "files", "count"],
        "properties": {
            "out_dir": {"type": "string"},
            "targets": {"type": "array", "items": {"type": "string"}},
            "files": {"type": "array", "items": {"type": "string"}},
            "count": {"type": "integer"},
        },
    },
    "install-skill": {
        "type": "object",
        "properties": {
            "targets": {"type": "array"},
            "path": {"type": "string"},
            "skill_md": {"type": "string"},
        },
    },
    "docs": {
        "type": "object",
        "required": ["out_path"],
        "properties": {
            "out_path": {"type": "string"},
            "out_dir": {"type": "string"},
            "llms_txt": {"type": "string"},
        },
    },
    "results-web": {
        "type": "object",
        "required": ["out_path", "include_traces"],
        "properties": {
            "out_path": {"type": "string"},
            "include_traces": {"type": "boolean"},
        },
    },
    "policy": {
        "type": "object",
        "required": ["path", "policy"],
        "properties": {
            "path": {"type": "string"},
            "policy": {"type": "object"},
        },
    },
    "endpoint": {"type": "object"},
    "endpoint.list": {
        "type": "object",
        "required": ["active", "count", "endpoints"],
        "properties": {
            "active": {"type": "string"},
            "count": {"type": "integer"},
            "endpoints": {"type": "array", "items": {"type": "object"}},
            "pagination": _pagination_schema(),
        },
    },
    "endpoint.add": {
        "type": "object",
        "required": ["created", "active", "endpoint"],
        "properties": {
            "created": {"type": "boolean"},
            "active": {"type": "string"},
            "endpoint": {"type": "object"},
        },
    },
    "endpoint.set": {
        "type": "object",
        "required": ["active", "endpoint"],
        "properties": {
            "active": {"type": "string"},
            "endpoint": {"type": "object"},
        },
    },
    "endpoint.rm": {
        "type": "object",
        "required": ["removed", "active"],
        "properties": {
            "removed": {"type": "string"},
            "active": {"type": "string"},
        },
    },
    "env": {"type": "object"},
    "env.list": {
        "type": "object",
        "required": ["gbench_env"],
        "properties": {"gbench_env": {"type": "object"}},
    },
    "env.set": {
        "type": "object",
        "required": ["key", "value", "gbench_env"],
        "properties": {
            "key": {"type": "string"},
            "value": {"type": "string"},
            "gbench_env": {"type": "object"},
        },
    },
    "env.unset": {
        "type": "object",
        "required": ["key", "removed", "gbench_env"],
        "properties": {
            "key": {"type": "string"},
            "removed": {"type": "boolean"},
            "gbench_env": {"type": "object"},
        },
    },
    "db": {"type": "object"},
    "db.sync": {
        "type": "object",
        "required": ["db_path", "local_runs", "scores"],
        "properties": {
            "db_path": {"type": "string"},
            "local_runs": {"type": "integer"},
            "reference_runs": {"type": "integer"},
            "scores": {"type": "integer"},
        },
    },
    "db.query": {
        "type": "object",
        "required": ["columns", "count", "rows"],
        "properties": {
            "columns": {"type": "array", "items": {"type": "string"}},
            "count": {"type": "integer"},
            "rows": {"type": "array", "items": {"type": "object"}},
            "pagination": _pagination_schema(),
        },
    },
    "db.export-submission": {
        "type": "object",
        "required": ["runs", "out_dir"],
        "properties": {
            "runs": {"type": "integer"},
            "out_dir": {"type": "string"},
        },
    },
    "docker.status": {
        "type": "object",
        "required": ["installed", "running", "image", "image_ready", "ready"],
        "properties": {
            "installed": {"type": "boolean"},
            "running": {"type": "boolean"},
            "server_version": {"type": "string"},
            "image": {"type": "string"},
            "image_ready": {"type": "boolean"},
            "ready": {"type": "boolean"},
            "dockerfile": {"type": "string"},
        },
    },
}


def _argparse_action_to_schema(action: argparse.Action) -> dict[str, Any]:
    prop: dict[str, Any] = {}
    if action.help and action.help != argparse.SUPPRESS:
        prop["description"] = str(action.help)
    if isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction, argparse.BooleanOptionalAction)):
        prop["type"] = "boolean"
    elif action.type is int:
        prop["type"] = "integer"
    elif action.type is float:
        prop["type"] = "number"
    else:
        prop["type"] = "string"

    if action.nargs in ("+", "*", argparse.REMAINDER):
        item_t = prop.pop("type", "string")
        prop["type"] = "array"
        prop["items"] = {"type": item_t}
    if action.choices is not None:
        choices_list = list(action.choices)
        if prop.get("type") == "array":
            prop["items"]["enum"] = choices_list
        else:
            prop["enum"] = choices_list
    if action.default is not None and action.default != argparse.SUPPRESS:
        prop["default"] = action.default
    if action.option_strings:
        prop["cli_flags"] = list(action.option_strings)
    return prop


def _collect_subparsers(parser: argparse.ArgumentParser, prefix: str = "") -> dict[str, argparse.ArgumentParser]:
    out: dict[str, argparse.ArgumentParser] = {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, subp in action.choices.items():
                key = f"{prefix}.{name}" if prefix else name
                out[key] = subp
                nested = _collect_subparsers(subp, prefix=key)
                out.update(nested)
    return out


def parser_to_input_schema(subparser: argparse.ArgumentParser) -> dict[str, Any]:
    """Introspect an argparse subparser into a Draft 2020-12 JSON Schema object."""
    props: dict[str, Any] = {}
    required: list[str] = []
    subcommands: list[str] = []
    for action in subparser._actions:
        if isinstance(action, (argparse._HelpAction, argparse._VersionAction)):
            continue
        if isinstance(action, argparse._SubParsersAction):
            subcommands.extend(sorted(action.choices.keys()))
            continue
        name = action.dest
        if not name:
            continue
        props[name] = _argparse_action_to_schema(action)
        is_positional_req = (not action.option_strings) and action.nargs not in ("?", "*", argparse.REMAINDER)
        if getattr(action, "required", False) or is_positional_req:
            if name not in required:
                required.append(name)
    schema: dict[str, Any] = {
        "$schema": JSON_SCHEMA_DRAFT,
        "type": "object",
        "properties": props,
    }
    if required:
        schema["required"] = required
    if subcommands:
        schema["x-subcommands"] = subcommands
    return schema


def build_schema_index(parser: argparse.ArgumentParser) -> dict[str, Any]:
    """Return top-level contract schema index (envelope, error codes, exit codes, commands)."""
    subs = _collect_subparsers(parser)
    return {
        "schema_version": SCHEMA_VERSION,
        "json_schema_draft": JSON_SCHEMA_DRAFT,
        "envelope": envelope_schema(),
        "error_codes": sorted(VALID_ERROR_CODES),
        "exit_codes": EXIT_CODES,
        "commands": sorted(subs.keys()),
    }


def command_schema(parser: argparse.ArgumentParser, command: str) -> dict[str, Any] | None:
    """Return input & output JSON Schemas for a specific CLI command (e.g. `run`, `gate`, `endpoint.add`)."""
    subs = _collect_subparsers(parser)
    key = command.strip().replace(" ", ".")
    subp = subs.get(key)
    if subp is None:
        return None
    root_cmd = key.split(".", 1)[0]
    data_schema = COMMAND_OUTPUT_SCHEMAS.get(key) or COMMAND_OUTPUT_SCHEMAS.get(root_cmd) or {"type": "object"}
    return {
        "schema_version": SCHEMA_VERSION,
        "command": key,
        "description": (subp.description or getattr(subp, "usage", "") or "").strip(),
        "input_schema": parser_to_input_schema(subp),
        "output_schema": envelope_schema(data_schema),
        "error_codes": sorted(VALID_ERROR_CODES),
        "exit_codes": EXIT_CODES,
    }


def _matches_type(val: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(val, dict)
    if expected == "array":
        return isinstance(val, list)
    if expected == "string":
        return isinstance(val, str)
    if expected == "boolean":
        return isinstance(val, bool)
    if expected == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if expected == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    if expected == "null":
        return val is None
    return True


def validate_against_schema(instance: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Lightweight stdlib Draft 2020-12 JSON Schema validator for CI contract tests."""
    errors: list[str] = []
    if not isinstance(schema, dict):
        return errors

    if "oneOf" in schema:
        branch_errors = [validate_against_schema(instance, b, path) for b in schema["oneOf"]]
        matches = sum(1 for errs in branch_errors if not errs)
        if matches != 1:
            errors.append(f"{path}: expected exactly 1 matching oneOf branch, got {matches}")
        return errors

    if "const" in schema and instance != schema["const"]:
        errors.append(f"{path}: expected const {schema['const']!r}, got {instance!r}")
        return errors

    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: value {instance!r} not in enum {schema['enum']!r}")

    if "type" in schema:
        expected = schema["type"]
        allowed = [expected] if isinstance(expected, str) else list(expected)
        if not any(_matches_type(instance, t) for t in allowed):
            errors.append(f"{path}: expected type {allowed}, got {type(instance).__name__}")
            return errors

    if isinstance(instance, dict):
        for req in schema.get("required") or []:
            if req not in instance:
                errors.append(f"{path}: missing required key {req!r}")
        props = schema.get("properties") or {}
        if schema.get("additionalProperties") is False:
            for k in instance:
                if k not in props:
                    errors.append(f"{path}: unexpected additional property {k!r}")
        for k, sub_s in props.items():
            if k in instance:
                errors.extend(validate_against_schema(instance[k], sub_s, f"{path}.{k}"))

    if isinstance(instance, list) and "items" in schema and isinstance(schema["items"], dict):
        for i, item in enumerate(instance):
            errors.extend(validate_against_schema(item, schema["items"], f"{path}[{i}]"))

    return errors
