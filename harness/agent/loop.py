"""The VulcanBench agent loop.

``run_agent`` is a real tool-calling ReAct loop: it prompts a model with the
task issue and the standardized tool schemas, executes whatever tools the model
requests through the sandbox executor, records every step to the trace, and then
verifies + scores the result. It works with any provider (mock/OpenAI/Anthropic).

``run_synthetic_hello`` is kept as a thin backward-compatible wrapper that drives
the same loop with the deterministic ``mock`` provider.
"""

from __future__ import annotations

import inspect
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.agent.agent_images import ensure_agent_image
from harness.agent.cli_agents import (
    AgentContainerSpec,
    CliAgentAdapter,
    CliAgentOutcome,
    build_cli_prompt,
    get_cli_agent_adapter,
    is_cli_agent_spec,
)
from harness.agent.local_executor import LocalToolExecutor
from harness.agent.protocol import RunCommandArgs, ToolCall, ToolProtocol, get_openai_tool_schemas
from harness.agent.providers import (
    LLMProvider,
    LLMResponse,
    get_provider,
    parse_model_spec,
    route_manifest,
)
from harness.agent.routing import RoutingLedger
from harness.agent.run_audit import audit_run
from harness.agent.tool_calls import write as write_tool_calls
from harness.economics import api_receipt, router_receipt, subscription_receipt
from harness.effort import effort_config
from harness.environment import start_environment
from harness.evaluator.evaluate import evaluate_run
from harness.evaluator.scorer import run_verifier, score_run
from harness.persistence import maybe_post_run_summary
from harness.pricing import cost_usd, has_cached_input_price, is_priced
from harness.provenance import source_provenance
from harness.redaction import redact
from harness.sandbox.docker_executor import (
    DockerToolExecutor,
    ResourceSpec,
    SandboxError,
    _docker_available,
)
from harness.sandbox.images import resolve_sandbox_image
from harness.settings import check_effort_allowed
from harness.task_metadata import (
    measure_repo_path,
    repo_scale,
    resolve_agent_timeout_s,
    resolve_max_steps,
    resolve_verifier_timeout_s,
    system_prompt_for_task,
    task_complexity,
)
from harness.tasks import Task, load_task, prepare_workspace, run_setup, task_hash
from harness.tracer.collector import TraceCollector, generate_replay_html
from harness.verifier import (
    DEFAULT_TIMEOUT,
    Runner,
    RunnerOutcome,
    VerifierInfrastructureError,
    run_declarative_verifier,
)

SYSTEM_PROMPT = (
    "You are an autonomous software engineering agent. Solve the task described "
    "in the issue by using the provided tools to inspect and edit files and run "
    "tests. Make the smallest correct change. When the task is complete and tests "
    "pass, reply with a final message beginning with 'FINISH:' and stop calling "
    "tools."
)

_VALID_TOOLS = {t["function"]["name"] for t in get_openai_tool_schemas()}
_FINISH_MARKER = "FINISH:"

# Cap on the serialized tool observation fed back to the model; larger outputs
# are cut with an explicit marker so the model knows it saw a partial result.
_MAX_OBSERVATION_CHARS = 8_000


@dataclass
class _RunDeadline:
    started_mono: float
    timeout_s: float | None
    exceeded: bool = False

    def elapsed_s(self) -> float:
        return max(0.0, time.monotonic() - self.started_mono)

    def remaining_s(self) -> float | None:
        if self.timeout_s is None:
            return None
        return max(0.0, self.timeout_s - self.elapsed_s())

    def is_expired(self) -> bool:
        remaining = self.remaining_s()
        return remaining is not None and remaining <= 0

    def timeout_for(self, default: int) -> int | None:
        remaining = self.remaining_s()
        if remaining is None:
            return default
        if remaining <= 0:
            return None
        return max(1, min(default, math.ceil(remaining)))

    def ensure_time(self, collector: TraceCollector, stage: str, step: int | None = None) -> bool:
        if not self.is_expired():
            return True
        self.record_exceeded(collector, stage, step)
        return False

    def record_exceeded(
        self, collector: TraceCollector, stage: str, step: int | None = None
    ) -> None:
        if self.exceeded:
            return
        self.exceeded = True
        payload: dict[str, Any] = {
            "timeout_s": self.timeout_s,
            "elapsed_s": round(self.elapsed_s(), 3),
            "stage": stage,
        }
        if step is not None:
            payload["step"] = step
        collector.record("budget_exceeded", payload)


