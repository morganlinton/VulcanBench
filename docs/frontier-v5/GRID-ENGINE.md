# Frontier v5 grid engine

How a grid run (PLAN-v6 sections 4 and 5) goes through Harbor: one budgeted
agent session per environment, four environments at a time in fixed batches,
per-item scoring, and the board. Built 2026-11-21 and smoke-tested on the
CLI11 pilot cell (C++, smaller tier) with Harbor's oracle and nop agents;
the pilot's calibration runs set the budget.

| Piece | File |
| --- | --- |
| Grid file check and batch plan | `scripts/frontier-v5/grid_plan.py` |
| Budgeted, batched runs | `scripts/frontier-v5/run_gate.sh --grid` |
| Per-item result reader | `scripts/frontier-v5/grid_items.py` |
| Harbor job importer | `scripts/frontier-v5/import_harbor.py` |
| Board aggregation | `scripts/frontier-v5/grid_board.py` |

## What Harbor 0.24.0 does at an agent timeout

Read from the installed Harbor 0.24.0 source (`harbor/trial/single_step.py`,
`trial.py`, `environments/docker/docker.py`), and confirmed on 2026-11-21
on the CLI11 pilot with Harbor's oracle agent: points 2, 3 and 5 below
were seen directly (a 3-second budget on an oracle that sleeps first;
the exec'd process surviving a killed `docker exec` client).

1. The agent phase runs under `asyncio.wait_for(timeout=agent timeout)`. The
   agent timeout is the task's `[agent] timeout_sec`, or the job's
   `override_timeout_sec`, times `--agent-timeout-multiplier` (or
   `--timeout-multiplier`). It covers the agent's run phase only, not its
   setup.
2. At the timeout Harbor raises `AgentTimeoutError`, catches it in
   `SingleStepTrial._run_agent` and records it: `result.json`
   `exception_info` = `{"exception_type": "AgentTimeoutError",
   "exception_message": "Agent execution timed out after N seconds", ...}`,
   plus `exception.txt`. `agent_execution.finished_at` is set.
3. The trial then continues as if the agent had finished: it downloads the
   agent logs and calls the agent's `populate_context_post_run` (so tokens
   are read), runs the task's collect hooks, collects the artifacts, stops
   the agent container (separate verifier mode) and **runs the verifier**.
   `verifier_result` and `reward.json` are written as usual.
4. `AgentTimeoutError` is in Harbor's default no-retry list, so a budget stop
   is never retried.
5. **Gap:** cancelling the agent kills the host's `docker compose exec`
   client (`_terminate_process`), not the agent's process inside the
   container (Docker does not forward the client's death to an exec'd
   process). The agent keeps running, and writing, until the container stops,
   which in separate mode is after the artifacts are collected. The tree
   could be collected mid-write, and the agent gets a few unbudgeted
   seconds.
6. Tokens after a budget stop: Codex totals come from the rollout's last
   `token_count` event and survive the stop. Claude Code writes its
   cumulative `modelUsage` only in the final `result` event, which a stopped
   session never writes, so `import_harbor.py` sums the per-message usage in
   the stream instead (each message id once) and says so in `cost.basis`.

## The freeze hook (closes the gap)

Every grid environment declares this in its `task.toml`. Harbor runs
`[[verifier.collect]]` hooks for the main service after the agent phase
(timed out or not) and before the artifacts are collected:

```toml
[[verifier.collect]]
command = "kill -KILL -1 2>/dev/null; true"
user = "root"
```

