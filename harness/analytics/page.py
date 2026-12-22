"""Shared look for the HTML pages, and the page that shows one run step by step."""

from __future__ import annotations

import html
from pathlib import Path

from harness.analytics.analyze import task_text
from harness.analytics.load import Run
from harness.analytics.signals import FLAGS, Signals

CSS = """
:root{--ink:#0b0b0b;--dim:#5b5b5b;--line:#dcdcdc;--wash:#f5f5f5;--paper:#fff;--bad:#b42318;--ok:#17663a;--mark:#fff3b0}
@media (prefers-color-scheme:dark){:root{--ink:#f2f2f2;--dim:#a3a3a3;--line:#333;--wash:#181818;--paper:#0b0b0b;--bad:#ff8a7a;--ok:#7bd8a0;--mark:#4a4210}}
*{box-sizing:border-box}
body{margin:0 auto;max-width:1040px;padding:32px 20px 80px;background:var(--paper);color:var(--ink);font:16px/1.55 system-ui,sans-serif}
h1,h2,h3{font-family:"Chakra Petch",system-ui,sans-serif;line-height:1.2;text-wrap:balance}
h1{font-size:30px;margin:0 0 6px}h2{font-size:21px;margin:40px 0 10px}h3{font-size:17px;margin:22px 0 4px}
p{margin:6px 0;max-width:75ch}.dim{color:var(--dim)}.bad{color:var(--bad)}.ok{color:var(--ok)}
a{color:inherit}code,pre,.ref{font-family:"IBM Plex Mono",ui-monospace,monospace;font-size:13px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--wash);padding:10px 12px;margin:6px 0;max-height:420px;overflow:auto;border-radius:6px}
table{border-collapse:collapse;width:100%;margin:10px 0}th,td{text-align:left;padding:7px 12px 7px 0;border-bottom:1px solid var(--line);vertical-align:top}
th{font-weight:600;color:var(--dim);font-size:14px}td.n{font-variant-numeric:tabular-nums;white-space:nowrap}
.scroll{overflow-x:auto}.card{border-top:1px solid var(--line);padding:14px 0}.step{border-top:1px solid var(--line);padding:12px 0}
.step:target{background:var(--mark)}blockquote{margin:6px 0;padding:0 0 0 12px;border-left:2px solid var(--line)}
summary{cursor:pointer}
"""


def private_folder(path: Path) -> Path:
    """Make a folder git will not pick up: reports quote runs and hidden tests."""
    path.mkdir(parents=True, exist_ok=True)
    ignore = path / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    return path


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def document(title: str, body: str) -> str:
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)}</title><style>{CSS}</style></head><body>\n{body}\n</body></html>\n"
    )


def outcome(solved: bool | None) -> str:
    if solved is None:
        return '<span class="dim">not scored</span>'
    return '<span class="ok">passed</span>' if solved else '<span class="bad">failed</span>'


def _pre(text: str, limit: int = 20_000) -> str:
    cut = f"\n[... {len(text) - limit:,} more characters]" if len(text) > limit else ""
    return f"<pre>{esc(text[:limit])}{cut}</pre>"


def run_page(run: Run, signals: Signals | None = None) -> str:
    """One run, readable top to bottom, with an anchor on every step."""
    facts = [run.column, f"{len(run.spans)} steps", run.stop_reason]
    if run.duration_s is not None:
        facts.append(f"{run.duration_s / 60:.1f} minutes")
    if run.cost_usd is not None:
        facts.append(f"${run.cost_usd:.2f}")
    parts = [
        f"<h1>{esc(run.task_id)}</h1>",
        f'<p>{outcome(run.solved)} <span class="dim">{esc(" / ".join(f for f in facts if f))}</span></p>',
    ]
    if run.failing_tests:
        parts.append(f"<p>Failed checks: {esc(', '.join(run.failing_tests[:40]))}</p>")
    for flag in signals.flags if signals else []:
        parts.append(f"<p>This run {esc(FLAGS.get(flag, flag))}.</p>")
    told = task_text(run.task_dir)
    if told:
        parts.append(f"<details><summary>What the agent was told</summary>{_pre(told)}</details>")
    if run.patch:
        parts.append(f"<details><summary>Its final change</summary>{_pre(run.patch)}</details>")
    parts.append("<h2>Steps</h2>")
    if not run.spans:
        parts.append(f'<p class="dim">No steps to show. {esc(run.spans_error)}</p>')
    for s in run.spans:
        head = f'<a class="ref" href="#S{s.index}">S{s.index}</a> '
        if s.kind == "text":
            parts.append(
                f'<div class="step" id="S{s.index}">{head}<b>Agent wrote</b>{_pre(s.text)}</div>'
            )
            continue
        status = f'<span class="{"bad" if s.failed else "dim"}">{esc(s.status)}</span>'
        result = ""
        if s.output:
            is_open = " open" if s.failed or len(s.output) < 1500 else ""
            result = f"<details{is_open}><summary>Result</summary>{_pre(s.output)}</details>"
        parts.append(
            f'<div class="step" id="S{s.index}">{head}<b>{esc(s.tool)}</b> {status}'
            f"{_pre(s.text)}{result}</div>"
        )
    return document(f"{run.task_id} trace", "\n".join(parts))


def write_run_pages(out: Path, runs: list[tuple[Run, Signals | None]]) -> dict[str, str]:
    """Write a page per run. Returns each run's path mapped to its page, relative to ``out``."""
    folder = out / "traces"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("[0-9][0-9][0-9]-*.html"):
        old.unlink()  # pages from an earlier round, which this one replaces
    pages: dict[str, str] = {}
    for number, (run, signals) in enumerate(runs, 1):
        name = f"traces/{number:03d}-{''.join(c if c.isalnum() or c in '-_' else '-' for c in run.run_id)[:80]}.html"
        (out / name).write_text(run_page(run, signals), encoding="utf-8")
        pages[str(run.path)] = name
    return pages
