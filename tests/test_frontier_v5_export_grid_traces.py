"""scripts/frontier-v5/export_grid_traces.py on synthetic Harbor trials."""

from __future__ import annotations

import base64
import csv
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "v5_export_grid_traces", REPO / "scripts" / "frontier-v5" / "export_grid_traces.py"
)
assert _spec and _spec.loader
ex = importlib.util.module_from_spec(_spec)
sys.modules["v5_export_grid_traces"] = ex
_spec.loader.exec_module(ex)

ENVIRONMENTS = sorted(json.loads(ex.GRID.read_text())["environments"])
TAG = "bench/2026-12-14-frontier-v5-grid-astra63"
PRIVATE = (
    "SECRET-WORKLIST",
    "SECRET-COMMAND",
    "SECRET-OUTPUT",
    "SECRET-PROSE",
    "SECRET-HARNESS",
    "call_9f3a",
    "0123abcd-thread",
    "0a1b2c3d4e5f",
)


def _trajectory(tokens: tuple[int, int, int] = (1000, 600, 50)) -> dict[str, Any]:
    prompt, cached, completion = tokens
    return {
        "schema_version": "ATIF-v1.7",
        "session_id": "0123abcd-thread",
        "agent": {
            "name": "codex",
            "version": "0.177.4",
            "model_name": "gpt-6.3-astra",
            "extra": {
                "originator": "codex_exec",
                "cwd": "/app",
                "git": {"commit_hash": "0a1b2c3d4e5f", "branch": "master"},
            },
        },
        "steps": [
            {
                "step_id": 1,
                "timestamp": "2026-12-14T22:36:45.619Z",
                "source": "system",
                "message": "You are Codex. SECRET-HARNESS",
            },
            {
                "step_id": 2,
                "timestamp": "2026-12-14T22:36:45.627Z",
                "source": "user",
                "message": "# Work through the worklist SECRET-WORKLIST",
            },
            {
                "step_id": 3,
                "timestamp": "2026-12-14T22:36:47.826Z",
                "source": "agent",
                "model_name": "gpt-6.3-astra",
                "message": "I will read it. SECRET-PROSE",
                "tool_calls": [
                    {
                        "tool_call_id": "call_9f3a",
                        "function_name": "exec",
                        "arguments": {"input": "cat WORKLIST.md # SECRET-COMMAND"},
                    }
                ],
                "observation": {
                    "results": [{"source_call_id": "call_9f3a", "content": "SECRET-OUTPUT"}]
                },
                "metrics": {
                    "prompt_tokens": prompt,
                    "completion_tokens": completion,
                    "cached_tokens": cached,
                    "cost_usd": 0.01,
                    "extra": {"reasoning_output_tokens": 7},
                },
                "llm_call_count": 1,
                "extra": {
                    "api_call_id": "api_call_1",
                    "codex_turn_id": "0123abcd-turn",
                    "tool_call_details": {
                        "call_9f3a": {
                            "raw_arguments": "cat WORKLIST.md # SECRET-COMMAND",
                            "item_type": "custom_tool_call",
                            "status": "completed",
                        }
                    },
                },
            },
        ],
        "final_metrics": {
            "total_prompt_tokens": prompt,
            "total_completion_tokens": completion,
            "total_cached_tokens": cached,
            "total_cost_usd": 0.01,
            "total_steps": 3,
            "extra": {"reasoning_output_tokens": 7},
        },
    }


