"""The starter task ``vulcanbench suite new-task`` writes.

A complete, passing example rather than a set of blanks: a small Python bug, a
hidden test that catches it, a regression guard and the reference fix. It
validates as written, so an author always edits from a working state and
``vulcanbench suite validate`` says which edit broke it.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

_ISSUE = """\
# `slugify` leaves repeated separators in the slug

`slugify("Hello,  World!")` should return `hello-world`. It returns
`hello---world-` instead: every character that is not a letter or a digit
becomes its own hyphen, and hyphens are left at the ends.

Fix `slugify` in `slug.py` so that any run of other characters becomes a single
hyphen, and the result never starts or ends with one.
"""

_BROKEN = '''\
"""Turn a title into a URL slug."""


def slugify(title: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in title.lower())
'''

_F2P = """\
from slug import slugify


def test_runs_of_separators_collapse():
    assert slugify("Hello,  World!") == "hello-world"


def test_no_hyphen_at_either_end():
    assert slugify("  Hello ") == "hello"
"""

_P2P = """\
from slug import slugify


def test_single_spaces_still_work():
    assert slugify("Release notes 2") == "release-notes-2"
"""

_GOLD = """\
diff --git a/slug.py b/slug.py
--- a/slug.py
+++ b/slug.py
@@ -2,4 +2,5 @@
 
 
 def slugify(title: str) -> str:
-    return "".join(c if c.isalnum() else "-" for c in title.lower())
+    words = "".join(c if c.isalnum() else " " for c in title.lower()).split()
+    return "-".join(words)
"""


def _metadata(task_id: str, today: str) -> dict[str, Any]:
    return {
        "id": task_id,
        "category": "bug_fix",
        "languages": ["python"],
        "difficulty": "easy",
        "task_complexity": "localized",
        "repo_scale": "micro",
        "created": today,
        "source": "hand-authored",
        "decontaminated": True,
        "decontamination_notes": f"Original task written {today}; not from any public repository.",
        "tests": {
            "fail_to_pass": [
                {
                    "name": "separators_collapse",
                    "cmd": "python -m pytest test_slug.py::test_runs_of_separators_collapse -q",
                },
                {
                    "name": "no_edge_hyphens",
                    "cmd": "python -m pytest test_slug.py::test_no_hyphen_at_either_end -q",
                },
            ],
            "pass_to_pass": [
                {"name": "single_spaces", "cmd": "python -m pytest test_slug_basic.py -q"}
            ],
        },
    }


def write_starter_task(task_dir: Path, *, today: str | None = None) -> list[str]:
    """Write the starter task into ``task_dir`` (which must not exist); the paths written."""
    today = today or date.today().isoformat()
    files = {
        "metadata.json": json.dumps(_metadata(task_dir.name, today), indent=2) + "\n",
        "issue.md": _ISSUE,
        "repo/slug.py": _BROKEN,
        "tests/test_slug.py": _F2P,
        "tests/test_slug_basic.py": _P2P,
        "gold_patch.diff": _GOLD,
    }
    task_dir.mkdir()
    for rel, text in files.items():
        path = task_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return list(files)
