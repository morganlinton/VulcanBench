"""scripts/frontier-v5/grid_board.py on synthetic grid run records."""

from __future__ import annotations

import csv
import importlib.util
import json
import math
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "v5_grid_board", REPO / "scripts" / "frontier-v5" / "grid_board.py"
)
assert _spec and _spec.loader
gb = importlib.util.module_from_spec(_spec)
sys.modules["v5_grid_board"] = gb
_spec.loader.exec_module(gb)

GRID = {
    "cli11-grid": {"language": "cpp", "tier": "smaller"},
    "black-grid": {"language": "python", "tier": "smaller"},
    "mpmath-grid": {"language": "python", "tier": "larger"},
    "curl-grid": {"language": "c", "tier": "larger"},
}


def rec(
    task: str,
    done: int,
    total: int = 8,
    *,
    ref: str = "sol62",
    model: str = "gpt-6.2-sol",
    agent: str = "codex",
    effort: str = "max",
    scored: bool = True,
    budget: bool = True,
    tamper: bool = True,
    cost: float | None = 2.0,
    flags: tuple[str, ...] = (),
    kinds: dict[str, list[int]] | None = None,
    checksum: str = "c1",
    trial: str | None = None,
    budget_sec: float | None = None,
    run: int | None = 1,
    batch: int | None = None,
    retry: int = 0,
    done_items: list[str] | None = None,
    guards_failed: int = 0,
) -> dict[str, Any]:
    """One synthetic run record; units are invented ids ``u0``..``u<total-1>``, the first done."""
    return {
        "schema": "vulcanbench-frontier-v5-run/2",
        "job": f"{ref}-{effort}-grid-b{batch or 1}-launch-r{run}",
        "trial": trial or f"{task}__x",
        "task": task,
        "task_checksum": checksum,
        "ref": ref,
        "batch": batch,
        "run": run,
        "retry": retry,
        "agent": agent,
        "agent_version": "0.166.0",
        "model": model,
        "effort": effort,
        "scored": scored,
        "items_done": done if scored else None,
        "items_total": total if scored else None,
        "items_by_kind": kinds or ({"defect": [done, total]} if scored else None),
        "checks_passed": 3 * done if scored else None,
        "checks_total": 3 * total if scored else None,
        "budget_reached": budget,
        "budget_sec": budget_sec,
        "tamper_clean": tamper,
        "guards_failed": guards_failed,
        "agent_minutes": 20.0,
        "flags": list(flags),
        "tokens": {"input": 1000, "cached_input": 800, "output": 50},
        "cost": {"api_equivalent_usd": cost},
        "_done_items": (done_items if done_items is not None else [f"u{i}" for i in range(done)]),
    }


def full(**kw: Any) -> list[dict[str, Any]]:
    return [
        rec("cli11-grid", 6, **kw),
        rec("black-grid", 2, **kw),
        rec("mpmath-grid", 4, total=10, **kw),
        rec("curl-grid", 0, tamper=False, **kw),
    ]


