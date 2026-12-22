"""Build the judging population for Amazon Ergo's Frontier v4 column in Kiro.

Reads every finished run under runs-effort-amazon-ergo-kiro/default/ and writes
the comparison record the v3.34 runner freezes against, in the same row shape
as the GPT-6.2 Astra record. Ergo is one column at Kiro's default, run with no
--effort (owner decision 2026-12-03, docs/DECISIONS.md), so the only level is
"default". The Low and Medium folders beside it are unpublished evidence and
are not read. Runs that did not finish (Kiro's 300-request turn cap) or ended
with an empty patch are listed under "excluded" with the reason; a task with
no attempt at all is listed under "missing". The sweep ran from
bench/2026-12-03-amazon-ergo-frontier-v4-default, so its task hashes match the
suite lock and no hash bridge is needed.

Kiro reports credits, not tokens: the run summaries record 0 tokens, so the
solver receipt here carries the credits and model requests from the trace's
kiro_usage event (checked against the summary) and reported_tokens is None.

When this runs from a worktree, link the sweep folder in first:
``ln -s ~/dev/VulcanBench/runs-effort-amazon-ergo-kiro runs-effort-amazon-ergo-kiro``.

    python scripts/cii-v4-board/build_ergo_population.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from harness import retrospective_judging as base  # noqa: E402
from harness.retrospective_judging import digest  # noqa: E402

TASKS = ROOT / "tasks/coding-intelligence-index-v4"
OUTPUT = ROOT / "docs/results/swe-v4-amazon-ergo-2026-12/comparison.json"
MODELS = {"ergo": ("runs-effort-amazon-ergo-kiro", ("default",))}
SWEEP_MODELS = {"ergo": "kiro:amazon-ergo"}
TASK_IDS = sorted(p.name for p in TASKS.iterdir() if p.is_dir() and p.name.startswith("legacy-"))
MISSING_REASON = "No finished run for this task and level"


def solver_receipt(run: Path, summary: dict) -> dict:
    """Credits and model requests from the trace's kiro_usage event, checked against the summary."""
    usage = None
    with (run / "trace.jsonl").open() as trace:
        for line in trace:
            event = json.loads(line)
            if event.get("type") == "kiro_usage":
                usage = event["data"]
    if usage is None:
        raise ValueError(f"{run}: missing Kiro usage receipt")
    credits = usage["credits"]
    if not isinstance(credits, (int, float)) or credits < 0:
        raise ValueError(f"{run}: invalid Kiro credits")
    if credits != summary["cli_agent"]["cli_reported_credits"]:
        raise ValueError(f"{run}: Kiro receipt/summary credit mismatch")
    if summary["cli_agent"]["reported_effort"] is not None:
        raise ValueError(f"{run}: Kiro recorded an effort level on a default run")
    path = run / "cli-agent-stream.jsonl"
    return {
        "raw_tokens": None,
        "usage": None,
        "kiro_credits": credits,
        "kiro_credit_split": usage.get("credit_split"),
        "model_requests": usage.get("model_requests"),
        "result_receipts": 1,
        "historical_summary_unit": "Kiro credits; Kiro reports no token counts",
        "stream_sha256": digest(path.read_bytes()),
    }


def main() -> None:
    rows, excluded, missing = [], [], []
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
                            "solver_subtype": summary["cli_agent"]["subtype"],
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
                        "reported_tokens": None,
                        "solver_receipt": solver_receipt(run, summary),
                        "source_directory": str(run),
                        "source_hashes": data["source_hashes"],
                        "started_at": summary["started_at"],
                        "finished_at": summary["finished_at"],
                        "solver_cli_version": summary["cli_agent"]["harness_version"],
                        "api_equivalent_cost_usd": None,
                        "kiro_credits": summary["cli_agent"]["cli_reported_credits"],
                        "solver_subtype": summary["cli_agent"]["subtype"],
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
        "models": {"ergo": "Amazon Ergo in Kiro (Kiro default, no --effort)"},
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
