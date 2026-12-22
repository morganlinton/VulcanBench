"""Read recorded runs into one shape: a run, and the spans inside it.

Two units, because questions come at two sizes. A **run** is one attempt at one
task (did it pass, how long, how much). A **span** is one thing that happened in
it: something the agent wrote, or one tool call with its result. Spans are
numbered ``S1``, ``S2``... so a finding can point at the exact place.

Reads VulcanBench run directories (``summary.json``) and Harbor trials
(``result.json`` with an ATIF ``trajectory.json``), so Terminal-Bench style jobs
work too. Loading never writes to a run.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import Any

from harness.agent import tool_calls
from harness.redaction import redact
from harness.task_metadata import resolve_agent_timeout_s

TASKS_BASE = Path("tasks")
#: Never descended into while looking for runs: the agent's files, not ours.
_SKIP_DIRS = {"workspace", "node_modules", ".git", ".venv", "artifacts", "sessions"}
_BASE64 = re.compile(r"[A-Za-z0-9+/=_-]{400,}")


@dataclass(frozen=True)
class Span:
    """One step of a run. ``text`` is what was written, or the tool's input."""

    index: int
    kind: str  # text | call
    text: str
    tool: str = ""
    tool_kind: str = ""
    status: str = ""
    exit_code: int | None = None
    output: str = ""
    at: str | None = None
    duration_ms: int | None = None

    @property
    def ref(self) -> str:
        return f"S{self.index}"

    @property
    def failed(self) -> bool:
        return self.status in ("error", "rejected")

    @property
    def full_text(self) -> str:
        return f"{self.text}\n{self.output}" if self.output else self.text


@dataclass
class Run:
    """One attempt at one task by one model."""

    run_id: str
    task_id: str
    model: str
    path: Path
    source: str  # vulcanbench | harbor
    effort: str = ""
    harness: str = ""
    harness_version: str = ""
    suite: str = ""
    solved: bool | None = None
    score: float | None = None
    duration_s: float | None = None
    time_limit_s: float | None = None
    #: The task's limit today, when this run lasted longer than it: it ran under another one.
    outran_limit_s: float | None = None
    timed_out: bool = False
    stop_reason: str = ""
    cost_usd: float | None = None
    tokens: int | None = None
    started_at: str = ""
    error: str = ""
    failing_tests: list[str] = field(default_factory=list)
    network: str = ""
    sandbox: str = ""
    task_hash: str = ""
    task_dir: Path | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def column(self) -> str:
        """The model and effort, as one leaderboard column."""
        return f"{self.model} @ {self.effort}" if self.effort else self.model

    @cached_property
    def _loaded(self) -> tuple[list[Span], str]:
        try:
            return (_harbor_spans(self.path) if self.source == "harbor" else _spans(self)), ""
        except (
            tool_calls.CaptureUnavailable, OSError, EOFError, zlib.error,
            ValueError, KeyError, IndexError, TypeError, AttributeError,
        ) as exc:  # fmt: skip
            return [], f"{type(exc).__name__}: {exc}"

    @property
    def spans(self) -> list[Span]:
        """The run's steps; empty when its record holds none (see ``spans_error``)."""
        return self._loaded[0]

    @property
    def spans_error(self) -> str:
        return self._loaded[1]

    @cached_property
    def patch(self) -> str:
        """The agent's final change, where the run kept one."""
        path = self.path / "final.patch"
        if path.is_file() and inside(self.path, path):
            return redact(path.read_text(encoding="utf-8", errors="replace"))
        return ""


def as_text(value: Any) -> str:
    """Any recorded value as redacted, readable text, with images and blobs taken out."""
    if value is None:
        return ""
    if isinstance(value, list) and all(isinstance(b, dict) for b in value):
        value = "\n".join(
            str(b.get("text")) if b.get("text") else f"[{b.get('type', 'block')}]" for b in value
        )
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, default=str)
    if len(value) > 400:
        value = _BASE64.sub("[binary data removed]", value)
    return redact(value)


