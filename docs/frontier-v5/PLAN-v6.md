# VulcanBench Frontier v5: composition v6, the grid

Planning baseline: November 21, 2026, America/Los_Angeles.
Status: **frozen on 2026-11-25** by `docs/frontier-v5/FREEZE-v6.json` with
the machine-readable `plan-v6.json`. The owner adopted the pivot and its
framing in chat on 2026-11-21 (docs/DECISIONS.md, R10 to R14), chose the
floor-plus-anchors design and the repos on 2026-11-23, and asked the lead to
decide the rest; those decisions are recorded in docs/DECISIONS.md
(2026-11-23 to 2026-11-25, R15 to R24). Release 2.0.0 is locked by
`tasks/frontier-v5-grid/suite.lock.json`. `PLAN.md` to `PLAN-v5.md` and
their freezes are not edited. Composition changes after this need a new plan
with its own freeze.

## 1. Why the grid

A Frontier v5 run under PLAN-v5 gives one pass or fail per 25 minutes of
agent time: 18 attempts took 8.5 hours on one model at one effort and left a
pass-rate interval of 9.7% to 53.5%
([measurement](../results/frontier-v5-r1-sol62-max-2026-11.md)). Stable
numbers then need three attempts per task, several effort levels and serial
runs. The grid changes the unit of work so that one model run of about three
and a half hours on one machine produces 228 graded units:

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
| `c-smaller-pkgconf` | C | smaller | pkgconf | 12,446 (a) |
| `c-larger-curl` | C | larger | curl | 149,008 |
| `cpp-smaller-opencc` | C++ | smaller | OpenCC | 9,324 (b) |
| `cpp-larger-binaryen` | C++ | larger | binaryen | 154,142 (b) |
| `java-smaller-jsoup` | Java | smaller | jsoup | 18,278 (b) |
| `java-larger-grpc-java` | Java | larger | grpc-java | 107,919 |
| `ts-smaller-hono` | TypeScript | smaller | hono | 19,046 |
| `ts-larger-vercel-ai` | TypeScript | larger | vercel/ai | 260,171 |
| `python-smaller-mpmath` | Python | smaller | mpmath | 32,675 (b) |
| `python-larger-django` | Python | larger | django | 115,415 |
| `rust-smaller-ruint` | Rust | smaller | ruint | 12,817 |
| `rust-larger-nushell` | Rust | larger | nushell | 283,197 (a) |

- **Size** is lines of first-party source in the cell's languages: the
  "Code" column of `scc` (blank and comment lines excluded), summed over the
  repo's source directories, with tests, vendored code, generated code,
  examples, benchmarks and docs excluded by path. Measured on 2026-11-21 to
  2026-11-23 with scc 4.1.0. (a) Counted by a script that reproduces scc's
  Code column, on a machine where scc was not installed. (b) Measured at a
  commit within five months of the environment's pin rather than at the pin
  itself.
- **Tiers:** smaller is under 40,000 lines, larger is over 90,000 lines.
  Every repo clears its threshold by at least 7,000 lines (mpmath at the
  top of the smaller tier, grpc-java at the bottom of the larger), so the
  approximations marked above cannot move a cell. A repo between the two
  thresholds is not used.
- **The repo per cell** is one that offered a large upstream feature to
  serve as an anchor (section 3) with enough small fixes around it. The six
  release 1 repos and the six release 2 candidate repos were the seeds; the
  owner moved four cells to other repos on 2026-11-23 (nushell, mpmath,
  OpenCC, and pkgconf, newly sourced from 38 measured C repos).
  Pins are in each environment's private record, covered by the lock's
  hash (section 7).

## 3. An environment

One pinned repo at one commit, two images (agent and verifier), and a
**worklist** that the agent receives as a file, sized so that no
calibration model finishes it inside the budget (section 6, check 4):

