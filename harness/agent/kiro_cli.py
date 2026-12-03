"""Kiro CLI adapter: Amazon's own agent for Amazon Ergo, subscription sign-in.

Kiro CLI is Amazon's terminal coding agent and the harness Amazon ships Ergo
in; Ergo is in Kiro's model list as ``amazon-ergo`` ("Experimental preview").
VulcanBench runs Kiro's V3 headless mode (``kiro-cli chat --v3
--no-interactive``) from a pinned, hash-checked binary, inside the same macOS
outer sandbox as Antigravity, Kimi Code and Mirror.

Run settings (owner decisions 2026-12-01, docs/DECISIONS.md):

- Billing is the owner's Kiro Pro plan through Kiro's Google sign-in, not an
  API key (``KIRO_API_KEY`` is never passed). Kiro meters runs in credits and
  reports no token counts anywhere (stream, session files or logs), so token
  fields stay zero, the API-equivalent cost is unavailable (no ``kiro:`` price
  alias) and each run's credits are recorded instead.
- Ergo runs at Kiro's default, with no ``--effort`` (amendment 2026-12-03).
  Kiro listed low, medium, high, xhigh and max for Ergo on 2026-12-01 and
  withdrew them for Ergo only on 2026-12-02 ("offers no effort levels"); the
  saved ``effortLevel`` never proved a level reached the model, and Ergo may
  have a single setting. The run's ``session.json`` must show no
  ``effortLevel``. A model with listed levels still takes ``--effort``, and
  the level read back from ``session.json`` must match.
- Web tools are off, as for every harness on the board. A custom agent lists
  the default agent's file and shell tools only; ``excludedTools`` drops the
  ``web`` category and permission rules deny web fetch, web search, MCP and
  subagents. Kiro's on-demand loader (``load_resource``) offers only tools in
  that list, and any call to a tool outside the allowlist voids the run.
- Headless runs need ``--trust-all-tools`` (no one is there to approve a
  call); the outer sandbox is the boundary. Kiro's own ``--sandbox`` stays off
  because it is sandbox-exec too, which cannot nest.

Each run gets a private ``KIRO_HOME`` (Kiro's directory for settings, agents,
sessions and memories), so no prior session, memory or setting is visible to
the run, and the operator's real ``~/.kiro`` is denied. The sign-in token is
not under ``KIRO_HOME``: Kiro keeps it in ``~/Library/Application
Support/kiro-cli/data.sqlite3``, which the run may write (token refresh and
Kiro's bundled runtime live there) and the archive never copies. Updates are
off in the run's settings, and the pin directory is not writable in the sandbox.

Imported lazily by cli_agents to avoid circular adapter registration.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

from harness.agent.cli_agents import (
    CliAgentOutcome,
    HarnessCapabilities,
    HarnessPreflight,
    _subscription_env,
)
from harness.agent.deepseek_harness import sandbox_context
from harness.agent.muse_code import boundary_profile
from harness.agent.providers import ProviderError
from harness.redaction import sanitize

VERSION = "3.8.1"
# sha256 of the universal (x86_64 + arm64) ``kiro-cli`` 3.8.1 from Kiro's
# official installer (cli.kiro.dev/install), pinned 2026-12-01.
BINARY_SHA256 = "433df44c1e94a4c3c90008b99fbd3e323977c24f6b08d0695aeb95f5f479f2c6"
DEFAULT_BINARY = Path.home() / f".local/share/vulcanbench/kiro-cli-{VERSION}/kiro-cli"
BINARY_ENV = "VULCANBENCH_KIRO_BIN"
PLAN_NAME = "Kiro Pro+"
# VulcanBench model spec -> Kiro model id (`kiro-cli chat --list-models`).
MODELS = {"amazon-ergo": "amazon-ergo"}
# The effort levels Kiro lists for each model; empty = Kiro's default only, no --effort.
# Ergo: low..max listed 2026-12-01, withdrawn for Ergo on 2026-12-02 (docs/DECISIONS.md).
EFFORTS: dict[str, frozenset[str]] = {"amazon-ergo": frozenset()}
AGENT_NAME = "vulcanbench"
# Kiro V3's read, write and shell built-ins, by tool id (kiro.dev/docs/tools).
AGENT_TOOLS = (
    "read_file",
    "list_directory",
    "file_search",
    "grep_search",
    "code",
    "fs_write",
    "fs_append",
    "str_replace",
    "delete_file",
    "execute_bash",
)
# Tools a run may call: the list plus Kiro's on-demand loader, which only
# offers tools from the list.
ALLOWED_TOOLS = frozenset({*AGENT_TOOLS, "load_resource", "tool_call"})
AGENT = {
    "name": AGENT_NAME,
    "description": "Kiro's default agent with its file and shell tools only.",
    "tools": list(AGENT_TOOLS),
    "excludedTools": ["web"],
    "includeMcpJson": False,
    "includePowers": False,
    "permissions": {
        "rules": [
            {"capability": "web_fetch", "effect": "deny"},
            {"capability": "web_search", "effect": "deny"},
            {"capability": "mcp", "effect": "deny"},
            {"capability": "subagent", "effect": "deny"},
        ]
    },
}
SETTINGS = {
    "app.disableAutoupdates": True,
    "telemetry.enabled": False,
    "chat.agentEngine": "v3",
}
APP_SUPPORT = Path.home() / "Library/Application Support/kiro-cli"
# Kiro 3.8.1 can create the session before its model list arrives; it then drops
# --effort with this stderr warning and runs at no explicit level. The adapter
# kills that launch at once and starts again, at most this many launches.
EFFORT_REFUSED = "failed to set effort"
EFFORT_ATTEMPTS = 3
TURN_CAP_STOP = "max_turn_requests"
TURN_REQUEST_CAP = 300  # observed 2026-12-02 (tallycore, depotcore Low); Kiro 3.8.1
# Failures that are the account, the plan's credits or the service, not the model's work.
INFRA_MARKERS = (
    "not logged in",
    "log in",
    "sign in",
    "expired",
    "credit",
    "quota",
    "rate limit",
    "usage limit",
    "limit exceeded",
    "throttl",
    "429",
    "502",
    "503",
    "unavailable",
    "internal server",
    "timed out",
    "ECONNRESET",
    "TRANSIENT",
    "network error",
    "connection was interrupted",
    "offers no effort levels",
)
_SESSION_ID = re.compile(r"sess_[0-9a-f-]{36}")


def agent_json() -> str:
    return json.dumps(AGENT, indent=2, sort_keys=True) + "\n"


def pinned_binary() -> Path:
    """The kiro-cli executable, refused unless it is the pinned build."""
    binary = Path(os.environ.get(BINARY_ENV) or DEFAULT_BINARY)
    if not binary.is_absolute() or not binary.is_file() or not os.access(binary, os.X_OK):
        raise ProviderError(f"No executable kiro-cli {VERSION} at {binary} (set {BINARY_ENV})")
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    if digest != BINARY_SHA256:
        raise ProviderError(f"kiro-cli binary SHA256 mismatch: adapter pins {VERSION}")
    return binary.resolve()


def private_kiro_home(scratch: Path) -> Path:
    """A per-run KIRO_HOME: the custom agent and settings, nothing else."""
    home = scratch / "kiro-home"
    (home / "agents").mkdir(parents=True)
    (home / "settings").mkdir()
    (home / "agents" / f"{AGENT_NAME}.json").write_text(agent_json())
    (home / "settings/cli.json").write_text(json.dumps(SETTINGS, sort_keys=True))
    return home


def run_profile(workspace: Path, scratch: Path) -> str:
    """The shared outer sandbox, plus Kiro's sign-in store writable and ~/.kiro denied."""
    real = (Path.home() / ".kiro").resolve()
    return (
        boundary_profile(workspace, scratch)
        + f"(allow file-write* (subpath {json.dumps(str(APP_SUPPORT.resolve()))}))\n"
        + f"(deny file-read* file-write* (subpath {json.dumps(str(real))}))\n"
    )


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _credits(entries: Any) -> float:
    """Sum of a Kiro credit list ([{"value"|"usage": n, "unit": "credit"}])."""
    total = 0.0
    for entry in entries or []:
        if not isinstance(entry, dict) or entry.get("unit") != "credit":
            raise ProviderError(f"Unexpected Kiro usage entry: {entry!r}")
        value = entry.get("value", entry.get("usage"))
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ProviderError("Invalid Kiro credit value")
        total += float(value)
    return total


