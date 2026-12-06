"""SQLite results database (`gbench_results.db`) for verbatim `gbench` runs, scores & benchmark metrics.

Indexes verbatim `gbench` runs, scores, performance metrics, and official per-benchmark metric
definitions into a portable standard SQLite database queryable via `gbt db query`, MCP
`query_results_db`, `sqlite3`, DuckDB, or any SQLite viewer.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import gbench
from gbench.utils.redaction import redact_secrets

from . import config, metrics, results as R

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    source TEXT NOT NULL DEFAULT 'local',
    timestamp TEXT,
    started REAL,
    duration_s REAL,
    model TEXT,
    base_model TEXT,
    quant TEXT,
    quant_bits REAL,
    est_mem_gb REAL,
    tier TEXT,
    status TEXT,
    gbench_version TEXT,
    gbench_commit TEXT,
    valid INTEGER NOT NULL DEFAULT 1,
    invalid_reason TEXT,
    notes TEXT,
    tags_json TEXT
);

CREATE TABLE IF NOT EXISTS scores (
    run_id TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'local',
    model TEXT,
    base_model TEXT,
    quant TEXT,
    kind TEXT NOT NULL,
    suite TEXT NOT NULL,
    pillar TEXT,
    metric_tag TEXT,
    metric_full TEXT,
    value REAL,
    unit TEXT,
    n INTEGER,
    correct INTEGER,
    status TEXT,
    comparable INTEGER,
    scaffold_id TEXT,
    PRIMARY KEY (run_id, kind, suite),
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS benchmarks (
    suite TEXT PRIMARY KEY,
    pillar TEXT,
    metric_tag TEXT,
    metric_full TEXT,
    needs TEXT,
    source_file TEXT
);

CREATE INDEX IF NOT EXISTS idx_scores_suite ON scores(suite);
CREATE INDEX IF NOT EXISTS idx_scores_model ON scores(base_model, quant);
CREATE INDEX IF NOT EXISTS idx_runs_model ON runs(base_model, quant);

DROP VIEW IF EXISTS v_leaderboard;
CREATE VIEW v_leaderboard AS
SELECT
    s.source,
    s.base_model,
    s.quant,
    s.suite,
    s.pillar,
    s.metric_tag,
    s.value,
    s.unit,
    s.n,
    s.scaffold_id,
    r.est_mem_gb,
    r.quant_bits,
    r.timestamp AS updated_at,
    s.run_id
FROM scores s
JOIN runs r ON r.run_id = s.run_id
WHERE r.status != 'cancelled'
  AND r.valid != 0
  AND r.tier != 'preflight'
  AND s.value IS NOT NULL
  AND LOWER(COALESCE(s.status, '')) NOT IN ('error', 'infra_required')
  AND r.started = (
      SELECT MAX(r2.started)
      FROM scores s2
      JOIN runs r2 ON r2.run_id = s2.run_id
      WHERE r2.status != 'cancelled'
        AND r2.valid != 0
        AND r2.tier != 'preflight'
        AND s2.value IS NOT NULL
        AND LOWER(COALESCE(s2.status, '')) NOT IN ('error', 'infra_required')
        AND LOWER(s2.base_model) = LOWER(s.base_model)
        AND COALESCE(s2.quant, '') = COALESCE(s.quant, '')
        AND s2.suite = s.suite
        AND s2.source = s.source
  );

DROP VIEW IF EXISTS v_model_summary;
CREATE VIEW v_model_summary AS
SELECT
    source,
    base_model,
    quant,
    MAX(quant_bits) AS quant_bits,
    MAX(est_mem_gb) AS est_mem_gb,
    ROUND(AVG(CASE WHEN unit = '%' THEN value END), 2) AS mean_pct,
    COUNT(CASE WHEN unit = '%' THEN 1 END) AS n_benchmarks,
    MAX(CASE WHEN suite = 'decode tok/s' THEN value END) AS decode_tok_s,
    MAX(CASE WHEN suite = 'TTFT ms' THEN value END) AS ttft_ms,
    MAX(updated_at) AS latest_run
FROM v_leaderboard
GROUP BY source, base_model, quant
ORDER BY mean_pct DESC;
"""


