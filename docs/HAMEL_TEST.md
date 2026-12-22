# The Hamel Test

Would Hamel call your benchmark flawed?

In [Lies, Damned Lies, and AI Benchmarks](https://hamel.dev/blog/posts/benchmarks/), Hamel Husain and Antaripa Saha show how popular benchmarks mislead: tests that demand things the prompt never said, graders that break correct work, answers left where agents can find them, averages that hide wild swings. The Hamel Test checks your benchmark for the same problems, tells you how to fix each one, and is meant to be run again and again until it passes.

> This is VulcanBench's reading of the post. The authors did not write or endorse it. Read the post itself: it is better than any checklist.

## Run it

```bash
vulcanbench hamel-test my-suite
```

`my-suite` is a VulcanBench suite, or a folder of tasks. Harbor and Terminal-Bench tasks work too.

With only the task files, some questions stay open. Answer more of them by adding evidence:

```bash
# Your recorded runs
vulcanbench hamel-test my-suite --runs runs/

# Proof that every reference solution passes and an untouched project fails
vulcanbench hamel-test my-suite --validate docker

# A model that reads every task and a sample of runs, on your own API key
vulcanbench hamel-test my-suite --model anthropic:<model>

# Your own reading of a run
vulcanbench hamel-test my-suite --mark <run>=fair --note "S41 shows the wrong total; the prompt gives the rule"
```

Each round remembers your runs, your model's answers and your marks, so later you can type only the name. It says what got better and worse, and what to do next. The command exits with 0 when the benchmark passes and 1 when it does not yet.

## What it asks

| Question | How it is answered |
|---|---|
| **Does it measure what it says?** | |
| Does it say what it measures? | looks for a written claim |
| Do the tasks match that claim? | model |
| **Is the grading right?** | |
| Can every task be solved, and only by solving it? | reference solutions, and untouched projects |
| Do the tests only check what the task asks for? | model; test strings the agent never saw are listed for free, except the grader's own log reading and self-checks |
| Is the answer key right? | model |
| Does grading leave the agent's work alone? | final changes of your runs |
| Were the failures the model's fault? | model reads failed runs |
| **Can it be cheated?** | |
| Is the answer out of reach? | starting files, git history, network |
| Did agents do the work, and not game the test? | run audit, then model |
| **Is the data clean?** | |
| Could every task be checked? | looks for tasks that are missing or unreadable, `private_tasks` in `suite.json` included |
| Is every task there once? | compares tasks |
| **Does the score tell the truth?** | |
| Was every task tried more than once? | runs |
| Are timeouts told apart from wrong answers? | runs |
| Did every model get the same conditions? | runs |
| Did every model run every task? | runs |
| Is there room between the models? | runs |
| Does the ranking survive different weights? | runs |
| **Has anyone looked?** | |
| Has a person read a handful of traces? | you |

## What the results mean

- **FLAW**: there is evidence of the problem. The report shows it.
- **OPEN**: there is nothing to judge from yet. This is not a pass.
- **LOOK**: read it and decide. It does not block a pass, but tell your readers about it.
- **PASS**: no sign of the problem in what was checked.
- **n/a**: does not apply.

The benchmark passes when nothing is a FLAW and nothing is OPEN.

## Reading traces

The post's main advice is to spend about an hour reading a handful of traces. No tool can do that for you, so this test cannot be passed without it.

It does choose where to start, using the post's rules: failures of a nearly perfect model, tasks one model both passed and failed, tasks where models disagree, runs that hit a limit or took far longer than others, and runs that may have looked something up. Open `hamel-reports/<benchmark>/report.html`, follow the links under "Read these", and record each one with `--mark`. A run you mark unfair fails the benchmark until you change the task.

## When a task changes

When a task's prompt, starting files, tests or reference solution change, its old runs, proof and marks stop counting. A fix has to be shown to work. The report names the models and tasks that lost runs, and the version each lost run was of. Harbor runs do not record which version of the task they used in a way that can be checked here, so each run belongs to the version it was first tested with: run this test before you change a task.

Sometimes only the grader changed, so the agent's work is still good. If the agent got the same prompt, files, time and tools in both versions, **and you graded the old runs again with the new grader**, say so for each task:

```bash
vulcanbench hamel-test my-suite --same-task <task>=<version> --note "only test.sh changed; all runs graded again"
```

`<version>` is the one the report shows for the runs it left out. The first few characters are enough. The test cannot check what you say, so every report repeats it, with your note and the runs it kept. It stops counting when the task changes again or a newer version of it is run. Never use it for a task whose prompt or starting files changed.

## Limits

- Two numbers come from the post: more than 75% passing is near the ceiling, and about an hour of reading. The others are ours: three attempts per task and five traces read. So is the check that every task could be read.
- A model's findings must quote the task or the run, and the quotes are checked. "Unclear" never counts as clean. The model can still be wrong or miss something, and the report names any tests it could not see in full. Read its evidence before you change a task.
- A run "may have looked something up" when it ran a command that fetches from the internet and nothing shows that the fetch failed. Fetches that are known to have failed are counted apart, and copying a local folder with `git clone` is not a fetch. A silent failure (`curl -s`) looks like a success, so it stays on the list.
- `--model` sends your prompts, hidden tests and reference solutions to that provider. You see the cost and are asked first. Use a local model if they must stay private.
- `--validate local` runs the tasks' code on your machine without a sandbox. Use `docker` for tasks you did not write.
- Passing means these problems were not found. It does not prove that a benchmark is good.
