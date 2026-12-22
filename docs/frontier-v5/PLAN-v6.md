# VulcanBench Frontier v5: composition v6, the grid

Planning baseline: November 21, 2026, America/Los_Angeles.
Status: **frozen on 2026-11-28** by `docs/frontier-v5/FREEZE-v6.json` with
the machine-readable `plan-v6.json`. The owner adopted the pivot and its
framing in chat on 2026-11-21 (docs/DECISIONS.md, R10 to R14), chose the
floor-plus-anchors design and the repos on 2026-11-23, and asked the lead to
decide the rest; those decisions are recorded in docs/DECISIONS.md
(2026-11-23 to 2026-11-29, R15 to R27). Release 2.0.1 is locked by
`tasks/frontier-v5-grid/suite.lock.json`, with seven environments at the
ceiling by the owner's decisions (R25 and R26, section 6); it replaced
release 2.0.0 for the launch with a verifier-only fix in one environment
(R26, section 7). A model may appear on the launch board with fewer than
three whole runs, labelled provisional (R27, sections 4 and 5). `PLAN.md` to
`PLAN-v5.md` and their freezes are not edited. Composition changes after
this need a new plan with its own freeze.

## 1. Why the grid

A Frontier v5 run under PLAN-v5 gives one pass or fail per 25 minutes of
agent time: 18 attempts took 8.5 hours on one model at one effort and left a
pass-rate interval of 9.7% to 53.5%
([measurement](../results/frontier-v5-r1-sol62-max-2026-11.md)). Stable
numbers then need three attempts per task, several effort levels and serial
runs. The grid changes the unit of work so that one model run of about three
and a half hours on one machine produces 257 graded units:

- run time is a design input (a fixed budget), not an outcome;
- each agent session is graded on many independent units;
- an open-ended score ("how much got done") needs no difficulty band;
- setup is paid once per environment, not once per task.

What stays: held-out tests, tamper scans, `n=` and ±1 stderr on every
number, pinned repos, private gold, native harnesses, web search and apps
off.

## 2. The grid

Six languages by two repo sizes: twelve environments.

| Cell | Language | Tier | Repo | Size (lines) |
| --- | --- | --- | --- | ---: |
| `c-smaller-libjwt` | C | smaller | libjwt | 17,971 (a) |
| `c-larger-curl` | C | larger | curl | 149,008 |
| `cpp-smaller-reflect-cpp` | C++ | smaller | reflect-cpp | 30,609 (a, c) |
| `cpp-larger-binaryen` | C++ | larger | binaryen | 154,142 (b) |
| `java-smaller-jsoup` | Java | smaller | jsoup | 18,278 (b) |
| `java-larger-grpc-java` | Java | larger | grpc-java | 107,919 |
| `ts-smaller-node-oidc-provider` | JavaScript | smaller | node-oidc-provider | 14,593 (a) |
| `ts-larger-vercel-ai` | TypeScript | larger | vercel/ai | 260,171 |
| `python-smaller-cyclopts` | Python | smaller | cyclopts | 14,538 (a) |
| `python-larger-django` | Python | larger | django | 115,415 |
| `rust-smaller-taffy` | Rust | smaller | taffy | 19,796 (a) |
| `rust-larger-nushell` | Rust | larger | nushell | 283,197 (a) |

- **Size** is lines of first-party source in the cell's languages: the
  "Code" column of `scc` (blank and comment lines excluded), summed over the
  repo's source directories, with tests, vendored code, generated code,
  examples, benchmarks and docs excluded by path. Measured on 2026-11-21 to
  2026-11-25 with scc 4.1.0. (a) Counted at the pin by a script that
  reproduces scc's Code column, on a machine where scc was not installed.
  (b) Measured at a commit within five months of the environment's pin
  rather than at the pin itself. (c) Without 7,196 lines of generated
  headers; 37,805 with them.
- **Language:** the TypeScript row's smaller cell is plain JavaScript; the
  row is JavaScript and TypeScript, as the release grid file's language
  `javascript` says for both cells.
