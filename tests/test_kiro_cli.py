"""Kiro CLI adapter: pinning, custom agent, private KIRO_HOME, credits and tool calls."""

import hashlib
import json
from pathlib import Path

import pytest

from harness.agent import kiro_cli as kiro
from harness.agent import tool_calls as tc
from harness.agent.cli_agents import get_cli_agent_adapter, is_cli_agent_spec
from harness.agent.kiro_cli import AGENT, KiroAdapter, agent_json
from harness.agent.providers import ProviderError
from harness.agent.run_audit import audit_stream
from harness.effort import effort_config
from harness.pricing import cost_usd

MODEL = "amazon-ergo"
SPEC = f"kiro:{MODEL}"
SID = "sess_97c1521a-2e65-49fc-b4ba-8853d9adafda"
CALL = "call_270b709a255a5429b24324fb6fd3ac15"
LEVELS = frozenset({"low", "medium", "high", "xhigh", "max"})


class _Collector:
    def __init__(self):
        self.events = []

    def record(self, name, payload):
        self.events.append((name, payload))


class _FakeProc:
    def __init__(self, stdout_lines, returncode, stderr_lines=()):
        self.pid, self.returncode, self._done = 4242, returncode, False
        self.stdout = iter(stdout_lines)
        self.stderr = iter(stderr_lines)

    def wait(self):
        self._done = True
        return self.returncode

    def poll(self):
        return self.returncode if self._done else None


def _events(status="success", credits=0.25, sandbox="disabled", text="DONE", stop="end_turn"):
    rows = [
        {"type": "runStarted", "data": {"payloadSchema": "acp", "engine": "v3"}},
        {"type": "sandboxStatus", "data": {"sessionId": SID, "status": sandbox}},
        {
            "type": "sessionUpdate",
            "data": {
                "sessionId": SID,
                "update": {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"type": "text", "text": text},
                },
            },
        },
        {
            "type": "metadata",
            "data": {
                "sessionId": SID,
                "meteringUsage": [{"value": credits, "unit": "credit", "unitPlural": "credits"}],
            },
        },
        {
            "type": "runFinished",
            "data": {
                "sessionId": SID,
                "status": status,
                "stopReason": stop,
                "finalText": text,
            },
        },
    ]
    return [json.dumps(r) + "\n" for r in rows]


def _messages(tool="execute_bash", credits=0.25):
    rows = [
        {"payload": {"type": "user", "content": "Fix the engine."}},
        {
            "payload": {
                "type": "tool_call",
                "toolCallId": CALL,
                "toolName": tool,
                "args": {"command": "python3 hello.py"},
            }
        },
        {
            "payload": {
                "type": "tool_result",
                "toolCallId": CALL,
                "content": "Output:\nhello\n\nExit Code: 0",
                "success": True,
            }
        },
        {
            "payload": {
                "type": "session_metadata",
                "key": "creditSplit",
                "value": {"main": credits, "delegated": 0, "auxiliary": 0.01},
            }
        },
        {
            "payload": {
                "type": "usage_summary",
                "promptTurnSummaries": [
                    {
                        "unit": "credit",
                        "unitPlural": "credits",
                        "usage": credits,
                        "usedTools": [tool],
                    }
                ],
                "requestIds": ["r1", "r2"],
            }
        },
    ]
    stamps = ["2026-12-02T00:29:04.000Z", "2026-12-02T00:29:32.500Z", "2026-12-02T00:29:33.750Z"]
    out = []
    for i, row in enumerate(rows):
        out.append(json.dumps({"id": str(i), "timestamp": stamps[min(i, 2)], **row}))
    return "\n".join(out) + "\n"


def _pin(tmp_path, monkeypatch):
    tmp_path.mkdir(parents=True, exist_ok=True)
    binary = tmp_path / "kiro-cli"
    binary.write_text("#!/bin/sh\n# fake kiro-cli, never executed\n")
    binary.chmod(0o700)
    monkeypatch.setenv("VULCANBENCH_KIRO_BIN", str(binary))
    monkeypatch.setattr(kiro, "BINARY_SHA256", hashlib.sha256(binary.read_bytes()).hexdigest())
    workspace = tmp_path / "workspace"
    workspace.mkdir(exist_ok=True)
    return workspace


