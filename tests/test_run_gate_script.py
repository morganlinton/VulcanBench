"""scripts/frontier-v5/run_gate.sh against a fake harbor.

The fake harbor, docker, git and claude live in a throwaway HOME's
``.local/bin`` (the script puts that first on PATH), so nothing here touches
the real tools, credentials or Docker daemon. What is checked: the status
file's phases and exit codes, that one SIGINT to the script reaches harbor
and ends the run within seconds, the early reject, the infrastructure guard,
``--refs`` and the pre-flight-only mode.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "frontier-v5" / "run_gate.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

FAKE_HARBOR = r"""#!/usr/bin/env python3
import json, os, signal, sys, time
args = sys.argv[1:]
if args == ["--version"]:
    print("fake-harbor"); sys.exit(0)
job = args[args.index("--job-name") + 1]
out = args[args.index("-o") + 1]
task = args[args.index("-p") + 1]
mode = os.environ.get("FAKE_HARBOR_MODE", "finish")
jd = os.path.join(out, job)
os.makedirs(jd)
with open(os.path.join(jd, "argv.json"), "w") as fh:
    json.dump({"argv": args, "env": {k: v for k, v in os.environ.items() if k.startswith(("CODEX_", "CLAUDE_")) or k == "PYTHONPATH"}}, fh)
with open(os.path.join(jd, "config.json"), "w") as fh:
    json.dump({"job_name": job, "n_attempts": int(args[args.index("-k") + 1]),
               "agents": [{"name": args[args.index("-a") + 1], "model_name": args[args.index("-m") + 1]}],
               "tasks": [{"path": task}]}, fh)

def on_int(*_):
    with open(os.path.join(jd, "cancelled"), "w") as fh:
        fh.write("sigint")
    sys.exit(130)

signal.signal(signal.SIGINT, on_int)
name = os.path.basename(task)[:32]

def trial(i, reward, infra=False, agent_log=None, log_name="codex.txt"):
    td = os.path.join(jd, "%s__t%d" % (name, i))
    os.makedirs(os.path.join(td, "verifier")); os.makedirs(os.path.join(td, "agent"))
    with open(os.path.join(td, "verifier", "reward.json"), "w") as fh:
        json.dump({"reward": reward}, fh)
    with open(os.path.join(td, "agent", log_name), "w") as fh:
        fh.write(agent_log or ("hit your usage limit\n" if infra else '{"type":"item.completed"}\n'))
    res = {"started_at": "2026-10-29T12:00:00", "finished_at": "2026-10-29T12:01:00"}
    if i == 0 and os.environ.get("FAKE_EXCEPTION"):
        res["exception_info"] = {"exception_type": os.environ["FAKE_EXCEPTION"]}
    with open(os.path.join(td, "result.json"), "w") as fh:
        json.dump(res, fh)

if mode == "finish":
    for i in range(3):
        trial(i, 0)
    with open(os.path.join(jd, "result.json"), "w") as fh:
        json.dump({"finished_at": "2026-10-29T12:03:00"}, fh)
    sys.exit(0)
if mode == "agent-log":
    trial(0, 0, agent_log=os.environ["FAKE_AGENT_LOG"], log_name="claude-code.txt")
    trial(1, 0); trial(2, 0)
    with open(os.path.join(jd, "result.json"), "w") as fh:
        json.dump({"finished_at": "2026-10-29T12:03:00"}, fh)
    sys.exit(0)
if mode == "solve3":
    trial(0, 1); trial(1, 1)
    time.sleep(1.0)
    trial(2, 1)
    with open(os.path.join(jd, "result.json"), "w") as fh:
        json.dump({"finished_at": "2026-10-29T12:03:00"}, fh)
    sys.exit(0)
if mode == "solve2":
    trial(0, 1); trial(1, 1)
elif mode == "infra":
    trial(0, 0, infra=True)
elif mode == "apps":
    trial(0, 1, agent_log='{"type":"item_completed","item":{"type":"McpToolCall","server":"codex_apps"}}\n')
elif mode == "ignore-int":
    signal.signal(signal.SIGINT, signal.SIG_IGN)
time.sleep(600)
"""

FAKE_DOCKER = """#!/bin/sh
echo "$*" >> "$FAKE_LOG/docker.log"
exit 0
"""

FAKE_GIT = """#!/bin/sh
echo abc1234
"""

# Prints what the one-turn probe prints: a rate_limit_event line among others.
# FAKE_PROBE=no-event leaves the event out (what the 2026-11-03 probe saw);
# FAKE_PROBE=disabled prints Claude Code's organization-disabled failure.
FAKE_CLAUDE = r"""#!/usr/bin/env python3
import json, os
u = float(os.environ.get("FAKE_UTIL", "0.5"))
probe = os.environ.get("FAKE_PROBE", "ok")
print(json.dumps({"type": "system", "subtype": "init"}))
if probe == "disabled":
    print(json.dumps({"type": "assistant", "error": "oauth_org_not_allowed", "message": {
        "model": "<synthetic>", "content": [{"type": "text", "text": "Your organization has disabled"
        " Claude subscription access for Claude Code"}]}}))
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 403,
        "api_error_code": "oauth_not_allowed_for_organization",
        "result": "Your organization has disabled Claude subscription access for Claude Code"}))
    raise SystemExit(1)
