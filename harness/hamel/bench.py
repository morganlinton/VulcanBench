"""Read a benchmark into one shape, whatever format it is in.

Two formats: VulcanBench suites (``metadata.json`` per task) and Harbor or
Terminal-Bench tasks (``task.toml`` per task).
"""

from __future__ import annotations

import hashlib
import json
import re
import tarfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness.analytics.analyze import task_text
from harness.analytics.load import harbor_task, inside
from harness.suite import load_suite, resolve_suites_home

_CLAIM_FILES = ("README.md", "CHARTER.md", "DESIGN.md")
_TEXT_LIMIT = 400_000


class BenchmarkError(ValueError):
    """The benchmark cannot be read, with the reason."""


@dataclass
class BenchTask:
    id: str
    root: Path
    prompt: str
    #: Hidden test files: path inside ``tests/`` to text (binary files are left out).
    tests: dict[str, str]
    #: Digest of every hidden test file, binary ones too.
    test_digests: dict[str, str]
    gold: str
    #: The files the agent starts with: path to digest.
    start: dict[str, str]
    metadata: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def digest(self) -> str:
        """Changes when the prompt, starting files, tests or reference solution do."""
        parts = [
            self.prompt,
            self.gold,
            sorted(self.test_digests.items()),
            sorted(self.start.items()),
        ]
        body = json.dumps(parts)
        return hashlib.sha256(body.encode()).hexdigest()[:16]


@dataclass
class Benchmark:
    id: str
    name: str
    root: Path
    format: str  # vulcanbench | harbor
    claim: str
    claim_source: str
    tasks: list[BenchTask]
    #: Tasks the manifest names that are not on this machine.
    absent: list[str] = field(default_factory=list)
    #: Task folders that could not be read, and why.
    unreadable: dict[str, str] = field(default_factory=dict)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tree(root: Path) -> dict[str, str]:
    if not root.is_dir():
        return {}
    return {
        p.relative_to(root).as_posix(): _digest(p.read_bytes())
        for p in sorted(root.rglob("*"))
        if p.is_file() and inside(root.parent, p) and "__pycache__" not in p.parts
    }


