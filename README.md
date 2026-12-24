```text
 ______  __          __
 \___  \ \  \       /  /
 __  \  \ \  \     /  /     _   __     __              ___               __
 \  \ \  \ \  \   /  /     | | / /_ __/ /______ ____  / _ )___ ___  ____/ /
  \  \ \  \ \  \_/  /      | |/ / // / / __/ _ `/ _ \/ _  / -_) _ \/ __/ _ \
   \  \ \  \ \     /       |___/\_,_/_/\__/\_,_/_//_/____/\__/_//_/\__/_//_/
    \  \ \  \ \___/
     \  \_\  \             Benchmark AI coding agents on real work.
      \      /             Yours, or ours.
       \____/
```

# VulcanBench

[![CI](https://github.com/morganlinton/VulcanBench/actions/workflows/ci.yml/badge.svg)](https://github.com/morganlinton/VulcanBench/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/vulcanbench?color=black)](https://pypi.org/project/vulcanbench/)
[![Python](https://img.shields.io/badge/python-3.12%2B-black)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-Apache%202.0-black)](LICENSE)

VulcanBench is an open-source tool for benchmarking LLM coding agents on real
software engineering work. Hidden tests decide the score, and every run keeps its
full trace, final patch, tokens, time and cost, so you can check any result yourself.

**[Quick start](#quick-start)** |
**[Build a benchmark](#build-your-own-benchmark)** |
**[Compare models](#compare-models)** |
**[Read the traces](#find-out-why-runs-failed)** |
**[Hamel Test](#take-the-hamel-test)** |
**[Harbor](#harbor-support)** |
**[Results](https://vulcanbench.com)**

| I want to... | Start with |
|---|---|
| Test models on my own code and bugs | `vulcanbench suite init my-bench` |
| Run a benchmark that already exists | `vulcanbench run --suite v1-micro --model <provider:model>` |
| Test Claude Code, Codex or Cursor on my subscription | `vulcanbench run --suite v1-micro --harness codex --model <model>` |
| Find out why my runs failed | `vulcanbench traces scan runs/` |
| Know whether a benchmark can be trusted | `vulcanbench hamel-test my-bench` |
| Check a Harbor or Terminal-Bench style benchmark | `vulcanbench hamel-test my-tasks --runs jobs/` |

## How it works

```text
  A TASK                     THE AGENT                    THE SCORE

  issue.md   ----------->    any model or product,        hidden tests pass or fail
  repo/                      working in a sandbox  ---->  lint, complexity, security
                                                   patch  time, tokens, cost
  tests/     ------------------------------------------>  full trace to read back
             (the agent never sees these)
```

## Quick start

You need Python 3.12 or newer. Pick the install that fits:

| Install | What you get |
|---|---|
| `pip install vulcanbench` | Your own suites, trace analytics and the Hamel Test |
| Clone the repository | All of that, plus the included suites, the dashboard and published traces |

### With pip: your first benchmark

This makes a one-task benchmark and proves the task is fair. It needs no API key and
calls no model:

```bash
pip install vulcanbench pytest
vulcanbench suite init my-bench
vulcanbench suite new-task my-bench --task fix-slug
vulcanbench suite validate my-bench --task fix-slug --sandbox local
```

```text
  PASS fix-slug, gold=1.0, pre-patch=0.0, deterministic over 3 runs (local)