def run_agent(  # noqa: PLR0915
    task_id: str,
    model: str,
    output_dir: Path = Path("./runs"),
    max_steps: int | None = None,
    provider: LLMProvider | None = None,
    tasks_root: Path = Path("tasks/v1"),
    judges: bool = True,
    judge_model: str | None = None,
    sandbox: str = "local",
    image: str | None = None,
    network: bool = False,
    suite: str | None = None,
    suite_id: str | None = None,
    timeout_s: float | None = None,
    effort: str | None = None,
    experiment_id: str | None = None,
    max_run_cost: float | None = None,
    override_budgets: bool = False,
    resources: ResourceSpec | None = None,
    agent_container: bool = False,
    suite_source: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run one evaluation: agent solves ``task_id`` with ``model``.

    ``sandbox`` selects where the agent's tools run: ``local`` (host), ``docker``
    (isolated container), or ``auto`` (docker if available, else local). When
    ``judges`` is set, the ``human_like`` metric is computed by an LLM judge
    ensemble using ``judge_model`` (defaulting to ``model``). ``suite``/
    ``suite_id`` tag the run so the leaderboard can group it. ``max_run_cost``
    is a per-run USD ceiling on agent spend: the model loop stops once this run's
    own cost crosses it, and the summary records ``cost_capped``. ``suite_source``
    is the suite's provenance block (:meth:`harness.suite.Suite.provenance`:
    where it was loaded from and the lock digest it was frozen to), recorded as
    ``source.suite`` when given. Returns a summary dict (also persisted to
    ``<run_dir>/summary.json``).
    """
    check_effort_allowed(effort)  # vulcanbench.toml: levels that never run, checked before anything
    task = load_task(task_id, tasks_root)
    cli_adapter, provider, effort_meta = _resolve_run_engine(
        model, provider, effort, sandbox, agent_container
    )
    if agent_container and cli_adapter is None:
        raise SandboxError(
            "--agent-container applies to subscription CLI harnesses "
            "(codex:, claude-code:); API-loop runs are already containerized "
            "by --sandbox docker"
        )
    effective_max_steps = resolve_max_steps(task.metadata, max_steps, override=override_budgets)
    effective_timeout = resolve_agent_timeout_s(task.metadata, timeout_s, override=override_budgets)

    run_id = f"{task_id}-{uuid.uuid4().hex[:8]}"
    run_dir = output_dir / run_id
    collector = TraceCollector(run_dir, run_id, task_id, model)
    collector.record("task_start", {"task_id": task_id, "metadata": task.metadata})

    agent_tmp_root, workspace = _resolve_workspace(cli_adapter, run_id, run_dir)
    prepare_workspace(task, workspace)
    _git_init(workspace)
    # The containerized agent runs on the task's own sandbox image plus an
    # agent layer, built (or found in the cache) before the clock starts and
    # before any environment comes up, so a failed build leaves nothing
    # running. The layer pins the host CLI's release (read by the preflight).
    agent_container_spec: AgentContainerSpec | None = None
    if agent_container and cli_adapter is not None:
        agent_image = ensure_agent_image(
            cli_adapter.harness_id,
            cli_adapter.preflight().version,
            resolve_sandbox_image(task, image),
        )
        collector.record("agent_image", agent_image.provenance())
        agent_container_spec = AgentContainerSpec(image=agent_image.image, resources=resources)

    executor = _make_executor(sandbox, workspace, image, network, task, collector, resources)

    # Run setup commands BEFORE the agent's wall-clock budget starts.
    # This is used by Rust tasks (cargo build --tests warm-up) and any task
    # that declares a metadata "setup" key.
    _run_task_setup(task, workspace, executor, collector)

    # Multi-service environments (metadata "environment") also come up before
    # the clock starts; teardown is in the finally below.
    environment = start_environment(task, run_id, workspace, sandbox=sandbox)
    if environment is not None:
        collector.record(
            "environment_up", {"project": environment.project, "services": environment.ports}
        )

    started_at = datetime.now(UTC)
    started_mono = time.monotonic()
    deadline = _RunDeadline(started_mono=started_mono, timeout_s=effective_timeout)

    tools = get_openai_tool_schemas()
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt_for_task(task.metadata, SYSTEM_PROMPT)},
        {"role": "user", "content": f"# Issue\n\n{task.issue}"},
    ]

    routing = RoutingLedger()
    try:
        prompt_tokens, completion_tokens, finished, cost_capped, actual_steps, cli_outcome = (
            _execute_agent(
                cli_adapter=cli_adapter,
                model=model,
                provider=provider,
                task=task,
                tools=tools,
                messages=messages,
                effective_max_steps=effective_max_steps,
                collector=collector,
                executor=executor,
                run_id=run_id,
                run_dir=run_dir,
                workspace=workspace,
                deadline=deadline,
                effort_meta=effort_meta,
                network=network,
                max_run_cost=max_run_cost,
                routing=routing,
                agent_container_spec=agent_container_spec,
            )
        )
        patch = _git_diff(workspace)
        changed_files = _git_changed_files(workspace)
        # Redact the published patch artifact (defense-in-depth; trace is
        # sanitized too) but NEVER length-cap it: sanitize()'s field cap
        # truncated a >20k-char patch into a corrupt diff, which silently
        # broke regrade for that run (found live on a Fable 5.1 settlecore
        # rewrite). The patch is an integrity artifact, not a display field.
        (run_dir / "final.patch").write_text(redact(patch), encoding="utf-8")
        collector.record("diff", {"patch": patch})

        functional, verifier_payload = _verify_with_budget(
            task, workspace, collector, executor, deadline
        )
        manifest = _collect_manifest_with_budget(
            model, judge_model, network, executor, collector, deadline, task, workspace
        )
    finally:
        # Quality/security/judges run host-side over the mounted workspace and
        # don't need the container or the service stack, so tear both down now.
        if environment is not None:
            environment.down()
        close = getattr(executor, "close", None)
        if callable(close):
            close()

    total_tokens = prompt_tokens + completion_tokens
    judge_provider = _build_judge_provider(judges, judge_model, model, provider, collector)
    grader_provider = _build_grader_provider(task, judge_model, model, provider, collector)
    scores = _evaluate_with_budget(
        functional=functional,
        total_tokens=total_tokens,
        steps=actual_steps,
        workspace=workspace,
        patch=patch,
        changed_files=changed_files,
        issue=task.issue,
        verifier_payload=verifier_payload,
        judges=judges,
        judge_provider=judge_provider,
        grader_provider=grader_provider,
        task=task,
        collector=collector,
        deadline=deadline,
    )
    collector.record("metric_computed", scores)

    cached_input_tokens = cli_outcome.cached_input_tokens if cli_outcome else 0
    cost = _compute_cost(
        model,
        prompt_tokens,
        completion_tokens,
        judge_model,
        scores,
        cached_input_tokens=cached_input_tokens,
    )
    grading_uses_subscription = bool(cli_outcome and is_cli_agent_spec(judge_model or model))
    routing_summary = (
        {
            "served_models": dict(cli_outcome.served_models or {}),
            "served_model_switches": cli_outcome.served_model_switches,
            "router_reported_cost_usd": None,
            "router_cost_steps": 0,
        }
        if cli_outcome
        else routing.as_summary()
    )
    if cli_outcome is None and routing.router_reported_cost_usd is not None:
        # The gateway's own bill is the cash paid; the table estimate (if any)
        # stays alongside as the list-price counterfactual.
        cost = _apply_router_cost(cost, routing.router_reported_cost_usd)
    economics = (
        subscription_receipt(
            api_equivalent_cost_usd=cost["total"],
            grading_cash_usd=None if grading_uses_subscription else cost["judges"],
            grading_api_equivalent_usd=cost["judges"],
            plan_name=cli_outcome.plan_name,
            cli_reported_cost_usd=cli_outcome.cli_reported_cost_usd,
            quota=cli_outcome.quota,
            api_equivalent_quality=(
                # A harness that streams no usage (Cursor) has no token basis at
                # all: let the receipt record "unavailable" instead of implying
                # an estimate exists.
                None
                if cost["total"] is None
                else "estimated-from-reported-tokens-with-cache-pricing"
                if cached_input_tokens and has_cached_input_price(model)
                else "estimated-from-reported-tokens-no-cache-discount"
                if cached_input_tokens
                else "estimated-from-reported-tokens"
            ),
        )
        if cli_outcome and cli_outcome.billing != "api"
        else router_receipt(
            reported_cost_usd=cost["agent"],
            judges_cost_usd=cost["judges"],
            api_equivalent_cost_usd=cost.get("agent_list_price_estimate"),
        )
        if cost.get("cost_basis") == "router-reported"
        else api_receipt(cost["total"], cost["judges"])
    )
    duration_s = round(time.monotonic() - started_mono, 3)
    summary = collector.finalize(
        scores,
        {
            "steps": actual_steps,
            "total_tokens": total_tokens,
            "tokens": {
                "prompt": prompt_tokens,
                "completion": completion_tokens,
                "total": total_tokens,
                **(
                    {
                        "cached_input": cli_outcome.cached_input_tokens,
                        "reasoning_output": cli_outcome.reasoning_output_tokens,
                    }
                    if cli_outcome
                    else {}
                ),
            },
            "cost_usd": cost["total"],
            "cost_detail": cost,
            "economics": economics.as_summary(),
            **routing_summary,
            "duration_s": duration_s,
            "started_at": started_at.isoformat(),
            "finished": finished,
            "cost_capped": cost_capped,
            "manifest": manifest,
            "task_hash": task_hash(task),
            "source": {
                **source_provenance().as_summary(),
                **({"suite": suite_source} if suite_source is not None else {}),
            },
            "suite": suite,
            "suite_id": suite_id,
            **({"effort": effort_meta.as_summary()} if effort_meta else {}),
            **(
                {
                    "budget_override": {
                        "timeout_s": effective_timeout,
                        "max_steps": effective_max_steps,
                    }
                }
                if override_budgets
                else {}
            ),
            **({"experiment_id": experiment_id} if experiment_id else {}),
            **({"cli_agent": cli_outcome.summary()} if cli_outcome else {}),
            # External harnesses may browse; the audit matches their web
            # activity against the task's upstream provenance so a run that
            # fetched its own solution is flagged, never silently counted.
            **(
                {
                    # The audit boundary is the containment perimeter
                    # VulcanBench created (the empty tmp root holding
                    # workspace/), not the inner dir: agents that discover
                    # their project root list the parent, and flagging our
                    # own perimeter as out_of_workspace buries real signals.
                    # The task's own suite directory is an extra root to
                    # watch: a suite outside the checkout has no ``tasks/``
                    # in its path, and its gold patch is just as much the
                    # answer key.
                    "integrity_audit": audit_run(
                        run_dir / "cli-agent-stream.jsonl",
                        task.metadata,
                        agent_tmp_root or workspace,
                        extra_roots=(task.root.parent,),
                    )
                }
                if cli_outcome
                else {}
            ),
            # Every run's tool calls in one schema, whatever its harness recorded.
            "tool_calls": write_tool_calls(
                run_dir, cli_outcome.harness if cli_outcome else "native"
            ),
            "verifier": verifier_payload,
            "replay_command": f"vulcanbench replay {run_id}",
        },
    )
    generate_replay_html(collector.trace_path, run_dir / "replay.html")
    maybe_post_run_summary(summary)
    _reclaim_agent_workspace(agent_tmp_root, workspace, run_dir)
    return {"run_id": run_id, "summary": summary, "replay": str(run_dir / "replay.html")}


def run_synthetic_hello(
    task_dir: Path,
    output_dir: Path = Path("./runs"),
    max_steps: int = 20,
) -> dict[str, Any]:
    """Backward-compatible wrapper: run the hello-world demo via the mock provider."""
    tasks_root = task_dir.parent
    return run_agent(
        task_id=task_dir.name,
        model="mock:synthetic",
        output_dir=output_dir,
        max_steps=max_steps,
        tasks_root=tasks_root,
    )


def _resolve_run_engine(
    model: str,
    provider: LLMProvider | None,
    effort: str | None,
    sandbox: str,
    agent_container: bool = False,
) -> tuple[CliAgentAdapter | None, LLMProvider | None, Any]:
    """Decide whether ``model`` runs as a vendor agent CLI or via a provider.

    External harnesses execute their own tools and bill a subscription. Claude
    Code currently uses the host workspace; Codex adds its own workspace-write
    sandbox. Setup and verification must run against that same workspace.
    """
    if provider is None and is_cli_agent_spec(model):
        adapter = get_cli_agent_adapter(model)
        # Claude Code executes tools on the host workspace and must acknowledge
        # that with --sandbox local. Codex (workspace-write) and Cursor
        # (cursor-sandbox=enabled) bring their own agent sandboxes and are
        # exempt: with --sandbox docker their agent runs on the host workspace
        # while VulcanBench's setup and hidden-test verifier run in Docker over
        # the same directory. Forcing Cursor to local also forced the VERIFIER
        # to the host, where toolchains don't match the sandbox image, every
        # Python task failed verification with "pytest is unavailable".
        # With --agent-container the CLI executes inside a container, so the
        # host-execution acknowledgment no longer applies and --sandbox docker
        # is the natural pairing (verifier in its own network-off container).
        if adapter.harness_id == "claude-code" and sandbox != "local" and not agent_container:
            raise SandboxError(
                f"model spec {model!r} runs a vendor agent CLI on the host with "
                "its own tool execution; pass --sandbox local to acknowledge "
                "host execution, or --agent-container to run it in a container"
            )
        return adapter, None, effort_config(adapter.harness_id, effort)
    provider = provider or get_provider(model)
    return None, provider, effort_config(provider.name, effort, provider.model)


def _execute_agent(
    *,
    cli_adapter: CliAgentAdapter | None,
    model: str,
    provider: LLMProvider | None,
    task: Task,
    tools: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    effective_max_steps: int,
    collector: TraceCollector,
    executor: ToolProtocol,
    run_id: str,
    run_dir: Path,
    workspace: Path,
    deadline: _RunDeadline,
    effort_meta: Any,
    network: bool,
    max_run_cost: float | None,
    agent_container_spec: AgentContainerSpec | None = None,
    routing: RoutingLedger | None = None,
) -> tuple[int, int, bool, bool, int, CliAgentOutcome | None]:
    """Run the agent phase: the vendor CLI in the workspace, or the model loop."""
    if cli_adapter is not None:
        _, cli_model = parse_model_spec(model)
        outcome = cli_adapter.run_task(
            workspace=workspace,
            prompt=build_cli_prompt(task.issue),
            model=cli_model,
            priced_spec=model,
            max_turns=effective_max_steps,
            collector=collector,
            stream_log_path=run_dir / "cli-agent-stream.jsonl",
            timeout_s=deadline.remaining_s(),
            network=network,
            max_run_cost=max_run_cost,
            effort=effort_meta.provider_value if effort_meta and effort_meta.supported else None,
            agent_container=agent_container_spec,
        )  # spec is built per harness by the caller (image + resource band)
        if outcome.timed_out:
            deadline.record_exceeded(collector, "cli_agent")
        return (
            outcome.prompt_tokens,
            outcome.completion_tokens,
            outcome.finished,
            outcome.cost_capped,
            outcome.num_turns if outcome.num_turns is not None else 0,
            outcome,
        )
    assert provider is not None  # resolved by _resolve_run_engine for non-CLI specs
    prompt_tokens, completion_tokens, finished, cost_capped, actual_steps = _run_model_loop(
        provider,
        tools,
        messages,
        effective_max_steps,
        collector,
        executor,
        run_id,
        deadline,
        effort_meta.as_summary() if effort_meta else None,
        model=model,
        max_run_cost=max_run_cost,
        routing=routing,
    )
    return prompt_tokens, completion_tokens, finished, cost_capped, actual_steps, None


def _apply_router_cost(cost: dict[str, Any], reported_usd: float) -> dict[str, Any]:
    """Replace the table estimate of agent spend with the gateway's own bill.

    The table figure is kept as ``agent_list_price_estimate`` (``None`` when
    the router is unpriced) so the run still carries a list-price
    counterfactual next to the cash it cost.
    """
    judges = cost["judges"]
    return {
        **cost,
        "agent": reported_usd,
        "agent_list_price_estimate": cost["agent"],
        "total": round(reported_usd + judges, 6) if judges is not None else None,
        "cost_basis": "router-reported",
    }


def _compute_cost(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    judge_model: str | None,
    scores: dict[str, Any],
    *,
    cached_input_tokens: int = 0,
) -> dict[str, Any]:
    """Agent + judge cost in USD. ``total`` is ``None`` when the model is unpriced."""
    cached_input_tokens = min(max(0, cached_input_tokens), max(0, prompt_tokens))
    agent = cost_usd(
        model,
        prompt_tokens,
        completion_tokens,
        cached_input_tokens=cached_input_tokens,
    )
    human = scores.get("metric_details", {}).get("human_like", {})
    jp = int(human.get("judge_prompt_tokens", 0))
    jc = int(human.get("judge_completion_tokens", 0))
    judges = cost_usd(judge_model or model, jp, jc) if (jp or jc) else 0.0
    total = round(agent + judges, 6) if (agent is not None and judges is not None) else None
    return {
        "agent": agent,
        "judges": judges,
        "total": total,
        "model_priced": is_priced(model),
        "agent_input_tokens": prompt_tokens,
        "agent_cached_input_tokens": cached_input_tokens,
        "agent_uncached_input_tokens": max(0, prompt_tokens - cached_input_tokens),
        "cache_pricing_applied": bool(cached_input_tokens and has_cached_input_price(model)),
    }


def _verify_with_budget(
    task: Task,
    workspace: Path,
    collector: TraceCollector,
    executor: ToolProtocol,
    deadline: _RunDeadline,
) -> tuple[float, dict[str, Any]]:
    # Verify through the executor so tests run wherever the agent did: inside
    # the Docker container under --sandbox docker, on the host under local.
    if not deadline.ensure_time(collector, "verify"):
        return 0.0, _budget_exceeded_verifier_payload()
    verifier_budget = resolve_verifier_timeout_s(task.metadata, DEFAULT_TIMEOUT)
    functional, verifier_payload = _verify(
        task,
        workspace,
        collector,
        executor,
        timeout=deadline.timeout_for(verifier_budget) or 1,
    )
    if deadline.is_expired():
        deadline.record_exceeded(collector, "verify")
    return functional, verifier_payload


def _collect_manifest_with_budget(
    model: str,
    judge_model: str | None,
    network: bool,
    executor: ToolProtocol,
    collector: TraceCollector,
    deadline: _RunDeadline,
    task: Task,
    workspace: Path,
) -> dict[str, Any]:
    if not deadline.ensure_time(collector, "manifest"):
        return _minimal_manifest(model, judge_model, network, executor) | _task_workspace_stats(
            task, workspace
        )
    manifest = _collect_manifest(
        model, judge_model, network, executor, remaining_s=deadline.remaining_s
    )
    manifest |= _task_workspace_stats(task, workspace)
    if deadline.is_expired():
        deadline.record_exceeded(collector, "manifest")
    return manifest


def _evaluate_with_budget(
    *,
    functional: float,
    total_tokens: int,
    steps: int,
    workspace: Path,
    patch: str,
    changed_files: list[str],
    issue: str,
    verifier_payload: dict[str, Any],
    judges: bool,
    judge_provider: LLMProvider | None,
    grader_provider: LLMProvider | None,
    task: Task,
    collector: TraceCollector,
    deadline: _RunDeadline,
) -> dict[str, Any]:
    if not deadline.ensure_time(collector, "evaluate"):
        return _budget_exceeded_scores(functional, total_tokens, steps)
    gold = task.gold_patch.read_text(encoding="utf-8") if task.gold_patch else ""
    scores = evaluate_run(
        functional=functional,
        total_tokens=total_tokens,
        steps=steps,
        workspace=workspace,
        patch=patch,
        changed_files=changed_files,
        issue=issue,
        verifier_payload=verifier_payload,
        judges_enabled=judges,
        judge_provider=judge_provider,
        collector=collector,
        remaining_s=deadline.remaining_s,
        budget_exceeded=lambda stage: deadline.record_exceeded(collector, stage),
        grader=str(task.metadata.get("grader", "tests")),
        acceptance_criteria=task.metadata.get("acceptance_criteria"),
        rubric=task.metadata.get("rubric"),
        gold_patch=gold,
        grader_provider=grader_provider,
        grader_samples=int(task.metadata.get("grader_samples", 1) or 1),
    )
    if deadline.exceeded:
        scores["budget_exceeded"] = True
    return scores


def _budget_exceeded_verifier_payload() -> dict[str, Any]:
    return {
        "scores": {"functional": 0.0, "error": "run budget exceeded before verification"},
        "budget_exceeded": True,
    }


def _budget_exceeded_scores(functional: float, total_tokens: int, steps: int) -> dict[str, Any]:
    return score_run(
        functional=functional,
        total_tokens=total_tokens,
        steps=steps,
        quality=None,
        security=None,
        human_like=None,
        extra={
            "budget_exceeded": True,
            "metric_details": {
                "quality": {"reason": "run budget exceeded"},
                "security": {"reason": "run budget exceeded"},
                "human_like": {"reason": "run budget exceeded"},
            },
        },
    )


def _run_cost_so_far(
    routing: RoutingLedger,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    max_run_cost: float,
    collector: TraceCollector,
    step: int,
) -> float | None:
    """Agent spend to date for the cost cap.

    A gateway that bills every step is the authority on its own spend; the
    price table only stands in when no bill came back. With neither, the cap
    cannot bite: that is recorded once (``cost_cap_unenforceable``) rather
    than running uncapped in silence.
    """
    reported = routing.router_reported_cost_usd
    run_cost = (
        reported if reported is not None else cost_usd(model, prompt_tokens, completion_tokens)
    )
    if run_cost is None and step == 1:
        collector.record(
            "cost_cap_unenforceable",
            {"max_run_cost": max_run_cost, "model": model, "step": step},
        )
    return run_cost


def _record_llm_response(collector: TraceCollector, resp: LLMResponse) -> None:
    """One ``llm_response`` trace event; usage carries the gateway's routing facts."""
    collector.record(
        "llm_response",
        {
            "content": resp.content,
            "tool_calls": [tc.to_dict() for tc in resp.tool_calls],
            "usage": {
                **resp.usage.to_dict(),
                "served_model": resp.served_model,
                "response_id": resp.response_id,
                "reported_cost_usd": resp.reported_cost_usd,
            },
        },
    )