if probe != "no-event":
    print(json.dumps({"type": "rate_limit_event", "rate_limit_info": {
        "status": os.environ.get("FAKE_RL_STATUS", "allowed"),
        "unifiedWindows": {"five_hour": {"utilization": u / 2}, "seven_day": {"utilization": u}}}}))
print(json.dumps({"type": "result", "is_error": False, "result": "ok"}))
"""

# The agent log of a 2026-11-03 attempt, trimmed to the fields the guard reads.
DISABLED_AGENT_LOG = (
    '{"type":"system","subtype":"init","model":"claude-opus-5-5"}\n'
    '{"type":"assistant","message":{"model":"<synthetic>","content":[{"type":"text","text":'
    '"Your organization has disabled Claude subscription access for Claude Code \u00b7 Use an'
    ' Anthropic API key instead"}]},"error":"oauth_org_not_allowed"}\n'
    '{"type":"result","is_error":true,"num_turns":1,"api_error_status":403,'
    '"api_error_code":"oauth_not_allowed_for_organization","result":"Your organization has'
    ' disabled Claude subscription access for Claude Code"}\n'
)


class Gate:
    def __init__(self, tmp_path: Path) -> None:
        self.home = tmp_path / "home"
        self.bin = self.home / ".local" / "bin"
        self.bin.mkdir(parents=True)
        self.root = tmp_path / "repo"
        (self.root / "scripts" / "frontier-v5").mkdir(parents=True)
        self.script = self.root / "scripts" / "frontier-v5" / "run_gate.sh"
        shutil.copy(SCRIPT, self.script)
        shutil.copy(SCRIPT.parent / "codex-gate.toml", self.script.parent / "codex-gate.toml")
        shutil.copy(
            SCRIPT.parent / "harbor_dsh_agent.py", self.script.parent / "harbor_dsh_agent.py"
        )
        self.task = "demo-task-with-a-fairly-long-name-indeed"
        task_dir = self.root / "tasks" / "frontier-v5" / self.task
        task_dir.mkdir(parents=True)
        (task_dir / "task.toml").write_text('[metadata]\nvulcanbench_language = "python"\n')
        self.out = tmp_path / "gate"
        self.log = tmp_path / "fakelog"
        self.log.mkdir()
        for name, body in (
            ("harbor", FAKE_HARBOR),
            ("docker", FAKE_DOCKER),
            ("git", FAKE_GIT),
            ("claude", FAKE_CLAUDE),
        ):
            p = self.bin / name
            p.write_text(body)
            p.chmod(0o755)
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "auth.json").write_text("{}")
        envd = self.home / ".config" / "vulcanbench"
        envd.mkdir(parents=True)
        (envd / "claude-gate.env").write_text("CLAUDE_CODE_OAUTH_TOKEN=not-a-real-token\n")
        (envd / "deepseek.env").write_text("DEEPSEEK_API_KEY=not-a-real-key\n")

    def env(self, **extra: str) -> dict[str, str]:
        py_dir = str(Path(sys.executable).parent)
        env = {
            "HOME": str(self.home),
            "PATH": os.pathsep.join([py_dir, "/usr/bin", "/bin"]),
            "GATE_OUT": str(self.out),
            "GATE_POLL_S": "0.2",
            "FAKE_LOG": str(self.log),
            "LANG": "C",
        }
        env.update(extra)
        return env

    def run(self, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.script), *args],
            env=self.env(**extra),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def start(self, *args: str, **extra: str) -> subprocess.Popen[str]:
        return subprocess.Popen(
            ["bash", str(self.script), *args],
            env=self.env(**extra),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )

    def status(self, job: str) -> dict[str, object]:
        data: dict[str, object] = json.loads((self.out / f"{job}.status.json").read_text())
        return data

    def wait_phase(self, job: str, phase: str, timeout: float = 20.0) -> dict[str, object]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                st = self.status(job)
            except (OSError, json.JSONDecodeError):
                st = {}
            if st.get("phase") == phase:
                return st
            time.sleep(0.05)
        raise AssertionError(f"{job} never reached phase {phase}: {st}")

    def docker_calls(self) -> list[str]:
        p = self.log / "docker.log"
        return p.read_text().splitlines() if p.exists() else []


@pytest.fixture
def gate(tmp_path: Path) -> Gate:
    return Gate(tmp_path)


def test_refs_prints_one_json_line_per_reference(gate: Gate) -> None:
    r = gate.run("--refs")
    assert r.returncode == 0, r.stderr
    refs = [json.loads(line) for line in r.stdout.splitlines()]
    assert [x["name"] for x in refs] == [
        "astra",
        "fable",
        "opus",
        "sol62",
        "fable52",
        "terra",
        "dsflash",
        "astra63",
    ]
    assert refs[2] == {
        "name": "opus",
        "agent": "claude-code",
        "model": "claude-opus-5-5",
        "version": "2.1.302",
    }
    assert refs[3] == {
        "name": "sol62",
        "agent": "codex",
        "model": "gpt-6.2-sol",
        "version": "0.166.0",
    }
    # The release 1 board lineup, each on its Frontier v4 CLI pin.
    assert refs[4:7] == [
        {
            "name": "fable52",
            "agent": "claude-code",
            "model": "claude-fable-5-2",
            "version": "2.1.321",
        },
        {"name": "terra", "agent": "codex", "model": "gpt-6.1-terra", "version": "0.159.0"},
        {"name": "dsflash", "agent": "dsh", "model": "deepseek-flash", "version": "0.2.1-rc.2"},
    ]
    # GPT-6.3 Astra for the grid board (docs/DECISIONS.md 2026-12-14).
    assert refs[7] == {
        "name": "astra63",
        "agent": "codex",
        "model": "gpt-6.3-astra",
        "version": "0.177.4",
    }


def test_astra63_runs_gpt_63_astra_on_its_codex_pin(gate: Gate) -> None:
    # GPT-6.3 Astra: Codex 0.177.4 (the first pin whose catalog lists it here),
    # the gate's Codex config and web tools off, like the other Codex rows.
    r = gate.run("astra63", gate.task, GATE_EFFORT="max", GATE_EARLY_EXIT="0")
    assert r.returncode == 0, r.stdout + r.stderr
    job = f"astra63-max-{gate.task}"
    st = gate.status(job)
    assert st["phase"] == "done" and st["effort"] == "max"
    assert st["ref"] == "astra63" and st["agent"] == "codex" and st["model"] == "gpt-6.3-astra"
    argv = json.loads((gate.out / "jobs" / job / "argv.json").read_text())["argv"]
    assert argv[argv.index("-a") + 1] == "codex"
    assert argv[argv.index("-m") + 1] == "gpt-6.3-astra"
    aks = [argv[i + 1] for i, a in enumerate(argv) if a == "--ak"]
    assert "version=0.177.4" in aks and "disable_web_search=true" in aks
    assert any(a.startswith("config=") and a.endswith("codex-gate.toml") for a in aks)


def test_astra63_refuses_the_persistent_mode_and_ultra(gate: Gate) -> None:
    # "persistent" is a Codex reasoning mode of GPT-6.3 Astra, not a GATE_EFFORT
    # level; ultra stays blocked on every model. Neither starts harbor.
    for level in ("persistent", "ultra"):
        r = gate.run("astra63", gate.task, GATE_EFFORT=level)
        assert r.returncode == 2, r.stdout + r.stderr
        assert not (gate.out / "jobs" / f"astra63-{level}-{gate.task}").exists()


def test_sol62_at_max_effort_is_a_named_measurement(gate: Gate) -> None:
    # Release 1 top-effort measurement (decision R3): Codex 0.166.0, the gate's
    # Codex config and web tools off, and the level in the job name.
    r = gate.run("sol62", gate.task, GATE_EFFORT="max", GATE_EARLY_EXIT="0")
    assert r.returncode == 0, r.stdout + r.stderr
    job = f"sol62-max-{gate.task}"
    st = gate.status(job)
    assert st["phase"] == "done" and st["effort"] == "max"
    assert st["agent"] == "codex" and st["model"] == "gpt-6.2-sol"
    assert "effort=max" in r.stdout.splitlines()[0]
    argv = json.loads((gate.out / "jobs" / job / "argv.json").read_text())["argv"]
    assert argv[argv.index("--effort") + 1] == "max"
    assert argv[argv.index("-m") + 1] == "gpt-6.2-sol"
    aks = [argv[i + 1] for i, a in enumerate(argv) if a == "--ak"]
    assert "version=0.166.0" in aks and "disable_web_search=true" in aks
    assert any(a.startswith("config=") and a.endswith("codex-gate.toml") for a in aks)


def test_terra_runs_codex_0_159_0_with_the_gate_config(gate: Gate) -> None:
    # The launch lineup's Terra (R9) on its Frontier v4 pin, at its top level.
    r = gate.run("--refs")
    refs = {x["name"]: x for x in map(json.loads, r.stdout.splitlines())}
    assert refs["terra"] == {
        "name": "terra",
        "agent": "codex",
        "model": "gpt-6.1-terra",
        "version": "0.159.0",
    }
    r = gate.run("terra", gate.task, GATE_EFFORT="max", GATE_EARLY_EXIT="0")
    assert r.returncode == 0, r.stdout + r.stderr
    job = f"terra-max-{gate.task}"
    st = gate.status(job)
    assert st["phase"] == "done" and st["effort"] == "max" and st["model"] == "gpt-6.1-terra"
    data = json.loads((gate.out / "jobs" / job / "argv.json").read_text())
    argv = data["argv"]
    assert argv[argv.index("-a") + 1] == "codex"
    assert argv[argv.index("-m") + 1] == "gpt-6.1-terra"
    assert argv[argv.index("--effort") + 1] == "max"
    aks = [argv[i + 1] for i, a in enumerate(argv) if a == "--ak"]
    assert "version=0.159.0" in aks and "disable_web_search=true" in aks
    assert any(a.startswith("config=") and a.endswith("codex-gate.toml") for a in aks)
    assert data["env"] == {"CODEX_AUTH_JSON_PATH": str(gate.home / ".codex" / "auth.json")}


def test_medium_effort_keeps_the_gate_job_name(gate: Gate) -> None:
    r = gate.run("astra", gate.task, GATE_EFFORT="medium")
    assert r.returncode == 0, r.stdout + r.stderr
    assert gate.status(f"astra-{gate.task}")["effort"] == "medium"


def test_blocked_and_unknown_efforts_are_refused(gate: Gate) -> None:
    r = gate.run("sol62", gate.task, GATE_EFFORT="ultra")
    assert r.returncode == 2 and "blocked" in r.stderr
    assert gate.run("sol62", gate.task, GATE_EFFORT="extreme").returncode == 2
    # The blocked list is read from vulcanbench.toml.
    (gate.root / "vulcanbench.toml").write_text('[effort]\nblocked = ["ultra", "xhigh"]\n')
    r = gate.run("sol62", gate.task, GATE_EFFORT="xhigh")
    assert r.returncode == 2 and "blocked" in r.stderr
    assert not (gate.out / "jobs" / f"sol62-xhigh-{gate.task}").exists()


def test_normal_run_writes_phases_and_keeps_stdout_shape(gate: Gate) -> None:
    r = gate.run("astra", gate.task)
    assert r.returncode == 0, r.stdout + r.stderr
    job = f"astra-{gate.task}"
    st = gate.status(job)
    assert st["phase"] == "done" and st["exit_code"] == 0 and st["stop_reason"] is None
    assert st["solves"] == 0 and st["agent"] == "codex" and st["model"] == "gpt-6-astra"
    assert st["repo"] == "abc1234" and isinstance(st["harbor_pid"], int)
    lines = r.stdout.splitlines()
    assert lines[0].startswith(f"=== {gate.task} ") and "concurrency=2" in lines[0]
    assert sum(1 for line in lines if line.startswith("  ")) == 3
    assert any(line.startswith(f"--- {gate.task}: 0 solve(s)") for line in lines)
    assert lines[-1].startswith("=== DONE")
    # The sweep runs after every job, and harbor got the auth env, not the script's.
    assert any(
        "ps -aq --filter name=^demo-task-with-a-fairly-long-nam__" in c for c in gate.docker_calls()
    )
    argv = json.loads((gate.out / "jobs" / job / "argv.json").read_text())
    assert argv["env"] == {"CODEX_AUTH_JSON_PATH": str(gate.home / ".codex" / "auth.json")}
    assert (
        "--effort" in argv["argv"] and argv["argv"][argv["argv"].index("--effort") + 1] == "medium"
    )
    assert argv["argv"][argv["argv"].index("-k") + 1] == "3"
    # Provider-side web tools bypass the task's network allowlist, so they are off.
    aks = [argv["argv"][i + 1] for i, a in enumerate(argv["argv"]) if a == "--ak"]
    assert "disable_web_search=true" in aks
    # Codex also gets the gate config that turns off connected apps and plugins.
    cfg = [a.split("=", 1)[1] for a in aks if a.startswith("config=")]
    assert cfg and Path(cfg[0]).name == "codex-gate.toml" and Path(cfg[0]).is_file()
    assert "apps = false" in Path(cfg[0]).read_text()


def test_sigint_to_the_script_stops_harbor_within_seconds(gate: Gate) -> None:
    job = f"astra-{gate.task}"
    proc = gate.start("astra", gate.task, FAKE_HARBOR_MODE="hang")
    try:
        st = gate.wait_phase(job, "running")
        assert st["pid"] == proc.pid
        t0 = time.monotonic()
        os.kill(proc.pid, signal.SIGINT)
        out, _ = proc.communicate(timeout=30)
        assert time.monotonic() - t0 < 15, out
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 130, out
    assert (gate.out / "jobs" / job / "cancelled").read_text() == "sigint"
    st = gate.status(job)
    assert st["phase"] == "stopped" and st["stop_reason"] == "signal-INT"
    assert st["exit_code"] == 130
    assert "stop requested (SIGINT)" in out
    assert gate.docker_calls(), "the sandbox sweep must run on a signal stop"


def test_sigterm_is_handled_like_sigint(gate: Gate) -> None:
    job = f"astra-{gate.task}"
    proc = gate.start("astra", gate.task, FAKE_HARBOR_MODE="hang")
    try:
        gate.wait_phase(job, "running")
        os.kill(proc.pid, signal.SIGTERM)
        out, _ = proc.communicate(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 130, out
    assert gate.status(job)["stop_reason"] == "signal-TERM"


def test_early_reject_after_two_solves(gate: Gate) -> None:
    r = gate.run("astra", gate.task, FAKE_HARBOR_MODE="solve2")
    assert r.returncode == 0, r.stdout + r.stderr
    job = f"astra-{gate.task}"
    st = gate.status(job)
    assert st["phase"] == "done" and st["stop_reason"] == "early-reject" and st["solves"] == 2
    assert st["exit_code"] == 130  # harbor's own exit after SIGINT
    assert "two solves, early reject" in r.stdout
    assert (gate.out / "jobs" / job / "cancelled").exists()


def test_early_exit_off_runs_every_attempt(gate: Gate) -> None:
    r = gate.run("astra", gate.task, FAKE_HARBOR_MODE="solve3", GATE_EARLY_EXIT="0")
    assert r.returncode == 0, r.stdout + r.stderr
    st = gate.status(f"astra-{gate.task}")
    assert st["phase"] == "done" and not st["stop_reason"] and st["solves"] == 3
    assert "early exit off" in r.stdout and "early reject" not in r.stdout
    assert not (gate.out / "jobs" / f"astra-{gate.task}" / "cancelled").exists()


def test_infrastructure_failure_stops_the_run(gate: Gate) -> None:
    r = gate.run("astra", gate.task, FAKE_HARBOR_MODE="infra")
    assert r.returncode == 1, r.stdout + r.stderr
    job = f"astra-{gate.task}"
    st = gate.status(job)
    assert st["phase"] == "infra_failed"
    assert str(st["stop_reason"]).startswith("infra:demo-task-with-a-fairly-long-nam__t0")
    assert (gate.out / "jobs" / job / "cancelled").exists()


def test_provider_side_tool_use_is_an_infrastructure_failure(gate: Gate) -> None:
    # A solve that reached the account's connected apps is not a gate result.
    r = gate.run("astra", gate.task, FAKE_HARBOR_MODE="apps")
    assert r.returncode == 1, r.stdout + r.stderr
    st = gate.status(f"astra-{gate.task}")
    assert st["phase"] == "infra_failed"
    assert str(st["stop_reason"]).startswith("infra:demo-task-with-a-fairly-long-nam__t0")


def test_dedicated_gate_login_is_preferred(gate: Gate) -> None:
    gate_auth = gate.home / ".config" / "vulcanbench" / "codex-gate" / "auth.json"
    gate_auth.parent.mkdir(parents=True)
    gate_auth.write_text("{}")
    r = gate.run("astra", gate.task)
    assert r.returncode == 0, r.stdout + r.stderr
    argv = json.loads((gate.out / "jobs" / f"astra-{gate.task}" / "argv.json").read_text())
    assert argv["env"] == {"CODEX_AUTH_JSON_PATH": str(gate_auth)}


def test_refusals_before_harbor_starts(gate: Gate) -> None:
    assert gate.run("nope", gate.task).returncode == 2
    assert gate.run("astra", "missing-task").returncode == 2
    assert gate.run("astra", gate.task, GATE_ATTEMPTS="4").returncode == 2
    assert gate.run("astra", gate.task, GATE_EARLY_EXIT="no").returncode == 2
    (gate.out / "jobs" / f"astra-{gate.task}").mkdir(parents=True)
    r = gate.run("astra", gate.task)
    assert r.returncode == 2 and "exists; move it aside" in r.stderr


def test_preflight_only_reports_usage_without_starting(gate: Gate) -> None:
    r = gate.run("opus", gate.task, GATE_PREFLIGHT_ONLY="1", FAKE_UTIL="0.5")
    assert r.returncode == 0, r.stdout + r.stderr
    d = json.loads(r.stdout.strip().splitlines()[-1])
    assert d == {
        "model": "claude-opus-5-5",
        "status": "allowed",
        "max_utilization": 0.5,
        "windows": {"five_hour": 0.25, "seven_day": 0.5},
        "max_allowed": 0.85,
        "would_start": True,
    }
    assert not (gate.out / "jobs").exists() or not list((gate.out / "jobs").iterdir())

    r = gate.run("opus", gate.task, GATE_PREFLIGHT_ONLY="1", FAKE_UTIL="0.9")
    assert r.returncode == 2
    assert json.loads(r.stdout.strip())["would_start"] is False

    r = gate.run("fable", GATE_PREFLIGHT_ONLY="1", FAKE_RL_STATUS="rejected")
    assert r.returncode == 2 and json.loads(r.stdout.strip())["status"] == "rejected"

    r = gate.run("astra", GATE_PREFLIGHT_ONLY="1")
    assert r.returncode == 0
    assert json.loads(r.stdout.strip())["status"] == "not_applicable"


def test_usage_refusal_writes_infra_failed_status(gate: Gate) -> None:
    r = gate.run("opus", gate.task, FAKE_UTIL="0.95")
    assert r.returncode == 2
    st = gate.status(f"opus-{gate.task}")
    assert st["phase"] == "infra_failed" and st["stop_reason"] == "usage" and st["exit_code"] == 2
    assert not (gate.out / "jobs" / f"opus-{gate.task}").exists()


def test_preflight_only_fails_closed_without_a_rate_limit_event(gate: Gate) -> None:
    # 2026-11-03: the probe saw no event and the old pre-flight said would_start true.
    r = gate.run("opus", GATE_PREFLIGHT_ONLY="1", FAKE_PROBE="no-event")
    assert r.returncode == 2, r.stdout + r.stderr
    d = json.loads(r.stdout.strip())
    assert d["status"] == "unknown" and d["would_start"] is False
    assert d["note"] == "no rate-limit event in the probe"

    r = gate.run("opus", GATE_PREFLIGHT_ONLY="1", FAKE_PROBE="no-event", GATE_USAGE_OVERRIDE="1")
    assert r.returncode == 0, r.stdout + r.stderr
    d = json.loads(r.stdout.strip())
    assert d["status"] == "unknown" and d["would_start"] is True


def test_preflight_only_refuses_a_failed_probe_even_with_the_override(gate: Gate) -> None:
    for extra in ({}, {"GATE_USAGE_OVERRIDE": "1"}):
        r = gate.run("opus", GATE_PREFLIGHT_ONLY="1", FAKE_PROBE="disabled", **extra)
        assert r.returncode == 2, r.stdout + r.stderr
        d = json.loads(r.stdout.strip())
        assert d["status"] == "probe_error" and d["would_start"] is False
        assert "403" in d["note"] and "disabled Claude subscription access" in d["note"]


def test_run_without_a_rate_limit_event_is_refused_before_harbor(gate: Gate) -> None:
    job = f"opus-{gate.task}"
    r = gate.run("opus", gate.task, FAKE_PROBE="no-event")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "no rate-limit event in the probe; not starting" in r.stderr
    st = gate.status(job)
    assert st["phase"] == "infra_failed" and st["stop_reason"] == "usage-unknown"
    assert st["exit_code"] == 2 and st["harbor_pid"] is None
    assert not (gate.out / "jobs" / job).exists()


def test_run_without_a_rate_limit_event_starts_with_the_override(gate: Gate) -> None:
    r = gate.run("opus", gate.task, FAKE_PROBE="no-event", GATE_USAGE_OVERRIDE="1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "starting anyway (GATE_USAGE_OVERRIDE=1)" in r.stderr
    assert gate.status(f"opus-{gate.task}")["phase"] == "done"


def test_run_with_a_failed_probe_is_refused_even_with_the_override(gate: Gate) -> None:
    job = f"opus-{gate.task}"
    r = gate.run("opus", gate.task, FAKE_PROBE="disabled", GATE_USAGE_OVERRIDE="1")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "the probe call failed" in r.stderr
    st = gate.status(job)
    assert st["phase"] == "infra_failed" and st["stop_reason"] == "probe-error"
    assert not (gate.out / "jobs" / job).exists()


@pytest.mark.skipif(
    any(Path(d, "claude").exists() for d in ("/usr/local/bin", "/opt/homebrew/bin")),
    reason="the script puts these directories on PATH, so a real claude CLI would be found",
)
def test_no_claude_cli_fails_closed(gate: Gate) -> None:
    (gate.bin / "claude").unlink()
    r = gate.run("opus", GATE_PREFLIGHT_ONLY="1")
    assert r.returncode == 2
    assert json.loads(r.stdout.strip()) == {
        "model": "claude-opus-5-5",
        "status": "unknown",
        "would_start": False,
        "note": "no claude CLI on PATH",
    }


AUTH_FAILURE_LOGS = {
    "org-disabled-2026-11-03": DISABLED_AGENT_LOG,
    "authentication_failed": '{"type":"assistant","error":"authentication_failed"}\n',
    "billing_error": '{"type":"assistant","error":"billing_error"}\n',
    "rate_limit": '{"type":"assistant","error":"rate_limit"}\n',
    "status-401": '{"type":"result","is_error":true,"api_error_status":401}\n',
    "invalid-api-key": '{"type":"result","result":"Invalid API key \u00b7 Please run /login"}\n',
    "invalid-api-key-escaped": '{"type":"result","result":"Invalid API key \\u00b7 Please run /login"}\n',
    "expired-token": '{"type":"result","result":"OAuth token has expired. Please obtain a new'
    ' token or refresh your existing token."}\n',
    "low-credit": '{"type":"result","result":"Credit balance is too low"}\n',
}


@pytest.mark.parametrize("log", AUTH_FAILURE_LOGS.values(), ids=AUTH_FAILURE_LOGS.keys())
def test_claude_code_auth_failures_are_infrastructure(gate: Gate, log: str) -> None:
    r = gate.run("opus", gate.task, FAKE_HARBOR_MODE="agent-log", FAKE_AGENT_LOG=log)
    assert r.returncode == 1, r.stdout + r.stderr
    st = gate.status(f"opus-{gate.task}")
    assert st["phase"] == "infra_failed"
    assert str(st["stop_reason"]).startswith("infra:demo-task-with-a-fairly-long-nam__t0")


def test_auth_error_text_inside_a_tool_result_is_not_infrastructure(gate: Gate) -> None:
    # Code the agent reads arrives JSON-escaped inside a tool result, so the
    # structured patterns must not match it.
    log = (
        '{"type":"user","message":{"content":[{"type":"tool_result","content":'
        '"raise Err({\\"error\\":\\"authentication_failed\\",'
        '\\"api_error_status\\":401})"}]}}\n'
        '{"type":"result","is_error":false,"num_turns":40}\n'
    )
    r = gate.run("opus", gate.task, FAKE_HARBOR_MODE="agent-log", FAKE_AGENT_LOG=log)
    assert r.returncode == 0, r.stdout + r.stderr
    assert gate.status(f"opus-{gate.task}")["phase"] == "done"


def _argv(gate: Gate, job: str) -> tuple[list[str], dict[str, str]]:
    d = json.loads((gate.out / "jobs" / job / "argv.json").read_text())
    return d["argv"], d["env"]


def _aks(argv: list[str]) -> list[str]:
    return [argv[i + 1] for i, a in enumerate(argv) if a == "--ak"]


def test_fable52_runs_claude_code_2_1_321_after_the_usage_preflight(gate: Gate) -> None:
    r = gate.run("fable52", gate.task, GATE_EFFORT="max", GATE_EARLY_EXIT="0")
    assert r.returncode == 0, r.stdout + r.stderr
    job = f"fable52-max-{gate.task}"
    assert "=== usage preflight claude-fable-5-2: allowed" in r.stdout
    argv, env = _argv(gate, job)
    assert argv[argv.index("-a") + 1] == "claude-code"
    assert argv[argv.index("-m") + 1] == "claude-fable-5-2"
    assert argv[argv.index("--effort") + 1] == "max"
    assert "version=2.1.321" in _aks(argv) and "disable_web_search=true" in _aks(argv)
    assert argv[argv.index("--env-file") + 1].endswith("claude-gate.env")
    assert env == {"CLAUDE_FORCE_OAUTH": "1"}
    st = gate.status(job)
    assert st["agent"] == "claude-code" and st["model"] == "claude-fable-5-2"


def test_fable52_is_refused_when_the_usage_window_is_full(gate: Gate) -> None:
    r = gate.run("fable52", gate.task, GATE_EFFORT="max", FAKE_UTIL="0.95")
    assert r.returncode == 2
    assert gate.status(f"fable52-max-{gate.task}")["stop_reason"] == "usage"
    r = gate.run("fable52", GATE_PREFLIGHT_ONLY="1", FAKE_PROBE="no-event")
    assert r.returncode == 2 and json.loads(r.stdout.strip())["model"] == "claude-fable-5-2"


def test_terra_passes_the_codex_login_and_gate_config_to_harbor(gate: Gate) -> None:
    r = gate.run("terra", gate.task, GATE_EFFORT="max", GATE_EARLY_EXIT="0")
    assert r.returncode == 0, r.stdout + r.stderr
    argv, env = _argv(gate, f"terra-max-{gate.task}")
    assert argv[argv.index("-a") + 1] == "codex"
    assert argv[argv.index("-m") + 1] == "gpt-6.1-terra"
    aks = _aks(argv)
    assert "version=0.159.0" in aks and "disable_web_search=true" in aks
    assert any(a.startswith("config=") and a.endswith("codex-gate.toml") for a in aks)
    assert env == {"CODEX_AUTH_JSON_PATH": str(gate.home / ".codex" / "auth.json")}


def test_dsflash_runs_the_custom_dsh_agent(gate: Gate) -> None:
    r = gate.run("dsflash", gate.task, GATE_EFFORT="max", GATE_EARLY_EXIT="0")
    assert r.returncode == 0, r.stdout + r.stderr
    job = f"dsflash-max-{gate.task}"
    argv, env = _argv(gate, job)
    assert argv[argv.index("-a") + 1] == "harbor_dsh_agent:DeepSeekHarness"
    assert argv[argv.index("-m") + 1] == "deepseek-flash"
    assert argv[argv.index("--effort") + 1] == "max"
    aks = _aks(argv)
    assert "version=0.2.1-rc.2" in aks and "disable_web_search=true" in aks
    assert argv[argv.index("--env-file") + 1] == str(
        gate.home / ".config" / "vulcanbench" / "deepseek.env"
    )
    assert argv[argv.index("--allow-agent-host") + 1] == "api.deepseek.com"
    # harbor imports the agent from scripts/frontier-v5.
    assert env["PYTHONPATH"].split(os.pathsep)[0] == str(gate.root / "scripts" / "frontier-v5")
    st = gate.status(job)
    assert st["agent"] == "dsh" and st["model"] == "deepseek-flash" and st["phase"] == "done"
    assert "version=0.2.1-rc.2" in r.stdout.splitlines()[0]


@pytest.mark.parametrize("effort", ["medium", "xhigh"])
def test_dsflash_refuses_levels_dsh_does_not_take(gate: Gate, effort: str) -> None:
    r = gate.run("dsflash", gate.task, GATE_EFFORT=effort)
    assert r.returncode == 2 and "low, high or max" in r.stderr
    assert not (gate.out / "jobs").exists() or not list((gate.out / "jobs").iterdir())


def test_dsflash_needs_its_key_file(gate: Gate) -> None:
    (gate.home / ".config" / "vulcanbench" / "deepseek.env").unlink()
    r = gate.run("dsflash", gate.task, GATE_EFFORT="max")
    assert r.returncode == 2 and "deepseek.env missing" in r.stderr
    r = gate.run(
        "dsflash",
        GATE_PREFLIGHT_ONLY="1",
        GATE_EFFORT="max",
        DSH_GATE_ENV=str(gate.home / "other.env"),
    )
    assert r.returncode == 2


def test_dsflash_preflight_only_is_not_applicable(gate: Gate) -> None:
    r = gate.run("dsflash", GATE_PREFLIGHT_ONLY="1", GATE_EFFORT="high")
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout.strip())["status"] == "not_applicable"


def test_dsh_infra_marker_stops_the_run(gate: Gate) -> None:
    log = "VULCANBENCH_INFRA: dsh error event QUOTA\n"
    r = gate.run(
        "dsflash", gate.task, GATE_EFFORT="max", FAKE_HARBOR_MODE="agent-log", FAKE_AGENT_LOG=log
    )
    assert r.returncode == 1, r.stdout + r.stderr
    st = gate.status(f"dsflash-max-{gate.task}")
    assert st["phase"] == "infra_failed"
    assert str(st["stop_reason"]).startswith("infra:demo-task-with-a-fairly-long-nam__t0")


def test_a_codex_error_event_is_not_infrastructure(gate: Gate) -> None:
    # The dsh guard matches only the agent's own marker line, never an
    # "error" event, which Codex also emits for transient stream errors.
    log = '{"type":"error","message":"stream error: SERVER: retrying"}\n'
    r = gate.run("terra", gate.task, FAKE_HARBOR_MODE="agent-log", FAKE_AGENT_LOG=log)
    assert r.returncode == 0, r.stdout + r.stderr
    assert gate.status(f"terra-{gate.task}")["phase"] == "done"


def test_marker_text_inside_a_json_line_is_not_infrastructure(gate: Gate) -> None:
    log = '{"type":"tool/result","text":"VULCANBENCH_INFRA: planted"}\n'
    r = gate.run(
        "dsflash", gate.task, GATE_EFFORT="max", FAKE_HARBOR_MODE="agent-log", FAKE_AGENT_LOG=log
    )
    assert r.returncode == 0, r.stdout + r.stderr


CODEX_CYBER_FLAG = (
    '{"type":"item.completed","item":{"type":"command_execution"}}\n'
    '{"type":"error","message":"This content was flagged for possible cybersecurity risk. If'
    ' this seems wrong, try rephrasing your request."}\n'
    '{"type":"turn.failed","error":{"message":"This content was flagged for possible'
    ' cybersecurity risk."}}\n'
)
CLAUDE_FALLBACK = (
    '{"type":"system","subtype":"model_refusal_fallback","fallback_model":"claude-opus-4-8"}\n'
    '{"type":"result","is_error":false,"num_turns":40}\n'
)


@pytest.mark.parametrize(
    "ref,log",
    [("terra", CODEX_CYBER_FLAG), ("fable52", CLAUDE_FALLBACK)],
    ids=["codex-cyber-flag", "claude-refusal-fallback"],
)
def test_safety_refusal_is_recorded_not_infrastructure(gate: Gate, ref: str, log: str) -> None:
    r = gate.run(
        ref, gate.task, GATE_EFFORT="max", FAKE_HARBOR_MODE="agent-log", FAKE_AGENT_LOG=log
    )
    assert r.returncode == 0, r.stdout + r.stderr
    st = gate.status(f"{ref}-max-{gate.task}")
    assert st["phase"] == "done" and st["stop_reason"] is None
    assert st["safety_refusals"] == 1
    assert st["safety_refusal_trials"] == ["demo-task-with-a-fairly-long-nam__t0"]
    assert "demo-task-with-a-fairly-long-nam__t0: safety refusal" in r.stdout
    assert "infrastructure failure" not in r.stdout


def test_safety_refusal_from_harbors_exception(gate: Gate) -> None:
    r = gate.run("sol62", gate.task, FAKE_EXCEPTION="AgentSafetyRefusalError")
    assert r.returncode == 0, r.stdout + r.stderr
    assert gate.status(f"sol62-{gate.task}")["safety_refusals"] == 1


def test_no_safety_refusal_by_default_or_in_tool_output(gate: Gate) -> None:
    r = gate.run("astra", gate.task)
    assert gate.status(f"astra-{gate.task}")["safety_refusals"] == 0
    assert "safety refusal" not in r.stdout
    # Code the agent reads that mentions the flag is not a refusal.
    log = (
        '{"type":"item.completed","item":{"type":"command_execution","aggregated_output":'
        '"msg = \\"flagged for possible cybersecurity risk\\"; subtype=model_refusal_fallback"}}\n'
    )
    r = gate.run("terra", gate.task, FAKE_HARBOR_MODE="agent-log", FAKE_AGENT_LOG=log)
    assert r.returncode == 0 and gate.status(f"terra-{gate.task}")["safety_refusals"] == 0
