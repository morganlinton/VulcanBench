"""Reflection Beam traces exporter: structure from the run records, content from Mirror's databases."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import export_beam_redacted_traces as exporter
from scripts.traces_content import WITHHELD

TMP = "/private/var/folders/8c/l0jw07rj1l90scrh6fbl1m_w0000gn/T"
WORKSPACE = f"{TMP}/vulcanbench-legacy-demo-1a2b3c4d-abcd1234/workspace"
SCRATCH = f"{TMP}/vb-mirror-session-abcd1234"
SESSION = "334901c73c5241189a7efb095a143bdd"
LISTING = "total 8\n-rw-r--r--@ 1 vulcanbench  staff  526 Oct 23 22:41 README.md\n"
USAGE = {"prompt": 100, "completion": 20, "cached": 40, "cache_write": 0}
CONTENT = (
    "SECRET-PROMPT",
    "SECRET-REASONING",
    "SECRET-COMMAND",
    "SECRET-FINAL",
    "README.md",
    WORKSPACE,
    "vulcanbench  staff",
)


def _records() -> list[dict]:
    """One Mirror session as its database holds it: two tool calls, a failed request, an answer."""

    def assistant(n: int, text: str, call: tuple[str, str] | None = None) -> dict:
        calls = (
            [{"id": call[0], "name": "bash", "arguments": json.dumps({"command": call[1]})}]
            if call
            else []
        )
        return {
            "id": f"a{n}",
            "role": "assistant",
            "model": exporter.MODEL,
            "effort": "high",
            "usage": USAGE,
            "text": text,
            "reasoning": f"SECRET-REASONING {n}",
            "tool_calls": calls,
            "success": True,
        }

    def approval(n: int, call: str, outcome: str, source: str) -> dict:
        return {
            "id": f"a{n}",
            "tool_approval": {
                "call_id": call,
                "tool_name": "bash",
                "outcome": f"TOOL_APPROVAL_OUTCOME_{outcome}",
                "source": f"APPROVAL_SOURCE_{source}",
            },
        }

    def tool(n: int, call: str, result: str) -> dict:
        return {
            "id": f"a{n}",
            "role": "tool",
            "tool_call_id": call,
            "tool_name": "bash",
            "result": result,
            "display": "the command, as Mirror showed it",
            "success": True,
            "metadata": {
                "exit_code": 0,
                "tool_duration_seconds": 0.02,
                "touched": [{"path": f"{WORKSPACE}/demo.py", "kind": "TOUCHED_KIND_READ"}],
            },
        }

    rows = [
        {"id": "a1", "context_window": {"system_prompt": "", "metadata": {}}},
        {
            "id": "a2",
            "role": "user",
            "text": f"Use {SCRATCH}/tmp.\n\nSECRET-PROMPT",
            "success": True,
        },
        assistant(3, "", ("call-1", f"ls -l {WORKSPACE} # SECRET-COMMAND")),
        approval(4, "call-1", "REQUESTED", "UNSPECIFIED"),
        approval(5, "call-1", "APPROVED", "AUTOMATIC"),
        tool(6, "call-1", LISTING),
        assistant(7, "", ("call-2", "ls -la /private/tmp")),
        approval(8, "call-2", "REQUESTED", "UNSPECIFIED"),
        approval(9, "call-2", "APPROVED", "AUTOMATIC"),
        tool(10, "call-2", "bc-check.py\nsomeone-elses-file\n"),
        {
            "id": "a11",
            "log": {"level": "error", "text": "model request failed: 520 <unknown status code>"},
        },
        assistant(12, "SECRET-FINAL in " + WORKSPACE),
    ]
    return [{"sequence": n, "time": 1792790500.0 + n, **row} for n, row in enumerate(rows, 1)]


def _run(tmp_path: Path) -> tuple[Path, Path]:
    """A run directory as the October adapter left it, and the folder of backed-up databases."""
    run = tmp_path / "high" / "legacy-demo-1a2b3c4d"
    (run / "mirror-session").mkdir(parents=True)
    kept = ("sequence", "id", "time", "role", "model", "effort", "usage", "text", "log")
    skeleton = [{k: r[k] for k in kept if k in r} for r in _records()]
    for row in skeleton:
        if row.get("role") != "assistant":
            row.pop("text", None)
    (run / "cli-agent-stream.jsonl").write_text("".join(json.dumps(r) + "\n" for r in skeleton))
    argv = ["/usr/bin/sandbox-exec", "-f", f"{SCRATCH}/boundary.sb", "mirror", "--database"]
    start = {"type": "cli_agent_start", "data": {"argv": [*argv, f"{SCRATCH}/state.db", "exec"]}}
    (run / "trace.jsonl").write_text(json.dumps(start) + "\n")
    (run / "mirror-session/boundary.sb").write_text(
        f'(allow file-write* (subpath "{WORKSPACE}"))\n(allow file-read* (subpath "{WORKSPACE}"))\n'
    )
    (run / "summary.json").write_text(json.dumps({"cli_agent": {"session_id": SESSION}}))
    (run / "final.patch").write_text(f"diff --git a/demo.py b/demo.py\n+# {WORKSPACE}\n")
    databases = tmp_path / "backup"
    (databases / "vb-mirror-session-abcd1234").mkdir(parents=True)
    (databases / "vb-mirror-session-abcd1234/state.db").write_bytes(b"")
    return run, databases


def _by(events: list[dict], name: str) -> list[dict]:
    return [e for e in events if e["event"] == name]


def test_default_mode_reads_the_run_records_only(tmp_path: Path) -> None:
    run, _ = _run(tmp_path)
    events, totals = exporter.session_events(run / "cli-agent-stream.jsonl", "high")
    assert not any(secret in json.dumps(events) for secret in CONTENT)
    assert [e["event"] for e in events] == [
        "record",
        "user_message",
        "model_call",
        "record",
        "record",
        "tool_result",
        "model_call",
        "record",
        "record",
        "tool_result",
        "model_error",
        "model_call",
    ]
    strings = {v for e in events for v in e.values() if isinstance(v, str)}
    assert strings <= exporter.ALLOWED_STRINGS
    assert _by(events, "tool_result")[0] == {"event": "tool_result", "t_ms": 5000}
    assert (totals["model_calls"], totals["tool_results"], totals["model_errors"]) == (3, 2, 1)
    assert totals["final_message_chars"] == len("SECRET-FINAL in " + WORKSPACE)


def test_content_mode_rebuilds_the_session_from_its_database(tmp_path: Path) -> None:
    run, databases = _run(tmp_path)
    seen = []

    def decode(database: Path) -> list[dict]:
        seen.append(database)
        return _records()

    content = exporter.run_content(run, databases, decode)
    assert seen == [databases / "vb-mirror-session-abcd1234/state.db"]
    events, totals = exporter.session_events(run / "cli-agent-stream.jsonl", "high", content)
    assert content.scrub.leaked(json.dumps(events)) is None
    assert content.prompt == "Use /scratch/tmp.\n\nSECRET-PROMPT"
    first, second, last = _by(events, "model_call")
    assert first["reasoning"] == "SECRET-REASONING 3"
    assert first["tool_calls"] == [
        {"call": 1, "tool": "bash", "input": {"command": "ls -l /workspace # SECRET-COMMAND"}}
    ]
    assert last["text"] == "SECRET-FINAL in /workspace" and last["tool_calls"] == []
    # Mirror's two unnamed records between a call and its result are its approval steps.
    records = _by(events, "record")
    assert records[0]["kind"] == "context_window"
    assert [(r["call"], r["outcome"], r["source"]) for r in records[1:3]] == [
        (1, "requested", "unspecified"),
        (1, "approved", "automatic"),
    ]
    shown, host = _by(events, "tool_result")
    assert shown["output"] == LISTING.replace("vulcanbench", "user")
    assert (shown["call"], shown["tool"], shown["exit_code"]) == (1, "bash", 0)
    assert shown["touched"] == [{"path": "/workspace/demo.py", "kind": "READ"}]
    # A listing of the host's shared temporary directory keeps its input and loses its output.
    assert second["tool_calls"][0]["input"] == {"command": "ls -la /private/tmp"}
    assert host["output"] == WITHHELD and content.scrub.withheld == 1
    # Mirror's on-screen copy of the command and its internal ids are left out.
    assert "as Mirror showed it" not in json.dumps(events)
    assert "call-1" not in json.dumps(events)
    # The structure is the run directory's own in both modes.
    assert totals == exporter.session_events(run / "cli-agent-stream.jsonl", "high")[1]


def test_content_mode_refuses_a_database_that_is_not_the_runs(tmp_path: Path) -> None:
    run, databases = _run(tmp_path)
    content = exporter.run_content(run, databases, lambda _: _records()[:-1])
    with pytest.raises(SystemExit, match="database records differ"):
        exporter.session_events(run / "cli-agent-stream.jsonl", "high", content)
    (databases / "vb-mirror-session-abcd1234/state.db").unlink()
    with pytest.raises(SystemExit, match="no backed-up Mirror database"):
        exporter.run_content(run, databases, lambda _: _records())


def test_content_readme_is_made_from_the_published_one() -> None:
    plain = exporter.README.format(guid=exporter.CANARY_GUID, table="| low | 23 |")
    full = exporter.content_readme(plain, withheld=26)
    assert full.startswith(plain.split("\n", 1)[0])
    assert "Full agent traces from 115 runs" in full and "thinner than" not in full
    assert "The output of 26 tool calls" in full and "`final_patch`" in full
    assert "never its **content**" not in full
    assert chr(0x2014) not in full and chr(0x2013) not in full
