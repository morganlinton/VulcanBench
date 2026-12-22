"""``vulcanbench traces``: look at recorded runs, and ask a model about them.

vulcanbench traces scan runs/                                # free: what stands out
vulcanbench traces show runs/<id>                            # read one run
vulcanbench traces recipes                                   # the ready-made questions
vulcanbench traces analyze runs/ --model <provider:model>    # ask them
vulcanbench traces agreement <report>/review.csv             # check the model against you
vulcanbench traces index runs/ && vulcanbench traces sql "SELECT ..."
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from harness.agent.providers import LLMProvider, ProviderError, get_provider, parse_model_spec
from harness.analytics import agreement as agreement_module
from harness.analytics import store
from harness.analytics.analyze import (
    DEFAULT_MAX_CHARS,
    Budget,
    Cache,
    Outcome,
    Plan,
    cost_of_uncached,
    execute,
    find_themes,
    make_plan,
    price_of,
    tally,
    theme_question,
    themes_saved,
)
from harness.analytics.load import Run, load_runs
from harness.analytics.page import private_folder, run_page
from harness.analytics.recipes import Recipe, RecipeError, load, names, question
from harness.analytics.report import write_report
from harness.analytics.signals import FLAGS, Signals, measure_all
from harness.console import add_command, echo, existing_dir, print_table

REPORTS = Path("trace-reports")
CACHE = REPORTS / ".cache"
DB = REPORTS / "traces.db"
MODEL_ENV = "VULCANBENCH_ANALYSIS_MODEL"
#: Asked when no recipe is named: the three questions most people start with.
DEFAULT_RECIPES = ("failure-causes", "fair-grading", "cheating")
DEFAULT_SAMPLE = 30
DEFAULT_MAX_COST = 5.0
#: Claude Code takes its prompt as one command-line argument, which Linux caps at 128 KB.
CLI_MAX_CHARS = 90_000
KEYS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "xai": "XAI_API_KEY",
    "zai": "ZAI_API_KEY",
    "kimi": "MOONSHOT_API_KEY",
    "qwen": "DASHSCOPE_API_KEY",
}


def fail(message: str, code: int = 1) -> SystemExit:
    print(message, file=sys.stderr)
    return SystemExit(code)


def resolve_model(model: str | None) -> str:
    """The analysis model: the flag, else the environment. Refuses early when its key is missing."""
    spec = model or os.environ.get(MODEL_ENV) or ""
    if not spec:
        raise fail(
            "Choose the model that reads the traces, for example --model anthropic:<model> or "
            f"--model openai:<model>.\nIt uses your own API key. Set {MODEL_ENV} to stop repeating it."
        )
    try:
        provider, _ = parse_model_spec(spec)
        get_provider(spec)
    except (ValueError, ProviderError) as exc:
        raise fail(str(exc)) from exc
    key = KEYS.get(provider)
    if key and not os.environ.get(key):
        raise fail(f"{spec} needs {key}. Set it in your shell; it is never written to a report.")
    return spec


def load_or_fail(paths: list[Path]) -> tuple[list[Run], dict[int, Signals]]:
    runs = load_runs(paths)
    if not runs:
        raise fail(
            f"no runs found under {', '.join(map(str, paths))}. Expected VulcanBench run folders "
            "(summary.json) or Harbor trials (result.json)."
        )
    return runs, measure_all(runs)


def approve(
    model: str,
    new: int,
    saved: int,
    cost: float | None,
    max_cost: float,
    yes: bool,
    contents: list[str],
    notes: list[str] | None = None,
) -> None:
    """Show what would leave this machine and what it costs, then wait for a yes."""
    echo(f"Model:  {model}")
    echo(f"Calls:  {new} new, {saved} already answered")
    if not new:
        return
    echo(f"Sends:  {', '.join(contents)}. Known secret formats are removed first.")
    if cost is None:
        echo(
            "Cost:   unknown, this model has no price in VulcanBench, so --max-cost cannot stop it"
        )
    else:
        echo(
            f"Cost:   about ${cost:.2f} at list price (stops at ${max_cost:.2f}, set by --max-cost)"
        )
    for line in notes or []:
        echo(f"Note:   {line}")
    if cost is not None and cost > max_cost:
        raise fail(f"That is over the ${max_cost:.2f} limit. Lower --sample, or raise --max-cost.")
    if yes:
        return
    if not sys.stdin.isatty():
        raise fail("Nothing was sent. Add --yes to go ahead.")
    if input("Send it? [y/N] ").strip().lower() not in ("y", "yes"):
        raise fail("Nothing was sent.")


def _notes(plan: Plan, runs: list[Run]) -> list[str]:
    notes = []
    model = plan.model.split(":", 1)[-1]
    if any(model and model in r.model for r in runs):
        notes.append(f"{model} would be judging its own runs. Another model is a fairer reader.")
    cut = sum(r.shown < 1 for r in plan.requests)
    if cut:
        notes.append(f"{cut} long runs will be sent with middle steps left out (--max-chars)")
    return notes


def progress_line(done: int, total: int) -> None:
    if sys.stderr.isatty():
        end = "\n" if done == total else ""
        print(f"\r{done} of {total} answered", end=end, file=sys.stderr, flush=True)


def scan(paths: list[Path], json_output: bool = False) -> None:
    """Show what stands out in recorded runs. Free: no model is called."""
    runs, signals = load_or_fail(paths)
    rows: list[dict[str, Any]] = [
        {
            "run": r.run_id, "task": r.task_id, "column": r.column, "solved": r.solved,
            "path": str(r.path), **signals[i].as_dict(),
        }
        for i, r in enumerate(runs)
    ]  # fmt: skip
    if json_output:
        print(json.dumps(rows, indent=2))
        return
    echo(f"{len(runs)} runs, {sum(r.solved is True for r in runs)} passed.")
    counts = Counter(f for s in signals.values() for f in s.flags)
    if not counts:
        echo("Nothing stands out.")
        return
    print_table(["runs", "flag", "meaning"], [(n, f, FLAGS[f]) for f, n in counts.most_common()])
    echo("")
    flagged = sorted((i for i in signals if signals[i].flags), key=lambda i: -len(signals[i].flags))
    print_table(
        ["run", "result", "flags"],
        [
            (
                runs[i].path,
                {True: "passed", False: "failed", None: "not scored"}[runs[i].solved],
                ", ".join(signals[i].flags),
            )
            for i in flagged[:15]
        ],
        title="Most flagged runs. Read one with 'vulcanbench traces show <run>'.",
    )


def show(path: Path, out: Path | None = None) -> None:
    """Write one run as a readable page: every step, with its command and result."""
    runs, signals = load_or_fail([path])
    if len(runs) > 1:
        raise fail(f"{path} holds {len(runs)} runs: pass the folder of one")
    target = out or private_folder(REPORTS) / f"{runs[0].run_id}.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(run_page(runs[0], signals[0]), encoding="utf-8")
    echo(f"{len(runs[0].spans)} steps. Open {target}")


def recipes(name: str | None = None) -> None:
    """List the ready-made questions, or print one in full."""
    if name is None:
        print_table(["recipe", "question"], [(n, load(n).title) for n in names()])
        echo("\nPrint one with 'vulcanbench traces recipes <name>'. Copy it to write your own.")
        return
    path = Path(__file__).parent / "recipes" / f"{name}.toml"
    if not path.is_file():
        raise fail(f"no recipe {name!r}. Built in: {', '.join(names())}")
    print(path.read_text(encoding="utf-8"), end="")


def _pick_recipes(chosen: list[str] | None, ask: list[str] | None) -> list[Recipe]:
    try:
        wanted = [load(n) for n in chosen or ([] if ask else DEFAULT_RECIPES)]
        asked = [question(q) for q in ask or []]
    except RecipeError as exc:
        raise fail(str(exc)) from exc
    if len(asked) > 1:
        raise fail("ask one --ask question at a time")
    return [*wanted, *asked]


def _needed(plan: Plan, provider: LLMProvider, cache: Cache) -> tuple[int, float | None]:
    """New calls and their estimated cost, counting the last one, which groups the findings."""
    new = len(plan.requests) - plan.cached
    cost = cost_of_uncached(plan, cache)
    if new:
        group = price_of(plan.model, [{"content": "x" * 250 * min(400, len(plan.requests))}])
    else:
        # Everything is saved, so this sends nothing.
        saved = execute(plan, provider, cache, Budget(plan.model, 0.0)).findings
        if themes_saved(saved, plan.model, cache):
            return 0, 0.0
        group = price_of(plan.model, theme_question(saved) or [])
    return new + 1, None if cost is None or group is None else cost + group


def _preview(plan: Plan, cache: Cache, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    first = "\n\n".join(m["content"] for m in plan.requests[0].messages)
    (folder / "first-prompt.txt").write_text(first, encoding="utf-8")
    new, cost = _needed(plan, get_provider(plan.model), cache)
    price = "cost unknown" if cost is None else f"about ${cost:.2f}"
    echo(f"{new} new calls to {plan.model}, {price}. Nothing was sent.")
    echo(f"The first prompt is in {folder / 'first-prompt.txt'}")


def _print_outcome(chosen: list[Recipe], result: Outcome) -> None:
    echo("")
    for r in chosen:
        lines = [t for t in tally(result.findings) if t["recipe"] == r.name]
        rows = [(t["label"], f"{t['count']} of {t['of']}") for t in lines]
        print_table(["answer", "runs"], rows, title=r.title)
        echo("")
    unsupported = sum(not f.supported for f in result.findings)
    if unsupported:
        echo(f"{unsupported} answers are not counted: their quotes are not in the trace.")
    if result.failures:
        first = result.failures[0]["why"]
        echo(f"{len(result.failures)} calls gave no usable answer. First: {first}")
    if result.stopped:
        echo(f"Incomplete: {result.stopped}. Run it again to continue where it left off.")


def analyze(
    paths: list[Path],
    model: str | None = None,
    recipe: list[str] | None = None,
    ask: list[str] | None = None,
    sample: int = DEFAULT_SAMPLE,
    max_cost: float = DEFAULT_MAX_COST,
    max_chars: int = DEFAULT_MAX_CHARS,
    jobs: int = 4,
    out: Path | None = None,
    yes: bool = False,
    dry_run: bool = False,
) -> None:
    """Ask a model of your choice about recorded runs, with ready-made instructions.

    Shows the number of calls, the cost and what will be sent, and waits for a yes.
    Every answer must quote the trace; answers whose quotes are not there are not counted.
    """
    if sample < 1 or jobs < 1:
        raise fail("--sample and --jobs must be at least 1")
    chosen = _pick_recipes(recipe, ask)
    spec = resolve_model(model)
    if spec.startswith("claude-code:"):
        max_chars = min(max_chars, CLI_MAX_CHARS)
    runs, signals = load_or_fail(paths)
    private_folder(REPORTS)
    cache = Cache(CACHE)
    plan = make_plan(chosen, runs, signals, spec, sample, cache, max_chars)
    if not plan.requests:
        raise fail(f"none of the {len(runs)} runs match: {', '.join(r.name for r in chosen)}")
    for r in chosen:
        count = sum(q.recipe.name == r.name for q in plan.requests)
        echo(f"{r.title} ({count} of {plan.qualified[r.name]} matching runs)")
    echo("")
    contents = ["the agent's steps"]
    for part, words in (
        ("task", "the task text"),
        ("tests", "the hidden tests"),
        ("patch", "the final change"),
    ):
        if any(part in r.include for r in chosen):
            contents.append(words)
    folder = out or private_folder(REPORTS) / datetime.now().strftime("%Y%m%d-%H%M%S")
    if dry_run:
        _preview(plan, cache, folder)
        return
    provider = get_provider(spec)
    new, cost = _needed(plan, provider, cache)
    approve(spec, new, plan.cached, cost, max_cost, yes, contents, _notes(plan, runs))
    budget = Budget(spec, max_cost)
    result = execute(plan, provider, cache, budget, jobs, progress_line)
    themes: list[dict[str, Any]] = []
    if not result.stopped:
        try:
            themes = find_themes(result.findings, provider, cache, budget)
        except ProviderError as exc:
            echo(f"Findings were not grouped into themes: {exc}")
    result.spent_usd, result.calls = budget.spent, budget.calls
    written = write_report(folder, runs, signals, chosen, plan, result, themes)
    _print_outcome(chosen, result)
    echo(f"Spent about ${result.spent_usd:.2f}. Open {written['report']}")
    if not result.findings:
        raise SystemExit(2)


def agreement(review: Path) -> None:
    """Compare the model's labels with yours, from a filled-in review.csv."""
    try:
        scores = agreement_module.compare(review)
    except agreement_module.ReviewError as exc:
        raise fail(str(exc)) from exc

    def share(value: float | None) -> str:
        return "" if value is None else f"{value:.0%}"

    for name, score in scores.items():
        print_table(
            ["label", "you", "model", "it found", "it was right"],
            [(s.label, s.yours, s.models, share(s.found), share(s.right)) for s in score["labels"]],
            title=f"{name}: agreed on {score['agree']} of {score['labeled']}",
        )
        if not score["enough"]:
            echo(
                f"Only {score['labeled']} labels: treat these rates as a hint. {agreement_module.ENOUGH} is a start."
            )
        echo("")
    echo("'It found': of the runs you gave this label, the share the model did too.")
    echo("'It was right': of the runs the model gave this label, the share you agreed with.")


