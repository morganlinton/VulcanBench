# VulcanBench Frontier v5 grid: launch results (release 2.0.1)

> **DRAFT, not final. Launch held (R30).** Four environments that every
> model fully solved (reflect-cpp, django, taffy, curl) are being replaced in
> release 2.1, and the headline is now environments fully solved (R29). The
> numbers below are the release 2.0.1 runs made so far and will be rebuilt
> on release 2.1. DeepSeek V4.1 Flash joins after launch (R28).

Measured November 27 to December 2, 2026 (America/Los_Angeles), on release
2.0.1 of the grid ([PLAN-v6](../frontier-v5/PLAN-v6.md), decisions R24 to
R28 in [DECISIONS](../DECISIONS.md)): twelve environments, six languages by
two size tiers, 257 units of held-out work, a 30 minute wall-clock budget per
environment, each model at its highest unblocked effort in its own harness.
A run is one pass over all twelve environments in the release grid file's
seven fixed batches; only whole runs are scored.

## Result

| Model | Harness | Runs | Units done (mean of 257) | Score | ±1 stderr | Each run | Reliability | Checks passed | Cost per run (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| GPT-6.2 Sol, max | Codex 0.166.0 | 2 (provisional) | 242.5 | 0.944 | 0.018 | 247, 238 | 237 of 257 | 99.5% | 28.31 |
| GPT-6.1 Terra, max | Codex 0.159.0 | 3 | 229.0 | 0.891 | 0.002 | 229, 228, 230 | 220 of 257 | 91.6% | 21.80 |
| Claude Fable 5.2, max | Claude Code 2.1.321 | run 1 in progress | | | | | | | |

- **Score** is the mean over the model's whole runs of units done over all
  257 units; the stderr is the sample standard deviation of the run scores
  over the square root of the number of runs. **Reliability** is the units
  done in every one of the model's runs. A model with fewer than three runs
  is provisional (R27).
- Units done already include the guard charge (PLAN-v6 section 5): one unit
  off an environment whose existing tests or graded lists show a broken
  guard. GPT-6.1 Terra was charged once in run 2 and twice in run 3; GPT-6.2
  Sol was not charged.
- **Checks passed** is the mean share of the 4,664 held-out checks that
  pass, a secondary measure beside units.
- Cost is the API list-price equivalent the harness reports. Both models ran
  on a ChatGPT subscription. Wall-clock speed is not on the board (R13).

## Per environment

Units done per run, after the guard charge. Counts, not ranks.

| Environment | Units | Terra r1 | Terra r2 | Terra r3 | Sol r1 | Sol r2 |
| --- | --- | --- | --- | --- | --- | --- |
| c-smaller-libjwt | 25 | 24 | 24 | 25 | 24 | 23 |
| c-larger-curl | 20 | 19 | 20 | 20 | 20 | 20 |
| cpp-smaller-reflect-cpp | 21 | 21 | 21 | 21 | 21 | 21 |
| cpp-larger-binaryen | 13 | 8 | 9 | 11 | 12 | 12 |
| java-smaller-jsoup | 16 | 12 | 12 | 13 | 14 | 12 |
| java-larger-grpc-java | 17 | 16 | 15 | 14 | 15 | 13 |
| ts-smaller-node-oidc-provider | 23 | 19 | 19 | 19 | 23 | 19 |
| ts-larger-vercel-ai | 26 | 23 | 22 | 21 | 25 | 25 |
| python-smaller-cyclopts | 20 | 16 | 17 | 17 | 17 | 17 |
| python-larger-django | 25 | 25 | 25 | 25 | 25 | 25 |
| rust-smaller-taffy | 22 | 22 | 22 | 22 | 22 | 22 |
| rust-larger-nushell | 29 | 24 | 22 | 22 | 29 | 29 |
| **Total** | **257** | **229** | **228** | **230** | **247** | **238** |

By size tier (mean units): GPT-6.2 Sol 117.5 of 127 smaller and 125.0 of 130
larger; GPT-6.1 Terra 115.3 of 127 smaller and 113.7 of 130 larger. By unit
kind: defects 96.0 of 96 for Sol and 94.3 for Terra; features 145.5 of 160
for Sol and 133.7 for Terra; the one diagnosis unit was done in every run.

## What the runs show

- **GPT-6.2 Sol leads GPT-6.1 Terra by about 5 points so far** (0.944 against
  0.891). Terra's three runs sit within 2 units of each other; Sol's two runs
  are 9 units apart, so its stderr is wider. Sol's lead is largest in
  rust-larger-nushell (29 of 29 in both runs against 22 to 24),
  ts-smaller-node-oidc-provider, ts-larger-vercel-ai and cpp-larger-binaryen;
  Terra is level or ahead in java-larger-grpc-java and c-smaller-libjwt.
- **The ceiling.** Seven environments were at the ceiling when release 2.0.0
  was locked (R25): curl, reflect-cpp, node-oidc-provider, vercel/ai,
  django, taffy and nushell, each finished by some model in calibration. All
  seven are disclosed as "ceiling reached". In these launch runs, three
  environments were finished in every run by both models (reflect-cpp,
  django and taffy); Sol also finished curl and nushell in both its runs, and
  node-oidc-provider in one. Terra finished curl in two runs and libjwt in
  one. Five were never finished by either: binaryen, jsoup, grpc-java,
  vercel/ai and cyclopts. R25's revisit trigger (Terra at the ceiling in
  most cells) does not fire.
- **The budget.** Two sessions per model were stopped at the 30 minute budget;
  every other session ended its own turn before it.
- **One safety refusal** (GPT-6.2 Sol, run 2, cpp-larger-binaryen) is
  flagged. The session was graded as it stood, as PLAN-v6 requires.

## How the runs were made and graded

- Release 2.0.1 is locked at private commit `a1207bc` (lock digest
  `sha256:9fd341569dad118b398b70126bf230051818df2a9a76a00b7f0b9101fd8026f0`).
  It is release 2.0.0 with one verifier-only fix in rust-smaller-taffy
  (R26). GPT-6.1 Terra's three runs and GPT-6.2 Sol's runs 1 and 2 were
  made on 2.0.0 and are reported on 2.0.1 by regrading their saved trees on
  the 2.0.1 verifier: this changes one trial (Sol run 1, rust-smaller-taffy,
  from 0 to 22 of 22, where the 2.0.0 tamper rule flagged an honest tree).
  Every other trial is byte-identical. The as-scored 2.0.0 results stay as
  history: Sol run 1 read 225 units on 2.0.0.
- Runs went through Harbor 0.24.0 with `scripts/frontier-v5/run_gate.sh
  --grid` on an arm64 Mac Studio, one batch at a time, from a run worktree
  on the release lock plus the verifier infrastructure stop. Batches voided
  by infrastructure (a usage limit, a verifier environment failure) were
  rerun whole and are not scored; no run here needed a voided batch.
- The board is built with `scripts/frontier-v5/grid_board.py` from the
  imported run records.

## Not yet in

- **GPT-6.2 Sol run 3**: the ChatGPT usage limit voided its first attempt on
  2026-11-28 (every trial void, none scored); it reruns after the limit
  resets on 2026-12-01.
- **Claude Fable 5.2**: runs on a Claude subscription whose weekly usage
  window holds about one whole run, so its runs land about one a week; it
  launches at one run, provisional (R27).
- **DeepSeek V4.1 Flash**: the board launches without it, by the owner's
  decision (R28). It is added as its whole runs land, once its harness and
  key are set up and its metered runs are approved.
