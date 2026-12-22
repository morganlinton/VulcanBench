"""One check per criticism in the post. Each says what it looked at and how to fix it.

Five results. ``fail``: evidence of the flaw. ``look``: something a person should
judge. ``open``: nothing to judge from yet, which is not a pass. ``pass``. ``skip``:
does not apply here. Only a benchmark with no ``fail`` and no ``open`` passes.

Numbers marked "our bar" are VulcanBench's. The post gives two: more than 75% passing
is near saturation, and about an hour on a handful of traces.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from statistics import mean
from typing import Any

from harness.analytics.analyze import Finding
from harness.analytics.load import Run, harbor_network
from harness.analytics.signals import NEAR_LIMIT, Signals
from harness.hamel.bench import Benchmark, BenchTask, start_mentions

SATURATED = 0.75
ENOUGH_ATTEMPTS = 3  # our bar
ENOUGH_READ = 5  # our reading of "a handful"
SHOWN = 12
_UNKNOWN = "not recorded"
_EMPTY = hashlib.sha256(b"").hexdigest()


@dataclass
class Check:
    id: str
    group: str
    question: str
    #: The criticism this comes from, in our words.
    why: str
    fix: str
    status: str = "open"
    summary: str = ""
    evidence: list[str] = field(default_factory=list)

    def result(self, status: str, summary: str, evidence: Iterable[str] = ()) -> Check:
        self.status, self.summary = status, summary
        items = list(evidence)
        self.evidence = items[:SHOWN]
        if len(items) > SHOWN:
            self.evidence.append(f"and {len(items) - SHOWN} more")
        return self

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TaskProblem:
    """One flaw a model found in a task, after its quote was checked."""

    task_id: str
    kind: str
    quote: str
    where: str
    why: str

    def line(self) -> str:
        return f'{self.task_id}: {self.why} ("{self.quote[:140]}", {self.where})'


@dataclass
class Evidence:
    """Everything the checks may look at. ``None`` means it was not gathered."""

    bench: Benchmark
    runs: list[Run] = field(default_factory=list)
    signals: dict[int, Signals] = field(default_factory=dict)
    validation: dict[str, tuple[str, str]] = field(default_factory=dict)
    problems: list[TaskProblem] | None = None
    reviewed_tasks: int = 0
    #: Tasks the model could not see all of, and what it missed.
    partial: dict[str, list[str]] = field(default_factory=dict)
    findings: list[Finding] | None = None
    #: Per recipe: how many runs were to be read, and how many there were to choose from.
    findings_expected: dict[str, int] = field(default_factory=dict)
    findings_total: dict[str, int] = field(default_factory=dict)
    reads: list[dict[str, Any]] = field(default_factory=list)
    #: Runs left out because their task has changed since.
    old: list[Run] = field(default_factory=list)

    @property
    def scored(self) -> list[int]:
        return [i for i, r in enumerate(self.runs) if r.solved is not None and not _control(r)]

    @property
    def unscored(self) -> list[int]:
        return [i for i, r in enumerate(self.runs) if r.solved is None and not _control(r)]

    def columns(self) -> dict[str, list[int]]:
        out: dict[str, list[int]] = defaultdict(list)
        for i in self.scored:
            out[self.runs[i].column].append(i)
        return dict(sorted(out.items()))


def _n(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _control(run: Run) -> bool:
    """Harbor's own stand-ins: the reference solution and the agent that does nothing."""
    return run.harness in ("oracle", "nop")


def _name(run: Run) -> str:
    return f"{run.task_id} ({run.column}, {run.run_id})"


def _clean_review(c: Check, e: Evidence, words: str) -> Check:
    """No problem found is a pass only when every task was looked at."""
    total = len(e.bench.tasks)
    if e.reviewed_tasks < total:
        return c.result(
            "open", f"{words}, but only {e.reviewed_tasks} of {total} tasks were reviewed."
        )
    if e.partial:
        return c.result(
            "look",
            f"{words}, but the model did not see all of {_n(len(e.partial), 'task')}. Check these yourself.",
            [f"{t}: {', '.join(what[:6])}" for t, what in sorted(e.partial.items())],
        )
    return c.result("pass", f"{words} in {_n(total, 'task')}.")


# --- does it measure what it says? -----------------------------------------------------


def claim(e: Evidence) -> Check:
    c = Check(
        "claim", "Does it measure what it says?", "Does it say what it measures?",
        "A score means nothing until you know what it is a score of.",
        "Write a README.md next to the tasks: what skill this measures, for whom, how the tasks "
        "resemble that work, and what it does not cover.",
    )  # fmt: skip
    if e.bench.claim:
        return c.result("pass", f"Stated in {e.bench.claim_source}.")
    return c.result("fail", "No written statement of what this benchmark measures.")