def _run_model_loop(  # noqa: PLR0912, linear ReAct loop with budget + cost guards
    provider: LLMProvider,
    tools: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    max_steps: int,
    collector: TraceCollector,
    executor: ToolProtocol,
    run_id: str,
    deadline: _RunDeadline,
    effort: dict[str, Any] | None = None,
    model: str | None = None,
    max_run_cost: float | None = None,
    routing: RoutingLedger | None = None,
) -> tuple[int, int, bool, bool, int]:
    prompt_tokens = 0
    completion_tokens = 0
    finished = False
    cost_capped = False
    actual_steps = 0
    routing = routing if routing is not None else RoutingLedger()

    for step in range(1, max_steps + 1):
        if not deadline.ensure_time(collector, "llm_request", step):
            break
        actual_steps = step
        request_data: dict[str, Any] = {"step": step, "messages": len(messages)}
        if effort is not None:
            request_data["effort"] = effort
        collector.record("llm_request", request_data)
        try:
            resp = _complete_provider(provider, messages, tools, deadline.remaining_s(), effort)
        except Exception:
            if deadline.is_expired():
                deadline.record_exceeded(collector, "llm_request", step)
                break
            raise
        prompt_tokens += resp.usage.prompt_tokens
        completion_tokens += resp.usage.completion_tokens
        routing.record(resp.served_model, resp.reported_cost_usd)
        _record_llm_response(collector, resp)
        if not deadline.ensure_time(collector, "llm_response", step):
            break

        # Per-run cost ceiling: once this run's own agent spend crosses the cap,
        # stop before paying for another (expensive) model call. The partial work
        # is still verified and scored honestly, "hit the cap" is a real outcome,
        # not an error. Only enforceable when the model is priced.
        if max_run_cost is not None and model is not None:
            run_cost = _run_cost_so_far(
                routing, model, prompt_tokens, completion_tokens, max_run_cost, collector, step
            )
            if run_cost is not None and run_cost >= max_run_cost:
                collector.record(
                    "cost_cap_exceeded",
                    {"cost_usd": run_cost, "max_run_cost": max_run_cost, "step": step},
                )
                cost_capped = True
                messages.append(_assistant_message(resp))
                break

        messages.append(_assistant_message(resp))

        if not resp.wants_tools:
            finished = bool(resp.content and _FINISH_MARKER in resp.content)
            break

        for tc in resp.tool_calls:
            if not deadline.ensure_time(collector, f"tool:{tc.name}", step):
                break
            # tool_call is recorded before the tool runs so its timestamp is the
            # start; the observation carries the id and duration (tool-calls.jsonl).
            collector.record("tool_call", {"tool": tc.name, "args": tc.arguments, "id": tc.id})
            tool_started = time.monotonic()
            observation = _execute_tool(executor, tc, run_id, step, deadline.remaining_s())
            collector.record(
                "tool_observation",
                {
                    "tool": tc.name,
                    "id": tc.id,
                    "result": observation.get("result"),
                    "error": observation.get("error"),
                    "duration_ms": round((time.monotonic() - tool_started) * 1000),
                },
            )
            content = json.dumps(observation, default=str)
            if len(content) > _MAX_OBSERVATION_CHARS:
                omitted = len(content) - _MAX_OBSERVATION_CHARS
                content = (
                    f"{content[:_MAX_OBSERVATION_CHARS]}"
                    f"...[output truncated: {omitted} chars omitted]"
                )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": content,
                }
            )
            if not deadline.ensure_time(collector, f"tool:{tc.name}", step):
                break

    return prompt_tokens, completion_tokens, finished, cost_capped, actual_steps


