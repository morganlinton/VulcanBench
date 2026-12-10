"""Muse Ember 1.1 on VulcanBench Frontier v4 through Muse Code. Stop on any error.

Runs one model in Standard mode (no training on submitted content) through a
pinned Muse Code 1.4.28 binary, one task at a time, low to max by default.
Ultra is blocked board-wide (vulcanbench.toml).

--billing login (the default) uses the Muse Code subscription sign-in and
keeps API keys out of the child environment. --billing api bills the Meta
Model API key instead; it needs --accept-api-spend and a --budget ceiling,
which stops the sweep before the next run once summed spend at list price
passes it. Each billing mode is its own model spec, so it gets its own run
root.

The run root has one frozen protocol; a changed protocol, pinned binary, Muse
settings file or solver source fails closed on resume.

Run from a bench-tag run worktree (docs/HOW_WE_WORK.md) with --out pointing at
the main checkout's gitignored runs-effort-* folder:

    python scripts/cii-v4-board/run_ember_sweep.py \\
        --out /Users/vulcanbench/dev/VulcanBench/runs-effort-muse-ember11
"""

import argparse
import fcntl
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from run_muse_sweep import grader_preflight, now, result_summary, save_protocol

from harness.agent.cli_agents import get_cli_agent_adapter
from harness.agent.loop import run_agent
from harness.agent.muse_code import (
    API_KEY_ENVS,
    CLI_MODELS,
    STREAM_IDLE_TIMEOUT_SECS,
    pinned_executable,
)
from harness.tasks import load_task, task_hash

ROOT = Path(__file__).resolve().parents[2]
SUITE = ROOT / "tasks/coding-intelligence-index-v4"
LEVELS = ["low", "medium", "high", "extra-high", "max"]
MODELS = {"login": "muse-code:muse-ember-1.1", "api": "muse-code:muse-ember-1.1-api"}
BILLING = {
    "login": "Muse Code subscription sign-in; API keys excluded from the child environment",
    "api": "Meta Model API key through Muse Code; free until 2026-12-15 23:59 Pacific, then "
    "$0.07 input, $0.002 cached input and $0.35 output per 1M tokens",
}
# Meta's muse-stable channel on 2026-12-10; the SHA256 equals its release manifest's.
# The copy lives outside ~/.local/bin, where Meta's launcher deletes old binaries.
BINARY = Path.home() / ".local/share/vulcanbench/muse-binaries/muse-bin-1.4.28-R10562.1"
BINARY_SHA256 = "b1d3a4032de4adceb19e247e1a423d1c4b0edaf425b1627333413382411a956e"
VERSION = "Muse Code 1.4.28 (1.4.28-R10562.1)"
# Models the goal and verify reminder observers may run on besides the main
# model. Muse Code 1.4.28 runs them on the main model ("same-as-main" in its
# reminder roster, seen 2026-12-10), so none is allowed: a run with a call on
# any other model fails closed instead of being counted.
REMINDER_MODELS: tuple[str, ...] = ()
# Muse Code reads user settings (plugins included) from here; they shape the
# solver's context, so the protocol pins their exact content.
MUSE_SETTINGS = Path.home() / ".config/muse/settings.json"
SOURCES = [
    "harness/agent/muse_code.py",
    "harness/agent/loop.py",
    "harness/effort.py",
    "harness/pricing.py",
    "scripts/cii-v4-board/run_muse_sweep.py",
    "scripts/cii-v4-board/run_ember_sweep.py",
]
OTHER_SWEEPS = (
    "vulcanbench run|vulcanconduct run|run_muse_sweep.py|run_muse_wonder_sweep.py|"
    "run_wonder_api_sweep.py|run_effort_sweep|run_wonder_harness_pilot.py"
)


def configure_binary():
    os.environ["VULCANBENCH_MUSE_BINARY"] = str(BINARY)
    os.environ["VULCANBENCH_MUSE_SHA256"] = BINARY_SHA256
    os.environ["VULCANBENCH_MUSE_REMINDER_MODELS"] = ",".join(REMINDER_MODELS)
    return pinned_executable()