def db_path(settings: config.Settings) -> Path:
    return settings.results_path / "gbench_results.db"


def _est_mem(run: R.Run) -> float | None:
    ep = run.endpoint
    if isinstance(ep, dict) and isinstance(ep.get("est_mem_gb"), (int, float)) and ep["est_mem_gb"] > 0:
        return round(float(ep["est_mem_gb"]), 2)
    return None


def _drop_legacy_schema(conn: sqlite3.Connection) -> None:
    """Drop tables from older schemas (legacy LoRA `adapter` or missing `valid` column); `sync` rebuilds them."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(runs)")}
    if cols and ("adapter" in cols or "valid" not in cols):
        conn.executescript(
            "DROP VIEW IF EXISTS v_model_summary; DROP VIEW IF EXISTS v_leaderboard; "
            "DROP TABLE IF EXISTS scores; DROP TABLE IF EXISTS runs;"
        )


def sync(
    results_dir: Path,
    out_db: Path | None = None,
    *,
    reference_db: Path | str | None = None,
) -> dict[str, Any]:
    """Rebuild/update SQLite `gbench_results.db` from local gbench runs + optional reference DB."""
    results_dir = Path(results_dir).expanduser().resolve()
    target = Path(out_db).expanduser().resolve() if out_db else (results_dir / "gbench_results.db")
    target.parent.mkdir(parents=True, exist_ok=True)

    gb_ver = str(getattr(gbench, "__version__", ""))
    all_metrics = metrics.suite_metrics()
    metric_by_name = {m.name.lower(): m for m in all_metrics}

    runs = R.load_runs(results_dir, include_archived=False)
    conn = sqlite3.connect(str(target))
    try:
        _drop_legacy_schema(conn)
        conn.executescript(_SCHEMA_SQL)
        conn.execute("DELETE FROM scores WHERE source = 'local'")
        conn.execute("DELETE FROM runs WHERE source = 'local'")

        # Populate live gbench benchmarks catalog table
        conn.execute("DELETE FROM benchmarks")
        conn.executemany(
            "INSERT OR REPLACE INTO benchmarks (suite, pillar, metric_tag, metric_full, needs, source_file) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (m.name, m.pillar, m.metric_tag, m.metric_full, ", ".join(m.needs), m.source_file)
                for m in all_metrics
            ],
        )

        n_scores = 0
        for r in runs:
            conn.execute(
                "INSERT OR REPLACE INTO runs ("
                "run_id, source, timestamp, started, duration_s, model, base_model, quant, quant_bits, "
                "est_mem_gb, tier, status, gbench_version, gbench_commit, valid, invalid_reason, notes, tags_json"
                ") VALUES (?, 'local', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    r.id,
                    r.when,
                    r.started,
                    r.elapsed,
                    r.model_label,
                    r.base_model,
                    r.quant,
                    config.quant_bits(r.quant),
                    _est_mem(r),
                    r.tier,
                    r.status,
                    gb_ver,
                    r.gbench_commit,
                    1 if r.valid else 0,
                    r.invalid_reason,
                    r.notes,
                    json.dumps(r.tags, ensure_ascii=False),
                ),
            )
            for s in r.scores:
                bm = metric_by_name.get(s.name.lower())
                conn.execute(
                    "INSERT OR REPLACE INTO scores ("
                    "run_id, source, model, base_model, quant, kind, suite, pillar, "
                    "metric_tag, metric_full, value, unit, n, correct, status, comparable, scaffold_id"
                    ") VALUES (?, 'local', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        r.id,
                        r.model_label,
                        r.base_model,
                        r.quant,
                        s.kind,
                        s.name,
                        s.pillar,
                        bm.metric_tag if bm else s.unit,
                        bm.metric_full if bm else "",
                        s.value,
                        s.unit,
                        s.n,
                        s.correct,
                        s.status,
                        (1 if s.comparable is True else (0 if s.comparable is False else None)),
                        s.scaffold_id,
                    ),
                )
                n_scores += 1

        ref_imported = 0
        if reference_db and str(reference_db).strip():
            ref_p = Path(str(reference_db)).expanduser().resolve()
            if ref_p.is_file() and ref_p != target:
                conn.execute("DELETE FROM scores WHERE source = 'reference'")
                conn.execute("DELETE FROM runs WHERE source = 'reference'")
                ref_conn = sqlite3.connect(f"file:{ref_p}?mode=ro", uri=True)
                try:
                    ref_conn.row_factory = sqlite3.Row
                    for row in ref_conn.execute("SELECT * FROM runs"):
                        d = dict(row)
                        rid = f"ref:{d['run_id']}" if not str(d["run_id"]).startswith("ref:") else str(d["run_id"])
                        conn.execute(
                            "INSERT OR REPLACE INTO runs ("
                            "run_id, source, timestamp, started, duration_s, model, base_model, quant, quant_bits, "
                            "est_mem_gb, tier, status, gbench_version, gbench_commit, notes, tags_json"
                            ") VALUES (?, 'reference', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                rid, d.get("timestamp"), d.get("started"), d.get("duration_s"),
                                d.get("model"), d.get("base_model"), d.get("quant"), d.get("quant_bits"),
                                d.get("est_mem_gb"),
                                d.get("tier"), d.get("status"), d.get("gbench_version"),
                                d.get("gbench_commit"), d.get("notes"), d.get("tags_json"),
                            ),
                        )
                        ref_imported += 1
                    for row in ref_conn.execute("SELECT * FROM scores"):
                        d = dict(row)
                        rid = f"ref:{d['run_id']}" if not str(d["run_id"]).startswith("ref:") else str(d["run_id"])
                        conn.execute(
                            "INSERT OR REPLACE INTO scores ("
                            "run_id, source, model, base_model, quant, kind, suite, pillar, "
                            "metric_tag, metric_full, value, unit, n, correct, status, comparable, scaffold_id"
                            ") VALUES (?, 'reference', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                rid, d.get("model"), d.get("base_model"), d.get("quant"),
                                d.get("kind"), d.get("suite"),
                                d.get("pillar"), d.get("metric_tag"), d.get("metric_full"),
                                d.get("value"), d.get("unit"), d.get("n"), d.get("correct"),
                                d.get("status"), d.get("comparable"), d.get("scaffold_id"),
                            ),
                        )
                finally:
                    ref_conn.close()

        conn.commit()
    finally:
        conn.close()

    return {
        "db_path": str(target),
        "local_runs": len(runs),
        "scores": n_scores,
        "benchmarks": len(all_metrics),
        "reference_runs": ref_imported,
    }


def query(db_file: Path | str, sql: str, params: tuple[Any, ...] = ()) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Execute a read-only SQL query against `db_file`."""
    p = Path(db_file).expanduser().resolve()
    conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        cur = conn.execute(sql, params)
        cols = [d[0] for d in (cur.description or ())]
        rows = cur.fetchall()
        return cols, rows
    finally:
        conn.close()


def export_submission(runs: list[R.Run], out_dir: Path) -> dict[str, Any]:
    """Export redacted gbench metadata/summary JSONs for community DB PRs or Hugging Face Datasets."""
    out_dir = Path(out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    exported = 0
    for r in runs:
        sub = out_dir / r.id
        sub.mkdir(parents=True, exist_ok=True)
        for fname in ("metadata.json", "summary.json"):
            src = r.root / fname
            if src.is_file():
                try:
                    data = json.loads(src.read_text(encoding="utf-8"))
                    (sub / fname).write_text(
                        json.dumps(redact_secrets(data), indent=2, ensure_ascii=False),
                        encoding="utf-8",
                    )
                except (OSError, ValueError):
                    pass
        # Include redacted eval_*.json WITHOUT sample_traces to keep submissions lightweight & safe
        for fp in sorted(r.root.glob("eval_*.json")):
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.pop("sample_traces", None)
                    (sub / fp.name).write_text(
                        json.dumps(redact_secrets(data), indent=2, ensure_ascii=False),
                        encoding="utf-8",
                    )
            except (OSError, ValueError):
                pass
        exported += 1
    return {"out_dir": str(out_dir), "runs": exported}