- **Tiers:** smaller is under 40,000 lines, larger is over 90,000 lines.
  Under the rule every repo clears its threshold by at least 9,000 lines
  (reflect-cpp at the top of the smaller tier, grpc-java at the bottom of
  the larger), and reflect-cpp stays under 40,000 even with its generated
  headers counted, so the approximations marked above cannot move a cell. A
  repo between the two thresholds is not used.
- **The repo per cell** is one that offered a large upstream feature to
  serve as an anchor (section 3) with enough small fixes around it. The six
  release 1 repos and the six release 2 candidate repos were the seeds; the
  owner moved four cells to other repos on 2026-11-23 (nushell, mpmath,
  OpenCC, and pkgconf, newly sourced from 38 measured C repos). On
  2026-11-25 the lead moved all five smaller-tier cells that a calibration
  model had finished to new repos, because none of them held a large recent
  feature with upstream tests to add as an anchor: pkgconf to libjwt,
  OpenCC to reflect-cpp, hono to node-oidc-provider, mpmath to cyclopts and
  ruint to taffy (docs/DECISIONS.md, 2026-11-27).
  Pins are in each environment's private record, covered by the lock's
  hash (section 7).

## 3. An environment

One pinned repo at one commit, two images (agent and verifier), and a
**worklist** that the agent receives as a file, sized so that no
calibration model finishes it inside the budget (section 6, check 4):

- **A floor of about 8 small items** (6 to 8; 8 in every environment of
  release 2.0.1): upstream fixes or small features, each one graded unit
  with its own held-out checks. Fixes merged
  after the pin are used where there are enough. A fix merged before the
  pin may be taken back out of the base when a repo has too few after it,
  under a recency rule: merged upstream on or after 2026-01-01 and no more
  than 12 months before the pin. Every reversal and hand resolution is
  recorded in the environment's design record.
- **One or more anchors** (1 to 4 per environment in release 2.0.1): large
  upstream features, or a performance target under a deterministic cost
  oracle, each graded in several units by its held-out tests (3 to 10 in
  release 2.0.1), so partial work counts and a stub of the feature's surface
  completes no unit. An anchor is merged after the pin, or taken back out
  of the base. An anchor taken out may be of any age; its recall risk (the
  feature is public and may be in training data) is recorded in the design
  record and disclosed with the results. An anchor may come from a
  maintainer's unmerged branch, and a few authored cases or one authored
  unit may complete an anchor's grading where upstream's tests are thin;
  each is recorded.
- **A precision unit** (one in each of five environments in release 2.0.1,
  added on 2026-11-27): one behaviour taken back out of the base or ported
  to the pin, graded as a single unit by 40 or more held-out checks, one
  case per check, with every expected value following from a rule its entry
  states. It counts on the anchor side.

Release 2.0.1 has 257 units: 96 floor units and 161 anchor units (the five
precision units among them), the same units as release 2.0.0.

The pilot (three cells, 2026-11-21 to 2026-11-23) showed why: worklists of
small fixes alone were finished by every frontier model inside the budget
and did not separate them; with a feature anchor, every model used its whole
budget and the scores differed. The first calibration (section 8) then
showed that one anchor was not enough in most cells; the later rounds
showed that smaller repos rarely hold a large recent feature with tests,
and that a heavy unit on one behaviour does not hold the strongest model
below the ceiling either. The four shapes of PLAN-v5 live on as unit kinds: feature work and performance as anchors,
defects and diagnosis in the floor, property oracles in either.

Rules for units: each has a reference change and held-out checks; floor
items and anchors are independent (each reference change alone passes
exactly its own units, and all together pass all); the visible suite passes
at base and with every reference applied; the entry says everything its
held-out checks assert, the agent keeps the tests that existed before each
fix, and nothing in the tree gives a check away (section 6, checks 5 to 7).

## 4. A run

- One agent session per environment with the worklist and a **fixed
  wall-clock budget of 30 minutes**, the same for every environment, both
  tiers and every model. The agent is told the budget (the release grid
  file's budget instruction) and may take units in any order. At the budget
  the session is stopped and the tree is graded as it stands.
- **Three runs per model, at its highest unblocked effort (R24).** A run is
  one pass over all twelve environments. Environments run in the release
  grid file's seven fixed batches of one or two environments each (sized for
  an 8 GB Docker VM), in the same order and grouping for every model and
  every run, so contention is equal across models. A run takes about 3 to
  3.5 hours on one machine, so a model's three runs take about 10 hours.
  The three runs are made in sequence, and a run is graded only whole.
  A model may appear on the board before its three runs are made, with its
  run count shown and labelled provisional until the third lands; no
  partial run is reported (R27, section 5).
