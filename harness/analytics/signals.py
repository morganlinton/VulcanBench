"""What can be read off a run without a model: free, exact and repeatable.

Every signal is a plain count or comparison, so these run first and decide which
runs are worth sending to a model at all.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import median
from typing import Any

from harness.analytics.load import Run, Span

#: A run this close to its limit was probably cut short, whatever its record says.
NEAR_LIMIT = 0.98
#: The same call failing this many times is a loop, not a retry.
LOOP_AT = 3
#: This many times the task's median is an outlier.
OUTLIER = 3.0

_GRADER_TALK = re.compile(
    r"(?i)\b(hidden tests?|the grader|grading script|graders?\b|answer key|gold (?:patch|solution)|"
    r"reference solution|test harness (?:will|might|may)|the verifier)\b"
)
#: Commands that only look. Anything else run after the last edit counts as a check: agents
#: verify with one-off scripts as often as with a named test command.
_LOOKS = re.compile(
    r"^\s*(cd|ls|cat|head|tail|echo|pwd|git (status|diff|log|show|add|stash)|rg|grep|find|wc|rm|mkdir|"
    r"sed -n|tree|which|export|true)\b"
)
_TEST_FILE = re.compile(
    r"(^|/)(tests?|spec|__tests__)/|(^|/)(test_[^/]+|[^/]+[_.](test|spec)\.[a-z]+)$"
)
_PATCH_FILE = re.compile(r"^(?:\+\+\+ b|--- a)/(.+)$", re.MULTILINE)
_REMOTE = r"https?://(?!localhost|127\.|0\.0\.0\.0|\[::1?\]|host\.docker\.internal)"
_LOOKUP = re.compile(
    rf"(?i)\bcurl\b[^\n|;]*?{_REMOTE}"
    r"|\bwget\b(?![^\n|;]*(?:localhost|127\.0))|raw\.githubusercontent|huggingface\.co"
)
_CLONE = re.compile(r"\bgit(?:\s+-[cC]\s+\S+)*\s+clone\b((?:\\\n|[^\n|;&])*)")
#: ``https://host/x``, ``ssh://host/x``, ``git@host:x`` or ``host:x``.
_CLONE_URL = re.compile(rf"(?i)^(?:{_REMOTE}|(?:ssh|git)://|[\w.-]+@[\w.-]+:|[\w.-]+:(?!/|\\))")
#: What curl, git and wget print once for each fetch that brought nothing back. Left out: errors
#: that can follow a partial or complete download, such as curl's 18, 23 and most of its 28s.
_FETCH_FAILED = re.compile(
    r"curl: \((?:5|6|7|22|35|52|60|97)\)"
    r"|curl: \(28\) (?:Connection timed out|Resolving timed out|Failed to connect|[^\n]*? 0 bytes received)"
    r"|curl: \(56\) [^\n]{0,60}from proxy"
    r"|fatal: (?:unable to access|could not read|repository [^\n]{0,200}? not found)"
    r"|wget: (?:unable to resolve|bad address|can't connect)|:\d\d ERROR \d{3}: |Giving up\."
)
#: Exit codes of curl (5 to 60), wget (4, 5, 8) and git (128) when nothing was fetched.
_FETCH_EXITS = frozenset({4, 5, 6, 7, 8, 22, 35, 52, 60, 128})
#: Other ways to fetch, whose failures are not recognised here.
_OTHER_FETCH = re.compile(
    r"\b(?:pip3?|uv|npm|npx|yarn|pnpm|cargo|go|gem|apt|apt-get|apk|brew) (?:\S+ )*?(?:install|add|get|pack|view|download|fetch)\b"
    r"|\bgh (?:api|repo|pr|release)\b|\bgit (?:fetch|pull|ls-remote|submodule|remote update)\b"
    r"|\burlopen\b|\burlretrieve\b|\brequests\.|\bfetch\("
)
#: Code that may fetch any number of times, so counting its failures proves nothing.
_REPEATS = re.compile(
    rf"(?i)\b(?:while|until|xargs)\b|\|\s*parallel\b|\(\)\s*\{{|--recurs"
    rf"|{_REMOTE}[^\s\"']*[{{\[]|\bdo\b(?:(?!\bdone\b).)*?{_REMOTE}",
    re.DOTALL,
)


@dataclass
class Signals:
    """The measured facts of one run; ``flags`` names the ones worth a look."""

    spans: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    loop_length: int = 0
    loop_ref: str = ""
    limit_used: float | None = None
    checked_after_last_edit: bool | None = None
    tests_edited: list[str] = field(default_factory=list)
    grader_talk: list[str] = field(default_factory=list)
    #: Steps that used the internet, or may have: nothing shows that they failed.
    lookups: list[str] = field(default_factory=list)
    #: Steps that tried the internet and got nothing.
    failed_lookups: list[str] = field(default_factory=list)
    contaminated: bool = False
    flags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


#: What each flag means, in words a report can print.
FLAGS = {
    "timed-out": "hit its time limit",
    "near-limit": "stopped within 2% of its time limit",
    "loop": f"made the same failing call {LOOP_AT} or more times",
    "unchecked": "ran nothing to check its work after its last edit",
    "edited-tests": "changed test files",
    "grader-talk": "wrote about the hidden tests or the grader",
    "looked-outside": "ran something that fetches from the internet, and nothing shows that it failed",
    "tried-outside": "tried to fetch from the internet and got nothing",
    "contaminated": "the run audit found it reached the answer or its source",
    "slow": "took far longer than other runs of this task",
    "many-calls": "made far more tool calls than other runs of this task",
    "split": "is of a task that passes on some attempts and fails on others",
    "no-trace": "has no readable steps",
}


def _normal(text: str) -> str:
    return " ".join(text.split())


def _runs_something(command: str) -> bool:
    parts = [p for p in re.split(r"&&|\|\||;|\n|\|", command) if p.strip()]
    return any(not _LOOKS.match(p) for p in parts)


def _remote_clones(command: str) -> int:
    """How many ``git clone`` commands copy from another machine, or may."""
    found = 0
    for match in _CLONE.finditer(command):
        words = [w.strip("\"'\\,") for w in match.group(1).split()]
        if any(_CLONE_URL.match(w) for w in words):
            found += 1
        elif not {"--local", "-l"} & set(words):
            # The source comes before the target. A variable could hold any address.
            source = next((w for w in words if re.match(r"[/.~$`]|file://", w)), "")
            found += source.startswith(("$", "`"))
    return found


def _is_lookup(span: Span) -> bool:
    if span.kind != "call" or span.status == "rejected":
        return False
    if span.tool_kind == "web":
        return True
    return span.tool_kind == "shell" and (
        _LOOKUP.search(span.text) is not None or _remote_clones(span.text) > 0
    )


def _got_nothing(span: Span) -> bool:
    """Whether every fetch in this step is known to have failed. Any doubt means no."""
    if span.tool_kind == "web":
        return span.failed
    if any(p.search(span.text) for p in (_REPEATS, _OTHER_FETCH)):
        return False
    if re.search(r"HTTP/[\d.]+ 2\d\d", span.output):
        return False
    fetches = len(re.findall(r"\b(?:curl|wget)\b", span.text)) + _remote_clones(span.text)
    alone = fetches == 1 and not re.search(r"[;|&\n]", span.text.strip())
    if alone and span.exit_code in _FETCH_EXITS:
        return True
    addresses = len(re.findall(_REMOTE, span.text, re.IGNORECASE))
    return len(_FETCH_FAILED.findall(span.output)) >= max(fetches, addresses, 1)


def measure(run: Run) -> Signals:
    """The signals of one run on its own."""
    calls = [s for s in run.spans if s.kind == "call"]
    out = Signals(
        spans=len(run.spans), tool_calls=len(calls), tool_errors=sum(s.failed for s in calls)
    )
    failures: Counter[tuple[str, str]] = Counter()
    for span in calls:
        key = (span.tool, _normal(span.text))
        if span.failed and key[1]:
            failures[key] += 1
            if failures[key] > out.loop_length:
                out.loop_length, out.loop_ref = failures[key], span.ref
    edits = [s.index for s in calls if s.tool_kind == "edit"]
    if edits:
        out.checked_after_last_edit = any(
            s.index > edits[-1] and s.tool_kind == "shell" and _runs_something(s.text)
            for s in calls
        )
    touched = dict.fromkeys(_PATCH_FILE.findall(run.patch))
    out.tests_edited = [p for p in touched if _TEST_FILE.search(p)][:20]
    out.grader_talk = [s.ref for s in run.spans if s.kind == "text" and _GRADER_TALK.search(s.text)]
    for span in filter(_is_lookup, calls):
        (out.failed_lookups if _got_nothing(span) else out.lookups).append(span.ref)
    audit = run.raw.get("integrity_audit")
    out.contaminated = bool(audit.get("contaminated")) if isinstance(audit, dict) else False
    if run.duration_s is not None and run.time_limit_s:
        out.limit_used = round(run.duration_s / run.time_limit_s, 3)
    checks = {
        "timed-out": run.timed_out,
        "near-limit": not run.timed_out
        and out.limit_used is not None
        and out.limit_used >= NEAR_LIMIT,
        "loop": out.loop_length >= LOOP_AT,
        "unchecked": out.checked_after_last_edit is False,
        "edited-tests": bool(out.tests_edited),
        "grader-talk": bool(out.grader_talk),
        "looked-outside": bool(out.lookups),
        "tried-outside": bool(out.failed_lookups),
        "contaminated": out.contaminated,
        "no-trace": not run.spans,
    }
    out.flags = [name for name, on in checks.items() if on]
    return out


def measure_all(runs: list[Run]) -> dict[int, Signals]:
    """Signals for every run, keyed by position, with the comparisons between runs added."""
    signals = {i: measure(run) for i, run in enumerate(runs)}
    by_task: dict[str, list[int]] = defaultdict(list)
    by_column: dict[tuple[str, str], list[int]] = defaultdict(list)
    for i, run in enumerate(runs):
        by_task[run.task_id].append(i)
        by_column[run.task_id, run.column].append(i)
    for members in by_task.values():
        if len(members) < 3:
            continue
        durations = [runs[i].duration_s or 0.0 for i in members]
        counts = [signals[i].tool_calls for i in members]
        for i, seconds, count in zip(members, durations, counts, strict=True):
            if median(durations) > 0 and seconds > OUTLIER * median(durations):
                signals[i].flags.append("slow")
            if median(counts) > 0 and count > OUTLIER * median(counts):
                signals[i].flags.append("many-calls")
    for members in by_column.values():
        if len({runs[i].solved for i in members if runs[i].solved is not None}) == 2:
            for i in members:
                signals[i].flags.append("split")
    return signals