def inside(root: Path, path: Path) -> bool:
    """Whether ``path`` really lies under ``root``. A downloaded task must not be able to link
    to a private file and have it read into a prompt or a report."""
    return path.resolve().is_relative_to(root.resolve())


def _call_text(value: Any) -> str:
    """A call's input: the bare command for a shell call, else its JSON."""
    if isinstance(value, dict):
        for key in ("command", "cmd"):
            command = value.get(key)
            if isinstance(command, str):
                return as_text(command)
            if isinstance(command, list):
                return as_text(" ".join(map(str, command)))
        if list(value) == ["input"] and isinstance(value["input"], str):
            return as_text(value["input"])  # Codex wraps a whole script this way
    return as_text(value)


def _call_output(value: Any) -> str:
    """A call's output: unwrap the ``output``/``stdout`` field many harnesses nest it in."""
    body = value
    if isinstance(body, str) and body.startswith("{"):
        try:
            body = json.loads(body)
        except json.JSONDecodeError:
            return as_text(value)
    if isinstance(body, dict):
        parts = [str(body[k]) for k in ("output", "stdout", "stderr") if body.get(k)]
        if parts:
            return as_text("\n".join(parts))
    return as_text(value)


def _spans(run: Run) -> list[Span]:
    spans = []
    for index, item in enumerate(tool_calls.timeline(run.path, run.harness or "native"), 1):
        if item["kind"] == "text":
            spans.append(Span(index, "text", as_text(item["text"]), at=item["at"]))
        else:
            spans.append(
                Span(
                    index,
                    "call",
                    _call_text(item["input"]),
                    tool=item["tool"],
                    tool_kind=item["tool_kind"],
                    status=item["status"],
                    exit_code=item["exit_code"],
                    output=_call_output(item["output"]),
                    at=item["started_at"] or item["ended_at"],
                    duration_ms=item["duration_ms"],
                )
            )
    return spans


_EXIT = re.compile(r"(?i)exit(?:ed with)? code:? (-?\d+)")


def _harbor_spans(trial: Path) -> list[Span]:
    path = trial / "agent" / "trajectory.json"
    if not path.is_file():
        raise tool_calls.CaptureUnavailable("the trial has no agent/trajectory.json")
    spans: list[Span] = []
    for step in json.loads(path.read_text(encoding="utf-8")).get("steps") or []:
        if step.get("source") != "agent":
            continue
        message = as_text(step.get("message"))
        if message.strip():
            spans.append(Span(len(spans) + 1, "text", message, at=step.get("timestamp")))
        results = (step.get("observation") or {}).get("results") or []
        by_call = {r.get("source_call_id"): r for r in results if isinstance(r, dict)}
        for call in step.get("tool_calls") or []:
            result = by_call.get(call.get("tool_call_id")) or {}
            output = _call_output(result.get("content"))
            match = _EXIT.search(output[:400])
            code = int(match.group(1)) if match else None
            failed = bool((result.get("extra") or {}).get("is_error")) or code not in (None, 0)
            name = str(call.get("function_name") or "tool")
            spans.append(
                Span(
                    len(spans) + 1,
                    "call",
                    _call_text(call.get("arguments")),
                    tool=name,
                    tool_kind=tool_calls.tool_kind(name),
                    status="error" if failed else "ok" if result else "unknown",
                    exit_code=code,
                    output=output,
                    at=step.get("timestamp"),
                )
            )
    return spans


# --- finding runs -------------------------------------------------------------------


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return body if isinstance(body, dict) else None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _find_task_dir(summary: dict[str, Any], task_id: str, tasks_base: Path) -> Path | None:
    recorded = _dict(_dict(summary.get("source")).get("suite")).get("suite_dir")
    roots = [Path(str(recorded))] if recorded else []
    if summary.get("suite"):
        roots.append(tasks_base / str(summary["suite"]))
    roots += sorted(tasks_base.iterdir()) if tasks_base.is_dir() else []
    return next((r / task_id for r in roots if (r / task_id / "metadata.json").is_file()), None)