_MANIFEST_TOOLS = ("git", "ruff", "bandit", "radon", "go", "node")


def _first_output_line(output: str) -> str | None:
    lines = output.strip().splitlines()
    return lines[0].strip() if lines else None


def _host_command_first_line(args: list[str], timeout: int = 10) -> str | None:
    """Run a trusted local version probe and return its first output line."""
    if shutil.which(args[0]) is None:
        return None
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return _first_output_line(proc.stdout or proc.stderr)


def _executor_command_first_line(executor: ToolProtocol, cmd: str, timeout: int = 10) -> str | None:
    """Run a trusted probe in the execution environment and return one line."""
    try:
        res = executor.run_command(RunCommandArgs(cmd=cmd, timeout=timeout))
    except Exception:
        return None
    if int(res.get("exit_code", 1)) != 0:
        return None
    return _first_output_line(str(res.get("stdout") or res.get("stderr") or ""))


def _tool_version(
    cmd: str, executor: ToolProtocol, sandbox_mode: str, timeout: int = 10
) -> str | None:
    """First line of the tool's version output in the run environment."""
    version_cmd = f"{cmd} version" if cmd == "go" else f"{cmd} --version"
    if sandbox_mode == "docker":
        return _executor_command_first_line(
            executor,
            f"command -v {cmd} >/dev/null 2>&1 && {version_cmd}",
            timeout=timeout,
        )
    # Host subprocess keeps local manifests independent of workspace shell state.
    args = [cmd, "version"] if cmd == "go" else [cmd, "--version"]
    return _host_command_first_line(args, timeout=timeout)