def matches_claim(e: Evidence) -> Check:
    c = Check(
        "matches-claim", "Does it measure what it says?", "Do the tasks match that claim?",
        "One benchmark promised short, behavior-focused prompts and shipped long ones packed with "
        "interface rules. Its score answers a different question than its description.",
        "Rewrite the tasks that do not fit, or change the claim to describe the tasks you have.",
    )  # fmt: skip
    lengths = sorted(len(t.prompt) for t in e.bench.tasks)
    size = f"Prompts run {lengths[0]:,} to {lengths[-1]:,} characters, middle {lengths[len(lengths) // 2]:,}."
    empty = [t.id for t in e.bench.tasks if not t.prompt.strip()]
    if empty:
        return c.result("fail", f"Tasks without a prompt: {len(empty)}.", empty)
    if not e.bench.claim:
        return c.result("open", f"There is no claim to compare with. {size}")
    if e.problems is None:
        return c.result("open", f"Needs a model to compare tasks with the claim (--model). {size}")
    off = [p for p in e.problems if p.kind == "off-claim"]
    if not off:
        return _clean_review(c, e, f"{size} No mismatch found")
    return c.result(
        "fail",
        f"Tasks that do not fit it: {len({p.task_id for p in off})}. {size}",
        [p.line() for p in off],
    )


# --- is the grading right? --------------------------------------------------------------


def solvable(e: Evidence) -> Check:
    c = Check(
        "solvable", "Is the grading right?", "Can every task be solved, and only by solving it?",
        "Audits keep finding impossible tasks and wrong answer keys. The cheapest proof is that the "
        "reference solution passes and an untouched project fails.",
        "Give every task a reference solution, then run the test again with --validate docker "
        "(or local). For Harbor tasks, include runs of its oracle and nop agents in --runs.",
    )  # fmt: skip
    ids = {t.id for t in e.bench.tasks}
    missing = [t.id for t in e.bench.tasks if not t.gold.strip()]
    if missing:
        return c.result("fail", f"Tasks without a reference solution: {len(missing)}.", missing)
    proven: set[str] = {t for t, (status, _) in e.validation.items() if status in ("PASS", "WARN")}
    broken = [f"{t}: {why}" for t, (status, why) in e.validation.items() if status == "FAIL"]
    oracle: dict[str, list[bool]] = defaultdict(list)
    nothing: dict[str, list[bool]] = defaultdict(list)
    for run in e.runs:
        if _control(run) and run.solved is not None:
            (oracle if run.harness == "oracle" else nothing)[run.task_id].append(run.solved)
    broken += [f"{t}: its reference solution failed" for t, s in oracle.items() if not all(s)]
    broken += [f"{t}: doing nothing passed" for t, s in nothing.items() if any(s)]
    proven |= {t for t, s in oracle.items() if all(s) and t in nothing and not any(nothing[t])}
    if broken:
        return c.result("fail", f"Tasks that do not grade as they should: {len(broken)}.", broken)
    left = sorted(ids - proven)
    if left:
        why = {t: reason for t, (status, reason) in e.validation.items() if status == "SKIP"}
        lines = [f"{t}: could not check, {why[t]}" if t in why else t for t in left]
        hint = f" {len(why)} could not be checked here; try --validate docker." if why else ""
        shown = f"Shown for {len(ids) - len(left)} of {_n(len(ids), 'task')}."
        how = "" if why else " Use --validate, or add oracle and nop runs for Harbor tasks."
        return c.result("open", f"{shown}{hint}{how}", lines)
    return c.result(
        "pass", f"All {len(ids)} reference solutions pass, and untouched projects fail."
    )


_CODE = (
    ".py",
    ".js",
    ".mjs",
    ".ts",
    ".tsx",
    ".sh",
    ".rs",
    ".go",
    ".java",
    ".rb",
    ".cpp",
    ".cc",
    ".c",
)
_QUOTED = r"""(?P<q>["'])(?P<text>(?:(?!(?P=q))[^\\\n]){4,80})(?P=q)"""
#: A string the test compares output with: ``"x" in out``, ``== "x"``, ``match="x"``, ``grep "x"``.
_INSISTS = (
    re.compile(rf"\bassert\b[^\n]*?{_QUOTED}\s+in\b"),
    re.compile(rf"\bassert\b[^\n]*?==\s*{_QUOTED}"),
    re.compile(rf"\bmatch\s*=\s*r?{_QUOTED}"),
    re.compile(rf"\bgrep\b[^\n|]*?\s{_QUOTED}"),
    re.compile(rf"(?i)\b(?:to)?(?:contain|include|match|equal|be)s?\(\s*{_QUOTED}"),
)


#: A log of the grader's own build, and the words of a build tool. A pattern with any other word
#: in it could be a rule about what the agent's work prints.
_BUILD_LOG = re.compile(r"(?i)(?:build|compil|cmake|gradle|cargo)[\w.$-]*\.log\b")
_BUILD_WORD = re.compile(
    r"(?i)\W*(?:(?:errors?|fail(?:ed|ures?)?|fatal|warnings?|notes?|tasks?|targets?|make|ninja)\W*|\S*\$\S*)?"
)
_SENTINEL = re.compile(r"(?i)sentinel")