def _session(
    tmp_path: Path,
    task: str,
    *,
    effort: str = "low",
    run: int = 1,
    solved: bool = False,
    tokens: tuple[int, int, int] = (1000, 600, 50),
    scored: bool = True,
) -> None:
    job, trial = f"astra63-{effort}-grid-b1-launch-r{run}-71c2afe", f"{task}__abc"
    trial_dir = tmp_path / "jobs" / job / trial
    (trial_dir / "agent").mkdir(parents=True)
    (trial_dir / "agent" / "trajectory.json").write_text(json.dumps(_trajectory()))
    span = {"started_at": "2026-12-14T22:36:41Z", "finished_at": "2026-12-14T22:46:41Z"}
    (trial_dir / "result.json").write_text(
        json.dumps(
            {
                "trial_uri": f"file:///Users/morganlinton/vulcanbench-gate/jobs/{job}/{trial}",
                "verifier_result": {"rewards": {"reward": 1.0 if solved else 0.5}},
                "environment_setup": span,
                "agent_setup": span,
                "agent_execution": span,
                "verifier": span,
            }
        )
    )
    (trial_dir / "config.json").write_text(
        json.dumps(
            {
                "task": {
                    "path": f"/Users/morganlinton/private/{task}",
                    "source": "frontier-v5-grid",
                },
                "trials_dir": "/Users/morganlinton/vulcanbench-gate/jobs",
                "agent_timeout_multiplier": 1.5,
                "agent": {
                    "name": "codex",
                    "model_name": "gpt-6.3-astra",
                    "kwargs": {
                        "version": "0.177.4",
                        "disable_web_search": True,
                        "config": "/Users/morganlinton/run/scripts/frontier-v5/codex-gate.toml",
                        "reasoning_effort": effort,
                    },
                },
                "extra_instructions": ["Time budget: you have 30 minutes."],
                "job_id": "31513d6c",
            }
        )
    )
    run_dir = tmp_path / "runs" / job / trial
    run_dir.mkdir(parents=True)
    record = {
        "ref": "astra63",
        "model": "gpt-6.3-astra",
        "agent": "codex",
        "agent_version": "0.177.4",
        "effort": effort,
        "run": run,
        "batch": 1,
        "task": task,
        "job": job,
        "trial": trial,
        "scored": scored,
        "infra": [],
        "reward": 1.0 if solved else 0.5,
        "items_done": 4 if solved else 2,
        "items_total": 4,
        "tamper_clean": True,
        "budget_reached": False,
        "budget_sec": 1800.0,
        "safety_refusal": False,
        "exception": None,
        "agent_minutes": 10.0,
        "started_at": "2026-12-14T22:22:27Z",
        "finished_at": "2026-12-14T23:10:04Z",
        "tokens": {"input": tokens[0], "cached_input": tokens[1], "output": tokens[2]},
        "cost": {"api_equivalent_usd": 0.01},
        "tool_calls": {"count": 1},
    }
    (run_dir / "run.json").write_text(json.dumps(record))
    (run_dir / "public-tool-calls.jsonl").write_text(
        json.dumps(
            {
                "event": "tool_call",
                "seq": 1,
                "tool": "command_execution",
                "kind": "shell",
                "status": "ok",
                "exit_code": 0,
                "output_chars": 13,
                "t_start_ms": 5,
                "t_end_ms": 9,
                "duration_ms": 4,
            }
        )
        + "\n"
    )
    (run_dir / "tool-calls.jsonl").write_text(
        json.dumps({"seq": 1, "input": {"command": "cat WORKLIST.md # SECRET-COMMAND"}}) + "\n"
    )


def _whole_run(tmp_path: Path, solved: tuple[str, ...] = ENVIRONMENTS[:2]) -> None:
    for task in ENVIRONMENTS:
        _session(tmp_path, task, solved=task in solved)


def _export(tmp_path: Path, name: str, *flags: str) -> Path:
    out = tmp_path / name
    code = ex.main(
        [
            "--ref",
            "astra63",
            "--runs",
            str(tmp_path / "runs"),
            "--jobs",
            str(tmp_path / "jobs"),
            "--source-tag",
            TAG,
            "--out",
            str(out),
            *flags,
        ]
    )
    assert code == 0
    return out


def _all_text(out: Path) -> str:
    return "\n".join(path.read_text() for path in sorted(out.rglob("*")) if path.is_file())