`kill -KILL -1` as root signals every process in the container except PID 1
and the calling shell, so the agent and anything it started stop before the
tree is read. It also runs after a normal finish, where it is harmless.
`grid_plan.py` refuses a grid whose environments lack it. A verifier in
shared mode must not depend on a process started before the agent phase,
since the hook stops it too; separate mode (CLI11's) is unaffected.

## The grid file

One file per release, next to the environments (default
`tasks/frontier-v5/grid.json`, or `GATE_GRID_FILE`), pinned with the suite
lock when the release is frozen:

```json
{"schema": 1,
 "budget_min": 20,
 "budget_instruction": "You have {minutes} minutes of wall-clock time. When it is up the session is stopped and the repository is graded as it stands.",
 "environments": {"cli11-grid": {"language": "cpp", "tier": "smaller"}},
 "batches": [["cli11-grid"]]}
```

- `language`: c, cpp, java, javascript (TypeScript repos too), python, rust.
  `tier`: smaller or larger. These place each environment on the board.
- `batches`: every environment in exactly one batch of 1 to 4. The order
  and grouping are the same for every model, so contention is equal.
- `budget_min`: the budget. Applied as `--agent-timeout-multiplier
  budget / [agent] timeout_sec`, so every environment in a batch must have
  the same `[agent] timeout_sec`.
- `budget_instruction`: appended to every environment's instruction with
  `--extra-instruction`, with `{minutes}` filled in; null when the
  environment's own `instruction.md` states the budget. One of the two must
  tell the agent; the pilot chooses which.

## Running

```bash
GATE_EFFORT=max scripts/frontier-v5/run_gate.sh --grid sol62
```

```bash
GATE_EFFORT=max GATE_BUDGET_MIN=30 scripts/frontier-v5/run_gate.sh --grid sol62 1
```

The first runs every batch in order; the second is a calibration run of
batch 1 at a 30-minute budget (the status file records `budget_source:
override`). Give each calibration budget its own `GATE_JOB_SUFFIX` (for
example `-30m`) so its job directory does not collide with another
budget's. References: astra, sol62, terra and astra63 (Codex), fable, fable52 and
opus (Claude Code), dsflash (dsh); `--refs` lists them with their CLI pins. Each batch is one Harbor job, `<ref>-<effort>-grid-b<n>`, with
one attempt per environment and all of them concurrent. Authentication, the
web-tools-off settings, the Claude usage pre-flight, signals and the
infrastructure guard are the gate runner's; an infrastructure failure in
any environment stops the whole batch, which is then rerun whole.

The status file (`$GATE_OUT/<job>.status.json`) adds `mode: grid`, `batch`,
`environments`, `budget_sec`, `budget_source`, `agent_timeout_multiplier`,
`items_done` and `items_total` (summed from each `reward.json`) and
`budget_reached` (trials Harbor stopped at the budget).

## Scoring and the board

```bash
scripts/frontier-v5/import_harbor.py --out runs-grid ~/vulcanbench-gate/jobs/sol62-max-grid-b*
```

```bash
scripts/frontier-v5/grid_board.py --grid tasks/frontier-v5/grid.json --out board runs-grid
```

`grid_items.py` checks each trial's `items.json` against the grid brief's
schema and against `reward.json` (reward = items done / items total;
`items_done` and `items_total` match; a failed tamper scan scores 0 items;
every `reward.json` value is a finite number, since Harbor fails the trial
with `VerifierOutputParseError` on anything else, and after a budget stop
that error is hidden behind `AgentTimeoutError` in `result.json`).
A trial that disagrees is not scored and the import exits 1. How a broken
guard is charged is the verifier's to apply (by clearing `done`); the
engine reports the failed guards beside the count.

The importer records each run's budget (`budget_sec`: the environment's
`[agent] timeout_sec` times Harbor's multiplier), its run index (`run`,
from `--run N` or the job name's `-r<N>` part, as in
`terra-max-grid-b3-launch-r2-b03ab9a`; null otherwise), its retry number
(`retry`: 1 for a `-retry` job) and the held-out checks passed and graded.
Import each run's jobs with the run in the name, or pass `--run N`:

```bash
scripts/frontier-v5/import_harbor.py --run 1 --out runs-grid ~/vulcanbench-gate/jobs/sol62-max-grid-b*-r1-*
```

The board gives one row per model, effort and budget, so calibration runs
at different budgets sit side by side, and groups each row's records by run
index. A retry job replaces the earlier attempt of its batch and run. A run
counts only when it is whole, every grid environment scored; a partial run
(an infrastructure void not yet rerun, or batches not yet run) is never
reported and is listed under `pending` with the number of environments
scored. The headline is environments fully solved (R29): an environment
is solved in a run when every one of its units is done after the guard
charge, so a guard charge or a tamper flag means not solved. Per row:
`n_runs`; `solved_rate`, the mean over the whole runs of environments
solved over all grid environments (`envs_total`), with `envs_solved_mean`,
each run's count (`solved_per_run`) and ±1 stderr of that mean
(`solved_rate_se`: the sample standard deviation of the per-run solved
shares over the square root of the run count, null at one run);
`envs_solved_all_runs`, the environments solved in every whole run; and
`solved_envs`, how many whole runs solved each environment solved at least
once. Units done stay as the secondary measure: the mean over the whole
runs of units done over all units with its stderr, each run's score,
reliability (units done in every run, over the total), the same means per
size tier, per language and per unit kind (tiers and languages also give
environments solved per run), the six-by-two cells as counts (mean and per
run), checks passed over checks graded, and tokens and API-equivalent cost
per run. Rows sort by the solved share, then by the units rate. A row with
fewer than three whole runs is `provisional` (R27). No speed column (R13). Unscored records are excluded,
never zeros. A record with no run index, two scored records of one row on
one environment in one run, and runs of one row with different unit totals
on an environment are refused. Floor and anchor totals are not shown: the
verifier's `items.json` does not mark which units are which.