def _texts(root: Path) -> dict[str, str]:
    out = {}
    for path in sorted(root.rglob("*")) if root.is_dir() else []:
        if not path.is_file() or path.stat().st_size > _TEXT_LIMIT or not inside(root.parent, path):
            continue
        try:
            out[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
    return out


def _start_files(task: BenchTask) -> Iterator[tuple[str, bytes]]:
    """Every file the agent starts with: its path and what is in it."""
    for folder in (task.root / "repo", task.root / "environment"):
        for path in sorted(folder.rglob("*")) if folder.is_dir() else ():
            if path.is_file() and inside(task.root, path) and "__pycache__" not in path.parts:
                yield path.relative_to(folder).as_posix(), path.read_bytes()
    snapshot = task.root / "repo_snapshot.tar.gz"
    if snapshot.is_file():
        with tarfile.open(snapshot, "r:gz") as tar:
            for member in tar:
                opened = tar.extractfile(member) if member.isfile() else None
                if opened is not None:
                    yield member.name.removeprefix("./"), opened.read()


def start_mentions(task: BenchTask, words: list[str]) -> set[str]:
    """Which of ``words`` appear in the files the agent starts with."""
    wanted = {w: w.encode() for w in words}
    found: set[str] = set()
    for _, data in _start_files(task):
        found.update(w for w, raw in wanted.items() if w not in found and raw in data)
    return found


def start_texts(task: BenchTask, limit: int) -> dict[str, str]:
    """Text files the agent starts with, up to ``limit`` characters in all. The ones the tests
    and the reference solution name come first, then the shortest."""
    about = task.gold + "\n".join(task.tests.values())
    texts = {}
    for name, data in _start_files(task):
        if len(data) <= limit and b"\0" not in data:
            texts[name] = data.decode("utf-8", errors="replace")

    def rank(item: tuple[str, str]) -> tuple[bool, int, str]:
        path = Path(item[0])
        named = re.search(rf"\b{re.escape(path.stem)}\b", about) is not None
        return not named, len(item[1]), item[0]

    out = {}
    for name, text in sorted(texts.items(), key=rank):
        if len(text) <= limit:
            out[name] = text
            limit -= len(text)
    return out


def _snapshot(path: Path) -> dict[str, str]:
    out = {}
    with tarfile.open(path, "r:gz") as tar:
        for member in tar:
            opened = tar.extractfile(member) if member.isfile() else None
            if opened is not None:
                out[member.name.removeprefix("./")] = _digest(opened.read())
    return out


def _vulcan_task(root: Path) -> BenchTask:
    metadata = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
    if not isinstance(metadata, dict):
        raise ValueError("metadata.json is not an object")
    snapshot = root / "repo_snapshot.tar.gz"
    start = _tree(root / "repo") or (_snapshot(snapshot) if snapshot.is_file() else {})
    tests, digests = _texts(root / "tests"), _tree(root / "tests")
    verifier = root / "verifier.py"
    if verifier.is_file() and inside(root, verifier):
        tests["../verifier.py"] = verifier.read_text(encoding="utf-8", errors="replace")
        digests["../verifier.py"] = _digest(verifier.read_bytes())
    gold = root / "gold_patch.diff"
    return BenchTask(
        id=root.name,
        root=root,
        prompt=task_text(root),
        tests=tests,
        test_digests=digests,
        gold=gold.read_text(encoding="utf-8", errors="replace")
        if gold.is_file() and inside(root, gold)
        else "",
        start=start,
        metadata=metadata,
    )


def _harbor_task(root: Path) -> BenchTask:
    solution = _texts(root / "solution")
    return BenchTask(
        id=root.name,
        root=root,
        prompt=task_text(root),
        tests=_texts(root / "tests"),
        test_digests=_tree(root / "tests"),
        gold="\n".join(f"--- {name} ---\n{text}" for name, text in solution.items()),
        start=_tree(root / "environment"),
        metadata=harbor_task(root),
    )


def _claim(root: Path, manifest: dict[str, Any]) -> tuple[str, str]:
    """What the benchmark says about itself, and where it says it."""
    description = manifest.get("description")
    if isinstance(description, str) and len(description.split()) >= 5:
        return description, "suite.json"
    named = [manifest.get(k) for k in ("_charter", "charter", "plan")]
    # A manifest may add a remark after the path, which is relative to some folder above it.
    paths = [root / name for name in _CLAIM_FILES]
    for match in (re.match(r"\S+", n) for n in named if isinstance(n, str)):
        if match and ".." not in Path(match.group(0)).parts:
            paths += [folder / match.group(0) for folder in (root, *root.resolve().parents)]
    for path in paths:
        if path.is_file() and inside(path.parent, path):
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            if len(text.split()) >= 20:
                return text[:8000], str(path)
    return "", ""


def _looks_like_a_task(root: Path) -> bool:
    return not root.name.startswith((".", "_")) and any(
        (root / name).exists() for name in ("instruction.md", "issue.md", "tests", "solution")
    )


def _no_tasks(
    target: str, path: Path, wanted: list[str] | None, unreadable: dict[str, str]
) -> BenchmarkError:
    """Why a benchmark has no task to look at, and what to do about it."""
    if wanted == []:
        return BenchmarkError(
            f"{target} lists no tasks yet. Check one with 'vulcanbench suite validate', then add it "
            "with 'vulcanbench suite add-task'."
        )
    if wanted and not unreadable:
        some = ", ".join(wanted[:3]) + (", ..." if len(wanted) > 3 else "")
        return BenchmarkError(
            f"none of the tasks {target} names is on this machine ({len(wanted)}: {some}). "
            f"Put their folders in {path}."
        )
    why = "".join(f" {name}: {reason}." for name, reason in list(unreadable.items())[:3])
    return BenchmarkError(
        f"no tasks in {path}.{why} Each task needs a metadata.json (VulcanBench) or a task.toml "
        "(Harbor, Terminal-Bench)."
    )


def load_benchmark(target: str, suites_home: Path | None = None) -> Benchmark:
    """A benchmark by suite name, or by the path of a folder of tasks (or one task)."""
    path = Path(target).expanduser()
    wanted: list[str] | None = None
    if not path.is_dir():
        try:
            suite = load_suite(target, suites_home=resolve_suites_home(suites_home))
        except (ValueError, FileNotFoundError) as exc:
            raise BenchmarkError(f"{target!r} is not a folder or a known suite ({exc})") from exc
        path, wanted = suite.tasks_root, suite.task_ids
    manifest: dict[str, Any] = {}
    if (path / "suite.json").is_file():
        try:
            manifest = json.loads((path / "suite.json").read_text(encoding="utf-8"))
        except ValueError as exc:
            raise BenchmarkError(f"{path / 'suite.json'} is not valid JSON: {exc}") from exc
        listed = manifest.get("tasks")
        if wanted is None and isinstance(listed, list):
            wanted = [str(t) for t in listed]
    # Private tasks belong to the benchmark too. Their folders may or may not be here.
    named = manifest.get("private_tasks")
    private = [str(t) for t in named] if isinstance(named, (dict, list)) else []
    if wanted is not None:
        wanted = [*wanted, *private]
    alone = any((path / name).is_file() for name in ("metadata.json", "task.toml"))
    roots = [path] if alone else sorted(p for p in path.iterdir() if p.is_dir())
    if wanted is not None and not alone:
        roots = [p for p in roots if p.name in set(wanted)]
    tasks: list[BenchTask] = []
    formats = set()
    unreadable: dict[str, str] = {}
    for root in roots:
        harbor = (root / "task.toml").is_file()
        if not harbor and not (root / "metadata.json").is_file():
            if _looks_like_a_task(root):
                unreadable[root.name] = "it has no metadata.json or task.toml"
            continue
        try:
            tasks.append(_harbor_task(root) if harbor else _vulcan_task(root))
            formats.add("harbor" if harbor else "vulcanbench")
        except (OSError, EOFError, ValueError, tarfile.TarError, zlib.error) as exc:
            unreadable[root.name] = f"{type(exc).__name__}: {exc}"[:200]
    if not tasks:
        raise _no_tasks(target, path, wanted, unreadable)
    have = {t.id for t in tasks} | set(unreadable)
    expected = private if wanted is None else wanted
    claim, source = _claim(path, manifest)
    name = str(manifest.get("display_name") or manifest.get("name") or path.name).split(" (")[0]
    ident = target if not Path(target).expanduser().is_dir() else path.resolve().name
    return Benchmark(
        id=re.sub(r"[^A-Za-z0-9._-]+", "-", ident),
        name=name,
        root=path,
        format="+".join(sorted(formats)),
        claim=claim,
        claim_source=source,
        tasks=tasks,
        absent=sorted({t for t in expected if t not in have}) if not alone else [],
        unreadable=unreadable,
    )