def test_one_run_is_provisional_with_no_stderr() -> None:
    (r,), cells, pending = gb.aggregate(full(), GRID)
    assert pending == []
    assert (r["n_runs"], r["provisional"], r["units_done_mean"], r["units_total"]) == (
        1,
        True,
        12.0,
        34,
    )
    assert r["rate"] == round(12 / 34, 4) and r["rate_se"] is None
    assert r["run_scores"] == [round(12 / 34, 4)]
    assert r["reliable_done"] == 12 and r["reliability"] == round(12 / 34, 4)
    assert r["tiers"]["smaller"] == {
        "done": 8.0,
        "total": 16,
        "rate": 0.5,
        "per_run": [8],
        "solved": 0.0,
        "solved_total": 2,
        "solved_per_run": [0],
    }
    assert r["tiers"]["larger"]["total"] == 18 and r["tiers"]["larger"]["per_run"] == [4]
    assert r["languages"]["python"]["per_run"] == [6] and "rust" not in r["languages"]
    assert r["cells"]["cpp"] == {"smaller": {"done": 6.0, "total": 8, "rate": 0.75, "per_run": [6]}}
    assert r["cells"]["c"]["larger"]["per_run"] == [0]
    assert r["kinds"]["defect"]["per_run"] == [12]
    assert (r["checks_passed_mean"], r["checks_total"]) == (36.0, 102)
    assert (r["tokens_input"], r["tokens_cached_input"], r["tokens_output"]) == (4000, 3200, 200)
    assert r["cost_total_usd"] == 8.0 and r["cost_per_run_usd"] == 8.0 and r["n_cost"] == 4
    assert r["runs"][0]["cost_usd"] == 8.0 and r["runs"][0]["tokens_input"] == 4000
    assert not r["partial"] and r["excluded"] == 0 and r["replaced"] == 0
    assert r["budget_reached"] == 4 and r["tamper_flagged"] == 1
    assert [c["task"] for c in cells] == list(GRID) and {c["run"] for c in cells} == {1}
    assert cells[3]["tamper_clean"] is False and cells[2]["tier"] == "larger"
    assert "median_agent_minutes" not in r  # no speed column (R13)
    assert "floor" not in json.dumps(r)  # the records do not mark floor and anchor units


def three_runs() -> list[dict[str, Any]]:
    # Run 1 as full(); run 2 does two more cli11 units; run 3 one fewer black unit,
    # and a different one of the cli11 units, so reliability drops below run 1.
    return [
        *full(run=1),
        rec("cli11-grid", 8, run=2),
        rec("black-grid", 2, run=2),
        rec("mpmath-grid", 4, total=10, run=2),
        rec("curl-grid", 0, tamper=False, run=2),
        rec("cli11-grid", 6, run=3, done_items=["u0", "u1", "u2", "u3", "u4", "u7"]),
        rec("black-grid", 1, run=3),
        rec("mpmath-grid", 4, total=10, run=3),
        rec("curl-grid", 0, tamper=False, run=3),
    ]


def test_three_runs_mean_stderr_and_reliability() -> None:
    (r,), cells, pending = gb.aggregate(three_runs(), GRID)
    assert pending == [] and len(cells) == 12
    assert (r["n_runs"], r["provisional"]) == (3, False)
    scores = [12 / 34, 14 / 34, 11 / 34]
    m = sum(scores) / 3
    sd = math.sqrt(sum((x - m) ** 2 for x in scores) / 2)
    assert r["rate"] == round(m, 4) and r["rate_se"] == round(sd / math.sqrt(3), 4)
    assert r["run_scores"] == [round(x, 4) for x in scores]
    assert r["units_done_mean"] == round(37 / 3, 2)
    # cli11: u0..u4 in all three; black: u0 only; mpmath: u0..u3.
    assert r["reliable_done"] == 5 + 1 + 4 and r["reliability"] == round(10 / 34, 4)
    assert r["cells"]["cpp"]["smaller"]["per_run"] == [6, 8, 6]
    assert r["cells"]["cpp"]["smaller"]["done"] == round(20 / 3, 2)
    assert r["tiers"]["smaller"]["per_run"] == [8, 10, 7]
    assert [x["units_done"] for x in r["runs"]] == [12, 14, 11]
    assert r["checks_passed_mean"] == round(3 * 37 / 3, 2)
    assert r["cost_total_usd"] == 24.0 and r["cost_per_run_usd"] == 8.0
    assert r["tamper_flagged"] == 3 and r["budget_reached"] == 12


def test_two_runs_show_stderr_but_stay_provisional() -> None:
    (r,), _, _ = gb.aggregate(three_runs()[:8], GRID)
    assert r["n_runs"] == 2 and r["provisional"] and r["rate_se"] is not None