def _run(
    tmp_path,
    monkeypatch,
    stdout=None,
    returncode=0,
    session=None,
    tool="execute_bash",
    refusals=0,
    real_efforts=False,
    **kwargs,
):
    workspace = _pin(tmp_path, monkeypatch)
    launched = {}
    effort = kwargs.setdefault("effort", "high")
    if effort is not None and not real_efforts:
        # The general path, for a model Kiro lists levels for (Ergo has none since 2026-12-02).
        monkeypatch.setattr(kiro, "EFFORTS", {MODEL: LEVELS})
    meta = {"modelId": MODEL, "effortLevel": effort, "agentMode": "vulcanbench", **(session or {})}
    if meta["effortLevel"] is None:
        del meta["effortLevel"]

    def fake_popen(cmd, **popen_kwargs):
        env = popen_kwargs["env"]
        home = Path(env["KIRO_HOME"])
        launched.update(
            cmd=cmd,
            env=env,
            cwd=popen_kwargs["cwd"],
            agent=json.loads((home / "agents/vulcanbench.json").read_text()),
            settings=json.loads((home / "settings/cli.json").read_text()),
        )
        if session is not False:
            sdir = home / "sessions/fdcceb23760b79bb" / SID
            sdir.mkdir(parents=True)
            (sdir / "session.json").write_text(json.dumps({"id": SID, **meta}))
            (sdir / "messages.jsonl").write_text(_messages(tool))
            (sdir / "snapshots/b81d34d9").mkdir(parents=True)
            (sdir / "snapshots/b81d34d9/hello.py").write_text("print('hello')\n")
        (home / "logs/20261202T0029").mkdir(parents=True)
        (home / "logs/20261202T0029/kiro.log").write_text("INFO started\n")
        ident = home / "identities/abc/memories"
        ident.mkdir(parents=True)
        (ident / "memories.db").write_text("must-not-be-archived")
        launched["launches"] = launched.get("launches", 0) + 1
        warn = ["[warn] failed to set effort 'high': model 'amazon-ergo' offers no effort levels\n"]
        stderr = warn if launched["launches"] <= refusals else []
        return _FakeProc(stdout if stdout is not None else _events(), returncode, stderr)

    monkeypatch.setattr(kiro.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(kiro.os, "killpg", lambda pid, sig: None)
    monkeypatch.setenv("KIRO_API_KEY", "must-not-reach-the-run")
    collector = _Collector()
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    stream = run_dir / tc.STREAM
    options = dict(
        workspace=workspace,
        prompt="Fix the engine.",
        model=MODEL,
        priced_spec=SPEC,
        max_turns=40,
        collector=collector,
        stream_log_path=stream,
        timeout_s=30,
    )
    options.update(kwargs)
    outcome = KiroAdapter().run_task(**options)
    return outcome, collector, launched, stream


def test_registry_effort_and_no_price():
    assert is_cli_agent_spec(SPEC)
    assert get_cli_agent_adapter(SPEC).harness_id == "kiro"
    for level in ("low", "medium", "high", "max"):
        assert effort_config("kiro", level).provider_value == level
    assert effort_config("kiro", "extra-high").provider_value == "xhigh"
    config = effort_config("kiro", "minimal")
    assert config is not None and not config.supported
    # Kiro reports credits, not tokens: no kiro: price, so no API-equivalent.
    assert cost_usd(SPEC, 1_000_000, 1_000_000) is None


def test_agent_keeps_only_file_and_shell_tools():
    assert json.loads(agent_json()) == AGENT
    assert "execute_bash" in AGENT["tools"] and "fs_write" in AGENT["tools"]
    assert not {"web_fetch", "remote_web_search", "invoke_sub_agent", "web"} & set(AGENT["tools"])
    assert AGENT["excludedTools"] == ["web"] and AGENT["includeMcpJson"] is False
    denied = {r["capability"] for r in AGENT["permissions"]["rules"] if r["effect"] == "deny"}
    assert denied == {"web_fetch", "web_search", "mcp", "subagent"}


def test_binary_must_match_the_pin(tmp_path, monkeypatch):
    binary = tmp_path / "kiro-cli"
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o700)
    monkeypatch.setenv("VULCANBENCH_KIRO_BIN", str(binary))
    with pytest.raises(ProviderError, match="SHA256 mismatch"):
        kiro.pinned_binary()