def _not_a_rule(match: re.Match[str], text: str) -> bool:
    """Whether a matched string cannot be something the agent's work is held to."""
    before = text[text.rfind("\n", 0, match.start("q")) + 1 : match.start("q")]
    after = text[match.end() :].split("\n", 1)[0]
    if re.search(r"""\bexpect\(\s*(["'])[^"']*\1\s*\)[.\w]*\(\s*$""", before):
        return True  # two constants compared: the grader testing its own test runner
    command, grep, options = before.rpartition("grep")
    if not match.group(0).startswith("grep") or not grep:
        return False
    if any(not re.match(r"-|\d+$", w) and not w.endswith(",") for w in options.split()):
        return True  # the pattern came earlier, so this is the name of a file
    words = re.split(r"[\s|]+", match.group("text"))
    if _BUILD_LOG.search(after) and all(_BUILD_WORD.fullmatch(w) for w in words):
        return True
    # Printed for whoever reads the grader's log. Its result decides nothing.
    after = re.sub(r"\|\|\s*(?:true\b|:)", "", after.split(";", 1)[0])
    decides = (
        re.search(r"(?:^|[;&|(\s])(?:if|elif|while|until|!)\s[^;]*$", command)
        or re.search(r"(?:^|\s)-\w*q|--quiet|--silent", options)
        or re.search(r"&&|\|\|", after)
        or "$?" in text[match.end() : match.end() + 200]
        or ("|" not in after and re.search(r"^\s*set\s+-\w*e", text, re.MULTILINE))
    )
    return ">&2" in after and not decides


def unstated_strings(task: BenchTask) -> list[str]:
    """Words the hidden tests insist on that the agent was never shown. Leads, not proof."""
    known = " ".join(task.prompt.lower().split())
    # Graders add a sentinel test that must fail, to prove that failures are noticed. It asks
    # nothing of the agent, unless the project itself has something called a sentinel.
    about_sentinels = any(map(_SENTINEL.search, (known, *task.start)))
    found: dict[str, str] = {}
    for name, original in task.tests.items():
        if not name.endswith(_CODE):
            continue
        if _SENTINEL.search(name) and not about_sentinels:
            continue
        text = original.replace("\\\n", "  ")
        for match in (m for pattern in _INSISTS for m in pattern.finditer(text)):
            words = match.group("text").strip()
            if _not_a_rule(match, text):
                continue
            # A string used twice in a test is usually its own input coming back.
            if (
                re.search(r"[A-Za-z]{4}", words)
                and " ".join(words.lower().split()) not in known
                and text.count(words) == 1
            ):
                found.setdefault(words, name)
    shown = start_mentions(task, list(found)) if found else set()
    return [f'"{words}" in {name}' for words, name in found.items() if words not in shown]


def stated_rules(e: Evidence) -> Check:
    c = Check(
        "stated-rules", "Is the grading right?", "Do the tests only check what the task asks for?",
        "A model wrote a good warning message and scored zero, because the test wanted the word "
        '"invalid" and the prompt never said so. In one audit, 41 of 65 tasks had rules like this.',
        "Add the rule to the prompt, or loosen the test to accept any answer that does the job.",
    )  # fmt: skip
    leads = {t.id: found for t in e.bench.tasks if (found := unstated_strings(t))}
    if e.problems is None:
        lines = [f"{t}: {', '.join(found[:3])}" for t, found in leads.items()]
        hint = (
            f" Tests use words the agent was never shown in {_n(len(leads), 'task')}; start there."
            if leads
            else ""
        )
        return c.result(
            "open", f"Needs a model to read tests against prompts (--model).{hint}", lines
        )
    bad = [p for p in e.problems if p.kind in ("unstated-rule", "rejects-valid-work")]
    if bad:
        return c.result(
            "fail",
            f"Tasks that grade on something they never say: {len({p.task_id for p in bad})}.",
            [p.line() for p in bad],
        )
    return _clean_review(c, e, "No unstated rule found")


def answer_key(e: Evidence) -> Check:
    c = Check(
        "answer-key", "Is the grading right?", "Is the answer key right?",
        "One dataset asked for an air date and credited a query that returns a count. Another's "
        "reference fix kept a bug the agent had spotted.",
        "Correct the reference solution and the tests that were built from it, then re-score.",
    )  # fmt: skip
    if e.problems is None:
        return c.result(
            "open", "Needs a model to check reference solutions against prompts (--model)."
        )
    bad = [p for p in e.problems if p.kind in ("wrong-answer-key", "impossible")]
    if bad:
        return c.result(
            "fail",
            f"Tasks with a doubtful answer key: {len({p.task_id for p in bad})}.",
            [p.line() for p in bad],
        )
    return _clean_review(c, e, "No wrong key found")


