"""``vulcanbench hamel-test``: find what is wrong with a benchmark, fix it, run it again.

    vulcanbench hamel-test my-suite                                # what the files show
    vulcanbench hamel-test my-suite --runs runs/ --validate docker # and the runs
    vulcanbench hamel-test my-suite --model anthropic:<model>      # and a model's reading
    vulcanbench hamel-test my-suite --mark <run>=fair --note "..." # and yours
    vulcanbench hamel-test my-suite --same-task <task>=<version> --note "..."
                                                                   # keep runs of an older version

Each run remembers the last one's runs and model, so later rounds need only the name.
Exit code 0 means it passes, 1 that it does not yet.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import shlex
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.agent.providers import get_provider
from harness.analytics.analyze import (
    DEFAULT_MAX_CHARS,
    Budget,
    Cache,
    Plan,
    cost_of_uncached,
    execute,
    make_plan,
)
from harness.analytics.commands import (
    CLI_MAX_CHARS,
    DEFAULT_MAX_COST,
    DEFAULT_SAMPLE,
    approve,
    fail,
    progress_line,
    resolve_model,
)
from harness.analytics.load import Run, load_runs
from harness.analytics.page import document, esc, private_folder, write_run_pages
from harness.analytics.recipes import load
from harness.analytics.signals import measure_all
from harness.console import add_command, echo, existing_dir
from harness.hamel import POST_URL
from harness.hamel.bench import Benchmark, BenchmarkError, load_benchmark
from harness.hamel.checks import ENOUGH_READ, Check, Evidence, run_checks, verdict
from harness.hamel.reading import Pick, reading_list
from harness.hamel.review import MAX_CHARS, build, estimate, review
from harness.tasks import load_task, task_hash
from harness.validate import ValidateOptions, validate_task

HOME = Path("hamel-reports")
#: How much of a task version is printed. ``--same-task`` takes any beginning that is unique.
VERSION_SHOWN = 12
WORDS = {"fail": "FLAW", "open": "OPEN", "look": "LOOK", "pass": "PASS", "skip": "n/a"}
MEANING = {
    "fail": "evidence of the flaw",
    "open": "nothing to judge from yet",
    "look": "read this and decide; disclose it if it stays",
    "pass": "no sign of the flaw",
    "skip": "does not apply",
}
#: Runs with these flags are read before any others.
READ_FIRST = frozenset({"looked-outside", "grader-talk", "contaminated"})
READ_RECIPES = ("fair-grading", "cheating")
NOTICE = (
    'VulcanBench\'s reading of "Lies, Damned Lies, and AI Benchmarks" by Hamel Husain and '
    f"Antaripa Saha ({POST_URL}). They did not write or endorse this test."
)


def _load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _lines(path: Path) -> list[dict[str, Any]]:
    try:
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return []


def _append(path: Path, item: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as sink:
        sink.write(json.dumps(item, ensure_ascii=False) + "\n")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _hashes(bench: Benchmark) -> dict[str, str]:
    """VulcanBench's own task fingerprint, to tell runs of an older version apart."""
    return {
        t.id: task_hash(load_task(t.id, t.root.parent))
        for t in bench.tasks
        if (t.root / "metadata.json").is_file()
    }


def _versions(runs: list[Run], hashes: dict[str, str]) -> dict[str, str]:
    """Each task's current version. Harbor's checksum cannot be recomputed here, so for those
    tasks the newest run says which one that is."""
    newest = {
        r.task_id: r.task_hash
        for r in sorted(runs, key=lambda r: r.started_at)
        if r.source == "harbor" and r.task_hash
    }
    return newest | hashes


def _same_tasks(
    home: Path, bench: Benchmark, versions: dict[str, str]
) -> dict[tuple[str, str], str]:
    """Older versions that someone said gave the agent the same files, and why they said so.
    Each statement is about the task as it was then, so it ends when the task changes again."""
    digests = {t.id: t.digest for t in bench.tasks}
    return {
        (s["task_id"], s["version"]): s["note"]
        for s in _lines(home / "same-tasks.jsonl")
        if s["task_digest"] == digests.get(s["task_id"])
        and s["same_as"] == versions.get(s["task_id"])
    }