def _time_limit(summary: dict[str, Any], task_dir: Path | None) -> float | None:
    override = _number(_dict(summary.get("budget_override")).get("timeout_s"))
    if override is not None:
        return override
    metadata = _read_json(task_dir / "metadata.json") if task_dir else None
    return resolve_agent_timeout_s(metadata, None) if metadata else None


def _network(sandbox: dict[str, Any]) -> str:
    """``off`` only when a container enforced it; a local sandbox does not cut the shell off."""
    if sandbox.get("network"):
        return "on"
    return "off" if sandbox.get("mode") == "docker" and sandbox.get("network") is False else ""


def _from_summary(path: Path, body: dict[str, Any], tasks_base: Path) -> Run:
    scores = _dict(body.get("scores"))
    cli = _dict(body.get("cli_agent"))
    manifest = _dict(body.get("manifest"))
    sandbox = _dict(manifest.get("sandbox"))
    verifier = _dict(body.get("verifier"))
    task_id = str(body.get("task_id") or "")
    task_dir = _find_task_dir(body, task_id, tasks_base)
    score = _number(scores.get("functional"))
    failing = [
        name
        for group in ("fail_to_pass", "pass_to_pass")
        for name, ok in _dict(verifier.get(group)).items()
        if ok is False
    ]
    stop = str(cli.get("subtype") or cli.get("exit_reason") or "")
    error = str(scores.get("error") or body.get("error") or "")
    limit = _time_limit(body, task_dir)
    duration = _number(body.get("duration_s"))
    over: float | None = None
    if limit is not None and duration is not None and duration > 1.05 * limit:
        # The task's budget was changed since this run, so its own limit is unknown.
        limit, over = None, limit
    timed_out = bool(cli.get("timed_out")) or "timeout" in f"{stop} {error}".lower()
    return Run(
        run_id=str(body.get("run_id") or path.name),
        task_id=task_id,
        model=str(body.get("model") or "unknown"),
        path=path,
        source="vulcanbench",
        effort=str(_dict(body.get("effort")).get("requested") or ""),
        harness=str(cli.get("harness") or "native"),
        harness_version=str(cli.get("harness_version") or ""),
        suite=str(body.get("suite") or ""),
        solved=None if score is None else score >= 1.0,
        score=score,
        duration_s=duration,
        time_limit_s=limit,
        outran_limit_s=over,
        timed_out=timed_out or error == "run budget exceeded before verification",
        stop_reason=stop or ("finished" if body.get("finished") else "did not finish"),
        cost_usd=_number(body.get("cost_usd")),
        tokens=int(body["total_tokens"]) if _number(body.get("total_tokens")) else None,
        started_at=str(body.get("started_at") or ""),
        error=error,
        failing_tests=failing,
        network=_network(sandbox),
        sandbox=str(sandbox.get("mode") or ""),
        task_hash=str(body.get("task_hash") or ""),
        task_dir=task_dir,
        raw=body,
    )


def _seconds(block: dict[str, Any]) -> float | None:
    try:
        started = datetime.fromisoformat(str(block["started_at"]))
        return (datetime.fromisoformat(str(block["finished_at"])) - started).total_seconds()
    except (KeyError, ValueError, TypeError):
        return None


def harbor_task(task_dir: Path | None) -> dict[str, Any]:
    """A Harbor task's ``task.toml``, or an empty dict."""
    if task_dir is None or not (task_dir / "task.toml").is_file():
        return {}
    try:
        return tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def harbor_network(spec: dict[str, Any]) -> str:
    """The network an agent gets, by Harbor's own rules: open unless the task says otherwise."""
    environment = _dict(spec.get("environment"))
    mode = _dict(spec.get("agent")).get("network_mode") or environment.get("network_mode")
    if mode is None and environment.get("allow_internet") is False:
        mode = "no-network"
    return str(mode or "public")