def test_run_settings_home_credits_and_archive(tmp_path, monkeypatch):
    outcome, collector, launched, stream = _run(tmp_path, monkeypatch)
    cmd = launched["cmd"]
    assert cmd[:2] == ["/usr/bin/sandbox-exec", "-f"]
    assert cmd[cmd.index("chat") + 1 : cmd.index("chat") + 3] == ["--v3", "--no-interactive"]
    assert cmd[cmd.index("--model") + 1] == "amazon-ergo"
    assert cmd[cmd.index("--effort") + 1] == "high"
    assert cmd[cmd.index("--agent") + 1] == "vulcanbench"
    assert cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert "--trust-all-tools" in cmd and "--sandbox" not in cmd
    assert cmd[-1].endswith("Fix the engine.") and "outer OS sandbox" in cmd[-1]
    env = launched["env"]
    assert "KIRO_API_KEY" not in env
    assert Path(env["KIRO_HOME"]) != Path.home() / ".kiro"
    assert launched["agent"] == AGENT
    assert launched["settings"]["app.disableAutoupdates"] is True
    assert launched["settings"]["chat.agentEngine"] == "v3"
    archive = stream.parent / "kiro-session"
    profile = (archive / "boundary.sb").read_text()
    assert str((Path.home() / ".kiro").resolve()) in profile
    assert str(kiro.APP_SUPPORT.resolve()) in profile

    assert outcome.finished and outcome.subtype == "completed"
    assert outcome.session_id == SID
    assert outcome.billing == "subscription" and outcome.plan_name == "Kiro Pro+"
    assert outcome.prompt_tokens == 0 and outcome.completion_tokens == 0
    assert outcome.cli_reported_credits == 0.25
    assert outcome.summary()["cli_reported_credits"] == 0.25
    assert outcome.reported_effort == "high" and outcome.reported_model == MODEL
    assert outcome.model_identity_confidence == "harness-recorded"
    assert outcome.num_turns == 2
    usage = dict(collector.events)["kiro_usage"]
    assert usage["tools"] == ["execute_bash"] and usage["credit_split"]["auxiliary"] == 0.01
    assert ("assistant_text", {"text": "DONE"}) in collector.events

    assert json.loads((archive / "session.json").read_text())["effortLevel"] == "high"
    assert (archive / "messages.jsonl").exists() and (archive / "log/kiro.log").exists()
    assert not list(archive.rglob("memories.db")) and not list(archive.rglob("hello.py"))
    assert all("vb_received_at" in json.loads(line) for line in stream.read_text().splitlines())


def test_tool_outside_the_allowlist_voids_the_run(tmp_path, monkeypatch):
    with pytest.raises(ProviderError, match=r"outside the allowlist.*web_fetch"):
        _run(tmp_path, monkeypatch, tool="web_fetch")


def test_wrong_model_effort_or_agent_is_refused(tmp_path, monkeypatch):
    with pytest.raises(ProviderError, match="served"):
        _run(tmp_path, monkeypatch, session={"modelId": "auto"})
    with pytest.raises(ProviderError, match="ran effort"):
        _run(tmp_path / "b", monkeypatch, session={"effortLevel": "medium"})
    with pytest.raises(ProviderError, match="ran agent"):
        _run(tmp_path / "c", monkeypatch, session={"agentMode": "kiro_default"})


def test_kiro_sandbox_on_is_refused(tmp_path, monkeypatch):
    with pytest.raises(ProviderError, match="own sandbox"):
        _run(tmp_path, monkeypatch, stdout=_events(sandbox="enabled"))


def test_finished_run_without_session_record_is_not_scored(tmp_path, monkeypatch):
    with pytest.raises(ProviderError, match="no auditable session"):
        _run(tmp_path, monkeypatch, session=False)


def test_turn_request_cap_is_graded_as_max_turns(tmp_path, monkeypatch):
    outcome, collector, _, _ = _run(tmp_path, monkeypatch, stdout=_events(stop="max_turn_requests"))
    assert not outcome.finished and not outcome.timed_out
    assert outcome.subtype == "max_turns"
    assert any(name == "cli_agent_result" for name, _ in collector.events)


def test_turn_request_cap_without_session_record_is_not_scored(tmp_path, monkeypatch):
    with pytest.raises(ProviderError, match="no auditable session"):
        _run(tmp_path, monkeypatch, stdout=_events(stop="max_turn_requests"), session=False)


def test_transient_network_error_is_not_scored(tmp_path, monkeypatch):
    lines = [
        _events()[0],
        json.dumps(
            {
                "type": "runError",
                "data": {"message": "A network error occurred.", "retryErrorType": "TRANSIENT"},
            }
        )
        + "\n",
    ]
    with pytest.raises(ProviderError, match="service or credit failure"):
        _run(tmp_path, monkeypatch, stdout=lines, returncode=1)


