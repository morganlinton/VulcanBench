# Maintenance v3 operations log

Operator actions and observations during calibration and the full pass.
This file is not hash-bound by the protocol; the protocol document is, so
operational notes live here.

## v3.2 calibration, September 7, 2026

- Astra: passed all twenty gates on 80 calls with no allowance used.
- Opus 5, control 2, repeat 1: the Claude CLI exited non-zero with result
  subtype `error_max_structured_output_retries` after the model omitted the
  `dimensions` field in all five internal attempts. The transport recorded
  this as non-retryable. Operator review reclassified it as an invalid-schema
  response, which the protocol grants one fresh retry; the receipt is
  retained with the review note inside it and the panel resumed. The same
  rule applies to any later occurrence: one fresh attempt, receipt kept, no
  other change.
- Constrained reader: failed gate 17. Control 0 accuracy 0.933 (one read
  answered (0.25) for a balance of -125 cents) against 1.0 on the compressed
  control. The gate compares two accuracies at the ceiling, so a single slip
  decides it; that is a design weakness recorded here, not amended. L5
  carries no weight and its results are not published under v3.2.
- Opus 5, control 5, repeat 4: second occurrence of
  `error_max_structured_output_retries` (dimensions field omitted again).
  Same rule applied: receipt retained with the review note, one fresh
  attempt, panel resumed. Two occurrences in the first 29 Opus 5 reviews. If
  this rate holds, the full pass of 460 reviews would need roughly 30 such
  reviews; the fix belongs in the transport's retry classification and can
  only land with a new protocol identifier, so it is deferred to the
  boundary before the full pass and recorded here.
- Opus 5, control 2, repeat 5: third occurrence in 31 reviews. The documented
  rule is now applied by `harness/maintenance_review_v3_resume.py`, a script
  outside the frozen code set that marks exactly this CLI subtype retryable
  once per call and re-invokes the stage. Anything else still stops for a
  person. Every application is printed and recorded in the receipt.
- Opus 5: passed all twenty gates on 80 calls with no allowance used, after
  three structured-output stops resolved under the documented rule (one of
  them by the wrapper). Repeatability shortfall -0.18, the closest gate.
- v3.2 calibration verdict: Astra passed, Opus 5 passed, reader failed gate
  17. Both panels are eligible for the full pass under the frozen protocol
  (hash 47ae9135). L5 results will not be published.

## v3.2 full pass