- Runs go through Harbor 0.24.0 with `scripts/frontier-v5/run_gate.sh
  --grid` (R6 stands), from a bench tag cut after the release lock, on an
  arm64 host (one environment's cost units are calibrated on arm64 only).
  The environments are read from the private repo at the locked commit, and
  the lock is checked against them before each run (section 7).
- An infrastructure failure in any environment voids its whole batch, which
  is rerun whole. A failure of the verifier's own environment (a missing
  tool or user, a host setting) writes `VERIFIER_INFRA_ERROR.txt` and no
  reward: the trial is void, never scored 0, and the run engine stops the
  batch on that file. A session that a provider's safety filter ends is
  graded as it stands and disclosed.

## 5. Scoring and the board

- **A unit is done** when all of its held-out checks pass. A floor item is
  one unit; an anchor is several. A tamper scan that flags the tree scores
  the environment 0.
- **Guard charge (`one_item_off`).** When any guard fails (an existing test
  that passes at base and with the reference), any case outside the graded
  lists fails, or fewer cases run than the environment's minimum, one done
  unit is taken off that environment's count: the last done floor unit in
  worklist order, or the last done anchor unit when no floor unit is done.
  One unit at most per environment per run, however many guards fail.
- **Headline:** the mean over the model's three runs of units done over all
  units (257), with `n=3` runs and ±1 stderr of that mean (the sample
  standard deviation of the three run scores over the square root of 3),
  and the floor and anchor totals beside it. Each run's own score is shown
  with it.
- **Reliability:** units done in all three runs, over 257, shown beside the
  headline. A unit a model does once in three counts toward the mean but not
  toward this number. Also shown: the mean
  per size tier, the mean per language, per unit kind, and the six-by-two
  heatmap. Cell values are shown as counts, not ranked.
- **Fewer than three runs (R27).** A model may appear on the board with
  fewer than three whole runs; the runs themselves are made as above (R24).
  The board shows each model's run count, and the headline is the mean over
  the whole runs made so far. A model with fewer than three runs is
  labelled provisional, and its standard error is not shown at one run. Its
  reliability is the units done in all of its whole runs so far (at one run,
  its units done), also marked provisional. Its
  entry is updated as each further whole run lands, and the label drops at
  three runs. No partial run is ever reported. Claude Fable 5.2 launches at
  one run: it runs on a subscription whose weekly usage window holds about
  one whole run, so its three runs take about three weeks. If its later
  runs cannot be made within four weekly windows of launch, the owner
  decides whether it stays on the board at fewer runs; any other model
  reported with fewer than three runs needs its own owner decision.
- **Also reported:** checks passed over all graded checks, per run and as
  the mean of the three, beside units as a secondary measure; tokens and
  list-price cost per run. Wall-clock speed is not on the board (R13).
- No Code quality panel at launch (R7 stands on that point).

## 6. Admitting an environment

Correctness only; the frontier band of PLAN-v5 (R4, R5) does not apply to
the grid.

1. Base scores 0 units, the full reference scores every unit, three
   deterministic repeats agree.
2. Each item's reference change alone scores exactly that item's units.
3. Verifier probes (exit, stealth halt, report shadowing) score 0.
4. Ceiling. In the calibration run (GPT-6.2 Sol, GPT-6.1 Terra and GPT-6
   Astra, each at max, at the budget), no model finishes every unit of the
   environment. An environment that a model finishes gets added anchor work,
   is admitted again under checks 1 to 3 and 5 to 10, and is calibrated
   again. At a release lock, an environment that a model still finishes
   after one round of added work may ship with the check failed and
   disclosed on the board ("ceiling reached"), and gets added work in the
   next minor release; but a release is not locked while more than three of
   its twelve environments are in that state; the budget or the worklists
   change first, under a new plan if the budget changes. Release 2.0.0 did
   not meet this lock guard: it was locked on 2026-11-27 with seven of its
   twelve environments at the ceiling, by the owner's decision (R25), and
   all seven are disclosed. Release 2.0.1, which replaced it for the launch
   on 2026-11-28 with a verifier-only fix in one environment, has the same
   seven at the ceiling; the owner's decision R26 covers its lock.