def muse_settings():
    """User settings Muse Code loads for every run, and their SHA256."""
    raw = MUSE_SETTINGS.read_bytes() if MUSE_SETTINGS.is_file() else b""
    return (json.loads(raw) if raw else {}), hashlib.sha256(raw).hexdigest()


def source_hashes():
    return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in SOURCES}


def other_sweep_active():
    """Sweeps run one task at a time across the whole host (docs/DECISIONS.md)."""
    found = subprocess.run(
        ["pgrep", "-f", OTHER_SWEEPS], capture_output=True, text=True, check=False
    )
    return [pid for pid in found.stdout.split() if int(pid) != os.getpid()]


def build_protocol(version, hashes, timeouts, levels=LEVELS, billing="login"):
    model = MODELS[billing]
    cli_model, contributor_mode = CLI_MODELS[model.split(":", 1)[1]]
    settings, settings_sha256 = muse_settings()
    return {
        "model": model,
        "cli_model": cli_model,
        "contributor_mode": contributor_mode,
        "harness_version": version,
        "levels": list(levels),
        "binary": str(BINARY),
        "binary_sha256": BINARY_SHA256,
        "pricing_tier": "standard",
        "data_use": "Standard mode: Meta does not train on submitted prompts and completions",
        "billing": BILLING[billing],
        "suite": "VulcanBench Frontier v4 (tasks/coding-intelligence-index-v4)",
        "task_hashes": hashes,
        "tasks_per_effort": len(hashes),
        "timeouts": timeouts,
        "concurrency": 1,
        "judging": "Saved separately after solving",
        "effort_provenance": "Explicit --reasoning-effort flag; Muse receipts do not echo the "
        "effective effort. A 2026-12-10 probe (one no-tools prompt, four runs per level) showed "
        "no rise in reasoning tokens from low to max (docs/DECISIONS.md)",
        "contributor_provenance": "Explicit --contributor-mode off; Muse receipts do not "
        "record the data mode",
        "excluded_efforts": {
            "minimal": "Board publishes Low to Max",
            "ultra": "Blocked board-wide by vulcanbench.toml [effort].blocked (2026-09-16)",
        },
        "price_source": "https://dev.meta.ai/docs/pricing-rate-limits/ (Ember 1.1 Standard)",
        "stream_idle_timeout_secs": STREAM_IDLE_TIMEOUT_SECS,
        "muse_settings_plugins": settings.get("plugins", {}),
        "muse_settings_sha256": settings_sha256,
        "reminder_observer_models": list(REMINDER_MODELS),
        "boundary": "Kernel-denied checkout, prior agent sessions and shared temp; isolated "
        "writes; web tools off; shell network not isolated"
        + ("; the API key is in the agent environment" if billing == "api" else ""),
        "source_hashes": source_hashes(),
    }


def spend(out, level=None):
    """Summed metered spend of the scored runs under a run root, or one level of it.

    Subscription runs have no marginal cash cost, so they sum to zero.
    """
    pattern = f"{level}/*/summary.json" if level else "*/*/summary.json"
    cells = [json.loads(p.read_text()) for p in out.glob(pattern)]
    usd = sum(c["economics"]["marginal_cash_usd"] or 0.0 for c in cells)
    return {"tasks": len(cells), "usd": round(usd, 4)}