def _runtime_python(executor: ToolProtocol, sandbox_mode: str, timeout: int = 10) -> str:
    if sandbox_mode == "docker":
        return (
            _executor_command_first_line(executor, "python --version", timeout=timeout)
            or _executor_command_first_line(executor, "python3 --version", timeout=timeout)
            or platform.python_version()
        )
    return platform.python_version()


def _runtime_platform(executor: ToolProtocol, sandbox_mode: str, timeout: int = 10) -> str:
    if sandbox_mode == "docker":
        return _executor_command_first_line(executor, "uname -srm", timeout=timeout) or sys.platform
    return sys.platform


def _task_workspace_stats(task: Task, workspace: Path) -> dict[str, Any]:
    stats = measure_repo_path(workspace)
    return {
        "task": {
            "repo_scale": repo_scale(task.metadata),
            "task_complexity": task_complexity(task.metadata),
            "languages": task.metadata.get("languages", []),
            "difficulty": task.metadata.get("difficulty"),
            "file_count": stats["file_count"],
            "loc": stats["loc"],
        }
    }


def _collect_manifest(
    model: str,
    judge_model: str | None,
    network: bool,
    executor: ToolProtocol,
    remaining_s: Callable[[], float | None] | None = None,
) -> dict[str, Any]:
    """Record the environment a run executed in, for audit + reproducibility."""
    sandbox_mode = "docker" if isinstance(executor, DockerToolExecutor) else "local"
    runtime_timeout = _remaining_timeout(10, remaining_s)
    if runtime_timeout is None:
        return _minimal_manifest(model, judge_model, network, executor) | {"budget_exceeded": True}
    tools: dict[str, str | None] = {}
    for tool in _MANIFEST_TOOLS:
        timeout = _remaining_timeout(10, remaining_s)
        tools[tool] = (
            None if timeout is None else _tool_version(tool, executor, sandbox_mode, timeout)
        )
    return {
        "model": model,
        "judge_model": judge_model or model,
        "runtime": {
            "python": _runtime_python(executor, sandbox_mode, runtime_timeout),
            "platform": _runtime_platform(executor, sandbox_mode, runtime_timeout),
            "host_python": platform.python_version(),
            "host_platform": sys.platform,
        },
        "sandbox": {
            "mode": sandbox_mode,
            "image": getattr(executor, "image", None),
            "network": network,
            "resources": _resource_disclosure(executor),
            "oom_kills": getattr(executor, "oom_kill_count", None),
        },
        "tools": tools,
    } | _route_entry(model)