def test_structure_only_holds_no_text_and_keeps_every_count(tmp_path: Path) -> None:
    _whole_run(tmp_path)
    out = _export(tmp_path, "structure")
    text = _all_text(out)
    for secret in PRIVATE:
        assert secret not in text
    assert "/Users/" not in text
    task = ENVIRONMENTS[0]
    trajectory = json.loads((out / f"traces/low/run-1/{task}/trajectory.json").read_text())
    assert trajectory["session_id"] == f"astra63-low-r1-{task}"
    assert trajectory["agent"]["extra"] == {"originator": "codex_exec", "cwd": "/app"}
    system, user, agent = trajectory["steps"]
    assert system["message"] == "" and system["extra"]["message_chars"] == len(
        "You are Codex. SECRET-HARNESS"
    )
    assert user["extra"]["message_chars"] == len("# Work through the worklist SECRET-WORKLIST")
    call = agent["tool_calls"][0]
    assert call["tool_call_id"] == "call_0001" and call["arguments"] == {}
    assert call["extra"] == {
        "item_type": "custom_tool_call",
        "status": "completed",
        "arguments_chars": len(json.dumps({"input": "cat WORKLIST.md # SECRET-COMMAND"})),
    }
    result = agent["observation"]["results"][0]
    assert result == {"source_call_id": "call_0001", "extra": {"content_chars": 13}}
    assert agent["reasoning_effort"] == "low"
    assert agent["metrics"]["prompt_tokens"] == 1000
    assert agent["metrics"]["extra"] == {"reasoning_output_tokens": 7}
    assert agent["extra"] == {"message_chars": 28, "api_call_id": "api_call_1"}
    assert trajectory["final_metrics"]["total_steps"] == 3


def test_content_keeps_the_text_and_withholds_harness_instructions(tmp_path: Path) -> None:
    _whole_run(tmp_path)
    out = _export(tmp_path, "content", "--content")
    task = ENVIRONMENTS[0]
    trajectory = json.loads((out / f"traces/low/run-1/{task}/trajectory.json").read_text())
    system, user, agent = trajectory["steps"]
    assert system["message"] == "" and system["extra"]["withheld"] == "agent harness instructions"
    assert user["message"].endswith("SECRET-WORKLIST")
    assert agent["message"].endswith("SECRET-PROSE")
    assert agent["tool_calls"][0]["arguments"] == {"input": "cat WORKLIST.md # SECRET-COMMAND"}
    assert agent["observation"]["results"][0]["content"] == "SECRET-OUTPUT"
    text = _all_text(out)
    for hidden in ("SECRET-HARNESS", "call_9f3a", "0123abcd", "0a1b2c3d4e5f", "/Users/"):
        assert hidden not in text
    commands = (out / f"traces/low/run-1/{task}/tool-calls.jsonl").read_text().splitlines()
    assert json.loads(commands[1])["input"] == {"command": "cat WORKLIST.md # SECRET-COMMAND"}

    with_harness = _export(tmp_path, "harness", "--content", "--harness-instructions")
    trajectory = json.loads((with_harness / f"traces/low/run-1/{task}/trajectory.json").read_text())
    assert trajectory["steps"][0]["message"].endswith("SECRET-HARNESS")


def test_the_structure_export_commits_to_the_full_trajectory(tmp_path: Path) -> None:
    _whole_run(tmp_path)
    structure = _export(tmp_path, "structure")
    content = _export(tmp_path, "content", "--content", "--harness-instructions")
    with (structure / "manifest.csv").open() as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == len(ENVIRONMENTS)
    for row in rows:
        full = (content / row["dir"] / "trajectory.json").read_bytes()
        assert hashlib.sha256(full).hexdigest() == row["full_trajectory_sha256"]
        result = json.loads((structure / row["dir"] / "result.json").read_text())
        assert result["full_trajectory_sha256"] == row["full_trajectory_sha256"]


def test_manifest_result_and_readme(tmp_path: Path) -> None:
    _whole_run(tmp_path)
    out = _export(tmp_path, "structure")
    with (out / "manifest.csv").open() as handle:
        rows = list(csv.DictReader(handle))
    assert list(rows[0]) == ex.MANIFEST_FIELDS
    assert [row["environment"] for row in rows if row["solved"] == "True"] == ENVIRONMENTS[:2]
    result = json.loads((out / rows[0]["dir"] / "result.json").read_text())
    assert result["solved"] is True and result["release"] == "2.1.1"
    assert result["timing"]["agent_execution_sec"] == 600.0
    assert result["tokens"] == {
        "input": 1000,
        "cached_input": 600,
        "output": 50,
        "reasoning_output": 7,
    }
    assert (result["steps"], result["model_calls"], result["tool_calls"]) == (3, 1, 1)
    assert "items_total" not in result and "reward" not in result
    config = json.loads((out / rows[0]["dir"] / "config.json").read_text())
    assert config["agent"] == {
        "name": "codex",
        "model_name": "gpt-6.3-astra",
        "version": "0.177.4",
        "disable_web_search": True,
        "reasoning_effort": "low",
        "config": "scripts/frontier-v5/codex-gate.toml",
    }
    assert config["agent_timeout_multiplier"] == 1.5 and "job_id" not in config
    assert config["environment"] == rows[0]["environment"]
    assert config["sandbox"] == {"type": "docker"}
    assert config["extra_instructions"] == ["Time budget: you have 30 minutes."]
    readme = (out / "README.md").read_text()
    assert ex.CANARY_GUID in readme
    assert "| low | 1 | 2 | 16.7%, provisional |" in readme
    assert chr(0x2014) not in readme and chr(0x2013) not in readme


