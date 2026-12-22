"""Muse Ember 1.1 judging population (v3.36): the builder's run-condition checks."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
TASK = "legacy-blendcore-binary-parity"


def _builder() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "build_ember_population", ROOT / "scripts/cii-v4-board/build_ember_population.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _summary(b: ModuleType, **changes: object) -> dict:
    summary = {
        "task_id": TASK,
        "task_hash": "locked",
        "effort": {"requested": "high", "supported": True},
        "cli_agent": {"harness_version": b.SOLVER_CLI},
    }
    summary.update(changes)
    return summary


def test_population_is_five_levels_of_ember_in_muse_code() -> None:
    b = _builder()
    assert b.SWEEP_MODELS == {"ember11": "muse-code:muse-ember-1.1"}
    root, levels = b.MODELS["ember11"]
    assert root == "runs-effort-muse-ember11"
    assert levels == ("low", "medium", "high", "extra-high", "max")
    assert len(b.TASK_IDS) == 23


def test_run_under_the_frozen_conditions_passes() -> None:
    b = _builder()
    b.check_conditions(Path("run"), _summary(b), "high", {TASK: "locked"}, set())


@pytest.mark.parametrize(
    ("changes", "seen", "message"),
    [
        ({"effort": {"requested": "low", "supported": True}}, set(), "effort"),
        ({"effort": {"requested": "high", "supported": False}}, set(), "effort"),
        ({"cli_agent": {"harness_version": "Muse Code 1.4.9"}}, set(), "Muse Code version"),
        ({"task_hash": "other"}, set(), "suite lock"),
        ({}, {TASK}, "second finished run"),
    ],
)
def test_run_outside_the_frozen_conditions_stops_the_build(
    changes: dict, seen: set, message: str
) -> None:
    b = _builder()
    with pytest.raises(ValueError, match=message):
        b.check_conditions(Path("run"), _summary(b, **changes), "high", {TASK: "locked"}, seen)