def _resource_disclosure(executor: ToolProtocol) -> dict[str, Any] | None:
    """The container resource band, or None for host execution (uncapped)."""
    resources = getattr(executor, "resources", None)
    return resources.to_dict() if isinstance(resources, ResourceSpec) else None


def _minimal_manifest(
    model: str, judge_model: str | None, network: bool, executor: ToolProtocol
) -> dict[str, Any]:
    sandbox_mode = "docker" if isinstance(executor, DockerToolExecutor) else "local"
    return {
        "model": model,
        "judge_model": judge_model or model,
        "runtime": {
            "python": platform.python_version(),
            "platform": sys.platform,
            "host_python": platform.python_version(),
            "host_platform": sys.platform,
        },
        "sandbox": {
            "mode": sandbox_mode,
            "image": getattr(executor, "image", None),
            "network": network,
            "resources": _resource_disclosure(executor),
            "oom_kills": getattr(executor, "oom_kill_count", None),
        },
        "tools": {tool: None for tool in _MANIFEST_TOOLS},
    } | _route_entry(model)


def _route_entry(model: str) -> dict[str, Any]:
    """``{"route": ...}`` when the run did not use the provider's default API
    endpoint, else empty so default-route manifests keep their existing shape."""
    route = route_manifest(model)
    return {"route": route} if route else {}


def _remaining_timeout(default: int, remaining_s: Callable[[], float | None] | None) -> int | None:
    if remaining_s is None:
        return default
    remaining = remaining_s()
    if remaining is None:
        return default
    if remaining <= 0:
        return None
    return max(1, min(default, math.ceil(remaining)))


def _make_executor(
    sandbox: str,
    workspace: Path,
    image: str | None,
    network: bool,
    task: Task,
    collector: TraceCollector,
    resources: ResourceSpec | None = None,
) -> ToolProtocol:
    """Build the tool executor for the requested sandbox mode.

    ``docker`` errors out if the daemon is unavailable (never silently runs on
    the host). ``auto`` uses Docker when available; falling back to local (host)
    execution requires the explicit ``VULCANBENCH_ALLOW_HOST_EXEC=1`` opt-in,
    and is always recorded with a loud warning.
    """
    resolved_image = resolve_sandbox_image(task, image)
    if sandbox == "local":
        collector.record("sandbox", {"mode": "local"})
        return LocalToolExecutor(workspace)
    if sandbox == "docker":
        collector.record(
            "sandbox",
            {
                "mode": "docker",
                "image": resolved_image,
                "network": network,
                "resources": (resources or ResourceSpec()).to_dict(),
            },
        )
        return DockerToolExecutor(
            workspace, image=resolved_image, network=network, resources=resources
        )
    if sandbox == "auto":
        if _docker_available():
            collector.record(
                "sandbox",
                {
                    "mode": "docker",
                    "image": resolved_image,
                    "network": network,
                    "resources": (resources or ResourceSpec()).to_dict(),
                },
            )
            return DockerToolExecutor(
                workspace, image=resolved_image, network=network, resources=resources
            )
        if os.environ.get("VULCANBENCH_ALLOW_HOST_EXEC") != "1":
            raise SandboxError(
                "sandbox 'auto': Docker daemon unavailable. Refusing to run "
                "model-written commands on the host. Start Docker, pass "
                "--sandbox local, or set VULCANBENCH_ALLOW_HOST_EXEC=1 to allow "
                "the fallback."
            )
        collector.record(
            "sandbox_fallback",
            {"requested": "auto", "using": "local", "reason": "docker daemon unavailable"},
        )
        print(
            "[vulcanbench] WARNING: Docker daemon unavailable; falling back to local (host) execution.",
            file=sys.stderr,
        )
        return LocalToolExecutor(workspace)
    raise ValueError(f"unknown sandbox mode {sandbox!r}; expected local|docker|auto")


def _assistant_message(resp: Any) -> dict[str, Any]:
    msg: dict[str, Any] = {"role": "assistant", "content": resp.content or ""}
    if resp.tool_calls:
        msg["tool_calls"] = [
            {
                "id": tc.id or f"call_{i}",
                "type": "function",
                "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
            }
            for i, tc in enumerate(resp.tool_calls)
        ]
    return msg


def _complete_provider(
    provider: LLMProvider,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    timeout_s: float | None,
    effort: dict[str, Any] | None = None,
) -> Any:
    params = inspect.signature(provider.complete).parameters
    accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    accepts_timeout = "timeout_s" in params or accepts_kwargs
    accepts_effort = "effort" in params or accepts_kwargs
    kwargs: dict[str, Any] = {}
    if accepts_timeout:
        kwargs["timeout_s"] = timeout_s
    if effort is not None and effort.get("supported") and accepts_effort:
        kwargs["effort"] = effort.get("provider_value")
    if kwargs:
        return provider.complete(messages, tools, **kwargs)
    return provider.complete(messages, tools)


