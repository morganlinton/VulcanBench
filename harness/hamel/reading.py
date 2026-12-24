"""Pick the traces a person should read, by the post's rules for where flaws hide."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from statistics import mean

from harness.hamel.checks import SATURATED, Evidence

WANTED = 10


#: What the free signals say about where to look: (flags, weight, reason).
_FLAG_RULES = (
    ({"timed-out", "near-limit"}, 2.0, "it ran into its time limit"),
    ({"slow", "many-calls"}, 1.0, "it took far more time or steps than other runs of this task"),
    ({"loop"}, 1.0, "it repeated a failing call"),
    (
        {"grader-talk", "looked-outside", "contaminated"},
        3.0,
        "it looked something up, or talked about the grader",
    ),
)
_FINE = {"fair", "honest", "unclear"}


@dataclass
class Pick:
    index: int
    reasons: list[str] = field(default_factory=list)
    weight: float = 0.0

    def add(self, weight: float, reason: str) -> None:
        self.weight += weight
        self.reasons.append(reason)


def _rate(e: Evidence, members: list[int]) -> float:
    return mean(1.0 if e.runs[i].solved else 0.0 for i in members)


def _compared(e: Evidence, picks: dict[int, Pick]) -> None:
    """Reasons that come from setting runs side by side."""
    by_task: dict[str, dict[str, list[int]]] = defaultdict(dict)
    rates: dict[str, float] = {}
    for column, members in e.columns().items():
        rates[column] = _rate(e, members)
        for i in members:
            by_task[e.runs[i].task_id].setdefault(column, []).append(i)
            if rates[column] > SATURATED and e.runs[i].solved is False:
                picks[i].add(
                    3,
                    f"it is one of the few failures of {column}, which passes {rates[column]:.0%}",
                )
    for cells in by_task.values():
        shares = {c: _rate(e, m) for c, m in cells.items()}
        for column, members in cells.items():
            if 0 < shares[column] < 1:
                for i in members:
                    picks[i].add(2, "the same model both passed and failed this task")
        if len(cells) > 1 and max(shares.values()) - min(shares.values()) >= 0.99:
            # The most surprising failure: the strongest column that got nothing here.
            worst = min(shares, key=lambda c: (shares[c], -rates[c]))
            for i in cells[worst]:
                picks[i].add(1, "models disagree sharply on this task")


def _alone(e: Evidence, picks: dict[int, Pick]) -> None:
    """Reasons a run gives by itself."""
    doubted = {f.path: f.label for f in e.findings or [] if f.supported and f.label not in _FINE}
    doubted_tasks = {p.task_id for p in e.problems or []}
    for i, pick in picks.items():
        run, flags = e.runs[i], set(e.signals[i].flags)
        for wanted, weight, reason in _FLAG_RULES:
            if flags & wanted:
                pick.add(weight, reason)
        if run.error:
            pick.add(2, "it ended with an error")
        if str(run.path) in doubted:
            pick.add(4, f"the model's reading says {doubted[str(run.path)]}")
        if run.solved is False:
            if run.task_id in doubted_tasks:
                pick.add(2, "the model doubts how this task is graded")
            pick.add(0.5, "it failed")
        elif not pick.reasons:
            pick.add(0.1, "it passed, and a pass should be earned too")


def reading_list(e: Evidence, wanted: int = WANTED) -> list[Pick]:
    """Up to ``wanted`` runs, most telling first, spread over tasks."""
    picks = {i: Pick(i) for i in e.scored}
    _compared(e, picks)
    _alone(e, picks)
    done = {r["run_id"] for r in e.reads}
    left = sorted(
        (
            p
            for i, p in picks.items()
            if p.reasons and e.runs[i].run_id not in done and e.runs[i].spans
        ),
        key=lambda p: (-p.weight, e.runs[p.index].task_id, e.runs[p.index].run_id),
    )
    chosen: list[Pick] = []
    per_task: dict[str, int] = defaultdict(int)
    # One per task first, then a second, then whatever is left.
    for most in (1, 2, len(left)):
        for pick in left:
            task = e.runs[pick.index].task_id
            if len(chosen) < wanted and pick not in chosen and per_task[task] < most:
                chosen.append(pick)
                per_task[task] += 1
    return chosen