def index(paths: list[Path], db: Path = DB, findings: Path | None = None) -> None:
    """Load runs into a SQLite file, to query with 'traces sql' or any SQLite tool."""
    from harness.analytics.analyze import Finding  # noqa: PLC0415, only needed here

    runs, signals = load_or_fail(paths)
    found = []
    if findings is not None:
        source = findings / "findings.jsonl" if findings.is_dir() else findings
        found = [
            Finding(**json.loads(x)) for x in source.read_text(encoding="utf-8").splitlines() if x
        ]
    if db == DB:
        private_folder(REPORTS)
    try:
        store.build(db, runs, signals, found)
    except store.StoreError as exc:
        raise fail(str(exc)) from exc
    echo(f"{len(runs)} runs, {sum(len(r.spans) for r in runs)} steps in {db}")
    echo("Tables: runs, spans, flags, findings")


def sql(query: str, db: Path = DB, limit: int = 200, json_output: bool = False) -> None:
    """Run one read-only SQL query over the indexed runs."""
    try:
        columns, rows, cut = store.query(db, query, limit)
    except store.StoreError as exc:
        raise fail(str(exc)) from exc
    if json_output:
        print(json.dumps([dict(zip(columns, r, strict=True)) for r in rows], indent=2))
        return
    if columns:
        print_table(columns, [[" ".join(str(c).split())[:100] for c in r] for r in rows])
    echo(f"\n{len(rows)} rows" + (f" (stopped at {limit}, set by --limit)" if cut else ""))