def _execute_tool(
    executor: ToolProtocol, tc: Any, run_id: str, step: int, timeout_s: float | None = None
) -> dict[str, Any]:
    if tc.name not in _VALID_TOOLS:
        observation = {"result": None, "error": f"unknown tool {tc.name!r}"}
    elif _tool_budget_exhausted(timeout_s):
        observation = {"result": None, "error": "run budget exceeded"}
    elif tc.name == "run_command":
        observation = _execute_run_command_tool(
            executor, tc, run_id, step, timeout=_tool_timeout(timeout_s)
        )
    elif tc.name == "search_code":
        observation = _execute_search_code_tool(
            executor, tc, run_id, step, _tool_timeout(timeout_s)
        )
    elif tc.name == "run_tests":
        observation = _run_command_tool(
            executor,
            RunCommandArgs(
                cmd="python -m pytest -q --tb=no -o addopts= || true", timeout=_tool_timeout(timeout_s)
            ),
        )
    elif tc.name == "run_lint":
        observation = _run_command_tool(
            executor, RunCommandArgs(cmd="ruff check . || true", timeout=_tool_timeout(timeout_s))
        )
    elif tc.name == "security_scan":
        observation = _security_scan_tool(executor, timeout_s)
    else:
        call = ToolCall(tool=tc.name, args=tc.arguments, step=step, run_id=run_id)
        obs = executor.execute(call)
        observation = {"result": obs.result, "error": obs.error}
    return observation


def _execute_run_command_tool(
    executor: ToolProtocol, tc: Any, run_id: str, step: int, timeout: int | None
) -> dict[str, Any]:
    args = dict(tc.arguments)
    if timeout is not None:
        requested = args.get("timeout")
        try:
            requested_timeout = timeout if requested is None else int(requested)
        except (TypeError, ValueError):
            requested_timeout = timeout
        args["timeout"] = min(requested_timeout, timeout)
    call = ToolCall(tool=tc.name, args=args, step=step, run_id=run_id)
    obs = executor.execute(call)
    return {"result": obs.result, "error": obs.error}


def _execute_search_code_tool(
    executor: ToolProtocol, tc: Any, run_id: str, step: int, timeout: int | None
) -> dict[str, Any]:
    args = dict(tc.arguments)
    if timeout is not None:
        requested = args.get("timeout")
        try:
            requested_timeout = timeout if requested is None else int(requested)
        except (TypeError, ValueError):
            requested_timeout = timeout
        args["timeout"] = min(requested_timeout, timeout)
    call = ToolCall(tool=tc.name, args=args, step=step, run_id=run_id)
    obs = executor.execute(call)
    return {"result": obs.result, "error": obs.error}


def _security_scan_tool(executor: ToolProtocol, timeout_s: float | None) -> dict[str, Any]:
    try:
        return {"result": executor.security_scan(timeout_s=timeout_s), "error": None}
    except Exception as e:
        return {"result": None, "error": str(e)}


def _tool_timeout(timeout_s: float | None) -> int | None:
    if timeout_s is None:
        return None
    return max(1, min(120, math.ceil(timeout_s)))


def _tool_budget_exhausted(timeout_s: float | None) -> bool:
    return timeout_s is not None and timeout_s <= 0


def _run_command_tool(executor: ToolProtocol, args: RunCommandArgs) -> dict[str, Any]:
    try:
        return {"result": executor.run_command(args), "error": None}
    except Exception as e:
        return {"result": None, "error": str(e)}


def _run_task_setup(
    task: Task,
    workspace: Path,
    executor: ToolProtocol,
    collector: TraceCollector,
) -> None:
    """Run the task's optional setup commands before the agent loop starts.

    Uses the executor's runner so setup runs in-sandbox under ``--sandbox
    docker``. A non-zero setup exit raises ``RuntimeError`` so the calling
    suite/loop can handle it as a run error without crashing the process.
    """
    if not task.setup_commands:
        return
    runner = _executor_runner(executor)
    run_setup(task, workspace, runner=runner, collector=collector)


def _executor_runner(executor: ToolProtocol) -> Runner:
    """A verifier runner that executes test commands through the tool executor.

    For the local executor this runs on the host; for the Docker executor it
    ``exec``s inside the container, so verification happens in the sandbox.
    """

    def run(cmd: str, _workspace: Path, timeout: int) -> int:
        return _executor_runner_outcome(executor, cmd, timeout).exit_code

    return run


def _capturing_executor_runner(executor: ToolProtocol) -> Runner:
    """Verifier runner variant that preserves output for infra classification."""

    def run(cmd: str, _workspace: Path, timeout: int) -> RunnerOutcome:
        return _executor_runner_outcome(executor, cmd, timeout)

    return run


def _executor_runner_outcome(executor: ToolProtocol, cmd: str, timeout: int) -> RunnerOutcome:
    """Execute one verifier command and retain its exit code and output."""
    try:
        res = executor.run_command(RunCommandArgs(cmd=cmd, timeout=timeout))
    except Exception as exc:
        return RunnerOutcome(124, stderr=str(exc))
    exit_code = int(res.get("exit_code", 1))
    if res.get("oom_killed") and isinstance(executor, DockerToolExecutor):
        # The resource ceiling killed the verifier command. Scoring that
        # against the model would attribute an infrastructure event to it.
        raise VerifierInfrastructureError(
            f"verifier command OOM-killed at the sandbox memory ceiling "
            f"({executor.resources.mem_ceiling}): {cmd!r}"
        )
    return RunnerOutcome(
        exit_code,
        stdout=str(res.get("stdout") or res.get("result") or ""),
        stderr=str(res.get("stderr") or ""),
    )


def _verify(
    task: Task,
    workspace: Path,
    collector: TraceCollector,
    executor: ToolProtocol,
    timeout: int = DEFAULT_TIMEOUT,
) -> tuple[float, dict[str, Any]]:
    if task.tests_spec is not None:
        payload = run_declarative_verifier(
            task, workspace, runner=_capturing_executor_runner(executor), timeout=timeout
        )
    elif task.verifier is not None:
        payload = run_verifier(task.verifier, workspace, timeout=timeout)
    else:
        return 0.0, {"error": "no verifier for task"}
    collector.record("test_result", payload)
    functional = float(payload.get("scores", {}).get("functional", 0.0))
    return functional, payload