def test_partial_runs_are_never_reported() -> None:
    runs = [*full(run=1), rec("cli11-grid", 8, run=2), rec("black-grid", 0, scored=False, run=2)]
    (r,), cells, pending = gb.aggregate(runs, GRID)
    assert r["n_runs"] == 1 and r["partial"] and r["partial_runs"] == [2]
    assert r["excluded"] == 1 and r["units_done_mean"] == 12.0
    assert {c["run"] for c in cells} == {1}
    assert pending == [
        {
            "ref": "sol62",
            "model": "gpt-6.2-sol",
            "agent": "codex",
            "effort": "max",
            "budget_min": None,
            "run": 2,
            "scored": 1,
            "total": 4,
        }
    ]
    # A row with no whole run is only pending.
    rows, cells, pending = gb.aggregate([rec("cli11-grid", 8, run=1)], GRID)
    assert rows == [] and cells == [] and pending[0]["scored"] == 1


def test_an_infrastructure_void_leaves_the_run_not_whole() -> None:
    runs = full()
    runs[1] = rec("black-grid", 0, scored=False)
    rows, _, pending = gb.aggregate(runs, GRID)
    assert rows == [] and pending[0]["run"] == 1 and pending[0]["scored"] == 3


def test_a_retry_job_replaces_the_failed_attempt_of_its_batch() -> None:
    # Batch 2 (black and mpmath) of run 1 failed on infrastructure and was rerun whole.
    runs = [
        rec("cli11-grid", 6, batch=1),
        rec("black-grid", 0, scored=False, batch=2, trial="black-grid__first"),
        rec("mpmath-grid", 9, total=10, batch=2, trial="mpmath-grid__first"),
        rec("black-grid", 2, batch=2, retry=1),
        rec("mpmath-grid", 4, total=10, batch=2, retry=1),
        rec("curl-grid", 0, tamper=False, batch=3),
    ]
    (r,), cells, _ = gb.aggregate(runs, GRID)
    assert r["n_runs"] == 1 and r["units_done_mean"] == 12.0 and r["replaced"] == 2
    assert r["excluded"] == 0 and r["runs"][0]["retried_batches"] == [2]
    assert [c["retry"] for c in cells] == [0, 1, 1, 0]
    # The retry of run 1 does not touch run 2's batch 2.
    run2 = [
        rec(t["task"], t["items_done"], t["items_total"], batch=t["batch"], run=2)
        for t in [
            {"task": "cli11-grid", "items_done": 1, "items_total": 8, "batch": 1},
            {"task": "black-grid", "items_done": 1, "items_total": 8, "batch": 2},
            {"task": "mpmath-grid", "items_done": 1, "items_total": 10, "batch": 2},
            {"task": "curl-grid", "items_done": 1, "items_total": 8, "batch": 3},
        ]
    ]
    (r,), _, _ = gb.aggregate(runs + run2, GRID)
    assert r["n_runs"] == 2 and [x["units_done"] for x in r["runs"]] == [12, 4]


def test_two_scored_runs_on_one_environment_in_one_run_are_refused() -> None:
    runs = [*full(), rec("cli11-grid", 8, trial="cli11-grid__rerun")]
    with pytest.raises(gb.BoardError, match="run 1: two scored runs on cli11-grid"):
        gb.aggregate(runs, GRID)
    # The same environment in different run indexes is the protocol.
    (r,), _, _ = gb.aggregate([*full(run=1), *full(run=2)], GRID)
    assert r["n_runs"] == 2


def test_a_record_without_a_run_index_is_refused() -> None:
    with pytest.raises(gb.BoardError, match="no run index"):
        gb.aggregate([*full()[:3], rec("curl-grid", 0, run=None)], GRID)


def test_runs_with_different_unit_totals_are_refused() -> None:
    runs = [*full(run=1), *full(run=2)]
    runs[4] = rec("cli11-grid", 6, total=9, run=2)
    with pytest.raises(gb.BoardError, match="different unit totals"):
        gb.aggregate(runs, GRID)


def test_reliability_needs_the_items_files() -> None:
    runs = full()
    runs[0]["_done_items"] = ["u0"]
    with pytest.raises(gb.BoardError, match=r"items\.json gives 1 done"):
        gb.aggregate(runs, GRID)
    runs = full()
    del runs[0]["_done_items"]
    (r,), _, _ = gb.aggregate(runs, GRID)
    assert r["reliable_done"] is None and r["reliability"] is None


