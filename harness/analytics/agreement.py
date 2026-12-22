"""Check the model's labels against yours, before trusting its counts.

``analyze`` writes ``review.csv``: a random sample of findings with your column
left empty and the model's answer left out, so its label does not sway yours.
Fill it in, and this compares the two.
"""

from __future__ import annotations

import csv
import json
import random
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from harness.analytics.analyze import Finding
from harness.analytics.recipes import Recipe

COLUMNS = (
    "id",
    "recipe",
    "question",
    "task_id",
    "run",
    "trace_page",
    "choices",
    "your_label",
    "notes",
)
#: Below this many labels a rate is an anecdote.
ENOUGH = 20


class ReviewError(ValueError):
    """A review file that cannot be read, with the reason."""


def write_review(
    out: Path, findings: list[Finding], recipes: list[Recipe], pages: dict[str, str], size: int = 30
) -> int:
    """Write the blank review sheet. The sample is random, so its rates carry over."""
    known = {r.name: r for r in recipes}
    pool = [f for f in findings if f.supported and f.recipe in known]
    random.Random(0).shuffle(pool)
    with (out / "review.csv").open("w", encoding="utf-8", newline="") as sink:
        writer = csv.writer(sink)
        writer.writerow(COLUMNS)
        for f in pool[:size]:
            recipe = known[f.recipe]
            writer.writerow(
                [f.id, f.recipe, recipe.title, f.task_id, f.run_id, pages.get(f.path, ""),
                 " | ".join(recipe.allowed), "", ""]
            )  # fmt: skip
    return min(size, len(pool))


@dataclass
class LabelScore:
    label: str
    yours: int
    models: int
    both: int

    @property
    def found(self) -> float | None:
        """Of the runs you gave this label, the share the model also gave it."""
        return self.both / self.yours if self.yours else None

    @property
    def right(self) -> float | None:
        """Of the runs the model gave this label, the share you agreed with."""
        return self.both / self.models if self.models else None


def compare(review: Path) -> dict[str, Any]:
    """Agreement per recipe, from a filled-in ``review.csv`` next to ``findings.jsonl``."""
    source = review.parent / "findings.jsonl"
    if not review.is_file() or not source.is_file():
        raise ReviewError(f"need {review.name} and findings.jsonl in the same folder")
    model = {}
    for line in source.read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            model[item["id"]] = item["label"]
    pairs: dict[str, list[tuple[str, str]]] = defaultdict(list)
    with review.open(encoding="utf-8-sig", newline="") as opened:
        try:
            rows = list(csv.DictReader(opened))
        except UnicodeDecodeError as exc:
            raise ReviewError(f"{review.name} is not UTF-8: save it as 'CSV UTF-8'") from exc
        for number, row in enumerate(rows, 2):
            label = (row.get("your_label") or "").strip()
            if not label:
                continue
            allowed = [c.strip() for c in (row.get("choices") or "").split("|")]
            if label not in allowed:
                raise ReviewError(f"line {number}: {label!r} is not one of {', '.join(allowed)}")
            if row.get("id") not in model:
                raise ReviewError(f"line {number}: no finding with id {row.get('id')!r}")
            pairs[row["recipe"]].append((label, model[row["id"]]))
    if not pairs:
        raise ReviewError("no labels filled in yet: put your answer in the your_label column")
    out: dict[str, Any] = {}
    for recipe, items in sorted(pairs.items()):
        labels = sorted({x for pair in items for x in pair})
        out[recipe] = {
            "labeled": len(items),
            "agree": sum(a == b for a, b in items),
            "enough": len(items) >= ENOUGH,
            "labels": [
                LabelScore(
                    x,
                    sum(a == x for a, _ in items),
                    sum(b == x for _, b in items),
                    sum(a == b == x for a, b in items),
                )
                for x in labels
            ],
        }
    return out