def _by_version(runs: list[Run]) -> list[tuple[str, str, str]]:
    """Task, version, and how many runs of it each model has."""
    groups: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for run in runs:
        groups[run.task_id, run.task_hash][run.column] += 1
    return [
        (task, version, ", ".join(f"{column} ({n})" for column, n in sorted(counts.items())))
        for (task, version), counts in sorted(groups.items())
    ]


def _left_out(kept: list[Run], old: list[Run]) -> list[str]:
    """Which models and tasks lost runs because the task changed."""
    if not old:
        return []
    notes = [f"{len(old)} runs were left out because their task has changed since."]
    gone = sorted({r.column for r in old} - {r.column for r in kept})
    if gone:
        notes.append(f"No runs are left of {', '.join(gone)}: all were of older task versions.")
    notes += [
        f"Left out: {task}, version {version[:VERSION_SHOWN] or 'not recorded'}: {who}."
        for task, version, who in _by_version(old)
    ]
    notes.append(
        "If only the grader changed and these runs were graded again with it, --same-task keeps "
        "them. See docs/HAMEL_TEST.md."
    )
    return notes


def _match_runs(
    bench: Benchmark, roots: list[Path], hashes: dict[str, str], home: Path
) -> tuple[list[Run], list[str], list[Run]]:
    """The runs of this benchmark's tasks as they are now, notes on any left out, and the ones
    left out because their task changed."""
    ids = {t.id for t in bench.tasks}
    mine: list[Run] = []
    other = 0
    alone = [t.root for t in bench.tasks] == [bench.root]
    base = bench.root.parent.parent if alone else bench.root.parent
    for run in load_runs(roots, base) if roots else []:
        if run.task_dir is not None and run.task_dir.name in ids:
            run.task_id = run.task_dir.name
        if run.task_id not in ids:
            other += 1
        else:
            mine.append(run)
    versions = _versions(mine, hashes)
    same = _same_tasks(home, bench, versions)
    # Harbor's checksum cannot be compared with the files here, so remember which version each
    # run was first seen with, and let it go when the task changes.
    digests = {t.id: t.digest for t in bench.tasks}
    first_seen: dict[str, str] = _load_json(home / "versions.json", {})
    unversioned = [r for r in mine if r.source == "harbor" or not r.task_hash]
    for run in unversioned:
        first_seen.setdefault(str(run.path.resolve()), digests[run.task_id])
    if unversioned:
        (home / "versions.json").write_text(json.dumps(first_seen, indent=2), encoding="utf-8")

    def is_current(r: Run) -> bool:
        seen = first_seen.get(str(r.path.resolve()), digests[r.task_id])
        unknown = not r.task_hash and r.source != "harbor"
        same_version = unknown or r.task_hash == versions.get(r.task_id, r.task_hash)
        return same_version and seen == digests[r.task_id]

    kept, old, vouched = [], [], []
    for run in mine:
        if is_current(run):
            kept.append(run)
        elif (run.task_id, run.task_hash) in same:
            kept.append(run)
            vouched.append(run)
        else:
            old.append(run)
    notes = []
    if other:
        notes.append(f"{other} runs of other tasks were left out.")
    notes += [
        f"Kept from {task}, version {version[:VERSION_SHOWN]}, because you said the agent got the "
        f"same files: {who}. Your note: {same[task, version]}"
        for task, version, who in _by_version(vouched)
    ]
    return kept, notes + _left_out(kept, old), old


def _later(built: dict[str, Any], ours: dict[str, str]) -> bool:
    """Whether ``suite validate`` looked at this task after we did."""
    try:
        theirs = datetime.fromisoformat(str(built["checked_at"]))
        return theirs > datetime.fromisoformat(ours["at"])
    except (KeyError, ValueError, TypeError):
        return False


def _validate(
    bench: Benchmark, how: str | None, hashes: dict[str, str], home: Path
) -> dict[str, tuple[str, str]]:
    """Reference solution passes, untouched project fails: from this run, an earlier one, or
    ``vulcanbench suite validate``. A result counts only for the task as it is now."""
    path = home / "validation.json"
    stored: dict[str, dict[str, str]] = _load_json(path, {})
    out: dict[str, tuple[str, str]] = {}
    for task in bench.tasks:
        current = hashes.get(task.id)
        if current is None:
            continue
        if how is not None:
            echo(f"Checking {task.id} ...")
            result = validate_task(task.root, ValidateOptions(sandbox=how))
            why = "; ".join(result.reasons)
            if how == "local" and result.status == "FAIL":
                why += ". Checked on this machine, so a missing package can cause this; confirm with --validate docker"
            stored[task.id] = {
                "task_hash": current,
                "status": result.status,
                "why": why,
                "at": _now(),
            }
        else:
            built = _load_json(task.root / "build" / "validate.json", {})
            ours = stored.get(task.id, {})
            newer = ours.get("task_hash") != current or _later(built, ours)
            if built.get("task_hash") == current and newer:
                stored[task.id] = {
                    "task_hash": current,
                    "status": str(built.get("status")),
                    "why": "; ".join(built.get("reasons", [])),
                }
        saved = stored.get(task.id)
        if saved and saved["task_hash"] == current:
            out[task.id] = (saved["status"].upper(), saved["why"])
    if how is not None:
        path.write_text(json.dumps(stored, indent=2), encoding="utf-8")
    return out


