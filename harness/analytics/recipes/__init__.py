"""The ready-made trace questions, one TOML file each.

A recipe is a question, which runs it applies to, and the only answers allowed.
Copy one, change it, and pass the file's path to ``--recipe`` to ask your own.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
SELECTIONS = ("any", "failed", "solved", "stuck", "pairs")
INCLUDES = ("task", "tests", "patch", "result")
#: Always allowed: a model with no way to say "I can't tell" will guess.
UNCLEAR = "unclear"


class RecipeError(ValueError):
    """A recipe file that cannot be used, with the reason."""


@dataclass(frozen=True)
class Recipe:
    name: str
    title: str
    instructions: str
    labels: dict[str, str]
    about: str = ""
    select: str = "any"
    include: tuple[str, ...] = ("task", "result")
    #: Labels that mean something is wrong (the Hamel Test reads these).
    problems: tuple[str, ...] = field(default=())

    @property
    def allowed(self) -> tuple[str, ...]:
        return (*self.labels, UNCLEAR)


def names() -> list[str]:
    return sorted(p.stem for p in HERE.glob("*.toml"))


def load(name_or_path: str) -> Recipe:
    """A built-in recipe by name, or your own by path."""
    path = HERE / f"{name_or_path}.toml"
    if not path.is_file():
        path = Path(name_or_path)
    if not path.is_file():
        raise RecipeError(f"no recipe {name_or_path!r}. Built in: {', '.join(names())}")
    try:
        body = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise RecipeError(f"{path}: {exc}") from exc
    title, instructions = body.get("title"), body.get("instructions")
    if not isinstance(title, str) or not isinstance(instructions, str) or not instructions.strip():
        raise RecipeError(f"{path}: needs a title and instructions")
    labels = body.get("labels")
    if (
        not isinstance(labels, dict)
        or len(labels) < 2
        or not all(isinstance(v, str) for v in labels.values())
    ):
        raise RecipeError(
            f"{path}: needs a [labels] table with at least two labels and what each means"
        )
    select = body.get("select", "any")
    if select not in SELECTIONS:
        raise RecipeError(f"{path}: select must be one of {', '.join(SELECTIONS)}")
    include = body.get("include", ["task", "result"])
    if not isinstance(include, list) or not set(include) <= set(INCLUDES):
        raise RecipeError(f"{path}: include may list {', '.join(INCLUDES)}")
    problems = (body.get("flags") or {}).get("problem", [])
    if not isinstance(problems, list) or not set(problems) <= set(labels):
        raise RecipeError(f"{path}: flags.problem must list labels from [labels]")
    return Recipe(
        name=path.stem,
        title=title,
        about=str(body.get("about") or ""),
        instructions=instructions.strip(),
        labels=labels,
        select=select,
        include=tuple(include),
        problems=tuple(problems),
    )


def question(text: str) -> Recipe:
    """A one-off yes or no question (``--ask``)."""
    if not text.strip():
        raise RecipeError("the question is empty")
    return Recipe(
        name="question",
        title=text.strip(),
        about="Your own question.",
        instructions=(
            f"Answer this question about the run: {text.strip()}\n\n"
            "Answer from what the trace shows, not from what is likely."
        ),
        labels={"yes": "The trace shows it.", "no": "The trace shows it did not happen."},
        include=("task", "patch", "result"),
    )
