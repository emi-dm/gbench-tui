"""Reading `gbench` results faithfully via `gbench.web.gcs_sync.GcsSyncManager`.

Every score, sample trace, status, scaffold_id, and run comparison comes directly from
`gbench`'s own JSON artifacts (`metadata.json`, `summary.json`, `eval_*.json`, `golden_*.json`,
`quality_*.json`, `serving_*.json`). Nothing is re-scored or invented.
"""
from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import gbench
from gbench.utils.redaction import redact_secrets
from gbench.web.gcs_sync import GcsSyncManager

from . import catalog, config


def _load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _load_dict(p: Path) -> dict:
    d = _load(p)
    return d if isinstance(d, dict) else {}


def _find_gbench_root(run_dir: Path) -> Path:
    """Locate the directory containing gbench's summary.json / metadata.json / eval_*.json."""
    if (run_dir / "summary.json").is_file() or (run_dir / "metadata.json").is_file() or any(run_dir.glob("eval_*.json")):
        return run_dir
    # gbench sometimes creates a timestamped subdir inside --results-dir
    for child in sorted(run_dir.iterdir(), reverse=True):
        if child.is_dir() and not child.name.startswith("."):
            if (child / "summary.json").is_file() or (child / "metadata.json").is_file() or any(child.glob("eval_*.json")):
                return child
    return run_dir


@dataclass
class Score:
    kind: str                  # golden | eval | perf | quality
    name: str                  # "golden_set", suite, "quality", or verbatim perf metric name
    value: float | None        # exact value reported by gbench
    unit: str = "%"
    n: int = 0
    correct: int | None = None
    status: str = ""
    pillar: str = ""
    comparable: bool | None = None
    scaffold_id: str = ""
    detail: str = ""
    file: str = ""