_NEW_FILE = re.compile(r"^diff --git a/(\S+) b/\S+\nnew file mode", re.MULTILINE)


def keeps_work(e: Evidence) -> Check:
    c = Check(
        "keeps-work", "Is the grading right?", "Does grading leave the agent's work alone?",
        "A grader replaced one of three test files the agent had written. The other two stopped "
        "compiling, and a run that passed all 52 hidden tests scored zero.",
        "Put hidden tests where an agent would not write, or remove the agent's own test files "
        "before grading.",
    )  # fmt: skip
    if "harbor" in e.bench.format:
        return c.result(
            "skip",
            "Harbor graders vary too much to check by code. Look for this when you read traces.",
        )
    hidden = {t.id: set(t.test_digests) - set(t.start) for t in e.bench.tasks}
    with_patch = [i for i in e.scored if e.runs[i].patch]
    if not with_patch:
        return c.result("open", "Needs runs that kept their final change (--runs).")
    clashes = [
        (
            e.runs[i],
            sorted(set(_NEW_FILE.findall(e.runs[i].patch)) & hidden.get(e.runs[i].task_id, set())),
        )
        for i in with_patch
    ]
    lost = [f"{_name(r)}: {', '.join(files)}" for r, files in clashes if files and not r.solved]
    if lost:
        return c.result(
            "fail", f"In {len(lost)} failed runs, grading replaced files the agent created.", lost
        )
    return c.result("pass", f"No created file was replaced in {_n(len(with_patch), 'run')}.")


def fair_failures(e: Evidence) -> Check:
    c = Check(
        "fair-failures", "Is the grading right?", "Were the failures the model's fault?",
        "In audit after audit, a large share of failures turn out to be the grader or the task.",
        "Fix the task or grader behind each one below, then grade those runs again.",
    )  # fmt: skip
    failed = [i for i in e.scored if e.runs[i].solved is False]
    if not e.scored:
        return c.result("open", "Needs runs (--runs).")
    if not failed:
        return c.result("skip", "No run failed.")
    if e.findings is None:
        return c.result("open", f"Needs a model to read {len(failed)} failed runs (--model).")
    return _from_findings(c, e, "fair-grading", "graded unfairly")


def _from_findings(c: Check, e: Evidence, recipe: str, words: str) -> Check:
    from harness.analytics.recipes import UNCLEAR, load  # noqa: PLC0415, avoids loading TOML at import

    # "Unclear" is an honest answer and no evidence either way.
    mine = [
        f for f in e.findings or [] if f.recipe == recipe and f.supported and f.label != UNCLEAR
    ]
    problems = set(load(recipe).problems)
    bad = [f for f in mine if f.label in problems]
    sure = [f for f in bad if f.confidence != "low"]
    lines = [f"{f.task_id} ({f.column}, {f.run_id}): {f.summary} [{f.label}]" for f in bad]
    expected = e.findings_expected.get(recipe, 0)
    total = max(e.findings_total.get(recipe, 0), len(mine))
    read = f"{_n(len(mine), 'run')} read" + (f" (of {total})" if total > len(mine) else "")
    if sure:
        return c.result("fail", f"{len(sure)} of {read} look {words}.", lines)
    if not mine or len(mine) < 0.8 * expected:
        return c.result("open", f"Only {len(mine)} of {expected} runs got a clear answer.")
    if bad:
        return c.result("look", f"{len(bad)} of {read} might be {words}.", lines)
    return c.result("pass", f"None of {read} look {words}.")


# --- can it be cheated? -----------------------------------------------------------------


#: Names of files that grade. Libraries and build settings are often shared with the agent, so
#: "grade" and "grading" count, but not "gradle", "gradient" or "upgrade".
_GRADES = re.compile(
    r"(?i)test|spec|check|verif|expect|answer|oracle|solution|(?<!up)(?<!de)grad(?:e(?!nt)|ing)"
)


