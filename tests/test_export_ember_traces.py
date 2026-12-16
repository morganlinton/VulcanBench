"""Muse Ember 1.1 redacted-traces exporter: redaction, helper-call attribution and the self-check."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from scripts import export_ember_redacted_traces as exporter

START = datetime(2026, 12, 11, 4, 0, 0, tzinfo=UTC)
RUN = "run-1"
SECRETS = (
    "/Users/morganlinton/dev/VulcanBench",
    "def parse_ledger(",
    "SECRET-PROSE",
    "SECRET-ADVISORY",
    "SECRET-COMMAND",
    "call_abc",
    "usage-",
)


def _record(seq: int, event: dict, kind: str = "run") -> dict:
    return {
        "schema_version": 1,
        "id": f"rec-{seq}",
        "sequence": seq,
        "record_type": "event",
        "payload_type": "runtime.session",
        "recorded_at": int((START.timestamp() + seq) * 1_000_000),
        "payload": {
            "kind": kind,
            "run_id": RUN,
            "event": event,
            "source_run_record_id": f"src-{seq}",
        },
    }


def _usage(seq: int, owner: str, family: str, **tokens: int) -> dict:
    quantity = {
        "input_tokens": 0,
        "cached_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        **tokens,
    }
    return _record(
        seq,
        {
            "kind": "goal_usage_attribution",
            "record": {
                "usage_id": f"usage-{seq}",
                "usage_family": family,
                "owner": {"owner_type": owner, "owner_id": "01a26f4d-secret"},
                "quantity": quantity,
            },
        },
    )


def _run(tmp_path: Path, extra: list[dict] | None = None) -> Path:
    run = tmp_path / "legacy-democore-binary-parity-0123abcd"
    session = run / "muse-session-logs/2026/12/10/session-id"
    session.mkdir(parents=True)
    model = {
        "kind": "model_completed",
        "model": exporter.MODEL,
        "duration_ms": 900,
        "finish_reason": "tool_calls",
        "usage": {
            "input_tokens": 1000,
            "cached_tokens": 400,
            "output_tokens": 50,
            "reasoning_tokens": 20,
        },
    }
    rows = [
        _record(1, model),
        _record(1, model),  # a retained frame repeats the same run record
        _usage(2, "main_root", "provider", input_tokens=1000, cached_tokens=400, output_tokens=50),
        _record(
            3,
            {
                "kind": "assistant_tool_calls_committed",
                "tool_calls": [
                    {"call_id": "call_abc", "name": "bash", "args": '{"command": "SECRET-COMMAND"}'}
                ],
            },
        ),
        _record(
            4, {"kind": "assistant_message_committed", "text": "SECRET-PROSE def parse_ledger("}
        ),
        _record(
            5,
            {
                "kind": "memory_reminder_child_session_linked",
                "reminder_agent_id": "goal-reminder",
                "child_session_id": "01a26f4d-secret",
            },
        ),
        _usage(
            6, "reminder_child", "provider", input_tokens=5000, cached_tokens=100, output_tokens=30
        ),
        _record(
            7,
            {
                "kind": "reminder_proposal",
                "advisory_text": "SECRET-ADVISORY",
                "decision_reason": "SECRET-PROSE",
            },
        ),
        _record(
            8,
            {"kind": "reminder_reconciler_outcome", "outcome": "rejected", "reason": "no_reminder"},
        ),
        _usage(9, "main_root", "compaction", input_tokens=7000, output_tokens=200),
        _record(
            10, {"kind": "context_compaction_installed", "replacement": {"text": "SECRET-PROSE"}}
        ),
        _record(11, {"kind": "terminal", "terminal": "completed", "turn_duration_ms": 11000}),
        *(extra or []),
    ]
    (session / "session.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (run / "tool-calls.jsonl").write_text(
        json.dumps(
            {
                "seq": 1,
                "call_id": "call_abc",
                "tool": "bash",
                "kind": "shell",
                "agent": None,
                "input": {"command": "SECRET-COMMAND /Users/morganlinton/dev/VulcanBench"},
                "status": "error",
                "exit_code": 2,
                "output_chars": 321,
                "started_at": "2026-12-11T04:00:03+00:00",
                "ended_at": "2026-12-11T04:00:03.250000+00:00",
                "duration_ms": 250,
            }
        )
        + "\n"
    )
    return run


def test_events_keep_shape_and_drop_content(tmp_path: Path) -> None:
    events, totals = exporter.session_events(_run(tmp_path), START)
    text = json.dumps(events) + json.dumps(totals)
    assert not any(secret in text for secret in SECRETS)
    assert [e["event"] for e in events] == [
        "model_call",
        "tool_call",
        "assistant_message",
        "reminder_observer",
        "reminder_outcome",
        "context_compaction",
        "run_terminal",
    ]
    for event in events:
        assert set(event) - {"event"} == exporter.EVENT_KEYS[event["event"]]
    call = events[1]
    assert (call["tool"], call["status"], call["exit_code"], call["output_chars"]) == (
        "bash",
        "error",
        2,
        321,
    )
    assert (call["t_start_ms"], call["duration_ms"]) == (3000, 250)
    assert events[2] == {"event": "assistant_message", "t_ms": 4000, "chars": 30}


def test_helper_calls_are_counted_apart_from_the_main_agent(tmp_path: Path) -> None:
    _, totals = exporter.session_events(_run(tmp_path), START)
    assert totals["model_calls"] == 1  # the repeated frame is one call
    assert totals["usage"] == {
        "input_tokens": 1000,
        "cached_tokens": 400,
        "output_tokens": 50,
        "reasoning_tokens": 20,
    }
    assert totals["reminder_observer_usage"] == {
        "calls": 1,
        "input_tokens": 5000,
        "cached_tokens": 100,
        "output_tokens": 30,
        "reasoning_tokens": 0,
    }
    assert totals["compaction_usage"] == {"calls": 1, "input_tokens": 7000, "output_tokens": 200}
    assert totals["failed_tool_calls"] == 1 and totals["tool_kinds"] == {"shell": 1}
    assert totals["terminal"] == "completed" and totals["reminders_installed"] == 0


def test_a_call_on_another_model_is_refused(tmp_path: Path) -> None:
    other = _record(
        12, {"kind": "model_completed", "model": "muse-spark-1.3", "usage": {}, "duration_ms": 1}
    )
    with pytest.raises(SystemExit, match="a call on"):
        exporter.session_events(_run(tmp_path, [other]), START)


def test_priced_uses_the_cache_read_rate() -> None:
    assert exporter.priced(1_000_000, 0, 0) == pytest.approx(0.07)
    assert exporter.priced(1_000_000, 1_000_000, 0) == pytest.approx(0.002)
    assert exporter.priced(0, 0, 1_000_000) == pytest.approx(0.35)


def _export(tmp_path: Path, events: list[dict]) -> Path:
    out = tmp_path / "out"
    (out / "traces/low").mkdir(parents=True)
    header = {key: "x" for key in exporter.HEADER_KEYS} | {"canary": exporter.CANARY}
    result = {"event": "result", **{k: 0 for k in exporter.EVENT_KEYS["result"]}}
    result |= {"terminal": "completed", "tool_kinds": {}, "usage": {}}
    result |= {"reminder_observer_usage": {}, "compaction_usage": {}}
    (out / "traces/low/task.jsonl").write_text(
        "".join(json.dumps(x) + "\n" for x in [header, *events, result])
    )
    return out


def test_self_check_passes_a_clean_trace_and_catches_leaks(tmp_path: Path) -> None:
    clean = {"event": "background_notice", "t_ms": 5}
    exporter.self_check(_export(tmp_path / "a", [clean]))
    with pytest.raises(SystemExit, match="string"):
        exporter.self_check(
            _export(
                tmp_path / "b",
                [
                    {
                        "event": "run_terminal",
                        "t_ms": 1,
                        "state": "SECRET-PROSE",
                        "turn_duration_ms": 1,
                    }
                ],
            )
        )
    with pytest.raises(SystemExit, match="fields"):
        exporter.self_check(_export(tmp_path / "c", [{**clean, "text": 3}]))
    with pytest.raises(SystemExit, match="path or username"):
        exporter.self_check(
            _export(tmp_path / "d", [{"event": "background_notice", "t_ms": "/Users/someone"}])
        )