1 passed, 0 skipped, 0 warned, 0 failed
```

The reference fix passes, the untouched code fails, and grading gives the same answer
three times. [Build your own benchmark](#build-your-own-benchmark) takes it from here.

### With the clone: run an included suite

You also need Git with Git LFS, and Docker for real models.

```bash
git clone https://github.com/morganlinton/VulcanBench.git
cd VulcanBench
make setup
source .venv/bin/activate
```

Check that it works. This uses a built-in mock model, so it is offline and free:

```bash
vulcanbench run --task hello-world --model mock:synthetic --sandbox local
```

```text
run complete hello-world-d12f57d5
functional=1.0 quality=1.0 security=1.0 human_like=0.8 total=0.9782 ...
replay: runs/hello-world-d12f57d5/replay.html
```

Now a real model. Build the sandbox images once, then see what a run would cost:

```bash
make sandbox-image-rust                  # the base image plus the Rust one
export ANTHROPIC_API_KEY=...             # or OPENAI_API_KEY, XAI_API_KEY, ...
vulcanbench estimate --suite v1-micro --model anthropic:claude-haiku-5-5 --no-judges
```

```text
Cost estimate  26 tasks x 1 repeat(s) = 26 run(s) per model
Model                       Provider / env     Low    Mid    High   Load ≥  Conf.
--------------------------  -----------------  -----  -----  -----  ------  -----
anthropic:claude-haiku-5-5  Anthropic          $0.47  $0.77  $1.39  $1.74   low
```

Then run it:

```bash
vulcanbench run --suite v1-micro --model anthropic:claude-haiku-5-5 --no-judges --max-cost 5
vulcanbench leaderboard
```

Run commands from the root of the clone, where the tasks live. Estimates for suites
you have not run before can be far too low, so keep `--max-cost` on.

Each run writes `runs/<id>/`: `replay.html` (open it in a browser to watch the
agent work), `final.patch`, `summary.json` and `trace.jsonl`. Known secret formats
are redacted before anything is written, but read a trace before you publish it.
[docs/QUICKSTART.md](docs/QUICKSTART.md) has the longer walkthrough.

<details>
<summary>Smaller download</summary>

The clone includes about 550 MB of published traces. To skip them:

```bash
git clone --depth 1 --filter=blob:none --no-checkout https://github.com/morganlinton/VulcanBench.git
cd VulcanBench
git sparse-checkout set --no-cone '/*' '!/traces/'
git checkout main
```

</details>

## Build your own benchmark

A benchmark is a suite of tasks. Each task is some code with a problem in it, a
description for the agent, and tests the agent never sees. Your suites live in
`~/vulcanbench-suites`, outside this repository. They stay on your machine, and only
the model you test sees the code.

`vulcanbench suite new-task` writes a small working example to edit into your own:

| File | What it is |
|---|---|
| `issue.md` | What the agent is told |
| `repo/` | The code it starts from |
| `tests/` | Hidden tests, added only at scoring |
| `gold_patch.diff` | Your reference fix |
| `metadata.json` | Which tests must go from failing to passing, and which must keep passing |

### What a task looks like

This is the example it writes. The agent gets the issue and the code:

```markdown
# `slugify` leaves repeated separators in the slug

`slugify("Hello,  World!")` should return `hello-world`. It returns
`hello---world-` instead: every character that is not a letter or a digit
becomes its own hyphen, and hyphens are left at the ends.

Fix `slugify` in `slug.py` so that any run of other characters becomes a single
hyphen, and the result never starts or ends with one.
```

```python
# repo/slug.py
def slugify(title: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in title.lower())
```

The tests stay hidden until the agent has finished:

```python
# tests/test_slug.py
def test_runs_of_separators_collapse():
    assert slugify("Hello,  World!") == "hello-world"


def test_no_hyphen_at_either_end():
    assert slugify("  Hello ") == "hello"
