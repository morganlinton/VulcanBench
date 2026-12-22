# Muse Ember 1.1 on VulcanBench Frontier v4

Muse Ember 1.1 (`muse-ember-1.1`, Meta's smallest model, released
2026-12-08) in its native harness, Muse Code 1.4.28, on the owner's
subscription sign-in in Standard mode. Five effort levels, 23 tasks each,
115 runs, from `bench/2026-12-10-muse-ember11-frontier-v4`. Code quality
under protocol v3.36 (GPT-6.1 Sol and Grok 4.6), run from
`bench/2026-12-13-muse-ember11-judging-v336`.

| | Low | Medium | High | Extra high | Max |
|---|---|---|---|---|---|
| Runs | 23 | 23 | 23 | 23 | 23 |
| Solved (functional 1.0) | 15 | 13 | 15 | 15 | 18 |
| Mean functional score | 0.901 | 0.806 | 0.943 | 0.929 | 0.910 |
| Runs judged | 23 | 22 | 23 | 23 | 22 |
| Combined score | 84.53 ± 2.41 | 81.55 ± 3.20 | **85.59 ± 1.25** | 85.44 ± 1.68 | 84.58 ± 2.59 |
| Code quality | 73.65 ± 1.84 | 73.65 ± 1.67 | 70.93 ± 1.71 | 72.55 ± 2.38 | 74.43 ± 1.89 |
| Code quality, GPT-6.1 Sol | 75.45 | 75.00 | 71.47 | 72.74 | 75.28 |
| Code quality, Grok 4.6 | 67.57 | 66.38 | 64.49 | 68.09 | 69.32 |
| Cost per task (API-equivalent) | $0.079 | $0.084 | $0.093 | $0.136 | $0.099 |
| Mean minutes per task | 16.1 | 22.9 | 19.9 | 29.3 | 25.2 |

High is the best column at 85.59. The whole sweep cost $11.31 at list price
(API-equivalent; see disclosure 1) over 43.5 run-hours.

Files:

- [comparison.json](comparison.json): the frozen judging population (114
  rows, 1 excluded, none missing), with each run's token receipt.
- [ember-vs-frontier.png](ember-vs-frontier.png) (and `.svg`): the
  comparison card, Ember beside Claude Opus 5.5 and GPT-6.2 Sol at all five
  levels, combined score on the left and cost per task on the right.
- [ember-vs-frontier-efforts.csv](ember-vs-frontier-efforts.csv): the table
  behind that card. [ember-vs-frontier.json](ember-vs-frontier.json): its
  source hashes.
- [ember-vs-price-peers.png](ember-vs-price-peers.png) (and `.svg`,
  `-efforts.csv`, `.json`): a second card in the same layout, Ember beside
  the two published models nearest its price, DeepSeek V4.1 Flash and
  GPT-6.1 Terra (owner request, 2026-12-14).

The cards are built by
[scripts/cii-v4-board/make_ember_vs_frontier_card.py](../../../scripts/cii-v4-board/make_ember_vs_frontier_card.py)
and
[scripts/cii-v4-board/make_ember_vs_price_peers_card.py](../../../scripts/cii-v4-board/make_ember_vs_price_peers_card.py),
and the population by
[scripts/cii-v4-board/build_ember_population.py](../../../scripts/cii-v4-board/build_ember_population.py).
The other models' figures on the cards are the published ones, read from
the site's board file. The judging round is logged in
[docs/judging/maintenance-v3-operations.md](../../judging/maintenance-v3-operations.md)
(v3.36); the decisions behind the run are in
[docs/DECISIONS.md](../../DECISIONS.md) (the 2026-12-10, 2026-12-12 and
2026-12-13 Ember entries).

## Disclosures

1. **Subscription sign-in; cost is API-equivalent.** The runs used the
   owner's Muse Code High Usage plan, not an API key, so nothing was billed
   per token. Cost is the reported tokens at Meta's list price for Ember
   ($0.07 input, $0.002 cached input and $0.35 output per million tokens).
   The tokens, model calls and cost are the main agent's. Muse Code 1.4.28
   also made 134 goal-reminder observer calls and 17 context-compaction
   calls of its own, which its session log meters apart and the harness's
   usage record does not count. At the same rates they would add $1.23
   (11%) to the $11.31 (found 2026-12-15 while building the public traces;
   [DECISIONS](../../DECISIONS.md), 2026-12-16 entry).
2. **The scores do not rise with effort level.** High is best and Medium is
   lowest; the other four columns are within about one point of each other,
   inside one standard error.
   Reasoning tokens per task do rise, from about 61,000 at Low to about
   128,000 at Extra high (Max about 93,000), so the levels are not the same
   setting under five names.
3. **One attempt was lost to host sleep and rerun.** The laptop lid was
   closed during Medium lodgecore on 2026-12-11. That attempt is set aside
   unscored, and the task was rerun from the same tag and protocol. The
   rerun hit the 3-hour timeout (functional 0.0). The 43 runs scored before
   the sleep are unaffected.
4. **Medium is judged on 22 of 23.** The Medium lodgecore timeout counts in
   the functional figures and is not judged for Code quality. Counting it
   as 0 gives a Medium combined score of 78.00.
5. **Max is published on 22 of 23.** Grok 4.6's quirk probe for Max
   codeccore failed twice (one reply was not JSON, the other carried a
   stray brace and a quoted line that is not in the code), so that run has
   no published Code quality, as with the two Gemini 4 Neon codeccore runs
   under v3.32. No frozen rule covered that pair of failures; the operator
   marked the probe invalid by hand on the v3.32 precedent. The run solved
   the task. The round's summary therefore reads 113 of 114 published and
   `ready_for_publication` false.
6. **One Extra-high run is published from one judge.** Grok 4.6's review of
   Extra-high tallycore quoted lines that are not in the code on both
   attempts, so the frozen rule marked it invalid and the run's Code
   quality is GPT-6.1 Sol's alone.
7. **Different judge panel.** Muse Spark 1.3 is a Meta model and cannot
   judge a Meta submission, so Ember's Code quality is the mean of GPT-6.1
   Sol and Grok 4.6. Claude Opus 5.5, GPT-6.2 Sol and GPT-6.1 Terra were
   judged by Muse Spark 1.3 and Grok 4.6; DeepSeek V4.1 Flash by Muse Spark
   1.3 and GPT-6.1 Sol. Ember shares one judge with each.
8. **The judging round stopped twice.** GPT-6.1 Sol's seat ran out of its
   ChatGPT usage window on 2026-12-13 at 22:50 PST (one call, no reply) and
   the round sat idle until 05:58 PST the next day, when that call was
   rerun. The second stop was the probe in disclosure 5. No vote was
   discarded in either stop.
9. **Three tasks were never solved at any level**: cellarcore, paddockcore
   and settlecore.
10. **Card notes.** DeepSeek V4.1 Flash was run at Low, High and Max only,
    so it has three points. On the price card it is drawn in dark navy
    rather than its usual blue, which is too close to Meta's.
