"""The Claude Code traces exporters (Fable 5.2, Sonnet 5.5, Haiku 5.5, Opus 5.5): both modes."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness.agent import tool_calls
from scripts import (
    export_fable52_redacted_traces,
    export_haiku55_redacted_traces,
    export_opus55_redacted_traces,
    export_sonnet55_redacted_traces,
    traces_content,
)
from scripts.traces_content import WITHHELD, claude_scrub

OLDER = [
    export_sonnet55_redacted_traces,
    export_haiku55_redacted_traces,
    export_opus55_redacted_traces,
]
TMP = "/private/var/folders/8c/l0jw07rj1l90scrh6fbl1m_w0000gn/T"
WORKSPACE = f"{TMP}/vulcanbench-legacy-demo-1a2b3c4d-abcd1234/workspace"
SESSION = "5f0c1d2e-3a4b-4c5d-8e6f-7a8b9c0d1e2f"
LISTING = "total 8\n-rw-r--r--@ 1 vulcanbench  staff  526 Nov 22 20:20 README.md\n"
RESUME = "Your response above was cut off mid-stream. Continue from where it stopped."
CONTENT = (
    "SECRET-THOUGHT",
    "SECRET-PROSE",
    "SECRET-COMMAND",
    "SECRET-FINAL",
    "README.md",
    WORKSPACE,
    "vulcanbench  staff",
    SESSION,
)


def _stream(run: Path, model: str) -> Path:
    """One Claude Code session: thinking, prose, a workspace listing, a host listing, a resume."""
    usage = {
        "input_tokens": 100,
        "cache_read_input_tokens": 40,
        "cache_creation_input_tokens": 10,
        "output_tokens": 20,
    }

    def assistant(*blocks: dict) -> dict:
        return {
            "type": "assistant",
            "session_id": SESSION,
            "message": {"model": model, "content": list(blocks)},
        }

    def result(call: str, text: str) -> dict:
        block = {"type": "tool_result", "tool_use_id": call, "content": text}
        return {"type": "user", "session_id": SESSION, "message": {"content": [block]}}

    records = [
        {
            "type": "system",
            "subtype": "init",
            "cwd": WORKSPACE,
            "session_id": SESSION,
            "model": model,
            "claude_code_version": "2.1.0",
            "permissionMode": "bypassPermissions",
            "tools": ["Read", "Bash"],
        },
        assistant(
            {"type": "thinking", "thinking": "SECRET-THOUGHT about " + WORKSPACE},
            {"type": "thinking", "thinking": ""},
            {"type": "text", "text": "SECRET-PROSE: I will list " + WORKSPACE},
            {
                "type": "tool_use",
                "id": "toolu_1",
                "name": "Bash",
                "input": {"command": f"ls -l {WORKSPACE} # SECRET-COMMAND"},
            },
        ),
        result("toolu_1", LISTING),
        assistant(
            {
                "type": "tool_use",
                "id": "toolu_2",
                "name": "Bash",
                "input": {"command": "ls -la /private/tmp"},
            }
        ),
        result("toolu_2", "bc-check.py\nsomeone-elses-file\n"),
        {
            "type": "user",
            "session_id": SESSION,
            "message": {"content": [{"type": "text", "text": RESUME}]},
        },
        assistant({"type": "text", "text": "Done."}),
        {
            "type": "result",
            "session_id": SESSION,
            "stop_reason": "end_turn",
            "num_turns": 3,
            "duration_ms": 9000,
            "total_cost_usd": 0.5,
            "usage": usage,
            "result": "SECRET-FINAL in " + WORKSPACE,
            "modelUsage": {model: {"inputTokens": 100, "outputTokens": 20, "costUSD": 0.5}},
        },
    ]
    run.mkdir(parents=True)
    stream = run / "cli-agent-stream.jsonl"
    stream.write_text("".join(json.dumps(r) + "\n" for r in records) + "not json\n")
    return stream


def _by(events: list[dict], name: str) -> list[dict]:
    return [e for e in events if e["event"] == name]


def test_scrub_reads_the_workspace_and_session_from_the_stream(tmp_path: Path) -> None:
    scrub = claude_scrub(_stream(tmp_path / "run", "claude-sonnet-5-5"))
    slug = "-private-var-folders-8c-l0jw07rj1l90scrh6fbl1m-w0000gn-T-vulcanbench-legacy-demo"
    assert scrub.text(f"cat {WORKSPACE}/demo.py") == "cat /workspace/demo.py"
    assert scrub.text(f"session {SESSION}") == "session <session>"
    assert scrub.text(f"~/.claude/projects/{slug}-1a2b3c4d-abcd1234-workspace/x.txt") == (
        "~/.claude/projects/-workspace/x.txt"
    )


@pytest.mark.parametrize("exporter", OLDER)
def test_older_exporters_keep_shape_only_by_default(exporter, tmp_path: Path) -> None:
    stream = _stream(tmp_path / "run", "claude-sonnet-5-5")
    events, replies, tools, stops, _ = exporter.redact(stream)
    body = json.dumps(events)
    assert not any(secret in body for secret in CONTENT)
    assert [e["event"] for e in events] == [
        "init",
        "assistant_text",
        "tool_call",
        "tool_result",
        "tool_call",
        "tool_result",
        "task_prompt",
        "assistant_text",
        "result",
    ]
    assert _by(events, "tool_call")[0] == {
        "event": "tool_call",
        "model": "claude-sonnet-5-5",
        "tool": "Bash",
    }
    assert set(_by(events, "tool_result")[0]) == {"event", "is_error", "output_chars"}
    assert "final_message" not in events[-1]
    assert (sum(replies.values()), dict(tools), stops) == (3, {"Bash": 2}, 0)


@pytest.mark.parametrize("exporter", OLDER)
def test_older_exporters_carry_content_with_host_details_rewritten(
    exporter, tmp_path: Path
) -> None:
    stream = _stream(tmp_path / "run", "claude-sonnet-5-5")
    scrub = claude_scrub(stream)
    events, *_ = exporter.redact(stream, scrub)
    assert scrub.leaked(json.dumps(events)) is None
    thinking = _by(events, "thinking")
    assert [t["text"] for t in thinking] == ["SECRET-THOUGHT about /workspace"]
    assert _by(events, "assistant_text")[0]["text"] == "SECRET-PROSE: I will list /workspace"
    calls, results = _by(events, "tool_call"), _by(events, "tool_result")
    assert calls[0]["input"] == {"command": "ls -l /workspace # SECRET-COMMAND"}
    assert results[0]["output"] == LISTING.replace("vulcanbench", "user")
    # A listing of the host's shared temporary directory keeps its input and loses its output.
    assert calls[1]["input"] == {"command": "ls -la /private/tmp"}
    assert results[1]["output"] == WITHHELD
    assert scrub.withheld == 1
    # Claude Code's own message is named as such, never as the task prompt.
    assert not _by(events, "task_prompt")
    assert _by(events, "harness_message") == [
        {"event": "harness_message", "chars": len(RESUME), "text": RESUME}
    ]
    assert events[-1]["final_message"] == "SECRET-FINAL in /workspace"


def _fable_run(tmp_path: Path) -> Path:
    run = tmp_path / "high" / "legacy-demo-1a2b3c4d"
    _stream(run, export_fable52_redacted_traces.MODEL)
    tool_calls.save(run, tool_calls.extract(run, "claude-code"))
    return run


def test_fable_keeps_shape_only_by_default(tmp_path: Path) -> None:
    run = _fable_run(tmp_path)
    events, totals = export_fable52_redacted_traces.redact(run, "2026-11-12T00:00:00+00:00")
    body = json.dumps(events)
    assert not any(secret in body for secret in CONTENT)
    assert not _by(events, "harness_message")
    assert set(_by(events, "thinking")[0]) == {"event", "model", "chars"}
    assert all("input" not in e and "output" not in e for e in _by(events, "tool_call"))
    assert (totals["tool_calls"], totals["replies"], totals["thinking_blocks"]) == (2, 3, 1)


def test_fable_carries_content_with_host_details_rewritten(tmp_path: Path) -> None:
    run = _fable_run(tmp_path)
    scrub = claude_scrub(run / "cli-agent-stream.jsonl")
    events, totals = export_fable52_redacted_traces.redact(run, "2026-11-12T00:00:00+00:00", scrub)
    assert scrub.leaked(json.dumps(events)) is None
    assert _by(events, "thinking")[0]["text"] == "SECRET-THOUGHT about /workspace"
    calls = _by(events, "tool_call")
    assert calls[0]["input"] == {"command": "ls -l /workspace # SECRET-COMMAND"}
    assert calls[0]["output"] == LISTING.replace("vulcanbench", "user")
    assert calls[1]["output"] == WITHHELD
    assert _by(events, "harness_message")[0]["text"] == RESUME
    # The structure fields are the same in both modes.
    plain, plain_totals = export_fable52_redacted_traces.redact(run, "2026-11-12T00:00:00+00:00")
    assert totals == plain_totals
    assert [e["event"] for e in events if e["event"] != "harness_message"] == [
        e["event"] for e in plain
    ]


def test_fable_readme_is_unchanged_without_content() -> None:
    exporter = export_fable52_redacted_traces
    assert exporter.readme(content=False) == exporter.README
    full = exporter.readme(content=True, withheld=7, harness_messages=2)
    assert "`final_patch`" in full and "The output of 7 tool calls" in full
    assert chr(0x2014) not in full and chr(0x2013) not in full


def test_a_run_with_no_recorded_commit_is_dated_by_its_issue(monkeypatch) -> None:
    """Runs from before the harness recorded its commit: the issue must predate the run, unchanged."""
    issue = "# Issue\n\nMake the rewrite match the binary.\n"

    def git(argv: list[str], **_: object) -> SimpleNamespace:
        if "log" in argv:
            return SimpleNamespace(returncode=0, stdout="abc123 2026-09-13T10:00:00+00:00\n")
        assert argv[-1].startswith("abc123:")
        return SimpleNamespace(returncode=0, stdout=issue)

    monkeypatch.setattr(traces_content.subprocess, "run", git)
    older = traces_content._issue_older_than
    assert older("legacy-demo", "2026-10-01T00:00:00+00:00", issue)
    # A run that began before the issue was last committed cannot have seen this text.
    assert not older("legacy-demo", "2026-09-01T00:00:00+00:00", issue)
    assert not older("legacy-demo", "2026-10-01T00:00:00+00:00", issue + "changed since")
    assert not older("legacy-demo", None, issue)