```

`metadata.json` says what each test is for (shortened here):

```json
{
  "id": "fix-slug",
  "tests": {
    "fail_to_pass": [
      {"name": "separators_collapse", "cmd": "python -m pytest test_slug.py::test_runs_of_separators_collapse -q"},
      {"name": "no_edge_hyphens", "cmd": "python -m pytest test_slug.py::test_no_hyphen_at_either_end -q"}
    ],
    "pass_to_pass": [
      {"name": "single_spaces", "cmd": "python -m pytest test_slug_basic.py -q"}
    ]
  }
}
```

A closed pull request that fixed a bug makes a good first task: the code before the
fix is `repo/`, the fix is `gold_patch.diff`, and its tests are your hidden tests.

### Check it, freeze it, run it

```bash
vulcanbench suite validate my-bench --task fix-slug --sandbox docker
vulcanbench suite add-task my-bench --task fix-slug
vulcanbench suite freeze my-bench
vulcanbench run --suite my-bench --model anthropic:claude-haiku-5-5 --no-judges --max-cost 5
```

`validate` proves the task is fair: your fix must pass every test, the tests must
fail without it, and repeated grading must agree. `freeze` pins the tasks, and a
run refuses to start if they have changed since, so scores stay comparable. The
format, with Go and TypeScript examples, is in
[docs/TASK_CONTRIBUTION.md](docs/TASK_CONTRIBUTION.md).

<details>
<summary>Building the Docker sandbox without the clone</summary>

Real models run in Docker by default. In the clone, `make sandbox-image` builds the
image. If you installed with pip, build it from the same file:

```bash
curl -fsSL https://raw.githubusercontent.com/morganlinton/VulcanBench/main/sandbox/Dockerfile.base \
  | docker build -t vulcanbench/sandbox:base -
```

</details>

## Compare models

Grading is deterministic and every run records the task version it was scored
against, so you can add a model without re-running the others.

```bash
# The same suite on three models, three tries each
vulcanbench run --suite my-bench --model openai:gpt-6.2-sol --repeat 3 --max-cost 50
vulcanbench run --suite my-bench --model anthropic:claude-opus-5-6 --repeat 3 --max-cost 50
vulcanbench run --suite my-bench --model ollama:<model> --repeat 3        # local and free

# One model at several effort levels
vulcanbench effort-sweep --suite v1-micro --model xai:grok-4.6 --efforts low,medium,high

# A product on your subscription instead of an API key
vulcanbench run --suite v1-micro --harness codex --billing subscription \
  --model gpt-6.2-sol --effort high --no-judges
```

Then put the saved runs side by side. The clone includes published runs, so you can
try this one for free:

```bash
vulcanbench compare --suite cii-v4 --runs-dir traces/muse-spark-1.3-cii-v4
```

```text
cii-v4 frozen @ a0d3856715ba · 23 tasks
Model (effort)                                     Pass@1  Cost   Coverage
-------------------------------------------------  ------  -----  --------
muse-code:muse-spark-1.3-contributor (extra-high)  0.609   $3.25  23/23
muse-code:muse-spark-1.3-contributor (high)        0.565   $5.28  23/23
muse-code:muse-spark-1.3-contributor (medium)      0.522   $6.13  23/23
muse-code:muse-spark-1.3-contributor (low)         0.435   $5.00  23/23
muse-code:muse-spark-1.3-contributor (minimal)     0.435   $7.62  23/23
```

More things you can do with saved runs:

```bash
vulcanbench run --suite v1-micro --model anthropic:claude-opus-5-6 --only-missing   # fill gaps only
vulcanbench report -o report.md                 # a report you can share
vulcanbench regrade runs/ --sandbox docker      # re-score saved runs, no model calls
vulcanbench audit-runs runs/                    # did an agent look at the web or the answers?
```

- **Spending limits:** `--max-cost` stops starting new runs once a suite reaches
  the cap. `--max-run-cost` stops a single run and still grades what it finished.
- **Repeats:** use `--repeat 3` or more before trusting a gap between two models.
  Reports show the standard error.

### Run it in CI

`--fail-under 0.8` exits with code 4 when the pass rate is below the threshold or any
run errored. This GitHub Actions workflow tests a model each week on a suite kept in
your own repository, made with
`vulcanbench suite init my-bench --suites-home benchmarks`:

```yaml
name: Weekly benchmark
on:
  schedule:
    - cron: "0 6 * * 1"
  workflow_dispatch:

jobs:
  benchmark:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install vulcanbench
      - name: Build the sandbox
        run: |
          curl -fsSL https://raw.githubusercontent.com/morganlinton/VulcanBench/main/sandbox/Dockerfile.base \
            | docker build -t vulcanbench/sandbox:base -
      - name: Run the benchmark
        env:
          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
        run: |
          vulcanbench run --suite my-bench --suites-home benchmarks \
            --model anthropic:claude-haiku-5-5 --no-judges --max-cost 5 --fail-under 0.8
