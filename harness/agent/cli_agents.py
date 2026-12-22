"""Run models inside their own agent CLI (subscription billing).

``claude-code:<model>``, ``codex:<model>``, ``cursor:<model>``, ``grok-build:<model>``,
``zcode:<model>``, ``muse-code:<model>`` and ``devin:<model>`` run a task
in the product's headless CLI instead of the VulcanBench agent loop.  The
external harness owns its prompts, context management, and tools; everything
downstream (git diff, verifier, evaluator, scoring) remains under VulcanBench.

Why this exists: Claude Code authenticates with a Claude subscription
(Pro/Max), so runs bill the subscription instead of API rates, and it is also
a legitimate benchmark target in its own right, since most people use the
model *through* its vendor harness. Two honesty rules follow:

- Results measure **model + vendor harness**, not the VulcanBench uniform
  loop. A ``claude-code:claude-opus-4-8`` column is not comparable to an
  ``anthropic:claude-opus-4-8`` column; the summary records the harness so
  the leaderboard can't silently mix them.
- ``cost_usd`` remains a backward-compatible API-equivalent value.  The
  ``economics`` receipt is authoritative and separates marginal cash, plan
  allocation, quota consumption, and API-equivalent value.

Subscription plans have rolling usage limits. A limit hit raises
:class:`~harness.agent.providers.ProviderError` so the suite records an
*error* (resumable with ``--only-missing``) instead of scoring a starved run
as a 0.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from harness.agent.providers import (
    LLMProvider,
    LLMResponse,
    NonRetryableProviderError,
    ProviderError,
    TokenUsage,
)
from harness.agent.quota_probe import parse_rate_limit_info, probe_claude_usage, quota_block
from harness.pricing import cost_usd
from harness.redaction import sanitize
from harness.sandbox.docker_executor import ResourceSpec

CLI_AGENT_PROVIDERS = frozenset(
    {
        "claude-code",
        "codex",
        "cursor",
        "grok-build",
        "zcode",
        "muse-code",
        "devin",
        "pi",
        "dsh",
        "mirror",
        "kimi-code",
        "agy",
        "kiro",
    }
)

# Claude Code's headless result text when a subscription window is exhausted
# (e.g. "Claude AI usage limit reached|...", "5-hour limit reached ∙ resets 3am").
_LIMIT_PATTERN = re.compile(r"usage limit|rate limit|limit reached|limit will reset", re.I)

_SAFE_ENV_KEYS = frozenset(
    {
        "PATH",
        "HOME",
        "SHELL",
        "TMPDIR",
        "LANG",
        "TERM",
        "USER",
        "LOGNAME",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "XDG_DATA_HOME",
        "CODEX_HOME",
        "CLAUDE_CONFIG_DIR",
        "GROK_HOME",
        # Claude Code: operator switch that turns off the automatic refusal
        # fallback (a safeguard refusal otherwise finishes the session on
        # another model, e.g. claude-opus-4-8, with no error). Off for solver
        # runs from 2026-09-24; see docs/DECISIONS.md.
        "CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK",
        # ZCode: alternate node binary for the npm launcher, and the storage /
        # credential roots a user may have relocated. No ZCODE_API_KEY /
        # ZCODE_BASE_URL: those select API-key billing and are deliberately absent.
        "ZCODE_NODE",
        "ZCODE_HOME",
        "ZCODE_DATA_BASE_DIR",
        "ZCODE_STORAGE_DIR",
        "NVM_DIR",
    }
)

# The VulcanBench loop has no web tools, so parity default is web-off; the
# ``--network`` flag opts back in (the CLI runs host-side, so this only gates
# the agent's tools, not the host's connectivity).
_WEB_TOOLS = "WebSearch,WebFetch"

# Cursor permission sets. ``allow`` covers the tools a benchmark run needs;
# ``deny`` blocks the web tools that would let an agent fetch its task's own
# upstream fix. The schema requires both keys.
_CURSOR_WEB_DENIED_PERMISSIONS = {
    "allow": [
        "Shell(*)",
        "Read(*)",
        "Write(*)",
        "Edit(*)",
        "Glob(*)",
        "Grep(*)",
        "Delete(*)",
        "Ls(*)",
    ],
    "deny": ["WebFetch(*)", "WebSearch", "WebSearch(*)"],
}

# Single-shot judge/grader calls must not wander the filesystem.
_JUDGE_DISALLOWED_TOOLS = (
    "Bash,Edit,Write,NotebookEdit,Read,Glob,Grep,WebSearch,WebFetch,Task,TodoWrite"
)

_ISSUE_SUFFIX = (
    "\n\nSolve this issue in the current repository. Make the smallest correct "
    "change and run the tests to verify it. Leave your changes uncommitted in "
    "the working tree, do not create git commits."
)


class _Collector(Protocol):
    def record(self, event_type: str, data: dict[str, Any]) -> None: ...


class SubscriptionQuotaError(NonRetryableProviderError):
    """A rolling subscription limit that should pause, not hot-loop retries."""


@dataclass(frozen=True)
class HarnessCapabilities:
    """Features an external harness can prove to VulcanBench."""

    harness: str
    display_name: str
    executable: str
    structured_events: bool
    reports_tokens: bool
    reports_model: bool
    supports_effort: bool
    supports_live_cost_cap: bool
    sandbox: str

    def as_summary(self) -> dict[str, Any]:
        return {
            "harness": self.harness,
            "display_name": self.display_name,
            "executable": self.executable,
            "structured_events": self.structured_events,
            "reports_tokens": self.reports_tokens,
            "reports_model": self.reports_model,
            "supports_effort": self.supports_effort,
            "supports_live_cost_cap": self.supports_live_cost_cap,
            "sandbox": self.sandbox,
        }


@dataclass(frozen=True)
class HarnessPreflight:
    """Non-secret readiness receipt returned by ``harness doctor``."""

    harness: str
    available: bool
    version: str | None
    authenticated: bool
    auth_mode: str | None
    plan_name: str | None = None
    detail: str | None = None

    @property
    def ready(self) -> bool:
        return self.available and self.authenticated and self.auth_mode == "subscription"

    def as_summary(self) -> dict[str, Any]:
        return {
            "harness": self.harness,
            "available": self.available,
            "version": self.version,
            "authenticated": self.authenticated,
            "auth_mode": self.auth_mode,
            "plan_name": self.plan_name,
            "ready": self.ready,
            "detail": self.detail,
        }


class CliAgentAdapter(Protocol):
    """Contract implemented by subscription-backed execution harnesses."""

    @property
    def harness_id(self) -> str: ...

    def capabilities(self) -> HarnessCapabilities: ...

    def preflight(self) -> HarnessPreflight: ...

    def run_task(self, **kwargs: Any) -> CliAgentOutcome: ...


def is_cli_agent_spec(spec: str) -> bool:
    """True when ``spec`` selects a vendor agent CLI (e.g. ``claude-code:...``)."""
    provider = spec.partition(":")[0].strip().lower()
    return provider in CLI_AGENT_PROVIDERS


def build_cli_prompt(issue: str) -> str:
    """The kickoff prompt handed to the agent CLI for a task."""
    return f"# Issue\n\n{issue}{_ISSUE_SUFFIX}"


def _kill_process_group(proc: subprocess.Popen[str]) -> None:
    """Kill a CLI launcher and everything it spawned.

    The npm ``codex`` launcher execs a native worker in the same session; killing
    only the launcher left the worker running under launchd and still writing
    to our pipe, so a 10-hour cap once turned into a 16-hour run. Each adapter
    starts its CLI in a new session, so the whole group can be signalled.
    """
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError, OSError):
        proc.kill()


def _subscription_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Minimal environment for a subscription CLI process.

    Provider API keys and unrelated shell secrets are deliberately absent. The
    CLI can still find its executable and cached browser/keychain login through
    ``PATH`` and ``HOME``.  Test adapters may add explicit non-secret values via
    ``extra``.
    """
    env = {
        key: value
        for key, value in os.environ.items()
        if key in _SAFE_ENV_KEYS or key.startswith("LC_")
    }
    # PATH leaks this checkout's location (.venv/bin sits under the repo), and
    # a live grok run was observed extracting the prefix and running
    # `find <repo> -name cargo` over it. Scrub repo-rooted entries: the CLIs
    # find their own binaries through the remaining entries.
    repo_root = str(Path(__file__).resolve().parents[2])
    if "PATH" in env:
        env["PATH"] = os.pathsep.join(
            p for p in env["PATH"].split(os.pathsep) if p and not p.startswith(repo_root)
        )
    env["DISABLE_AUTOUPDATER"] = "1"
    # Host-run agents must not touch the system Python. A live ZCode run on
    # oss-aiohttp-upgrade-deferred (Aug 2026) ran `pip install -e .` in its
    # workspace, hit Homebrew's python3.14, and left a dangling editable
    # install that broke the host pytest once the workspace was cleaned.
    # PIP_REQUIRE_VIRTUALENV makes pip refuse any install outside a venv the
    # agent creates itself; PYTHONNOUSERSITE keeps user site-packages out of
    # reach as the fallback target.
    env["PIP_REQUIRE_VIRTUALENV"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    if extra:
        env.update(extra)
    return env


@dataclass(frozen=True)
class AgentContainerSpec:
    """How to run a subscription CLI inside a container instead of the host.

    ``image`` is the task's sandbox image with the agent layer on top
    (:func:`harness.agent.agent_images.ensure_agent_image`), so the agent sees
    the same toolchains as the verifier. The workspace is bind-mounted at its
    host path so the CLI's ``--cd`` and every path in the event stream stay
    identical to a host run. Subscription
    auth is a run-scoped copy of the CLI's credential file, mounted read-write
    (CLIs refresh tokens); the copy keeps a misbehaving run from corrupting
    the host credentials. The agent phase needs the provider API, so the
    container runs on the default network, unlike the network-off verifier.
    """

    image: str
    resources: ResourceSpec | None = None


def _agent_container_argv(
    spec: AgentContainerSpec,
    workspace: Path,
    container_name: str,
    mounts: dict[Path, str],
    env: dict[str, str],
) -> list[str]:
    """The ``docker run`` prefix that wraps a CLI command for container mode."""
    argv = [
        "docker",
        "run",
        "--rm",
        "--interactive",
        "--name",
        container_name,
        "--volume",
        f"{workspace}:{workspace}",
        "--workdir",
        str(workspace),
        "--security-opt",
        "no-new-privileges",
    ]
    if hasattr(os, "getuid"):
        argv += ["--user", f"{os.getuid()}:{os.getgid()}"]
    for host_path, container_path in mounts.items():
        argv += ["--volume", f"{host_path}:{container_path}"]
    for key, value in env.items():
        argv += ["--env", f"{key}={value}"]
    resources = spec.resources
    if resources is not None:
        argv += [
            "--memory",
            resources.mem_ceiling,
            "--cpus",
            str(resources.cpu_ceiling),
            "--pids-limit",
            str(resources.pids_limit),
        ]
        if resources.mem_floor is not None:
            argv += ["--memory-reservation", resources.mem_floor]
        if resources.cpu_floor is not None:
            argv += ["--cpu-shares", str(max(2, int(resources.cpu_floor * 1024)))]
    argv.append(spec.image)
    return argv


def _kill_agent_container(container_name: str) -> None:
    """Best-effort kill for a containerized agent (timeout/cleanup path).

    Killing the ``docker run`` client process does not stop the container, so
    a watchdog firing on the client alone would leave the agent running and
    burning subscription quota in the background.
    """
    with contextlib.suppress(Exception):
        subprocess.run(
            ["docker", "kill", container_name],
            capture_output=True,
            timeout=30,
            check=False,
        )


def _stage_codex_auth(run_scratch: Path) -> Path:
    """Copy the host Codex credentials into a run-scoped directory.

    Only ``auth.json`` is staged: config is excluded by ``--ignore-user-config``
    anyway, and session caches are irrelevant inside a fresh container.
    """
    source = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "auth.json"
    if not source.is_file():
        raise ProviderError(
            f"codex credentials not found at {source}; run `codex login` on the host "
            "before containerized execution"
        )
    # Docker bind mounts need absolute host paths; run dirs are usually
    # relative (./runs/<id>), which docker rejects as a volume name.
    auth_dir = (run_scratch / "codex-auth").resolve()
    auth_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, auth_dir / "auth.json")
    return auth_dir


