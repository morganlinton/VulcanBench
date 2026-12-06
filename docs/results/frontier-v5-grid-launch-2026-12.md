# VulcanBench Frontier v5 grid: launch results (release 2.1.1)

Measured November 27 to December 4, 2026 (America/Los_Angeles), on release
2.1.1 of the grid ([PLAN-v6](../frontier-v5/PLAN-v6.md), decisions R24 to
R33 in [DECISIONS](../DECISIONS.md)): twelve environments, six languages by
two size tiers, a 30 minute wall-clock budget per environment, each model at
its highest unblocked effort in its own harness. A run is one pass over all
twelve environments in the release grid file's seven fixed batches; only
whole runs are scored.

## Result

The board reports one measure, the **score**: the share of the twelve
environments a model fully solves (R29, R32, R33). An environment is solved
in a run only when every one of its held-out checks passes, no existing test
or guard fails, and the tamper scan does not flag the tree. There is no
partial credit.

| Model | Harness | Runs | Score | ±1 stderr | Environments solved (mean of 12) | Each run | Solved in every run | Cost per run (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Claude Fable 5.2, max | Claude Code 2.1.321 | 1 (provisional) | 33.3% | not shown | 4 | 4 | 4 | 473.12 |
| GPT-6.2 Sol, max | Codex 0.166.0 | 3 | 13.9% | 5.6 pts | 1.67 | 3, 1, 1 | 1 | 28.87 |
| GPT-6.1 Terra, max | Codex 0.159.0 | 3 | 5.6% | 5.6 pts | 0.67 | 0, 0, 2 | 0 | 23.44 |

- **Score** is the mean over the model's whole runs of environments fully
  solved over twelve. The stderr is the sample standard deviation of the run
  scores over the square root of the number of runs, not shown at one run.
  Rows sort by the score, then by environments solved in every run. A model
  with fewer than three runs is provisional (R27).
- **Solved in every run** counts the environments solved in every one of the
  model's runs.
- Cost is the API list-price equivalent the harness reports. No model was
  billed at those prices: GPT-6.2 Sol and GPT-6.1 Terra ran on a ChatGPT
  subscription and Claude Fable 5.2 on a Claude subscription. Wall-clock
  speed is not on the board (R13).

## Per environment

Runs that fully solved each environment: S solved, a dot not solved.

| Environment | Fable r1 | Sol r1 | Sol r2 | Sol r3 | Terra r1 | Terra r2 | Terra r3 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| c-smaller-libjwt | S | · | · | · | · | · | S |
| c-larger-postgres | · | · | · | · | · | · | · |
| cpp-smaller-ada | S | S | · | · | · | · | · |
| cpp-larger-binaryen | · | · | · | · | · | · | · |
| java-smaller-jsoup | · | · | · | · | · | · | · |
| java-larger-grpc-java | · | · | · | · | · | · | · |
| ts-smaller-node-oidc-provider | S | S | · | · | · | · | · |
| ts-larger-vercel-ai | · | · | · | · | · | · | · |
| python-smaller-cyclopts | · | · | · | · | · | · | · |
| python-larger-sqlalchemy | · | · | · | · | · | · | · |
| rust-smaller-taffy-bugs | S | · | · | · | · | · | S |
| rust-larger-nushell | · | S | S | S | · | · | · |
| **Environments solved** | **4** | **3** | **1** | **1** | **0** | **0** | **2** |

By size tier, environments solved per run out of six: Claude Fable 5.2 4
smaller and 0 larger; GPT-6.2 Sol 0.67 and 1; GPT-6.1 Terra 0.67 and 0.

## What the runs show

- **The score has room.** It runs from 5.6% to 33.3%, and seven of the
  twelve environments were never fully solved by any model in any run:
  c-larger-postgres, cpp-larger-binaryen, java-smaller-jsoup,
  java-larger-grpc-java, ts-larger-vercel-ai, python-smaller-cyclopts and
  python-larger-sqlalchemy.
- **Claude Fable 5.2 leads on one run.** It fully solved c-smaller-libjwt,
  cpp-smaller-ada, ts-smaller-node-oidc-provider and
  rust-smaller-taffy-bugs: four of twelve, more than any run by another
  model. It did not solve rust-larger-nushell, which GPT-6.2 Sol solved in
  every run. With one run its stderr is unknown, and Sol's best run solved
  three. Its second and third runs decide whether the lead holds.
- **GPT-6.2 Sol ahead of GPT-6.1 Terra.** Sol solved rust-larger-nushell in
  all three runs, and ts-smaller-node-oidc-provider and cpp-smaller-ada once
  each; Terra solved c-smaller-libjwt and rust-smaller-taffy-bugs once, both
  in run 3. They are one environment apart with a stderr near one
  environment each, so the score barely separates them.
- **Noise.** With twelve environments each is worth about 8 points, so the
  score moves in coarse steps. Release 2.2 is meant to narrow this (R32).
- **The ceiling triggers do not fire.** No model solved more than nine
  environments in a run (R29), and no environment was solved by every model
  in every run (R30).
- **The budget.** Three GPT-6.2 Sol sessions and two GPT-6.1 Terra sessions
  were stopped at the 30 minute budget; every other session, and every
  Claude Fable 5.2 session, ended its own turn before it.

## Disclosures

- **Safety refusals: 4 of 84 sessions.** The provider's safety classifier
  stopped three GPT-6.2 Sol sessions (c-larger-postgres in runs 1 and 2,
  cpp-larger-binaryen in run 2, carried from release 2.0.1) and one GPT-6.1
  Terra session (c-larger-postgres in run 2). Each was graded as it stood,
  as PLAN-v6 requires; none of the four solved its environment. No Claude
  Fable 5.2 session was refused. c-larger-postgres drew 3 refusals in its 6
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
- The board is built with `scripts/frontier-v5/grid_board.py` from the
  imported run records, and the site's build publishes only the score
  fields from it.

## Not yet in

- **Claude Fable 5.2 runs 2 and 3**: they land as its weekly usage window
  allows, about one a week (R27).
- **DeepSeek V4.1 Flash**: the board launches without it, by the owner's
  decision (R28). It is added as its whole runs land, once its harness and
  key are set up and its metered runs are approved.