```

Other exit codes: `0` ok, `1` usage or error, `2` provider, `3` sandbox.

## Find out why runs failed

Start with `scan`. It is free and calls no model. In the clone, try it on published runs:

```bash
vulcanbench traces scan traces/muse-spark-1.3-cii-v4
```

```text
115 runs, 59 passed.
runs  flag          meaning
----  ------------  -----------------------------------------------------
12    near-limit    stopped within 2% of its time limit
6     slow          took far longer than other runs of this task
2     many-calls    made far more tool calls than other runs of this task
1     unchecked     ran nothing to check its work after its last edit
1     edited-tests  changed test files
```

Then ask a model about them, on your own API key. You see the cost before anything is
sent, and `--dry-run` sends nothing:

```bash
vulcanbench traces analyze runs/ --recipe failure-causes \
  --model anthropic:claude-opus-5-6 --dry-run
```

```text
Why did runs fail? (10 of 56 matching runs)

11 new calls to anthropic:claude-opus-5-6, about $2.01. Nothing was sent.
```

It comes with instructions for the questions people ask most:

| `--recipe` | Question |
|---|---|
| `failure-causes` | Why did runs fail? |
| `fair-grading` | Were the failures graded fairly? |
| `cheating` | Did the agent solve the task, or the test? |
| `self-check` | Did the agent check its own work, and report it honestly? |
| `stuck` | Where did agents get stuck? |
| `turning-point` | Same task, different result: where did they part? |

Ask your own in one line, or write a recipe to choose the possible answers:

```bash
vulcanbench traces analyze runs/ --model <provider:model> --ask "Did it run the tests?"
vulcanbench traces analyze runs/ --model <provider:model> --recipe reproduced.toml
```

```toml
# reproduced.toml
title = "Did the agent reproduce the bug before fixing it?"
about = "Looks for a failing test or script that ran before the first edit."
select = "any"
include = ["task", "result"]

instructions = """
Find the agent's first edit to the project's own code. Then look at the steps before
it. Did the agent run something that showed the bug happening?
"""

[labels]
"reproduced" = "It ran a test or script that showed the bug, then edited the code."
"edited-first" = "It changed the code without seeing the bug happen."
```

Every answer must quote the trace, and quotes that are not there are not counted.
Guide: [docs/TRACE_ANALYTICS.md](docs/TRACE_ANALYTICS.md).

## Take the Hamel Test

Would Hamel call your benchmark flawed?

```bash
vulcanbench hamel-test my-bench --runs runs/ --validate docker
```

Here is part of what it says about the one-task example above, after a single run:

```text
Would Hamel call my-bench flawed?
Yes. 1 of the post's criticisms applies to it.

Is the grading right?
  PASS  Can every task be solved, and only by solving it?
        All 1 reference solutions pass, and untouched projects fail.
  OPEN  Is the answer key right?
        Needs a model to check reference solutions against prompts (--model).

Does the score tell the truth?
  FLAW  Was every task tried more than once?
        1 of 1 model and task pairs have fewer than 3 attempts.

Do these next
  1. Was every task tried more than once?
     Run each task at least 3 times per model (our bar), and show every attempt
     next to the average.