@dataclass
class Run:
    id: str
    path: Path
    gbench_dir: Path | None = None
    meta: dict = field(default_factory=dict)          # gbtui.json (endpoint/notes only)
    metadata: dict = field(default_factory=dict)      # gbench metadata.json
    summary: dict = field(default_factory=dict)       # gbench summary.json
    scores: list = field(default_factory=list)

    @property
    def root(self) -> Path:
        return self.gbench_dir or self.path

    @property
    def endpoint(self) -> dict:
        return (self.meta.get("spec") or {}).get("endpoint") or {}

    @property
    def gbench_tags(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for t in (self.metadata.get("tags") or []):
            if isinstance(t, str) and ":" in t:
                k, v = t.split(":", 1)
                out[k.strip().lower()] = v.strip()
        return out

    @property
    def model(self) -> str:
        ep = self.endpoint
        if ep.get("name"):
            return str(ep["name"])
        for m in (self.metadata.get("models") or []):
            if m:
                return str(m)
        for r in (self.summary.get("models") or []) + (self.summary.get("failures") or []):
            if isinstance(r, dict):
                m = r.get("model_short") or r.get("model") or r.get("model_name") or r.get("served_model_id")
                if m:
                    return str(m)
        return "?"

    @property
    def quant(self) -> str:
        if self.gbench_tags.get("quant"):
            return config.normalize_quant(self.gbench_tags["quant"])
        ep = self.endpoint
        if ep.get("quant"):
            q = config.normalize_quant(ep["quant"])
            if q:
                return q
        for cand in (ep.get("gguf"), ep.get("model"), ep.get("name"), self.model):
            q = config.detect_quant(str(cand or ""))
            if q:
                return q
        return ""

    @property
    def target_harness(self) -> str:
        return ""

    @property
    def eval_harness(self) -> str:
        return ""

    @property
    def base_model(self) -> str:
        return config.split_model_quant(self.model, self.quant)[0]

    @property
    def model_label(self) -> str:
        if self.quant:
            return f"{self.base_model} ({self.quant})"
        return self.model

    @property
    def tier(self) -> str:
        t = (self.meta.get("spec") or {}).get("tier")
        if t:
            return str(t)
        bm = self.metadata.get("benchmark_mode")
        if bm:
            return "perf" if bm == "performance" else str(bm)
        if any(s.kind == "golden" for s in self.scores):
            return "golden"
        if any(s.kind == "eval" for s in self.scores):
            return "evals"
        if any(s.kind == "quality" for s in self.scores):
            return "quality"
        return "perf"

    @property
    def status(self) -> str:
        return str(self.meta.get("status") or ("ok" if (self.summary or self.scores) else "unknown"))

    @property
    def started(self) -> float:
        ts = self.meta.get("started")
        if isinstance(ts, (int, float)) and ts > 0:
            return float(ts)
        try:
            return self.path.stat().st_mtime
        except OSError:
            return 0.0

    @property
    def elapsed(self) -> float:
        e = self.meta.get("elapsed_s")
        return float(e) if isinstance(e, (int, float)) else 0.0

    @property
    def duration(self) -> float:
        return self.elapsed

    @property
    def archived(self) -> bool:
        return bool(self.meta.get("archived", False))

    @property
    def valid(self) -> bool:
        return bool(self.meta.get("valid", True))

    @property
    def invalid_reason(self) -> str:
        return str(self.meta.get("invalid_reason") or "")

    @property
    def annotations(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "invalid_reason": self.invalid_reason,
            "note": self.note,
            "tags": self.tags,
            "archived": self.archived,
        }

    @property
    def dry_run(self) -> bool:
        return bool((self.meta.get("spec") or {}).get("dry_run", False))

    @property
    def when(self) -> str:
        if self.started:
            return time.strftime("%Y-%m-%d %H:%M", time.localtime(self.started))
        return str(self.metadata.get("timestamp") or self.summary.get("timestamp") or "")[:16]

    @property
    def note(self) -> str:
        return str(self.meta.get("notes") or self.meta.get("note") or "")

    @property
    def notes(self) -> str:
        return self.note

    @property
    def tags(self) -> list[str]:
        t = list(self.meta.get("tags") or [])
        for gt in (self.metadata.get("tags") or []):
            if str(gt) not in t:
                t.append(str(gt))
        return t

    @property
    def gbench_commit(self) -> str:
        gb = self.metadata.get("gbench")
        if isinstance(gb, dict) and gb.get("commit"):
            return str(gb["commit"])
        return ""

    @property
    def gbench_version(self) -> str:
        gb = self.metadata.get("gbench")
        if isinstance(gb, dict) and gb.get("version"):
            return str(gb["version"])
        return str(getattr(gbench, "__version__", "unknown"))

    @property
    def scaffold_ids(self) -> list[str]:
        return sorted({str(sc.scaffold_id) for sc in self.scores if getattr(sc, "scaffold_id", "")})

    @property
    def comparable(self) -> bool | None:
        flags = [sc.comparable for sc in self.scores if sc.comparable is not None]
        if not flags:
            return None
        return all(flags)

    @property
    def cmd(self) -> str:
        c = self.meta.get("cmd")
        if isinstance(c, list):
            return " ".join(str(x) for x in c)
        return str(c or "")

    @property
    def headline(self) -> str:
        return summary_line(self)


def _to_pct(val: Any) -> float | None:
    if not isinstance(val, (int, float)):
        return None
    f = float(val)
    # gbench reports some accuracies in [0, 1] and some already in [0, 100]
    return round(f * 100.0, 4) if 0.0 <= f <= 1.0 else round(f, 4)


def _scores_from_payload(data: dict[str, Any], filename: str = "") -> list[Score]:
    """Extract verbatim gbench metrics from one result JSON or summary entry."""
    scores: list[Score] = []
    status = str(data.get("status") or "")
    scaffold_id = str(data.get("scaffold_id") or "")

    # 1. Eval suite
    if data.get("eval_name"):
        name = str(data["eval_name"]).lower()
        raw_val = data.get("score")
        if raw_val is None:
            raw_val = data.get("accuracy")
        unit = str(data.get("metric_unit") or data.get("unit") or "%")
        val = float(raw_val) if isinstance(raw_val, (int, float)) else None
        if val is not None and unit == "%" and 0.0 <= val <= 1.0:
            # Keep gbench's percentage scale consistent only when gbench marks % in 0..1
            val = round(val * 100.0, 2)
        n = data.get("num_samples")
        if n is None:
            n = data.get("total_samples")
        if n is None:
            n = data.get("total")
        if n is None and isinstance(data.get("sample_traces"), list):
            n = len(data["sample_traces"])
        correct = data.get("correct_samples")
        if correct is None:
            correct = data.get("num_correct")
        comp = data.get("comparable")
        scores.append(Score(
            kind="eval",
            name=name,
            value=val,
            unit=unit,
            n=int(n) if isinstance(n, (int, float)) else 0,
            correct=int(correct) if isinstance(correct, (int, float)) else None,
            status=status,
            pillar=catalog.pillar_of(name),
            comparable=bool(comp) if comp is not None else None,
            scaffold_id=scaffold_id,
            detail=str(data.get("error") or ""),
            file=filename,
        ))
        return scores

    # 2. Golden Set (supports both gbench 0.6 summary.json `accuracy_percent`/`task_results` & legacy keys)
    if (
        data.get("benchmark_type") == "golden"
        or "tasks_passed" in data
        or "passed_cases" in data
        or "task_results" in data
        or (filename.startswith("golden") and "pass_rate" in data)
    ):
        raw_acc = data.get("accuracy_percent")
        if isinstance(raw_acc, (int, float)):
            val: float | None = round(float(raw_acc), 2)
        else:
            val = _to_pct(data.get("pass_rate") if data.get("pass_rate") is not None else data.get("score"))
        applicable = data.get("applicable_tasks")
        total = (
            applicable
            if isinstance(applicable, (int, float)) and applicable > 0
            else (data.get("tasks_total") or data.get("total_tasks") or data.get("total") or 0)
        )
        passed = data.get("passed_cases")
        if passed is None:
            passed = data.get("tasks_passed")
        if passed is None:
            passed = data.get("passed")
        if val is None and isinstance(passed, (int, float)) and isinstance(total, (int, float)) and total > 0:
            val = round(100.0 * float(passed) / float(total), 2)
        harness_errs = data.get("harness_errors") or []
        g_status = "error" if harness_errs else (status or ("passed" if val == 100.0 else "evaluated"))
        scores.append(Score(
            kind="golden",
            name="golden_set",
            value=val,
            unit="%",
            n=int(total) if isinstance(total, (int, float)) else 0,
            correct=int(passed) if isinstance(passed, (int, float)) else None,
            status=g_status,
            pillar="Golden Set",
            scaffold_id=scaffold_id,
            detail="; ".join(str(x) for x in harness_errs) if harness_errs else "",
            file=filename,
        ))
        return scores

    # 3. Quality (GemmaClaw)
    if data.get("benchmark_type") == "quality" or "scenarios_passed" in data:
        val = _to_pct(data.get("pass_rate") if data.get("pass_rate") is not None else data.get("score"))
        total = data.get("scenarios_total") or data.get("total") or 0
        passed = data.get("scenarios_passed")
        scores.append(Score(
            kind="quality",
            name="quality",
            value=val,
            unit="%",
            n=int(total) if isinstance(total, (int, float)) else 0,
            correct=int(passed) if isinstance(passed, (int, float)) else None,
            status=status,
            pillar="Quality",
            scaffold_id=scaffold_id,
            file=filename,
        ))
        return scores

    # 4. Serving / Personal performance metrics (verbatim gbench keys)
    perf_keys = (
        ("output_throughput_tok_s", "decode tok/s", "tok/s"),
        ("decode_tok_s", "decode tok/s", "tok/s"),
        ("tokens_per_second", "decode tok/s", "tok/s"),
        ("mean_ttft_ms", "TTFT ms", "ms"),
        ("median_ttft_ms", "TTFT ms", "ms"),
        ("ttft_ms", "TTFT ms", "ms"),
        ("mean_itl_ms", "ITL ms", "ms"),
        ("request_throughput_req_s", "req/s", "req/s"),
    )
    seen_perf: set[str] = set()
    for key, label, unit in perf_keys:
        if key in data and isinstance(data[key], (int, float)) and label not in seen_perf:
            seen_perf.add(label)
            scores.append(Score(
                kind="perf",
                name=label,
                value=float(data[key]),
                unit=unit,
                status=status,
                pillar="Performance",
                scaffold_id=scaffold_id,
                file=filename,
            ))
    return scores


def load_run(run_dir: Path) -> Run | None:
    if not run_dir.is_dir():
        return None
    meta = _load_dict(run_dir / "gbtui.json")
    gb_root = _find_gbench_root(run_dir)
    metadata = _load_dict(gb_root / "metadata.json")
    summary = _load_dict(gb_root / "summary.json")
    if not meta and not metadata and not summary and not any(gb_root.glob("eval_*.json")):
        return None

    scores: list[Score] = []
    seen: set[tuple[str, str]] = set()

    # Prefer per-suite result files produced by gbench (eval_*.json, golden_*.json, quality_*.json, serving_*.json)
    for fp in sorted(gb_root.glob("*.json")):
        if fp.name in ("metadata.json", "summary.json", "gbtui.json") or fp.is_symlink():
            continue
        payload = _load_dict(fp)
        if not payload:
            continue
        for sc in _scores_from_payload(payload, filename=fp.name):
            key = (sc.kind, sc.name)
            if key not in seen:
                seen.add(key)
                scores.append(sc)

    # Supplement from gbench's summary.json if not already captured
    for entry in (summary.get("models") or []):
        if not isinstance(entry, dict):
            continue
        for sc in _scores_from_payload(entry, filename="summary.json"):
            key = (sc.kind, sc.name)
            if key not in seen:
                seen.add(key)
                scores.append(sc)

    return Run(
        id=run_dir.name,
        path=run_dir,
        gbench_dir=gb_root,
        meta=meta,
        metadata=metadata,
        summary=summary,
        scores=scores,
    )


def load_runs(results_dir: Path, include_archived: bool = False) -> list[Run]:
    """Load all gbench runs in `results_dir`, newest first."""
    if not results_dir.is_dir():
        return []
    runs: list[Run] = []

    for child in sorted(results_dir.iterdir(), reverse=True):
        if child.is_dir() and not child.name.startswith("."):
            r = load_run(child)
            if r is not None and (include_archived or (not r.archived and not r.dry_run)):
                runs.append(r)

    if not runs:
        r = load_run(results_dir)
        if r is not None and (include_archived or (not r.archived and not r.dry_run)):
            runs.append(r)

    runs.sort(key=lambda x: (x.started, x.id), reverse=True)
    return runs


list_runs = load_runs


def _format_messages(msgs: Any) -> str:
    """Render OpenAI-style `messages` list from gbench `sample_traces` into readable text."""
    if isinstance(msgs, str):
        return msgs
    if not isinstance(msgs, list):
        return ""
    parts: list[str] = []
    for m in msgs:
        if not isinstance(m, dict):
            parts.append(str(m))
            continue
        role = str(m.get("role") or "user").strip()
        content = m.get("content")
        if isinstance(content, list):
            chunks = []
            for c in content:
                if isinstance(c, dict):
                    if c.get("type") == "text" and c.get("text"):
                        chunks.append(str(c["text"]))
                    elif c.get("type"):
                        chunks.append(f"[{c['type']}]")
                else:
                    chunks.append(str(c))
            body = "\n".join(chunks)
        else:
            body = "" if content is None else str(content)
        if len(msgs) == 1 and role == "user":
            parts.append(body)
        else:
            parts.append(f"[{role}]\n{body}")
    return "\n\n".join(p for p in parts if p.strip())


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val)


