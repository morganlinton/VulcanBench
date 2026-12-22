"""Build the judging population for the Muse Ember 1.1 effort sweep.

Reads every finished run under runs-effort-muse-ember11/<level>/ and writes the
comparison record the v3.36 runner freezes against, in the same row shape as
the GPT-6.2 Astra record. Muse Ember 1.1 ran through Muse Code 1.4.28 on the
subscription sign-in in Standard mode (docs/DECISIONS.md, 2026-12-10), solver
``muse-code:muse-ember-1.1``, five levels, from the tagged run worktree
bench/2026-12-10-muse-ember11-frontier-v4, so its task hashes match the suite
lock and no hash bridge is needed.

Unfinished runs (the 3-hour timeouts) are listed under "excluded" with the
reason; a task and level with no attempt at all is listed under "missing".
Attempts set aside in the sweep's quota-aborted/ and infra-aborted/ folders
are outside <level>/ and are never read.

Every row is checked against the sweep's run conditions before it is kept:
the solver id, the requested effort, the Muse Code version and a task hash
equal to the suite lock. Any mismatch stops the build.

When this runs from a worktree, link the sweep folder in first:
``ln -s ~/dev/VulcanBench/runs-effort-muse-ember11 runs-effort-muse-ember11``.

    python scripts/cii-v4-board/build_ember_population.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from harness import retrospective_judging as base  # noqa: E402
from harness.solver_receipts import solver_receipt  # noqa: E402

TASKS = ROOT / "tasks/coding-intelligence-index-v4"
OUTPUT = ROOT / "docs/results/swe-v4-muse-ember11-2026-12/comparison.json"
MODELS = {"ember11": ("runs-effort-muse-ember11", tuple(base.LEVELS))}
SWEEP_MODELS = {"ember11": "muse-code:muse-ember-1.1"}
TASK_IDS = sorted(p.name for p in TASKS.iterdir() if p.is_dir() and p.name.startswith("legacy-"))
MISSING_REASON = "No finished run for this task and level"
SOLVER_CLI = "Muse Code 1.4.28 (1.4.28-R10562.1)"


def check_conditions(run: Path, summary: dict, level: str, locked: dict, seen: set) -> None:
    """Stop the build on a run that did not run under the sweep's frozen conditions."""
    task = summary["task_id"]
    if task in seen:
        raise ValueError(f"{run}: second finished run for {task} at {level}")
    effort = summary["effort"]
    if effort["requested"] != level or not effort["supported"]:
        raise ValueError(f"{run}: effort {effort} is not {level}")
    if summary["cli_agent"]["harness_version"] != SOLVER_CLI:
        raise ValueError(f"{run}: unexpected Muse Code version")
    if summary["task_hash"] != locked[task]:
        raise ValueError(f"{run}: task hash differs from the suite lock")


def main() -> None:
    rows, excluded, missing = [], [], []
    locked = json.loads((TASKS / "suite.lock.json").read_text())["tasks"]
    for model, (root, levels) in MODELS.items():
        for level in levels:
            seen = set()
            for run in sorted((ROOT / root / level).glob("legacy-*/")):
                summary_path = run / "summary.json"
                if not summary_path.exists():
                    continue
                summary = json.loads(summary_path.read_text())
                if summary["model"] != SWEEP_MODELS[model]:
                    raise ValueError(f"{run}: unexpected solver {summary['model']}")
                check_conditions(run, summary, level, locked, seen)
                seen.add(summary["task_id"])
                try:
                    data = base.inputs(run, TASKS)
                except ValueError as exc:
                    excluded.append(
                        {
                            "model": model,
                            "effort": level,
                            "task": summary["task_id"],
                            "run_id": run.name,
                            "reason": str(exc),
                            "finished": summary.get("finished"),
                            "duration_s": summary["duration_s"],
                            "functional": summary["scores"]["functional"],
                        }
                    )
                    continue
                scores = summary["scores"]
                rows.append(
                    {
                        "model": model,
                        "effort": level,
                        "task": summary["task_id"],
                        "run_id": run.name,
                        "functional": scores["functional"],
                        "quality": scores["quality"],
                        "security": scores["security"],
                        "fallback": False,
                        "duration_s": summary["duration_s"],
                        "reported_tokens": summary["total_tokens"],
                        "solver_receipt": solver_receipt(run, summary),
                        "source_directory": str(run),
                        "source_hashes": data["source_hashes"],
                        "started_at": summary["started_at"],
                        "finished_at": summary["finished_at"],
                        "solver_cli_version": summary["cli_agent"]["harness_version"],
                        "api_equivalent_cost_usd": summary["economics"]["api_equivalent_cost_usd"],
                    }
                )
            for task in TASK_IDS:
                if task not in seen:
                    missing.append(
                        {"model": model, "effort": level, "task": task, "reason": MISSING_REASON}
                    )
    cells = {}
    for r in rows:
        cells.setdefault(f"{r['model']}/{r['effort']}", 0)
        cells[f"{r['model']}/{r['effort']}"] += 1
    dupes = len(rows) - len({(r["model"], r["effort"], r["task"]) for r in rows})
    if dupes:
        raise ValueError(f"{dupes} duplicate model/effort/task rows")
    record = {
        "suite": "coding-intelligence-index-v4",
        "models": {"ember11": "Muse Ember 1.1 in Muse Code"},
        "levels": {m: list(v[1]) for m, v in MODELS.items()},
        "cells": cells,
        "rows": rows,
        "excluded": excluded,
        "missing": missing,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    print(f"{len(rows)} rows, {len(excluded)} excluded, {len(missing)} missing; cells: {cells}")
    for e in excluded:
        print("excluded:", e["model"], e["effort"], e["task"], e["reason"])
    for e in missing:
        print("missing:", e["model"], e["effort"], e["task"])


if __name__ == "__main__":
    main()
