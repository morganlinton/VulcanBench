# VulcanBench project notes

## Writing conventions (applies to all written text)

Never use em-dashes ("—", U+2014) in written text: docs and Markdown, commit
messages, PR descriptions, chat replies, reports, charts, social images, or any
other prose a person reads. Text that code renders for readers (chart titles and
labels, card copy, report bodies, UI copy) is written text too.

Code is exempt. Em-dashes are allowed in source files, including comments,
docstrings, string literals, tests and config. The CI check
(`scripts/check_no_emdash.py`) scans prose files only (.md, .mdx, .mdc, .txt).

When you would reach for an em-dash in written text, restructure instead. Use
a comma, a colon, a pair of parentheses, or split into two sentences. A plain hyphen ("-") is fine
for ranges and compound words. En-dashes ("–", U+2013) should also be avoided;
use "to" for ranges (for example "10 to 20", not "10–20").

Keep headings plain (no decorative dashes around them) on shareable assets.

## Suite names

The public name of `tasks/coding-intelligence-index-v4` is **VulcanBench
Frontier v4** (renamed from VulcanBench-SWE v4 on 2026-09-18; URL slugs,
file names and run directories keep `swe-v4` and are never renamed). Its
private routine companion is VulcanBench Routine v1, and the private conduct
suite in the VulcanConduct repo (suite id `conduct-v1`) is VulcanBench Safety v1
(renamed from VulcanConduct v1 on 2026-09-18). Use the public names in
anything user-facing; never write "SWE v4" for new material.

`tasks/frontier-v5` is **VulcanBench Frontier v5** (release 1 published;
resumed 2026-11-19 as the ceiling suite; pivoted 2026-11-21 to a grid of
worklist environments, six languages by two repo sizes, frozen 2026-11-28:
[docs/frontier-v5/PLAN-v6.md](docs/frontier-v5/PLAN-v6.md); release 2.0.1,
the grid, is locked in `tasks/frontier-v5-grid` with its environments in the
private repo; it replaced release 2.0.0, locked 2026-11-27, for the launch). The other
public coding suite in progress is **VulcanBench DailyWork v1** (suite id
`dailywork-v1`, in planning:
[docs/dailywork-v1/PLAN.md](docs/dailywork-v1/PLAN.md)), the everyday-work
suite; its engine work comes first. Routine becomes its private holdout.

## Operating decisions

Run-condition decisions (task timeouts, sweep concurrency, and why) are
logged with their evidence in [docs/DECISIONS.md](docs/DECISIONS.md). Read
the relevant entry before changing budgets, concurrency, or sweep launchers,
and add an entry when a decision like that is made. Current: every suite
(Frontier v4, Routine v1 and v2, Safety v1) carries a flat 3-hour task
timeout; sweeps run one task at a time.

How suite building and benchmark runs are kept apart is in
[docs/HOW_WE_WORK.md](docs/HOW_WE_WORK.md): engine changes and published
results go in separate PRs (CI enforces it), published suites are frozen by
`tasks/<suite>/suite.lock.json`, and sweeps run from a run worktree pinned to
a `bench/...` tag, never from the checkout being edited. Suite runs refuse
uncommitted changes to harness/, tasks/ or sandbox/; do not pass
`--allow-dirty` for a run whose numbers will be published.

Operator settings live in [vulcanbench.toml](vulcanbench.toml). Effort levels
listed under `[effort].blocked` (currently "ultra") never run on any model,
harness or suite; the harness refuses them before a model call. Do not work
around the block or add an ultra column anywhere.

## Brand: logo and typography

Use these whenever producing anything user-facing or shareable (charts, reports,
social images, docs headers) for VulcanBench.

- **Logo**: [docs/assets/vulcanbench-logo.png](docs/assets/vulcanbench-logo.png)
  is the canonical mark: a white angular layered "V" on a black square
  (1078×1078 PNG, no alpha). Live copy at https://vulcanbench.com/assets/logo.png.
  Present it as a rounded-corner chip (~22% corner radius) next to the wordmark.
  ⚠️ The dashboard favicon (`dashboard/app/favicon.ico`, black circle + white
  triangle) is an outdated placeholder. Do NOT use it as the logo.
- **Wordmark**: "VulcanBench" set in **Chakra Petch SemiBold (600)**, black
  (`#0b0b0b`) on light backgrounds, white on dark. Google Fonts family
  "Chakra Petch"; static per-weight TTFs register as separate families
  ("Chakra Petch", "Chakra Petch Medium", "Chakra Petch SemiBold") in
  matplotlib: address them by those names.
- **Headings / display text**: Chakra Petch (Medium for section titles).
- **Secondary / code face**: IBM Plex Mono (400/500), vulcanbench.com's
  second family.
- **Brand palette**: monochrome black/white. The dashboard app UI accent is
  emerald-500 (`#10b981`), and the dashboard app font is Geist (via
  `next/font`). Those are app-UI choices, not the marketing brand; the
  wordmark face is always Chakra Petch.

## Shareable results charts

The generator for the three-panel suite-v3 results PNG (pass@1 rankings,
speed panel, effort-curve cards, all in brand styling) lives in
[scripts/rankings-chart/](scripts/rankings-chart/). See its README for
usage, aggregation rules, and asset licenses. Per-lab colors: Anthropic clay
`#D97757`, OpenAI `#10A37F`, DeepSeek `#5786FE`, xAI black `#0A0A0A`,
Moonshot dark slate `#44445E` (official Moonshot black collides with xAI, so
slate is the deliberate stand-in). Chart-integrity rules that must survive
edits: per-column run counts (`n=`) and ±1 stderr whiskers stay visible;
partial-coverage columns keep their asterisks; externally sourced columns
(e.g. Opus 5 from Report 10) and list-price cost caveats stay footnoted.