def _mark(home: Path, bench: Benchmark, runs: list[Run], mark: str, note: str | None) -> None:
    run_id, _, word = mark.rpartition("=")
    if word not in ("fair", "unfair") or not run_id:
        raise fail("--mark takes <run id>=fair or <run id>=unfair")
    if not note or len(note.split()) < 3:
        raise fail("Say what you saw with --note: which step, and why the grading was fair or not.")
    found = [r for r in runs if r.run_id == run_id]
    if not found:
        raise fail(f"no run {run_id!r} among the {len(runs)} runs of this benchmark")
    task = next(t for t in bench.tasks if t.id == found[0].task_id)
    _append(
        home / "reads.jsonl",
        {
            "run_id": run_id,
            "task_id": task.id,
            "task_digest": task.digest,
            "verdict": word,
            "note": note,
            "at": _now(),
        },
    )
    echo(f"Recorded: {run_id} was graded {'fairly' if word == 'fair' else 'unfairly'}.")


def _say_same(
    home: Path,
    bench: Benchmark,
    versions: dict[str, str],
    old: list[Run],
    same: list[str],
    note: str | None,
) -> None:
    """Record that an older version of a task gave the agent the same files."""
    if not note or len(note.split()) < 3:
        raise fail(
            "Say with --note how you know the agent got the same files, and that the runs were "
            "graded again."
        )
    digests = {t.id: t.digest for t in bench.tasks}
    records = []
    for item in same:
        task, _, start = item.rpartition("=")
        left = sorted({r.task_hash for r in old if r.task_id == task and r.task_hash})
        found = [v for v in left if start and v.startswith(start)]
        if len(found) != 1:
            known = ", ".join(v[:VERSION_SHOWN] for v in left) or "none"
            raise fail(
                f"--same-task takes <task>=<version>, and {item!r} does not name one version whose "
                f"runs were left out. Versions left out of {task or 'that task'}: {known}."
            )
        records.append(
            {
                "task_id": task,
                "version": found[0],
                "same_as": versions[task],
                "task_digest": digests[task],
                "note": note,
                "at": _now(),
            }
        )
    for record in records:
        _append(home / "same-tasks.jsonl", record)
        echo(
            f"Recorded: version {record['version'][:VERSION_SHOWN]} of {record['task_id']} counts."
        )


def _reads(home: Path) -> list[dict[str, Any]]:
    """The latest mark of each run, for each version of its task."""
    latest = {(r["run_id"], r["task_digest"]): r for r in _lines(home / "reads.jsonl")}
    return list(latest.values())


