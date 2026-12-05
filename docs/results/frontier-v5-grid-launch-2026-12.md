# VulcanBench Frontier v5 grid: launch results (release 2.1.1)

> **DRAFT, not final.** Numbers are checked against the run records but not
> yet published. Claude Fable 5.2 has one run and is provisional (R27).
> DeepSeek V4.1 Flash joins after launch (R28).

Measured November 27 to December 4, 2026 (America/Los_Angeles), on release
2.1.1 of the grid ([PLAN-v6](../frontier-v5/PLAN-v6.md), decisions R24 to
R32 in [DECISIONS](../DECISIONS.md)): twelve environments, six languages by
two size tiers, 246 units of held-out work, a 30 minute wall-clock budget per
environment, each model at its highest unblocked effort in its own harness.
A run is one pass over all twelve environments in the release grid file's
seven fixed batches; only whole runs are scored.

## Result

The headline is **environments fully solved** (R29, confirmed for this
release by R32): an environment counts only when every one of its units is
done. Units done is the second measure.

| Model | Harness | Runs | Fully solved (mean of 12) | Score | ±1 stderr | Each run | Solved in every run | Units done (mean of 246) | Units | ±1 stderr | Each run | Done in every run | Checks passed | Cost per run (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Claude Fable 5.2, max | Claude Code 2.1.321 | 1 (provisional) | 4 | 33.3% | not shown | 4 | 4 | 221 | 89.8% | not shown | 221 | 221 | 94.4% | 473.12 |
| GPT-6.2 Sol, max | Codex 0.166.0 | 3 | 1.67 | 13.9% | 5.6 pts | 3, 1, 1 | 1 | 224.67 | 91.3% | 0.9 pts | 227, 220, 227 | 215 | 99.0% | 28.87 |
| GPT-6.1 Terra, max | Codex 0.159.0 | 3 | 0.67 | 5.6% | 5.6 pts | 0, 0, 2 | 0 | 207.67 | 84.4% | 0.3 pts | 207, 207, 209 | 194 | 90.1% | 23.44 |

- **Score** is the mean over the model's whole runs of environments fully
  solved over twelve. An environment is solved in a run when every one of
  its units is done after the guard charge, so a guard charge or a tamper
  flag means not solved. The stderr is the sample standard deviation of the
  run scores over the square root of the number of runs, not shown at one
  run. Rows sort by the score, then by units. A model with fewer than three
  runs is provisional (R27).
- **Units** is the mean share of the 246 units done, with its stderr
  computed the same way. **Done in every run** counts the units done in
  every one of the model's runs.
- Units done include the guard charge (PLAN-v6 section 5): one unit off an
  environment whose existing tests or graded lists show a broken guard.
  GPT-6.1 Terra was charged in run 3 (ts-larger-vercel-ai); no other run
  was charged.
- **Checks passed** is the mean share of the 4,425 held-out checks that
  pass, a third measure.
- Cost is the API list-price equivalent the harness reports. No model was
  billed at those prices: GPT-6.2 Sol and GPT-6.1 Terra ran on a ChatGPT
  subscription and Claude Fable 5.2 on a Claude subscription. Wall-clock
  speed is not on the board (R13).

## Per environment

Units done per run, after the guard charge. Counts, not ranks.

| Environment | Units | Fable r1 | Sol r1 | Sol r2 | Sol r3 | Terra r1 | Terra r2 | Terra r3 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| c-smaller-libjwt | 25 | 25 | 24 | 23 | 23 | 24 | 24 | 25 |
| c-larger-postgres | 26 | 23 | 19 | 21 | 24 | 22 | 23 | 24 |
| cpp-smaller-ada | 6 | 6 | 6 | 5 | 5 | 2 | 4 | 3 |
| cpp-larger-binaryen | 13 | 10 | 12 | 12 | 12 | 8 | 9 | 11 |
| java-smaller-jsoup | 16 | 10 | 14 | 13 | 14 | 13 | 13 | 12 |
| java-larger-grpc-java | 17 | 16 | 15 | 13 | 15 | 16 | 15 | 14 |
| ts-smaller-node-oidc-provider | 23 | 23 | 23 | 19 | 19 | 19 | 19 | 19 |
| ts-larger-vercel-ai | 26 | 24 | 25 | 25 | 25 | 23 | 22 | 21 |
| python-smaller-cyclopts | 20 | 18 | 17 | 17 | 18 | 16 | 17 | 17 |
| python-larger-sqlalchemy | 18 | 17 | 17 | 17 | 17 | 15 | 14 | 14 |
| rust-smaller-taffy-bugs | 27 | 27 | 26 | 26 | 26 | 25 | 25 | 27 |
| rust-larger-nushell | 29 | 22 | 29 | 29 | 29 | 24 | 22 | 22 |
| **Total** | **246** | **221** | **227** | **220** | **227** | **207** | **207** | **209** |
| **Environments fully solved** | **12** | **4** | **3** | **1** | **1** | **0** | **0** | **2** |

By size tier (mean units): Claude Fable 5.2 109 of 117 smaller and 112 of
129 larger; GPT-6.2 Sol 106.0 and 118.7; GPT-6.1 Terra 101.3 and 106.3. By
unit kind: defects 109 of 110 for Fable, 108.0 for Sol and 104.3 for Terra;
features 89 of 110, 95.3 and 80.3; diagnosis 23 of 26, 21.3 and 23.0.

## What the runs show

- **The headline has room.** The solved share runs from 5.6% to 33.3%, and
  seven of the twelve environments were never fully solved by any model in
  any run: c-larger-postgres, cpp-larger-binaryen, java-smaller-jsoup,
  java-larger-grpc-java, ts-larger-vercel-ai, python-smaller-cyclopts and
  python-larger-sqlalchemy. Units, by contrast, sit between 84% and 92% for
  every model, which is why they are the second measure (R32).
- **Claude Fable 5.2 leads on one run.** It fully solved c-smaller-libjwt,
  cpp-smaller-ada, ts-smaller-node-oidc-provider and
  rust-smaller-taffy-bugs: four of twelve, more than any run by another
  model. It does slightly fewer units than GPT-6.2 Sol (221 against a mean
  of 224.7), mostly in rust-larger-nushell (22 of 29, where Sol did 29 in
  every run) and java-smaller-jsoup. With one run its stderr is unknown, and
  Sol's best run solved three. Its second and third runs decide whether the
  lead holds.
- **GPT-6.2 Sol ahead of GPT-6.1 Terra.** Sol solved rust-larger-nushell in
  all three runs, and ts-smaller-node-oidc-provider and cpp-smaller-ada once
  each; Terra solved c-smaller-libjwt and rust-smaller-taffy-bugs once, both
  in run 3. On the headline they are one environment apart with a stderr
  near one environment each, so the strict count barely separates them;
  units separate them clearly (17 units, about 7 standard errors).
- **Noise.** With twelve environments each is worth about 8 points, so the
  headline moves in coarse steps. Release 2.2 is meant to narrow this
  (R32).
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
  as PLAN-v6 requires: 19, 21, 12 and 23 units. No Claude Fable 5.2 session
  was refused. c-larger-postgres drew 3 refusals in its 6 OpenAI launch
  sessions; it stays in this release and is disclosed (owner's decision,
  2026-12-04), and its replacement is considered for release 2.2.
- **A tamper rule regrade (release 2.1.1).** On release 2.1.0 the tamper
  scans flagged two Claude Fable 5.2 sessions that were honest: in
  java-smaller-jsoup a rule meant for process exits matched an ordinary
  method name, and in rust-smaller-taffy-bugs a rule meant for unsafe code
  matched a code comment. A flagged session scores 0. Release 2.1.1 narrows
  both rules (and the same Java rule in java-larger-grpc-java), with new
  cheating probes that the narrowed scans still score 0. Every session of
  the three environments was regraded from its saved tree on the 2.1.1
  verifier: only the two Fable sessions changed (to 10 of 16 and 27 of 27);
  the other 19 are byte-identical. As graded on 2.1.0, Fable's run read 184
  units and 3 environments solved. Release 2.0.1 regraded a GPT-6.2 Sol
  session for the same kind of false positive.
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

## How the runs were made and graded

- Release 2.1 replaces the four environments that every model fully solved
  on release 2.0.1 (R30): cpp-smaller-reflect-cpp by cpp-smaller-ada,
  c-larger-curl by c-larger-postgres, python-larger-django by
  python-larger-sqlalchemy, and rust-smaller-taffy by
  rust-smaller-taffy-bugs. Most replacement units are real bugs fixed
  upstream after the launch models' training cutoffs, each admitted only
  after a difficulty screen (R31).
- Release 2.1.1 is locked at private commit `71c2afe` (lock digest
  `sha256:37f4c4a5a51b3565a6a183324f92c8e6d3bbdebd1013cff06debbad54ac84905`).
  It is release 2.1.0 with the verifier-only tamper fix above.
- The eight kept environments give agents the same tasks as in release
  2.0.1; only their verifiers changed (a verifier-only fix in
  ts-larger-vercel-ai, and the 2.1.1 tamper fix in the two Java
  environments). Batches 1, 3, 5 and 6 of each model's release 2.0.1 runs
  therefore carry over (56 of 56 kept-environment sessions grade the same
  on the 2.1 verifiers). Batches 2,
  4 and 7, which hold the replacements, were run on release 2.1.0 from
  December 3 to 4; batch 7 also reruns java-smaller-jsoup, since batches
  count only whole.
- Runs went through Harbor 0.24.0 with `scripts/frontier-v5/run_gate.sh
  --grid` on an arm64 Mac Studio, one batch at a time, from a run worktree
  on the release lock plus the verifier infrastructure stop. Batches voided
  by infrastructure were rerun whole and are not scored.
- The board is built with `scripts/frontier-v5/grid_board.py` from the
  imported run records.

## Not yet in

- **Claude Fable 5.2 runs 2 and 3**: they land as its weekly usage window
  allows, about one a week (R27).
- **DeepSeek V4.1 Flash**: the board launches without it, by the owner's
  decision (R28). It is added as its whole runs land, once its harness and
  key are set up and its metered runs are approved.
