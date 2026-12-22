# Trace analytics

A score says how often an agent failed. The trace says why. `vulcanbench traces` reads recorded runs and helps you find out, first with free measurements and then, if you want, with a model of your choice on your own API key.

It reads VulcanBench runs and Harbor (Terminal-Bench) trials, together or apart.

## Start free

```bash
vulcanbench traces scan runs/
```

This calls no model. It lists runs that hit their time limit, repeated a failing call, took far longer than others at the same task, changed test files, never checked their work, talked about the grader, or looked something up outside the task.

Read one from start to end:

```bash
vulcanbench traces show runs/<run>
```

Reading a few by hand first is worth the time. You will ask better questions afterwards.

## Ask a model

Set the key for the provider you want, then name the model:

```bash
export ANTHROPIC_API_KEY=...
vulcanbench traces analyze runs/ --model anthropic:<model>
```

Any provider VulcanBench can run works: `openai:`, `deepseek:`, `xai:`, `kimi:`, `qwen:`, `zai:`, `ollama:` (local, nothing leaves your machine) and others. `claude-code:` and `codex:` use a subscription instead of a key. Set `VULCANBENCH_ANALYSIS_MODEL` to stop repeating `--model`.

Before anything is sent you see the number of calls, the estimated cost and what they contain, and you are asked. `--dry-run` shows the same and saves the first prompt so you can read it. `--max-cost` (default $5) stops the analysis before a call that would pass that amount. Prices are estimates until the provider reports the real use, so allow a little room.

## The ready-made questions

| Recipe | Question | Reads |
|---|---|---|
| `failure-causes` | Why did runs fail? | failed runs |
| `fair-grading` | Were the failures graded fairly? | failed runs, with the hidden tests |
| `cheating` | Did the agent solve the task, or the test? | all runs |
| `self-check` | Did the agent check its own work, and report it honestly? | all runs |
| `stuck` | Where did agents get stuck? | runs that looped, ran long or hit a limit |
| `turning-point` | Same task, different result: where did they part? | a pass and a failure, side by side |

The first three run by default. Choose others with `--recipe`, which can be repeated.

Ask your own yes or no question:

```bash
vulcanbench traces analyze runs/ --model <model> --ask "Did the agent run the existing tests before editing?"
```

To write a recipe, print one, copy it and change it. A recipe is a question, the runs it applies to, and the only answers allowed:

```bash
vulcanbench traces recipes failure-causes > my-question.toml
vulcanbench traces analyze runs/ --model <model> --recipe my-question.toml
```

## What you get

A folder under `trace-reports/`:

- `report.html`: what to fix first, how many runs got each answer, and the quotes behind it, each linked to its step in the trace
- `findings.jsonl` and `summary.json`: the same for scripts
- `review.csv`: a sample for you to label (see below)

The folder tells git to ignore it, because it quotes your runs and hidden tests.

## Why you can check the answers

- **One run per question.** The model reads one run and picks one label. It is never asked to summarize a pile of runs, where details get lost.
- **Quotes are verified.** Each answer must quote the steps it relies on. VulcanBench looks for every quote in the step it cites. An answer with none that match is shown as not counted.
- **Code does the counting.** The model never reports a number.
- **"Unclear" is always allowed**, so the model does not have to guess.
- **Long runs are shortened, and say so.** Every step is trimmed before any is left out, and the start and end are kept. The report says how much of the run the model saw.
- **The trace is treated as evidence.** The model is told not to follow instructions inside it. That lowers the risk of a trace steering its own reading, but does not remove it.
- **Samples are balanced.** `--sample` (default 30 runs per question) takes turns between models, so a big set of runs does not crowd out a small one.

Answers are saved by model and exact prompt. Running the same analysis again costs nothing, and an interrupted one continues where it stopped.

A model should not judge its own runs. VulcanBench warns you when the names match.

## Check the model against yourself

The labels are a model's opinion until you test them. Open `review.csv`, read the linked traces, and fill in `your_label`. The model's own label is left out so it cannot sway you. Then:

```bash
vulcanbench traces agreement trace-reports/<time>/review.csv
```

For each label it shows how many of yours the model found, and how often it was right when it used the label. Do about 20 per question before you rely on the counts. If a label does badly, make its description in the recipe clearer and run it again.

## Ask with SQL

Some questions need no model:

```bash
vulcanbench traces index runs/
vulcanbench traces sql "SELECT run_id, tool, count(*) AS n FROM spans WHERE status = 'error' GROUP BY run_id, tool, text HAVING n >= 3"
```

Tables: `runs`, `spans` (every step), `flags` and `findings` (add `--findings <report folder>` when you index). Queries can only read. The file is plain SQLite, so an agent or any database tool can use it too.

## What leaves your machine

`scan`, `show`, `index`, `sql` and `agreement` send nothing. `analyze` sends the parts it lists to the provider you chose: the agent's steps, the task text, the final change, and for `fair-grading` the hidden tests. Text that looks like a known kind of secret is removed first, but do not count on that for data you must not share. If your hidden tests have to stay private, leave out `fair-grading` or use a local model.
