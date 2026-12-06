# Amazon Ergo 1.0 on VulcanBench Frontier v4

Amazon Ergo 1.0 (`amazon-ergo`) in its native harness, Kiro CLI 3.8.1, on the
owner's Kiro Pro+ plan. One column at Kiro's default effort, 23 tasks, run
from `bench/2026-12-03-amazon-ergo-frontier-v4-default`. Code quality under
protocol v3.35, run from `bench/2026-12-06-amazon-ergo-judging-v335`.

| | Amazon Ergo 1.0, default |
|---|---|
| Runs | 23 |
| Solved (functional 1.0) | 14 |
| Mean functional score | 0.833 |
| Combined score (19 judged) | 85.11 ± 2.82 |
| Combined, 4 unjudged runs as 0 | 70.31 |
| Code quality (19 judged) | 77.86 ± 1.07 (GPT-6.1 Sol 78.84, Grok 4.6 73.14) |
| Mean minutes per task | 26.5 |
| Kiro credits | 1,637.3 scored (71.2 per task), plus 75.5 on one discarded attempt |

Files:

- [comparison.json](comparison.json): the frozen judging population (19
  rows, 4 excluded, none missing), with each run's Kiro credit receipt.
- [ergo-vs-frontier.png](ergo-vs-frontier.png) (and `.svg`): the comparison
  card, Ergo beside each frontier lab's best published column.
- [ergo-vs-frontier.csv](ergo-vs-frontier.csv): the table behind the card.
- [ergo-vs-frontier.json](ergo-vs-frontier.json): source hashes for the card.

The card is built by
[scripts/cii-v4-board/make_ergo_vs_frontier_card.py](../../../scripts/cii-v4-board/make_ergo_vs_frontier_card.py)
and the population by
[scripts/cii-v4-board/build_ergo_population.py](../../../scripts/cii-v4-board/build_ergo_population.py).
The judging round is logged in
[docs/judging/maintenance-v3-operations.md](../../judging/maintenance-v3-operations.md)
(v3.34 and v3.35); the decisions behind the run are in
[docs/DECISIONS.md](../../DECISIONS.md) (the 2026-12-01 Kiro entry and its
amendments, and the 2026-12-03 and 2026-12-06 judging entries).

## Disclosures

1. **One column, not an effort sweep.** Kiro offered Low to Max for Ergo
   until 2026-12-02 15:25 PST, then withdrew the setting for Ergo only. A
   saved effort level never proved the level reached the model, so the
   owner chose one column at Kiro's default (run without `--effort`; every
   run's session records no effort level). The 23 Low runs and 5 Medium
   runs from before the withdrawal are kept as unpublished evidence.
2. **No price.** Kiro reports plan credits, not tokens, so there is no
   API-equivalent cost. The card shows minutes per task instead of cost.
3. **Hedgecore ran twice.** Its first attempt ended when Kiro stopped the
   turn on one reply's output limit (`max_tokens`, 75.5 credits), a stop the
   adapter does not grade. The owner allowed the rerun, which solved it. The
   first attempt is kept unscored.
4. **Three runs hit Kiro's 300-request turn cap** (depotcore, granarycore,
   paddockcore). They are graded for function like timeouts and are not
   judged for Code quality.
5. **Cellarcore scored 0 on a format failure.** Ergo wrote a file-write tool
   call as plain reply text, and Kiro ended the turn after 2 minutes. The
   run is graded as is and, with no source change, is not judged.
6. **19 of 23 runs judged.** The combined score is over the 19 judged runs,
   as on the board; counting the 4 unjudged runs as 0 gives 70.31.
7. **Different judge panel.** Ergo's Code quality is the mean of GPT-6.1 Sol
   and Grok 4.6. GPT-6.2 Astra, GPT-6.2 Sol and Gemini 4 Neon were judged by
   Muse Spark 1.3 and Grok 4.6; Claude Fable 5.2 and Grok 4.7 by Muse Spark
   1.3 and GPT-6.1 Sol. Ergo shares one judge with each.
8. **The first judging round stopped.** v3.34 (Muse Spark 1.3 and Grok 4.6)
   stopped on its first call when Meta's API returned a billing error; no
   call was counted. v3.35 replaced Muse with GPT-6.1 Sol and changed
   nothing else.
9. **Ergo is marked Experimental in Kiro** and billed at 1.2 times the
   standard credit rate.