def run(out, levels, billing="login", budget=None):  # noqa: PLR0915, one linear sweep loop
    model = MODELS[billing]
    os.chdir(ROOT)
    out.mkdir(parents=True, exist_ok=True)
    lock = (out / "sweep.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    busy = other_sweep_active()
    assert not busy, f"Another sweep is running (pids {busy}); sweeps stay serial"
    if billing == "api":
        assert budget is not None, "API billing needs a budget"
        assert any(os.environ.get(k) for k in API_KEY_ENVS), (
            "No Meta Model API key in the environment"
        )
    grader_preflight()
    tasks = json.loads((SUITE / "suite.json").read_text())["tasks"]
    assert len(tasks) == len(set(tasks)) == 23
    hashes = {t: task_hash(load_task(t, SUITE)) for t in tasks}
    timeouts = {
        t: load_task(t, SUITE).metadata["agent_hints"]["suggested_timeout_s"] for t in tasks
    }
    configure_binary()
    checked = get_cli_agent_adapter(model).preflight()
    assert checked.ready and checked.version == VERSION, checked
    protocol = build_protocol(checked.version, hashes, timeouts, levels, billing)
    save_protocol(out / "protocol.json", protocol)
    status_path = out / "status.json"

    def status(**values):
        values["updated_at"] = now()
        status_path.write_text(json.dumps(values, indent=2) + "\n")
        print(json.dumps(values), flush=True)

    for level in levels:
        output = out / level
        output.mkdir(exist_ok=True)
        completed = {}
        for p in output.glob("*/summary.json"):
            r = json.loads(p.read_text())
            t = r["task_id"]
            assert t in hashes and r["task_hash"] == hashes[t] and r["model"] == model
            assert r["effort"]["requested"] == level and r["effort"]["supported"]
            assert t not in completed, "Duplicate task results"
            result_summary({"run_id": r["run_id"], "summary": r})
            completed[t] = r
        for task in tasks:
            if task in completed:
                continue
            spent = spend(out)["usd"]
            if budget is not None and spent >= budget:
                status(state="budget_stop", effort=level, spend_usd=spent, budget_usd=budget)
                return
            assert task_hash(load_task(task, SUITE)) == hashes[task]
            status(state="running", effort=level, task=task, completed_in_effort=len(completed))
            try:
                configure_binary()
                assert get_cli_agent_adapter(model).preflight().version == VERSION
                assert muse_settings()[1] == protocol["muse_settings_sha256"], (
                    "Muse settings changed during sweep"
                )
                assert source_hashes() == protocol["source_hashes"], (
                    "Solver source changed during sweep"
                )
                result = result_summary(
                    run_agent(
                        task,
                        model,
                        output_dir=output,
                        tasks_root=SUITE,
                        judges=False,
                        sandbox="local",
                        network=False,
                        suite="coding-intelligence-index-v4",
                        effort=level,
                    )
                )
            except Exception as exc:
                status(
                    state="paused_error",
                    effort=level,
                    task=task,
                    completed_in_effort=len(completed),
                    error=str(exc),
                )
                raise
            completed[task] = result
            print(
                "RESULT "
                + json.dumps(
                    {
                        "effort": level,
                        "task": task,
                        "functional": result["scores"]["functional"],
                        "usd": result["economics"]["marginal_cash_usd"],
                        "minutes": round(result["duration_s"] / 60, 1),
                    }
                ),
                flush=True,
            )
        status(state="effort_complete", effort=level, **spend(out, level))
    status(state="complete", completed=len(tasks) * len(levels), spend_usd=spend(out)["usd"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Run root")
    parser.add_argument("--efforts", nargs="+", choices=LEVELS, default=LEVELS)
    parser.add_argument("--billing", choices=sorted(MODELS), default="login")
    parser.add_argument(
        "--budget", type=float, help="USD ceiling at list price for an --billing api run root"
    )
    parser.add_argument(
        "--accept-api-spend",
        action="store_true",
        help="Confirm the owner approved metered API spend up to --budget",
    )
    args = parser.parse_args(argv)
    if args.billing == "api" and not (args.accept_api_spend and args.budget is not None):
        parser.error("Metered API runs need the owner's approval: --accept-api-spend and --budget")
    if args.billing == "login" and (args.accept_api_spend or args.budget is not None):
        parser.error("--budget and --accept-api-spend apply only to --billing api")
    out = args.out.resolve()
    try:
        run(out, args.efforts, args.billing, args.budget)
    except Exception as exc:
        print(f"Sweep stopped: {exc}", flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