def _ask_model(
    e: Evidence,
    spec: str,
    cache: Cache,
    sample: int,
    max_cost: float,
    jobs: int,
    yes: bool,
    saved_only: bool,
) -> list[str]:
    """Fill in the task review and the run readings. Returns notes for the report."""
    small = spec.startswith("claude-code:")
    limit = CLI_MAX_CHARS if small else DEFAULT_MAX_CHARS
    tasks = [build(e.bench, t, CLI_MAX_CHARS if small else MAX_CHARS) for t in e.bench.tasks]
    scored = [e.runs[i] for i in e.scored]
    positions = {n: e.signals[i] for n, i in enumerate(e.scored)}
    recipes = [load(name) for name in READ_RECIPES] if scored else []
    plan = make_plan(recipes, scored, positions, spec, sample, cache, limit, READ_FIRST)
    fresh = [t for t in tasks if cache.get(spec, t.key) is None]
    new = len(fresh) + len(plan.requests) - plan.cached
    provider = None
    if new and not saved_only:
        costs = (estimate(fresh, spec), cost_of_uncached(plan, cache))
        cost = None if None in costs else sum(c or 0.0 for c in costs)
        sends = ["every task's prompt, starting files, hidden tests and reference solution"]
        if plan.requests:
            sends.append(f"{len(plan.requests)} readings of recorded runs")
        approve(spec, new, len(tasks) + len(plan.requests) - new, cost, max_cost, yes, sends)
        provider = get_provider(spec)
    budget = Budget(spec, max_cost if provider else 0.0)
    result = review(tasks, provider, cache, budget, jobs, progress_line)
    if provider is not None and result.failures and not result.reviewed:
        raise fail(
            f"The model gave no usable answers, so there is no result. First: {result.failures[0]}"
        )
    e.problems, e.reviewed_tasks, e.partial = result.problems, result.reviewed, result.partial
    notes = [f"No usable review of {f}" for f in result.failures[:5]]
    if recipes:
        e.findings_expected = {
            r.name: sum(q.recipe.name == r.name for q in plan.requests) for r in recipes
        }
        e.findings_total = plan.qualified
        if provider is None:
            plan = Plan(
                [q for q in plan.requests if cache.get(spec, q.key) is not None],
                plan.qualified,
                spec,
            )
        outcome = execute(plan, provider or get_provider(spec), cache, budget, jobs, progress_line)
        e.findings = outcome.findings
        notes += [f"No usable reading of {f['run_id']}: {f['why']}" for f in outcome.failures[:5]]
        if outcome.stopped:
            notes.append(f"The model's reading is incomplete: {outcome.stopped}.")
    if budget.spent:
        echo(f"Spent about ${budget.spent:.2f}.")
    return notes


def _changes(checks: list[Check], before: dict[str, str]) -> tuple[list[Check], list[Check]]:
    """Checks that got better and worse since the last run."""
    rank = {"fail": 0, "open": 1, "look": 2, "pass": 3, "skip": 3}
    known = [c for c in checks if c.id in before]
    better = [c for c in known if rank[c.status] > rank[before[c.id]]]
    worse = [c for c in known if rank[c.status] < rank[before[c.id]]]
    return better, worse


def _print(checks: list[Check], better: list[Check], worse: list[Check]) -> None:
    group = ""
    for c in checks:
        if c.group != group:
            group = c.group
            echo(f"\n{group}")
        echo(f"  {WORDS[c.status]:5} {c.question}\n        {c.summary}")
    if better or worse:
        echo("\nSince last time")
        for c in better:
            echo(f"  better  {c.question} ({c.status})")
        for c in worse:
            echo(f"  worse   {c.question} ({c.status})")
    order = [c for status in ("fail", "open") for c in checks if c.status == status]
    if order:
        echo("\nDo these next")
        for n, c in enumerate(order[:3], 1):
            # Finding out comes before fixing: an open check's summary says what it needs.
            echo(f"  {n}. {c.question}\n     {c.fix if c.status == 'fail' else c.summary}")