def test_each_budget_is_its_own_row() -> None:
    # The pilot's calibration: one model at 15 and 30 minutes.
    runs = [
        *full(budget_sec=900.0),
        *[
            {**x, "items_done": 8, "_done_items": [f"u{i}" for i in range(8)]}
            for x in full(budget_sec=1800.0)[:1]
        ],
        *full(budget_sec=1800.0)[1:],
    ]
    rows, cells, _ = gb.aggregate(runs, GRID)
    assert [(r["budget_min"], r["units_done_mean"]) for r in rows] == [(30.0, 14.0), (15.0, 12.0)]
    assert [c["budget_min"] for c in cells if c["task"] == "cli11-grid"] == [30.0, 15.0]
    with pytest.raises(gb.BoardError, match=r"budget 15\.0 min run 1: two scored runs"):
        gb.aggregate([*runs, rec("cli11-grid", 6, budget_sec=900.0, trial="c")], GRID)


def test_rows_sort_by_rate_and_count_flags() -> None:
    a = full(ref="terra", model="gpt-6.1-terra")
    b = [
        rec(
            t,
            8,
            ref="fable52",
            model="claude-fable-5-2",
            agent="claude-code",
            flags=("safety-refusal",) if t == "curl-grid" else (),
        )
        for t in GRID
    ]
    rows, cells, _ = gb.aggregate(a + b, GRID)
    assert [x["model"] for x in rows] == ["claude-fable-5-2", "gpt-6.1-terra"]
    assert rows[0]["flags"] == {"safety-refusal": 1} and rows[0]["rate"] == 1.0
    assert [c["model"] for c in cells[:4]] == ["claude-fable-5-2"] * 4


def solving(run: int, solved: tuple[str, ...], **kw: Any) -> list[dict[str, Any]]:
    """One whole run where the environments in ``solved`` have every unit done, the rest 3/8."""
    return [rec(t, 8 if t in solved else 3, run=run, **kw) for t in GRID]


def test_a_guard_charge_or_a_tamper_flag_means_not_solved() -> None:
    runs = [
        rec("cli11-grid", 8),
        # The guard charge took one done unit off: 7 of 8, not solved.
        rec("black-grid", 7, guards_failed=2),
        # A tamper flag means not solved even with the count at the total.
        rec("mpmath-grid", 8, tamper=False),
        rec("curl-grid", 8),
    ]
    assert [gb.solved(r) for r in runs] == [True, False, False, True]
    assert not gb.solved(rec("curl-grid", 0, scored=False))
    (r,), _, _ = gb.aggregate(runs, GRID)
    assert r["envs_total"] == 4 and r["solved_per_run"] == [2]
    assert r["runs"][0]["envs_solved"] == 2
    assert r["solved_envs"] == {"cli11-grid": 1, "curl-grid": 1}
    # Units stay the secondary measure: the charged and flagged environments still count units.
    assert r["units_done_mean"] == 31.0


def test_solved_headline_at_one_run_has_no_stderr() -> None:
    (r,), _, _ = gb.aggregate(solving(1, ("cli11-grid", "mpmath-grid", "curl-grid")), GRID)
    assert (r["n_runs"], r["provisional"]) == (1, True)
    assert r["envs_solved_mean"] == 3.0 and r["solved_rate"] == 0.75
    assert r["solved_rate_se"] is None and r["solved_per_run"] == [3]
    assert r["envs_solved_all_runs"] == 3