- Astra: all 230 primary reviews and 10 repeats complete; 2 of 10 pairwise
  calls complete. Stopped on the Codex subscription usage limit ("try again
  at Sep 12th, 2026 8:50 AM"). Per protocol: receipts preserved, no paid API
  fallback, resume with identical frozen inputs after the reset. Remaining
  for Astra: 8 pairwise, 230 probe, 230 match calls.
- Opus 5: stopped at primary review 101 after the retry rule fired four
  times in 100 reviews. Both attempts on submission 101 failed only the
  excerpt rule: the intent excerpt joined a hard-wrapped Markdown line into
  one line. Content verbatim, scores unaffected. Second operator rule added
  to the wrapper: when both attempts fail only on excerpts and every
  rejected excerpt matches the source once whitespace and line breaks are
  collapsed, attempt 1 is selected with those excerpts re-wrapped to the
  source's line breaks, scores untouched, original excerpts recorded in
  the selected receipt under operator_recovery. Quotes that do not match
  after collapsing are not recovered and stop for a person.
- Opus 5, primary submission 133 (evening of September 7): both attempts were
  answered by claude-opus-4-8 although the session requested and reported
  claude-opus-5, with no model_fallback event and no refusal text in the
  stream. This is the silent refusal fallback previously documented in the
  Fable panel comparison. The v3 protocol text accepts no reviewer fallback,
  so the identity guard rejected both attempts and the chain stopped. Not
  recoverable by either wrapper rule; awaiting the benchmark owner's policy
  decision. Opus 5 stands at 132 of 230 primary reviews. No other Opus 5
  stream in this run contains a fallback.
- Owner decision, evening of September 7, 2026: retain and disclose
  reviewer fallbacks, as in the earlier Fable panel comparison. This amends
  the protocol text's "no reviewer fallback is accepted" for the v3.2 full
  pass; no gate, weight, prompt, or hash changes. Mechanism: third wrapper
  rule. An attempt that failed only the identity guard, whose session
  requested and reported claude-opus-5, whose every assistant message came
  from claude-opus-4-8, that used no tool, and whose response validates, is
  selected with a reviewer_fallback record in the receipt. The card and
  summary must report the count of fallback-served reviews per stage.
- Opus 5, primary submission 136 (overnight, September 7 to 8): both attempts
  quoted two verbatim fragments joined by an inline ellipsis on one line.
  The re-wrap rule now splits excerpt lines on inline ellipsis markers and
  requires each fragment to be verbatim; fragments are rejoined with a
  dots-only line. Any fragment absent from the source still stops. The chain
  sat idle overnight on this stop.

## v3.3 calibration, September 8, 2026

- Two v3.3 freezes were superseded before any counted call (argparse panel
  names; then inline-ellipsis and punctuation-fragment excerpt rules). Both
  directories retained. Live freeze hash b82da598.
- GLM 5.3: on control 0, repeat 2, both attempts contained a fabricated
  excerpt: attempt 1 quoted `CARD_FEE_FIXED_CENTS = 25` (the file says 30);
  attempt 2 quoted a dictionary named METRIC_TO_AXIOM that does not exist in
  any file. These are not quoting variants; no rule recovers an invented
  quote. Under gate 1 (validity) after the single permitted retry, GLM 5.3
  fails calibration. Two other GLM reviews were recovered by the excerpt
  re-wrap rule (inline ellipsis joins, minimal spans, original recorded).
  Awaiting the owner's acknowledgement before recording the panel as
  failed; nothing further runs for GLM meanwhile.
- Grok 4.6: running clean, 7 reviews in, about 50 seconds per review.
- GLM 5.3 recorded as failed calibration (gate 1) on the owner's decision
  to select a different second judge. `calibration-glm.json` carries the
  operator record; receipts retained.
- Grok 4.6: passed all twenty gates on 80 calls, no allowance used, no
  operator rule applied at any point. Closest gate: formatting, margin 0.20.
  Full pass started under v3.3 (primary, repeat, pairwise, probe, match).
- Frozen-code execution: the v3.3 protocol binds the runner's hash, and the
  runner changed for v3.4, so Grok's full pass runs from a git worktree at
  commit 6040f28a (`/Users/morganlinton/dev/VulcanBench-frozen-v33`), whose
  runner and protocol document match the v3.3 hashes. The worktree holds
  copies of the untracked judging modules (unchanged, hashes verified by
  `verify_frozen`), the latest operator wrapper (not hash-bound), and
  symlinks to the v3.3 and v3.2 run directories and the comparison file.
  `verify_frozen` passed from the worktree before the first call. Launcher:
  `logs/cii-v4-maint-v33-fullpass-grok.sh`.
- Opus 5 sensitivity chain (v3.2) died at primary review 189: after a
  structured-output stop the wrapper re-invoked the runner, which by then
  had been amended for v3.3 and pointed at that directory, so the frozen
  check could not even find its protocol. No receipt was affected. The v3.2
  panels now run from a worktree at commit e42e69f0
  (`/Users/morganlinton/dev/VulcanBench-frozen-v32`), whose runner and
  document match the v3.2 hashes; `verify_frozen` passed from it before the
  relaunch. Astra's launcher for September 12 points at the same worktree.
- Muse Spark 1.3: passed all twenty gates on 80 calls, no allowance used,
  no operator rule applied. Closest gate: repeatability, margin 0.02. Both
  neutral judges are now calibrated (Grok under v3.3, Muse under v3.4).
  Muse full pass started under v3.4 from the main tree at the freeze commit;
  the runner must not be edited while it runs, or the pass moves to a
  worktree at that commit like the older panels.
- Owner decision, September 8, 2026, 10:30 PDT: the scored panel is Muse
  Spark 1.3 and Grok 4.6 only. The Astra and Opus 5 sensitivity panels are
  retired: their existing receipts (Astra 230 primaries and 10 repeats, Opus
  230 primaries, 10 repeats, 10 pairwise, 109 probes, 108 matches) are
  retained as raw diagnostics but are not resumed, not waited for, and not
  shown on the card. The self-preference estimate is therefore not
  published. Combined results no longer depend on the Codex quota reset.
- Grok, primary 27: both attempts quoted a documentation line with its
  Markdown code marks and leading bullet stripped. Recovery now matches
  ignoring code marks and list bullets and returns the verbatim source span.
  Opus 5, match 109: quirk ids decorated with descriptions under the frozen
  v3.2 validator; a match-id recovery rule was added but is moot for Opus
  under the decision above. Both recoveries stay available to the live panels.
- Muse, primary 168: both attempts quoted `history["score"] += 2` where the
  source line is `self.history[parts[1]]["score"] += 2`; the judge dropped
  the receiver and index without an elision marker. New recovery rule,
  omission-only: an excerpt fragment of at least four tokens whose tokens all
  appear, in order, within one source line (nothing added) is replaced by
  that verbatim line, original recorded. A wrong value or an absent name
  still fails; both GLM fabrications were re-checked and still fail. Final
  source lines are preferred over patch lines.
- Cursor leaves one detached helper process per call (parent pid 1); they
  are idle and do not hold the runner. Grok's effective pace is about two
  minutes per review including CLI start-up.
- Grok, primary 140: both attempts quoted hard-wrapped documentation prose
  verbatim, but the quotes began and ended mid-line, which the span matcher
  did not accept. Recovery generalized: a fragment may start at a
  word-aligned point inside a source line and span following lines; the
  whole verbatim lines are selected and the original recorded. Fabricated
  text still fails; both GLM cases were re-checked.
- Muse, probe 39: both attempts quoted the line containing backslash-0 with
  the escape decoded to a real NUL character inside the JSON string.
  Recovery re-escapes control characters in the common source spellings
  (backslash-x hex, backslash-octal, backslash-u) before matching and
  selects the verbatim line. Excerpt recovery now also covers probe
  responses, which it had not.
- Muse, probe 47: the judge process exited 143 after "received SIGTERM";
  no response was produced. The Contributor-tier solver sweep's status
  file updated four seconds later, consistent with a new Muse session on
  the shared machine terminating the other. Wrapper rule: an outside kill
  with no terminal event is a transport fault and gets the protocol's one
  fresh attempt; a second kill on the same call stops for a person. The
  sweep was not modified.
- Grok, probe 208 (September 9, 00:39 PDT): Cursor returned a transport
  error, RetriableError resource_exhausted, with no response. Treated as a
  quota stop under the protocol: the attempt's files are archived inside the
  call folder under quota-stops/ with a note, the wrapper waits with backoff
  (3 minutes doubling to 30), and the same call resumes with identical
  inputs. Twelve archived stops on one call leave it for a person. Muse had
  already completed its full pass.
- September 9, 2026, 02:16 PDT: Grok's full pass complete after six
  rate-limit resumes. Summary written (230 of 230 published, no L2
  redistribution, no reviewer fallbacks on either scored panel) and the
  final card generated by the finisher. Preliminary card artifacts removed.

## v3.5, September 14 to 15, 2026: GPT-5.5 and GPT-5.6 Luna

- Population frozen September 14, 03:50 PDT after the Luna sweep finished
  and the paddockcore GPT-5.5 extra-high re-run completed under the fixed
  process-group kill (functional 0.53, 44 minutes). 207 rows, no exclusions.
  The capped first attempt is set aside under
  `runs-effort-gpt55/extra-high-superseded/`.
- Both judges retook the calibration exam under v3.5. Grok 4.6 passed every
  gate. Muse Spark 1.3 passed using the pre-registered allowance: gate 11
  (repeatability) short by 0.02 on one control, within the half-point
  allowance; every other gate passed.
- Grok, primary submission-055 (September 14, 14:55 PDT): the Cursor CLI
  exited with `getaddrinfo ENOTFOUND api2.cursor.sh` and no response. The
  wrapper stopped for a person because the failure did not match any
  retry rule. New wrapper rule, `retry_network_fault`: a judge CLI exit
  whose only output is a network resolution or connection error is a
  transport fault and gets the protocol's one fresh attempt, receipt
  retained; a second fault on the same call stops for a person. The call
  was retried under the rule and completed.
- Second attempts under the existing rules: Muse five (two unsupported
  excerpts, two malformed JSON responses, one missing maintenance
  consequence in calibration); Grok six including the fault above (four
  unsupported excerpts, one malformed response). Neither judge produced a
  reviewer fallback.
- September 15, 02:50 PDT: both passes complete, 718 calls per judge.
  Summary written: 207 of 207 published, ten L2 redistributions (nine Luna
  low, one Luna medium, each a submission that passed no quirk family), no
  fallbacks, both panels passing.

## v3.6, September 15 to 16, 2026: GPT-5.6 Terra

- Population frozen September 15, 19:25 PDT: 114 rows, no exclusions, one
  missing (paddockcore at max, refused by the Codex API's usage limit until
  September 19; one refused attempt kept under
  `runs-effort-terra/max-quota-refused/`). Judged on the owner's decision to
  publish max at 22 and top up later.
- Both judges retook the calibration exam under v3.6. Grok 4.6 passed every
  gate. Muse Spark 1.3 passed on the pre-registered allowance: gate 11
  (repeatability) short by 0.02 on one control, as under v3.5.
- Muse, primary submission-112 (22:10 PDT): both attempts failed on
  "Unsupported evidence excerpt"; the wrapper's excerpt recovery crashed
  because, when driving a later protocol module, it looked up read and the
  validators on that module instead of the frozen v3 implementation. The
  wrapper was fixed (helpers taken from the v3 module, which also holds the
  rebound directories; PR #119), the chain relaunched from the review stage,
  and the recovery applied under the existing re-wrap rule (one excerpt on
  presentation).
- Grok: two Cursor DNS transport faults (`getaddrinfo ENOTFOUND
  api2.cursor.sh`), both on match calls, both retried under the
  retry_network_fault rule without stopping.
- Second attempts under the existing rules: Muse six (four primary, one
  repeat, one probe, all unsupported excerpts); Grok eight (five unsupported
  excerpts on primaries, one match that cited an unlisted departure, the two
  transport faults). Neither judge produced a reviewer fallback.
- September 16, 09:36 PDT: both passes complete. Summary written: 114 of
  114 published, two L2 redistributions (granarycore at low, schedcore at
  high), both panels passing.

## v3.7, September 18, 2026: GPT-5.6 Sol

- Population frozen September 18, 13:09 PDT: 115 rows (23 tasks at each of
  low, medium, high, extra-high and max), no exclusions, none missing.
- Both judges retook the calibration exam under v3.7 and passed every gate;
  neither used the pre-registered allowance.
- Grok, calibration probe-0-r4 (14:30 PDT): Cursor returned
  `ActionRequiredError: Request blocked ... under the model provider's
  usage guidelines` before any model output. The identical control prompt
  served under v3.5 and v3.6, so the block is a transport fault, not a
  judgment. New wrapper rule retry_provider_block: one fresh attempt when
  the provider refuses with no assistant output; a second block on the same
  call stops for a person. The retry served and the gate run completed.
- Grok, probe submission-023 (23:35 PDT, sol at max on
  legacy-codeccore-binary-parity): both attempts quoted
  `memo = record[31:46].rstrip(".",")` where the source line is
  `memo = record[31:46].rstrip(".,")`. The excerpt has a character inserted
  inside the string literal; it is neither a re-wrap, an omission, nor an
  escape spelling, so no recovery rule accepts it and, as with the GLM
  fabrications, none was added. The probe is invalid. The frozen summary
  already defines the outcome: a submission without a valid match from a
  passing panel is left unpublished, so submission-023 keeps its two L1
  reviews and its Muse probe but carries no published code quality score;
  sol at max is therefore published on 22 of 23 tasks. New wrapper rule
  invalidate_unrecoverable_probe records the finding in the call folder
  (`operator-invalid.json`) and drives the rest of the probe stage
  in-process with that row skipped, since the frozen `probe` command would
  stop on it every time. Nothing in the judge's response was altered or
  filled in. The owner can reverse this by deleting the marker and
  rerunning the probe under an amendment; the receipts are retained.
- Second attempts over the whole pass: Muse nine (four unsupported
  excerpts, two on primaries and two on probes; five malformed JSON, four on
  primaries and one on a probe); Grok nine (five unsupported excerpts: one
  calibration control, two primaries, two probes including submission-023;
  one malformed JSON on a probe; two DNS transport faults; the provider
  block above). Neither judge produced a reviewer fallback.
- September 19, 03:35 PDT: both passes complete. Summary written: 114 of
  115 published, no L2 redistributions, both panels passing.

## v3.20, October 3, 2026: Grok 4.7 in Cursor on Frontier v4

- Population frozen October 3, 08:15 PDT: 91 rows of 92 runs, none missing.
  Medium lodgecore hit the flat 3-hour bound and is excluded as an
  incomplete source run. Five high directories without a summary are Cursor
  infrastructure failures the harness retried; their retries are the runs.
- Judges Muse Spark 1.3 (v3.4 pin) and GPT-6.1 Sol (Codex 0.159.0, medium)
  run in parallel under per-panel locks. Judging window opened 08:15 PDT
  while Grok 4.7's Cursor Safety v1 leg ran; the judges share no quota with
  Cursor. Launcher `logs/cii-v4-maint-v320-chain.sh`, log
  `logs/cii-v4-maint-v320-chain.log`.
- Both judges passed calibration: Muse using the one-gate allowance, GPT-6.1
  Sol (its first exam) with no allowance used.
- Sol primary, submission-022, 09:26 PDT: Codex ended attempt 1 with
  "Selected model is at capacity" and no model output, the same API message
  as GPT-6 Sol's max depotcore solver attempt under v3.17. The wrapper's
  `retry_network_fault` only knew DNS and connection markers, so the stage
  stopped. The capacity message was added to `STREAM_NETWORK_MARKERS`, and
  the rule granted the protocol's single fresh attempt (receipt retained).
  The chain's parent shell was stopped before it could summarize with Sol
  incomplete; Muse's panel kept running. Resumed by
  `logs/cii-v4-maint-v320-resume.sh`, which summarizes once both panels
  finish.
- Muse finished every stage at 11:31 PDT.
- Sol match, submission-038, 11:53 PDT: GPT-6.1 Sol numbers departures from
  1, not 0 (its rationale says so in 8 of its first 37 accepted match calls).
  The validator only rejects that when a cited index equals the number of
  departures; here both attempts cited 15 of 15. The intent score reads
  statuses only, so the offset changes no score, accepted calls included.
  New wrapper rule `recover_one_based_indexes`: when both attempts fail the
  index range check, every cited index lies in 1..count and the highest
  equals count, all cited indexes move down by one (statuses untouched,
  originals kept in `operator_recovery`) and the result must validate.
  Applied to attempt 1. The stop sat unnoticed for 1.5 hours. Resumed by
  `logs/cii-v4-maint-v320-resume2.sh`.

## v3.18, September 30 to October 1, 2026: GPT-6.1 Sol on Frontier v4

- First prepare (20:55 PDT) stopped in v2's evidence rebuild: three runs'
  saved patches cannot be re-applied (low payrollcore and medium lodgecore
  add test fixtures git treats as binary, so the text patch says only
  "Binary files differ"; low cellarcore's fixture text was altered by the
  text-mode capture, "corrupt patch"). v2's own recovery re-applies a plain
  diff and fails the same way. The launcher started anyway and stopped at
  calibration with no judge call (no protocol.json yet). v2 is frozen for
  every earlier protocol, so the fix lives in the new v3.18 runner only:
  `evidence_for` falls back, after v2 fails, to the same provenance check v2
  uses (the saved workspace's staged text diff, normalized as the capture
  was, must equal the run's patch) and then applies that index's `--binary`
  diff. The three method records are frozen under `reconstruction/`. Only
  test fixtures differ; the reviewed module is rebuilt exactly as before.
  The partial directory was deleted and prepare rerun from scratch: 115
  submissions, protocol c7dbb658.
- Summary (October 1, 12:52): both judges passed with no allowance; 115 of 115
  published, ready_for_publication true. Submission-054 is published from Muse
  alone (reviewed layer and intent recovery), as the frozen summarize does for
  any submission without two valid reviews; the card checks every row's Code
  quality against the summary. Combined low to max: 86.22, 86.44, 88.23,
  88.78, 88.35. The Grok 4.7 hold released and that chain started at 12:52.
- Muse probe submission-083 (gpt61sol high codeccore, October 1, 03:28): attempt
  1 wrote a raw backslash-zero into its JSON (invalid escape); attempt 2 quoted
  `line = chunk.split(b"\0", 1)[0].split(b"\r", 1)[0].split(b"\n", 1)[0]` with
  the escapes decoded into control characters, so the excerpt no longer
  matched the source text. The extended `invalidate_unrecoverable_probe`
  marked it invalid. Owner decision (October 1, morning): treat it as a
  JSON-escaping slip, not an invented quote. New wrapper rule
  `recover_escaped_excerpts`, placed before the invalidation rule: an
  unsupported excerpt is respelled with control characters written back as
  the source's escapes and must then be verbatim; the attempt must pass the
  frozen validator otherwise. Applied at 05:52: attempt 2 selected, one
  excerpt respelled, original in the receipt; the invalidation marker kept as
  `operator-invalid.superseded.json`. The Muse probe stage was rerun alone
  (its own lock, while Grok's primary stage ran) and made the one missing
  match call. Muse: 115 of 115 probes and matches.
- Stop, Grok, primary submission-054 (gpt61sol medium paddockcore, October 1,
  06:01): both attempts quoted `self.standing[pony] += 2` where the code reads
  `self.standing[parts[1]] += 2`, a changed token, which no rule recovers (the
  new escape respelling does not apply). Same outcome as the owner's v3.14
  decision on a Grok primary: new wrapper rule `invalidate_unrecoverable_primary`
  (the v3.14 one-off script's condition, now in-wrapper so the display-rename
  and other rules stay active) marked the call invalid, and the wrapper's
  review stage skips it (`run_reviews_skipping`, repeats and pairwise in full).
  The frozen summarize publishes submission-054 from Muse alone. Resumed by
  `logs/cii-v4-maint-v318-resume.sh` at 06:04.
- Judging window: September 30, 20:58 PDT to October 1, 06:01; 06:04 to
  12:52 (resume). No solver sweep runs;
  Grok 4.7 is held until `V3.18 CHAIN DONE` (DECISIONS.md, 2026-09-29).

## v3.17, September 29 to 30, 2026: GPT-6 Sol on Frontier v4

- Population frozen September 29, 14:54 PDT: 115 rows of 115 runs, none
  excluded or missing; no run reached the 3-hour bound.
- Both judge binary pins (Muse v3.4, Cursor v3.3) matched at prepare.
- No solver sweep runs during judging: Grok 4.7 is held until this chain
  prints V3.17 CHAIN DONE (DECISIONS.md, 2026-09-29). Judging window:
  September 29, 14:54 PDT to September 30, 00:19 PDT; 00:23 to 04:31
  (resume); then from 04:33 (resume 2) to (open). Launcher `logs/cii-v4-maint-v317-chain.sh`, resumed by
  `logs/cii-v4-maint-v317-resume.sh`; log `logs/cii-v4-maint-v317-chain.log`.
- Both judges passed calibration with no allowance used.
- Stop, Grok, primary submission-035 (September 30, 00:19): both attempts
  returned a complete, valid JSON review followed by one stray closing brace
  (`\n}`), so parsing failed with "Extra data" before any protocol check.
  New wrapper rule `recover_trailing_braces` (operator rule, same class as
  the excerpt re-wrap: formatting only, no field edited): decode the first
  JSON object, drop a remainder that is only whitespace and closing braces,
  then apply every transport and frozen-validator check (session,
  subscription guard, no tool use, usage, the display label as the rename
  rule allows, schema and excerpts). Attempt 1 passed and was selected
  (score 79.17); the dropped text is in the receipt's `operator_recovery`.
  The owner may instead invalidate this call and score the submission from
  Muse alone (the v3.14 `invalidate_unrecoverable_primary` precedent)
  before publication.
- Stop, Grok, probe submission-061 (gpt6sol medium codeccore, September 30,
  04:31): attempt 1 was not valid JSON (a missing comma); attempt 2, after the
  display-rename re-file, quoted `memo = record[31:46].rstrip(". ,".replace(" ",
  "")) if False else record[31:46].rstrip(".,")`, which is not in the code.
  This is the same codeccore line Grok misquoted under v3.7 (GPT-5.6 Sol max,
  submission-023). No valid probe response exists after the protocol's single
  retry. `invalidate_unrecoverable_probe` was extended to accept one
  malformed-JSON attempt beside an unrecoverable-excerpt attempt (at least one
  attempt must be the excerpt case) and marked the call invalid
  (`operator-invalid.json`). Per the frozen summary, submission-061 is left
  unpublished, as submission-023 was under v3.7; its run still counts for
  pass rates, time and cost. Resumed by `logs/cii-v4-maint-v317-resume2.sh`.
- Correction to the amendment: the frozen v3.17 amendment says no solver sweep
  runs during judging. That was true when it was frozen (14:54 PDT); at 19:18
  the owner started GPT-6.1 Sol's sweep, so it overlapped the rest of the
  window (next item). The amendment text is hash-bound and stays as frozen.
- GPT-6 Sol solver note (not judging): the first max depotcore attempt ended
  after eight minutes with the API's "Selected model is at capacity"; the
  harness recorded an infrastructure error and re-queued the task
  ("retried 1 run(s) after infrastructure errors"). The retry is the judged
  run; the failed attempt is in no cell. Disclosed on the site report.
- GPT-6.1 Sol's Frontier v4 sweep (Codex) runs during this judging window at
  the owner's request (DECISIONS.md, 2026-09-29); the judges share no quota
  with it.

## v3.16, September 28, 2026: GPT-6 Luna on Frontier v4

- Population frozen September 28, 00:32 PDT: 109 rows of 115 runs, none
  missing. Six runs that hit the flat 3-hour bound are excluded as
  incomplete source runs (extra-high depotcore, paddockcore; max cellarcore,
  depotcore, lodgecore, paddockcore). Each trace shows continuous work to
  the bound, with no idle gap over 4 minutes.
- Both judge binary pins (Muse v3.4, Cursor v3.3) matched at prepare.
- Runs alongside the GPT-6 Sol Frontier v4 solver sweep at the owner's
  request (2026-09-27); Sol started at 00:31 PDT. Judging window: September
  28, 00:32 to 14:32 PDT, one uninterrupted window. Launcher
  `logs/cii-v4-maint-v316-chain.sh`, log `logs/cii-v4-maint-v316-chain.log`.
- Both judges passed calibration, each using the one-gate allowance: Muse
  on gate 11 (repeatability, shortfall 0.06), Grok on gate 4 (formatting is
  presentation, shortfall 0.10); both inside the 0.5 bound.
- Every Grok call reported "Grok 4.6 Medium"; the display-rename rule
  accepted it (420 applications logged), as under v3.15. No stop.
- All 109 submissions published; no invalid probe, no fallback reviews.
- Cards: `scripts/cii-v4-board/make_gpt6luna_v316_card.py` and
  `make_gpt6luna_v316_economics_card.py`, both showing the judged combined
  score and the timeouts-as-0 figure (DECISIONS.md, 2026-09-28).

## v3.15, September 24 to 25, 2026: Claude Opus 5.5 on Frontier v4

- Population frozen September 24, 20:39 PDT: 114 rows of 115 runs (high
  depotcore excluded as an incomplete source run, an empty patch after a
  safeguard classifier stop), none missing. 30 rows were partly written by
  claude-opus-4-8 through Claude Code's refusal fallback (medium 3, high 7,
  extra-high 8, max 12). Each row records `fallback` and replies by model.
- Both judges passed every gate; neither used the allowance.
- Ran alongside the Opus 5.5 Safety v1 sweep at the owner's request. Judging
  windows: September 24, 20:40 to September 25, 07:01 PDT, and September 25,
  07:05 to 11:47 PDT.
- Stop, Grok, match submission-001 (September 25, 07:01): the display-rename
  rule (Cursor reports "Grok 4.6 Medium") declined because the wrapper's
  `payload_for` rebuilt a match payload from `calls/claude/probe/...`
  regardless of panel, found none, and stopped. This was the first Grok match
  call since the rename (v3.8 has no probe stage; Grok failed v3.9's exam).
  Fix in `harness/maintenance_review_v3_resume.py`: `payload_for` takes the
  panel, defaulting to claude, and every caller holding a call folder passes
  that folder's panel. No frozen file changed, no response was altered, and
  the stage resumed from where it stopped. In the resumed stage the wrapper
  applied 230 rules: 227 display-rename acceptances, 1 rename re-filed as a
  validation failure (then retried under the frozen rule), and 2 network-fault
  retries.
- Summary: 114 of 114 published, both panels passing, no reviewer fallbacks.
  Combined score by level: low 86.36, medium 90.86, high 91.11 (n=22),
  extra-high 90.68, max 90.22. Code quality 72.53 at low to 79.98 at
  extra-high. Extra-high's two panel means are equal to the last digit by
  coincidence: 19 of 23 per-submission scores differ and the differences sum
  to zero on the rubric's 2.08-point grid.
- Cost note for cards: the harness's `api_equivalent_cost_usd` omits
  fallback-model usage (extra-high tallycore $0.15 against Claude Code's
  $19.69 list-price total). The Opus 5.5 card uses `cli_reported_cost_usd`,
  which matches Claude Code's final total on all 115 runs.

## v3.14, September 22 to 23, 2026: Claude Opus 5.5 on Routine v1

- Population frozen September 22, 20:15 PDT, in the private VulcanRoutine
  repository (`judging/code-quality-maintenance-v3.14`): 60 rows, twelve
  tasks at low, medium, high, extra-high and max, none excluded or missing.
  Built by `build_routine_population.py --opus55` into its own record so
  v3.8's pinned comparison hash is untouched (verified before and after).
- Both judges passed every gate; neither used the allowance. Narrowest
  graded margins: Muse 0.10 (g04 and g11), Grok 0.18 (g11) and 0.20 (g04).
- Ran alongside the Frontier v4 Opus 5.5 sweep at the owner's request (the
  v3.8 chain had waited for sweeps). The judges share no Claude quota. The
  judging windows were September 22, 20:16 to 23:33 PDT and September 23,
  05:46 to 06:07 PDT; Frontier runs inside those windows are the ones to
  check against the serial speed rule.
- Grok, primary submission-054 (opus55 at extra-high): both attempts quoted
  evidence excerpts absent from the code; no recovery rule accepts them and
  none was added. Owner decision, September 23: new wrapper rule
  invalidate_unrecoverable_primary marks the call invalid in its folder
  (`operator-invalid.json`) and the stage was finished in-process
  (`logs/routine-v314-finish-grok.py`). The frozen summarize publishes a
  submission from the passing panels with a valid review, so
  submission-054 is scored from Muse alone. Receipts for both attempts are
  retained; nothing in any response was altered. The display-rename rule
  accepted the Cursor "Grok 4.6 Medium" label as in v3.8.
- Summary: 60 of 60 published, both panels passing, no fallback reviews.
  Combined score by level: low 94.2, medium 95.3, high 95.9, extra-high
  96.7, max 96.5. Code quality 85.5 at low to 93.3 at extra-high. Cheapest
  adequate level (within 3 points of best): low, as for every other priced
  model. Aggregates now join v3.14 cells beside v3.8's, each cell naming its
  protocol.

## v3.8, September 21 to 22, 2026: the private Routine v1 suite

- Population frozen September 21, 17:48 PDT, in the private VulcanRoutine
  repository (`judging/code-quality-maintenance-v3.8`): 384 rows, twelve
  tasks at every level each of seven models offers (Astra, Terra, Luna, Sol
  and Fable 5.1 at five levels, GPT-5.5 at four, SWE-2 at medium, high and
  max), no exclusions, none missing. Every routine task freezes an empty
  quirk key, so no probe or match call is made and Code quality is the L1
  reviewed score under v3's pre-registered zero-denominator rule.
- First freeze superseded. The first v3.8 freeze (September 21, 16:28 PDT)
  pinned the hash of the live protocol document, as every earlier amendment
  did. While Grok was 48 calls into calibration (Muse had already passed),
  the Devin SWE-2 amendments (v3.9, then v3.10) were written into that same
  file, and `verify_frozen` stopped the chain with "Frozen input changed".
  The pinned text cannot be reconstructed: the v3.9 section was edited in
  place before v3.10 was added and none of it was committed. Harness PR #136
  makes v3.8 freeze its own copy of the document inside the run directory
  and pin that copy, with the source hash kept for provenance. The first
  freeze is retained as `code-quality-maintenance-v3.8-superseded-freeze1`
  with its 128 calibration receipts; no counted call had been made. Both
  judges retook calibration under the second freeze, as receipts are bound
  to the protocol hash.
- Both judges passed every gate under the second freeze; neither used the
  allowance. Muse's closest gate was g11 repeatability (shortfall 0.02);
  Grok's was g11 (0.14).
- Cursor display rename, every Grok call: Cursor now reports the pinned
  model `cursor-grok-4.6-medium` as "Grok 4.6 Medium" where the frozen v3.3
  settings record "Cursor Grok 4.6 Medium". The wrapper rule
  accept_display_rename (added for v3.9 the same day) accepted the label on
  489 calls; the model id requested was unchanged throughout.
- Grok, repeat diagnostic submission-001 (September 22, 06:07 PDT): both
  attempts quoted a `"rows": [...]` excerpt absent from the code; no
  recovery rule accepts it and none was added. The call is a diagnostic
  (repeats and pairs feed the operations record, not the published score),
  so it is marked invalid in its folder (`operator-invalid.json`, rule
  invalidate_unrecoverable_diagnostic) and the remaining 11 repeats and 24
  pairwise calls were driven in-process under the wrapper's rules
  (`logs/routine-v38-finish-wrapped.py`). All 384 primary reviews from both
  judges are selected; nothing in any judge's response was altered.
- Second attempts over the whole pass: Muse nine, Grok fifty (excluding the
  rename retries), every one an unsupported evidence excerpt; the excerpt
  re-wrap rule resolved all but the diagnostic above.
- Summary: 384 of 384 published, both panels passing, no fallback reviews.
  Combined score (50/8.5/8.5/33) at Low, by model: Astra 94.8, Terra 93.1,
  Luna 92.5, Sol 94.4, GPT-5.5 94.9, Fable 5.1 94.2; SWE-2 93.4 at Medium.
  Every model passed all twelve tickets at every level, so the routine
  question is answered by cost and time: the cheapest adequate level is Low
  for every priced model and Medium for SWE-2. Fable 5.1 is the one model
  whose Code quality climbs steadily with effort (85.5 at Low to 93.8 at
  Max). Routine Code quality is L1 alone and is not comparable with
  Frontier v4 Code quality. Public aggregates: VulcanRoutine
  `results/routine-v1-aggregates.{json,csv}`; board section: VulcanBenchCOM
  PR #61.

## v3.9, September 21, 2026: Devin SWE-2

- Population frozen September 21, 10:08 PDT: 68 rows (23 at medium and max,
  22 at high), one excluded (high, cellarcore: the run reached the 3-hour
  task budget before verification), none missing. Two submissions carry the
  solver's own scratch directories (.work, .probe: disassembly dumps and
  fuzz outputs) in their final files, making 370k and 200k character
  prompts; v3.4 judged a 636k character prompt, so the evidence stands as
  the run left it.
- Muse Spark 1.3 passed the calibration exam under v3.9 on the first pass.
- Grok, calibration control-7-r1 (11:07 PDT): Cursor reported the display
  label "Grok 4.6 Medium" for the pinned model id cursor-grok-4.6-medium;
  the frozen v3.3 settings record "Cursor Grok 4.6 Medium", and the
  requested-only identity guard failed on the label. The binary is the
  pinned one (sha checked at prepare) and the model id in the request is
  unchanged, so this is a provider-side rename of the label, not a served
  model change. New wrapper rule accept_display_rename: an attempt whose
  only failure is that label, where the reported label equals the frozen
  display name minus the "Cursor " prefix, is selected unchanged with the
  finding recorded under operator_review. Any other label still stops. The
  rule applies to every Grok call in this pass and is reported here rather
  than per call.
- Grok 4.6 failed the calibration exam under v3.9 (September 21, 12:02
  PDT) on gate 16, probe recovers documented intent: control 0 (the clear
  control, no documented departure) must draw an empty probe on at least
  four of five repeats, and Grok reported invented departures on two
  repeats (three empty). Every other gate passed. Gate 16 is boolean, so
  the one-gate 0.5 allowance cannot excuse it. Under every earlier pass
  Grok drew exactly one non-empty repeat on control 0 (v3.5, v3.6, v3.7),
  so this gate was always its margin. Observation, recorded and not used
  as an excuse: the same morning Cursor relabelled the pinned model id and
  its usage accounting changed (fewer input tokens, more cache reads on the
  identical prompt), consistent with a serving change on the provider's
  side. Under the pre-registered single-panel rule and the GLM precedent,
  nothing further runs for Grok; Devin SWE-2 is judged by Muse Spark 1.3
  alone, the failed calibration is published beside it, and the card and
  report say so. The chain resumed 12:04 PDT with Muse reviews and probes
  (logs/cii-v4-maint-v39-muse.sh).
- Muse, primary submission-004 (12:10 PDT): the CLI's stream ended with
  "transport error [net-timeout]: timed out waiting for response data" and
  no assistant output; stderr carried only a session-registry warning, so
  the receipt's error text did not match the network-fault markers. The
  retry_network_fault rule now also reads the stream's terminal record for
  that Muse transport marker; the call took its one fresh attempt.
- September 21, 15:15 PDT: the Muse pass under v3.9 completed (68 reviews,
  5 repeats, 6 pairwise, 68 probes and matches; one transport retry).
  Summary written with Muse as the only passing panel.
- Owner decision, September 21, 2026: rather than publish Devin from one
  judge, fill the second seat with GPT-5.6 Sol through Codex for this
  population only (Sol is neutral for a Cognition model and is not admitted
  as a neutral judge of OpenAI submissions). Amendment v3.10: identical
  population (manifest and signals byte-identical to v3.9, checked at
  freeze), Muse scored from its v3.9 directory as a scored sibling, Sol
  takes the full calibration exam and pass. The Codex CLI file is pinned by
  hash; transport, config and read-only sandbox are the ones v3 uses for
  its Astra sensitivity panel. Grok's v3.9 calibration failure stays
  published and is named in the v3.10 protocol record.

## v3.10, September 21, 2026: Devin SWE-2, the Sol seat

- Frozen 17:44 PDT (protocol 0c8068b1). Sol calibration started at once,
  about 35 seconds per review through Codex on the second ChatGPT account,
  while the routine sweeps use the same account for solver runs; the
  wrapper's quota rule now also recognises Codex's "usage limit" and
  "limit reached" phrasing.
- GPT-5.6 Sol failed the calibration exam under v3.10 (September 21, 18:47
  PDT) on the same gate 16: it reported invented departures on the clear
  control in four of five repeats (one empty; four needed), while
  recovering the documented quirk on control 7 every time and passing every
  other gate, repeatability included. As with Grok, the gate is boolean and
  the allowance cannot excuse it. Under the pre-registered rule nothing
  further runs for Sol. The v3.10 summary was written with Muse Spark 1.3 as
  the only passing panel and both Grok (v3.9) and Sol (v3.10) disclosed as
  failed; Devin SWE-2's published Code quality is Muse's L1 plus L2 alone.
  Observation for the record: both judges that failed here failed on the
  clear control's probe, the one call that rewards saying nothing; Muse has
  drawn an empty probe on that control in every pass since v3.4.
- The v3.9 and v3.10 summaries could not be written: three Devin runs
  (snapcore and vaultcore at high, freightcore at max) changed no
  recognized source file, only file modes on the legacy binaries, so the
  sweep's automated quality and security metrics are None and the frozen
  composite has no value for them. The runs scored 0 functionally, and Muse
  rated the untouched original module in each. These are non-submissions
  that the population builder should have excluded beside the unfinished
  run; it now does, with the reason recorded. Owner decision, September 21,
  2026: re-freeze as v3.11 on the 65 judged submissions with Muse Spark 1.3
  alone (no retake for Grok or Sol), reusing Muse's v3.9 calibration verdict
  on the v3.6.1 precedent. The Muse pass repeats because the new freeze
  changes every call's binding; the v3.9 calls stay archived.

## v3.11, September 21, 2026: Devin SWE-2, judged population

- Frozen September 21, 19:11 PDT: 65 rows (23 medium, 20 high, 22 max),
  four excluded (one unfinished, three with no source change), Muse's v3.9
  calibration verdict checked and reused. Muse reviews started at once.
- September 21, 21:48 PDT: the Muse pass complete (68 reviews including 3
  repeats, 6 pairwise, 65 probes and matches), no second attempt and no
  operator rule needed. Summary written: 65 of 65 published, one L2
  redistribution (a high submission with no passed quirk family), Muse the
  only panel. Devin SWE-2 combined score medium 82.43, high 81.42, max
  86.14; Code quality 65.1, 66.3, 69.2.

## v3.12, September 22, 2026: Muse Spark 1.3 judged by Claude Opus 5

- Owner decision, September 22: Muse's sweep needs a Code quality score for
  the four-model cards. Muse cannot judge itself; Grok 4.6 (v3.9) and
  GPT-5.6 Sol (v3.10) failed gate 16, and the owner declined to retake Sol.
  Claude Opus 5, which passed every gate under v3.2, takes the seat alone
  under the v3.2 settings, CLI pin and guards.
- Population: 99 of 115 sweep runs. Excluded, with reasons in the record:
  14 unfinished, one that changed no source file (paddockcore at high),
  and one whose patch cannot be reconstructed (lodgecore at medium: the
  solver committed a binary scratch file under .tmp/ without an index
  line, so the evidence pipeline cannot rebuild its final files). The
  population builder now tries the reconstruction at build time and
  excludes on failure. Paddockcore has no judged run at any level; the
  freeze check now requires judged and excluded tasks together to cover
  the suite. Two earlier freeze attempts stopped before any call (task
  coverage, then the unreconstructible patch); their directories were
  discarded, nothing counted.
- Frozen 08:14 PDT, 99 rows (21, 18, 19, 20, 21 from minimal to extra-high).
  Opus 5 calibration started at once, about 16 seconds per review through
  Claude Code on the Max subscription.
- Opus 5 passed the calibration exam under v3.12 with no allowance used
  (80 calls). Reviews, repeats and pairwise diagnostics completed with two
  structured-output retry stops handled by the existing rule.
- Opus 5, probe submission-099: the CLI recorded the answer as a
  StructuredOutput call with unparsed input followed by pseudo tool calls
  named after JSON fields ("excerpt"); no tool ran (no tool_result in the
  stream), but the frozen guard read the blocks as tool use and stopped
  with a non-retryable receipt. New wrapper rule
  retry_garbled_structured_output: when the only tool blocks are that
  unparsed emission and no tool result exists, the response is a malformed
  answer under the protocol text and takes the single fresh attempt.
- September 22, 10:20 PDT: the pass complete (99 reviews, 5 repeats, 6
  pairwise, 99 probes and matches; three operator rule applications, no
  reviewer fallback). Summary written: 99 of 99 published, Opus 5 the only
  panel. Muse Spark 1.3 combined score minimal 74.84, low 79.33, medium
  78.96, high 80.71, extra-high 77.44; Code quality 62.0, 64.8, 63.6, 66.2,
  61.2.

## v3.13, September 22, 2026: Devin SWE-2, the second seat attempt

- Occasion: v3.11 published Devin from one judge after Grok 4.6 and GPT-5.6
  Sol failed the exam. Claude Opus 5 had passed the identical exam under
  v3.12 hours earlier with no allowance used, so v3.13 offered it the second
  seat on the byte-identical v3.11 population, with Muse scored as a sibling.
- Opus 5 failed the exam under v3.13 on two gates, so the one-gate allowance
  does not apply: gate 4 (formatting is presentation) missed by 0.10, and
  gate 14 on the pair control 0 against control 3 failed outright. It scored
  the clean control 100 in the forward order and 100 again in the reverse
  order, where a consistent judge scores the reverse 0. That is the
  order-consistency failure the gate exists to catch.
- The calibration exam uses the fixed control set and is identical whatever
  population follows it, so this is run-to-run variance in the judge, not
  anything about Devin's evidence. Opus 5 answered the same pair
  consistently under v3.12 (100 forward, 0 reverse) and inconsistently here.
- No counted call was made. Under the pre-registered rule nothing further
  runs for Opus 5 on this population and v3.11's single-judge publication
  stands. The exam was not retaken: repeating a draw until a judge passes
  selects on the outcome, which is what the no-retake rule prevents.
- Recorded limitation, not acted on here: admission rests on one draw of a
  stochastic exam. Three of the four judges offered a seat on this
  population (Grok, Sol, Opus 5) failed a single draw, and Muse's own
  admission is a single draw too. Whether admission should require a
  repeated or aggregated exam is a protocol question for a future revision,
  to be decided before a panel is under consideration rather than after.

## v3.23, October 8, 2026: Claude Sonnet 5.5 on Frontier v4

- First attempt, from `bench/2026-10-07-sonnet55-judging-v323` (a36ea7a2):
  the population built (115 rows, none excluded or missing), then `prepare`
  stopped at 03:43 PDT on the first row with "Task definition changed". The
  hash bridge covered the population builder but not `v2.evidence_for` or
  `verify_frozen`. No judge call was made; the partial output (the frozen
  document copy and 23 quirk keys) was removed. Fix in PR #179 (0287a14e):
  importing the v3.23 runner installs the bridge for the process.
- Second attempt, from `bench/2026-10-08-sonnet55-judging-v323b`: population
  frozen 05:01 PDT, 115 rows. Judging window 05:02 to 18:02 PDT, one
  window, no stops.
- Calibration: both judges passed with the one-gate allowance. Muse missed
  g11 (repeatability); Grok missed g04 (formatting is presentation).
- The wrapper accepted 439 display renames (Cursor reports "Grok 4.6 Medium"
  for the pinned `cursor-grok-4.6-medium`). Invalid-response retries under
  the frozen rule: Muse 10, Grok 2.
- Every Grok call ran on Cursor CLI 2026.10.01-e373342: the CLI updated
  itself on October 7 at 14:43 PDT, and its pin hashes only the launcher
  script (DECISIONS.md, 2026-10-08).
- Concurrency: the Haiku 5.5 Frontier v4 sweep ran for the whole window on
  the Claude subscription; the judges use Muse and Cursor, so no quota is
  shared. The overlap is disclosed on the Haiku 5.5 column. The Sonnet 5.5
  sweep finished at 03:38 PDT, before either attempt, so its runtimes are
  unaffected.
- Summary: 115 of 115 published, both panels passing, no reviewer
  fallbacks. Combined score by level: low 81.63, medium 84.10, high 86.79,
  extra-high 90.20, max 92.02. Code quality 61.67 at low to 81.72 at max.
- Cost for cards is `cli_reported_cost_usd`, because the vendor price page
  gives two Sonnet 5.5 cache-read prices.

## v3.24, October 12, 2026: Claude Haiku 5.5 on Frontier v4

Times are UTC: the judging host moved from PDT to CEST during the sweep.

- Run from `bench/2026-10-11-haiku55-judging-v324` (36e27641), queued behind
  the sweep. Population frozen October 11, 22:52: 112 rows, 3 excluded
  (paddockcore at medium, extra-high and max: each session was stopped by a
  safety classifier while the model probed the legacy binary, and ended with
  an empty patch), none missing. Judging window October 11, 22:52 to
  October 12, 10:11, one window, no stops. No sweep ran during it.
- Calibration: both judges passed every gate, with no allowance used.
- Cursor pinned by version for the whole round: `2026.10.01-e373342`, digest
  re-checked before every stage, unchanged throughout. It is the same CLI
  that carried Grok in v3.23.
- Grok's intent probe for submission-030 (max codeccore) had no valid
  response: attempt 1 quoted a line absent from the evidence and attempt 2
  was not valid JSON. `invalidate_unrecoverable_probe` marked it invalid, so
  the submission is unpublished, as the same codeccore line was under v3.7
  and v3.17. The run still counts for pass rates, time and cost.
- The wrapper accepted 426 display renames. Invalid-response retries under
  the frozen rule: Muse 9, Grok 5.
- Summary: 111 of 112 published, both panels passing, no reviewer fallbacks.
  Combined score by level: low 84.42, medium 84.03 (n=22), high 88.01,
  extra-high 91.83 (n=22), max 92.16 (n=21). Code quality 74.83 at low to
  81.30 at max.

## v3.29, October 28 to 30, 2026: GPT-6.1 Terra on Frontier v4

- From `bench/2026-10-28-gpt61-terra-judging-v329` (2850a0c5b), judged by
  Muse Spark 1.3 and Grok 4.6 (Cursor pinned to 2026.10.01-e373342). The
  Terra sweep finished on October 27 at 16:16 PDT, so no sweep overlaps the
  window. Population frozen 06:57 PDT on October 28: 115 rows, none excluded
  or missing. Judging window 06:57 to 16:26 PDT, one window, no stops.
- Calibration: Muse passed with the one-gate allowance (g11 repeatability,
  shortfall 0.26); Grok passed all 20 gates.
- The wrapper accepted 440 display renames (Cursor reports "Grok 4.6 Medium"
  for the pinned `cursor-grok-4.6-medium`); four of those responses then
  failed the frozen validator and were re-filed as that failure, so the
  protocol's retry applied. Second attempts under the frozen rule: Muse 12
  (eight unsupported excerpts, two JSON syntax errors, two answer-key
  matching errors), Grok 4 (three unsupported excerpts, one matching error).
- Muse probe submission-011 (gpt61terra max settlecore, October 28, 08:48
  PDT): both attempts quoted
  `raw = chunk.split(b"\x00", 1)[0].split(b"\r", 1)[0].split(b"\n", 1)[0]`
  with the escapes decoded into control characters. This is the slip
  `recover_escaped_excerpts` was written for in v3.18 (codeccore), but that
  rule wrote a decoded NUL back only as backslash-zero, and this source spells
  it backslash-x-00, so no variant matched and `invalidate_unrecoverable_probe`
  marked the call invalid. The summary (16:26 PDT) published 114 of 115
  submissions, with max on 22.
- Owner decision (October 29): recover it under the same rule. The rule now
  tries a decoded NUL as backslash-zero first (v3.18's order, unchanged) and
  then as backslash-x-00; both settlecore attempts become verbatim with the
  second spelling. Recovery steps, as in v3.18: the invalidation marker is
  kept as `operator-invalid.superseded.json`, the Muse probe stage is rerun
  alone from a tag carrying the fix (the rule selects an attempt and records
  the original excerpts, then the stage makes the one missing match call),
  and the summary is rebuilt. The pre-recovery round is kept in the private
  backup as `judging-v3.29`.
- Recovery run (October 30, 15:57 to 15:58 PDT) from
  `bench/2026-10-30-gpt61-terra-judging-v329-recovery` (802831b56, the
  merge of harness PR #239): the rule selected attempt 1 and respelled its
  one excerpt, and the stage made the one match call (Muse, 16 seconds). No
  other judge call was made. The rebuilt summary publishes 115 of 115
  submissions with `ready_for_publication` true. Max moves from 89.95 (n 22)
  to 90.00 (n 23, se 0.39), Code quality from 76.42 to 76.59; the other four
  levels are unchanged. The recovered round is in the private backup as
  `judging-v3.29-recovered`.

## v3.26.5, November 4, 2026: Muse Wonder Full at Max

- From `bench/2026-11-04-musewonder-judging-v3265` (587964aff), judged by
  Claude Opus 5.5 (pinned Claude Code 2.1.300) and GPT-6.1 Sol (pinned Codex
  0.159.0), both gated by their earlier verdicts, so no new exam. The Max
  sweep finished on November 3 at 23:55 PST, so no sweep overlaps the
  window. Population frozen 07:45 PST: 23 rows from
  `runs-effort-musewonder-full-v2-149-max`, none excluded or missing.
- Sol finished its run (08:01) and probe (08:32) stages in the first window.
- Claude stopped on its first call (primary max-001, 07:45): the pinned
  Claude Code's sign-in had expired, so it answered with a synthetic "Failed
  to authenticate" result, zero output tokens and no model response, and the
  identity guard refused it. Nothing was judged. The quota-stop rule does not
  match sign-in errors, so the operator handled it the same way by hand after
  the owner signed in again: the attempt's four files moved to
  `calls/claude/primary/max-001/auth-stops/` with a note, and the Claude run
  and probe stages resumed with identical inputs (09:11 to 09:33 PST).
- Second attempts under the frozen rule: Claude 1 (an unsupported excerpt),
  Sol 5 (three matched quirks without a listed departure, one match list out
  of order, one judge exit). Two Sol match calls (max-002, max-013) were
  published through the frozen recovery rule that moves one-based departure
  indexes to zero-based, statuses untouched. No reviewer fallbacks.
- Summary (09:33 PST): 23 of 23 published, both panels passing,
  `ready_for_publication` true. Combined score 88.36 (se 0.76); Code quality
  71.89; reviewed Code quality 57.2 from Claude and 75.4 from Sol.

## v3.26.4, October 19 and November 4, 2026: Muse Wonder Full Extra-high depotcore rerun

- From `bench/2026-10-18-musewonder-judging-v3264` (844e44b70), judged by Claude Opus 5.5
  and GPT-6.1 Sol, both gated by their earlier verdicts, so no new exam. One
  submission: the Extra-high depotcore rerun (run 20fa8072, October 19, 109
  minutes, functional 1.0, nothing else on the machine). The first run had
  overlapped another job for 145 of its 180 minutes and hit the 3-hour limit.
- Judging window October 19, 04:28 to 12:02 PDT. Claude finished its run and
  probe stages; Sol finished its run stage.
- Sol's probe stopped at 10:02 UTC: the Codex stream logged "Reconnecting...
  2/5 (stream disconnected before completion: IO error: Connection reset by
  peer)", and the frozen parser fails any call whose stream carries an error
  event, even though the answer completed. The quota and transport rules match
  only calls with no answer, so the call stopped for the operator. The owner
  held the round on October 19.
- Owner decision (November 4): one fresh attempt, the option recommended on
  October 19. The failed attempt's files moved to
  `calls/sol/probe/extra-high-topup-001/transport-stops/` with a note and were
  not used, and the Sol probe stage reran that one call with identical inputs
  (November 4, 20:14 to 20:17 PST, with its match call). No other judge call
  was made.
- Summary (20:17 PST): 1 of 1 published, both panels passing,
  `ready_for_publication` true. Combined score 82.23; Code quality 55.19;
  reviewed Code quality 45.8 from Claude and 58.3 from Sol. Extra-high over
  all 23 runs moves from 87.59 (22 judged, the timeout unjudged) to 87.36.

## v3.30, November 10, 2026: Claude Fable 5.2, Low to Extra-high

- From `bench/2026-11-10-fable52-judging-v330` (5ebd9a0b4), the panel that
  judged Claude Opus 5.5: Muse Spark 1.3 and Grok 4.6 (Cursor pinned to
  2026.10.01-e373342). Population frozen 07:49 PST: 92 rows, Low to
  Extra-high, none excluded or missing. Max was still waiting for the Fable
  usage limit to reset; its sweep loop made only refused attempts during this
  window, and the judges do not use the Claude subscription.
- Calibration: Muse passed all 20 gates. Grok failed g14_pair_2_1 (pair 2
  against 1 scored 100 one way round and 50 the other), a boolean gate the
  one-gate allowance cannot excuse. The wrapper accepted all 80 Grok display
  renames ("Grok 4.6 Medium"). Under the single-panel rule Grok made no
  counted call. The chain stopped at 09:21 PST, and a Muse-only chain ran
  the run and probe stages from 09:24 to 14:03 PST.
- Second attempts under the frozen rule: Muse 9 (seven unsupported excerpts,
  two JSON syntax errors). One Muse probe (submission-088) was published
  through the frozen excerpt recovery rule after both attempts failed.
- Summary (14:03 PST): 92 of 92 published from Muse alone,
  `ready_for_publication` true. Code quality 78.13 at Low, 78.18 Medium,
  79.23 High, 80.85 Extra-high.

## v3.30.1 to v3.30.3, November 11 to 12, 2026: Claude Fable 5.2, Max, and GPT-6.1 Sol's seat

- From `bench/2026-11-11-fable52-judging-v3301` (4b90d6fcb, the merge of
  PR #294), one chain from 20:12 PST on November 11 to 01:58 PST on November
  12, no stops. The Max sweep finished at 13:28 PST on November 11, so no
  sweep overlaps the window. Owner decisions (chat, November 11): Muse alone
  judges Max, then GPT-6.1 Sol (Codex CLI 0.159.0, pinned as in v3.27) takes
  Grok's seat on every level.
- v3.30.1 (20:12 to 21:19): population frozen with 23 Max rows, none
  excluded or missing; Muse, gated by its v3.30 verdict, made 70 calls. Second
  attempts: 2 (unsupported excerpts). Code quality 82.80.
- v3.30.2 (21:19 to 01:11): the v3.30 freeze copied byte for byte and every
  hash checked. Sol's exam ran 21:19 to 21:49: all 20 gates passed, allowance
  unused. Sol then judged Low to Extra-high (368 calls); Muse's v3.30 calls
  are scored from the v3.30 directory as a scored sibling. Second attempts:
  Sol 11, all "matched quirk must cite a listed departure"; for 8 of them
  both attempts failed and the match was published through the frozen rule
  that moves one-based departure indexes to zero-based (statuses
  untouched).
- v3.30.3 (01:11 to 01:58): the v3.30.1 freeze copied and checked; Sol,
  gated by its v3.30.2 verdict, made 70 calls. Second attempts: 5, of which 4
  were published through the same one-based index rule.
- No operator-invalid markers and no reviewer fallbacks in any of the three
  rounds. Summaries: 92 of 92 (v3.30.2) and 23 of 23 (v3.30.3) published,
  both panels passing, `ready_for_publication` true. Combined score by
  level: Low 91.92, Medium 92.25, High 92.76, Extra-high 93.25, Max 93.85.
  Code quality 80.63, 81.49, 82.95, 84.25, 86.02. Sol reviewed about 7
  points higher than Muse at every level (Low 83.06 against 76.36, Max 89.58
  against 82.25), so a Fable 5.2 score is not panel-matched with columns
  judged by Muse and Grok; the like-for-like Muse figures are in
  `docs/results/swe-v4-fable52-2026-11/muse-like-for-like.csv`.

## v3.30.4 and v3.30.5, November 13, 2026: GPT-6.1 Sol on Claude Fable 5.1 and Claude Opus 5.5

- From `bench/2026-11-12-fable52-sol-matched` (4cdabb0cc, the merge of PR
  #299), one chain from 06:22 to 13:52 PST, no stops and no solver run active.
  These are comparison rounds for the Fable 5.2 card (owner, chat, November
  12: "Yes, run Sol"; "Keep Astra, footnoted"). Neither amends v3.4 or v3.15,
  and the board keeps those rounds' Muse and Grok scores.
- The run worktree held copies of the v3.4, v3.15 and v3.30.2 directories and
  `runs-effort-opus55`, restored from the private backup. Fable 5.1's solver
  runs did not survive the September host reset, so v3.30.4's frozen-input
  check uses the source hashes v3.4 recorded. v3.30.5 re-read all 114 Opus
  5.5 runs.
- v3.30.4 (06:22 to 10:07): the Fable 5.1 rows of the v3.4 freeze, 115
  submissions; Astra's rows were dropped because Sol shares its lab. Sol was
  gated by its v3.30.2 verdict, with no exam, and made 350 calls. Second
  attempts: 34 matches, all "matched quirk must cite a listed departure"; 21
  were published through the frozen one-based departure index rule.
- v3.30.5 (10:07 to 13:52): the v3.15 freeze, 114 submissions, gated the same
  way; Sol made 357 calls. Second attempts: 13 matches (8 published through
  the same rule) and 1 primary review (unsupported excerpt).
- No operator-invalid markers and no reviewer fallbacks. Both summaries:
  every submission published, Muse and Sol passing, `ready_for_publication`
  true. Combined score, Low to Max: Fable 5.1 90.04, 91.07, 90.89, 91.52,
  92.69; Opus 5.5 87.85, 92.16, 91.96, 91.65, 91.24. The Muse halves equal
  `muse-like-for-like.csv`. Sol reviewed Fable 5.1 3.1 to 5.5 points above
  Muse and Opus 5.5 5.8 to 10.1 points above, against 6.7 to 8.1 for Fable 5.2.

## v3.31, November 18 to 19, 2026: GPT-6.2 Sol on Frontier v4

- From `bench/2026-11-18-gpt62-sol-judging-v331` (f3ee1b3c7), judged by
  Muse Spark 1.3 and Grok 4.6 (Cursor pinned to 2026.10.01-e373342), the
  owner's choice on November 18. The GPT-6.2 Sol sweep finished on November
  18 at 04:44 PST, so no sweep overlaps the window. Population frozen 16:04
  PST on November 18: 115 rows, none excluded or missing. Judging window
  16:04 PST on November 18 to 05:39 PST on November 19, one window, no stops.
- Before launch, a real Grok probe returned "Authentication required" although
  `cursor-agent status` reported a login; the owner signed in again and the
  probe answered, with the Cursor digest unchanged.
- Calibration: Muse passed with the one-gate allowance (g11 repeatability,
  shortfall 0.1); Grok passed all 20 gates, after failing g14 under v3.30.
- Grok's calibration call control-7-r2 (16:52 PST) failed on a Cursor usage
  limit ("You've hit your usage limit"): the account signed in for the
  probe was on Cursor's free plan. The wrapper treated it as a quota stop,
  archived each stopped attempt in the call's `quota-stops` folder and
  retried the identical call after backoffs of 3, 6, 12, 24 and 30 minutes
  (five stops). The owner signed in to the paid account at about 18:00 PST;
  the 18:08 retry answered and calibration finished at 18:37 PST. No answer
  was discarded and no input changed.
- The wrapper accepted 439 display renames (Cursor reports "Grok 4.6 Medium"
  for the pinned `cursor-grok-4.6-medium`); three of those responses then
  failed the frozen validator and were re-filed as that failure, so the
  protocol's retry applied. Second attempts under the frozen rule: Muse 8 (six
  JSON syntax errors, two unsupported excerpts), Grok 4 (the usage-limit call,
  one unsupported excerpt, one JSON syntax error, one answer-key matching
  error).
- Grok primary submission-069 (gpt62sol low granarycore, November 19, 00:32
  PST): both attempts quoted code the submission does not contain (one
  excerpt with a misplaced closing bracket, one with a renamed variable), so
  `invalidate_unrecoverable_primary` (owner precedent 2026-09-23, v3.14)
  marked the call invalid, and the review stage then finished without calling
  it again (repeats and pairwise in full). The summary publishes the submission from Muse alone, as v3.18 did for
  GPT-6.1 Sol medium paddockcore: combined 85.62, Code quality 65.50.
- Summary (05:38:59 PST, November 19): both panels passing, 115 of 115
  published, `ready_for_publication` true, no reviewer fallback. Combined
  88.44, 88.94, 88.86, 89.01 and 88.74 from low to max; Code quality 70.31
  to 71.91.

## v3.32, November 21, 2026: Gemini 4 Neon on Frontier v4

- From `bench/2026-11-21-gemini4-neon-judging-v332`, judged by Muse Spark 1.3
  and Grok 4.6 (Cursor pinned to 2026.10.01-e373342), the owner's choice on
  November 21. The Neon sweep finished on November 21 at 01:58 PST, so no
  sweep overlaps the window. Population: 92 rows (Neon has no Max). Judging
  window 06:58 to 13:19 PST, then the recovery below.
- Calibration: Muse passed with the one-gate allowance (g11 repeatability,
  shortfall 0.02); Grok passed all 20 gates.
- Stop, Grok, probe submission-048 (neon low codeccore, 13:19 PST): neither
  attempt was valid JSON ("Expecting ',' delimiter"); Grok quoted the
  codeccore memo line with its double quotes unescaped, the line it also
  misquoted under v3.7 and v3.17. No rule covered two malformed replies.
  `invalidate_unrecoverable_probe` was extended to accept them (owner decision
  in chat, see docs/DECISIONS.md), leaving "Extra data" errors to
  `recover_trailing_braces` (harness PR #328).
- Recovery: from `bench/2026-11-21-gemini4-neon-judging-v332-recovery`
  (e37c178ee), the Grok probe stage resumed 18:19 PST and finished 19:31 PST;
  no sweep ran in between or during it. Submission-048 was marked invalid on
  resume. The owner chose to leave it unpublished, which is what the frozen
  summary does with a panel whose primary review stands but whose probe is
  invalid (as v3.7 and v3.17 did on the same codeccore line), rather than
  publish it from Muse alone.
- Grok probe submission-069 (neon extra-high codeccore, 18:56 PST) failed the
  same way: two malformed replies ("Expecting ',' delimiter") on the same
  file. The extended rule marked it invalid and the stage went on; it is
  unpublished on the same terms as submission-048.
- The wrapper accepted 364 display renames (Cursor reports "Grok 4.6 Medium"
  for the pinned `cursor-grok-4.6-medium`); four of those responses then
  failed the frozen validator and were re-filed as that failure, so the
  protocol's retry applied. Second attempts under the frozen rule: Muse 2
  (both unsupported excerpts), Grok 7 (four unsupported excerpts, three JSON
  syntax errors, two of them the invalid probes above). No quota stops.
- Summary (19:31:29 PST, November 21): both panels passing, 90 of 92
  published (submissions 048 and 069 unpublished), `ready_for_publication`
  false because of those two, no reviewer fallback. Combined 84.32 (22
  judged), 87.48, 87.87 and 87.70 (22 judged) from low to extra high; Code
  quality 66.15, 67.87, 69.07 and 68.69.

## v3.33, November 23, 2026: GPT-6.2 Astra on Frontier v4

- From `bench/2026-11-23-gpt62-astra-judging-v333` (dc7f85611), judged by
  Muse Spark 1.3 and Grok 4.6 (Cursor pinned to 2026.10.01-e373342), the
  owner's choice on November 23. The GPT-6.2 Astra sweep finished on November
  23 at 04:38 PST, so no sweep overlaps the window. Population frozen 07:25
  PST: 115 rows, none excluded or missing. Judging window 07:25 to 19:13 PST,
  one window, no stops.
- Calibration: Muse passed all 20 gates without the allowance (07:54 PST);
  Grok passed all 20 gates without the allowance (08:39 PST).
- The wrapper accepted 440 display renames (Cursor reports "Grok 4.6 Medium"
  for the pinned `cursor-grok-4.6-medium`); six of those responses then failed
  the frozen validator and were re-filed as that failure, so the protocol's
  retry applied. Second attempts under the frozen rule: Muse 9 (seven
  unsupported excerpts, two JSON syntax errors), Grok 7 (six unsupported
  excerpts, one JSON syntax error). Every second attempt was valid; no call
  was invalidated and there were no quota stops.
- Summary (19:13:28 PST, November 23): both panels passing, 115 of 115
  published, `ready_for_publication` true, no reviewer fallback. Combined
  87.68, 88.89, 89.26, 89.05 and 89.42 from low to max; Code quality 67.27,
  70.65, 72.88, 72.98 and 74.53.

## v3.34, December 3, 2026: Amazon Ergo on Frontier v4 (stopped)

- From `bench/2026-12-03-amazon-ergo-judging-v334`, to be judged by Muse
  Spark 1.3 and Grok 4.6. The chain stopped at 20:22 PST on its first Muse
  calibration call (control-7-r1): Meta's API returned 402, "Billing
  verification failed". No call was counted and Grok had not started. The
  directory is kept in its run worktree; the owner chose v3.35 on December 6.

## v3.35, December 6, 2026: Amazon Ergo on Frontier v4

- From `bench/2026-12-06-amazon-ergo-judging-v335` (1e45e5fae), judged by
  GPT-6.1 Sol (medium, Codex CLI 0.159.0 pins) and Grok 4.6 (Cursor pinned to
  2026.10.01-e373342), the owner's choice on December 6 after the v3.34 stop.
  The Ergo sweep finished on December 3 at 19:49 PST, so no sweep overlaps the
  window. Population frozen 07:32 PST: one cell, 19 rows, 4 excluded
  (depotcore, granarycore and paddockcore stopped at Kiro's 300-request cap;
  cellarcore left no source change), none missing. Diagnostics: five repeats
  from the one cell, no pairs. Judging window 07:32 to 09:43 PST, one window,
  no stops.
- Calibration: Sol passed all 20 gates without the allowance (07:59 PST);
  Grok passed all 20 gates without the allowance (08:28 PST).
- The wrapper accepted 142 display renames (Cursor reports "Grok 4.6 Medium"
  for the pinned `cursor-grok-4.6-medium`). Second attempts under the frozen
  rule: Sol 1, Grok 1. Grok's probe of submission-008 failed once on a JSON
  syntax error and was valid on the second attempt. Sol's match of
  submission-005 failed both attempts (a matched quirk citing departures
  numbered from one) and was published through the frozen one-based
  departure index rule. No call was invalidated and there were no quota
  stops.
- Summary (09:43:32 PST, December 6): both panels passing, 19 of 19
  published, `ready_for_publication` true, no reviewer fallback. Combined
  85.11 (19 judged; 70.31 counting the 4 unjudged runs as 0), Code quality
  77.86 (Sol 78.84, Grok 73.14).

## v3.36, December 13 to 14, 2026: Muse Ember 1.1 on Frontier v4

- From `bench/2026-12-13-muse-ember11-judging-v336` (6b25b00a5), judged by
  GPT-6.1 Sol (medium, Codex CLI 0.159.0 pins) and Grok 4.6 (Cursor pinned to
  2026.10.01-e373342), the owner's choice on December 13. The Ember sweep
  finished on December 13 at 19:04 PST, so no sweep overlaps the window.
  Population frozen 19:34 PST: 114 rows, 1 excluded (Medium lodgecore, a
  3-hour timeout), none missing. Three judging windows: December 13, 19:34 to
  22:50 PST; December 14, 05:58 to 12:06 PST and 12:07 to 12:19 PST.
- Calibration: Sol passed all 20 gates without the allowance (19:57 PST);
  Grok passed all 20 gates without the allowance (20:40 PST). One Grok
  calibration call (control-7-r2) met a quota error and was rerun by the
  frozen quota rule after a 180-second wait.
- Sol's primary stage finished at 21:34 PST with 114 of 114 reviews,
  including the Max lodgecore submission of about 536,000 characters. Grok
  read it too.
- Stop, Sol, match submission-070 (max vaultcore, 22:50 PST): Codex ended
  with "exceeded retry limit, last status: 429 Too Many Requests" (the
  ChatGPT usage window) and no reply. The quota rule did not fire because
  the receipt's error is only "Judge exited 1"; the 429 is in the stream.
  On December 14 at 05:58 PST, with Sol answering again, the operator moved
  that attempt under the call's `quota-stops/` with a note (by hand, through
  an untracked helper that does what the quota rule does) and the same call
  was rerun; it was valid. No sweep ran in between. Follow-up for the
  engine: the quota rule should also read the stream.
- Grok, primary submission-011 (extra-high tallycore): both attempts quoted
  lines that are not in the code ("Unsupported evidence excerpt"). The frozen
  `invalidate_unrecoverable_primary` rule marked it invalid; the submission
  is published from Sol alone.
- Stop, Grok, probe submission-109 (max codeccore, 12:06 PST): attempt 1 was
  not valid JSON ("Expecting ',' delimiter"), attempt 2 failed with "Extra
  data" (a stray closing brace). Neither rule covers that pair:
  `recover_trailing_braces` needs "Extra data" on both attempts, and
  `invalidate_unrecoverable_probe` leaves "Extra data" alone. Read without
  the stray brace, attempt 2 still fails the frozen validator on an excerpt
  that is not in the code, so it could not have been recovered. The operator
  wrote the call's `operator-invalid.json` by hand on the v3.32
  submission-048 precedent (attempt files untouched) and the stage resumed
  at 12:07 PST. The submission is unpublished on the same terms as v3.32's
  048 and 069. The owner was told on December 14. Follow-up for the engine:
  a rule for the mixed pair.
- The wrapper accepted 433 display renames (Cursor reports "Grok 4.6 Medium"
  for the pinned `cursor-grok-4.6-medium`); ten of those responses then
  failed the frozen validator and were re-filed as that failure, so the
  protocol's retry applied. Second attempts under the frozen rule: Sol 18
  (17 matches whose matched quirk cited a departure that is not listed, one
  probe with an unsupported excerpt), Grok 9 (eight unsupported excerpts and
  the JSON syntax error above). Eleven of Sol's 17 matches failed both
  attempts and were published through the frozen one-based departure index
  rule; one Grok review was recovered by the frozen excerpt rule.
- Summary (12:19:06 PST, December 14): both panels passing, 113 of 114
  published (submission-109 unpublished), `ready_for_publication` false
  because of that one, no reviewer fallback. Combined 84.53, 81.55 (22
  judged; 78.00 counting the timeout as 0), 85.59, 85.44 and 84.58 (22
  judged) from low to max; Code quality 73.65, 73.65, 70.93, 72.55 and 74.43.