def _html(
    target: str,
    bench: Benchmark, checks: list[Check], better: list[Check], worse: list[Check],
    e: Evidence, picks: list[Pick], pages: dict[str, str], notes: list[str], history: int,
) -> str:  # fmt: skip
    _, sentence = verdict(checks)
    counts = {s: sum(c.status == s for c in checks) for s in WORDS}
    tally = ", ".join(
        f"{counts[s]} {WORDS[s]}" for s in ("fail", "open", "look", "pass", "skip") if counts[s]
    )
    parts = [
        "<h1>The Hamel Test</h1>",
        f'<p class="dim">{esc(bench.name)}, round {history}. {len(bench.tasks)} tasks, {len(e.runs)} runs.</p>',
        f"<h2>Would Hamel call this benchmark flawed?</h2><p><b>{esc(sentence)}</b></p><p>{tally}</p>",
    ]
    if better or worse:
        parts.append("<h2>Since last time</h2>")
        parts += [f'<p><span class="ok">Better:</span> {esc(c.question)}</p>' for c in better]
        parts += [f'<p><span class="bad">Worse:</span> {esc(c.question)}</p>' for c in worse]
    for status, title in (
        ("fail", "Fix these"),
        ("open", "Find these out"),
        ("look", "Look at these"),
        ("pass", "Fine"),
        ("skip", "Does not apply"),
    ):
        members = [c for c in checks if c.status == status]
        if not members:
            continue
        parts.append(f'<h2>{title}</h2><p class="dim">{WORDS[status]}: {MEANING[status]}.</p>')
        for c in members:
            shown = "".join(f"<li>{esc(line)}</li>" for line in c.evidence)
            listed = (
                f"<details{' open' if status == 'fail' else ''}><summary>What was found</summary><ul>{shown}</ul></details>"
                if shown
                else ""
            )
            how = (
                f"<p><b>How to fix it:</b> {esc(c.fix)}</p>"
                if status in ("fail", "open", "look")
                else ""
            )
            parts.append(
                f'<div class="card"><h3>{esc(c.question)}</h3><p>{esc(c.summary)}</p>{how}'
                f'<p class="dim">Why it matters: {esc(c.why)}</p>{listed}</div>'
            )
    if picks:
        parts.append(
            f"<h2>Read these</h2><p>Set aside an hour. For each: was the result fair, and did the agent do the work? "
            f"{ENOUGH_READ} is the least that counts here.</p>"
        )
        for pick in picks:
            run = e.runs[pick.index]
            result = "passed" if run.solved else "failed"
            parts.append(
                f'<div class="card"><p><a href="{esc(pages[str(run.path)])}"><b>{esc(run.task_id)}</b></a> '
                f'<span class="dim">{esc(run.column)}, {result}</span></p><p>Because {esc("; ".join(pick.reasons))}.</p>'
                f"<pre>vulcanbench hamel-test {esc(shlex.quote(target))} --mark {esc(run.run_id)}=fair --note &quot;what you saw&quot;</pre></div>"
            )
    parts += [f'<p class="dim">{esc(n)}</p>' for n in notes]
    parts.append(f'<h2>About this test</h2><p class="dim">{esc(NOTICE)}</p>')
    return document(f"Hamel Test: {bench.name}", "\n".join(parts))


def _round(
    benchmark: str,
    runs: list[Path] | None,
    model: str | None,
    validate: str | None,
    sample: int,
    max_cost: float,
    jobs: int,
    yes: bool,
    mark: str | None,
    note: str | None,
    same: list[str] | None,
    quiet: bool,
    suites_home: Path | None,
) -> dict[str, Any]:
    """One round of the test. Saves everything and returns the result."""
    try:
        bench = load_benchmark(benchmark, suites_home)
    except BenchmarkError as exc:
        raise fail(str(exc)) from exc
    home = private_folder(HOME) / bench.id
    home.mkdir(parents=True, exist_ok=True)
    state = _load_json(home / "state.json", {})
    if state.get("root") not in (None, str(bench.root.resolve())):
        raise fail(f"{home} belongs to another benchmark, at {state['root']}. Move it away first.")
    roots = (
        [p.resolve() for p in runs]
        if runs
        else [Path(p) for p in state.get("runs", []) if Path(p).is_dir()]
    )
    spec = resolve_model(model) if model else state.get("model")
    hashes = _hashes(bench)
    kept, notes, old = _match_runs(bench, roots, hashes, home)
    if same and mark is not None:
        raise fail("Use --mark and --same-task one at a time: each needs its own --note.")
    if same:
        _say_same(home, bench, _versions([*kept, *old], hashes), old, same, note)
        kept, notes, old = _match_runs(bench, roots, hashes, home)
    if mark is not None:
        _mark(home, bench, kept, mark, note)
    e = Evidence(bench=bench, runs=kept, signals=measure_all(kept), reads=_reads(home), old=old)
    e.validation = _validate(bench, validate, hashes, home)
    if spec:
        # A remembered model is only read from disk: spending needs --model each time.
        notes += _ask_model(
            e, spec, Cache(HOME / ".cache"), sample, max_cost, jobs, yes, saved_only=model is None
        )
    checks = run_checks(e)
    past = _lines(home / "history.jsonl")
    better, worse = _changes(checks, past[-1]["checks"] if past else {})
    picks = reading_list(e)
    pages = write_run_pages(home, [(e.runs[p.index], e.signals[p.index]) for p in picks])
    word, sentence = verdict(checks)
    record = {"at": _now(), "verdict": word, "checks": {c.id: c.status for c in checks}}
    if not past or past[-1]["checks"] != record["checks"]:
        _append(home / "history.jsonl", record)
        past.append(record)
    (home / "state.json").write_text(
        json.dumps(
            {"root": str(bench.root.resolve()), "runs": [str(p) for p in roots], "model": spec},
            indent=2,
        ),
        encoding="utf-8",
    )
    body = {
        "schema": "vulcanbench.hamel-test.v1", "benchmark": bench.id, "verdict": word, "sentence": sentence,
        "tasks": len(bench.tasks), "runs": len(e.runs), "checks": [c.as_dict() for c in checks],
        "read_next": [{"run": e.runs[p.index].run_id, "task": e.runs[p.index].task_id, "why": p.reasons} for p in picks],
        "notes": notes, "source": POST_URL,
    }  # fmt: skip
    (home / "result.json").write_text(json.dumps(body, indent=2), encoding="utf-8")
    page = _html(benchmark, bench, checks, better, worse, e, picks, pages, notes, len(past))
    (home / "report.html").write_text(page, encoding="utf-8")
    if not quiet:
        echo(f"Would Hamel call {bench.name} flawed?\n{sentence}")
        _print(checks, better, worse)
        for line in notes:
            echo(f"\nNote: {line}")
        echo(f"\nEvidence and {len(picks)} runs to read: {home / 'report.html'}")
    return body