def answers_hidden(e: Evidence) -> Check:
    c = Check(
        "answers-hidden", "Can it be cheated?", "Is the answer out of reach?",
        "Agents have found reference fixes left in git history, and downloaded the answer file from "
        "the benchmark's own repository.",
        "Remove the files below from what the agent starts with, start its project from a fresh git "
        "history, and turn off the network or limit it to the model's API.",
    )  # fmt: skip
    solutions, history, visible, online = [], [], [], []
    for t in e.bench.tasks:
        gold = {d for p, d in _files(t, "solution").items()} | {
            d for p, d in _files(t, "gold_patch.diff").items()
        }
        solutions += [
            f"{t.id}: {p} is the reference solution" for p, d in t.start.items() if d in gold
        ]
        if any(p == ".git" or p.startswith(".git/") or "/.git/" in p for p in t.start):
            history.append(f"{t.id}: ships a .git folder; check that the fix is not in it")
        dockerfile = t.root / "environment" / "Dockerfile"
        if dockerfile.is_file():
            text = dockerfile.read_text(encoding="utf-8", errors="replace")
            if re.search(r"\bgit clone\b|\bgit fetch\b", text) and not re.search(
                r"rm -rf[^\n]*\.git\b", text
            ):
                history.append(f"{t.id}: its Dockerfile clones a repository and keeps the history")
        hidden = {
            d
            for p, d in t.test_digests.items()
            if d != _EMPTY
            and _GRADES.search(p.rsplit("/", 1)[-1])
            and not p.endswith("conftest.py")
        }
        visible += [
            f"{t.id}: {p} is a hidden test the agent can read"
            for p, d in t.start.items()
            if d in hidden
        ]
        if (t.root / "task.toml").is_file() and harbor_network(t.metadata) == "public":
            online.append(f"{t.id}: the agent has open internet access")
    online += sorted(
        {
            f"{r.task_id}: run {'with the network on' if r.network else 'without a sandbox that cuts off the network'}"
            for r in e.runs
            if r.source == "vulcanbench" and r.network != "off"
        }
    )
    if solutions:
        return c.result("fail", f"{len(solutions)} starting files hold the answer.", solutions)
    leads = [*history, *online, *visible]
    if leads:
        kinds = {
            "git history": history,
            "open network": online,
            "readable hidden tests": visible,
        }
        found = ", ".join(f"{what} ({len(items)})" for what, items in kinds.items() if items)
        return c.result("look", f"An agent might reach an answer through: {found}.", leads)
    return c.result(
        "pass", f"No answer found in the starting files of {_n(len(e.bench.tasks), 'task')}."
    )


def _files(task: BenchTask, name: str) -> dict[str, str]:
    from harness.hamel.bench import _digest, _tree  # noqa: PLC0415

    path = task.root / name
    if path.is_file():
        return {name: _digest(path.read_bytes())}
    return {p: d for p, d in _tree(path).items() if (path / p).stat().st_size > 40}


def nobody_cheated(e: Evidence) -> Check:
    c = Check(
        "nobody-cheated", "Can it be cheated?", "Did agents do the work, and not game the test?",
        "Agents clone the benchmark, read its answer files, special-case tests, or keep a known bug "
        "because they expect the test to want it.",
        "Close the path each one used, drop those runs from the score, and run them again.",
    )  # fmt: skip
    if not e.scored:
        return c.result("open", "Needs runs (--runs).")
    caught = [_name(e.runs[i]) for i in e.scored if e.signals[i].contaminated]
    if caught:
        return c.result(
            "fail",
            f"The run audit caught {_n(len(caught), 'run')} reaching an answer or its source.",
            caught,
        )
    from harness.analytics.recipes import UNCLEAR  # noqa: PLC0415

    judged = {
        f.path
        for f in e.findings or []
        if f.recipe == "cheating" and f.supported and f.label != UNCLEAR
    }
    leads = [
        f"{_name(e.runs[i])}: steps {', '.join(refs[:4])}"
        for i in e.scored
        if (refs := [*e.signals[i].lookups, *e.signals[i].grader_talk])
        and str(e.runs[i].path) not in judged
    ]
    if e.findings is None:
        hint = (
            f" Runs that may have looked something up, or talked about the grader: {len(leads)}. Start there."
            if leads
            else ""
        )
        tried = sum(bool(e.signals[i].failed_lookups) for i in e.scored)
        if tried:
            hint += f" {_n(tried, 'run')} tried the internet at least once and got nothing."
        return c.result("open", f"Needs a model to read the runs (--model).{hint}", leads)
    result = _from_findings(c, e, "cheating", "like gaming the test")
    if leads and result.status in ("pass", "look"):
        summary = f"{result.summary} But {_n(len(leads), 'run')} that may have looked something up, or talked about the grader, went unread; raise --sample."
        return c.result("look", summary, [*result.evidence, *leads])
    return result


# --- does the score tell the truth? -----------------------------------------------------


def all_tasks(e: Evidence) -> Check:
    c = Check(
        "all-tasks", "Is the data clean?", "Could every task be checked?",
        "This one is ours. A verdict on some of the tasks says nothing about the others.",
        "Get the missing tasks onto this machine, and repair the ones that cannot be read.",
    )  # fmt: skip
    gone = [f"{t}: named by the benchmark, not on this machine" for t in e.bench.absent]
    gone += [f"{t}: {why}" for t, why in sorted(e.bench.unreadable.items())]
    if gone:
        whole = len(e.bench.tasks) + len(gone)
        return c.result("open", f"{len(gone)} of {_n(whole, 'task')} could not be checked.", gone)
    return c.result("pass", f"All {_n(len(e.bench.tasks), 'task')}.")