def samples(run: Run, suite_name: str | None = None) -> list[dict]:
    """Read verbatim per-sample traces from gbench's `eval_*.json` or `golden_*.json` files."""
    out: list[dict] = []
    root = run.root
    for fp in sorted(root.glob("*.json")):
        if fp.name in ("metadata.json", "summary.json", "gbtui.json") or fp.is_symlink():
            continue
        payload = _load_dict(fp)
        if not payload:
            continue
        ev = str(payload.get("eval_name") or ("golden_set" if fp.name.startswith("golden") else fp.stem)).lower()
        if suite_name and ev != suite_name.lower():
            continue
        traces = payload.get("sample_traces")
        if not isinstance(traces, list) and fp.name.startswith("golden"):
            traces = payload.get("results")
        if not isinstance(traces, list):
            continue
        for idx, raw in enumerate(traces):
            if not isinstance(raw, dict):
                continue
            tr = redact_secrets(raw)
            passed = None
            for k in ("correct", "passed", "is_correct", "exact_match", "pass"):
                if k in tr and tr[k] is not None:
                    passed = bool(tr[k])
                    break
            if passed is None:
                st = str(tr.get("status") or "").lower()
                if st in ("pass", "passed", "ok", "correct"):
                    passed = True
                elif st in ("fail", "failed", "wrong", "incorrect", "error"):
                    passed = False

            prompt = (
                _clean_str(tr.get("prompt"))
                or _clean_str(tr.get("question"))
                or _clean_str(tr.get("input"))
                or _format_messages(tr.get("messages"))
            )
            response = (
                _clean_str(tr.get("response_text"))
                or _clean_str(tr.get("response"))
                or _clean_str(tr.get("prediction"))
                or _clean_str(tr.get("output"))
                or _clean_str(tr.get("completion"))
                or _clean_str(tr.get("assistant_reply"))
            )
            reasoning = (
                _clean_str(tr.get("reasoning_content"))
                or _clean_str(tr.get("reasoning"))
                or _clean_str(tr.get("thinking"))
            )
            gold = (
                _clean_str(tr.get("gold_answer"))
                or _clean_str(tr.get("gold"))
                or _clean_str(tr.get("reference"))
                or _clean_str(tr.get("expected"))
                or _clean_str(tr.get("ground_truth"))
            )
            tcalls = tr.get("tool_calls") or tr.get("emitted_function_calls") or []
            if not isinstance(tcalls, list):
                tcalls = [tcalls] if tcalls else []
            out.append({
                "suite": ev,
                "idx": tr.get("sample_idx", tr.get("idx", tr.get("id", idx))),
                "sample_key": _clean_str(tr.get("sample_key")),
                "category": _clean_str(tr.get("category")),
                "score_detail": _clean_str(tr.get("score_detail")),
                "passed": passed,
                "prompt": prompt,
                "response": response,
                "reasoning": reasoning,
                "gold": gold,
                "tool_calls": tcalls,
                "decode_tok_s": tr.get("decode_tok_s"),
                "completion_tokens": tr.get("completion_tokens"),
                "finish_reason": _clean_str(tr.get("finish_reason") or tr.get("stop_reason")),
                "status": _clean_str(tr.get("status")),
                "error": _clean_str(tr.get("error") or tr.get("failure_reason")),
                "raw": tr,
            })

    # Also extract per-task Golden Set verdicts stored inside gbench 0.6's summary.json
    if (not suite_name or suite_name.lower() in ("golden", "golden_set")) and not any(x["suite"] == "golden_set" for x in out):
        summary = run.summary or _load_dict(root / "summary.json")
        for model_entry in (summary.get("models") or []):
            if not isinstance(model_entry, dict):
                continue
            task_results = model_entry.get("task_results")
            if not isinstance(task_results, list):
                continue
            for idx, raw in enumerate(task_results):
                if not isinstance(raw, dict):
                    continue
                tr = redact_secrets(raw)
                st = str(tr.get("status") or "").lower()
                if st == "not_applicable":
                    passed: bool | None = None
                elif "passed" in tr and tr["passed"] is not None:
                    passed = bool(tr["passed"])
                elif st in ("pass", "passed", "ok"):
                    passed = True
                elif st in ("fail", "failed", "error"):
                    passed = False
                else:
                    passed = None
                tid = _clean_str(tr.get("task_id") or tr.get("id") or idx)
                details = _clean_str(tr.get("details"))
                tcalls = tr.get("tool_calls") or []
                if not isinstance(tcalls, list):
                    tcalls = [tcalls] if tcalls else []
                out.append({
                    "suite": "golden_set",
                    "idx": tid,
                    "sample_key": tid,
                    "category": _clean_str(tr.get("category")),
                    "score_detail": details,
                    "passed": passed,
                    "prompt": _clean_str(tr.get("title") or tid),
                    "response": _clean_str(tr.get("response_text")),
                    "reasoning": _clean_str(tr.get("reasoning_content") or tr.get("reasoning")),
                    "gold": _clean_str(tr.get("match_type")),
                    "tool_calls": tcalls,
                    "decode_tok_s": None,
                    "completion_tokens": None,
                    "finish_reason": _clean_str(tr.get("finish_reason")),
                    "status": st,
                    "error": details if passed is False else "",
                    "raw": tr,
                })
    return out