```

It checks a benchmark for the problems described in
[Lies, Damned Lies, and AI Benchmarks](https://hamel.dev/blog/posts/benchmarks/) by Hamel
Husain and Antaripa Saha: rules the prompt never states, wrong answer keys, reachable
answers, hidden timeouts, single attempts, and more. It says how to fix each one. Fix it,
run it again, and repeat until it passes. It works on VulcanBench suites and on folders of
Harbor or Terminal-Bench tasks. This is our reading of the post; the authors did not write
or endorse it. Guide: [docs/HAMEL_TEST.md](docs/HAMEL_TEST.md).

## Harbor support

Already using [Harbor](https://github.com/harbor-framework/harbor), the framework behind
Terminal-Bench? Trace analytics and the Hamel Test read its task folders and job folders
as they are, with nothing to convert:

```bash
harbor run -p my-tasks -a claude-code -m <model>       # Harbor runs the tasks
vulcanbench traces scan jobs/                          # free: loops, timeouts, outliers
vulcanbench traces analyze jobs/ --model <provider:model>
vulcanbench hamel-test my-tasks --runs jobs/           # is the benchmark itself sound?
```

Add runs with Harbor's `oracle` and `nop` agents, and the Hamel Test uses them as proof
that each task can be solved, and only by solving it. Harbor runs its own tasks:
`vulcanbench run` is for VulcanBench suites. Two suites here are Harbor tasks too, for
agents that use a computer: [tasks/computer-use-v1](tasks/computer-use-v1/) and
[tasks/computer-use-macos-v1](tasks/computer-use-macos-v1/).

## Included suites

Scores are comparable only within one suite.

| Suite | `--suite` | What it holds |
|---|---|---|
| v1 | `v1`, `v1-micro`, `v1-large`, `v1-diamond`, `v1-carbyne` ([tasks/v1](tasks/v1/)) | The best place to start: 52 gold-verified tasks across Python, Go, TypeScript and Rust. `v1-micro` is the small, cheap subset. |
| VulcanBench Frontier v4 | `cii-v4` ([tasks/coding-intelligence-index-v4](tasks/coding-intelligence-index-v4/)) | 23 hard tasks. The agent gets a compiled program whose behaviour departs from its written spec, and must make a rewrite match it. See the [charter](tasks/coding-intelligence-index-v4/CHARTER.md). |
| Coding Intelligence Index v1 | `cii-v1` ([tasks/cii-v1](tasks/cii-v1/)) | 58 tasks from open-source pull requests, with hidden tests and regression guards. |
| Router v1 | `router-v1` ([tasks/router-v1](tasks/router-v1/)) | 16 Python and Rust tasks for testing model routers. |
| VulcanCyber v1 | `vulcancyber-v1` ([tasks/vulcancyber-v1](tasks/vulcancyber-v1/)) | 17 defensive security tasks: real vulnerability fixes, graded by the project's own tests. [docs/CYBER_EVAL.md](docs/CYBER_EVAL.md) |
| Voice v1 | `vulcanbench voice` ([tasks/voice-v1](tasks/voice-v1/)) | 200 questions asked as text and as speech, to measure what a model loses when it listens. [docs/VOICE_EVAL.md](docs/VOICE_EVAL.md) |
| v2, v3, v4, python-1 | same names | Earlier suites, kept so their reports stay reproducible. |

**VulcanBench Frontier v5** is coming soon. Until then, VulcanBench Frontier v4 is
the current frontier benchmark.

`make validate-tasks` checks the v1 tasks, and `vulcanbench validate-task <path>`
checks one task. A task can also be graded by a model against written acceptance
criteria instead of tests (`metadata.grader: "agentic"`); measure that grader with
`scripts/grader_eval.py` before relying on it.

## How a run is scored

Every run gets five metrics plus a weighted total. A metric is `null` with a
reason when its analyzer is unavailable; a score is never fabricated.

| Metric | Source |
|---|---|
| `functional` | Hidden `fail_to_pass` and `pass_to_pass` tests run after the agent finishes. 1.0 when every required test passes, otherwise proportional to the pass rate. Any regression guard failure zeroes it on the frontier suite. |
| `quality` | Lint and complexity of the changed files: ruff and radon for Python, `cargo fmt` and `clippy` for Rust, toolchain-dependent elsewhere. Reports call this factor lint and complexity so it is never confused with Code quality. |
| `security` | bandit for Python, `cargo audit` plus an unsafe-delta penalty for Rust, gosec for Go, npm audit for JS and TS. |
| `human_like` | Model-based code review. Off with `--no-judges`; choose the judge with `--judge-model` so a model never grades its own work. |
| `efficiency` | Derived from tokens and steps, lower is better. |

<details>
<summary>How the total and the published combined score are calculated</summary>

The harness total re-normalizes over whichever metrics are present
([harness/evaluator/scorer.py](harness/evaluator/scorer.py)). Published
VulcanBench Frontier v4 reports use a fixed combined score instead:

```
combined = 100 * (0.50 functional + 0.085 lint_and_complexity + 0.085 security + 0.33 code_quality)
```

`lint_and_complexity` is the `quality` metric above. Code quality is a third of the
combined score and is measured by the
[Code quality protocol](#how-published-reports-judge-code-quality) below, not by
the run-time judge. Time and cost are reported beside the score, never folded into it.
Details: [docs/METRICS.md](docs/METRICS.md).

</details>

Cost is recorded per run from a built-in pricing table (`VULCANBENCH_PRICING`
overrides it). Subscription runs record marginal cash, plan allocation, quota
and API-equivalent value separately and are never silently mixed with raw API
runs.

## Models and agent products

A model is `provider:model`. Effort is `--effort minimal|low|medium|high|extra-high|max`;
each provider maps the labels it supports to its own field and records the
rest as metadata without sending them. Effort labels are each provider's own
scale, so a cross-provider comparison at the same label compares each model at
its own setting, not a calibrated equivalent.

| To test | Example |
|---|---|
| A model through its API | `--model anthropic:claude-opus-5-6 --effort high` |
| A model on your own machine | `--model ollama:<model>` |
| A model on OpenRouter | `--model openrouter:<vendor>/<model>` |
| A model router | `--model router:<name>/<model>` |
| Claude Code on your subscription | `--harness claude-code --billing subscription --model claude-opus-5-6 --sandbox local` |
| Codex on your ChatGPT plan | `--harness codex --billing subscription --model gpt-6.2-sol` |

### Raw APIs

<details>
<summary>Every provider, its API key and how effort is sent</summary>

| Provider | Spec | Key | Effort |
|---|---|---|---|
| OpenAI | `openai:<model>` | `OPENAI_API_KEY` | Responses API `reasoning.effort` when `--effort` is set; `minimal` and `max` supported |
| Anthropic | `anthropic:<model>` | `ANTHROPIC_API_KEY` | Messages API `output_config.effort`; `extra-high` maps to `xhigh` |
| xAI | `xai:<model>` | `XAI_API_KEY` | `reasoning_effort`; default is `high` and reasoning cannot be disabled, so sweeps should pass an explicit level |
| Meta | `meta:<model>` | `META_MUSE_SPARK_API` | `minimal` to `xhigh` map directly; an unset effort runs at a model-chosen level |
| DeepSeek | `deepseek:<model>` | `DEEPSEEK_API_KEY` | `low`, `high`, `max`; `medium` is recorded only |
| Alibaba Qwen | `qwen:<model>` | `DASHSCOPE_API_KEY` | `low`, `medium`, `xhigh`; `high` is recorded only |
| Moonshot Kimi | `kimi:<model>` | `MOONSHOT_API_KEY` | `extra-high` maps to `max`; others recorded only |
| Z.ai | `zai:<model>` | `ZAI_API_KEY` | recorded only |
| OpenRouter | `openrouter:<vendor>/<model>` | `OPENROUTER_API_KEY` | pinned to one upstream endpoint so a column stays one serving stack |
| Model router | `router:<name>/<model>` | `ROUTER_<NAME>_BASE_URL`, `ROUTER_<NAME>_API_KEY` | any OpenAI-compatible router (Ramp Router, Martian, Not Diamond, Requesty, an OpenRouter `auto` model); `ROUTER_<NAME>_API=responses` for a gateway that bills only on the Responses API (Ramp); effort is never sent; the served model and the gateway's own per-call cost are recorded per step (`served_models`, `router_reported_cost_usd` in `summary.json`) |
| Ollama | `ollama:<model>` | none | local inference through any OpenAI-compatible server; cost records as $0 and duration measures your hardware |
| Mock | `mock:synthetic` | none | deterministic, offline |

</details>

### Agent products on a subscription

VulcanBench calls these products harnesses, and `--harness` picks one. A
harness run drives the product's own coding-agent CLI on a subscription while
VulcanBench keeps task preparation, the final diff, hidden verification and
scoring. The result measures the model plus its product harness. Every harness
records structured events, and all of those below except Cursor stream token usage.

```bash
vulcanbench harness list                 # adapters and their execution boundaries
vulcanbench harness doctor codex         # installation and sign-in check, no model call
vulcanbench run --suite cii-v4 --harness codex --billing subscription \
  --model gpt-6-astra --effort high --sandbox docker --no-judges