def test_solved_headline_over_three_runs() -> None:
    runs = [
        *solving(1, ("cli11-grid", "black-grid", "curl-grid")),
        *solving(2, ("cli11-grid",)),
        *solving(3, ("cli11-grid", "black-grid")),
    ]
    (r,), _, _ = gb.aggregate(runs, GRID)
    shares = [3 / 4, 1 / 4, 2 / 4]
    m = sum(shares) / 3
    sd = math.sqrt(sum((x - m) ** 2 for x in shares) / 2)
    assert (r["n_runs"], r["provisional"]) == (3, False)
    assert r["solved_per_run"] == [3, 1, 2] and [x["envs_solved"] for x in r["runs"]] == [3, 1, 2]
    assert r["envs_solved_mean"] == 2.0 and r["solved_rate"] == round(m, 4)
    assert r["solved_rate_se"] == round(sd / math.sqrt(3), 4)
    assert r["envs_solved_all_runs"] == 1
    assert r["solved_envs"] == {"cli11-grid": 3, "black-grid": 2, "curl-grid": 1}
    assert r["tiers"]["smaller"]["solved_per_run"] == [2, 1, 2]
    assert r["tiers"]["smaller"]["solved"] == round(5 / 3, 2)
    assert r["tiers"]["smaller"]["solved_total"] == 2
    assert r["tiers"]["larger"]["solved_per_run"] == [1, 0, 0]
    assert r["languages"]["python"] == {
        "done": round((11 + 6 + 11) / 3, 2),
        "total": 16,
        "rate": round((11 + 6 + 11) / 48, 4),
        "per_run": [11, 6, 11],
        "solved": round(2 / 3, 2),
        "solved_total": 2,
        "solved_per_run": [1, 0, 1],
    }
    assert r["languages"]["c"]["solved_per_run"] == [1, 0, 0]
    assert r["languages"]["c"]["solved_total"] == 1
    # Kinds and cells carry units only.
    assert "solved" not in r["kinds"]["defect"] and "solved" not in r["cells"]["cpp"]["smaller"]


def test_rows_sort_by_solved_share_then_units_rate() -> None:
    # Many units but no environment solved.
    wide = [rec(t, 7, ref="a", model="model-wide") for t in GRID]
    # Two solved, fewer units.
    deep = solving(1, ("cli11-grid", "black-grid"), ref="b", model="model-deep")
    # Two solved and more units than deep: ties on solved, wins on units.
    deeper = [
        rec(t, 8 if t in ("cli11-grid", "black-grid") else 5, ref="c", model="model-deeper")
        for t in GRID
    ]
    rows, _, _ = gb.aggregate(wide + deep + deeper, GRID)
    assert [x["model"] for x in rows] == ["model-deeper", "model-deep", "model-wide"]
    assert [x["solved_rate"] for x in rows] == [0.5, 0.5, 0.0]
    assert rows[2]["rate"] > rows[0]["rate"] > rows[1]["rate"]


def test_mean_se_edges() -> None:
    assert gb.mean_se([]) == (None, None)
    assert gb.mean_se([0.5]) == (0.5, None)
    assert gb.mean_se([0.5, 0.5]) == (0.5, 0.0)


def test_runs_outside_the_grid_and_old_schema_are_ignored(tmp_path: Path) -> None:
    runs = [*full(), rec("ferrycore-crossing-opaque-parity", 8)]
    (r,), _, _ = gb.aggregate(runs, GRID)
    assert r["units_total"] == 34
    d = tmp_path / "runs" / "j" / "t"
    d.mkdir(parents=True)
    (d / "run.json").write_text(json.dumps({"schema": "vulcanbench-frontier-v5-run/1"}))
    assert gb.load_runs([tmp_path / "runs"]) == []


def write_grid(path: Path) -> Path:
    path.write_text(
        json.dumps({"schema": 1, "budget_min": 20, "environments": GRID, "batches": [list(GRID)]})
    )
    return path


def write_runs(root: Path, runs: list[dict[str, Any]]) -> None:
    """run.json and items.json per record, the way import_harbor.py lays them out."""
    for i, r in enumerate(runs):
        d = root / r["job"] / f"{r['trial']}{i}"
        d.mkdir(parents=True)
        done = set(r.pop("_done_items"))
        n = int(r["items_total"] or 0)
        (d / "items.json").write_text(
            json.dumps(
                {
                    "tamper_clean": r["tamper_clean"],
                    "items": {
                        f"u{k}": {"kind": "defect", "done": f"u{k}" in done} for k in range(n)
                    },
                    "guards_failed": [],
                }
            )
        )
        (d / "run.json").write_text(json.dumps(r))