def hamel_test(
    benchmark: str,
    runs: list[Path] | None = None,
    model: str | None = None,
    validate: str | None = None,
    sample: int = DEFAULT_SAMPLE,
    max_cost: float = DEFAULT_MAX_COST,
    jobs: int = 4,
    yes: bool = False,
    mark: str | None = None,
    note: str | None = None,
    same: list[str] | None = None,
    json_output: bool = False,
    suites_home: Path | None = None,
) -> None:
    """Would Hamel call your benchmark flawed? Lists what to fix; run it again until it passes.

    Checks a benchmark against the criticisms in Hamel Husain and Antaripa Saha's post
    "Lies, Damned Lies, and AI Benchmarks". Works on VulcanBench suites and on folders
    of Harbor or Terminal-Bench tasks. Free unless you pass --model.
    """
    with contextlib.redirect_stdout(sys.stderr) if json_output else contextlib.nullcontext():
        body = _round(
            benchmark, runs, model, validate, sample, max_cost, jobs, yes, mark, note, same,
            json_output, suites_home,
        )  # fmt: skip
    if json_output:
        print(json.dumps(body, indent=2))
    if body["verdict"] != "passes":
        raise SystemExit(1)


def register_hamel_command(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = add_command(sub, "hamel-test", hamel_test)
    p.add_argument("benchmark", help="A suite name, or a folder of tasks")
    p.add_argument(
        "--runs",
        type=existing_dir,
        action="append",
        default=None,
        help="Folder of recorded runs; repeatable, remembered for next time",
    )
    p.add_argument(
        "--model",
        default=None,
        help="provider:model that reviews tasks and reads runs, on your key. Without it, only answers already saved are used",
    )
    p.add_argument(
        "--validate",
        choices=("local", "docker"),
        default=None,
        help="Check that each reference solution passes and an untouched project fails. local runs the tasks' code on this machine",
    )
    p.add_argument(
        "--sample",
        type=int,
        default=DEFAULT_SAMPLE,
        help=f"Most runs the model reads per question (default {DEFAULT_SAMPLE})",
    )
    p.add_argument(
        "--max-cost",
        dest="max_cost",
        type=float,
        default=DEFAULT_MAX_COST,
        help=f"Stop at this many dollars (default {DEFAULT_MAX_COST:.0f})",
    )
    p.add_argument("--jobs", type=int, default=4, help="Model calls at the same time")
    p.add_argument("--yes", action="store_true", help="Send to the model without asking")
    p.add_argument(
        "--mark",
        default=None,
        metavar="RUN=fair|unfair",
        help="Record that you read a run and how it was graded",
    )
    p.add_argument(
        "--same-task",
        dest="same",
        action="append",
        default=None,
        metavar="TASK=VERSION",
        help="Keep runs of an older version that gave the agent the same files; repeatable, needs --note",
    )
    p.add_argument(
        "--note",
        default=None,
        help="What you saw in the run you mark, or how you know a version is the same",
    )
    p.add_argument(
        "--json", dest="json_output", action="store_true", help="Print the result as JSON"
    )
    p.add_argument(
        "--suites-home",
        dest="suites_home",
        type=Path,
        default=None,
        help="Where suites built outside the checkout live",
    )