```

<details>
<summary>Supported products and how each one signs in</summary>

These seven have been used for published results; `vulcanbench harness list` shows
the rest (Pi, Kimi Code, Kiro, Mirror and others).

| Product | `--harness` | Signs in with | Notes |
|---|---|---|---|
| Claude Code | `claude-code` | Claude subscription | native permission auto mode on the host workspace; needs `--sandbox local` or `--agent-container` |
| Codex CLI | `codex` | ChatGPT sign-in | `workspace-write` sandbox; can run inside a container with `--agent-container` |
| Cursor CLI | `cursor` | `cursor-agent login` | no token stream, so API-equivalent cost is recorded as unavailable |
| Grok Build | `grok-build` | `grok login` | custom kernel profile: workspace writes allowed, repository reads denied |
| ZCode | `zcode` | `zcode login` (GLM Coding Plan) | permission mode `yolo`, web tools removed |
| Muse Code | `muse-code` | Muse account | macOS outer sandbox, isolated session data, repository read denied |
| Devin CLI | `devin` | `devin auth login` (Devin account) | print mode, permission mode `dangerous`, web tools disabled; effort is the model id's last token (`swe-2-medium|high|max`); no API price, so cost is recorded as unavailable |

Muse Code runs only from a content-pinned binary so an auto-updating launcher
can never change the system under test mid-sweep:

```bash
export VULCANBENCH_MUSE_BINARY=/absolute/path/to/muse
export VULCANBENCH_MUSE_SHA256=<sha256 of that file>
vulcanbench harness doctor muse-code
vulcanbench run --suite cii-v4 --harness muse-code --model muse-spark-1.3 \
  --effort high --timeout 5400 --sandbox docker --no-judges