class _Stream:
    """What a run's stream-json established: session, credits, outcome, answer."""

    def __init__(self) -> None:
        self.session_id: str | None = None
        self.engine: str | None = None
        self.credits: float | None = None
        self.finished: dict[str, Any] | None = None
        self.error: dict[str, Any] | None = None
        self.text: list[str] = []
        self.sandbox: set[str] = set()

    def feed(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        data = _dict(event.get("data"))
        if isinstance(data.get("sessionId"), str) and not self.session_id:
            self.session_id = data["sessionId"]
        if kind == "runStarted":
            self.engine = data.get("engine")
        elif kind == "sandboxStatus":
            self.sandbox.add(str(data.get("status")))
        elif kind == "metadata" and "meteringUsage" in data:
            self.credits = (self.credits or 0.0) + _credits(data["meteringUsage"])
        elif kind == "runFinished":
            self.finished = data
        elif kind == "runError":
            self.error = data
        elif kind == "sessionUpdate":
            update = _dict(data.get("update"))
            content = _dict(update.get("content"))
            if update.get("sessionUpdate") == "agent_message_chunk" and isinstance(
                content.get("text"), str
            ):
                self.text.append(content["text"])


class _Session:
    """What Kiro saved for the run: settings it ran with, tools called, credits."""

    def __init__(self, directory: Path | None) -> None:
        self.directory = directory
        self.meta: dict[str, Any] = {}
        self.tools: list[str] = []
        self.credits = 0.0
        self.requests = 0
        self.credit_split: dict[str, Any] = {}
        if directory is None:
            return
        meta = directory / "session.json"
        if meta.is_file():
            self.meta = json.loads(meta.read_text())
        messages = directory / "messages.jsonl"
        if not messages.is_file():
            return
        for line in messages.read_text(errors="replace").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            payload = row.get("payload") if isinstance(row, dict) else None
            if not isinstance(payload, dict):
                continue
            if payload.get("type") == "tool_call":
                self.tools.append(str(payload.get("toolName")))
            elif payload.get("type") == "usage_summary":
                for turn in payload.get("promptTurnSummaries") or []:
                    self.credits += _credits([turn])
                self.requests += len(payload.get("requestIds") or [])
            elif payload.get("type") == "session_metadata" and payload.get("key") == "creditSplit":
                self.credit_split = payload.get("value") or {}


class _Launch:
    """One Kiro process: its private home, what it streamed and how it ended."""

    def __init__(self, *, scratch: Path, home: Path, profile: str, proc: Any) -> None:
        self.scratch = scratch
        self.home = home
        self.profile = profile
        self.proc = proc
        self.stream = _Stream()
        self.errors: list[str] = []
        self.effort_refused = False
        self.refusal: str | None = None


def sanitize_records(text: str, *, lines: bool = True) -> str:
    """Redact a JSON file or JSON-lines text record by record.

    ``sanitize`` caps every string at ``MAX_FIELD_CHARS``; applied to a whole
    file it kept only the first 20,000 characters of a session transcript (the
    Ergo sweep's first run lost all but 3 of its tool calls that way). Each JSON
    document or line is sanitized as an object instead, so only an oversized
    field is shortened, and any other line on its own. ``lines=False`` reads
    the text as one JSON document (``session.json``).
    """
    if not lines:
        try:
            return json.dumps(sanitize(json.loads(text)), indent=1) + "\n"
        except json.JSONDecodeError:
            pass
    out = []
    for line in text.splitlines():
        try:
            out.append(json.dumps(sanitize(json.loads(line))))
        except json.JSONDecodeError:
            out.append(str(sanitize(line)))
    return "\n".join(out) + ("\n" if out else "")


def find_session(home: Path, session_id: str | None) -> Path | None:
    if not session_id or not _SESSION_ID.fullmatch(session_id):
        return None
    found = sorted((home / "sessions").glob(f"*/{session_id}"))
    return found[0] if len(found) == 1 and found[0].is_dir() else None


class KiroAdapter:
    harness_id = "kiro"

    def capabilities(self) -> HarnessCapabilities:
        return HarnessCapabilities(
            self.harness_id,
            "Kiro CLI",
            "kiro-cli",
            True,
            False,
            True,
            True,
            False,
            "macOS outer sandbox; private KIRO_HOME; isolated writes; repository read deny",
        )

    def preflight(self) -> HarnessPreflight:
        try:
            binary = pinned_binary()
        except ProviderError as exc:
            return HarnessPreflight(self.harness_id, False, None, False, None, detail=str(exc))
        scratch = Path(tempfile.mkdtemp(prefix="vb-kiro-preflight-"))
        try:
            env = _subscription_env()
            env["KIRO_HOME"] = str(private_kiro_home(scratch))
            found = subprocess.run(
                [str(binary), "whoami", "--format", "json"],
                capture_output=True,
                text=True,
                env=env,
                timeout=60,
                check=False,
            )
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        try:
            who = json.loads(found.stdout) if found.returncode == 0 else {}
        except json.JSONDecodeError:
            who = {}
        signed_in = bool(who.get("accountType"))
        return HarnessPreflight(
            self.harness_id,
            True,
            VERSION,
            signed_in,
            "subscription" if signed_in else None,
            plan_name=PLAN_NAME if signed_in else None,
            detail=(
                f"Kiro sign-in present ({who.get('provider', 'unknown')}); "
                "credits are checked by the run"
                if signed_in
                else "Kiro is not signed in: run `kiro-cli login`"
            ),
        )

    def run_task(self, **kwargs: Any) -> CliAgentOutcome:
        return self._run(**kwargs)

    def _run(  # noqa: PLR0912, PLR0915 - one process lifecycle and receipt archive
        self,
        *,
        workspace: str | Path,
        prompt: str,
        model: str,
        priced_spec: Any,
        max_turns: int,
        collector: Any,
        stream_log_path: str | Path | None = None,
        timeout_s: float | None = None,
        network: bool = False,
        max_run_cost: float | None = None,
        effort: str | None = None,
        agent_container: Any = None,
        **kwargs: Any,
    ) -> CliAgentOutcome:
        del kwargs, max_turns, priced_spec
        if agent_container:
            raise ProviderError("kiro runs locally under the outer sandbox, not in a container")
        if network:
            raise ProviderError("kiro runs keep web tools off; network tasks are not supported")
        if max_run_cost is not None:
            raise ProviderError("kiro reports credits, not tokens; there is no live cost cap")
        if model not in MODELS:
            raise ProviderError(f"kiro model {model!r} is not configured for VulcanBench")
        if not EFFORTS[model]:
            if effort is not None:
                raise ProviderError(
                    f"kiro offers no effort levels for {model}; run it without --effort "
                    "(Kiro's default)"
                )
        elif effort not in EFFORTS[model]:
            levels = ", ".join(sorted(EFFORTS[model]))
            raise ProviderError(f"kiro {model} requires an explicit effort: {levels}")
        if timeout_s is None or timeout_s <= 0:
            raise ProviderError("kiro requires a positive wall-clock timeout")
        if not stream_log_path:
            raise ProviderError("kiro runs need a stream log path to archive the full trace")
        binary = pinned_binary()
        kiro_model = MODELS[model]
        workspace = Path(workspace).resolve()
        outcome = CliAgentOutcome(
            harness=self.harness_id,
            requested_model=model,
            session_id=None,
            harness_version=VERSION,
            auth_method="kiro-subscription",
            plan_name=PLAN_NAME,
            execution_boundary=(
                "macOS outer sandbox; private KIRO_HOME (sign-in store in Application Support "
                "writable); custom agent with the default file and shell tools; web, MCP and "
                "subagents excluded and denied; --trust-all-tools; Kiro sandbox off; "
                "workspace/session writes; shared-temp/checkout/~/.kiro read deny; explicit "
                "TMPDIR context; updates off, pin directory not writable; shell network not isolated"
            ),
        )
        deadline = time.monotonic() + timeout_s
        discarded: list[dict[str, Any]] = []
        for attempt in range(1, EFFORT_ATTEMPTS + 1):
            launch = self._launch(
                binary=binary,
                workspace=workspace,
                prompt=prompt,
                kiro_model=kiro_model,
                effort=effort,
                collector=collector,
                model=model,
                outcome=outcome,
                stream_log_path=Path(stream_log_path),
                timeout_s=max(deadline - time.monotonic(), 1.0),
                attempt=attempt,
            )
            if not launch.effort_refused:
                break
            # Kiro created the session before its model list arrived and dropped
            # --effort ("offers no effort levels"); the process was killed on that
            # warning, before the model worked. Start again in a fresh KIRO_HOME.
            discarded.append(
                {
                    "attempt": attempt,
                    "session_id": launch.stream.session_id,
                    "credits": launch.stream.credits,
                    "warning": launch.refusal,
                }
            )
            collector.record("kiro_effort_retry", discarded[-1])
            shutil.rmtree(launch.scratch, ignore_errors=True)
        else:
            raise ProviderError(
                f"kiro dropped --effort {effort} on {EFFORT_ATTEMPTS} launches "
                "(model list not loaded at session start); infrastructure, not a result"
            )
        stream, home, errors, proc = launch.stream, launch.home, launch.errors, launch.proc
        outcome.session_id = stream.session_id
        session = _Session(find_session(home, stream.session_id))
        self._archive(Path(stream_log_path).parent, home, session, errors, launch.profile)
        shutil.rmtree(launch.scratch, ignore_errors=True)
        meta = session.meta
        credits = stream.credits if stream.credits is not None else session.credits
        outcome.cli_reported_credits = round(credits, 6) if session.directory else None
        outcome.num_turns = session.requests or None
        outcome.reported_effort = meta.get("effortLevel")
        served = meta.get("modelId")
        collector.record(
            "kiro_usage",
            {
                "credits": outcome.cli_reported_credits,
                "session_credits": round(session.credits, 6),
                "credit_split": session.credit_split,
                "model_requests": session.requests,
                "tools": session.tools,
                "engine": stream.engine,
                "kiro_sandbox": sorted(stream.sandbox),
                "served_model": served,
                "effort_level": meta.get("effortLevel"),
                "agent": meta.get("agentMode"),
                "discarded_launches": discarded,
            },
        )
        if stream.text:
            collector.record("assistant_text", {"text": "".join(stream.text)})
        if session.directory is not None:
            if served != kiro_model:
                raise ProviderError(f"kiro served {served!r}, run asked for {kiro_model!r}")
            if meta.get("effortLevel") != effort:
                raise ProviderError(
                    f"kiro ran effort {meta.get('effortLevel')!r}, run asked for {effort!r}"
                )
            if meta.get("agentMode") != AGENT_NAME:
                raise ProviderError(f"kiro ran agent {meta.get('agentMode')!r}, not {AGENT_NAME!r}")
        outcome.reported_model = model if served == kiro_model else None
        outcome.model_identity_confidence = (
            "harness-recorded" if served == kiro_model else "requested-only"
        )
        outside = sorted(set(session.tools) - ALLOWED_TOOLS)
        if outside:
            raise ProviderError(
                f"kiro called tools outside the allowlist ({', '.join(outside)}); "
                "this run is not a result"
            )
        if stream.sandbox - {"disabled"}:
            raise ProviderError(f"kiro's own sandbox reported {sorted(stream.sandbox)}")
        finished = stream.finished or {}
        status = finished.get("status")
        outcome.finished = bool(
            status == "success"
            and finished.get("stopReason") == "end_turn"
            and proc.returncode == 0
            and not outcome.timed_out
        )
        # Kiro ends a turn after TURN_REQUEST_CAP model requests (no setting changes it). Like a
        # timeout, that is the harness's own budget running out: the workspace is graded as is.
        capped = bool(
            status == "success"
            and finished.get("stopReason") == TURN_CAP_STOP
            and proc.returncode == 0
            and not outcome.timed_out
        )
        outcome.subtype = (
            "completed"
            if outcome.finished
            else "max_turns"
            if capped
            else f"exit-{proc.returncode}"
        )
        if (outcome.finished or capped) and session.directory is None:
            # A run that answered without its session record cannot be audited and must not be scored.
            raise ProviderError("kiro run has no auditable session: session.json not found")
        if not (outcome.timed_out or outcome.finished or capped):
            detail = ("".join(errors) + "\n" + json.dumps(stream.error or finished, default=str))[
                -2000:
            ]
            infra = any(marker.lower() in detail.lower() for marker in INFRA_MARKERS)
            raise ProviderError(
                f"kiro {'service or credit failure' if infra else 'failed'}, "
                f"exit={proc.returncode}, status={status}: {detail[:500]}"
            )
        collector.record("cli_agent_result", outcome.summary())
        return outcome

    def _launch(  # noqa: PLR0915 - one Kiro process and what it streamed
        self,
        *,
        binary: Path,
        workspace: Path,
        prompt: str,
        kiro_model: str,
        effort: str | None,
        collector: Any,
        model: str,
        outcome: CliAgentOutcome,
        stream_log_path: Path,
        timeout_s: float,
        attempt: int,
    ) -> _Launch:
        scratch = Path(tempfile.mkdtemp(prefix="vb-kiro-session-")).resolve()
        (scratch / "tmp").mkdir()
        home = private_kiro_home(scratch)
        env = _subscription_env()
        env.update(
            {
                "KIRO_HOME": str(home),
                "TMPDIR": str(scratch / "tmp"),
                "TMP": str(scratch / "tmp"),
                "TEMP": str(scratch / "tmp"),
            }
        )
        env.pop("KIRO_API_KEY", None)
        profile = run_profile(workspace, scratch)
        profile_path = scratch / "boundary.sb"
        profile_path.write_text(profile)
        # Headless mode takes the task as an argument; it reaches the process
        # table, which on this single-operator host shows nothing new.
        cmd = [
            "/usr/bin/sandbox-exec",
            "-f",
            str(profile_path),
            str(binary),
            "chat",
            "--v3",
            "--no-interactive",
            "--agent",
            AGENT_NAME,
            "--model",
            kiro_model,
            *(["--effort", effort] if effort is not None else []),
            "--trust-all-tools",
            "--output-format",
            "stream-json",
            sandbox_context(scratch) + prompt,
        ]
        collector.record(
            "cli_agent_start",
            {
                "harness": self.harness_id,
                "attempt": attempt,
                "argv": [*cmd[:-1], "<task prompt>"],
                "harness_version": VERSION,
                "binary_sha256": BINARY_SHA256,
                "requested_model": model,
                "kiro_model": kiro_model,
                "requested_effort": effort,
                "billing": "subscription",
                "plan": PLAN_NAME,
                "agent_json": AGENT,
                "settings": SETTINGS,
                "max_turns_note": (
                    f"Kiro ends a turn at {TURN_REQUEST_CAP} model requests (not configurable); "
                    "a capped run is graded as is, subtype max_turns"
                ),
            },
        )
        proc = subprocess.Popen(
            cmd,
            cwd=workspace,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        launch = _Launch(scratch=scratch, home=home, profile=profile, proc=proc)
        assert proc.stdout is not None and proc.stderr is not None
        stdout, stderr = proc.stdout, proc.stderr

        def kill() -> None:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)

        def drain() -> None:
            for line in stderr:
                launch.errors.append(line)
                if EFFORT_REFUSED in line and not launch.effort_refused:
                    launch.effort_refused = True
                    launch.refusal = line.strip()[:300]
                    kill()

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()

        def on_timeout() -> None:
            outcome.timed_out = True
            kill()

        timer = threading.Timer(timeout_s, on_timeout)
        timer.daemon = True
        timer.start()
        try:
            with stream_log_path.open("w") as log:
                for line in stdout:
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    launch.stream.feed(event)
                    log.write(json.dumps({**sanitize(event), "vb_received_at": time.time()}) + "\n")
                    log.flush()
            proc.wait()
        finally:
            timer.cancel()
            if proc.poll() is None:
                kill()
                proc.wait()
            reader.join(timeout=5)
        return launch

    @staticmethod
    def _archive(
        run_dir: Path, home: Path, session: _Session, errors: list[str], profile: str
    ) -> None:
        """Keep the run's session record and logs; nothing else from KIRO_HOME.

        Only named paths are copied. The workspace snapshots Kiro keeps beside the
        session are left out (the run directory has the final diff), and nothing
        from Application Support, where the sign-in token lives, is ever read.
        """
        archive = run_dir / "kiro-session"
        archive.mkdir(exist_ok=True)
        if session.directory is not None:
            for name in ("session.json", "messages.jsonl"):
                path = session.directory / name
                if path.is_file():
                    text = path.read_text(errors="replace")
                    lines = name.endswith(".jsonl")
                    (archive / name).write_text(sanitize_records(text, lines=lines))
        for path in sorted((home / "logs").glob("*/*.log")):
            target = archive / "log" / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(sanitize_records(path.read_text(errors="replace")))
        (archive / "stderr.txt").write_text(sanitize_records("".join(errors)))
        (archive / "boundary.sb").write_text(profile)
        (archive / f"{AGENT_NAME}.json").write_text(agent_json())
        (archive / "cli.json").write_text(json.dumps(SETTINGS, sort_keys=True))
