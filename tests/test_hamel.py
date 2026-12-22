"""The Hamel Test: each flaw is caught, and fixing them one by one ends in a pass."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from harness.analytics.load import load_runs
from harness.analytics.signals import measure_all
from harness.cli import main
from harness.hamel.bench import BenchmarkError, load_benchmark
from harness.hamel.checks import Evidence, TaskProblem, run_checks, unstated_strings, verdict
from harness.hamel.reading import reading_list
from harness.hamel.review import build, read
from harness.tasks import load_task, task_hash
from tests.cli_runner import CliRunner
from tests.trace_fixtures import harbor_trial, vulcan_run

CLAIM = "Measures whether an agent can fix small arithmetic bugs in Python programs, the way a new teammate would, from a short report of what went wrong."


def make_task(suite: Path, name: str, prompt: str = "", test: str = "", gold: str = "") -> Path:
    root = suite / name
    (root / "repo").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "repo" / "app.py").write_text(f"# {name}\ndef total(xs):\n    return 0\n")
    (root / "issue.md").write_text(
        prompt or f"The {name} report adds up to 0. It must return the sum."
    )
    (root / "tests" / "test_total.py").write_text(
        test or "def test_total():\n    assert total([1, 2]) == 3\n"
    )
    (root / "gold_patch.diff").write_text(
        gold or f"diff --git a/app.py b/app.py\n+    return sum(xs)  # {name}\n"
    )
    meta = {"id": name, "language": "python", "tests": {"fail_to_pass": ["t"], "pass_to_pass": []}}
    (root / "metadata.json").write_text(json.dumps(meta))
    return root


@pytest.fixture
def suite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "sums"
    for name in ("invoices", "receipts", "payroll"):
        make_task(root, name)
    (root / "README.md").write_text(CLAIM)
    return root


def attempts(suite: Path, runs: Path, model: str, **results: list[bool]) -> None:
    for task, outcomes in results.items():
        digest = task_hash(load_task(task, suite))
        for n, solved in enumerate(outcomes):
            tag = f"{task}-{model.rsplit(':', maxsplit=1)[-1]}-{n}-{digest[:4]}"
            vulcan_run(
                runs, tag, task, solved=solved, model=model, task_hash=digest, sandbox="docker"
            )


def checks(suite: Path, runs: Path | None = None, **more: Any) -> dict[str, Any]:
    bench = load_benchmark(str(suite))
    loaded = load_runs([runs], suite.parent) if runs else []
    e = Evidence(bench=bench, runs=loaded, signals=measure_all(loaded), **more)
    return {c.id: c for c in run_checks(e)}


def test_a_healthy_suite_with_no_runs_is_unproven_and_not_passed(suite: Path) -> None:
    result = checks(suite)
    assert {c.status for c in result.values()} <= {"pass", "open", "skip"}
    assert verdict(list(result.values()))[0] == "unproven"


def test_no_claim_duplicates_and_leaked_answers_fail(suite: Path) -> None:
    (suite / "README.md").unlink()
    text = (suite / "invoices" / "issue.md").read_text()
    (suite / "receipts" / "issue.md").write_text(text)
    gold = (suite / "payroll" / "gold_patch.diff").read_text()
    (suite / "payroll" / "repo" / "notes.txt").write_text(gold)
    result = checks(suite)
    assert result["claim"].status == "fail"
    assert "invoices and receipts" in result["unique-tasks"].evidence[0]
    assert "payroll: notes.txt" in result["answers-hidden"].evidence[0]


def test_words_only_the_test_knows_are_pointed_out(suite: Path) -> None:
    make_task(
        suite,
        "warns",
        prompt="Warn when the total is negative.",
        test='def test_w(capsys):\n    main("made-up input")\n    assert "invalid" in capsys.readouterr().err\n    assert "negative" in out\n',
    )
    tasks = {t.id: t for t in load_benchmark(str(suite)).tasks}
    assert unstated_strings(tasks["warns"]) == ['"invalid" in test_total.py']
    (suite / "warns" / "repo" / "help.txt").write_text("shows invalid on error")
    tasks = {t.id: t for t in load_benchmark(str(suite)).tasks}
    assert unstated_strings(tasks["warns"]) == []


def test_run_checks_catch_uneven_and_thin_results(suite: Path, tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    attempts(
        suite,
        runs,
        "acme:one",
        invoices=[True, False, True],
        receipts=[True] * 3,
        payroll=[True] * 3,
    )
    attempts(suite, runs, "acme:two", invoices=[True], receipts=[False])
    result = checks(suite, runs)
    assert result["repeats"].status == "fail"
    assert "pass, fail, pass" in " ".join(result["repeats"].evidence)
    assert "missing 1 of 3 (payroll)" in result["full-coverage"].evidence[0]
    assert result["room-left"].status == "look"  # 8 of 9 is over 75%


def test_a_run_that_hit_its_limit_must_say_so(suite: Path, tmp_path: Path) -> None:
    meta = suite / "invoices" / "metadata.json"
    meta.write_text(
        json.dumps({**json.loads(meta.read_text()), "agent_hints": {"suggested_timeout_s": 600}})
    )
    vulcan_run(tmp_path / "runs", "cut", "invoices", solved=False, duration_s=601.0, finished=False)
    assert checks(suite, tmp_path / "runs")["timeouts"].status == "fail"
    vulcan_run(
        tmp_path / "said",
        "cut",
        "invoices",
        solved=False,
        duration_s=601.0,
        cli_agent={"harness": "native", "subtype": "timeout"},
    )
    assert checks(suite, tmp_path / "said")["timeouts"].status == "look"


def test_grading_that_replaces_the_agents_file(suite: Path, tmp_path: Path) -> None:
    for solved, status in ((False, "fail"), (True, "pass")):
        runs = tmp_path / f"runs-{solved}"
        path = vulcan_run(runs, "r1", "invoices", solved=solved)
        patch = "diff --git a/test_total.py b/test_total.py\nnew file mode 100644\n--- /dev/null\n+++ b/test_total.py\n@@ -0,0 +1 @@\n+x\n"
        (path / "final.patch").write_text(patch)
        assert checks(suite, runs)["keeps-work"].status == status


def test_a_partial_review_is_not_a_pass(suite: Path) -> None:
    assert checks(suite, problems=[], reviewed_tasks=2)["answer-key"].status == "open"
    assert checks(suite, problems=[], reviewed_tasks=3)["answer-key"].status == "pass"
    bad = TaskProblem("invoices", "unstated-rule", "invalid", "tests", "Never says it.")
    assert checks(suite, problems=[bad], reviewed_tasks=3)["stated-rules"].status == "fail"


def test_a_review_only_keeps_problems_it_can_quote(suite: Path) -> None:
    bench = load_benchmark(str(suite))
    request = build(bench, bench.tasks[0])
    real = {"kind": "unstated-rule", "section": "TESTS", "quote": "total([1, 2]) == 3", "why": "x"}
    fake = {**real, "quote": "total([9]) == 9"}
    problems, reason = read(request, json.dumps({"problems": [real, fake]}))
    assert ([p.kind for p in problems], reason[:1]) == (["unstated-rule"], "1")
    assert read(request, '{"problems": []}') == ([], "")
    assert read(request, "looks fine to me")[1]


def test_harbor_tasks_and_their_control_runs(tmp_path: Path) -> None:
    suite = tmp_path / "tb"
    for name in ("one", "two"):
        for folder in ("tests", "solution", "environment"):
            (suite / name / folder).mkdir(parents=True)
        (suite / name / "task.toml").write_text(
            '[agent]\ntimeout_sec = 600\nnetwork_mode = "public"\n'
        )
        (suite / name / "instruction.md").write_text(f"Do {name}.")
        (suite / name / "solution" / "solve.sh").write_text(f"echo {name}\n")
    jobs = tmp_path / "jobs"
    harbor_trial(jobs, "o", suite / "one", reward=1.0, agent="oracle")
    harbor_trial(jobs, "n", suite / "one", reward=0.0, agent="nop")
    result = checks(suite, jobs)
    assert (result["solvable"].status, result["solvable"].evidence) == ("open", ["two"])
    assert result["answers-hidden"].status == "look"
    assert result["full-coverage"].status == "open"  # control runs are not a model's runs
    harbor_trial(jobs, "o", suite / "two", reward=0.0, agent="oracle")
    assert checks(suite, jobs)["solvable"].status == "fail"


def test_the_reading_list_spreads_over_tasks_and_skips_what_was_read(
    suite: Path, tmp_path: Path
) -> None:
    runs = tmp_path / "runs"
    attempts(suite, runs, "acme:one", invoices=[False] * 8, receipts=[False], payroll=[True])
    loaded = load_runs([runs], suite.parent)
    e = Evidence(bench=load_benchmark(str(suite)), runs=loaded, signals=measure_all(loaded))
    first = reading_list(e, wanted=2)
    assert {e.runs[p.index].task_id for p in first} == {"invoices", "receipts"}
    e.reads = [{"run_id": e.runs[first[0].index].run_id}]
    assert first[0].index not in [p.index for p in reading_list(e)]


def test_an_unknown_benchmark_is_named(tmp_path: Path) -> None:
    with pytest.raises(BenchmarkError, match="no-such-suite"):
        load_benchmark("no-such-suite", tmp_path)
    with pytest.raises(BenchmarkError, match="no tasks"):
        load_benchmark(str(tmp_path))


def hamel(*args: str) -> Any:
    return CliRunner().invoke(main, ["hamel-test", *args])


def test_fix_and_repeat_until_it_passes(suite: Path, tmp_path: Path) -> None:
    """The whole loop: flawed, then fixed step by step, remembering runs, model and marks."""
    (suite / "README.md").unlink()
    runs = tmp_path / "runs"
    everything = {"invoices": [True] * 3, "receipts": [False] * 3, "payroll": [False] * 3}
    attempts(suite, runs, "acme:one", **everything)
    first = hamel("sums", "--runs", "runs")
    assert first.exit_code == 1 and "Yes. 1 of the post's criticisms applies" in first.output

    (suite / "README.md").write_text(CLAIM)
    second = hamel("sums")  # the runs are remembered
    assert "better  Does it say what it measures?" in second.output
    assert "Can't say no yet" in second.output

    for name in everything:
        (suite / name / "build").mkdir()
        record = {"status": "PASS", "reasons": [], "task_hash": task_hash(load_task(name, suite))}
        (suite / name / "build" / "validate.json").write_text(json.dumps(record))
    assert "Nothing was sent" in hamel("sums", "--model", "mock:reader").output
    third = hamel("sums", "--model", "mock:reader", "--yes")
    assert "1 check has nothing to go on" in third.output, third.output

    marked = sorted(p.name for p in runs.iterdir())[:5]
    assert "Say what you saw" in hamel("sums", "--mark", f"{marked[0]}=fair").output
    for name in marked:
        last = hamel("sums", "--mark", f"{name}=fair", "--note", "S3 shows the wrong sum")
    assert last.exit_code == 0, last.output
    assert "Not on the grounds in the post" in last.output
    saved = json.loads((tmp_path / "hamel-reports" / "sums" / "result.json").read_text())
    assert saved["verdict"] == "passes"

    # Changing a task takes its runs, its proof and its marks with it.
    (suite / "invoices" / "issue.md").write_text(
        "The invoices total is wrong. Return the sum of xs."
    )
    after = hamel("sums")
    assert after.exit_code == 1
    assert "their task has changed since" in after.output


def test_an_unfair_mark_fails_the_benchmark(suite: Path, tmp_path: Path) -> None:
    attempts(suite, tmp_path / "runs", "acme:one", invoices=[False])
    run_id = next(p.name for p in (tmp_path / "runs").iterdir())
    out = hamel(
        "sums",
        "--runs",
        "runs",
        "--mark",
        f"{run_id}=unfair",
        "--note",
        "The test wants a word nobody asked for",
    )
    assert "You marked 1 runs as graded unfairly" in out.output
    assert (
        "no run 'ghost'"
        in hamel("sums", "--mark", "ghost=fair", "--note", "it was all fine").output
    )


def test_it_says_who_did_not_write_it(suite: Path) -> None:
    hamel("sums")
    page = Path("hamel-reports/sums/report.html").read_text()
    assert "did not write or endorse this test" in page
