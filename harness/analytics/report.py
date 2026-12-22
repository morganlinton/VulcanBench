"""The analysis report: what was found, how often, and the steps that show it."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from harness.analytics.agreement import write_review
from harness.analytics.analyze import Finding, Outcome, Plan, tally
from harness.analytics.load import Run
from harness.analytics.page import document, esc, outcome, write_run_pages
from harness.analytics.recipes import UNCLEAR, Recipe
from harness.analytics.signals import FLAGS, Signals


def _step_link(page: str, step: str, other: str) -> str:
    number = step[1:] if step[:1] in "SAB" and step[1:].isdigit() else ""
    target = other if step.startswith("A") else page
    if not number or not target:
        return f'<span class="ref">{esc(step)}</span>'
    return f'<a class="ref" href="{esc(target)}#S{number}">{esc(step)}</a>'


def _finding_card(finding: Finding, pages: dict[str, str], by_id: dict[str, str]) -> str:
    page, other = pages.get(finding.path, ""), by_id.get(finding.other_run_id, "")
    quotes = "".join(
        f"<blockquote>{_step_link(page, e['step'], other)} {esc(e['quote'])}</blockquote>"
        for e in finding.evidence
    )
    seen = "" if finding.shown >= 1 else f" The model saw {finding.shown:.0%} of the steps."
    link = f'<a href="{esc(page)}">{esc(finding.task_id)}</a>' if page else esc(finding.task_id)
    return (
        f'<div class="card"><p><b>{link}</b> {outcome(finding.solved)} '
        f'<span class="dim">{esc(finding.column)}, {esc(finding.confidence)} confidence.{seen}</span></p>'
        f"<p>{esc(finding.summary)}</p>{quotes}</div>"
    )


def _recipe_section(
    recipe: Recipe,
    findings: list[Finding],
    plan: Plan,
    pages: dict[str, str],
    by_id: dict[str, str],
) -> list[str]:
    mine = [f for f in findings if f.recipe == recipe.name]
    good = [f for f in mine if f.supported]
    sent = sum(r.recipe.name == recipe.name for r in plan.requests)
    scope = f"{sent} of {plan.qualified[recipe.name]} matching runs read"
    parts = [f"<h2>{esc(recipe.title)}</h2>", f'<p class="dim">{esc(recipe.about)} {scope}.</p>']
    if not good:
        return [*parts, "<p>Nothing to report.</p>"]
    counts = Counter(f.label for f in good)
    rows = "".join(
        f'<tr><td>{esc(label)}</td><td class="n">{n} of {len(good)}</td>'
        f"<td>{esc(recipe.labels.get(label, 'The recording does not show enough to say.'))}</td></tr>"
        for label, n in counts.most_common()
    )
    parts.append(
        '<div class="scroll"><table><tr><th>Answer</th><th>Runs</th><th>Meaning</th></tr>'
        f"{rows}</table></div>"
    )
    if len(mine) > len(good):
        parts.append(
            f'<p class="dim">{len(mine) - len(good)} more answers are not counted, because none of '
            "their quotes could be found in the trace.</p>"
        )
    for label, _ in counts.most_common():
        cards = "".join(_finding_card(f, pages, by_id) for f in good if f.label == label)
        is_open = " open" if label != UNCLEAR and counts[label] <= 5 else ""
        parts.append(
            f"<details{is_open}><summary><b>{esc(label)}</b> ({counts[label]})</summary>{cards}</details>"
        )
    return parts


def _signal_table(runs: list[Run], signals: dict[int, Signals]) -> str:
    counts = Counter(flag for s in signals.values() for flag in s.flags)
    if not counts:
        return "<p>No run was flagged.</p>"
    rows = "".join(
        f'<tr><td class="n">{n} of {len(runs)}</td><td>The run {esc(FLAGS.get(flag, flag))}.</td></tr>'
        for flag, n in counts.most_common()
    )
    return f'<div class="scroll"><table><tr><th>Runs</th><th>What was measured</th></tr>{rows}</table></div>'


def write_report(
    out: Path,
    runs: list[Run],
    signals: dict[int, Signals],
    recipes: list[Recipe],
    plan: Plan | None,
    result: Outcome | None,
    themes: list[dict[str, Any]],
) -> dict[str, Path]:
    """Write ``report.html``, ``findings.jsonl``, ``summary.json``, trace pages and the review sheet."""
    out.mkdir(parents=True, exist_ok=True)
    findings = result.findings if result else []
    wanted = {f.path for f in findings} | {f.other_run_id for f in findings if f.other_run_id}
    chosen = [
        (r, signals[i])
        for i, r in enumerate(runs)
        if str(r.path) in wanted or r.run_id in wanted or (not findings and signals[i].flags)
    ]
    pages = write_run_pages(out, [(r, s) for r, s in chosen])
    by_id = {r.run_id: pages[str(r.path)] for r, _ in chosen}
    passed = sum(r.solved is True for r in runs)
    parts = [
        "<h1>Trace analysis</h1>",
        f"<p>{len(runs)} runs of {len({r.task_id for r in runs})} tasks, {passed} passed.</p>",
    ]
    if plan is not None and result is not None:
        parts.append(
            f'<p class="dim">Read by {esc(plan.model)}. {result.calls} calls'
            f" (${result.spent_usd:.2f}), {result.from_cache} answers reused.</p>"
        )
        if result.stopped or result.failures:
            why = result.stopped or f"{len(result.failures)} runs got no usable answer"
            parts.append(f'<p class="bad">Incomplete: {esc(why)}.</p>')
    if themes:
        parts.append("<h2>What to fix first</h2>")
        for theme in themes:
            parts.append(
                f'<div class="card"><h3>{esc(theme["name"])}</h3><p class="dim">{theme["count"]} runs, '
                f"{theme['tasks']} tasks</p><p>{esc(theme['what_happens'])}</p><p>Try: {esc(theme['try'])}</p></div>"
            )
    if plan is not None:
        for recipe in recipes:
            parts += _recipe_section(recipe, findings, plan, pages, by_id)
    parts += ["<h2>Measured without a model</h2>", _signal_table(runs, signals)]
    if findings:
        n = write_review(out, findings, recipes, pages)
        parts.append(
            f"<h2>Before you quote these numbers</h2><p>A model wrote the labels. Open review.csv, "
            f"label the {n} sampled runs yourself, then run <code>vulcanbench traces agreement "
            f"{esc(out / 'review.csv')}</code> to see how often it agrees with you.</p>"
        )
    (out / "report.html").write_text(document("Trace analysis", "\n".join(parts)), encoding="utf-8")
    with (out / "findings.jsonl").open("w", encoding="utf-8") as sink:
        for finding in findings:
            sink.write(json.dumps(finding.as_dict(), ensure_ascii=False) + "\n")
    summary = {
        "schema": "vulcanbench.trace-analysis.v1",
        "runs": len(runs),
        "model": plan.model if plan else None,
        "calls": result.calls if result else 0,
        "from_cache": result.from_cache if result else 0,
        "spent_usd": result.spent_usd if result else 0.0,
        "stopped": result.stopped if result else "",
        "failures": result.failures if result else [],
        "counts": tally(findings),
        "themes": themes,
        "flags": dict(Counter(f for s in signals.values() for f in s.flags).most_common()),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return {"report": out / "report.html", "summary": out / "summary.json"}
