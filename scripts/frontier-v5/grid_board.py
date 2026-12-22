#!/usr/bin/env python3
"""Aggregate Frontier v5 grid run records into the board (JSON and CSV for the site).

usage: scripts/frontier-v5/grid_board.py --grid GRID.json --out DIR <runs-dir> [...]

Reads every ``run.json`` (schema ``vulcanbench-frontier-v5-run/2``, written by
``import_harbor.py``) under the given directories, with the ``items.json``
beside it, places each record in the grid with the grid file
(``grid_plan.py``: each environment's language and size tier), and writes in
``--out``:

  grid-board.json   {"suite", "grid", "generated_at", "environments", "rows": [...],
                     "cells": [...], "pending": [...], "notes": [...]}
  grid-board.csv    one row per model row
  grid-cells.csv    one row per model row, whole run and environment

A model row is (reference, model, agent, effort, budget), PLAN-v6 section 5;
the budget (``budget_sec`` in the run record) keeps calibration runs at
different budgets in separate rows. Within a row, records are grouped by
their run index (``run``, set by ``import_harbor.py`` from ``--run`` or the
job name; a record without one is refused, never guessed). A record from a
retry job (``retry`` above 0) replaces every record of the same row, run and
batch with a lower retry number (a batch is rerun whole); without a batch
number the replacement is per environment.

**A whole run** is a run index in which every grid environment has a scored
record. An environment voided as infrastructure (or unscored for a verifier
problem) leaves its run not whole until its batch is rerun: the void is
never scored 0, and the run is not reported. Only whole runs count toward a
row (R27): partial runs are listed in ``pending`` (environments scored, no
scores) and in the row's ``partial_runs``; a row with no whole run appears
only in ``pending``. More than one scored record on one environment within
one row and run index is refused (the operator removes the superseded one).

Per row, over its whole runs (``n_runs``):

- **headline, environments fully solved** (R29): an environment is solved in
  a run when every one of its units is done after the guard charge, so a
  guard charge or a tamper flag means not solved. ``solved_rate`` is the
  mean over the runs of environments solved over all grid environments
  (``envs_total``), with ``envs_solved_mean``, ``solved_per_run`` (each
  run's count, also ``envs_solved`` in ``runs``) and ``solved_rate_se``,
  ±1 stderr of the mean: the sample standard deviation of the per-run
  solved shares over sqrt(n_runs); null at one run.
  ``envs_solved_all_runs`` counts environments solved in every whole run
  (the strict reliability) and ``solved_envs`` maps each environment solved
  at least once to the number of whole runs that solved it.
  ``provisional`` is true below three runs (R27).
- **units done** (the secondary measure): ``rate``, the mean over the runs
  of units done over all units (``units_total``, read from the data, 257
  for release 2.0.x), with ``units_done_mean``, ``run_scores`` (each run's
  own score) and ``rate_se``, ±1 stderr computed the same way. The run
  records do not say which units are floor items and which belong to an
  anchor, so floor and anchor totals are not shown.
- **reliability**: ``reliable_done``, units done in every one of the row's
  runs (from each run's ``items.json``), and ``reliability`` over the total.
- **per size tier**, **per language** and **per kind**: the mean units done
  per run (``done``), the total, the mean rate and each run's count
  (``per_run``); tiers and languages also give the mean environments
  solved per run (``solved``), the environments in the tier or language
  (``solved_total``) and each run's solved count (``solved_per_run``).
- **cells**: the six-by-two heatmap as counts, ``{"language": {"tier":
  {"done", "total", "per_run"}}}`` where ``done`` is the mean count over the
  runs and ``per_run`` lists each run's count; never ranked.
- **checks**: held-out checks passed over checks graded, per run (in
  ``runs``) and as the mean (``checks_passed_mean``, ``checks_rate``); null
  when a record predates the ``checks_passed`` field.
- **tokens and cost**: input, cached input and output tokens summed over the
  whole runs and given per run in ``runs``; the API-equivalent cost at list
  price, total, per run in ``runs`` and as the mean per whole run
  (``cost_per_run_usd``, over runs with every session priced).
- **coverage**: ``partial`` when a run index of the row is not whole
  (``partial_runs``); ``excluded`` counts unscored records in the row's
  runs (infrastructure, or a verifier problem), never as zeros;
  ``replaced`` counts records a retry job superseded; ``budget_reached``
  counts sessions stopped at the budget and ``tamper_flagged`` environments
  zeroed by the tamper scan, over the whole runs; ``flags`` counts each flag
  (``safety-refusal``).

No speed column (R13). Rows sort by the solved share, descending, then by the
units rate, descending. Item ids are read
from ``items.json`` only to count units done in every run; they are never
written to the board.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = "vulcanbench-frontier-v5-run/2"
LANGUAGES = ("c", "cpp", "java", "javascript", "python", "rust")
TIERS = ("smaller", "larger")
KINDS = ("defect", "feature", "perf", "diagnosis")

PROVISIONAL_BELOW = 3

ROW_FIELDS = [
    "ref",
    "model",
    "agent",
    "agent_version",
    "effort",
    "budget_min",
    "n_runs",
    "provisional",
    "envs_total",
    "envs_solved_mean",
    "solved_rate",
    "solved_rate_se",
    "solved_per_run",
    "envs_solved_all_runs",
    "solved_envs",
    "rate",
    "rate_se",
    "units_done_mean",
    "units_total",
    "run_scores",
    "reliable_done",
    "reliability",
    "checks_passed_mean",
    "checks_total",
    "checks_rate",
    "n_envs",
    "tiers",
    "languages",
    "kinds",
    "cells",
    "runs",
    "tokens_input",
    "tokens_cached_input",
    "tokens_output",
    "cost_total_usd",
    "cost_per_run_usd",
    "n_cost",
    "partial",
    "partial_runs",
    "excluded",
    "replaced",
    "budget_reached",
    "tamper_flagged",
    "flags",
]
CELL_FIELDS = [
    "ref",
    "model",
    "agent",
    "effort",
    "budget_min",
    "run",
    "task",
    "language",
    "tier",
    "items_done",
    "items_total",
    "kinds",
    "checks_passed",
    "checks_total",
    "budget_reached",
    "tamper_clean",
    "guards_failed",
    "agent_minutes",
    "tokens_input",
    "tokens_output",
    "cost_usd",
    "flags",
    "retry",
    "task_checksum",
]
PENDING_FIELDS = ["ref", "model", "agent", "effort", "budget_min", "run", "scored", "total"]

Row = tuple[str, str, str, str, float | None]


class BoardError(ValueError):
    pass


def load_runs(paths: Iterable[Path]) -> list[dict[str, Any]]:
    """Every grid run record under ``paths``, each with ``_done_items`` from its items.json.

    ``_done_items`` (the ids of the units done, empty when the tamper scan
    flagged the tree) stays in memory for the reliability count; it is never
    written out. A record without an items.json beside it gets none.
    """
    runs = []
    for root in paths:
        files = [root] if root.is_file() else sorted(root.rglob("run.json"))
        for p in files:
            d = json.loads(p.read_text())
            if d.get("schema") != SCHEMA:
                continue
            items_path = p.parent / "items.json"
            if items_path.is_file():
                doc = json.loads(items_path.read_text())
                items = doc.get("items") or {}
                d["_done_items"] = (
                    sorted(i for i, it in items.items() if it.get("done"))
                    if doc.get("tamper_clean")
                    else []
                )
            runs.append(d)
    return runs


def load_grid(path: Path) -> dict[str, dict[str, str]]:
    """{environment: {"language", "tier"}} from a grid file (validated by grid_plan.py)."""
    grid = json.loads(path.read_text())
    envs = grid.get("environments") if isinstance(grid, dict) else None
    if not isinstance(envs, dict) or not envs:
        raise BoardError(f"{path}: no environments")
    out = {}
    for name, cell in envs.items():
        if cell.get("language") not in LANGUAGES or cell.get("tier") not in TIERS:
            raise BoardError(f"{path}: {name}: bad language or tier")
        out[name] = {"language": cell["language"], "tier": cell["tier"]}
    return out


def mean_se(values: list[float]) -> tuple[float | None, float | None]:
    """(mean, sample stdev / sqrt(n)); the stderr is None below two values."""
    if not values:
        return None, None
    m = sum(values) / len(values)
    if len(values) < 2:
        return m, None
    var = sum((v - m) ** 2 for v in values) / (len(values) - 1)
    return m, math.sqrt(var / len(values))


def _r(v: float | None, nd: int = 4) -> float | None:
    return None if v is None else round(v, nd)


def per_run_counts(counts: list[list[int]], *, envs: bool = False) -> dict[str, Any]:
    """The mean of per-run [done, total, ...] counts: {"done", "total", "rate", "per_run"}.

    With ``envs``, the third and fourth counts (environments solved, and
    environments) add {"solved", "solved_total", "solved_per_run"}.
    """
    total = counts[0][1]
    rate, _ = mean_se([c[0] / c[1] for c in counts]) if total else (None, None)
    out: dict[str, Any] = {
        "done": _r(sum(c[0] for c in counts) / len(counts), 2),
        "total": total,
        "rate": _r(rate),
        "per_run": [c[0] for c in counts],
    }
    if envs:
        out.update(
            solved=_r(sum(c[2] for c in counts) / len(counts), 2),
            solved_total=counts[0][3],
            solved_per_run=[c[2] for c in counts],
        )
    return out


def _sum(values: Iterable[Any]) -> int | None:
    vals = [int(v) for v in values if v is not None]
    return sum(vals) if vals else None


def _cost(r: dict[str, Any]) -> float | None:
    v = (r.get("cost") or {}).get("api_equivalent_usd")
    return None if v is None else float(v)


def _label(row: Row) -> str:
    _, model, _, effort, budget = row
    budget_min = None if budget is None else round(float(budget) / 60, 2)
    return f"{model} {effort} budget {budget_min} min"


def select_retries(group: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """The records left after retry jobs replace earlier attempts, and how many were replaced.

    The replacement unit is (run, batch), or (run, environment) when the
    record has no batch number: only the records with the highest ``retry``
    in each unit are kept.
    """

    def unit(r: dict[str, Any]) -> tuple[Any, ...]:
        b = r.get("batch")
        return (r["run"], "batch", b) if b is not None else (r["run"], "task", r.get("task"))

    latest: dict[tuple[Any, ...], int] = {}
    for r in group:
        latest[unit(r)] = max(latest.get(unit(r), 0), int(r.get("retry") or 0))
    kept = [r for r in group if int(r.get("retry") or 0) == latest[unit(r)]]
    return kept, len(group) - len(kept)


def _whole_runs(
    row_key: Row, group: list[dict[str, Any]], grid: dict[str, dict[str, str]]
) -> tuple[dict[int, dict[str, dict[str, Any]]], list[int], list[dict[str, Any]], int, int]:
    """(whole runs {run: {env: record}}, partial run indexes, pending entries, excluded, replaced).

    Refuses two scored records on one environment within one run index.
    """
    ref, model, agent, effort, budget = row_key
    kept, replaced = select_retries(group)
    by_run: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in kept:
        by_run[int(r["run"])].append(r)
    whole: dict[int, dict[str, dict[str, Any]]] = {}
    partial_runs, pending = [], []
    for run in sorted(by_run):
        by_env: dict[str, dict[str, Any]] = {}
        for r in (x for x in by_run[run] if x.get("scored")):
            if r["task"] in by_env:
                raise BoardError(
                    f"{_label(row_key)} run {run}: two scored runs on {r['task']} "
                    f"({by_env[r['task']]['trial']}, {r['trial']}); keep one"
                )
            by_env[r["task"]] = r
        if all(env in by_env for env in grid):
            whole[run] = by_env
            continue
        partial_runs.append(run)
        pending.append(
            {
                "ref": ref,
                "model": model,
                "agent": agent,
                "effort": effort,
                "budget_min": None if budget is None else round(float(budget) / 60, 2),
                "run": run,
                "scored": len(by_env),
                "total": len(grid),
            }
        )
    for env in grid:
        totals = {int(by_env[env]["items_total"]) for by_env in whole.values()}
        if len(totals) > 1:
            raise BoardError(
                f"{_label(row_key)}: {env} has different unit totals across runs "
                f"({sorted(totals)}); the runs graded different environment versions"
            )
    excluded = sum(1 for r in kept if not r.get("scored"))
    return whole, partial_runs, pending, excluded, replaced


def solved(r: dict[str, Any]) -> bool:
    """Whether a scored record solves its environment: every unit done after the guard charge.

    ``items_done`` is the count after the guard charge (the verifier clears
    ``done``) and is 0 when the tamper scan flags the tree; a tamper flag
    means not solved whatever the count says.
    """
    total = int(r.get("items_total") or 0)
    return (
        bool(r.get("scored"))
        and r.get("tamper_clean") is not False
        and total > 0
        and int(r.get("items_done") or 0) == total
    )


def _run_summary(run: int, by_env: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """One whole run's own numbers (the row's ``runs`` entries)."""
    recs = list(by_env.values())
    done = sum(int(r["items_done"]) for r in recs)
    total = sum(int(r["items_total"]) for r in recs)
    checks_ok = all(r.get("checks_passed") is not None for r in recs)
    cp = sum(int(r["checks_passed"]) for r in recs) if checks_ok else None
    ct = sum(int(r["checks_total"]) for r in recs) if checks_ok else None
    costs = [_cost(r) for r in recs]
    return {
        "run": run,
        "envs_solved": sum(1 for r in recs if solved(r)),
        "units_done": done,
        "units_total": total,
        "rate": _r(done / total) if total else None,
        "checks_passed": cp,
        "checks_total": ct,
        "checks_rate": _r(cp / ct) if cp is not None and ct else None,
        "tokens_input": _sum((r.get("tokens") or {}).get("input") for r in recs),
        "tokens_cached_input": _sum((r.get("tokens") or {}).get("cached_input") for r in recs),
        "tokens_output": _sum((r.get("tokens") or {}).get("output") for r in recs),
        "cost_usd": (
            round(sum(c for c in costs if c is not None), 4)
            if all(c is not None for c in costs)
            else None
        ),
        "budget_reached": sum(1 for r in recs if r.get("budget_reached")),
        "tamper_flagged": sum(1 for r in recs if r.get("tamper_clean") is False),
        "retried_batches": sorted(
            {int(r["batch"]) for r in recs if r.get("retry") and r.get("batch")}
        ),
    }


def _breakdown(
    whole: dict[int, dict[str, dict[str, Any]]], grid: dict[str, dict[str, str]]
) -> dict[str, dict[Any, list[list[int]]]]:
    """Per-run [done, total, solved, environments] counts per tier, language, kind and cell.

    The solved and environment counts are 0 for kinds (an environment has
    units of several kinds).
    """
    out: dict[str, dict[Any, list[list[int]]]] = {
        "tier": {},
        "language": {},
        "kind": {},
        "cell": {},
    }
    for by_env in whole.values():
        per: dict[str, dict[Any, list[int]]] = {k: {} for k in out}
        for env, r in by_env.items():
            g = grid[env]
            d, t = int(r["items_done"]), int(r["items_total"])
            s = int(solved(r))
            slots = [
                ("tier", g["tier"], d, t, s, 1),
                ("language", g["language"], d, t, s, 1),
                ("cell", (g["language"], g["tier"]), d, t, s, 1),
            ]
            slots += [
                ("kind", k, int(kd), int(kt), 0, 0)
                for k, (kd, kt) in (r.get("items_by_kind") or {}).items()
            ]
            for axis, slot, sd, st, ss, se in slots:
                c = per[axis].setdefault(slot, [0, 0, 0, 0])
                c[0] += sd
                c[1] += st
                c[2] += ss
                c[3] += se
        for axis, counts in per.items():
            for slot, c in counts.items():
                out[axis].setdefault(slot, []).append(c)
    return out


def _reliable_done(
    row_key: Row, whole: dict[int, dict[str, dict[str, Any]]], grid: dict[str, dict[str, str]]
) -> int | None:
    """Units done in every whole run; None when a record has no items.json ids."""
    total = 0
    for env in grid:
        common: set[str] | None = None
        for run, by_env in whole.items():
            r = by_env[env]
            items = r.get("_done_items")
            if items is None:
                return None
            if len(items) != int(r["items_done"]):
                raise BoardError(
                    f"{_label(row_key)} run {run}: {env} items.json gives {len(items)} done, "
                    f"run.json {r['items_done']}"
                )
            common = set(items) if common is None else common & set(items)
        total += len(common or ())
    return total


def _cell(
    row_key: Row, run: int, env: str, r: dict[str, Any], grid: dict[str, dict[str, str]]
) -> dict[str, Any]:
    ref, model, agent, effort, budget = row_key
    return {
        "ref": ref,
        "model": model,
        "agent": agent,
        "effort": effort,
        "budget_min": None if budget is None else round(float(budget) / 60, 2),
        "run": run,
        "task": env,
        "language": grid[env]["language"],
        "tier": grid[env]["tier"],
        "items_done": r["items_done"],
        "items_total": r["items_total"],
        "kinds": r.get("items_by_kind") or {},
        "checks_passed": r.get("checks_passed"),
        "checks_total": r.get("checks_total"),
        "budget_reached": r.get("budget_reached"),
        "tamper_clean": r.get("tamper_clean"),
        "guards_failed": r.get("guards_failed"),
        "agent_minutes": r.get("agent_minutes"),
        "tokens_input": (r.get("tokens") or {}).get("input"),
        "tokens_output": (r.get("tokens") or {}).get("output"),
        "cost_usd": (r.get("cost") or {}).get("api_equivalent_usd"),
        "flags": r.get("flags") or [],
        "retry": int(r.get("retry") or 0),
        "task_checksum": r.get("task_checksum"),
    }


def _row(
    row_key: Row,
    group: list[dict[str, Any]],
    whole: dict[int, dict[str, dict[str, Any]]],
    grid: dict[str, dict[str, str]],
) -> dict[str, Any]:
    ref, model, agent, effort, budget = row_key
    run_rows = [_run_summary(run, by_env) for run, by_env in sorted(whole.items())]
    n = len(run_rows)
    units_total = run_rows[0]["units_total"]
    rate, se = mean_se([x["units_done"] / units_total for x in run_rows] if units_total else [])
    envs_total = len(grid)
    solved_per_run = [x["envs_solved"] for x in run_rows]
    solved_rate, solved_se = mean_se([s / envs_total for s in solved_per_run])
    solved_envs = {
        env: c for env in grid if (c := sum(1 for by_env in whole.values() if solved(by_env[env])))
    }
    reliable = _reliable_done(row_key, whole, grid)
    checks_all = all(x["checks_passed"] is not None for x in run_rows)
    priced = [x["cost_usd"] for x in run_rows if x["cost_usd"] is not None]
    recs = [r for by_env in whole.values() for r in by_env.values()]
    all_costs = [c for r in recs if (c := _cost(r)) is not None]
    parts = _breakdown(whole, grid)
    cells = parts["cell"]
    versions = sorted({str(r.get("agent_version")) for r in group if r.get("agent_version")})
    return {
        "ref": ref,
        "model": model,
        "agent": agent,
        "agent_version": ",".join(versions),
        "effort": effort,
        "budget_min": None if budget is None else round(float(budget) / 60, 2),
        "n_runs": n,
        "provisional": n < PROVISIONAL_BELOW,
        "envs_total": envs_total,
        "envs_solved_mean": _r(sum(solved_per_run) / n, 2),
        "solved_rate": _r(solved_rate),
        "solved_rate_se": _r(solved_se),
        "solved_per_run": solved_per_run,
        "envs_solved_all_runs": sum(1 for c in solved_envs.values() if c == n),
        "solved_envs": solved_envs,
        "rate": _r(rate),
        "rate_se": _r(se),
        "units_done_mean": _r(sum(x["units_done"] for x in run_rows) / n, 2),
        "units_total": units_total,
        "run_scores": [x["rate"] for x in run_rows],
        "reliable_done": reliable,
        "reliability": _r(reliable / units_total) if reliable is not None and units_total else None,
        "checks_passed_mean": (
            _r(sum(x["checks_passed"] for x in run_rows) / n, 2) if checks_all else None
        ),
        "checks_total": run_rows[0]["checks_total"] if checks_all else None,
        "checks_rate": _r(mean_se([x["checks_rate"] for x in run_rows])[0]) if checks_all else None,
        "n_envs": len(grid),
        "tiers": {
            t: per_run_counts(parts["tier"][t], envs=True) for t in TIERS if t in parts["tier"]
        },
        "languages": {
            lang: per_run_counts(parts["language"][lang], envs=True)
            for lang in LANGUAGES
            if lang in parts["language"]
        },
        "kinds": {k: per_run_counts(c) for k, c in sorted(parts["kind"].items())},
        "cells": {
            lang: {t: per_run_counts(cells[(lang, t)]) for t in TIERS if (lang, t) in cells}
            for lang in LANGUAGES
            if any((lang, t) in cells for t in TIERS)
        },
        "runs": run_rows,
        "tokens_input": _sum(x["tokens_input"] for x in run_rows),
        "tokens_cached_input": _sum(x["tokens_cached_input"] for x in run_rows),
        "tokens_output": _sum(x["tokens_output"] for x in run_rows),
        "cost_total_usd": round(sum(all_costs), 4) if all_costs else None,
        "cost_per_run_usd": round(sum(priced) / len(priced), 4) if priced else None,
        "n_cost": len(all_costs),
        "budget_reached": sum(1 for r in recs if r.get("budget_reached")),
        "tamper_flagged": sum(1 for r in recs if r.get("tamper_clean") is False),
        "flags": dict(sorted(Counter(f for r in recs for f in r.get("flags") or []).items())),
    }


def aggregate(
    runs: list[dict[str, Any]], grid: dict[str, dict[str, str]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """(rows, cells, pending) from the run records; see the module docstring."""
    groups: dict[Row, list[dict[str, Any]]] = defaultdict(list)
    for r in runs:
        if r.get("task") not in grid:
            continue
        if r.get("run") is None:
            raise BoardError(
                f"{r.get('job')}/{r.get('trial')}: no run index; re-import the job with "
                "import_harbor.py --run N"
            )
        groups[(r["ref"], r["model"], r["agent"], r["effort"], r.get("budget_sec"))].append(r)
    rows: list[dict[str, Any]] = []
    cells: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    for row_key, group in groups.items():
        whole, partial_runs, waiting, excluded, replaced = _whole_runs(row_key, group, grid)
        pending += waiting
        if not whole:
            continue
        row = _row(row_key, group, whole, grid)
        row.update(
            partial=bool(partial_runs),
            partial_runs=partial_runs,
            excluded=excluded,
            replaced=replaced,
        )
        rows.append(row)
        for run, by_env in sorted(whole.items()):
            cells += [_cell(row_key, run, env, by_env[env], grid) for env in grid]

    def key(row: dict[str, Any]) -> tuple[float, float, str, str, float]:
        return (
            -(row["solved_rate"] or 0.0),
            -(row["rate"] or 0.0),
            row["model"],
            row["effort"],
            row["budget_min"] or 0.0,
        )

    def ident(x: dict[str, Any]) -> tuple[Any, ...]:
        return (x["ref"], x["model"], x["agent"], x["effort"], x["budget_min"])

    rows.sort(key=key)
    order = {ident(r): i for i, r in enumerate(rows)}
    envs = list(grid)
    cells.sort(key=lambda c: (order[ident(c)], c["run"], envs.index(str(c["task"]))))
    pending.sort(key=lambda p: (p["model"], p["effort"], p["budget_min"] or 0.0, p["run"]))
    return rows, cells, pending


def _csv_value(v: Any) -> Any:
    if isinstance(v, (dict, list)):
        return json.dumps(v, sort_keys=True)
    if v is None:
        return ""
    return v


def write_csv(path: Path, fields: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: _csv_value(r.get(k)) for k in fields})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("runs", nargs="+", type=Path, help="directories written by import_harbor.py")
    ap.add_argument("--grid", type=Path, required=True, help="the grid file the runs used")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    try:
        grid = load_grid(args.grid)
        runs = load_runs(args.runs)
        if not runs:
            raise BoardError("no grid run.json found")
        rows, cells, pending = aggregate(runs, grid)
    except BoardError as exc:
        print(f"grid_board: {exc}", file=sys.stderr)
        return 1
    notes = [
        "a run is one pass over every grid environment; only whole runs (every environment"
        " scored) count, and partial runs are never reported (pending lists them, unscored)",
        "headline (R29): environments fully solved; an environment is solved in a run when"
        " every one of its units is done after the guard charge (a guard charge or a tamper"
        " flag means not solved); solved_rate = mean over the row's whole runs of environments"
        " solved / grid environments; stderr = sample standard deviation of the per-run solved"
        " shares / sqrt(n_runs), null at one run; rows sort by it, then by units rate",
        "units done are the secondary measure: rate = mean over the row's whole runs of units"
        " done / units, with its stderr computed the same way",
        f"provisional = fewer than {PROVISIONAL_BELOW} whole runs (R27)",
        "envs_solved_all_runs = environments solved in every one of the row's runs;"
        " reliability = units done in every one of the row's runs / units",
        "tiers, languages, kinds and cells: mean units done per run, with each run's count;"
        " tiers and languages also give environments solved per run; cells are counts, not"
        " ranks",
        "floor and anchor totals are not shown: the run records do not mark them",
        "an environment the tamper scan flags scores 0 units and 0 checks",
        "a retry job replaces the earlier attempt of its batch and run",
        "cost = API-equivalent at list price; no speed column (R13)",
    ]
    mixed = sorted(
        {
            c["task"]
            for c in cells
            if c["task_checksum"]
            and any(
                o["task"] == c["task"]
                and o["task_checksum"]
                and o["task_checksum"] != c["task_checksum"]
                for o in cells
            )
        }
    )
    if mixed:
        notes.append("environment versions differ across rows or runs: " + ", ".join(mixed))
    board = {
        "suite": "frontier-v5",
        "grid": str(args.grid),
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "environments": grid,
        "rows": rows,
        "cells": cells,
        "pending": pending,
        "notes": notes,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "grid-board.json").write_text(json.dumps(board, indent=1) + "\n")
    write_csv(args.out / "grid-board.csv", ROW_FIELDS, rows)
    write_csv(args.out / "grid-cells.csv", CELL_FIELDS, cells)
    for r in rows:
        se = "" if r["rate_se"] is None else f" ±{r['rate_se']}"
        sse = "" if r["solved_rate_se"] is None else f" ±{r['solved_rate_se']}"
        print(
            f"{r['model']} {r['effort']} {r['budget_min']} min: "
            f"{r['envs_solved_mean']}/{r['envs_total']} environments solved = "
            f"{r['solved_rate']}{sse} (runs {r['solved_per_run']}, all runs "
            f"{r['envs_solved_all_runs']}); "
            f"{r['units_done_mean']}/{r['units_total']} units = {r['rate']}{se} "
            f"(n={r['n_runs']} runs{', provisional' if r['provisional'] else ''}; "
            f"runs {r['run_scores']}), reliability {r['reliable_done']}/{r['units_total']}, "
            f"budget reached {r['budget_reached']}, ${r['cost_total_usd']}"
            + (f", partial runs {r['partial_runs']} left out" if r["partial"] else "")
        )
    for p in pending:
        print(
            f"grid_board: not whole, not reported: {p['model']} {p['effort']} "
            f"{p['budget_min']} min run {p['run']}: {p['scored']}/{p['total']} environments scored",
            file=sys.stderr,
        )
    if mixed:
        print("grid_board: " + notes[-1], file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
