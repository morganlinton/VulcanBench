"""The three Codex traces exporters (GPT-6.1 Terra, GPT-6.2 Sol, GPT-6.2 Astra): both modes."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from harness.agent import tool_calls
from scripts import (
    export_gpt61terra_redacted_traces,
    export_gpt62astra_redacted_traces,
    export_gpt62sol_redacted_traces,
)
from scripts.traces_content import WITHHELD, HostScrub

EXPORTERS = [
    export_gpt61terra_redacted_traces,
    export_gpt62sol_redacted_traces,
    export_gpt62astra_redacted_traces,
]
START = datetime(2026, 11, 23, 4, 0, 0, tzinfo=UTC)
TMP = "/private/var/folders/8c/l0jw07rj1l90scrh6fbl1m_w0000gn/T"
WORKSPACE = f"{TMP}/vulcanbench-legacy-demo-1a2b3c4d-abcd1234/workspace"
SESSION = "01a206a2-3811-7200-b91f-74b9ac787dc5"
MESSAGE = "I will read SECRET-PROSE in " + WORKSPACE
LISTING = "total 8\n-rw-r--r--@ 1 vulcanbench  staff  526 Nov 22 20:20 README.md\n"
CONTENT = (
    "SECRET-PROSE",
    "SECRET-COMMAND",
    "README.md",
    "legacy/run",
    WORKSPACE,
    "vulcanbench  staff",
)


def _run(tmp_path: Path, unfinished: bool = False) -> Path:
    """One Codex run: a message, a command, a host listing, a file change, a closing message."""
    run = tmp_path / "high" / "legacy-demo-1a2b3c4d"
    run.mkdir(parents=True)
    items = [
        {"id": "item_0", "type": "agent_message", "text": MESSAGE},
        {
            "id": "item_1",
            "type": "command_execution",
            "command": f"/bin/zsh -lc 'ls -l {WORKSPACE}/legacy # SECRET-COMMAND'",
            "aggregated_output": LISTING,
            "exit_code": 0,
            "status": "completed",
        },
        {
            "id": "item_2",
            "type": "command_execution",
            "command": "/bin/zsh -lc 'ls -la /private/tmp'",
            "aggregated_output": "bc-check.py\nsomeone-elses-file\n",
            "exit_code": 0,
            "status": "completed",
        },
        {
            "id": "item_3",
            "type": "file_change",
            "changes": [{"path": f"{WORKSPACE}/demo.py", "kind": "update"}],
            "status": "completed",
        },
        {"id": "item_4", "type": "agent_message", "text": "Done."},
    ]
    stream: list[dict] = [
        {"type": "thread.started", "thread_id": SESSION},
        {"type": "turn.started"},
    ]
    trace: list[dict] = [
        {
            "ts": START.isoformat(),
            "type": "cli_agent_start",
            "data": {"argv": ["codex", "exec", "--json", "--cd", WORKSPACE, "<prompt via stdin>"]},
        }
    ]
    for n, item in enumerate(items, 1):
        at = START + timedelta(seconds=10 * n)
        if item["type"] == "agent_message":
            trace.append(
                {"ts": at.isoformat(), "type": "llm_response", "data": {"content": item["text"]}}
            )
        else:
            began = {**item, "status": "in_progress"}
            stream.append({"type": "item.started", "item": began})
            trace.append(
                {
                    "ts": (at - timedelta(seconds=2)).isoformat(),
                    "type": "tool_call",
                    "data": {"tool": item["type"], "id": item["id"]},
                }
            )
            trace.append(
                {
                    "ts": at.isoformat(),
                    "type": "tool_observation",
                    "data": {"tool": item["type"], "id": item["id"]},
                }
            )
        stream.append({"type": "item.completed", "item": item})
    if unfinished:
        hung = {
            "id": "item_9",
            "type": "command_execution",
            "command": "sleep 999",
            "status": "in_progress",
        }
        stream.append({"type": "item.started", "item": hung})
        trace.append(
            {
                "ts": (START + timedelta(seconds=90)).isoformat(),
                "type": "tool_call",
                "data": {"tool": "command_execution", "id": "item_9"},
            }
        )
    usage = {
        "input_tokens": 100,
        "cached_input_tokens": 40,
        "output_tokens": 20,
        "reasoning_output_tokens": 5,
    }
    stream.append({"type": "turn.completed", "usage": usage})
    (run / "cli-agent-stream.jsonl").write_text("".join(json.dumps(x) + "\n" for x in stream))
    (run / "trace.jsonl").write_text("".join(json.dumps(x) + "\n" for x in trace))
    tool_calls.save(run, tool_calls.extract(run, "codex"))
    return run


def _scrub() -> HostScrub:
    return HostScrub(
        paths=[(WORKSPACE, "/workspace")],
        ids={SESSION: "<session>"},
        accounts={"vulcanbench"},
        host_tmpdir=True,
    )


@pytest.mark.parametrize("exporter", EXPORTERS)
def test_default_mode_keeps_shape_and_drops_content(exporter, tmp_path: Path) -> None:
    events, totals = exporter.session_events(_run(tmp_path))
    assert [e["event"] for e in events] == [
        "agent_message",
        "command",
        "tool_call",
        "command",
        "tool_call",
        "file_change",
        "tool_call",
        "agent_message",
    ]
    assert events[0] == {"event": "agent_message", "t_ms": 10000, "chars": len(MESSAGE)}
    assert events[1]["output_chars"] == len(LISTING)
    assert totals["commands"] == 2 and totals["tool_calls"] == 3
    body = json.dumps(events)
    assert not any(secret in body for secret in CONTENT)
    for event in events:
        assert set(event) - {"event"} == exporter.EVENT_KEYS[event["event"]]


@pytest.mark.parametrize("exporter", EXPORTERS)
def test_content_mode_carries_text_inputs_and_outputs(exporter, tmp_path: Path) -> None:
    scrub = _scrub()
    events, _ = exporter.session_events(_run(tmp_path), scrub)
    assert events[0]["text"] == "I will read SECRET-PROSE in /workspace"
    listing, host, change = (e for e in events if e["event"] == "tool_call")
    assert listing["input"] == {
        "command": "/bin/zsh -lc 'ls -l /workspace/legacy # SECRET-COMMAND'"
    }
    assert listing["output"] == LISTING.replace("vulcanbench  staff", "user  staff")
    # The command that listed the host's shared /tmp keeps its input and loses its output.
    assert host["input"] == {"command": "/bin/zsh -lc 'ls -la /private/tmp'"}
    assert host["output"] == WITHHELD and scrub.withheld == 1
    # Codex records which files a patch touched, not the patch.
    assert change["input"] == {"changes": [{"path": "/workspace/demo.py", "kind": "update"}]}
    assert change["output"] is None
    # The structure-only fields are the same as without content.
    plain, _ = exporter.session_events(_run(tmp_path / "again"))
    extra = exporter.CONTENT_KEYS
    stripped = [
        {k: v for k, v in e.items() if k not in extra.get(e["event"], set())} for e in events
    ]
    assert stripped == plain
    assert scrub.leaked(json.dumps(events)) is None


def test_content_mode_marks_the_command_that_never_finished(tmp_path: Path, monkeypatch) -> None:
    exporter = export_gpt62astra_redacted_traces
    monkeypatch.setattr(exporter, "UNFINISHED", {("high", "legacy-demo"): 1})
    events, _ = exporter.session_events(_run(tmp_path, unfinished=True), _scrub())
    last = events[-1]
    assert (last["event"], last["status"], last["t_end_ms"]) == ("tool_call", "unknown", None)
    assert last["input"] == {"command": "sleep 999"} and last["output"] is None


def _export(exporter, tmp_path: Path, events: list[dict], content: bool) -> Path:
    out = tmp_path / "out"
    (out / "traces" / "high").mkdir(parents=True)
    header = dict.fromkeys(exporter.HEADER_KEYS, "x") | {"canary": exporter.CANARY}
    if content:
        header["task_prompt"] = "# Issue\n\nFix it."
    result = {"event": "result", **dict.fromkeys(exporter.EVENT_KEYS["result"], 0)}
    if content:
        result["final_patch"] = "diff --git a/demo.py b/demo.py\n"
    lines = [header, *events, result]
    (out / "traces" / "high" / "legacy-demo.jsonl").write_text(
        "".join(json.dumps(x) + "\n" for x in lines)
    )
    (out / "README.md").write_text(f"<!-- {exporter.CANARY} -->\n")
    return out


@pytest.mark.parametrize("exporter", EXPORTERS)
def test_self_check_in_both_modes(exporter, tmp_path: Path) -> None:
    plain, _ = exporter.session_events(_run(tmp_path / "a"))
    exporter.self_check(_export(exporter, tmp_path / "plain", plain, content=False))
    full, _ = exporter.session_events(_run(tmp_path / "b"), _scrub())
    exporter.self_check(_export(exporter, tmp_path / "full", full, content=True), content=True)
    # Content in a structure-only export is refused, whichever way it got there.
    with pytest.raises(SystemExit, match=r"fields|a path or username"):
        exporter.self_check(_export(exporter, tmp_path / "mixed", full, content=False))
    # A host detail that slipped past the rewrite is refused in a full-content export.
    leaky = [dict(e) for e in full]
    leaky[0]["text"] = f"see {TMP}/other"
    with pytest.raises(SystemExit, match="a host path"):
        exporter.self_check(_export(exporter, tmp_path / "leak", leaky, content=True), content=True)
    named = [dict(e) for e in full]
    named[0]["text"] = "Darwin Morgans-MacBook-Pro-2.local 27.0.0"
    with pytest.raises(SystemExit, match="a host name"):
        exporter.self_check(_export(exporter, tmp_path / "name", named, content=True), content=True)