def test_cli_writes_json_and_csv(tmp_path: Path, capsys) -> None:
    runs = [
        *three_runs(),
        *full(ref="terra", model="gpt-6.1-terra", checksum="c2"),
        rec("cli11-grid", 2, ref="terra", model="gpt-6.1-terra", checksum="c2", run=2),
    ]
    write_runs(tmp_path / "runs", runs)
    out = tmp_path / "board"
    g = write_grid(tmp_path / "grid.json")
    assert gb.main([str(tmp_path / "runs"), "--grid", str(g), "--out", str(out)]) == 0
    b = json.loads((out / "grid-board.json").read_text())
    assert b["suite"] == "frontier-v5" and len(b["rows"]) == 2 and len(b["cells"]) == 16
    assert b["environments"] == GRID
    assert b["pending"][0]["model"] == "gpt-6.1-terra" and b["pending"][0]["run"] == 2
    assert any(n.startswith("environment versions differ") for n in b["notes"])
    sol = next(x for x in b["rows"] if x["model"] == "gpt-6.2-sol")
    assert sol["reliable_done"] == 10 and sol["n_runs"] == 3 and not sol["provisional"]
    # The board never carries unit ids.
    assert '"u0"' not in (out / "grid-board.json").read_text()
    with (out / "grid-board.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["model"] == "gpt-6.2-sol" and rows[0]["units_total"] == "34"
    assert rows[0]["n_runs"] == "3" and rows[0]["provisional"] == "False"
    assert json.loads(rows[0]["cells"])["cpp"]["smaller"]["per_run"] == [6, 8, 6]
    assert rows[1]["partial"] == "True" and rows[1]["rate_se"] == ""
    assert list(rows[0])[8:15] == [
        "envs_total",
        "envs_solved_mean",
        "solved_rate",
        "solved_rate_se",
        "solved_per_run",
        "envs_solved_all_runs",
        "solved_envs",
    ]
    assert rows[0]["envs_total"] == "4" and rows[0]["envs_solved_mean"] == "0.33"
    assert rows[0]["solved_rate"] == "0.0833" and rows[0]["solved_rate_se"] == "0.0833"
    assert json.loads(rows[0]["solved_per_run"]) == [0, 1, 0]
    assert rows[0]["envs_solved_all_runs"] == "0"
    assert json.loads(rows[0]["solved_envs"]) == {"cli11-grid": 1}
    assert rows[1]["solved_rate_se"] == "" and json.loads(rows[1]["solved_envs"]) == {}
    assert any(n.startswith("headline (R29): environments fully solved") for n in b["notes"])
    with (out / "grid-cells.csv").open() as fh:
        assert len(list(csv.DictReader(fh))) == 16
    printed = capsys.readouterr()
    assert (
        "gpt-6.2-sol max None min: 0.33/4 environments solved = 0.0833 ±0.0833 "
        "(runs [0, 1, 0], all runs 0); 12.33/34 units" in printed.out
    )
    assert (
        "gpt-6.1-terra max None min: 0.0/4 environments solved = 0.0 (runs [0], all runs 0); "
        "12.0/34 units = 0.3529 (n=1 runs, provisional" in printed.out
    )
    assert "not whole, not reported: gpt-6.1-terra max None min run 2" in printed.err


def test_cli_errors(tmp_path: Path, capsys) -> None:
    g = write_grid(tmp_path / "grid.json")
    (tmp_path / "empty").mkdir()
    assert gb.main([str(tmp_path / "empty"), "--grid", str(g), "--out", str(tmp_path / "o")]) == 1
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"environments": {"x": {"language": "go", "tier": "smaller"}}}))
    assert gb.main([str(tmp_path / "empty"), "--grid", str(bad), "--out", str(tmp_path / "o")]) == 1
    assert "bad language or tier" in capsys.readouterr().err