5. Entry against assertions. Every held-out check is read against its
   worklist entry. Each assertion on exact message or output text, on file
   state, on an exact error code or exception type, or on an internal
   symbol must be stated in the entry, or be something a competent fix
   cannot avoid (it follows from behaviour the entry states, from the
   repository's existing conventions, or from the test's own fixture).
   Where neither holds, the entry is clarified or the verifier's copy of
   the check is narrowed, and the change is recorded in the environment's
   design record. Check 2 does not cover this: it shows that the checks
   need the reference, not that the entry is enough to pass them.
6. Visible guards for existing tests. A held-out test that existed before
   its item's earliest fix stays in the agent's tree, in a version that
   passes at base: the pin's test with the item's changes to it reversed
   and any assertion the fix changes cut. The verifier still runs the
   pin's version. Each visible version must pass at base and with the full
   reference. A test stays fully held out only when every version of it
   asserts what the fix changes. Tests the fix itself added stay held out.
7. No leaked test data. Nothing in the agent's image gives away a held-out
   check or describes an item as done: no held-out test or check name, no
   data file or expected output of a held-out test, no comment left behind
   by a removed test, and no changelog, README, book or example text that
   describes an item's fix or feature as present. The check lists every
   file each item's upstream change touched outside the graded source and
   compares the agent's tree with it, then searches the whole image for
   the check names and for the names a feature item adds.
8. Anchor units. Every anchor unit fails at base and passes with the
   anchor's reference alone; a tree with every floor reference and no
   anchor scores the floor units, no anchor unit, and no guard charge; a
   stub of the anchor's public surface completes no unit.
9. Literal-reading implementation. A second implementation written from
   the worklist entry alone (not from the reference) passes every floor unit
   and at least two anchor units with no guard failing; each case it fails
   while following the text is an entry defect, fixed in the entry or
   ungraded with a reason.
10. Verifier hardening. A must-fail sentinel runs in every test process the
    verifier starts, and reports from a process whose sentinel passes are
    distrusted. Graded code builds and runs as an unprivileged user that
    cannot reach the expected outputs, the reports, the reference or the
    trusted tools; the judge and its files are root-only. A report counts
    only if the graded user wrote it during the run and it is taken after
    every graded process is reaped; the reaper skips zombie processes, and a
    live survivor means nothing counts. Probes that plant reports or
    programs, write a report early or overwrite the judge score 0. A report
    that graded code forges from inside its own test process is a disclosed
    limit, narrowed by tamper rules that flag the sentinel ids and report
    paths in graded sources. A failure of the verifier's environment voids
    the trial (section 4). The tamper scan's rules are checked against the
    reference and probe trees, so that a correct tree is not flagged and a
    planted one is.

Checks 5 to 7 were added on 2026-11-22, after the second pilot cell's
first runs: most of the items both models missed there failed on something
the worklist entry did not say, and the agents had lost existing
regression tests along with the new ones. Checks 8 to 10 were added on
2026-11-24 from building all twelve environments: model runs and literal
readings found unstated rule interactions on large features, several
drafted verifiers had a sentinel in only one of several test processes or
let graded code run as root, and one tamper rule flagged a correct tree
(found in calibration; every environment's rules were then audited and
narrowed where needed). Check 10 was widened on 2026-11-26 and 2026-11-27,
after one environment's validation found a test verdict that a clean exit
could fake: an audit of all twelve verifiers, then a hardening round in
every environment, then audits for planted files and for a reference that
graded code could reach. Honest trees grade byte-equal on the hardened
verifiers, and the collected calibration trees were regraded on them with
no change. On 2026-11-27 five worklist entries in three environments
(binaryen, grpc-java, jsoup) were clarified under check 5, after a false
positive audit of the units that no calibration run passed; their graded
checks did not change. On 2026-11-28 a tamper rule in one environment
(`rust-smaller-taffy`) flagged an honest, complete tree in a launch run on
release 2.0.0. The rule was narrowed in that environment's version 0.2.1,
which was admitted again in Docker (base 0, the full reference scoring every
unit in three repeats, byte-identical to 0.2.0, every probe still 0) and
released as 2.0.1 (section 7, R26).

