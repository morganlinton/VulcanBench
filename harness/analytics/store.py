"""Runs, spans, signals and findings as SQLite tables, for questions SQL answers better.

SELECT run_id, count(*) AS tries FROM spans
WHERE status = 'error' GROUP BY run_id, tool, text HAVING tries >= 3
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from harness.analytics.analyze import Finding
from harness.analytics.load import Run
from harness.analytics.signals import Signals

SCHEMA = """
CREATE TABLE runs (
  run_id TEXT, task_id TEXT, model TEXT, effort TEXT, harness TEXT, harness_version TEXT,
  suite TEXT, solved INTEGER, score REAL, duration_s REAL, time_limit_s REAL, timed_out INTEGER,
  stop_reason TEXT, cost_usd REAL, tokens INTEGER, started_at TEXT, error TEXT,
  tool_calls INTEGER, tool_errors INTEGER, path TEXT PRIMARY KEY
);
CREATE TABLE spans (
  run_id TEXT, path TEXT, step INTEGER, kind TEXT, tool TEXT, tool_kind TEXT, status TEXT,
  exit_code INTEGER, duration_ms INTEGER, at TEXT, text TEXT, output TEXT
);
CREATE TABLE flags (run_id TEXT, path TEXT, flag TEXT);
CREATE TABLE findings (
  id TEXT, recipe TEXT, run_id TEXT, task_id TEXT, col TEXT, solved INTEGER, label TEXT,
  summary TEXT, confidence TEXT, supported INTEGER, evidence TEXT, path TEXT
);
CREATE INDEX spans_run ON spans (path, step);
"""


class StoreError(ValueError):
    """A query or database that cannot be used."""


def build(
    db: Path, runs: list[Run], signals: dict[int, Signals], findings: list[Finding] | None = None
) -> None:
    """Write a fresh database. Refuses to replace a file that is not one of ours."""
    if db.exists():
        if not _is_ours(db):
            raise StoreError(f"{db} exists and is not a trace database, so it was left alone")
        db.unlink()
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    try:
        con.executescript(SCHEMA)
        for i, run in enumerate(runs):
            path, sig = str(run.path), signals[i]
            row = (
                run.run_id, run.task_id, run.model, run.effort, run.harness, run.harness_version,
                run.suite, run.solved, run.score, run.duration_s, run.time_limit_s, run.timed_out,
                run.stop_reason, run.cost_usd, run.tokens, run.started_at, run.error,
                sig.tool_calls, sig.tool_errors, path,
            )  # fmt: skip
            con.execute(f"INSERT INTO runs VALUES ({','.join('?' * len(row))})", row)
            con.executemany(
                "INSERT INTO spans VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (run.run_id, path, s.index, s.kind, s.tool, s.tool_kind, s.status, s.exit_code,
                     s.duration_ms, s.at, s.text, s.output)
                    for s in run.spans
                ],
            )  # fmt: skip
            con.executemany(
                "INSERT INTO flags VALUES (?,?,?)", [(run.run_id, path, f) for f in sig.flags]
            )
        con.executemany(
            "INSERT INTO findings VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (f.id, f.recipe, f.run_id, f.task_id, f.column, f.solved, f.label, f.summary,
                 f.confidence, f.supported, json.dumps(f.evidence), f.path)
                for f in findings or []
            ],
        )  # fmt: skip
        con.commit()
    finally:
        con.close()


def _connect(db: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)


def _is_ours(db: Path) -> bool:
    try:
        con = _connect(db)
        try:
            names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()
    except sqlite3.Error:
        return False
    return {"runs", "spans", "flags", "findings"} <= names


def _only_reads(action: int, *_: str | None) -> int:
    """Refuse everything but reading: a read-only file still allows VACUUM INTO and ATTACH."""
    allowed = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_RECURSIVE,
    }
    return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY


def query(db: Path, sql: str, limit: int = 200) -> tuple[list[str], list[tuple[Any, ...]], bool]:
    """Run one read-only statement. Returns column names, rows, and whether rows were cut."""
    if not db.is_file():
        raise StoreError(f"no database at {db}: make one with 'vulcanbench traces index'")
    con = _connect(db)
    con.set_authorizer(_only_reads)
    try:
        cursor = con.execute(sql)
        rows = cursor.fetchmany(limit + 1)
        return [d[0] for d in cursor.description or []], rows[:limit], len(rows) > limit
    except (sqlite3.Error, sqlite3.Warning) as exc:
        raise StoreError(str(exc)) from exc
    finally:
        con.close()