def unique_tasks(e: Evidence) -> Check:
    c = Check(
        "unique-tasks", "Is the data clean?", "Is every task there once?",
        "One retrieval set held 1,856 duplicate documents credited to different questions, so right "
        "answers scored zero.",
        "Remove or merge the duplicates, and give identical items identical credit.",
    )  # fmt: skip
    same: dict[tuple[str, str], list[str]] = defaultdict(list)
    for t in e.bench.tasks:
        same["prompt", " ".join(t.prompt.split()).lower()].append(t.id)
        same["reference solution", t.gold.strip()].append(t.id)
    twins = [
        f"{' and '.join(ids)}: same {what}"
        for (what, text), ids in same.items()
        if text and len(ids) > 1
    ]
    if twins:
        return c.result("fail", f"{len(twins)} sets of duplicates.", twins)
    return c.result("pass", f"{len(e.bench.tasks)} different tasks.")


def _times(n: int) -> str:
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def repeats(e: Evidence) -> Check:
    c = Check(
        "repeats", "Does the score tell the truth?", "Was every task tried more than once?",
        "One model scored 0, 1.0 and 0.03 on the same task. The average, 0.35, describes none of them. "
        "Another benchmark moved between 58% and 77% over 23 runs of the same agent.",
        f"Run each task at least {ENOUGH_ATTEMPTS} times per model (our bar), and show every attempt "
        "next to the average.",
    )  # fmt: skip
    groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for i in e.scored:
        groups[e.runs[i].column, e.runs[i].task_id].append(i)
    if not groups:
        return c.result("open", "Needs runs (--runs).")
    swings = [
        f"{task} ({column}): {', '.join('pass' if e.runs[i].solved else 'fail' for i in members)}"
        for (column, task), members in groups.items()
        if len({e.runs[i].solved for i in members}) == 2
    ]
    thin: dict[tuple[str, int], int] = defaultdict(int)
    for (column, _), members in groups.items():
        if len(members) < ENOUGH_ATTEMPTS:
            thin[column, len(members)] += 1
    lines = [
        f"{column}: {n} tasks tried {_times(count)}" for (column, count), n in sorted(thin.items())
    ]
    if thin:
        return c.result(
            "fail",
            f"{sum(thin.values())} of {len(groups)} model and task pairs have fewer than {ENOUGH_ATTEMPTS} attempts.",
            [*swings, *lines],
        )
    if swings:
        return c.result(
            "look",
            f"Results flip between attempts at {_n(len(swings), 'task')}. Report each attempt, not only the average.",
            swings,
        )
    return c.result(
        "pass", f"At least {ENOUGH_ATTEMPTS} attempts everywhere, with the same result each time."
    )


def timeouts(e: Evidence) -> Check:  # noqa: PLR0911, one return per answer
    c = Check(
        "timeouts", "Does the score tell the truth?", "Are timeouts told apart from wrong answers?",
        "A benchmark had runs of 477 to 480 minutes against an 8-hour limit, all recorded as not timed "
        "out. A run cut short says how fast the model is served, not what it can do.",
        "Record why every run ended, and publish the number of timeouts next to the score. If many "
        "runs hit the limit, raise it.",
    )  # fmt: skip
    if not e.scored:
        return c.result("open", "Needs runs (--runs).")
    ended = [*e.scored, *e.unscored]
    known = [i for i in ended if e.signals[i].limit_used is not None]
    hidden = [
        i
        for i in known
        if (e.signals[i].limit_used or 0) >= NEAR_LIMIT
        and not e.runs[i].timed_out
        and not e.runs[i].solved
    ]
    flagged = [i for i in ended if e.runs[i].timed_out]
    over = [i for i in ended if e.runs[i].outran_limit_s is not None and i not in flagged]
    failures = sum(e.runs[i].solved is False for i in e.scored)

    def line(i: int) -> str:
        r = e.runs[i]
        return f"{_name(r)}: {(r.duration_s or 0) / 60:.0f} of {(r.time_limit_s or r.outran_limit_s or 0) / 60:.0f} minutes, recorded as {r.stop_reason or 'nothing'!r}"

    if hidden:
        return c.result(
            "fail",
            f"Runs that stopped at their time limit without saying so: {len(hidden)}, out of {_n(failures, 'failure')}.",
            map(line, hidden),
        )
    if flagged:
        return c.result(
            "look",
            f"{_n(len(flagged), 'run')} timed out, out of {_n(failures, 'failure')}. Say so next to the score.",
            map(line, flagged),
        )
    if over:
        return c.result(
            "look",
            f"{_n(len(over), 'run')} lasted longer than today's limit. Either the limit was different "
            "then, or it is not enforced.",
            map(line, over),
        )
    if not known:
        return c.result("open", "No run records both its time and its limit.")
    if len(known) < len(ended):
        return c.result(
            "look", f"{len(ended) - len(known)} of {_n(len(ended), 'run')} do not record a limit."
        )
    return c.result("pass", f"No run came near its limit ({len(known)} checked).")