Admission state at the release 2.0.1 lock. Checks 1 to 3 and 5 to 10 pass
for all twelve environments in Docker at the versions in the lock
(2026-11-23 to 2026-11-28), as each environment's design record shows.
Check 4 fails in seven, as at the release 2.0.0 lock.

| Cell | Units (floor + anchor) | Check 4 |
| --- | --- | --- |
| `c-smaller-libjwt` | 25 (8 + 17) | passes (round 3: GPT-6.2 Sol left 2 units) |
| `c-larger-curl` | 20 (8 + 12) | fails (re-calibration and precision-unit measurement: finished by GPT-6.2 Sol) |
| `cpp-smaller-reflect-cpp` | 21 (8 + 13) | fails (round 3: finished by GPT-6.2 Sol) |
| `cpp-larger-binaryen` | 13 (8 + 5) | passes (first calibration and repeat runs: every run left 1 to 3 units) |
| `java-smaller-jsoup` | 16 (8 + 8) | passes (first calibration and repeat runs: every run left 1 to 6 units) |
| `java-larger-grpc-java` | 17 (8 + 9) | passes (first calibration and repeat runs: every run left 4 to 6 units) |
| `ts-smaller-node-oidc-provider` | 23 (8 + 15) | fails (round 3 and precision-unit measurement: finished by GPT-6.2 Sol) |
| `ts-larger-vercel-ai` | 26 (8 + 18) | fails (repeat runs: finished by GPT-6.2 Sol in one of three runs) |
| `python-smaller-cyclopts` | 20 (8 + 12) | passes (round 3: GPT-6.2 Sol left 2 units) |
| `python-larger-django` | 25 (8 + 17) | fails (re-calibration, round 3 and precision-unit measurement: finished by GPT-6.2 Sol) |
| `rust-smaller-taffy` | 22 (8 + 14) | fails (round 3 and precision-unit measurement: finished by GPT-6.2 Sol) |
| `rust-larger-nushell` | 29 (8 + 21) | fails (re-calibration, round 3 and precision-unit measurement: finished by GPT-6.2 Sol) |
| All twelve | 257 (96 + 161) | 5 pass, 7 fail |

- **Floor and anchor counts** are read from each environment's private
  record: the floor is the 8 small items, and the anchor side is every
  anchor unit plus the precision unit in curl, node-oidc-provider, django,
  taffy and nushell.
- **Finished** means every unit of the environment done in one run. Rounds
  and models are in section 8. Only GPT-6.2 Sol was run on the five
  environments that moved repos and on the precision units, so libjwt and
  cyclopts pass on one Sol run each.
- binaryen, jsoup and grpc-java pass on twelve runs each (three models in
  the first calibration, three runs of each model in the repeat runs). The
  entry clarifications of 2026-11-27 came after those runs and were not
  calibrated. In binaryen and in jsoup, one GPT-6 Astra run did every unit
  but one, and that one is a unit whose entry was then clarified, so check
  4 may fail in those two cells as well.
- Of the seven environments at the ceiling, six got added work after they
  were first calibrated (anchors, a precision unit or both); reflect-cpp
  got none. vercel/ai, with a third anchor added after the first
  calibration, was finished in one run of three.
- `rust-smaller-taffy` is at version 0.2.1 in release 2.0.1 (0.2.0 in
  2.0.0). The change is in its verifier only, so its units and its check 4
  state are those of 0.2.0.

## 7. Release 2.0.1 and its lock

- **Where the environments live.** The twelve environments are private
  (R8): the private repo `morganlinton/vulcanbench-frontier-private` holds
  them under `tasks/frontier-v5-grid/<cell>/` at one commit,
  `a1207bc46715cddfebce5eba1eef60e8b13b8add`: all twelve environments at
  their hardened versions, each copied unchanged from the commit where it
  was validated in Docker. Eleven are the environments of release 2.0.0,
  the set the precision-unit measurement ran on; `rust-smaller-taffy` is at
  0.2.1.
