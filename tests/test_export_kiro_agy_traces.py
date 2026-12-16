"""The Amazon Ergo (Kiro CLI) and Gemini 4 Neon (Antigravity CLI) traces exporters: both modes."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from harness.agent import tool_calls
from scripts import export_ergo_redacted_traces as ergo
from scripts import export_gemini4neon_redacted_traces as neon
from scripts.traces_content import WITHHELD

START = datetime(2026, 12, 6, 10, 0, 0, tzinfo=UTC)
TMP = "/private/var/folders/8c/l0jw07rj1l90scrh6fbl1m_w0000gn/T"
WORKSPACE = f"{TMP}/vulcanbench-legacy-demo-1a2b3c4d-abcd1234/workspace"
SCRATCH = f"{TMP}/vb-agent-session-abcd1234"
ARGV = ["/usr/bin/sandbox-exec", "-f", f"{SCRATCH}/boundary.sb", "agent"]
SESSION = "7b1e2c3d-4f5a-4b6c-9d7e-8f9a0b1c2d3e"
LISTING = "total 8\n-rw-r--r--@ 1 vulcanbench  staff  526 Dec  6 02:00 README.md\n"
CONTENT = (
    "SECRET-PROMPT",
    "SECRET-REASONING",
    "SECRET-SAID",
    "SECRET-COMMAND",
    "SECRET-FINAL",
    "README.md",
    WORKSPACE,
    "vulcanbench  staff",
    SESSION,
)
VENDOR = ("VENDOR-SYSTEM-TEXT", "VENDOR-NOTE")


def _at(seconds: float) -> datetime:
    return START + timedelta(seconds=seconds)


def _by(events: list[dict], name: str) -> list[dict]:
    return [e for e in events if e["event"] == name]


def _write_trace(module, out: Path, events: list[dict], content: bool) -> None:
    """One trace, README and all, the way the exporter lays an export out."""
    header = dict.fromkeys(module.HEADER_KEYS, "x") | {"canary": module.CANARY}
    result = {"event": "result", **dict.fromkeys(module.EVENT_KEYS["result"], 0)}
    if content:
        header["task_prompt"] = "# Issue\n\nFix it."
        result["final_patch"] = "diff --git a/demo.py b/demo.py\n"
    (out / "traces/high").mkdir(parents=True)
    (out / "traces/high/legacy-demo.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in [header, *events, result])
    )
    (out / "README.md").write_text(f"<!-- {module.CANARY} -->\n")


# --- Kiro CLI ---------------------------------------------------------------------


def _kiro_run(tmp_path: Path) -> Path:
    """One Kiro session: two responses, a workspace listing, a host listing, a closing message."""
    run = tmp_path / "default" / "legacy-demo-1a2b3c4d"
    (run / "kiro-session").mkdir(parents=True)

    def row(seconds: float, **payload: object) -> dict:
        return {"timestamp": _at(seconds).isoformat(), "payload": payload}

    def meta(seconds: float, key: str, value: dict) -> dict:
        return row(seconds, type="session_metadata", key=key, value=value)

    def call(seconds: float, call_id: str, response: str, command: str) -> dict:
        return row(
            seconds,
            type="tool_call",
            toolCallId=call_id,
            toolName="execute_bash",
            args={"command": command},
            responseMessageId=response,
        )

    def returned(seconds: float, call_id: str, text: str) -> dict:
        body = text + "\nExit Code: 0"
        return row(seconds, type="tool_result", toolCallId=call_id, content=body, success=True)

    rows = [
        row(0, type="session_start", content="VENDOR-SYSTEM-TEXT"),
        row(0, type="turn_start"),
        row(0, type="user", content=f"Write temporary files in {SCRATCH}/tmp.\n\nSECRET-PROMPT"),
        meta(0, "creditSplit", {"main": 0}),
        row(
            5, type="assistant", content="SECRET-REASONING in " + WORKSPACE, responseMessageId="r1"
        ),
        call(5, "t1", "r1", f"ls -l {WORKSPACE} # SECRET-COMMAND"),
        meta(6, "creditSplit", {"main": 0.4}),
        meta(6, "contextUsage", {"usagePercentage": 10}),
        returned(7, "t1", LISTING),
        row(8, type="agent_note", content="VENDOR-NOTE"),
        call(10, "t2", "r2", "ls -la /private/tmp"),
        meta(11, "creditSplit", {"main": 0.9}),
        meta(11, "contextUsage", {"usagePercentage": 12}),
        returned(12, "t2", "bc-check.py\nsomeone-elses-file"),
        row(13, type="assistant", content="SECRET-SAID: done."),
        row(14, type="user", content="A note Kiro added itself."),
    ]
    (run / "kiro-session/messages.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (run / "kiro-session/session.json").write_text(
        json.dumps({"id": SESSION, "workspacePaths": [WORKSPACE]})
    )
    finished = {
        "type": "runFinished",
        "vb_received_at": _at(15).timestamp(),
        "data": {
            "finalTextTruncated": False,
            "stopReason": "end_turn",
            "finalText": "SECRET-FINAL in " + WORKSPACE,
        },
    }
    (run / "cli-agent-stream.jsonl").write_text(json.dumps(finished) + "\n")
    tool_calls.save(run, tool_calls.extract(run, "kiro"))
    return run


def test_kiro_default_mode_keeps_shape_only(tmp_path: Path) -> None:
    run = _kiro_run(tmp_path)
    events, totals = ergo.session_events(run, START, 2, 0.9)
    body = json.dumps(events)
    assert not any(secret in body for secret in (*CONTENT, *VENDOR))
    assert [e["event"] for e in events] == [
        "model_response",
        "tool_call",
        "model_response",
        "tool_call",
        "final_report",
    ]
    assert all(set(e) - {"event"} == ergo.EVENT_KEYS[e["event"]] for e in events)
    assert (totals["model_responses"], totals["tool_calls"]) == (2, 2)
    _write_trace(ergo, tmp_path / "out", events, content=False)
    ergo.self_check(tmp_path / "out")


def test_kiro_content_mode_carries_text_and_withholds_a_host_listing(tmp_path: Path) -> None:
    run = _kiro_run(tmp_path)
    scrub = ergo.run_scrub(run, ARGV)
    events, totals = ergo.session_events(run, START, 2, 0.9, scrub)
    body = json.dumps(events)
    assert scrub.leaked(body) is None
    # Kiro's own system text and notes are never read.
    assert not any(text in body for text in VENDOR)
    assert _by(events, "model_response")[0]["reasoning"] == ["SECRET-REASONING in /workspace"]
    calls = _by(events, "tool_call")
    assert calls[0]["input"] == {"command": "ls -l /workspace # SECRET-COMMAND"}
    assert calls[0]["output"].startswith(LISTING.replace("vulcanbench", "user"))
    assert calls[1]["input"] == {"command": "ls -la /private/tmp"}
    assert calls[1]["output"] == WITHHELD
    assert scrub.withheld == 1
    assert _by(events, "assistant_message")[0]["text"] == "SECRET-SAID: done."
    # The first prompt is the task and goes in the header; a later one is Kiro's own.
    assert [m["text"] for m in _by(events, "harness_message")] == ["A note Kiro added itself."]
    assert _by(events, "final_report")[0]["text"] == "SECRET-FINAL in /workspace"
    prompt = scrub.text(ergo.read_content(run).prompts[0][1])
    assert prompt == "Write temporary files in /scratch/tmp.\n\nSECRET-PROMPT"
    # The structure is the same in both modes.
    assert totals == ergo.session_events(run, START, 2, 0.9)[1]
    _write_trace(ergo, tmp_path / "out", events, content=True)
    ergo.self_check(tmp_path / "out", content=True)
    with pytest.raises(SystemExit):
        ergo.self_check(tmp_path / "out")


def test_kiro_self_check_refuses_a_host_detail_in_content(tmp_path: Path) -> None:
    run = _kiro_run(tmp_path)
    events, _ = ergo.session_events(run, START, 2, 0.9, ergo.run_scrub(run, ARGV))
    _by(events, "final_report")[0]["text"] = "see /Users/vulcanbench/notes.txt"
    _write_trace(ergo, tmp_path / "out", events, content=True)
    with pytest.raises(SystemExit, match="contains"):
        ergo.self_check(tmp_path / "out", content=True)


def test_kiro_readme_is_unchanged_without_content() -> None:
    assert ergo.readme(content=False) == ergo.README
    full = ergo.readme(content=True, withheld=2, harness_messages=1)
    assert "`final_patch`" in full and chr(0x2014) not in full and chr(0x2013) not in full


# --- Antigravity CLI --------------------------------------------------------------


def _agy_run(tmp_path: Path) -> Path:
    """One Antigravity session: a response, a command, a file read, a host listing, a report."""
    run = tmp_path / "high" / "legacy-demo-1a2b3c4d"
    logs = run / "agy-session/brain/.system_generated/logs"
    logs.mkdir(parents=True)
    usage = {
        "input_tokens": 100,
        "cache_read_tokens": 40,
        "output_tokens": 20,
        "thinking_tokens": 5,
    }

    def step(seconds: float, **update: object) -> dict:
        return {
            "event": "step_update",
            "vb_received_at": _at(seconds).timestamp(),
            "step_update": update,
        }

    def tool(seconds: float, index: int, name: str, state: str, **info: object) -> dict:
        return step(
            seconds,
            step_index=index,
            step_type="tool",
            tool_name=name,
            state=state,
            duration_seconds=1.0,
            tool_info={"name": name, **info},
        )

    listing = LISTING + "Command exited with code 0"
    stream = [
        {
            "event": "init",
            "conversation_id": SESSION,
            "vb_received_at": _at(0).timestamp(),
            "init": {"cwd": WORKSPACE},
        },
        step(
            1, step_index=1, step_type="agent_response", state="ACTIVE", text_delta="SECRET-SAID "
        ),
        step(
            2,
            step_index=1,
            step_type="agent_response",
            state="DONE",
            text_delta="in " + WORKSPACE,
            duration_seconds=2.0,
            usage=usage,
        ),
        tool(3, 2, "run_command", "ACTIVE", parameters={"CommandLine": f"ls -l {WORKSPACE}"}),
        tool(
            4,
            2,
            "run_command",
            "DONE",
            parameters={"CommandLine": f"ls -l {WORKSPACE} # SECRET-COMMAND"},
            output=listing,
        ),
        tool(5, 3, "read_file", "ACTIVE", parameters={"Path": f"{WORKSPACE}/README.md"}),
        tool(6, 3, "read_file", "DONE", parameters={"Path": f"{WORKSPACE}/README.md"}),
        tool(7, 4, "run_command", "ACTIVE", parameters={"CommandLine": "ls -la /private/tmp"}),
        tool(
            8,
            4,
            "run_command",
            "DONE",
            parameters={"CommandLine": "ls -la /private/tmp"},
            output="bc-check.py\nsomeone-elses-file\nCommand exited with code 0",
        ),
        {
            "event": "result",
            "vb_received_at": _at(9).timestamp(),
            "result": {
                "status": "SUCCESS",
                "usage": usage,
                "response": "SECRET-FINAL in " + WORKSPACE,
            },
        },
    ]
    (run / "cli-agent-stream.jsonl").write_text("".join(json.dumps(e) + "\n" for e in stream))
    # A file step's summary is saved beside the session, not sent on the stream.
    saved = run / neon.STEP_OUTPUT.format(step=3)
    saved.parent.mkdir(parents=True)
    saved.write_text(f"Read {WORKSPACE}/README.md (12 lines)")
    opening = {
        "type": "USER_INPUT",
        "content": "<ADDITIONAL_METADATA>VENDOR-NOTE</ADDITIONAL_METADATA>\n"
        f"<USER_REQUEST>\nUse {SCRATCH}/tmp.\n\nSECRET-PROMPT\n</USER_REQUEST>",
    }
    (logs / "transcript_full.jsonl").write_text(json.dumps(opening) + '\n{"type": "cut off he')
    tool_calls.save(run, tool_calls.extract(run, "agy"))
    return run


def test_agy_default_mode_keeps_shape_only(tmp_path: Path) -> None:
    run = _agy_run(tmp_path)
    events, totals = neon.session_events(run, START)
    body = json.dumps(events)
    assert not any(secret in body for secret in (*CONTENT, *VENDOR))
    assert [e["event"] for e in events] == [
        "model_response",
        "tool_call",
        "tool_call",
        "tool_call",
        "final_report",
    ]
    assert all(set(e) - {"event"} == neon.EVENT_KEYS[e["event"]] for e in events)
    assert totals["tokens"] == {"input": 100, "cached": 40, "output": 20, "thinking": 5}
    _write_trace(neon, tmp_path / "out", events, content=False)
    neon.self_check(tmp_path / "out")


def test_agy_content_mode_carries_text_and_withholds_a_host_listing(tmp_path: Path) -> None:
    run = _agy_run(tmp_path)
    scrub = neon.run_scrub(run, ARGV)
    events, totals = neon.session_events(run, START, scrub)
    assert scrub.leaked(json.dumps(events)) is None
    # A response's text is the pieces the stream sent, joined.
    assert _by(events, "model_response")[0]["text"] == "SECRET-SAID in /workspace"
    command, read, host = _by(events, "tool_call")
    assert command["input"] == {"CommandLine": "ls -l /workspace # SECRET-COMMAND"}
    assert command["output"].startswith(LISTING.replace("vulcanbench", "user"))
    assert read["input"] == {"Path": "/workspace/README.md"}
    assert read["output"] == "Read /workspace/README.md (12 lines)"
    assert host["input"] == {"CommandLine": "ls -la /private/tmp"}
    assert host["output"] == WITHHELD
    assert scrub.withheld == 1
    assert _by(events, "final_report")[0]["text"] == "SECRET-FINAL in /workspace"
    assert totals == neon.session_events(run, START)[1]
    _write_trace(neon, tmp_path / "out", events, content=True)
    neon.self_check(tmp_path / "out", content=True)
    with pytest.raises(SystemExit):
        neon.self_check(tmp_path / "out")


def test_agy_prompt_is_the_user_request_without_antigravity_notes(tmp_path: Path) -> None:
    run = _agy_run(tmp_path)
    prompt = neon.run_scrub(run, ARGV).text(neon.task_prompt(run))
    assert prompt == "Use /scratch/tmp.\n\nSECRET-PROMPT"
    assert "VENDOR-NOTE" not in prompt


def test_agy_readme_is_unchanged_without_content() -> None:
    assert neon.readme(content=False) == neon.README
    full = neon.readme(content=True, withheld=1)
    assert "`final_patch`" in full and chr(0x2014) not in full and chr(0x2013) not in full