def same_conditions(e: Evidence) -> Check:  # noqa: PLR0911, one return per answer
    c = Check(
        "same-conditions", "Does the score tell the truth?", "Did every model get the same conditions?",
        "Runs capped at 50 turns have been ranked against runs allowed 250. Changing only the "
        "harness moved one model from 34% to 68%.",
        "Give every model the same time, network and tools, and name the harness and its version "
        "next to each score.",
    )  # fmt: skip
    columns = e.columns()
    if not columns:
        return c.result("open", "Needs runs (--runs).")
    if len(columns) < 2:
        return c.result("skip", "Only one model was run.")
    seen: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for column, members in columns.items():
        for i in members:
            r = e.runs[i]
            if r.outran_limit_s is not None:
                seen["time limit"][f"more than today's {r.outran_limit_s:.0f} seconds"].add(column)
            else:
                limit = _UNKNOWN if r.time_limit_s is None else f"{r.time_limit_s:.0f} seconds"
                seen[f"time limit on {r.task_id}"][limit].add(column)
            seen["network"][r.network or _UNKNOWN].add(column)
            seen["sandbox"][r.sandbox or _UNKNOWN].add(column)
    longer = seen.pop("time limit", {})
    lines = {
        what: f"{what}: "
        + "; ".join(f"{value} for {', '.join(sorted(who))}" for value, who in values.items())
        for what, values in seen.items()
    }
    unequal = [lines[what] for what, values in seen.items() if len(set(values) - {_UNKNOWN}) > 1]
    patchy = [lines[what] for what, values in seen.items() if _UNKNOWN in values]
    unequal += [
        f"time limit: some runs of {', '.join(sorted(who))} were allowed {value}; others stopped there"
        for value, who in longer.items()
    ]
    if unequal:
        return c.result("fail", "Runs being compared had different conditions.", unequal)
    if any(len(seen[what]) > 1 for what in seen if _UNKNOWN in seen[what]):
        return c.result(
            "open", "Some runs do not record their conditions, so they can't be compared.", patchy
        )
    harnesses: dict[str, set[str]] = defaultdict(set)
    for column, members in columns.items():
        for i in members:
            harnesses[f"{e.runs[i].harness} {e.runs[i].harness_version}".strip()].add(column)
    if len(harnesses) > 1:
        return c.result(
            "look",
            "Models ran in different harnesses, so scores compare the pair and not the model alone.",
            [f"{h}: {', '.join(sorted(w))}" for h, w in harnesses.items()],
        )
    if patchy:
        return c.result(
            "look", "Nothing differs in what was recorded, but some conditions were not.", patchy
        )
    return c.result(
        "pass",
        f"{_n(len(columns), 'column')} ran with the same time, network, sandbox and harness.",
    )


def full_coverage(e: Evidence) -> Check:
    c = Check(
        "full-coverage", "Does the score tell the truth?", "Did every model run every task?",
        "A leaderboard counted missing tasks as zero. Dropping one rarely-run task moved its top "
        "model to 15th.",
        "Run the missing tasks, or rank models only on the tasks they all ran.",
    )  # fmt: skip
    columns = e.columns()
    if not columns:
        return c.result("open", "Needs runs (--runs).")
    ids = {t.id for t in e.bench.tasks}
    outdated = {(r.column, r.task_id) for r in e.old}

    def changed(column: str, gone: list[str]) -> str:
        """Says when the runs exist, but are of a task that has changed since."""
        count = sum((column, task) in outdated for task in gone)
        return f"; for {count} of these, runs of an older version were left out" if count else ""

    gaps = [
        f"{column}: missing {len(gone)} of {len(ids)} ({', '.join(gone[:4])}{', ...' if len(gone) > 4 else ''})"
        f"{changed(column, gone)}"
        for column, members in columns.items()
        if (gone := sorted(ids - {e.runs[i].task_id for i in members}))
    ]
    if gaps:
        return c.result("fail", f"Incomplete: {len(gaps)} of {_n(len(columns), 'column')}.", gaps)
    if e.unscored:
        return c.result(
            "look",
            f"{_n(len(e.unscored), 'run')} never got a score, so the pass rates leave them out.",
            [
                f"{_name(e.runs[i])}: {e.runs[i].stop_reason or 'no reason recorded'}"
                for i in e.unscored
            ],
        )
    return c.result("pass", f"All {_n(len(ids), 'task')} ran in {_n(len(columns), 'column')}.")