def serialize_sample(
    sample: dict[str, Any],
    *,
    truncate: int | None = None,
    include_raw: bool = False,
) -> dict[str, Any]:
    """Return an agent-safe, optionally truncated dict for a single gbench sample trace."""
    clipped = False

    def _clip(val: Any) -> str:
        nonlocal clipped
        s = "" if val is None else str(val)
        if truncate is not None and truncate > 0 and len(s) > truncate:
            clipped = True
            return s[:truncate] + f"… [truncated {len(s) - truncate} chars]"
        return s

    rec: dict[str, Any] = {
        "suite": sample.get("suite", ""),
        "idx": sample.get("idx"),
        "sample_key": sample.get("sample_key", ""),
        "category": sample.get("category", ""),
        "passed": sample.get("passed"),
        "status": sample.get("status", ""),
        "score_detail": sample.get("score_detail", ""),
        "prompt": _clip(sample.get("prompt", "")),
        "response": _clip(sample.get("response", "")),
        "reasoning": _clip(sample.get("reasoning", "")),
        "gold": _clip(sample.get("gold", "")),
        "tool_calls": sample.get("tool_calls") or [],
        "finish_reason": sample.get("finish_reason", ""),
        "decode_tok_s": sample.get("decode_tok_s"),
        "completion_tokens": sample.get("completion_tokens"),
        "error": _clip(sample.get("error", "")),
    }
    if clipped:
        rec["truncated"] = True
    if include_raw and "raw" in sample:
        rec["raw"] = sample["raw"]
    return rec