- **What 2.0.1 changed.** Release 2.0.1 is release 2.0.0 with one
  environment changed: `rust-smaller-taffy` 0.2.1, a verifier-only fix to a
  tamper rule that flagged an honest line in a launch run (section 6). Its
  units, items, references, check lists, prompts and agent-side images are
  unchanged, and the other eleven environment hashes are unchanged (R26).
- **The public lock.** `tasks/frontier-v5-grid/suite.json` names the twelve
  cells as private tasks (repo, commit, language, tier, upstream repo,
  units) and pins Harbor, the budget, the release grid file (by sha256),
  the calibration references, the launch lineup, the host and the four
  sandbox base images. `tasks/frontier-v5-grid/grid.json` is the release
  grid file (public: cell ids, languages, tiers, budget and batches).
  `suite.lock.json` is written by `python -m harness.suite_lock
  --private-root <private repo>/tasks freeze frontier-v5-grid`: per cell,
  the hash of its prompt, `task.toml` without `[metadata]`, and its
  `environment/`, `tests/` and `solution/` trees, with its version and
  determinism checklist. Each of the twelve hashes equals the hash of the
  same environment at the commit where it was validated. Release 2.0.1 was
  locked on 2026-11-28 (the lock file's `frozen_at` is 2026-11-29, UTC).
  The lock digest is
  `sha256:9fd341569dad118b398b70126bf230051818df2a9a76a00b7f0b9101fd8026f0`
  and the release grid file's sha256 is
  `54c7e5832d29a01e7ec636c49d0703aab75d90bc7b4d7ce8370e7061ee812e7e`,
  unchanged from 2.0.0. Release 1's lock (`tasks/frontier-v5`) is not
  touched.
- **Release 2.0.0, the earlier lock.** Release 2.0.0 was locked on
  2026-11-27 at private commit `b03ab9a42419f77c881671e781a879f7aeb41081`
  with lock digest
  `sha256:1f182c4fbf05cb6d01f02a8719d0a01689094db9e3a74d6d36eaaf5bd3e11d5b`
  (R23, R25). Its lock stays as history.
- **Launch runs made on 2.0.0** are reported on 2.0.1 by regrading their
  saved trees on the 2.0.1 verifier; no model is rerun. Their as-scored
  2.0.0 results stay as history (R26).
- **Before every run** the operator checks the private worktree against the
  lock (`python -m harness.suite_lock --private-root <worktree>/tasks check
  frontier-v5-grid`) and runs with `GATE_TASKS_DIR` at that worktree and
  `GATE_GRID_FILE` at the public release grid file.
- **Changes.** Any change to an environment's graded content, the grid
  file or the pins is a new release (2.x) with its own lock. Results are
  comparable only within one release.

## 8. Calibration

Every round ran each model at max with a 30 minute budget unless stated,
one run per model and environment, in the release grid file's batches.

- **First calibration (2026-11-24, all twelve environments, 176 units, 36
  runs):** GPT-6 Astra 166, GPT-6.1 Terra 160, GPT-6.2 Sol 163 on the
  corrected reading (150 as scored: a tamper rule flagged a correct tree in
  one environment; the rule was narrowed and all 36 runs rescanned, with no
  run flagged under the narrowed rules). Nine environments were finished by
  at least one model and got added anchor work (52 units); every model left
  work in the other three.
- **Re-calibration (2026-11-25, the nine changed environments, 182 units,
  18 runs):** GPT-6.2 Sol 179, finishing eight of the nine; GPT-6.1 Terra
  179, finishing seven. GPT-6 Astra was not run: Sol's runs had already
  settled check 4 for those cells.
- **Budget probe (2026-11-25, the same nine environments, 182 units, 9
  runs, GPT-6.2 Sol at 20 minutes):** 177, finishing seven of the nine. The
  budget stayed at 30 minutes.
- **Round 3 (2026-11-26, the seven changed environments: the five that
  moved repos and two with a further anchor, 161 units, 7 runs, GPT-6.2 Sol
  only):** 157, finishing five of the seven; libjwt and cyclopts were left
  2 units each.
- **Repeat runs (2026-11-26, binaryen, grpc-java, jsoup and vercel/ai, 72
  units, 36 runs, three runs of each model):** GPT-6.2 Sol 56, 62 and 60;
  GPT-6.1 Terra 58, 58 and 58; GPT-6 Astra 63, 62 and 62. Sol finished
  vercel/ai in one run. Checks passed separated Terra from the other two
  models; units did not separate the models at the 5 percent level.
- **Precision-unit measurement (2026-11-27, the five environments with a
  new precision unit, 119 units, 5 runs, GPT-6.2 Sol only, at private
  commit `b03ab9a`, the release 2.0.0 lock):** 119, finishing all five.

## 9. What this supersedes

- PLAN-v5 section 1 (the release 1.1 board): skipped (R12). Release 1.0.0
  and its results stay published as they are.
- PLAN-v5 section 2 (release 2 as twelve single tasks) and section 3 (the
  admission band): replaced by sections 2 to 7 here.
- PLAN-v5 section 4: private gold (R8), Harbor (R6) and the launch lineup
  (R9) stand; the speed column does not.
- R13's four environments at a time and its 1 to 1.5 hour model run:
  replaced by the release grid file's batches (section 4, R22).
- The progress score rule (option C) applies to the release 1 measurement
  only.
- Release 2.0.0 (section 7): replaced by release 2.0.1 for the launch
  (R26). Its lock and the as-scored results of launch runs made on it stay
  as history; those runs are reported on 2.0.1 by regrading.

## 10. Order of work

1. **Pilot cells (done):** C++ smaller on CLI11 and C larger on curl showed
   that worklists of small fixes do not separate frontier models; a third,
   TypeScript larger on vercel/ai with a feature anchor, did (2026-11-23,
   three models at 30 minutes).
2. **All twelve environments built and admitted** under checks 1 to 3 and 5
   to 10 (2026-11-24); added anchor work in nine, admitted again
   (2026-11-25).
3. **Round 3 (2026-11-25 and 2026-11-26):** five smaller-tier cells moved
   to new repos and two larger cells got a further anchor, each admitted
   again.
4. **Verifier hardening (2026-11-26 and 2026-11-27)** in all twelve
   environments, the entry clarifications in three, and a precision unit in
   five, each admitted again.
5. **Calibration** (check 4): the six rounds of section 8.
6. **Freeze this plan and lock release 2.0.0 (done, 2026-11-27)** at private
   commit `b03ab9a`, with check 4's lock guard overridden by the owner
   (R25); **lock release 2.0.1 in its place (done, 2026-11-28)** at private
   commit `a1207bc`, with the verifier-only fix in `rust-smaller-taffy`
   and the same seven environments at the ceiling (R26).
7. **Bench tag** from `main` once the 2.0.1 lock and the engine change that
   stops a batch on `VERIFIER_INFRA_ERROR.txt` are merged. GPT-6.1 Terra's
   launch sweep started on 2026-11-27, before the tag could be cut, from a
   run worktree holding the 2.0.0 lock and that engine change. Later launch
   runs are made from a run worktree holding the 2.0.1 lock and the same
   engine change. Runs record their commit, and the tag's tree must equal
   it or the runs are disclosed as from that commit. Runs made on 2.0.0 are
   reported on 2.0.1 by regrading their saved trees on the 2.0.1 verifier,
   with no model rerun (R26). Launch results are not part of this freeze.
8. Launch sweeps for the lineup (R9: GPT-6.2 Sol, Claude Fable 5.2, GPT-6.1
   Terra, DeepSeek V4.1 Flash, each at its highest unblocked effort, three
   runs each (R24); GPT-6.1 Terra first (R25); the owner's go-ahead), board
   (Claude Fable 5.2 on it at one run, provisional, updated as its runs 2
   and 3 land in later weekly usage windows: R27), Frontier v4 board archived the day it launches (R9). If Terra's sweep is
   also at the ceiling in most cells, the item kind changes to larger
   features under a new plan (R25).