- **A floor of about 8 small items** (6 to 8): upstream fixes or small
  features, each one graded unit with its own held-out checks. Fixes merged
  after the pin are used where there are enough. A fix merged before the
  pin may be taken back out of the base when a repo has too few after it,
  under a recency rule: merged upstream on or after 2026-01-01 and no more
  than 12 months before the pin. Every reversal and hand resolution is
  recorded in the environment's design record.
- **One or more anchors** (1 to 4 per environment in release 2.0.0): large
  upstream features, or a performance target under a deterministic cost
  oracle, each graded in several units by its held-out tests (1 to 9 in
  release 2.0.0), so partial work counts and a stub of the feature's surface
  completes no unit. An anchor is merged after the pin, or taken back out
  of the base. An anchor taken out may be of any age; its recall risk (the
  feature is public and may be in training data) is recorded in the design
  record and disclosed with the results. An anchor may come from a
  maintainer's unmerged branch, and a few authored cases or one authored
  unit may complete an anchor's grading where upstream's tests are thin;
  each is recorded.

Release 2.0.0 has 228 units: 94 floor units and 134 anchor units.

The pilot (three cells, 2026-11-21 to 2026-11-23) showed why: worklists of
small fixes alone were finished by every frontier model inside the budget
and did not separate them; with a feature anchor, every model used its whole
budget and the scores differed. The first calibration (section 8) then
showed that one anchor was not enough in most cells. The four shapes of
PLAN-v5 live on as unit kinds: feature work and performance as anchors,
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
- Runs go through Harbor 0.24.0 with `scripts/frontier-v5/run_gate.sh
  --grid` (R6 stands), from a bench tag cut after the release lock, on an
  arm64 host (one environment's cost units are calibrated on arm64 only).
  The environments are read from the private repo at the locked commit, and
  the lock is checked against them before each run (section 7).
- An infrastructure failure in any environment voids its whole batch, which
  is rerun whole. A session that a provider's safety filter ends is graded
  as it stands and disclosed.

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
  units (228), with `n=3` runs and ±1 stderr of that mean (the sample
  standard deviation of the three run scores over the square root of 3),
  and the floor and anchor totals beside it. Each run's own score is shown
  with it.
- **Reliability:** units done in all three runs, over 228, shown beside the
  headline. A unit a model does once in three counts toward the mean but not
  toward this number. Also shown: the mean
  per size tier, the mean per language, per unit kind, and the six-by-two
  heatmap. Cell values are shown as counts, not ranked.
- **Also reported:** tokens and list-price cost per run. Wall-clock speed is
  not on the board (R13).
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
   change first, under a new plan if the budget changes.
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
    distrusted; graded code builds and runs as an unprivileged user that
    cannot reach the expected outputs, the reports or the trusted tools.
    The tamper scan's rules are checked against the reference and probe
    trees, so that a correct tree is not flagged and a planted one is.

Checks 5 to 7 were added on 2026-11-22, after the second pilot cell's
first runs: most of the items both models missed there failed on something
the worklist entry did not say, and the agents had lost existing
regression tests along with the new ones. Checks 8 to 10 were added on
2026-11-24 from building all twelve environments: model runs and literal
readings found unstated rule interactions on large features, several
drafted verifiers had a sentinel in only one of several test processes or
let graded code run as root, and one tamper rule flagged a correct tree
(found in calibration; every environment's rules were then audited and
narrowed where needed).

Admission state at the release 2.0.0 lock. Checks 1 to 3 and 5 to 10 pass
for all twelve environments in Docker (2026-11-23 to 2026-11-25), as each
environment's design record shows.

| Cell | Units (floor + anchor) | Check 4 |
| --- | --- | --- |
| `c-smaller-pkgconf` | 19 (8 + 11) | fails (re-calibration: finished by GPT-6.2 Sol) |
| `c-larger-curl` | 19 (8 + 11) | fails (re-calibration: finished by GPT-6.2 Sol) |
| `cpp-smaller-opencc` | 15 (6 + 9) | fails (re-calibration: finished by GPT-6.2 Sol) |
| `cpp-larger-binaryen` | 13 (8 + 5) | passes (first calibration: every model left 2 or 3 units) |
| `java-smaller-jsoup` | 16 (8 + 8) | passes (first calibration: every model left 3 or 4 units) |
| `java-larger-grpc-java` | 17 (8 + 9) | passes (first calibration: every model left 5 or 6 units) |
| `ts-smaller-hono` | 23 (8 + 15) | fails (re-calibration: finished by GPT-6.2 Sol) |
| `ts-larger-vercel-ai` | 26 (8 + 18) | [[P1: ts-larger-vercel-ai]] |
| `python-smaller-mpmath` | 20 (8 + 12) | fails (re-calibration: finished by GPT-6.2 Sol) |
| `python-larger-django` | 18 (8 + 10) | fails (re-calibration: finished by GPT-6.2 Sol) |
| `rust-smaller-ruint` | 21 (8 + 13) | fails (re-calibration: finished by GPT-6.2 Sol) |
| `rust-larger-nushell` | 21 (8 + 13) | fails (re-calibration: finished by GPT-6.2 Sol) |
| All twelve | 228 (94 + 134) [[P3: confirm unit counts]] | |

grpc-java and jsoup are the versions the first calibration ran. binaryen
changed only in its tamper rule, and its re-validation gave byte-identical
results on all fourteen trees, so its first calibration stands.

## 7. Release 2.0.0 and its lock

- **Where the environments live.** The twelve environments are private
  (R8): the private repo `morganlinton/vulcanbench-frontier-private` holds
  them under `tasks/frontier-v5-grid/<cell>/` at one commit, the combined
  set the re-calibration ran on.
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
  determinism checklist. Release 1's lock (`tasks/frontier-v5`) is not
  touched.
- **Before every run** the operator checks the private worktree against the
  lock (`python -m harness.suite_lock --private-root <worktree>/tasks check
  frontier-v5-grid`) and runs with `GATE_TASKS_DIR` at that worktree and
  `GATE_GRID_FILE` at the public release grid file.
- **Changes.** Any change to an environment's graded content, the grid
  file or the pins is a new release (2.x) with its own lock. Results are
  comparable only within one release.

## 8. Calibration

- **First calibration (2026-11-24, 176 units, 36 runs, 30 minutes):** GPT-6
  Astra 166, GPT-6.1 Terra 160, GPT-6.2 Sol 163 on the corrected reading
  (150 as scored: a tamper rule flagged a correct tree in one environment;
  the rule was narrowed and all 36 runs rescanned, with no run flagged under
  the narrowed rules). Nine environments were finished by at least one model
  and got added anchor work (52 units); every model left work in the other
  three.
- **Re-calibration (2026-11-25, the nine changed environments, 182 units,
  27 runs, 30 minutes):** GPT-6.2 Sol 179 of 182, finishing eight of the
  nine environments; GPT-6.1 Terra [[P2: Terra units of 182]]; GPT-6 Astra
  [[P2: Astra units of 182]].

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

## 10. Order of work

1. **Pilot cells (done):** C++ smaller on CLI11 and C larger on curl showed
   that worklists of small fixes do not separate frontier models; a third,
   TypeScript larger on vercel/ai with a feature anchor, did (2026-11-23,
   three models at 30 minutes).
2. **All twelve environments built and admitted** under checks 1 to 3 and 5
   to 10 (2026-11-24); added anchor work in nine, admitted again
   (2026-11-25).
3. **Calibration** (check 4): first calibration and re-calibration
   (section 8).
4. **Freeze this plan and lock release 2.0.0** (2026-11-25), then cut a
   bench tag from `main`.
5. Launch sweeps for the lineup (R9: GPT-6.2 Sol, Claude Fable 5.2, GPT-6.1
   Terra, DeepSeek V4.1 Flash, each at its highest unblocked effort, three
   runs each (R24); the owner's go-ahead), board, Frontier v4 board archived the day it
   launches (R9).