def test_credit_failure_is_infrastructure(tmp_path, monkeypatch):
    lines = [
        _events()[0],
        json.dumps(
            {"type": "runError", "data": {"message": "Monthly credit limit exceeded for this plan"}}
        )
        + "\n",
    ]
    with pytest.raises(ProviderError, match="service or credit failure"):
        _run(tmp_path, monkeypatch, stdout=lines, returncode=1, session=False)


def test_ergo_runs_at_kiro_default_without_effort(tmp_path, monkeypatch):
    assert kiro.EFFORTS[MODEL] == frozenset()
    outcome, collector, launched, _ = _run(tmp_path, monkeypatch, effort=None)
    assert "--effort" not in launched["cmd"]
    assert outcome.finished and outcome.reported_effort is None
    assert dict(collector.events)["kiro_usage"]["effort_level"] is None


def test_ergo_refuses_an_explicit_effort(tmp_path, monkeypatch):
    with pytest.raises(ProviderError, match="offers no effort levels for amazon-ergo"):
        _run(tmp_path, monkeypatch, effort="high", real_efforts=True)


def test_ergo_default_run_that_records_an_effort_is_refused(tmp_path, monkeypatch):
    with pytest.raises(ProviderError, match="ran effort 'medium'"):
        _run(tmp_path, monkeypatch, effort=None, session={"effortLevel": "medium"})


def test_unsupported_options_are_refused(tmp_path, monkeypatch):
    with pytest.raises(ProviderError, match="explicit effort"):
        _run(tmp_path, monkeypatch, effort="minimal")
    with pytest.raises(ProviderError, match="web tools off"):
        _run(tmp_path, monkeypatch, network=True)
    with pytest.raises(ProviderError, match="no live cost cap"):
        _run(tmp_path, monkeypatch, max_run_cost=5.0)


def test_tool_calls_come_from_the_session_record(tmp_path, monkeypatch):
    _, _, _, stream = _run(tmp_path, monkeypatch)
    calls = tc.extract(stream.parent, "kiro")
    assert len(calls) == 1
    call = calls[0]
    assert call["call_id"] == CALL and call["tool"] == "execute_bash" and call["kind"] == "shell"
    assert call["input"] == {"command": "python3 hello.py"}
    assert call["status"] == "ok" and call["exit_code"] == 0 and call["duration_ms"] == 1250


def test_web_audit_is_clean(tmp_path, monkeypatch):
    _, _, _, stream = _run(tmp_path, monkeypatch)
    assert audit_stream(stream, {})["verdict"] == "no_web"


def test_dropped_effort_is_relaunched(tmp_path, monkeypatch):
    outcome, collector, launched, _ = _run(tmp_path, monkeypatch, refusals=1)
    assert launched["launches"] == 2 and outcome.finished
    assert outcome.reported_effort == "high"
    retries = [p for name, p in collector.events if name == "kiro_effort_retry"]
    assert len(retries) == 1 and "failed to set effort" in retries[0]["warning"]
    assert dict(collector.events)["kiro_usage"]["discarded_launches"] == retries


def test_effort_dropped_on_every_launch_is_infrastructure(tmp_path, monkeypatch):
    with pytest.raises(ProviderError, match="dropped --effort high on 3 launches"):
        _run(tmp_path, monkeypatch, refusals=3)


def test_archive_keeps_a_long_transcript_whole(tmp_path):
    rows = [
        {
            "timestamp": "2026-12-02T01:00:00.000Z",
            "payload": {
                "type": "tool_call",
                "toolCallId": f"call_{i:04d}",
                "toolName": "execute_bash",
                "args": {"command": "x" * 200},
            },
        }
        for i in range(300)
    ]
    rows.append(
        {"payload": {"type": "tool_result", "toolCallId": "call_0000", "content": "y" * 50_000}}
    )
    text = "\n".join(json.dumps(r) for r in rows) + "\n"
    assert len(text) > 80_000
    out = kiro.sanitize_records(text)
    kept = [json.loads(line) for line in out.splitlines()]
    assert len(kept) == 301
    assert kept[299]["payload"]["toolCallId"] == "call_0299"
    # Only the oversized field is shortened, and it says so.
    assert "truncated" in kept[300]["payload"]["content"]
    run = tmp_path / "run"
    (run / "kiro-session").mkdir(parents=True)
    (run / "kiro-session/messages.jsonl").write_text(out)
    assert len(tc.extract(run, "kiro")) == 300


def test_one_line_jsonl_stays_one_line():
    line = json.dumps({"payload": {"type": "user", "content": "hi"}})
    assert kiro.sanitize_records(line + "\n").splitlines() == [line]
    assert json.loads(kiro.sanitize_records('{"a": 1}', lines=False)) == {"a": 1}