def filter_samples(
    run: Run,
    *,
    suite: str | None = None,
    failed_only: bool = False,
    passed_only: bool = False,
    sample_ref: str | None = None,
    limit: int | None = None,
    truncate: int | None = None,
    include_raw: bool = False,
) -> list[dict[str, Any]]:
    """Filter and serialize verbatim per-sample traces for CLI / MCP inspection."""
    ref_suite: str | None = None
    ref_idx: str | None = None
    if sample_ref:
        raw_ref = str(sample_ref).strip()
        if ":" in raw_ref:
            ref_suite, ref_idx = raw_ref.split(":", 1)
            ref_suite = ref_suite.strip().lower()
            ref_idx = ref_idx.strip()
        else:
            ref_idx = raw_ref

    effective_suite = suite or ref_suite
    all_s = samples(run, suite_name=effective_suite)
    out: list[dict[str, Any]] = []
    for s in all_s:
        if ref_idx is not None:
            idx_s = str(s.get("idx", ""))
            key_s = str(s.get("sample_key", ""))
            if idx_s != ref_idx and key_s != ref_idx:
                continue
        if failed_only and s.get("passed") is not False:
            continue
        if passed_only and s.get("passed") is not True:
            continue
        out.append(serialize_sample(s, truncate=truncate, include_raw=include_raw))
        if limit is not None and limit > 0 and len(out) >= limit:
            break
    return out