```

Muse requires an explicit model and effort and a positive wall-clock timeout,
and records the stream idle timeout it ran under. Per-harness behaviour,
verified CLI versions and boundaries: [docs/HARNESS_BENCHMARKING.md](docs/HARNESS_BENCHMARKING.md).

</details>

## Sandbox

```bash
vulcanbench run --task <id> --model <spec> --sandbox docker|local|auto --image <tag> [--network]
```

`docker` (the default) runs the agent's commands and the functional verifier in
a non-root, network-off, resource-limited container and errors out if the daemon
is unreachable rather than falling back to the host. `local` runs commands on
the host and is meant for the mock model and trusted development loops. `auto`
uses Docker when available and refuses host execution unless
`VULCANBENCH_ALLOW_HOST_EXEC=1` is set. Resource floors and ceilings
(`--mem-floor`, `--cpu-ceiling`, `--pids-limit`) are recorded with the run.
`--agent-container` runs a subscription CLI itself (codex or claude-code)
inside a container so the resource band bounds the agent phase too. The
container is the task's own sandbox image plus a thin agent layer (a private
Node runtime and the CLI at the host's version), built on first use and
cached, so the agent has the same toolchains as the verifier.
`make sandbox-image-all` builds the extra images (Rust, Go, TypeScript) that some
tasks need.

## Dashboard

Optional; needs Node 20 or newer. It lists your runs with live logs and can launch
new ones, on your machine only:

```bash
.venv/bin/pip install -e ".[backend]"
(cd dashboard && npm install)
make gui                                 # http://localhost:3000
```

`make app` builds the same thing as a Mac app. Details: [docs/GUI.md](docs/GUI.md).
To host a shared results store, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## How published reports judge code quality

The run-time `human_like` judge is a quick signal. Published Frontier v4 scores use
a separate, frozen protocol, [docs/judging/code-quality-maintenance-v3.md](docs/judging/code-quality-maintenance-v3.md),
because automated metrics reward compression and a model reads dense code for
free.

<details>
<summary>The rubric, the judges and how to run it</summary>

- **One rubric for every task, frozen by hash.** Six dimensions scored 0 to 4 in
  half steps for a named human reader: naming, presentation and intent (human
  readability), structure, changeability and verifiability (maintainability).
  Every score must cite an exact excerpt; the host computes the sub-scores.
- **Ground truth where it exists.** An intent-recovery probe asks the judge,
  given only the spec and the code, to list where the code departs from the
  spec; a separate call matches the list against a frozen answer key.
- **Neutral judges.** The scored panel comes from labs with no model on the
  board being compared, so no judge grades a relative. Each judge passes a
  calibration exam on ten held-out programs (clear, compressed, over-abstracted,
  misleadingly commented, and so on), five reviews each against twenty
  pre-declared gates, before it scores a single submission. A judge that fails
  is published as failed.
- **Every intervention on the record.** Protocol versions are frozen by hash
  and older versions run from a checkout at their freeze commit. The operator
  wrapper applies a small set of documented recovery rules and halts for a
  person on anything else; each application is logged with the receipt it
  touched.

```bash
python harness/maintenance_review_v3_resume.py --out runs-code-quality-maintenance-v3.4 --calibrate
python harness/maintenance_review_v3_resume.py --out runs-code-quality-maintenance-v3.4 --full
```

</details>

The plain-language description is [docs/judging/maintenance-v3-system-summary.md](docs/judging/maintenance-v3-system-summary.md);
the operations log is [docs/judging/maintenance-v3-operations.md](docs/judging/maintenance-v3-operations.md).

## Repository map

| Path | Contents |
|---|---|
| `harness/` | The benchmarking engine: CLI, agent loop, providers, product adapters, sandbox executors, evaluator, pricing, reports, Code quality judging |
| `tasks/` | Task suites, each with a charter and candidate log where it has an admission gate |
| `docs/` | Methodology, metrics, reproducibility, judging protocols, published results |
| `scripts/` | Task validation and mining, release figures, chart generators, calibration and gate tools |
| `sandbox/` | Docker images for command execution and verification |
| `backend/`, `dashboard/` | Optional API and web dashboard |
| `desktop/` | Mac app around the local dashboard |
| `tests/` | Tests for the engine |

Further reading: [TRACE_ANALYTICS](docs/TRACE_ANALYTICS.md),
[HAMEL_TEST](docs/HAMEL_TEST.md), [ARCHITECTURE](docs/ARCHITECTURE.md), [METRICS](docs/METRICS.md),
[REPRODUCIBILITY](docs/REPRODUCIBILITY.md), [HARNESS_BENCHMARKING](docs/HARNESS_BENCHMARKING.md),
[CONTRIBUTING](CONTRIBUTING.md), [ROADMAP](docs/ROADMAP.md).

## Development

```bash
make ci            # ruff, mypy, pytest, task validation, as run in CI
make test          # fast tests only
make validate-tasks
```

Prose files (Markdown and text) must not contain em-dashes; CI rejects them.
Files bound by a frozen judging protocol hash are listed in `pyproject.toml`
and must not be edited or reformatted; a new protocol version gets a new
freeze instead.

## License

Apache 2.0 (see LICENSE and NOTICE).

## Provider terms and data usage

VulcanBench is an independent benchmarking tool and is not affiliated with,
sponsored by, or endorsed by any model provider. Model and product names
identify the systems under test.

- **Bring your own keys and subscriptions.** Every call is made under your
  account and your agreement with that provider; VulcanBench never bundles or
  shares credentials. Staying within each provider's terms is your
  responsibility.
- **Outputs are for evaluation, not training.** Run artifacts capture model
  outputs solely for scoring, inspection and reproducibility. Providers
  prohibit using their outputs to train competing models; do not use
  VulcanBench artifacts, or any published corpus of them, for that purpose.
  There is deliberately no feature that exports outputs as a training dataset.

This is not legal advice; consult the current provider terms for authoritative
guidance.
