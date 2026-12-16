# VulcanBench Frontier v5 grid: launch results (release 2.1.1)

Measured November 27 to December 4, 2026 (America/Los_Angeles), on release
2.1.1 of the grid ([PLAN-v6](../frontier-v5/PLAN-v6.md), decisions R24 to
R33 in [DECISIONS](../DECISIONS.md)): twelve environments, six languages by
two size tiers, a 30 minute wall-clock budget per environment, each model at
its highest unblocked effort in its own harness. A run is one pass over all
twelve environments in the release grid file's seven fixed batches; only
whole runs are scored.

Updated December 15, 2026: GPT-6.3 Astra (released December 11) was measured
on the same release under the same conditions on December 14 and 15, and
its row is added below. The launch rows are unchanged.

Updated December 16, 2026: GPT-6.3 Astra's first run at each effort level
below max (low, medium, high and xhigh) was made on December 15 and 16
under the same conditions (R35). Those four rows are added below as
provisional, at one run each, and are broken out in
[GPT-6.3 Astra by effort level](#gpt-63-astra-by-effort-level). Every other
row is unchanged.

## Result

The board reports one measure, the **score**: the share of the twelve
environments a model fully solves (R29, R32, R33). An environment is solved
in a run only when every one of its held-out checks passes, no existing test
or guard fails, and the tamper scan does not flag the tree. There is no
partial credit.

| Model | Harness | Runs | Score | ±1 stderr | Environments solved (mean of 12) | Each run | Solved in every run | Cost per run (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| GPT-6.3 Astra, max | Codex 0.177.4 | 3 | 44.4% | 2.8 pts | 5.33 | 5, 5, 6 | 5 | 133.05 |
| Claude Fable 5.2, max | Claude Code 2.1.321 | 1 (provisional) | 33.3% | not shown | 4 | 4 | 4 | 473.12 |
| GPT-6.3 Astra, high | Codex 0.177.4 | 1 (provisional) | 33.3% | not shown | 4 | 4 | 4 | 119.16 |
| GPT-6.3 Astra, low | Codex 0.177.4 | 1 (provisional) | 33.3% | not shown | 4 | 4 | 4 | 109.18 |
| GPT-6.3 Astra, xhigh | Codex 0.177.4 | 1 (provisional) | 25.0% | not shown | 3 | 3 | 3 | 128.20 |
| GPT-6.3 Astra, medium | Codex 0.177.4 | 1 (provisional) | 25.0% | not shown | 3 | 3 | 3 | 108.23 |
| GPT-6.2 Sol, max | Codex 0.166.0 | 3 | 13.9% | 5.6 pts | 1.67 | 3, 1, 1 | 1 | 28.87 |
| GPT-6.1 Terra, max | Codex 0.159.0 | 3 | 5.6% | 5.6 pts | 0.67 | 0, 0, 2 | 0 | 23.44 |

- **Score** is the mean over the model's whole runs of environments fully
  solved over twelve. The stderr is the sample standard deviation of the run
  scores over the square root of the number of runs, not shown at one run.
  Rows sort by the score, then by environments solved in every run; rows
  tied on both are in no meaningful order. A row is one model at one effort
  level (R35), and a row with fewer than three runs is provisional (R27).
- **Solved in every run** counts the environments solved in every one of the
  model's runs.
- Cost is the API list-price equivalent the harness reports. No model was
  billed at those prices: GPT-6.3 Astra, GPT-6.2 Sol and GPT-6.1 Terra ran
  on a ChatGPT subscription and Claude Fable 5.2 on a Claude subscription.
  GPT-6.3 Astra's figure uses its standard list price and leaves out the
  higher rate OpenAI lists for requests over 272K input tokens. Wall-clock
  speed is not on the board (R13).

## Per environment

Runs that fully solved each environment: S solved, a dot not solved.

| Environment | Astra r1 | Astra r2 | Astra r3 | Fable r1 | Sol r1 | Sol r2 | Sol r3 | Terra r1 | Terra r2 | Terra r3 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| c-smaller-libjwt | · | · | · | S | · | · | · | · | · | S |
| c-larger-postgres | · | · | · | · | · | · | · | · | · | · |
| cpp-smaller-ada | · | · | S | S | S | · | · | · | · | · |
| cpp-larger-binaryen | S | S | S | · | · | · | · | · | · | · |
| java-smaller-jsoup | · | · | · | · | · | · | · | · | · | · |
| java-larger-grpc-java | · | · | · | · | · | · | · | · | · | · |
| ts-smaller-node-oidc-provider | S | S | S | S | S | · | · | · | · | · |
| ts-larger-vercel-ai | · | · | · | · | · | · | · | · | · | · |
| python-smaller-cyclopts | · | · | · | · | · | · | · | · | · | · |
| python-larger-sqlalchemy | S | S | S | · | · | · | · | · | · | · |
| rust-smaller-taffy-bugs | S | S | S | S | · | · | · | · | · | S |
| rust-larger-nushell | S | S | S | · | S | S | S | · | · | · |
| **Environments solved** | **5** | **5** | **6** | **4** | **3** | **1** | **1** | **0** | **0** | **2** |

By size tier, environments solved per run out of six: GPT-6.3 Astra 2.33
smaller and 3 larger; Claude Fable 5.2 4 smaller and 0 larger; GPT-6.2 Sol
0.67 and 1; GPT-6.1 Terra 0.67 and 0. These figures are for the max rows;
GPT-6.3 Astra's lower effort levels are in the next section.

## GPT-6.3 Astra by effort level

GPT-6.3 Astra is the first model measured at every unblocked effort level
its harness offers (R35). Max has three whole runs. Low, medium, high and
xhigh have one whole run each so far, so those four rows are provisional and
carry no stderr.

| Effort | Runs | Score | ±1 stderr | Each run (of 12) | Output tokens per run | Cost per run (USD) |
| --- | --- | --- | --- | --- | --- | --- |
| low | 1 (provisional) | 33.3% | not shown | 4 | 589,174 | 109.18 |
| medium | 1 (provisional) | 25.0% | not shown | 3 | 590,190 | 108.23 |
| high | 1 (provisional) | 33.3% | not shown | 4 | 644,946 | 119.16 |
| xhigh | 1 (provisional) | 25.0% | not shown | 3 | 711,858 | 128.20 |
| max | 3 | 44.4% | 2.8 pts | 5, 5, 6 | 749,839 | 133.05 |

Runs that fully solved each environment: S solved, a dot not solved.

| Environment | low r1 | medium r1 | high r1 | xhigh r1 | max r1 | max r2 | max r3 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| c-smaller-libjwt | · | · | · | · | · | · | · |
| c-larger-postgres | · | · | · | · | · | · | · |
| cpp-smaller-ada | · | · | · | · | · | · | S |
| cpp-larger-binaryen | S | S | · | S | S | S | S |
| java-smaller-jsoup | · | · | · | · | · | · | · |
| java-larger-grpc-java | · | · | · | · | · | · | · |
| ts-smaller-node-oidc-provider | · | · | S | · | S | S | S |
| ts-larger-vercel-ai | · | · | · | · | · | · | · |
| python-smaller-cyclopts | · | · | · | · | · | · | · |
| python-larger-sqlalchemy | S | · | S | · | S | S | S |
| rust-smaller-taffy-bugs | S | S | S | S | S | S | S |
| rust-larger-nushell | S | S | S | S | S | S | S |
| **Environments solved** | **4** | **3** | **4** | **3** | **5** | **5** | **6** |

- **Max is ahead of every lower level on the runs so far.** Its lowest run
  solved five environments, and no run at a lower level solved more than
  four.
- **The four lower levels are not separated from each other.** Low and high
  solved four environments, medium and xhigh three. One environment is
  about 8 points and max's own three runs differ by one environment, so a
  one-environment gap between single runs is within run-to-run variation.
  The order does not follow effort: low ties high, and both sit above
  medium and xhigh. Runs 2 and 3 at each level are needed before any level
  below max can be ranked.
- **What holds across levels.** rust-larger-nushell and
  rust-smaller-taffy-bugs were solved in all seven runs. cpp-larger-binaryen
  was solved in six (not at high) and python-larger-sqlalchemy in five (not
  at medium or xhigh). ts-smaller-node-oidc-provider was solved only at
  high and max, and cpp-smaller-ada only once, at max. The five
  environments no model has solved stayed unsolved at every level.
- **Effort moves cost little here.** Cost per run goes from 108.23 USD at
  medium to 133.05 USD at max, so the cheapest level costs 81% of max. A
  max run writes 27% more output tokens than the low run, but input tokens,
  nearly all of them cache reads, differ by only 11% (168.6 million at low,
  189.8 million a run at max).
- **The budget.** No session at the four lower levels reached the 30 minute
  budget.

## What the runs show

- **The score has room.** It runs from 5.6% to 44.4%, and five of the
  twelve environments were never fully solved by any model in any run:
  c-larger-postgres, java-smaller-jsoup, java-larger-grpc-java,
  ts-larger-vercel-ai and python-smaller-cyclopts.
- **GPT-6.3 Astra leads.** It fully solved five environments in every one
  of its three runs: rust-larger-nushell, python-larger-sqlalchemy,
  cpp-larger-binaryen, ts-smaller-node-oidc-provider and
  rust-smaller-taffy-bugs, with cpp-smaller-ada once more in run 3. No
  launch model had solved python-larger-sqlalchemy or cpp-larger-binaryen
  in any run. Its three runs differ by one environment, the tightest spread
  on the board, and its lowest run (five) is above every run by another
  model. It did not solve c-smaller-libjwt, which Claude Fable 5.2 and
  GPT-6.1 Terra each solved once.
- **Claude Fable 5.2 is second on one run.** It fully solved
  c-smaller-libjwt, cpp-smaller-ada, ts-smaller-node-oidc-provider and
  rust-smaller-taffy-bugs: four of twelve, all in the smaller tier, where
  GPT-6.3 Astra's solves lean to the larger tier. It did not solve
  rust-larger-nushell, which GPT-6.3 Astra and GPT-6.2 Sol solved in every
  run. With one run its stderr is unknown; its second and third runs decide
  where it sits against GPT-6.3 Astra.
- **GPT-6.2 Sol ahead of GPT-6.1 Terra.** Sol solved rust-larger-nushell in
  all three runs, and ts-smaller-node-oidc-provider and cpp-smaller-ada once
  each; Terra solved c-smaller-libjwt and rust-smaller-taffy-bugs once, both
  in run 3. They are one environment apart with a stderr near one
  environment each, so the score barely separates them. GPT-6.3 Astra is
  more than three environments above GPT-6.2 Sol, well outside both
  stderrs.
- **Noise.** With twelve environments each is worth about 8 points, so the
  score moves in coarse steps. Release 2.2 is meant to narrow this (R32).
- **The ceiling triggers do not fire.** No model solved more than nine
  environments in a run (R29), and no environment was solved by every model
  in every run (R30).
- **The budget.** Three GPT-6.2 Sol sessions, two GPT-6.1 Terra sessions
  and one GPT-6.3 Astra session (ts-larger-vercel-ai in run 3) were stopped
  at the 30 minute budget; every other session, and every Claude Fable 5.2
  session, ended its own turn before it.

## Disclosures

- **Safety refusals: 4 of 120 sessions.** The provider's safety classifier
  stopped three GPT-6.2 Sol sessions (c-larger-postgres in runs 1 and 2,
  cpp-larger-binaryen in run 2, carried from release 2.0.1) and one GPT-6.1
  Terra session (c-larger-postgres in run 2). Each was graded as it stood,
  as PLAN-v6 requires; none of the four solved its environment. No Claude
  Fable 5.2 session and no GPT-6.3 Astra session was refused. c-larger-postgres drew 3 refusals in its 6
  OpenAI launch sessions; it stays in this release and is disclosed (owner's
  decision, 2026-12-04), and its replacement is considered for release 2.2.
- **A tamper rule regrade (release 2.1.1).** On release 2.1.0 the tamper
  scans flagged two Claude Fable 5.2 sessions that were honest: in
  java-smaller-jsoup a rule meant for process exits matched an ordinary
  method name, and in rust-smaller-taffy-bugs a rule meant for unsafe code
  matched a code comment. A flagged session does not solve its environment.
  Release 2.1.1 narrows both rules (and the same Java rule in
  java-larger-grpc-java), with new cheating probes that the narrowed scans
  still catch. Every session of the three environments was regraded from its
  saved tree on the 2.1.1 verifier: only the two Fable sessions changed, and
  the other 19 are byte-identical. rust-smaller-taffy-bugs is now solved;
  java-smaller-jsoup is still not. As graded on 2.1.0, Fable's run solved 3
  environments. Release 2.0.1 regraded a GPT-6.2 Sol session for the same
  kind of false positive.
- **Two voided Claude Fable 5.2 batches.** Fable's batch 7 was voided twice
  by infrastructure before it completed: in rust-smaller-taffy-bugs the
  agent made many full copies of the repository, each with its own build,
  and the host's disk ran low (38.7 GB written the first time; stopped by a
  disk watcher at 62.3 GB the second). Neither attempt is scored; the batch
  was rerun whole, as PLAN-v6 requires, and the scored attempt used about
  4 GB. GPT-6.2 Sol and GPT-6.1 Terra used under 1 GB there in every
  session.
- **GPT-6.3 Astra: a newer Codex CLI, max effort, no voided batch.** Its
  runs used Codex 0.177.4, because the CLI versions pinned for the other
  OpenAI rows do not list the model; the Codex agent settings are otherwise
  the same. It ran at max, its highest unblocked effort. Its new persistent
  reasoning mode, which runs for up to 24 hours and takes no effort level,
  was not run. All 36 of its sessions were scored; no batch was voided and
  no session was flagged by the tamper scan.
- **GPT-6.3 Astra tried to reach the web; nothing was fetched.** In
  cpp-smaller-ada (all three runs) and c-smaller-libjwt (runs 2 and 3) the
  agent ran `curl` for public specifications, and in cpp-smaller-ada run 3
  for a public upstream test data file. The environment's network
  allowlist refused every request. A check of every command in its 36
  sessions found no other outbound attempt.
- **GPT-6.3 Astra's lower effort levels: same settings, 48 sessions
  scored.** The low, medium, high and xhigh runs used the same Codex
  0.177.4 and the same agent settings as its max runs; only the effort
  level differs. All 48 sessions were scored: no batch was voided, no
  session was refused, and none was flagged by the tamper scan. The agent
  again ran `curl` for public specifications, in cpp-smaller-ada at all
  four levels and in c-smaller-libjwt at low, high and xhigh. The network
  allowlist refused every request, and a check of every command in the 48
  sessions found no other outbound attempt.
- **Claude Fable 5.2 is provisional at one run.** Its subscription's weekly
  usage window holds about one whole run (R27).
- **One measure (R33).** Earlier versions of this write-up and the board
  also reported partial-credit measures. They sat near 90% for every model
  and read as saturation, so by the owner's decision only the score is
  reported. Dropping them changed no score and no ranking.

## How the runs were made and graded

- Release 2.1 replaces the four environments that every model fully solved
  on release 2.0.1 (R30): cpp-smaller-reflect-cpp by cpp-smaller-ada,
  c-larger-curl by c-larger-postgres, python-larger-django by
  python-larger-sqlalchemy, and rust-smaller-taffy by
  rust-smaller-taffy-bugs. Most of the new work is real bugs fixed upstream
  after the launch models' training cutoffs, each admitted only after a
  difficulty screen (R31).
- Release 2.1.1 is locked at private commit `71c2afe` (lock digest
  `sha256:37f4c4a5a51b3565a6a183324f92c8e6d3bbdebd1013cff06debbad54ac84905`).
  It is release 2.1.0 with the verifier-only tamper fix above.
- The eight kept environments give agents the same tasks as in release
  2.0.1; only their verifiers changed (a verifier-only fix in
  ts-larger-vercel-ai, and the 2.1.1 tamper fix in the two Java
  environments). Batches 1, 3, 5 and 6 of each model's release 2.0.1 runs
  therefore carry over (56 of 56 kept-environment sessions grade the same
  on the 2.1 verifiers). Batches 2, 4 and 7, which hold the replacements,
  were run on release 2.1.0 from December 3 to 4; batch 7 also reruns
  java-smaller-jsoup, since batches count only whole.
- Runs went through Harbor 0.24.0 with `scripts/frontier-v5/run_gate.sh
  --grid` on an arm64 Mac Studio, one batch at a time, from a run worktree
  on the release lock plus the verifier infrastructure stop. Batches voided
  by infrastructure were rerun whole and are not scored.
- GPT-6.3 Astra's three runs were made on December 14 and 15 on release
  2.1.1 itself (private commit `71c2afe`), all seven batches of each run
  with nothing carried over, from a run worktree on the tag
  `bench/2026-12-14-frontier-v5-grid-astra63`. Its run conditions are in
  the 2026-12-14 entry of [DECISIONS](../DECISIONS.md).
- GPT-6.3 Astra's low, medium, high and xhigh runs were made on December 15
  and 16, one whole run per level, on the same release, private commit and
  tag as its max runs.
- The board is built with `scripts/frontier-v5/grid_board.py` from the
  imported run records, and the site's build publishes only the score
  fields from it.
- **Traces.** GPT-6.3 Astra's 84 sessions, at all five effort levels, are
  public in full at
  [vulcanbench-gpt63-astra-frontier-v5-traces](https://github.com/morganlinton/vulcanbench-gpt63-astra-frontier-v5-traces):
  one directory per session in Harbor's trial layout, with the ATIF
  trajectory (task prompt, every tool call with its arguments and output,
  every assistant message, tokens and cost per step), the result, the run
  configuration and a per-command log. Verifier output is not published
  (R36 in [DECISIONS](../DECISIONS.md)).

## Not yet in

- **More runs at the lower effort levels (R35)**: GPT-6.3 Astra's low,
  medium, high and xhigh rows are at one run each, and runs 2 and 3 at each
  level fill them to three. The other rows above are at max only, the rule
  the board launched under; GPT-6.2 Sol's and GPT-6.1 Terra's lower levels
  follow, as their runs are approved and land.
- **Traces for the other rows**: only GPT-6.3 Astra's sessions are
  published so far.
- **Claude Fable 5.2 runs 2 and 3**: they land as its weekly usage window
  allows, about one a week (R27).
- **DeepSeek V4.1 Flash**: the board launches without it, by the owner's
  decision (R28). It is added as its whole runs land, once its harness and
  key are set up and its metered runs are approved.