def _paths(p: argparse.ArgumentParser) -> None:
    p.add_argument("paths", type=existing_dir, nargs="+", help="Folders of runs, or single runs")


def register_trace_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = add_command(sub, "scan", scan)
    _paths(p)
    p.add_argument(
        "--json", dest="json_output", action="store_true", help="Print every run's signals as JSON"
    )

    p = add_command(sub, "show", show)
    p.add_argument("path", type=existing_dir, help="One run folder")
    p.add_argument("--out", type=Path, default=None, help="Where to write the page")

    p = add_command(sub, "recipes", recipes)
    p.add_argument("name", nargs="?", default=None, help="Print this recipe in full")

    p = add_command(sub, "analyze", analyze)
    _paths(p)
    p.add_argument(
        "--model",
        default=None,
        help=f"provider:model that reads the traces, on your key (or {MODEL_ENV})",
    )
    p.add_argument(
        "--recipe",
        action="append",
        default=None,
        help=f"A ready-made question or the path to your own .toml; repeatable (default: {', '.join(DEFAULT_RECIPES)})",
    )
    p.add_argument(
        "--ask",
        action="append",
        default=None,
        help="Ask your own yes or no question about each run",
    )
    p.add_argument(
        "--sample",
        type=int,
        default=DEFAULT_SAMPLE,
        help=f"Most runs to read per question (default {DEFAULT_SAMPLE})",
    )
    p.add_argument(
        "--max-cost",
        dest="max_cost",
        type=float,
        default=DEFAULT_MAX_COST,
        help=f"Stop at this many dollars (default {DEFAULT_MAX_COST:.0f})",
    )
    p.add_argument(
        "--max-chars",
        dest="max_chars",
        type=int,
        default=DEFAULT_MAX_CHARS,
        help="Longest recording to send per call, in characters",
    )
    p.add_argument("--jobs", type=int, default=4, help="Calls at the same time")
    p.add_argument(
        "--out", type=Path, default=None, help="Report folder (default: trace-reports/<time>)"
    )
    p.add_argument("--yes", action="store_true", help="Send without asking")
    p.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help="Show the plan and save the first prompt; send nothing",
    )

    p = add_command(sub, "agreement", agreement)
    p.add_argument("review", type=Path, help="The review.csv you filled in")

    p = add_command(sub, "index", index)
    _paths(p)
    p.add_argument("--db", type=Path, default=DB, help=f"Database file (default {DB})")
    p.add_argument(
        "--findings", type=Path, default=None, help="Also load the findings of this report folder"
    )

    p = add_command(sub, "sql", sql)
    p.add_argument("query", help="One SELECT statement")
    p.add_argument("--db", type=Path, default=DB, help=f"Database file (default {DB})")
    p.add_argument("--limit", type=int, default=200, help="Most rows to print")
    p.add_argument("--json", dest="json_output", action="store_true", help="Print rows as JSON")