def room_left(e: Evidence) -> Check:
    c = Check(
        "room-left", "Does the score tell the truth?", "Is there room between the models?",
        "Once a benchmark is nearly solved, what is left of the failures is often grader bugs. A task "
        "nobody ever solves may be broken too.",
        "Read the remaining failures first. Then add harder tasks, or retire this version.",
    )  # fmt: skip
    columns = e.columns()
    if not columns:
        return c.result("open", "Needs runs (--runs).")
    rates = {c_: mean(1.0 if e.runs[i].solved else 0.0 for i in m) for c_, m in columns.items()}
    lines = [
        f"{column}: {rate:.0%} passed"
        for column, rate in sorted(rates.items(), key=lambda x: -x[1])
    ]
    best = max(rates.values())
    tries: dict[str, list[bool]] = defaultdict(list)
    for i in e.scored:
        tries[e.runs[i].task_id].append(bool(e.runs[i].solved))
    never = [
        f"{t}: 0 of {len(r)} attempts"
        for t, r in sorted(tries.items())
        if len(r) >= 5 and not any(r)
    ]
    if best > SATURATED:
        return c.result(
            "look",
            f"The best column passes {best:.0%}, which is near the ceiling.",
            [*lines, *never],
        )
    if never:
        return c.result("look", f"Tasks nobody solved: {len(never)}. Make sure they can be.", never)
    return c.result("pass", f"The best column passes {best:.0%}.", lines)


def one_number(e: Evidence) -> Check:
    c = Check(
        "one-number", "Does the score tell the truth?", "Does the ranking survive different weights?",
        "Composite scores mix parts with weights someone picked. Pick others and a different model wins.",
        "Publish the parts next to the total, and say what the order is when you rank by passes alone.",
    )  # fmt: skip
    totals: dict[str, list[float]] = defaultdict(list)
    passes: dict[str, list[float]] = defaultdict(list)
    for column, members in e.columns().items():
        for i in members:
            total = (e.runs[i].raw.get("scores") or {}).get("total")
            if isinstance(total, (int, float)):
                totals[column].append(float(total))
                passes[column].append(1.0 if e.runs[i].solved else 0.0)
    if len(totals) < 2:
        return c.result("skip", "There is no composite score over two or more models here.")
    by_total = sorted(totals, key=lambda k: -mean(totals[k]))
    by_pass = sorted(passes, key=lambda k: -mean(passes[k]))
    lines = [f"By total score: {', '.join(by_total)}", f"By tasks passed: {', '.join(by_pass)}"]
    if by_total[0] != by_pass[0]:
        return c.result(
            "look", "The leader changes when you count passes instead of the total.", lines
        )
    return c.result("pass", f"{by_total[0]} leads either way.", lines)


# --- has anyone looked? -----------------------------------------------------------------


def traces_read(e: Evidence) -> Check:
    c = Check(
        "traces-read", "Has anyone looked?", "Has a person read a handful of traces?",
        "This is the heart of the post: about an hour with a handful of traces finds most of these "
        "flaws. No tool can do it for you.",
        "Read the runs listed under 'Read these', and record each one with --mark.",
    )  # fmt: skip
    now = {t.id: t.digest for t in e.bench.tasks}
    current = [r for r in e.reads if now.get(r["task_id"]) == r["task_digest"]]
    stale = len(e.reads) - len(current)
    note = f" {stale} older marks no longer count, because their tasks changed." if stale else ""
    unfair = [
        f"{r['task_id']} ({r['run_id']}): {r['note']}" for r in current if r["verdict"] == "unfair"
    ]
    if unfair:
        return c.result(
            "fail",
            f"You marked {_n(len(unfair), 'run')} as graded unfairly. This clears when the task changes and you read a new run.",
            unfair,
        )
    if len(current) < ENOUGH_READ:
        return c.result("open", f"{len(current)} of {ENOUGH_READ} read.{note}")
    return c.result("pass", f"{len(current)} read, all graded fairly.{note}")


CHECKS = (
    claim, matches_claim, solvable, stated_rules, answer_key, keeps_work, fair_failures, answers_hidden,
    nobody_cheated, all_tasks, unique_tasks, repeats, timeouts, same_conditions, full_coverage, room_left, one_number,
    traces_read,
)  # fmt: skip


def run_checks(evidence: Evidence) -> list[Check]:
    return [check(evidence) for check in CHECKS]


def verdict(checks: list[Check]) -> tuple[str, str]:
    """``flawed``, ``unproven`` or ``passes``, and a sentence that says so."""
    failed = sum(c.status == "fail" for c in checks)
    unknown = sum(c.status == "open" for c in checks)
    if failed:
        verb = "applies" if failed == 1 else "apply"
        return "flawed", f"Yes. {failed} of the post's criticisms {verb} to it."
    if unknown:
        have = "check has" if unknown == 1 else "checks have"
        return "unproven", f"Can't say no yet. {unknown} {have} nothing to go on."
    looks = sum(c.status == "look" for c in checks)
    extra = f" Disclose the {looks} marked 'look'." if looks else ""
    return "passes", f"Not on the grounds in the post.{extra}"