def _stage_claude_code_auth(run_scratch: Path) -> Path:
    """Stage the host Claude Code subscription credentials for a container.

    A Linux container reads ``.credentials.json`` from the config dir; macOS
    hosts keep the same OAuth JSON in the Keychain instead, so it is extracted
    with ``security``. A minimal ``.claude.json`` marks onboarding complete so
    headless startup never blocks on a first-run prompt. Run-scoped copy for
    the same reason as codex: a misbehaving run cannot corrupt host auth.
    """
    config_home = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    file_source = config_home / ".credentials.json"
    if file_source.is_file():
        credentials = file_source.read_text(encoding="utf-8")
    else:
        try:
            proc = subprocess.run(
                ["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            proc = None
        credentials = proc.stdout.strip() if proc and proc.returncode == 0 else ""
        if not credentials:
            raise ProviderError(
                "Claude Code credentials not found (no .credentials.json and no "
                "Keychain entry); sign in by running `claude` on the host before "
                "containerized execution"
            )
    auth_dir = (run_scratch / "claude-code-auth").resolve()
    auth_dir.mkdir(parents=True, exist_ok=True)
    credentials_path = auth_dir / ".credentials.json"
    credentials_path.write_text(credentials, encoding="utf-8")
    credentials_path.chmod(0o600)
    (auth_dir / ".claude.json").write_text(
        json.dumps({"hasCompletedOnboarding": True}), encoding="utf-8"
    )
    return auth_dir


def _remove_staged_auth(auth_dir: Path) -> None:
    """Delete a run-scoped credential copy once it has been synced back.

    The staged directory holds the subscription's OAuth tokens and, after a
    run, whatever account state the CLI wrote beside them (Claude Code adds
    the signed-in account to ``.claude.json``). Nothing in it is run evidence:
    the stream log and trace already carry the session. Leaving it in the run
    directory put live credentials into anything that copies run directories.
    Best-effort: cleanup must never fail a finished run.
    """
    shutil.rmtree(auth_dir, ignore_errors=True)


def _finish_staged_auth(auth_dir: Path, *, saved: bool) -> None:
    """Delete the staged credentials, unless they are the only valid login.

    Refresh tokens rotate, so when a refreshed token could not be saved to the
    host (a locked Keychain, say) deleting the copy would sign the operator out.
    """
    if saved:
        _remove_staged_auth(auth_dir)
        return
    print(
        f"warning: refreshed sign-in tokens could not be saved to this machine, so "
        f"{auth_dir} was kept. It holds live credentials: sign in to the CLI again, "
        "then delete it.",
        file=sys.stderr,
    )


def _sync_codex_auth_back(auth_dir: Path) -> bool:
    """Persist refreshed tokens from the run-scoped copy back to the host.

    OAuth refresh tokens rotate: when a containerized run refreshes, the only
    valid refresh token lives in the staged copy, and discarding it bricks
    host auth (observed live with claude-code; the same hazard applies here).
    Best-effort by design: auth sync must never fail a finished run. Returns
    whether the host now holds the staged tokens, so the copy can be deleted.
    """
    with contextlib.suppress(Exception):
        staged = auth_dir / "auth.json"
        if not staged.is_file():
            return True
        source = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "auth.json"
        if not source.is_file():
            return False
        if staged.read_bytes() != source.read_bytes():
            shutil.copy2(staged, source)
        return True
    return False


def _sync_claude_code_auth_back(auth_dir: Path, staged_original: str) -> bool:
    """Claude Code variant of :func:`_sync_codex_auth_back`.

    The host store is either ``.credentials.json`` (Linux) or the macOS
    Keychain entry the credentials were originally extracted from.
    """
    with contextlib.suppress(Exception):
        staged = auth_dir / ".credentials.json"
        if not staged.is_file():
            return True
        current = staged.read_text(encoding="utf-8")
        if current.strip() == staged_original.strip():
            return True
        config_home = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
        file_source = config_home / ".credentials.json"
        if file_source.is_file():
            file_source.write_text(current, encoding="utf-8")
            return True
        lookup = subprocess.run(
            ["security", "find-generic-password", "-s", "Claude Code-credentials"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        match = re.search(r'"acct"<blob>="([^"]*)"', lookup.stdout + lookup.stderr)
        if match:
            stored = subprocess.run(
                [
                    "security",
                    "add-generic-password",
                    "-U",
                    "-s",
                    "Claude Code-credentials",
                    "-a",
                    match.group(1),
                    "-w",
                    current,
                ],
                capture_output=True,
                timeout=30,
                check=False,
            )
            return stored.returncode == 0
    return False


def _fold_usage(usage: dict[str, Any]) -> tuple[int, int]:
    """Anthropic usage -> (effective prompt tokens, completion tokens).

    Same fold as ``AnthropicProvider``: ``input_tokens`` is the uncached
    remainder; cache reads bill ~0.1x and cache writes ~1.25x.
    """
    uncached = int(usage.get("input_tokens", 0) or 0)
    cache_read = int(usage.get("cache_read_input_tokens", 0) or 0)
    cache_write = int(usage.get("cache_creation_input_tokens", 0) or 0)
    prompt = round(uncached + cache_read * 0.1 + cache_write * 1.25)
    return prompt, int(usage.get("output_tokens", 0) or 0)


def _fold_usage_totals(usages: Iterable[dict[str, Any]]) -> tuple[int, int]:
    prompt = completion = 0
    for usage in usages:
        p, c = _fold_usage(usage)
        prompt += p
        completion += c
    return prompt, completion


def _anthropic_raw_usage(usages: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Unweighted token counts from Anthropic usage blocks.

    ``_fold_usage`` weights cache reads and writes by their price, which is
    right for cost but not a token count; this keeps the raw counts so runs
    from different harnesses can be compared (see ``raw_usage``).
    """
    raw = {"input_uncached": 0, "cache_read": 0, "cache_write": 0, "output": 0}
    for usage in usages:
        raw["input_uncached"] += int(usage.get("input_tokens", 0) or 0)
        raw["cache_read"] += int(usage.get("cache_read_input_tokens", 0) or 0)
        raw["cache_write"] += int(usage.get("cache_creation_input_tokens", 0) or 0)
        raw["output"] += int(usage.get("output_tokens", 0) or 0)
    return raw


def _version(executable: str) -> str | None:
    if shutil.which(executable) is None:
        return None
    try:
        proc = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            env=_subscription_env(),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (proc.stdout or proc.stderr).strip()
    return text.splitlines()[0] if text else None


def _claude_preflight(claude_bin: str = "claude") -> HarnessPreflight:
    version = _version(claude_bin)
    if version is None:
        return HarnessPreflight(
            harness="claude-code",
            available=False,
            version=None,
            authenticated=False,
            auth_mode=None,
            detail=f"{claude_bin!r} not found on PATH",
        )
    try:
        proc = subprocess.run(
            [claude_bin, "auth", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=15,
            env=_subscription_env(),
            check=False,
        )
        body = json.loads(proc.stdout) if proc.stdout.strip() else {}
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        return HarnessPreflight(
            harness="claude-code",
            available=True,
            version=version,
            authenticated=False,
            auth_mode=None,
            detail=f"could not read Claude authentication status: {exc}",
        )
    logged_in = bool(body.get("loggedIn"))
    auth_method = str(body.get("authMethod") or "").lower()
    subscription = logged_in and auth_method == "claude.ai"
    return HarnessPreflight(
        harness="claude-code",
        available=True,
        version=version,
        authenticated=logged_in,
        auth_mode="subscription" if subscription else (auth_method or None),
        plan_name=str(body.get("subscriptionType") or "") or None,
        detail=None if subscription else "Claude Code is not using a Claude subscription login",
    )


def _codex_preflight(codex_bin: str = "codex") -> HarnessPreflight:
    version = _version(codex_bin)
    if version is None:
        return HarnessPreflight(
            harness="codex",
            available=False,
            version=None,
            authenticated=False,
            auth_mode=None,
            detail=f"{codex_bin!r} not found on PATH",
        )
    try:
        proc = subprocess.run(
            [codex_bin, "login", "status"],
            capture_output=True,
            text=True,
            timeout=15,
            env=_subscription_env(),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return HarnessPreflight(
            harness="codex",
            available=True,
            version=version,
            authenticated=False,
            auth_mode=None,
            detail=f"could not read Codex authentication status: {exc}",
        )
    status = f"{proc.stdout}\n{proc.stderr}".strip().lower()
    authenticated = proc.returncode == 0 and "not logged in" not in status
    subscription = authenticated and "chatgpt" in status
    api_key = authenticated and ("api key" in status or "api-key" in status)
    return HarnessPreflight(
        harness="codex",
        available=True,
        version=version,
        authenticated=authenticated,
        auth_mode="subscription" if subscription else ("api" if api_key else None),
        detail=None if subscription else "Codex is not using a ChatGPT subscription login",
    )


def _cursor_preflight(cursor_bin: str = "cursor-agent") -> HarnessPreflight:
    version = _version(cursor_bin)
    if version is None:
        return HarnessPreflight(
            harness="cursor",
            available=False,
            version=None,
            authenticated=False,
            auth_mode=None,
            detail=f"{cursor_bin!r} not found on PATH",
        )
    if os.environ.get("CURSOR_API_KEY"):
        # API-key auth bills xAI/OpenAI-style metered usage, not the Cursor
        # plan; fail closed exactly like a signed-out Claude Code or Codex.
        return HarnessPreflight(
            harness="cursor",
            available=True,
            version=version,
            authenticated=True,
            auth_mode="api-key",
            detail="CURSOR_API_KEY is set; unset it to bill the Cursor subscription",
        )
    try:
        proc = subprocess.run(
            [cursor_bin, "status"],
            capture_output=True,
            text=True,
            timeout=15,
            env=_subscription_env(),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return HarnessPreflight(
            harness="cursor",
            available=True,
            version=version,
            authenticated=False,
            auth_mode=None,
            detail=f"`{cursor_bin} status` failed: {exc}",
        )
    status_text = (proc.stdout or "") + (proc.stderr or "")
    if re.search(r"not logged in", status_text, re.I):
        return HarnessPreflight(
            harness="cursor",
            available=True,
            version=version,
            authenticated=False,
            auth_mode=None,
            detail=f"signed out; run `{cursor_bin} login`",
        )
    plan_match = re.search(r"(?:plan|membership)\s*[:=]?\s*(\S[^\n]*)", status_text, re.I)
    return HarnessPreflight(
        harness="cursor",
        available=True,
        version=version,
        authenticated=True,
        auth_mode="subscription",
        plan_name=plan_match.group(1).strip() if plan_match else None,
    )


def run_cursor_task(  # noqa: PLR0912, PLR0915, linear stream-parse loop
    *,
    workspace: Path,
    prompt: str,
    model: str,
    priced_spec: str,
    max_turns: int,
    collector: _Collector,
    stream_log_path: Path | None = None,
    timeout_s: float | None = None,
    network: bool = False,
    max_run_cost: float | None = None,
    effort: str | None = None,
    cursor_bin: str = "cursor-agent",
    env_overrides: dict[str, str] | None = None,
    preflight: HarnessPreflight | None = None,
    agent_container: AgentContainerSpec | None = None,
) -> CliAgentOutcome:
    """Run one task through ``cursor-agent -p`` billed to the Cursor account.

    Cursor's stream-json reports no token usage or cost, so the outcome carries
    zero token counts and the economics receipt honestly records the
    API-equivalent value as unavailable, Cursor's own dashboard is the only
    ledger for what a run consumed. ``max_turns`` cannot be forwarded (no such
    flag) and ``max_run_cost`` cannot be enforced live (no streamed usage).
    """
    if agent_container is not None:
        raise ProviderError(
            "agent-in-container mode supports only the codex and claude-code harnesses, not cursor"
        )
    del priced_spec, max_turns
    workspace = workspace.resolve()
    if timeout_s is not None and timeout_s <= 0:
        raise ProviderError("run budget exhausted before CLI agent start")
    if max_run_cost is not None:
        raise ProviderError(
            "cursor-agent reports no usage stream, so --max-run-cost cannot be "
            "enforced; use a wall-clock --timeout for subscription runs"
        )

    checked = preflight or _cursor_preflight(cursor_bin)
    _require_subscription(checked)
    if not network:
        # Web parity with the loop (which has no web tools) and with
        # claude-code's --disallowedTools. Without this, v3's post-cutoff
        # decontamination is defeated at runtime: tasks derive from public
        # merged PRs, and an unrestricted agent does fetch the exact upstream
        # fix (observed in Harness Study No. 01).
        #
        # Verified against cursor-agent 2026.08, and the mechanism is fussy:
        #   * --force approves every permission query, INCLUDING denied ones,
        #     so a deny list under --force is silently useless.
        #   * --trust honours denies, but with no allow list it also rejects
        #     shell calls, which the benchmark needs for running tests.
        # So: --trust plus an explicit allow list for the work tools, and a
        # deny list for web. Both keys are required by the config schema.
        cursor_dir = workspace / ".cursor"
        cursor_dir.mkdir(exist_ok=True)
        (cursor_dir / "cli.json").write_text(
            json.dumps({"permissions": _CURSOR_WEB_DENIED_PERMISSIONS}, indent=1),
            encoding="utf-8",
        )
    # Cursor's per-model bracket syntax carries effort when the loop resolved a
    # supported level (e.g. "grok-4.6[effort=high]").
    model_arg = f"{model}[effort={effort}]" if effort else model
    cmd = [
        cursor_bin,
        "-p",
        prompt,
        "--output-format",
        "stream-json",
        "--model",
        model_arg,
        "--sandbox",
        "enabled",
        # --force would override the web deny; --trust honours it and the
        # allow list above restores the tools a run needs.
        "--force" if network else "--trust",
    ]

    collector.record(
        "cli_agent_start",
        {
            "harness": "cursor",
            "argv": [cmd[0], "-p", "<prompt omitted>", *cmd[3:]],
            "harness_version": checked.version,
        },
    )
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=workspace,
            env=_subscription_env(env_overrides),
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            start_new_session=True,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise ProviderError(
            f"{cursor_bin!r} not found on PATH; install the Cursor CLI and run `{cursor_bin} login`"
        ) from exc

    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for chunk in proc.stderr:
            stderr_chunks.append(chunk)

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    outcome = CliAgentOutcome(
        harness="cursor",
        execution_boundary=(
            "host-workspace; cursor-sandbox=enabled; "
            + ("force-allow; web-allowed" if network else "trust+allowlist; web-denied")
        ),
        requested_model=model,
        harness_version=checked.version,
        auth_method=checked.auth_mode,
        plan_name=checked.plan_name,
    )
    killed = {"timeout": False}

    def _kill_on_timeout() -> None:
        killed["timeout"] = True
        _kill_process_group(proc)

    watchdog: threading.Timer | None = None
    if timeout_s is not None:
        watchdog = threading.Timer(timeout_s, _kill_on_timeout)
        watchdog.daemon = True
        watchdog.start()

    result_msg: dict[str, Any] | None = None
    stream_f = stream_log_path.open("w", encoding="utf-8") if stream_log_path else None
    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if stream_f:
                json.dump(sanitize(event), stream_f)
                stream_f.write("\n")
            etype = event.get("type")
            if etype == "system" and event.get("subtype") == "init":
                outcome.session_id = event.get("session_id")
                reported_model = event.get("model")
                if reported_model:
                    outcome.reported_model = str(reported_model)
                    outcome.model_identity_confidence = "cli-reported"
                collector.record(
                    "cli_agent_init",
                    {
                        "session_id": outcome.session_id,
                        "model": reported_model,
                        "harness_version": outcome.harness_version,
                    },
                )
            elif etype == "assistant":
                msg = event.get("message") or {}
                collector.record("llm_response", _assistant_trace_data(msg))
            elif etype == "tool_call":
                collector.record(
                    "tool_observation" if event.get("subtype") == "completed" else "tool_call",
                    {
                        "tool": event.get("call_id", ""),
                        "result": event.get("result"),
                    },
                )
            elif etype == "result":
                result_msg = event
    finally:
        if watchdog is not None:
            watchdog.cancel()
        if stream_f:
            stream_f.close()

    proc.wait()
    stderr_thread.join(timeout=5)
    outcome.timed_out = killed["timeout"]

    if result_msg is None:
        if killed["timeout"]:
            # Partial work still counts; the caller diffs and verifies it.
            return outcome
        tail = "".join(stderr_chunks)[-500:].strip()
        detail = tail or "no stderr"
        if _LIMIT_PATTERN.search(detail):
            raise SubscriptionQuotaError(
                "cursor usage limit hit, rerun after topping up credits "
                f"(use --only-missing to resume): {detail[:300]}"
            )
        raise ProviderError(
            f"cursor-agent exited without a result (exit {proc.returncode}): {detail}"
        )

    outcome.subtype = result_msg.get("subtype")
    outcome.session_id = result_msg.get("session_id") or outcome.session_id
    result_text = str(result_msg.get("result") or "")
    if result_msg.get("is_error") or outcome.subtype != "success":
        if _LIMIT_PATTERN.search(result_text):
            raise SubscriptionQuotaError(
                "cursor usage limit hit, rerun after topping up credits "
                f"(use --only-missing to resume): {result_text[:300]}"
            )
        raise ProviderError(f"cursor-agent run failed ({outcome.subtype}): {result_text[:300]}")

    outcome.finished = True
    collector.record("cli_agent_result", outcome.summary())
    return outcome


def _grok_build_preflight(grok_bin: str = "grok") -> HarnessPreflight:
    version = _version(grok_bin)
    if version is None:
        return HarnessPreflight(
            harness="grok-build",
            available=False,
            version=None,
            authenticated=False,
            auth_mode=None,
            detail=f"{grok_bin!r} not found on PATH",
        )
    if os.environ.get("XAI_API_KEY"):
        # API-key auth bills metered console.x.ai usage, not the Grok plan;
        # fail closed exactly like CURSOR_API_KEY on the Cursor adapter.
        return HarnessPreflight(
            harness="grok-build",
            available=True,
            version=version,
            authenticated=True,
            auth_mode="api-key",
            detail="XAI_API_KEY is set; unset it to bill the Grok subscription",
        )
    try:
        proc = subprocess.run(
            [grok_bin, "models"],
            capture_output=True,
            text=True,
            timeout=30,
            env=_subscription_env(),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return HarnessPreflight(
            harness="grok-build",
            available=True,
            version=version,
            authenticated=False,
            auth_mode=None,
            detail=f"`{grok_bin} models` failed: {exc}",
        )
    status_text = (proc.stdout or "") + (proc.stderr or "")
    if re.search(r"not authenticated|not logged in", status_text, re.I):
        return HarnessPreflight(
            harness="grok-build",
            available=True,
            version=version,
            authenticated=False,
            auth_mode=None,
            detail=f"signed out; run `{grok_bin} login`",
        )
    login_match = re.search(r"logged in with\s+(\S+)", status_text, re.I)
    return HarnessPreflight(
        harness="grok-build",
        available=True,
        version=version,
        authenticated=True,
        auth_mode="subscription",
        plan_name=login_match.group(1).strip().rstrip(".") if login_match else None,
    )


# Tools Grok Build must not have on a decontaminated suite. Removal via
# --disallowed-tools is airtight (the model cannot call a tool that does not
# exist), at the cost of the "refused attempts" telemetry the Cursor study
# had, a deliberate trade after Harness Study No. 01 showed how fussy
# permission-layer denies are. --deny WebFetch rides along as a second layer.
_GROK_WEB_TOOLS = "web_search,web_fetch"


def _grok_session_dir(session_id: str) -> Path | None:
    """Locate ``~/.grok/sessions/**/<session_id>`` for the trace artifacts."""
    home = Path(os.environ.get("GROK_HOME") or Path.home() / ".grok")
    root = home / "sessions"
    if not root.is_dir():
        return None
    for candidate in root.rglob(session_id):
        if candidate.is_dir() and (candidate / "summary.json").exists():
            return candidate
    return None


def _harvest_grok_trace(  # noqa: PLR0912, linear artifact-copy + fold loop
    session_dir: Path,
    run_dir: Path,
    stream_f: Any,
    outcome: CliAgentOutcome,
) -> None:
    """Copy session artifacts into the run dir and fold them into the stream.

    Grok's live streaming-json is text/thought/end only; every tool call
    (with ``toolCallId`` and ``rawInput``: the audit substrate) lives in the
    session's ``updates.jsonl``. Appending those records to the stream log is
    what lets ``run_audit`` see grok runs at all.
    """
    dest = run_dir / "grok-session"
    dest.mkdir(exist_ok=True)
    max_tokens = 0
    for name in ("summary.json", "updates.jsonl", "events.jsonl"):
        src = session_dir / name
        if not src.exists():
            continue
        shutil.copy2(src, dest / name)
    updates = session_dir / "updates.jsonl"
    if updates.exists() and stream_f is not None:
        with updates.open(encoding="utf-8", errors="replace") as f:
            for raw_line in f:
                stripped = raw_line.strip()
                if not stripped:
                    continue
                try:
                    record = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                meta = (record.get("params") or {}).get("_meta") or {}
                total = meta.get("totalTokens")
                if isinstance(total, int):
                    max_tokens = max(max_tokens, total)
                json.dump(sanitize(record), stream_f)
                stream_f.write("\n")
    if max_tokens:
        outcome.cli_total_tokens = max_tokens
    summary_path = session_dir / "summary.json"
    if summary_path.exists():
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        reported = summary.get("current_model_id")
        if reported:
            outcome.reported_model = str(reported)
            outcome.model_identity_confidence = "cli-reported"
        if summary.get("reasoning_effort"):
            outcome.reported_effort = str(summary["reasoning_effort"])
        if summary.get("sandbox_profile"):
            outcome.sandbox_profile = str(summary["sandbox_profile"])


def run_grok_build_task(  # noqa: PLR0912, PLR0915, linear stream-parse loop
    *,
    workspace: Path,
    prompt: str,
    model: str,
    priced_spec: str,
    max_turns: int,
    collector: _Collector,
    stream_log_path: Path | None = None,
    timeout_s: float | None = None,
    network: bool = False,
    max_run_cost: float | None = None,
    effort: str | None = None,
    grok_bin: str = "grok",
    env_overrides: dict[str, str] | None = None,
    preflight: HarnessPreflight | None = None,
    agent_container: AgentContainerSpec | None = None,
) -> CliAgentOutcome:
    """Run one task through ``grok -p`` billed to the Grok subscription.

    Verified against grok 0.2.69 and 1.0.5 (alpha). On 0.2.69 the flag
    surface had a trap: ``--effort`` parsed and was silently IGNORED for
    reasoning (the session kept the default "high"); 1.0.5 makes it an alias
    of ``--reasoning-effort``, which is the flag this adapter always sends
    (accepted: none/minimal/low/medium/high/xhigh, confirmed by reading
    back ``reasoning_effort`` from the session summary on both versions).
    On 0.2.69 the live stream carried no tool calls or usage; 1.0.5 streams
    ``tool_call``/``tool_call_update``/``usage`` events and a final ``end``
    event with the full split (input/output/cache-read/reasoning tokens,
    ``num_turns``, and the CLI's own ``total_cost_usd``), so token receipts
    and a live API-equivalent cost cap both work. The session trace is still
    harvested post-run as the audit substrate, the session id is chosen up
    front with ``-s`` so a timeout can still find its trace.

    ``--sandbox strict`` is Seatbelt/Landlock-enforced: reads outside the
    workspace are kernel-denied, which contains the filesystem channel harder
    than Cursor's sandbox did. On macOS the sandbox does NOT block child
    network (curl in a shell still works); web tools are removed instead and
    the audit remains the check on the rest.
    """
    if agent_container is not None:
        raise ProviderError(
            "agent-in-container mode supports only the codex and claude-code harnesses, not grok-build"
        )
    workspace = workspace.resolve()
    if timeout_s is not None and timeout_s <= 0:
        raise ProviderError("run budget exhausted before CLI agent start")

    checked = preflight or _grok_build_preflight(grok_bin)
    _require_subscription(checked)

    session_id = str(uuid.uuid4())
    # Custom kernel sandbox: toolchain parity with other harnesses (read
    # everywhere, write CWD, `strict` also denied ~/.cargo and homebrew,
    # crippling non-Python tasks), plus a kernel deny on this checkout so the
    # answer keys are unreadable even if the agent learns the repo path.
    # Grok fails closed if the profile cannot be applied.
    repo_root = str(Path(__file__).resolve().parents[2])
    grok_dir = workspace / ".grok"
    grok_dir.mkdir(exist_ok=True)
    (grok_dir / "sandbox.toml").write_text(
        f'[profiles.vulcanbench]\nextends = "workspace"\ndeny = ["{repo_root}"]\n',
        encoding="utf-8",
    )
    cmd = [
        grok_bin,
        "-p",
        prompt,
        "--cwd",
        str(workspace),
        "--output-format",
        "streaming-json",
        "--always-approve",
        "--no-auto-update",
        "--sandbox",
        "vulcanbench",
        "--session-id",
        session_id,
        "-m",
        model,
        "--max-turns",
        str(max_turns),
    ]
    if effort:
        # NOT --effort; see docstring.
        cmd += ["--reasoning-effort", effort]
    if not network:
        cmd += ["--disallowed-tools", _GROK_WEB_TOOLS, "--deny", "WebFetch"]

    collector.record(
        "cli_agent_start",
        {
            "harness": "grok-build",
            "argv": [cmd[0], "-p", "<prompt omitted>", *cmd[3:]],
            "harness_version": checked.version,
        },
    )
    env = _subscription_env(env_overrides)
    env["GROK_DISABLE_AUTOUPDATER"] = "1"
    # Cross-session memory would let run N+1 remember run N's task,
    # repeat-to-repeat contamination inside one sweep. Grok 1.0 dropped the
    # --no-memory flag; GROK_MEMORY=0 force-disables regardless of the
    # user's config.toml, which a flag never did.
    env["GROK_MEMORY"] = "0"
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=workspace,
            env=env,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            start_new_session=True,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise ProviderError(
            f"{grok_bin!r} not found on PATH; install Grok Build and run `{grok_bin} login`"
        ) from exc

    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for chunk in proc.stderr:
            stderr_chunks.append(chunk)

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    outcome = CliAgentOutcome(
        harness="grok-build",
        execution_boundary=(
            "host-workspace; grok-sandbox=vulcanbench "
            "(workspace-writes + kernel-denied repo reads); "
            + ("web-allowed" if network else "web-tools-removed")
        ),
        requested_model=model,
        harness_version=checked.version,
        auth_method=checked.auth_mode,
        plan_name=checked.plan_name,
        session_id=session_id,
    )
    killed = {"timeout": False, "cost": False}

    def _kill_on_timeout() -> None:
        killed["timeout"] = True
        _kill_process_group(proc)

    watchdog: threading.Timer | None = None
    if timeout_s is not None:
        watchdog = threading.Timer(timeout_s, _kill_on_timeout)
        watchdog.daemon = True
        watchdog.start()

    end_msg: dict[str, Any] | None = None
    error_msg: str | None = None
    text_parts: list[str] = []
    thought_chars = 0
    # Running totals from per-call ``usage`` events (grok >= 1.0). Grok's
    # output_tokens already includes reasoning (verified: per-call outputs sum
    # to the end event's output_tokens, and end total = input + cache reads +
    # output), no completion_excludes_reasoning fold here, unlike raw xAI.
    acc = {"prompt": 0, "completion": 0, "cached": 0, "reasoning": 0}
    stream_f = stream_log_path.open("w", encoding="utf-8") if stream_log_path else None
    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            etype = event.get("type")
            # text/thought chunks are word-level; logging each would bloat the
            # stream log ~100x for no audit value (tool calls arrive later
            # from the trace). Aggregate them and log everything else.
            if etype == "text":
                text_parts.append(str(event.get("data") or ""))
                continue
            if etype == "thought":
                thought_chars += len(str(event.get("data") or ""))
                continue
            if stream_f:
                json.dump(sanitize(event), stream_f)
                stream_f.write("\n")
            if etype == "end":
                end_msg = event
            elif etype == "error":
                error_msg = str(event.get("message") or "")
            elif etype == "max_turns_reached":
                outcome.subtype = "max_turns"
            elif etype == "usage":
                usage = event.get("usage") or {}
                acc["prompt"] += (
                    int(usage.get("input_tokens", 0) or 0)
                    + int(usage.get("cache_read_input_tokens", 0) or 0)
                    + int(usage.get("cache_creation_input_tokens", 0) or 0)
                )
                acc["completion"] += int(usage.get("output_tokens", 0) or 0)
                acc["cached"] += int(usage.get("cache_read_input_tokens", 0) or 0)
                acc["reasoning"] += int(usage.get("reasoning_tokens", 0) or 0)
                if max_run_cost is not None:
                    run_cost = cost_usd(
                        priced_spec,
                        acc["prompt"],
                        acc["completion"],
                        cached_input_tokens=acc["cached"],
                    )
                    if run_cost is not None and run_cost >= max_run_cost:
                        collector.record(
                            "cost_cap_exceeded",
                            {"cost_usd": run_cost, "max_run_cost": max_run_cost},
                        )
                        outcome.cost_capped = True
                        killed["cost"] = True
                        proc.kill()
    finally:
        if watchdog is not None:
            watchdog.cancel()
        proc.wait()
        stderr_thread.join(timeout=5)
        if text_parts or thought_chars:
            collector.record(
                "llm_response",
                {
                    "text": "".join(text_parts)[:4000],
                    "thought_chars": thought_chars,
                },
            )
        session_dir = _grok_session_dir(session_id)
        if session_dir is not None and stream_log_path is not None:
            run_dir = stream_log_path.parent
            _harvest_grok_trace(session_dir, run_dir, stream_f, outcome)
        if stream_f:
            stream_f.close()

    outcome.timed_out = killed["timeout"]
    outcome.prompt_tokens = acc["prompt"]
    outcome.completion_tokens = acc["completion"]
    outcome.cached_input_tokens = acc["cached"]
    outcome.reasoning_output_tokens = acc["reasoning"]

    if end_msg is None:
        if killed["timeout"] or killed["cost"]:
            # Partial work still counts; the caller diffs and verifies it.
            return outcome
        tail = (error_msg or "").strip() or "".join(stderr_chunks)[-500:].strip() or "no stderr"
        if _LIMIT_PATTERN.search(tail):
            raise SubscriptionQuotaError(
                "grok usage limit hit, rerun after the window resets "
                f"(use --only-missing to resume): {tail[:300]}"
            )
        raise ProviderError(f"grok exited without an end event (exit {proc.returncode}): {tail}")

    outcome.subtype = outcome.subtype or str(end_msg.get("stopReason") or "")
    outcome.session_id = end_msg.get("sessionId") or outcome.session_id
    end_usage = end_msg.get("usage") or {}
    if end_usage:
        # The end event's totals are authoritative over per-call accumulation.
        cache_read = int(end_usage.get("cache_read_input_tokens", 0) or 0)
        outcome.prompt_tokens = (
            int(end_usage.get("input_tokens", 0) or 0)
            + cache_read
            + int(end_usage.get("cache_creation_input_tokens", 0) or 0)
        )
        outcome.completion_tokens = int(end_usage.get("output_tokens", 0) or 0)
        outcome.cached_input_tokens = cache_read
        outcome.reasoning_output_tokens = int(end_usage.get("reasoning_tokens", 0) or 0)
        total = end_usage.get("total_tokens")
        if isinstance(total, int):
            outcome.cli_total_tokens = total
    if end_msg.get("num_turns") is not None:
        outcome.num_turns = int(end_msg["num_turns"])
    if end_msg.get("total_cost_usd") is not None:
        outcome.cli_reported_cost_usd = float(end_msg["total_cost_usd"])
    outcome.finished = True
    collector.record("cli_agent_result", outcome.summary())
    return outcome


# ---------------------------------------------------------------------------
# ZCode (Z.ai's coding harness for GLM)
# ---------------------------------------------------------------------------

#: The ZCode tool names that reach the public web. ``WebFetch``/``WebSearch``
#: are the built-in tool ids; ``web_search`` is the catalog alias the runtime
#: also registers. Removed via ``--disallowed-tools`` (the runtime's headless
#: denylist) and mirrored into the per-run project config so subagents inherit
#: the deny. The Browser Use plugin (a headless Chromium the npm launcher
#: enables by default for ``--prompt`` sessions) is a second web channel and is
#: switched off through the same config.
_ZCODE_WEB_TOOLS = ("WebFetch", "WebSearch", "web_search")
_ZCODE_BROWSER_PLUGIN_ID = "browser-use@zcode-plugins-official"

#: ZCode ``model_usage.query_source`` values that are NOT agent turns: title
#: generation, memory synthesis, internal tool model calls, and web processing.
#: These run on the lite model, so they must not vote for the run's reported
#: model/effort (agent turns are ``main_turn``). A denylist keeps a future
#: turn-source name counted rather than silently dropped.
_ZCODE_AUX_QUERY_SOURCES = frozenset(
    {
        "session_title_generation",
        "memory_synthesize",
        "tool_internal_model_call",
        "web_fetch_processing",
        "web_search",
        "workspace_generate_text",
        "git_commit_message",
    }
)

#: Z.ai / BigModel endpoints that bill a GLM Coding Plan rather than metered
#: API usage. A key configured against any other base URL is a pay-as-you-go
#: key, and the preflight fails closed on it exactly as it does for
#: ``XAI_API_KEY`` on Grok Build.
_ZCODE_PLAN_ENDPOINT_MARKERS = (
    "api.z.ai/api/anthropic",
    "api.z.ai/api/coding/",
    "open.bigmodel.cn/api/anthropic",
    "open.bigmodel.cn/api/coding/",
)

# Coding Plan exhaustion surfaces as provider errors from Z.ai. The process
# often exits 1 with only a generic stack on stderr, while the real cause
# ("[1308][Usage limit reached for 5 hour...]" or "[1302][Rate limit...]")
# lands in the harvested session's model_usage.error_message, so both the
# stderr tail and the session rows are scanned. Codes: 1302 rate limit,
# 1308 5-hour/weekly window limit.
_ZCODE_LIMIT_PATTERN = re.compile(
    r"usage limit|rate limit|limit reached|limit will reset|quota|"
    r"insufficient balance|too many requests|\b429\b|\[130[28]\]",
    re.I,
)


def _zcode_home() -> Path:
    """Root of ZCode's CLI state (``~/.zcode`` unless relocated)."""
    override = os.environ.get("ZCODE_STORAGE_DIR") or os.environ.get("ZCODE_HOME")
    return Path(override).expanduser() if override else Path.home() / ".zcode"


def _zcode_user_config_path() -> Path:
    return _zcode_home() / "cli" / "config.json"


def _zcode_credentials_path() -> Path:
    """Shared Z.ai login store (``~/.zcode/v2/credentials.json``)."""
    base = os.environ.get("ZCODE_DATA_BASE_DIR")
    root = Path(base).expanduser() if base else Path.home()
    return root / ".zcode" / "v2" / "credentials.json"


def _zcode_session_db_path(user_config: dict[str, Any] | None = None) -> Path:
    storage = user_config.get("storage") if isinstance(user_config, dict) else None
    configured = storage.get("sessionDbPath") if isinstance(storage, dict) else None
    if isinstance(configured, str) and configured.strip():
        return Path(configured).expanduser()
    return _zcode_home() / "cli" / "db" / "db.sqlite"


def _read_json_file(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _zcode_version(zcode_bin: str) -> str | None:
    """Both lines of ``zcode --version`` (launcher and runtime), joined."""
    if shutil.which(zcode_bin) is None:
        return None
    try:
        proc = subprocess.run(
            [zcode_bin, "--version"],
            capture_output=True,
            text=True,
            timeout=20,
            env=_subscription_env(),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = [ln.strip() for ln in (proc.stdout or proc.stderr).splitlines() if ln.strip()]
    return "; ".join(lines[:2]) if lines else None


def _zcode_preflight(zcode_bin: str = "zcode") -> HarnessPreflight:
    """Readiness receipt for ZCode without launching a model run.

    Authentication is read from ZCode's own stores, presence only, never the
    values: the shared OAuth credential file (``zcode login``, bills the GLM
    Coding Plan) or a Coding Plan API key configured in the user config against
    a plan endpoint. A key against any other endpoint is metered API billing
    and fails closed, matching the XAI_API_KEY / CURSOR_API_KEY rule.
    """
    version = _zcode_version(zcode_bin)
    if version is None:
        return HarnessPreflight(
            harness="zcode",
            available=False,
            version=None,
            authenticated=False,
            auth_mode=None,
            detail=(
                f"{zcode_bin!r} not found on PATH; install with "
                "`npm install -g zcode-app-cli@latest` (Node >= 22.19) and run `zcode login`"
            ),
        )
    creds = _read_json_file(_zcode_credentials_path()) or {}
    if creds.get("oauth:zai:access_token") or creds.get("oauth:zai:refresh_token"):
        return HarnessPreflight(
            harness="zcode",
            available=True,
            version=version,
            authenticated=True,
            auth_mode="subscription",
            plan_name=_zcode_plan_name(creds),
            detail="Z.ai OAuth login (GLM Coding Plan)",
        )
    config = _read_json_file(_zcode_user_config_path()) or {}
    raw_providers = config.get("provider")
    providers: dict[str, Any] = raw_providers if isinstance(raw_providers, dict) else {}
    model_block = config.get("model")
    main_model = str(model_block.get("main") or "") if isinstance(model_block, dict) else ""
    provider_id = main_model.partition("/")[0] if "/" in main_model else ""
    candidates = [providers.get(provider_id)] if provider_id else list(providers.values())
    for entry in candidates:
        if not isinstance(entry, dict):
            continue
        raw_options = entry.get("options")
        options: dict[str, Any] = raw_options if isinstance(raw_options, dict) else {}
        if not str(options.get("apiKey") or "").strip():
            continue
        base_url = str(options.get("baseURL") or "")
        if any(marker in base_url for marker in _ZCODE_PLAN_ENDPOINT_MARKERS):
            return HarnessPreflight(
                harness="zcode",
                available=True,
                version=version,
                authenticated=True,
                auth_mode="subscription",
                detail=f"Coding Plan API key in {_zcode_user_config_path()} ({base_url})",
            )
        return HarnessPreflight(
            harness="zcode",
            available=True,
            version=version,
            authenticated=True,
            auth_mode="api-key",
            detail=(
                f"API key configured against {base_url or 'a custom endpoint'}: metered "
                "billing, not the GLM Coding Plan; run `zcode login` for a subscription run"
            ),
        )
    return HarnessPreflight(
        harness="zcode",
        available=True,
        version=version,
        authenticated=False,
        auth_mode=None,
        detail=f"signed out; run `{zcode_bin} login` (Z.ai OAuth) to bill the GLM Coding Plan",
    )


def _zcode_plan_name(creds: dict[str, Any]) -> str | None:
    """Non-secret plan label from the OAuth user-info blob, if it carries one."""
    info = creds.get("oauth:zai:user_info")
    if isinstance(info, str):
        try:
            info = json.loads(info)
        except json.JSONDecodeError:
            return None
    if not isinstance(info, dict):
        return None
    for key in ("plan", "planName", "plan_name", "package", "packageName", "subscription"):
        value = info.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            label = value.get("name") or value.get("title")
            if isinstance(label, str) and label.strip():
                return label.strip()
    return None


def _zcode_model_ref(model: str, user_config: dict[str, Any] | None) -> tuple[str, str]:
    """Resolve ``(provider_id, "<provider>/<model>")`` for a bare or qualified model.

    The provider id is taken from the user config's own default model
    (``model.main``) when the caller passed a bare model, so we pin exactly the
    provider ZCode is already authenticated against (e.g. ``zai``) rather than
    guessing. A slash-qualified model is honored as-is.
    """
    if "/" in model:
        provider_id = model.split("/", 1)[0]
        return provider_id, model
    default_main = ""
    if isinstance(user_config, dict):
        model_block = user_config.get("model")
        if isinstance(model_block, dict):
            default_main = str(model_block.get("main") or "")
    provider_id = default_main.split("/", 1)[0] if "/" in default_main else "zai"
    return provider_id, f"{provider_id}/{model}"


def _zcode_project_config(
    model: str,
    *,
    network: bool,
    effort: str | None,
    user_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Per-run ``<workspace>/.zcode/config.json`` (merged over the user config).

    Only the keys a clean benchmark must pin: the model, the thought level
    (effort), permission mode, no cross-session memory (repeat N+1 must not
    remember repeat N's task), and the web denies when web is off. Everything
    else (skills, MCP, subagents, the product's default lite model) stays at
    ZCode's defaults, because the column measures model + product harness.

    The referenced provider block is copied verbatim from the user config into
    the project scope. This is required, not cosmetic: setting ``model.main`` in
    a project config makes ZCode resolve the provider in project scope, and
    without the provider's ``baseURL`` (and credential) there it fails with
    "Model provider <id> is missing baseURL" or an auth error. The copied block
    carries the credential, so :func:`_redact_project_config` must be used
    before logging this config anywhere.
    """
    if user_config is None:
        user_config = _read_json_file(_zcode_user_config_path())
    provider_id, model_ref = _zcode_model_ref(model, user_config)
    config: dict[str, Any] = {
        "model": {"main": model_ref},
        "permission": {"mode": "yolo"},
        "features": {"memory": False},
        "memory": {"use": False, "write": False, "autoConsolidate": False},
    }
    providers = user_config.get("provider") if isinstance(user_config, dict) else None
    if isinstance(providers, dict) and isinstance(providers.get(provider_id), dict):
        config["provider"] = {provider_id: providers[provider_id]}
    if effort:
        config["modelCatalog"] = {"overrides": {model_ref: {"reasoning": {"defaultLevel": effort}}}}
    if not network:
        config["permission"]["disallowedTools"] = list(_ZCODE_WEB_TOOLS)
        config["plugins"] = {"enabledPlugins": {_ZCODE_BROWSER_PLUGIN_ID: False}}
    return config


def _redact_project_config(config: dict[str, Any]) -> dict[str, Any]:
    """Deep copy with any provider ``options.apiKey`` masked, for safe logging."""
    redacted: dict[str, Any] = json.loads(json.dumps(config))
    providers = redacted.get("provider")
    if isinstance(providers, dict):
        for entry in providers.values():
            options = entry.get("options") if isinstance(entry, dict) else None
            if isinstance(options, dict) and options.get("apiKey"):
                options["apiKey"] = "***"
    return redacted


def _zcode_find_session(
    db_path: Path, workspace: Path, started_ms: int
) -> tuple[str | None, list[str]]:
    """Locate the session ZCode created for this workspace (plus subagent children)."""
    if not db_path.exists():
        return None, []
    candidates = {str(workspace), os.path.realpath(workspace)}
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            placeholders = ",".join("?" for _ in candidates)
            rows = con.execute(
                f"select id from session where directory in ({placeholders}) "
                "and parent_id is null and time_created >= ? "
                "order by time_created desc limit 1",
                (*candidates, started_ms),
            ).fetchall()
            if not rows:
                return None, []
            root = str(rows[0][0])
            children = [
                str(r[0])
                for r in con.execute(
                    "select id from session where parent_id = ? order by time_created",
                    (root,),
                ).fetchall()
            ]
            return root, children
        finally:
            con.close()
    except Exception:  # sqlite availability is environmental; treat as no session
        return None, []


def _harvest_zcode_session(  # noqa: PLR0912, PLR0915, linear copy + fold loop
    db_path: Path,
    session_id: str,
    child_ids: list[str],
    run_dir: Path,
    stream_f: Any,
    outcome: CliAgentOutcome,
) -> dict[str, int]:
    """Fold ZCode's sqlite session store into the run artifacts.

    ZCode's headless mode prints only the assistant's final text; every
    message, tool call (``part`` rows with ``callID``/``tool``/``state.input``,
    the audit substrate) and per-request token receipt (``model_usage``) lives
    in ``~/.zcode/cli/db/db.sqlite``. This copies the session's rows into
    ``<run_dir>/zcode-session/`` as JSONL, appends message/tool records to the
    stream log so ``run_audit`` can see them, and sums usage into the outcome.
    """
    totals = {"prompt": 0, "completion": 0, "cached": 0, "reasoning": 0, "requests": 0}
    dest = run_dir / "zcode-session"
    dest.mkdir(exist_ok=True)
    ids = [session_id, *child_ids]
    placeholders = ",".join("?" for _ in ids)
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        with (dest / "messages.jsonl").open("w", encoding="utf-8") as mf:
            rows = con.execute(
                f"select m.id, m.session_id, m.sequence, m.time_created, m.data "
                f"from message m where m.session_id in ({placeholders}) "
                "order by m.session_id, m.sequence, m.time_created",
                ids,
            ).fetchall()
            for row in rows:
                try:
                    data = json.loads(row["data"])
                except (TypeError, json.JSONDecodeError):
                    data = {"raw": str(row["data"])[:2000]}
                record = {
                    "type": "message",
                    "session_id": row["session_id"],
                    "message_id": row["id"],
                    "sequence": row["sequence"],
                    "time_created": row["time_created"],
                    "data": data,
                }
                json.dump(sanitize(record), mf)
                mf.write("\n")
                if stream_f is not None:
                    json.dump(sanitize(record), stream_f)
                    stream_f.write("\n")
                parts = con.execute(
                    "select id, sequence, time_created, data from part "
                    "where message_id = ? order by sequence, time_created",
                    (row["id"],),
                ).fetchall()
                for part in parts:
                    try:
                        pdata = json.loads(part["data"])
                    except (TypeError, json.JSONDecodeError):
                        pdata = {"raw": str(part["data"])[:2000]}
                    precord: dict[str, Any] = {
                        "type": "part",
                        "session_id": row["session_id"],
                        "message_id": row["id"],
                        "part_id": part["id"],
                        "data": pdata,
                    }
                    if isinstance(pdata, dict) and pdata.get("type") == "tool":
                        raw_state = pdata.get("state")
                        state: dict[str, Any] = raw_state if isinstance(raw_state, dict) else {}
                        # Normalized tool-call line: the audit keys on
                        # toolCallId and reads path/command args verbatim.
                        precord["tool_call"] = {
                            "toolCallId": pdata.get("callID") or pdata.get("callId"),
                            "name": pdata.get("tool"),
                            "status": state.get("status"),
                            "input": state.get("input"),
                        }
                    json.dump(sanitize(precord), mf)
                    mf.write("\n")
                    if stream_f is not None:
                        json.dump(sanitize(precord), stream_f)
                        stream_f.write("\n")
        models: dict[str, int] = {}
        variants: dict[str, int] = {}
        with (dest / "model_usage.jsonl").open("w", encoding="utf-8") as uf:
            usage_rows = con.execute(
                f"select * from model_usage where session_id in ({placeholders}) "
                "order by started_at",
                ids,
            ).fetchall()
            for u in usage_rows:
                urec = {k: u[k] for k in u.keys()}  # noqa: SIM118, sqlite3.Row
                json.dump(sanitize(urec), uf)
                uf.write("\n")
                if u["status"] == "cancelled":
                    continue
                totals["requests"] += 1
                cache_read = int(u["cache_read_input_tokens"] or 0)
                cache_write = int(u["cache_creation_input_tokens"] or 0)
                totals["prompt"] += int(u["input_tokens"] or 0) + cache_read + cache_write
                totals["completion"] += int(u["output_tokens"] or 0)
                totals["cached"] += cache_read
                totals["reasoning"] += int(u["reasoning_tokens"] or 0)
                # Attribute the run's model/effort from the root session's
                # agent turns. ZCode tags those ``query_source == "main_turn"``;
                # auxiliary calls (title/memory/tool-internal/web) run on the
                # lite model and must not vote. Denylist, not allowlist, so a
                # future turn source is still counted.
                if (
                    u["session_id"] == session_id
                    and (u["query_source"] or "") not in _ZCODE_AUX_QUERY_SOURCES
                ):
                    ref = f"{u['provider_id']}/{u['model_id']}"
                    models[ref] = models.get(ref, 0) + 1
                    if u["variant"]:
                        variants[str(u["variant"])] = variants.get(str(u["variant"]), 0) + 1
        for name in ("turn_usage", "tool_usage"):
            with (dest / f"{name}.jsonl").open("w", encoding="utf-8") as tf:
                for t in con.execute(
                    f"select * from {name} where session_id in ({placeholders})", ids
                ).fetchall():
                    json.dump(sanitize({k: t[k] for k in t.keys()}), tf)  # noqa: SIM118
                    tf.write("\n")
        if models:
            main_ref = max(models.items(), key=lambda kv: kv[1])[0]
            outcome.reported_model = main_ref
            outcome.model_identity_confidence = "cli-reported"
        if variants:
            outcome.reported_effort = max(variants.items(), key=lambda kv: kv[1])[0]
    finally:
        con.close()
    outcome.prompt_tokens = totals["prompt"]
    outcome.completion_tokens = totals["completion"]
    outcome.cached_input_tokens = totals["cached"]
    outcome.reasoning_output_tokens = totals["reasoning"]
    outcome.num_turns = totals["requests"] or None
    return totals


def _harvest_zcode_log(session_id: str, run_dir: Path) -> None:
    """Copy this session's lines from ZCode's daily JSONL log into the run dir."""
    log_dir = _zcode_home() / "cli" / "log"
    if not log_dir.is_dir():
        return
    dest = run_dir / "zcode-session"
    dest.mkdir(exist_ok=True)
    out_path = dest / "log.jsonl"
    with out_path.open("w", encoding="utf-8") as out:
        for path in sorted(log_dir.glob("zcode-*.jsonl")):
            try:
                with path.open(encoding="utf-8", errors="replace") as f:
                    for line in f:
                        if session_id in line:
                            try:
                                out.write(json.dumps(sanitize(json.loads(line))) + "\n")
                            except json.JSONDecodeError:
                                continue
            except OSError:
                continue


def run_zcode_task(  # noqa: PLR0912, PLR0915, linear process + harvest
    *,
    workspace: Path,
    prompt: str,
    model: str,
    priced_spec: str,
    max_turns: int,
    collector: _Collector,
    stream_log_path: Path | None = None,
    timeout_s: float | None = None,
    network: bool = False,
    max_run_cost: float | None = None,
    effort: str | None = None,
    zcode_bin: str = "zcode",
    env_overrides: dict[str, str] | None = None,
    preflight: HarnessPreflight | None = None,
    agent_container: AgentContainerSpec | None = None,
) -> CliAgentOutcome:
    """Run one task through ``zcode --prompt`` billed to a GLM Coding Plan.

    ZCode is Z.ai's desktop harness for GLM; the ``zcode`` command is the
    ``zcode-app-cli`` npm launcher around the same agent runtime
    (``zcode-runtime`` 0.16.x at the time of writing). Verified headless
    surface on that runtime: ``--prompt``/``-p``, ``--cwd``, ``--mode``,
    ``--disallowed-tools``, ``--verbose``, ``--no-color``. The launcher's help
    also advertises ``--max-turns``, ``--settings`` and ``--allowed-tools``,
    but the runtime's strict parser rejects them, so ``max_turns`` cannot be
    forwarded (the run's wall clock bounds it) and per-run settings travel
    through the project-level ``<workspace>/.zcode/config.json`` instead,
    which the runtime merges over the user config.

    Headless mode prints only the assistant's final text; tool calls,
    messages and per-request usage are harvested from ZCode's sqlite session
    store after the run (see :func:`_harvest_zcode_session`), so token
    receipts exist but a live ``--max-run-cost`` cap cannot be enforced.
    """
    if agent_container is not None:
        raise ProviderError(
            "agent-in-container mode supports only the codex and claude-code harnesses, not zcode"
        )
    del priced_spec, max_turns
    workspace = workspace.resolve()
    if timeout_s is not None and timeout_s <= 0:
        raise ProviderError("run budget exhausted before CLI agent start")
    if max_run_cost is not None:
        raise ProviderError(
            "zcode streams no usage during a run (tokens are harvested from its "
            "session store afterwards), so --max-run-cost cannot be enforced; "
            "use a wall-clock --timeout for subscription runs"
        )

    checked = preflight or _zcode_preflight(zcode_bin)
    _require_subscription(checked)

    zcode_dir = workspace / ".zcode"
    zcode_dir.mkdir(exist_ok=True)
    project_config = _zcode_project_config(model, network=network, effort=effort)
    (zcode_dir / "config.json").write_text(
        json.dumps(project_config, indent=1) + "\n", encoding="utf-8"
    )

    cmd = [
        zcode_bin,
        "--prompt",
        prompt,
        "--cwd",
        str(workspace),
        "--mode",
        "yolo",
        "--no-color",
        "--verbose",
    ]
    if not network:
        # Variadic flag: keep it last so it cannot swallow a following value.
        cmd += ["--disallowed-tools", *_ZCODE_WEB_TOOLS]

    collector.record(
        "cli_agent_start",
        {
            "harness": "zcode",
            "argv": [cmd[0], "--prompt", "<prompt omitted>", *cmd[3:]],
            "harness_version": checked.version,
            "project_config": _redact_project_config(project_config),
        },
    )
    env = _subscription_env(env_overrides)
    env["ZCODE_DISABLE_UPDATE_CHECK"] = "1"
    env["NO_UPDATE_NOTIFIER"] = "1"
    env["NO_COLOR"] = "1"
    user_config = _read_json_file(_zcode_user_config_path())
    db_path = _zcode_session_db_path(user_config)
    started_ms = int(time.time() * 1000) - 1000
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=workspace,
            env=env,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            start_new_session=True,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise ProviderError(
            f"{zcode_bin!r} not found on PATH; install with "
            "`npm install -g zcode-app-cli@latest` and run `zcode login`"
        ) from exc

    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for chunk in proc.stderr:
            stderr_chunks.append(chunk)

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    outcome = CliAgentOutcome(
        harness="zcode",
        execution_boundary=(
            "host-workspace; zcode-mode=yolo; memory-off; "
            + ("web-allowed" if network else "web-tools-removed+browser-plugin-off")
        ),
        requested_model=model,
        harness_version=checked.version,
        auth_method=checked.auth_mode,
        plan_name=checked.plan_name,
    )
    killed = {"timeout": False}

    def _kill_on_timeout() -> None:
        killed["timeout"] = True
        _kill_process_group(proc)

    watchdog: threading.Timer | None = None
    if timeout_s is not None:
        watchdog = threading.Timer(timeout_s, _kill_on_timeout)
        watchdog.daemon = True
        watchdog.start()

    stdout_parts: list[str] = []
    stream_f = stream_log_path.open("w", encoding="utf-8") if stream_log_path else None
    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            stdout_parts.append(raw_line)
            if stream_f:
                json.dump(sanitize({"type": "stdout", "text": raw_line.rstrip("\n")}), stream_f)
                stream_f.write("\n")
    finally:
        if watchdog is not None:
            watchdog.cancel()
        proc.wait()
        stderr_thread.join(timeout=5)
        text = "".join(stdout_parts)
        if text.strip():
            collector.record("llm_response", {"text": text[:4000]})
        session_id, child_ids = _zcode_find_session(db_path, workspace, started_ms)
        if session_id:
            outcome.session_id = session_id
        if session_id and stream_log_path is not None:
            try:
                _harvest_zcode_session(
                    db_path, session_id, child_ids, stream_log_path.parent, stream_f, outcome
                )
                _harvest_zcode_log(session_id, stream_log_path.parent)
            except Exception as exc:  # harvest must never mask the run itself
                collector.record("cli_agent_harvest_error", {"error": str(exc)[:500]})
        if stream_f:
            stream_f.close()

    outcome.timed_out = killed["timeout"]
    stderr_text = "".join(stderr_chunks)
    if proc.returncode != 0 or killed["timeout"]:
        if killed["timeout"]:
            # Partial work still counts; the caller diffs and verifies it.
            return outcome
        tail = stderr_text[-600:].strip() or "no stderr"
        # The plan-limit cause is usually buried in the session, not on stderr.
        limit_detail = (
            tail
            if _ZCODE_LIMIT_PATTERN.search(tail)
            else _zcode_session_limit_error(db_path, outcome.session_id)
        )
        if limit_detail:
            raise SubscriptionQuotaError(
                "zcode Coding Plan limit hit, rerun after the window resets "
                f"(use --only-missing to resume): {limit_detail[:300]}"
            )
        raise ProviderError(f"zcode exited with status {proc.returncode}: {tail[:400]}")
    if outcome.session_id is None:
        raise ProviderError(
            "zcode exited 0 but no session for this workspace was found in "
            f"{db_path}; cannot attribute usage or tool calls to the run"
        )
    outcome.subtype = "success"
    outcome.finished = True
    collector.record("cli_agent_result", outcome.summary())
    return outcome


def _zcode_session_limit_error(db_path: Path, session_id: str | None) -> str | None:
    """Return a Coding Plan limit message from the session's usage rows, if any.

    When ZCode hits a 5-hour/weekly window (code 1308) or a rate limit (1302),
    the process exits 1 with only a generic stack on stderr; the real cause is
    recorded in ``model_usage.error_message``. Scanning it lets the suite pause
    on a quota exhaustion (``SubscriptionQuotaError``) instead of hot-retrying.
    """
    if not session_id or not db_path.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            rows = con.execute(
                "select error_message from model_usage "
                "where session_id = ? and error_message is not null "
                "order by started_at desc limit 20",
                (session_id,),
            ).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    for (msg,) in rows:
        if msg and _ZCODE_LIMIT_PATTERN.search(str(msg)):
            return str(msg)
    return None


def _require_subscription(preflight: HarnessPreflight) -> None:
    if preflight.ready:
        return
    detail = preflight.detail or "subscription authentication is not ready"
    raise ProviderError(f"{preflight.harness} preflight failed: {detail}")


@dataclass
class CliAgentOutcome:
    """What a CLI-agent run produced, in the loop's accounting terms."""

    harness: str = "unknown"
    billing: str = "subscription"
    cost_basis: str = "api-equivalent"
    execution_boundary: str | None = None
    requested_model: str | None = None
    reported_model: str | None = None
    model_identity_confidence: str = "requested-only"
    harness_version: str | None = None
    auth_method: str | None = None
    plan_name: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_input_tokens: int = 0
    reasoning_output_tokens: int = 0
    finished: bool = False
    cost_capped: bool = False
    timed_out: bool = False
    session_id: str | None = None
    subtype: str | None = None
    num_turns: int | None = None
    cli_reported_cost_usd: float | None = None
    # Cumulative context+output total when a CLI reports only that (Grok
    # Build's trace `_meta.totalTokens`); no prompt/completion split exists,
    # so it never feeds pricing, it is provenance, not a bill.
    cli_total_tokens: int | None = None
    # Unweighted token counts (input_uncached, cache_read, cache_write,
    # output) for harnesses that report them. ``prompt_tokens`` is not
    # comparable across harnesses: Claude Code's is price-weighted
    # (``_fold_usage``) while Codex's is a raw count including cached input.
    # Provenance only; pricing and published efficiency use the fields above.
    raw_usage: dict[str, int] | None = None
    reported_effort: str | None = None
    sandbox_profile: str | None = None
    # Per-message model names the CLI streamed (Claude Code ``message.model``),
    # so a fallback or routed turn is visible next to the init model.
    served_models: dict[str, int] | None = None
    served_model_switches: int = 0
    # Subscription usage-window snapshot around the task (quota_probe.quota_block).
    quota: dict[str, Any] | None = None
    # Plan credits the CLI metered for the run (Kiro's ``meteringUsage``) when it
    # reports credits instead of tokens; provenance, never priced as dollars.
    cli_reported_credits: float | None = None

    def summary(self) -> dict[str, Any]:
        """Provenance block persisted into the run summary."""
        return {
            "harness": self.harness,
            "harness_version": self.harness_version,
            "billing": self.billing,
            "cost_basis": self.cost_basis,
            "execution_boundary": self.execution_boundary,
            "auth_method": self.auth_method,
            "plan_name": self.plan_name,
            "requested_model": self.requested_model,
            "reported_model": self.reported_model,
            "model_identity_confidence": self.model_identity_confidence,
            "session_id": self.session_id,
            "subtype": self.subtype,
            # Without this a run cut off at its limit reads like a wrong answer.
            "timed_out": self.timed_out,
            "num_turns": self.num_turns,
            "cached_input_tokens": self.cached_input_tokens,
            "reasoning_output_tokens": self.reasoning_output_tokens,
            "cli_reported_cost_usd": self.cli_reported_cost_usd,
            "cli_total_tokens": self.cli_total_tokens,
            "raw_usage": self.raw_usage,
            "reported_effort": self.reported_effort,
            "sandbox_profile": self.sandbox_profile,
            "served_models": self.served_models,
            "served_model_switches": self.served_model_switches,
            "quota": self.quota,
            "cli_reported_credits": self.cli_reported_credits,
        }


#: Claude Code's ``--thinking-display`` values. Headless runs default to
#: progress notes only; an operator can ask for API-side thinking summaries.
CLAUDE_THINKING_DISPLAYS = frozenset({"summarized", "updates", "omitted"})


def claude_thinking_display() -> str | None:
    """Operator-chosen ``--thinking-display`` for Claude Code solver runs.

    Read from ``VULCANBENCH_CLAUDE_THINKING_DISPLAY``; unset keeps the CLI's
    default, so earlier columns' run conditions are unchanged. An unknown
    value fails the run before any model call rather than being ignored.
    """
    value = os.environ.get("VULCANBENCH_CLAUDE_THINKING_DISPLAY", "").strip()
    if not value:
        return None
    if value not in CLAUDE_THINKING_DISPLAYS:
        raise ProviderError(
            f"VULCANBENCH_CLAUDE_THINKING_DISPLAY={value!r} is not one of "
            f"{sorted(CLAUDE_THINKING_DISPLAYS)}"
        )
    return value


def run_claude_code_task(  # noqa: PLR0912, PLR0915, linear stream-parse loop
    *,
    workspace: Path,
    prompt: str,
    model: str,
    priced_spec: str,
    max_turns: int,
    collector: _Collector,
    stream_log_path: Path | None = None,
    timeout_s: float | None = None,
    network: bool = False,
    max_run_cost: float | None = None,
    effort: str | None = None,
    claude_bin: str = "claude",
    env_overrides: dict[str, str] | None = None,
    preflight: HarnessPreflight | None = None,
    agent_container: AgentContainerSpec | None = None,
) -> CliAgentOutcome:
    """Run one task with Claude Code headless in ``workspace``.

    Streams ``--output-format stream-json`` events into the trace (so
    ``replay.html`` still works), enforces the wall-clock budget with a kill
    timer, and enforces ``max_run_cost`` against the cumulative hypothetical
    API cost of the streamed usage. Partial work survives a timeout or cost
    cap and is diffed/verified by the caller, mirroring the loop's semantics.
    """
    if timeout_s is not None and timeout_s <= 0:
        raise ProviderError("run budget exhausted before CLI agent start")

    checked = preflight or _claude_preflight("claude" if agent_container else claude_bin)
    _require_subscription(checked)

    # In container mode the container is the write boundary and Claude Code's
    # own sandboxing is off: --safe-mode's backend needs privileges Docker's
    # default profile does not grant, and --permission-mode auto only
    # auto-grants inside that sandbox (verified live: without it, the first
    # Write blocked on a permission request). So the container runs with
    # permissions bypassed, the Harbor model. Disclosed in the boundary.
    cmd = [
        "claude" if agent_container else claude_bin,
        "-p",
        prompt,
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        model,
        "--max-turns",
        str(max_turns),
        *(
            ["--dangerously-skip-permissions"]
            if agent_container
            else ["--permission-mode", "auto", "--safe-mode"]
        ),
        "--no-session-persistence",
        # Hermetic runs: don't let the operator's user-level config/memory
        # leak instructions into the benchmark.
        "--setting-sources",
        "project",
    ]
    if effort:
        cmd += ["--effort", effort]
    thinking_display = claude_thinking_display()
    if thinking_display:
        # Visibility only: the API thinks and bills the same under every
        # display; "summarized" returns readable summaries of the reasoning
        # into the stream (docs/DECISIONS.md 2026-11-09).
        cmd += ["--thinking-display", thinking_display]
    if not network:
        cmd += ["--disallowedTools", _WEB_TOOLS]

    container_name: str | None = None
    auth_dir: Path | None = None
    staged_original = ""
    if agent_container is not None:
        container_name = f"vb-agent-{uuid.uuid4().hex[:12]}"
        scratch = (
            stream_log_path.parent
            if stream_log_path is not None
            else Path(tempfile.mkdtemp(prefix="vb-agent-"))
        )
        auth_dir = _stage_claude_code_auth(scratch)
        staged_original = (auth_dir / ".credentials.json").read_text(encoding="utf-8")
        cmd = (
            _agent_container_argv(
                agent_container,
                workspace.resolve(),
                container_name,
                mounts={auth_dir: "/claude-config"},
                env={"CLAUDE_CONFIG_DIR": "/claude-config", "HOME": "/tmp"},
            )
            + cmd
        )

    probe_env = _subscription_env(env_overrides)
    probe_quota = os.environ.get("VULCANBENCH_QUOTA_PROBE") == "1"
    probe_before = probe_claude_usage(claude_bin, model, probe_env) if probe_quota else None
    collector.record(
        "cli_agent_start",
        {
            "harness": "claude-code",
            "argv": [cmd[0], "-p", "<prompt omitted>", *cmd[3:]],
            "agent_container": (
                {"image": agent_container.image, "name": container_name}
                if agent_container
                else None
            ),
        },
    )

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=workspace,
            env=_subscription_env(env_overrides),
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            start_new_session=True,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError as e:
        if auth_dir is not None:
            _remove_staged_auth(auth_dir)  # nothing ran, so nothing was refreshed
        raise ProviderError(
            f"{claude_bin!r} not found on PATH; install Claude Code and sign in "
            "with your subscription by running `claude` once"
        ) from e

    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for chunk in proc.stderr:
            stderr_chunks.append(chunk)

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    outcome = CliAgentOutcome(
        harness="claude-code",
        execution_boundary=(
            f"container-workspace; permissions=bypass (container is the "
            f"sandbox); image={agent_container.image}"
            if agent_container
            else "host-workspace; permission-mode=auto; safe-mode"
        ),
        requested_model=model,
        harness_version=checked.version,
        auth_method=checked.auth_mode,
        plan_name=checked.plan_name,
    )
    killed = {"timeout": False, "cost": False}

    def _kill_on_timeout() -> None:
        killed["timeout"] = True
        if container_name is not None:
            # Killing the docker client alone leaves the container running.
            _kill_agent_container(container_name)
        _kill_process_group(proc)

    watchdog: threading.Timer | None = None
    if timeout_s is not None:
        watchdog = threading.Timer(timeout_s, _kill_on_timeout)
        watchdog.daemon = True
        watchdog.start()

    usage_by_msg: dict[str, dict[str, Any]] = {}
    result_msg: dict[str, Any] | None = None
    served: Counter[str] = Counter()
    last_served: str | None = None
    stream_first: dict[str, Any] | None = None
    stream_last: dict[str, Any] | None = None
    stream_f = stream_log_path.open("w", encoding="utf-8") if stream_log_path else None
    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if stream_f:
                json.dump(sanitize(event), stream_f)
                stream_f.write("\n")
            etype = event.get("type")
            if etype == "system" and event.get("subtype") == "init":
                outcome.session_id = event.get("session_id")
                reported_model = event.get("model")
                if reported_model:
                    outcome.reported_model = str(reported_model)
                    outcome.model_identity_confidence = "cli-reported"
                collector.record(
                    "cli_agent_init",
                    {
                        "session_id": outcome.session_id,
                        "model": reported_model,
                        "harness_version": outcome.harness_version,
                    },
                )
            elif etype == "rate_limit_event":
                snapshot = parse_rate_limit_info(event.get("rate_limit_info"))
                if snapshot is not None:
                    stream_first = stream_first or snapshot
                    stream_last = snapshot
            elif etype == "assistant":
                msg = event.get("message") or {}
                usage = msg.get("usage")
                msg_model = msg.get("model")
                if isinstance(msg_model, str) and msg_model:
                    # Count per message id, like usage: a re-emitted block
                    # must not look like a second routed turn.
                    msg_key = str(msg.get("id") or len(usage_by_msg))
                    if msg_key not in usage_by_msg or not isinstance(usage, dict):
                        if last_served is not None and msg_model != last_served:
                            outcome.served_model_switches += 1
                        last_served = msg_model
                        served[msg_model] += 1
                if isinstance(usage, dict):
                    # Keyed by message id: some CLI versions re-emit a message
                    # per content block; overwriting avoids double counting.
                    usage_by_msg[str(msg.get("id") or len(usage_by_msg))] = usage
                collector.record("llm_response", _assistant_trace_data(msg))
                if max_run_cost is not None:
                    p, c = _fold_usage_totals(usage_by_msg.values())
                    run_cost = cost_usd(priced_spec, p, c)
                    if run_cost is not None and run_cost >= max_run_cost:
                        collector.record(
                            "cost_cap_exceeded",
                            {"cost_usd": run_cost, "max_run_cost": max_run_cost},
                        )
                        outcome.cost_capped = True
                        killed["cost"] = True
                        proc.kill()
                        break
            elif etype == "user":
                for block in (event.get("message") or {}).get("content") or []:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        collector.record(
                            "tool_observation",
                            {
                                "tool": block.get("tool_use_id", ""),
                                "result": block.get("content"),
                                "error": "tool error" if block.get("is_error") else None,
                            },
                        )
            elif etype == "result":
                result_msg = event
    finally:
        if watchdog is not None:
            watchdog.cancel()
        if stream_f:
            stream_f.close()
        if container_name is not None:
            _kill_agent_container(container_name)
        if auth_dir is not None:
            saved = _sync_claude_code_auth_back(auth_dir, staged_original)
            _finish_staged_auth(auth_dir, saved=saved)

    proc.wait()
    stderr_thread.join(timeout=5)
    outcome.timed_out = killed["timeout"]
    outcome.served_models = dict(served) or None
    probe_after = probe_claude_usage(claude_bin, model, probe_env) if probe_quota else None
    outcome.quota = quota_block(
        stream_first=stream_first,
        stream_last=stream_last,
        probe_before=probe_before,
        probe_after=probe_after,
    )
    if outcome.quota is not None:
        collector.record("cli_agent_quota", outcome.quota)

    if result_msg is None:
        # Killed by the budget/cost watchdog (partial work still counts), or
        # the CLI died without reporting, approximate usage from the stream.
        outcome.prompt_tokens, outcome.completion_tokens = _fold_usage_totals(usage_by_msg.values())
        outcome.raw_usage = _anthropic_raw_usage(usage_by_msg.values())
        outcome.num_turns = len(usage_by_msg)
        if not (killed["timeout"] or killed["cost"]):
            tail = "".join(stderr_chunks)[-500:].strip()
            raise ProviderError(
                f"claude code exited without a result (exit {proc.returncode}): {tail or 'no stderr'}"
            )
        return outcome

    usage = result_msg.get("usage") or {}
    outcome.prompt_tokens, outcome.completion_tokens = _fold_usage(usage)
    outcome.raw_usage = _anthropic_raw_usage([usage])
    outcome.subtype = result_msg.get("subtype")
    outcome.num_turns = result_msg.get("num_turns")
    outcome.session_id = result_msg.get("session_id") or outcome.session_id
    reported = result_msg.get("total_cost_usd")
    if isinstance(reported, (int, float)):
        outcome.cli_reported_cost_usd = float(reported)
    result_text = str(result_msg.get("result") or "")

    if result_msg.get("is_error") or outcome.subtype != "success":
        if _LIMIT_PATTERN.search(result_text):
            raise SubscriptionQuotaError(
                "claude code subscription limit hit, rerun after the window "
                f"resets (use --only-missing to resume): {result_text[:300]}"
            )
        if outcome.subtype == "error_max_turns":
            # Ran out of turns: a legitimate outcome (like the loop exhausting
            # max_steps); the partial diff is verified and scored honestly.
            collector.record("cli_agent_result", outcome.summary())
            return outcome
        raise ProviderError(f"claude code run failed ({outcome.subtype}): {result_text[:300]}")

    outcome.finished = True
    collector.record("cli_agent_result", outcome.summary())
    return outcome


def _assistant_trace_data(msg: dict[str, Any]) -> dict[str, Any]:
    """Mirror the loop's ``llm_response`` trace shape so replay.html renders."""
    blocks = [b for b in msg.get("content") or [] if isinstance(b, dict)]
    text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    tool_calls = [
        {"id": b.get("id", ""), "name": b.get("name", ""), "arguments": b.get("input") or {}}
        for b in blocks
        if b.get("type") == "tool_use"
    ]
    return {"content": text or None, "tool_calls": tool_calls, "usage": msg.get("usage") or {}}


def _codex_item_trace_data(item: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """Translate a Codex JSONL item to a replay-compatible event."""
    item_type = item.get("type")
    if item_type == "agent_message":
        return "llm_response", {
            "content": item.get("text"),
            "tool_calls": [],
            "usage": {},
        }
    if item_type == "command_execution":
        return "tool_observation", {
            "tool": "command_execution",
            "id": item.get("id"),
            "command": item.get("command"),
            "result": item.get("aggregated_output") or item.get("output"),
            "exit_code": item.get("exit_code"),
            "status": item.get("status"),
        }
    if item_type in _CODEX_TOOL_ITEMS:
        return "tool_observation", {
            "tool": item_type,
            "id": item.get("id"),
            "result": item,
            "status": item.get("status"),
        }
    return None


_CODEX_TOOL_ITEMS = frozenset({"command_execution", "file_change", "mcp_tool_call", "web_search"})

#: Codex config that removes the tools served from OpenAI's side, which no
#: sandbox network rule can block: the built-in web tool and the account's
#: connected apps, plugins and browser/computer tools (``codex_apps`` exposed
#: a search service plus the account's Gmail and Calendar connectors). All
#: are on by default even with ``--ignore-user-config`` (checked on 0.166.0).
#: Same set as Frontier v5's ``scripts/frontier-v5/codex-gate.toml``
#: (docs/DECISIONS.md 2026-10-31); the Claude Code counterpart is
#: ``--disallowedTools WebSearch,WebFetch``. Unknown feature names are
#: ignored by Codex, so a pinned older CLI accepts the whole list.
_CODEX_NO_WEB_CONFIG = (
    'web_search="disabled"',
    "features.apps=false",
    "features.plugins=false",
    "features.remote_plugin=false",
    "features.browser_use=false",
    "features.browser_use_external=false",
    "features.in_app_browser=false",
    "features.computer_use=false",
)


def run_codex_task(  # noqa: PLR0912, PLR0915, linear process/stream adapter
    *,
    workspace: Path,
    prompt: str,
    model: str,
    priced_spec: str,
    max_turns: int,
    collector: _Collector,
    stream_log_path: Path | None = None,
    timeout_s: float | None = None,
    network: bool = False,
    max_run_cost: float | None = None,
    effort: str | None = None,
    codex_bin: str = "codex",
    env_overrides: dict[str, str] | None = None,
    preflight: HarnessPreflight | None = None,
    agent_container: AgentContainerSpec | None = None,
) -> CliAgentOutcome:
    """Run one task through ``codex exec --json`` using ChatGPT auth.

    With ``agent_container`` the same command runs inside a container (the
    image ships its own codex binary); auth is a run-scoped copy of the host
    credentials and the workspace is mounted at its host path.
    """
    del priced_spec, max_turns
    # The subprocess also uses this directory as cwd. Passing a relative path
    # to ``--cd`` would make Codex resolve it a second time from inside itself.
    workspace = workspace.resolve()
    if timeout_s is not None and timeout_s <= 0:
        raise ProviderError("run budget exhausted before CLI agent start")
    if max_run_cost is not None:
        raise ProviderError(
            "codex reports usage at turn completion, so --max-run-cost cannot be "
            "enforced live; use a wall-clock --timeout for subscription runs"
        )

    checked = preflight or _codex_preflight("codex" if agent_container else codex_bin)
    _require_subscription(checked)
    # In container mode the container is the sandbox (the Harbor model), and
    # codex's own Landlock-based workspace-write sandbox does not work under
    # Docker's seccomp profile anyway (verified live: every file write was
    # rejected), so the CLI sandbox is disabled there.
    cmd = [
        "codex" if agent_container else codex_bin,
        "exec",
        "--json",
        "--ephemeral",
        "--ignore-user-config",
        "--sandbox",
        "danger-full-access" if agent_container else "workspace-write",
        "--cd",
        str(workspace),
        "--model",
        model,
    ]
    if effort:
        cmd += ["--config", f'model_reasoning_effort="{effort}"']
    if network and agent_container is None:
        cmd += ["--config", "sandbox_workspace_write.network_access=true"]
    if not network:
        for setting in _CODEX_NO_WEB_CONFIG:
            cmd += ["--config", setting]
    cmd.append("-")

    container_name: str | None = None
    auth_dir: Path | None = None
    if agent_container is not None:
        container_name = f"vb-agent-{uuid.uuid4().hex[:12]}"
        scratch = (
            stream_log_path.parent
            if stream_log_path is not None
            else Path(tempfile.mkdtemp(prefix="vb-agent-"))
        )
        auth_dir = _stage_codex_auth(scratch)
        cmd = (
            _agent_container_argv(
                agent_container,
                workspace,
                container_name,
                mounts={auth_dir: "/codex-auth"},
                env={"CODEX_HOME": "/codex-auth", "HOME": "/tmp"},
            )
            + cmd
        )

    collector.record(
        "cli_agent_start",
        {
            "harness": "codex",
            "argv": [*cmd[:-1], "<prompt via stdin>"],
            "harness_version": checked.version,
            "agent_container": (
                {"image": agent_container.image, "name": container_name}
                if agent_container
                else None
            ),
        },
    )
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=workspace,
            env=_subscription_env(env_overrides),
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            start_new_session=True,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        if auth_dir is not None:
            _remove_staged_auth(auth_dir)  # nothing ran, so nothing was refreshed
        raise ProviderError(
            f"{codex_bin!r} not found on PATH; install Codex and run `codex login` "
            "with a ChatGPT subscription"
        ) from exc

    assert proc.stdin is not None
    proc.stdin.write(prompt)
    proc.stdin.close()
    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for chunk in proc.stderr:
            stderr_chunks.append(chunk)

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()
    outcome = CliAgentOutcome(
        harness="codex",
        execution_boundary=(
            f"container-workspace; sandbox=container (CLI sandbox off); "
            f"image={agent_container.image}"
            if agent_container
            else "host-workspace; sandbox=workspace-write"
        ),
        requested_model=model,
        harness_version=checked.version,
        auth_method=checked.auth_mode,
        plan_name=checked.plan_name,
    )
    killed = {"timeout": False}

    def _kill_on_timeout() -> None:
        killed["timeout"] = True
        if container_name is not None:
            # Killing the docker client alone leaves the container running.
            _kill_agent_container(container_name)
        _kill_process_group(proc)

    watchdog: threading.Timer | None = None
    if timeout_s is not None:
        watchdog = threading.Timer(timeout_s, _kill_on_timeout)
        watchdog.daemon = True
        watchdog.start()

    terminal_error: str | None = None
    saw_turn_completed = False
    stream_f = stream_log_path.open("w", encoding="utf-8") if stream_log_path else None
    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if stream_f:
                json.dump(sanitize(event), stream_f)
                stream_f.write("\n")
            event_type = event.get("type")
            if event_type == "thread.started":
                outcome.session_id = event.get("thread_id")
                collector.record(
                    "cli_agent_init",
                    {
                        "session_id": outcome.session_id,
                        "model": model,
                        "harness_version": outcome.harness_version,
                    },
                )
            elif event_type == "item.started":
                # Codex's stream has no times; this trace event is the call's start.
                item = event.get("item") or {}
                if item.get("type") in _CODEX_TOOL_ITEMS:
                    collector.record("tool_call", {"tool": item["type"], "id": item.get("id")})
            elif event_type == "item.completed":
                translated = _codex_item_trace_data(event.get("item") or {})
                if translated:
                    collector.record(*translated)
            elif event_type == "turn.completed":
                saw_turn_completed = True
                usage = event.get("usage") or {}
                outcome.prompt_tokens = int(usage.get("input_tokens", 0) or 0)
                outcome.cached_input_tokens = int(usage.get("cached_input_tokens", 0) or 0)
                outcome.completion_tokens = int(usage.get("output_tokens", 0) or 0)
                outcome.reasoning_output_tokens = int(usage.get("reasoning_output_tokens", 0) or 0)
                # OpenAI's input_tokens already includes the cached part.
                outcome.raw_usage = {
                    "input_uncached": max(outcome.prompt_tokens - outcome.cached_input_tokens, 0),
                    "cache_read": outcome.cached_input_tokens,
                    "cache_write": 0,
                    "output": outcome.completion_tokens,
                }
                outcome.subtype = "success"
                outcome.finished = True
            elif event_type in {"turn.failed", "error"}:
                payload = event.get("error") or event.get("message") or event
                terminal_error = str(payload)
    finally:
        if watchdog is not None:
            watchdog.cancel()
        if stream_f:
            stream_f.close()
        if container_name is not None:
            _kill_agent_container(container_name)
        if auth_dir is not None:
            _finish_staged_auth(auth_dir, saved=_sync_codex_auth_back(auth_dir))

    proc.wait()
    stderr_thread.join(timeout=5)
    outcome.timed_out = killed["timeout"]
    if outcome.timed_out:
        return outcome
    if not saw_turn_completed or proc.returncode != 0:
        detail = terminal_error or "".join(stderr_chunks)[-500:].strip() or "no error detail"
        if _LIMIT_PATTERN.search(detail):
            raise SubscriptionQuotaError(
                "codex subscription limit hit, rerun after the window resets "
                f"(use --only-missing to resume): {detail[:300]}"
            )
        raise ProviderError(f"codex exec failed (exit {proc.returncode}): {detail[:500]}")
    collector.record("cli_agent_result", outcome.summary())
    return outcome


@dataclass(frozen=True)
class ClaudeCodeAdapter:
    harness_id: str = "claude-code"

    def capabilities(self) -> HarnessCapabilities:
        return HarnessCapabilities(
            harness=self.harness_id,
            display_name="Claude Code",
            executable="claude",
            structured_events=True,
            reports_tokens=True,
            reports_model=True,
            supports_effort=True,
            supports_live_cost_cap=True,
            sandbox="native-permission-auto; host workspace",
        )

    def preflight(self) -> HarnessPreflight:
        return _claude_preflight()

    def run_task(self, **kwargs: Any) -> CliAgentOutcome:
        return run_claude_code_task(**kwargs)


@dataclass(frozen=True)
class CodexAdapter:
    harness_id: str = "codex"

    def capabilities(self) -> HarnessCapabilities:
        return HarnessCapabilities(
            harness=self.harness_id,
            display_name="Codex CLI",
            executable="codex",
            structured_events=True,
            reports_tokens=True,
            reports_model=False,
            supports_effort=True,
            supports_live_cost_cap=False,
            sandbox="workspace-write",
        )

    def preflight(self) -> HarnessPreflight:
        return _codex_preflight()

    def run_task(self, **kwargs: Any) -> CliAgentOutcome:
        return run_codex_task(**kwargs)


@dataclass(frozen=True)
class CursorAdapter:
    harness_id: str = "cursor"

    def capabilities(self) -> HarnessCapabilities:
        return HarnessCapabilities(
            harness=self.harness_id,
            display_name="Cursor CLI",
            executable="cursor-agent",
            structured_events=True,
            # stream-json carries no usage or cost fields: token counts and
            # API-equivalent value are honestly unavailable for cursor runs.
            reports_tokens=False,
            reports_model=True,
            supports_effort=True,
            supports_live_cost_cap=False,
            sandbox="cursor-sandbox=enabled; force-allow",
        )

    def preflight(self) -> HarnessPreflight:
        return _cursor_preflight()

    def run_task(self, **kwargs: Any) -> CliAgentOutcome:
        return run_cursor_task(**kwargs)


@dataclass(frozen=True)
class GrokBuildAdapter:
    harness_id: str = "grok-build"

    def capabilities(self) -> HarnessCapabilities:
        return HarnessCapabilities(
            harness=self.harness_id,
            display_name="Grok Build",
            executable="grok",
            structured_events=True,
            # grok >= 1.0 streams per-call usage and an end event with the
            # full token split and the CLI's own total_cost_usd.
            reports_tokens=True,
            reports_model=True,
            supports_effort=True,
            supports_live_cost_cap=True,
            sandbox="grok-sandbox=vulcanbench (workspace writes, kernel-denied repo)",
        )

    def preflight(self) -> HarnessPreflight:
        return _grok_build_preflight()

    def run_task(self, **kwargs: Any) -> CliAgentOutcome:
        return run_grok_build_task(**kwargs)


@dataclass(frozen=True)
class ZCodeAdapter:
    harness_id: str = "zcode"

    def capabilities(self) -> HarnessCapabilities:
        return HarnessCapabilities(
            harness=self.harness_id,
            display_name="ZCode",
            executable="zcode",
            # Headless stdout is plain text; the structured record (messages,
            # tool calls with inputs, per-request usage) is harvested from
            # ZCode's sqlite session store after the run.
            structured_events=True,
            reports_tokens=True,
            reports_model=True,
            supports_effort=True,
            supports_live_cost_cap=False,
            sandbox="zcode-mode=yolo; host workspace (web tools removed)",
        )

    def preflight(self) -> HarnessPreflight:
        return _zcode_preflight()

    def run_task(self, **kwargs: Any) -> CliAgentOutcome:
        return run_zcode_task(**kwargs)


_CLI_AGENT_ADAPTERS: dict[str, CliAgentAdapter] = {
    "claude-code": ClaudeCodeAdapter(),
    "codex": CodexAdapter(),
    "cursor": CursorAdapter(),
    "grok-build": GrokBuildAdapter(),
    "zcode": ZCodeAdapter(),
}


def get_cli_agent_adapter(spec_or_name: str) -> CliAgentAdapter:  # noqa: PLR0911 - one lazy import per adapter
    """Resolve a harness name or ``harness:model`` spec to its adapter."""
    name = spec_or_name.partition(":")[0].strip().lower()
    if name == "muse-code":
        # Imported lazily: muse_code depends on this module, so a top-level import would cycle.
        from harness.agent.muse_code import MuseCodeAdapter  # noqa: PLC0415

        return MuseCodeAdapter()
    if name == "pi":
        # Same lazy import: pi_agent builds on this module's helpers.
        from harness.agent.pi_agent import PiAdapter  # noqa: PLC0415

        return PiAdapter()
    if name == "mirror":
        # Same lazy import: mirror_cli builds on this module's helpers.
        from harness.agent.mirror_cli import MirrorAdapter  # noqa: PLC0415

        return MirrorAdapter()
    if name == "dsh":
        # Same lazy import: deepseek_harness builds on this module's helpers.
        from harness.agent.deepseek_harness import DeepSeekHarnessAdapter  # noqa: PLC0415

        return DeepSeekHarnessAdapter()
    if name == "kimi-code":
        # Same lazy import: kimi_code builds on this module's helpers.
        from harness.agent.kimi_code import KimiCodeAdapter  # noqa: PLC0415

        return KimiCodeAdapter()
    if name == "agy":
        # Same lazy import: antigravity_cli builds on this module's helpers.
        from harness.agent.antigravity_cli import AntigravityAdapter  # noqa: PLC0415

        return AntigravityAdapter()
    if name == "kiro":
        # Same lazy import: kiro_cli builds on this module's helpers.
        from harness.agent.kiro_cli import KiroAdapter  # noqa: PLC0415

        return KiroAdapter()
    if name == "devin":
        # Same lazy import: devin_cli builds on this module's helpers.
        from harness.agent.devin_cli import DevinAdapter  # noqa: PLC0415

        return DevinAdapter()
    try:
        return _CLI_AGENT_ADAPTERS[name]
    except KeyError as exc:
        known = ", ".join(sorted(_CLI_AGENT_ADAPTERS))
        raise ValueError(f"unknown execution harness {name!r}; known: {known}") from exc


def list_cli_agent_adapters() -> list[CliAgentAdapter]:
    """All external harness adapters in stable display order."""
    return [get_cli_agent_adapter(name) for name in sorted(CLI_AGENT_PROVIDERS)]


def _fold_codex_judge_usage(usage: dict[str, Any]) -> tuple[int, int]:
    """Codex usage fields to effective tokens for a single-shot judge call.

    OpenAI bills cached input at ~0.1x, and Codex's ``input_tokens`` INCLUDES
    the cached portion (unlike Anthropic's split fields), so fold it down.
    """
    total_in = int(usage.get("input_tokens", 0) or 0)
    cached = min(int(usage.get("cached_input_tokens", 0) or 0), total_in)
    prompt = round((total_in - cached) + cached * 0.1)
    return prompt, int(usage.get("output_tokens", 0) or 0)


class CodexProvider(LLMProvider):
    """Single-shot completions through Codex headless.

    Used for judge/grader calls when the run model is a ``codex:`` spec, so
    evaluation also bills the subscription. Runs in the read-only sandbox;
    tool calling is not supported, judges and graders are plain
    prompt-in/text-out completions.
    """

    @property
    def name(self) -> str:
        return "codex"

    def complete(  # noqa: PLR0912, linear stream-parse over event kinds
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        timeout_s: float | None = None,
        effort: str | None = None,
    ) -> LLMResponse:
        del tools, effort
        prompt = "\n\n".join(str(m.get("content", "")) for m in messages)
        cmd = [
            "codex",
            "exec",
            "--json",
            "--ephemeral",
            "--ignore-user-config",
            "--model",
            self.model,
            "--sandbox",
            "read-only",
            "-",
        ]
        try:
            proc = subprocess.run(
                cmd,
                input=prompt,
                capture_output=True,
                text=True,
                timeout=timeout_s if timeout_s and timeout_s > 0 else 600,
                env=_subscription_env(),
                check=False,
            )
        except FileNotFoundError as e:
            raise ProviderError("'codex' not found on PATH for judge/grader call") from e
        except subprocess.TimeoutExpired as e:
            raise ProviderError("codex judge/grader call timed out") from e

        text = ""
        prompt_tokens = completion_tokens = 0
        error_text: str | None = None
        for raw_line in proc.stdout.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            etype = str(event.get("type") or "")
            if etype == "item.completed":
                item = event.get("item") or {}
                itype = str(item.get("item_type") or item.get("type") or "")
                if itype in ("assistant_message", "agent_message"):
                    text = str(item.get("text") or "")
                elif itype == "error":
                    error_text = str(item.get("message") or "")
            elif etype == "turn.completed":
                p, c = _fold_codex_judge_usage(event.get("usage") or {})
                prompt_tokens += p
                completion_tokens += c
            elif etype in ("turn.failed", "error"):
                error_text = str(
                    (event.get("error") or {}).get("message") or event.get("message") or "error"
                )
        if error_text and _LIMIT_PATTERN.search(error_text):
            raise ProviderError(f"codex subscription limit hit: {error_text[:300]}")
        if proc.returncode != 0:
            raise ProviderError(
                f"codex judge call failed (exit {proc.returncode}): "
                f"{(error_text or proc.stderr or proc.stdout)[-300:]}"
            )
        if error_text:
            raise ProviderError(f"codex judge call errored: {error_text[:300]}")
        return LLMResponse(
            content=text or None,
            usage=TokenUsage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
            raw={"stdout_tail": proc.stdout[-1000:]},
        )


class ClaudeCodeProvider(LLMProvider):
    """Single-shot completions through Claude Code headless.

    Used for judge/grader calls when the run model is a ``claude-code:`` spec,
    so evaluation also bills the subscription. Tool calling is not supported,
    judges and graders are plain prompt-in/JSON-out completions.
    """

    @property
    def name(self) -> str:
        return "claude-code"

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        timeout_s: float | None = None,
        effort: str | None = None,
    ) -> LLMResponse:
        del tools, effort
        _require_subscription(_claude_preflight())
        system = "\n\n".join(
            str(m.get("content", "")) for m in messages if m.get("role") == "system"
        ).strip()
        prompt = "\n\n".join(
            str(m.get("content", "")) for m in messages if m.get("role") != "system"
        )
        cmd = [
            "claude",
            "-p",
            prompt,
            "--output-format",
            "json",
            "--model",
            self.model,
            "--max-turns",
            "1",
            "--permission-mode",
            "auto",
            "--safe-mode",
            "--no-session-persistence",
            "--setting-sources",
            "project",
            "--disallowedTools",
            _JUDGE_DISALLOWED_TOOLS,
        ]
        if system:
            cmd += ["--append-system-prompt", system]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_s if timeout_s and timeout_s > 0 else 600,
                env=_subscription_env(),
                check=False,
            )
        except FileNotFoundError as e:
            raise ProviderError("'claude' not found on PATH for judge/grader call") from e
        except subprocess.TimeoutExpired as e:
            raise ProviderError("claude code judge/grader call timed out") from e
        if proc.returncode != 0:
            try:  # a refusal is usually one plain sentence inside the JSON
                detail = str(json.loads(proc.stdout)["result"])[:300]
            except (ValueError, KeyError, TypeError):
                detail = (proc.stderr or proc.stdout)[-300:]
            if _LIMIT_PATTERN.search(detail):
                raise SubscriptionQuotaError(f"claude code subscription limit hit: {detail}")
            raise ProviderError(f"claude code judge call failed (exit {proc.returncode}): {detail}")
        try:
            body: dict[str, Any] = json.loads(proc.stdout)
        except json.JSONDecodeError as e:
            raise ProviderError(f"claude code returned non-JSON output: {proc.stdout[:200]}") from e
        text = str(body.get("result") or "")
        if body.get("is_error"):
            if _LIMIT_PATTERN.search(text):
                raise SubscriptionQuotaError(f"claude code subscription limit hit: {text[:300]}")
            raise ProviderError(f"claude code judge call errored: {text[:300]}")
        p, c = _fold_usage(body.get("usage") or {})
        return LLMResponse(
            content=text or None,
            usage=TokenUsage(prompt_tokens=p, completion_tokens=c),
            raw=body,
        )