# .cursor/, .grok/, .zcode/ and .devin/ hold harness-written config, not agent work. The build
# dirs matter beyond patch noise: node_modules/.cache/nyc/*.js and similar
# generated files carry scored extensions, so an un-ignored build dir doesn't
# just bloat final.patch -- group_by_language() picks them up and quality/
# security analyzers score them as if they were the agent's real changes
# (observed live: nyc cache JS files scored on oss-hono-client-header-merge).
_WORKSPACE_GITIGNORE = (
    ".coverage\n__pycache__/\n.pytest_cache/\n.ruff_cache/\n*.pyc\n.cursor/\n.grok/\n.zcode/\n"
    ".devin/\n"
    "target/\nnode_modules/\ndist/\nbuild/\n.gocache/\n.nyc_output/\n*.egg-info/\n"
    "*.o\n*.a\n*.dSYM/\nCMakeFiles/\nCMakeCache.txt\ncmake-build-*/\nzz_hidden_build/\n"
)


def _resolve_workspace(
    cli_adapter: CliAgentAdapter | None, run_id: str, run_dir: Path
) -> tuple[Path | None, Path]:
    """Where the agent works: outside this checkout for CLI harnesses.

    CLI harnesses execute on the HOST, so a workspace inside the repo lets the
    agent walk up into ``tasks/`` and read ``gold_patch.diff`` and the hidden
    tests. Observed: 46 runs of a supposedly clean sweep did exactly that, and
    all 46 solved. Those runs get a workspace with no benchmark data anywhere
    above it; :func:`_reclaim_agent_workspace` moves the tree back into the run
    dir afterwards so artifacts land where every other tool expects them.
    """
    if cli_adapter is None:
        return None, run_dir / "workspace"
    tmp_root = Path(tempfile.mkdtemp(prefix=f"vulcanbench-{run_id}-"))
    return tmp_root, tmp_root / "workspace"


def _reclaim_agent_workspace(tmp_root: Path | None, workspace: Path, run_dir: Path) -> None:
    """Move a relocated agent workspace back under the run dir, then clean up.

    Scoring is finished by this point, so the tree is inert; keeping it beside
    the trace preserves the artifact layout every other tool assumes.
    """
    if tmp_root is None:
        return
    try:
        dest = run_dir / "workspace"
        if workspace.exists() and not dest.exists():
            shutil.move(str(workspace), str(dest))
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def _git_init(workspace: Path) -> None:
    """Initialize a throwaway git repo so we can diff the agent's changes.

    A default ``.gitignore`` keeps test/build artifacts (e.g. ``.coverage``) out
    of the captured patch so ``final.patch`` reflects only the agent's edits.
    """
    (workspace / ".gitignore").write_text(_WORKSPACE_GITIGNORE, encoding="utf-8")
    env = {"GIT_AUTHOR_NAME": "vulcanbench", "GIT_AUTHOR_EMAIL": "bot@vulcanbench"}
    env |= {"GIT_COMMITTER_NAME": "vulcanbench", "GIT_COMMITTER_EMAIL": "bot@vulcanbench"}
    for args in (
        ["init", "-q"],
        ["add", "-A"],
        ["commit", "-q", "--allow-empty", "-m", "base"],
    ):
        subprocess.run(
            ["git", *args],
            cwd=workspace,
            capture_output=True,
            text=True,
            check=False,
            env=_git_env(env),
        )


def _git_diff(workspace: Path) -> str:
    # Lossy decoding: the diff contains whatever bytes the agent wrote. A single
    # non-UTF-8 byte in a large artifact crashed the run at capture time -- after
    # the model spend -- so a stray byte costs a replacement character instead.
    subprocess.run(["git", "add", "-A"], cwd=workspace, capture_output=True, text=True, check=False)
    proc = subprocess.run(
        ["git", "diff", "--cached"],
        cwd=workspace,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return proc.stdout


def _git_changed_files(workspace: Path) -> list[str]:
    """List files the agent changed (staged vs the base commit), relative paths."""
    subprocess.run(["git", "add", "-A"], cwd=workspace, capture_output=True, text=True, check=False)
    proc = subprocess.run(
        ["git", "diff", "--cached", "--name-only"],
        cwd=workspace,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]


# Env var each provider needs before judging is worthwhile (mock needs none).
_JUDGE_KEY_ENV: dict[str, str | tuple[str, ...]] = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "zai": "ZAI_API_KEY",
    "kimi": "MOONSHOT_API_KEY",
    "qwen": "DASHSCOPE_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    # OPENROUTER_API_KEY counts: a run routed through OpenRouter has no Meta key,
    # and omitting it here would silently drop judging rather than fail loudly.
    "meta": ("META_MUSE_SPARK_API", "MODEL_API_KEY", "OPENROUTER_API_KEY"),
    "xai": "XAI_API_KEY",
}


def _build_judge_provider(
    judges: bool,
    judge_model: str | None,
    model: str,
    run_provider: LLMProvider | None,
    collector: TraceCollector,
) -> LLMProvider | None:
    """Resolve the provider for the judge ensemble, or ``None`` if unusable.

    Reuses the run's provider instance when judging with the same spec (keeps the
    mock deterministic and avoids reconstruction). Returns ``None`` up front when
    the spec is invalid or the required API key is absent, so we don't fire
    retry-wrapped calls that are guaranteed to fail.
    """
    if not judges:
        return None
    spec = judge_model or model
    if run_provider is not None and spec == model:
        provider: LLMProvider = run_provider
    else:
        try:
            provider = get_provider(spec)
        except ValueError:
            return None
    need = _JUDGE_KEY_ENV.get(provider.name)
    if isinstance(need, tuple):
        if not any(os.environ.get(name) for name in need):
            return None
    elif need is not None and not os.environ.get(need):
        return None
    return provider


def _build_grader_provider(
    task: Task,
    judge_model: str | None,
    model: str,
    run_provider: LLMProvider | None,
    collector: TraceCollector,
) -> LLMProvider | None:
    """Resolve the provider for the agentic correctness grader, or ``None``.

    Only built for tasks that opt in with ``metadata.grader`` of ``"agentic"`` or
    ``"rubric"``. Unlike the judge ensemble it runs even with ``--no-judges``,
    because for those tasks the grader *is* the ``functional`` signal.
    """
    if task.metadata.get("grader") not in {"agentic", "rubric"}:
        return None
    return _build_judge_provider(True, judge_model, model, run_provider, collector)


def _git_env(extra: dict[str, str]) -> dict[str, str]:
    env = dict(os.environ)
    env.update(extra)
    return env
