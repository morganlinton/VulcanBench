"""Small recorded runs, in both formats, for the trace and Hamel Test suites."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def vulcan_run(
    root: Path,
    run_id: str,
    task: str = "add-totals",
    *,
    solved: bool = True,
    model: str = "acme:one",
    commands: list[tuple[str, str, int]] | None = None,
    said: str = "I will fix the totals.",
    **summary: Any,
) -> Path:
    """A native-agent run: the agent says something, then runs shell commands."""
    path = root / run_id
    path.mkdir(parents=True)
    body = {
        "run_id": run_id,
        "task_id": task,
        "suite": "demo",
        "model": model,
        "duration_s": 60.0,
        "solved": solved,
        "scores": {"functional": 1.0 if solved else 0.0, "total": 90.0 if solved else 20.0},
        "finished": True,
        **summary,
    }
    (path / "summary.json").write_text(json.dumps(body))
    events: list[dict[str, Any]] = [
        {
            "step": 1,
            "ts": "2026-12-01T10:00:00+00:00",
            "type": "llm_response",
            "data": {"content": said},
        }
    ]
    for n, (command, output, code) in enumerate(
        commands or [("sed -i s/a/b/ app.py", "", 0), ("pytest -q", "3 passed in 0.1s", 0)], 2
    ):
        call = {"id": f"c{n}", "tool": "bash", "args": {"command": command}}
        done = {
            "id": f"c{n}",
            "tool": "bash",
            "result": {"ok": code == 0, "output": output, "exit_code": code},
        }
        events.append(
            {"step": n, "ts": f"2026-12-01T10:00:{n:02d}+00:00", "type": "tool_call", "data": call}
        )
        events.append(
            {
                "step": n,
                "ts": f"2026-12-01T10:00:{n:02d}+00:00",
                "type": "tool_observation",
                "data": done,
            }
        )
    (path / "trace.jsonl").write_text("\n".join(map(json.dumps, events)) + "\n")
    (path / "final.patch").write_text(
        "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-a\n+b\n"
    )
    return path


def harbor_trial(
    root: Path, name: str, task_dir: Path, *, reward: float, agent: str = "codex"
) -> Path:
    """A Harbor trial with an ATIF trajectory."""
    path = root / f"{task_dir.name}__{name}"
    (path / "agent").mkdir(parents=True)
    body = {
        "task_name": task_dir.name,
        "trial_name": path.name,
        "config": {"task": {"path": str(task_dir)}, "agent": {"name": agent}},
        "agent_info": {
            "name": agent,
            "version": "1.0",
            "model_info": {"name": "two", "provider": "acme"},
        },
        "verifier_result": {"rewards": {"reward": reward}},
        "started_at": "2026-12-01T10:00:00Z",
        "agent_execution": {
            "started_at": "2026-12-01T10:00:00Z",
            "finished_at": "2026-12-01T10:01:00Z",
        },
    }
    (path / "result.json").write_text(json.dumps(body))
    call = {"tool_call_id": "t1", "function_name": "Bash", "arguments": {"command": "make test"}}
    steps = [
        {"step_id": 1, "source": "user", "message": "do it"},
        {
            "step_id": 2,
            "source": "agent",
            "message": "Running the tests.",
            "tool_calls": [call],
            "observation": {"results": [{"source_call_id": "t1", "content": "2 failed"}]},
        },
    ]
    (path / "agent" / "trajectory.json").write_text(
        json.dumps({"schema_version": "ATIF-v1.6", "steps": steps})
    )
    return path