def _from_trial(path: Path, body: dict[str, Any], tasks_base: Path) -> Run:
    config = _dict(body.get("config"))
    agent = _dict(config.get("agent"))
    info = _dict(body.get("agent_info"))
    result = _dict(body.get("agent_result"))
    failure = _dict(body.get("exception_info"))
    task_id = str(body.get("task_name") or path.name.split("__")[0]).rsplit("/", 1)[-1]
    recorded = Path(str(_dict(config.get("task")).get("path") or "/nonexistent"))
    task_dir: Path | None = recorded if (recorded / "task.toml").is_file() else None
    if task_dir is None and tasks_base.is_dir():
        task_dir = next((p.parent for p in tasks_base.glob(f"*/{task_id}/task.toml")), None)
    rewards = _dict(_dict(body.get("verifier_result")).get("rewards"))
    reward = _number(rewards.get("reward"))
    spec = harbor_task(task_dir)
    limit = _number(agent.get("override_timeout_sec"))
    if limit is None:
        limit = _number(_dict(spec.get("agent")).get("timeout_sec"))
        scale = _number(config.get("agent_timeout_multiplier")) or _number(
            config.get("timeout_multiplier")
        )
        limit = limit * scale if limit is not None and scale is not None else limit
    kwargs = _dict(agent.get("kwargs"))
    kind = str(failure.get("exception_type") or "")
    tokens = [_number(result.get(k)) for k in ("n_input_tokens", "n_output_tokens")]
    return Run(
        run_id=str(body.get("trial_name") or path.name),
        task_id=task_id,
        model=str(
            _dict(info.get("model_info")).get("name")
            or agent.get("model_name")
            or info.get("name")
            or "unknown"
        ),
        path=path,
        source="harbor",
        effort=str(kwargs.get("reasoning_effort") or kwargs.get("effort") or ""),
        harness=str(info.get("name") or agent.get("name") or ""),
        harness_version=str(info.get("version") or ""),
        suite=str(_dict(spec.get("metadata")).get("vulcanbench_suite") or ""),
        solved=None if reward is None else reward >= 1.0,
        score=reward,
        duration_s=_seconds(_dict(body.get("agent_execution"))),
        time_limit_s=limit,
        timed_out="AgentTimeout" in kind,
        stop_reason=kind or "finished",
        cost_usd=_number(result.get("cost_usd")),
        tokens=int(sum(t for t in tokens if t)) or None,
        started_at=str(body.get("started_at") or ""),
        error=""
        if kind.startswith("AgentTimeout")
        else str(failure.get("exception_message") or "")[:300],
        failing_tests=[k for k, v in rewards.items() if v == 0 and k not in ("reward", "dense")],
        network=harbor_network(spec) if spec else "",
        sandbox="harbor",
        task_hash=str(body.get("task_checksum") or ""),
        task_dir=task_dir,
        raw=body,
    )


def _walk(root: Path) -> Iterator[tuple[Path, str, dict[str, Any]]]:
    for current, dirs, files in os.walk(root):
        here = Path(current)
        if "summary.json" in files:
            body = _read_json(here / "summary.json")
            if body and "run_id" in body and "scores" in body:
                dirs[:] = []
                yield here, "vulcanbench", body
                continue
        if "result.json" in files:
            body = _read_json(here / "result.json")
            if body and "trial_name" in body:
                dirs[:] = []
                yield here, "harbor", body
                continue
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS and not d.startswith("."))


def load_runs(roots: list[Path], tasks_base: Path = TASKS_BASE) -> list[Run]:
    """Every recorded run under ``roots``, in path order. Spans load on first use."""
    runs = []
    seen: set[Path] = set()
    for root in roots:
        for path, source, body in _walk(root):
            if path.resolve() in seen:
                continue
            seen.add(path.resolve())
            build = _from_trial if source == "harbor" else _from_summary
            runs.append(build(path, body, tasks_base))
    return runs