def summary_line(run: Run) -> str:
    if not run.scores:
        return run.status
    parts: list[str] = []
    for s in run.scores[:4]:
        if s.value is None:
            parts.append(f"{s.name}:{s.status or '?'}")
        elif s.unit == "%":
            parts.append(f"{s.name} {s.value:.1f}%")
        else:
            parts.append(f"{s.name} {s.value:.1f} {s.unit}")
    if len(run.scores) > 4:
        parts.append(f"+{len(run.scores) - 4}")
    return " · ".join(parts)


def compare_runs_gbench(results_dir: Path, run_ids: list[str]) -> dict[str, Any]:
    """Delegate comparability / scaffold_id / run_shape diff checks directly to gbench."""
    mgr = GcsSyncManager(results_dir)
    return mgr.compare_runs(run_ids)


def run_provenance(run: Run) -> dict[str, Any]:
    """Return canonical grounded provenance for a gbench run."""
    scaffolds = run.scaffold_ids
    return {
        "run_id": run.id,
        "gbench_version": run.gbench_version,
        "gbench_commit": run.gbench_commit,
        "scaffold_id": scaffolds[0] if len(scaffolds) == 1 else (",".join(scaffolds) if scaffolds else ""),
        "scaffold_ids": scaffolds,
        "comparable": run.comparable,
    }


def save_meta(
    run: Run,
    *,
    notes: str | None = None,
    tags: list[str] | None = None,
    archived: bool | None = None,
    valid: bool | None = None,
    invalid_reason: str | None = None,
) -> None:
    if notes is not None:
        run.meta["notes"] = notes.strip()
        run.meta["note"] = notes.strip()
    if tags is not None:
        run.meta["tags"] = [t.strip() for t in tags if t.strip()]
    if archived is not None:
        run.meta["archived"] = bool(archived)
    if valid is not None:
        run.meta["valid"] = bool(valid)
        if valid and invalid_reason is None:
            run.meta["invalid_reason"] = ""
    if invalid_reason is not None:
        run.meta["invalid_reason"] = invalid_reason.strip()
    (run.path / "gbtui.json").write_text(json.dumps(run.meta, indent=2, default=str), encoding="utf-8")


def set_note(run: Run, note: str) -> None:
    save_meta(run, notes=note)


def set_tags(run: Run, tags: list[str]) -> None:
    save_meta(run, tags=tags)


def delete_run(run: Run) -> None:
    if run.path.is_dir():
        shutil.rmtree(run.path, ignore_errors=True)