def test_a_partial_run_or_an_unscored_session_is_refused(tmp_path: Path) -> None:
    for task in ENVIRONMENTS[:-1]:
        _session(tmp_path, task)
    with pytest.raises(SystemExit, match="export whole runs only"):
        _export(tmp_path, "partial")
    _session(tmp_path, ENVIRONMENTS[-1], scored=False)
    with pytest.raises(SystemExit, match="not a scored session"):
        _export(tmp_path, "unscored")


def test_token_totals_must_match_the_scored_record(tmp_path: Path) -> None:
    _whole_run(tmp_path)
    _session(tmp_path, ENVIRONMENTS[0], run=2, tokens=(999, 600, 50))
    with pytest.raises(SystemExit, match="token totals differ"):
        _export(tmp_path, "mismatch")


def test_the_board_check_compares_solved_per_run(tmp_path: Path) -> None:
    _whole_run(tmp_path)
    board = tmp_path / "grid-board.json"
    board.write_text(
        json.dumps({"rows": [{"ref": "astra63", "effort": "low", "solved_per_run": [2]}]})
    )
    _export(tmp_path, "agrees", "--board", str(board))
    board.write_text(
        json.dumps({"rows": [{"ref": "astra63", "effort": "low", "solved_per_run": [3]}]})
    )
    with pytest.raises(SystemExit, match="differs from the board"):
        _export(tmp_path, "differs", "--board", str(board))


def test_levels_report_stderr_from_two_runs() -> None:
    manifest = [
        {
            "effort": "max",
            "run": run,
            "solved": index < solved,
            "agent_minutes": 10.0,
            "model_calls": 5,
            "commands": 4,
            "cost_usd_estimate": 1.0,
            "budget_reached": False,
            "safety_refusal": False,
        }
        for run, solved in ((1, 5), (2, 5), (3, 6))
        for index in range(12)
    ]
    (level,) = ex.levels(manifest, 12)
    assert level["per_run"] == [5, 5, 6]
    assert round(level["score"], 1) == 44.4 and round(level["stderr"], 1) == 2.8
    assert level["usd_per_run"] == 12.0


def _token(payload: dict[str, Any]) -> str:
    def part(value: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    return f"{part({'alg': 'HS256', 'typ': 'JWT'})}.{part(payload)}.c2lnbmF0dXJl"


def test_leak_names_host_details_and_account_tokens() -> None:
    assert ex.leak("see /Users/someone/Code") == "a host path"
    assert ex.leak("on Sams-MacBook-Pro.local") == "a host name"
    assert ex.leak("drwx 5 morganlinton staff") == "the owner's name"
    assert ex.leak("Apply De\\n * Morgan's law before testing") is None
    assert ex.leak("see github.com/morganlinton/VulcanBench", readme=True) is None
    assert ex.leak("sk-" + "a" * 30) == "a key-shaped secret"
    assert ex.leak(_token({"iat": 1736432434})) is None
    assert ex.leak(_token({"email": "someone@example.com", "iss": "https://auth.openai.com"})) == (
        "an account token"
    )


def test_structure_leak_finds_prose_and_passes_identifiers() -> None:
    assert ex.structure_leak({"a": ["exec", "2026-12-14T22:36:45.619Z", "/app", ""]}, {""}) is None
    found = ex.structure_leak({"steps": [{"message": "two words"}]}, {""})
    assert found is not None and found.startswith(".steps[0].message")
