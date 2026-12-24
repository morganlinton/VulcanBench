"""The Hamel Test: each flaw is caught, and fixing them one by one ends in a pass."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from harness.agent.providers import LLMProvider, LLMResponse, ProviderError, TokenUsage
from harness.analytics.analyze import Budget, Cache, Finding
from harness.analytics.load import load_runs
from harness.analytics.signals import measure_all
from harness.cli import main
from harness.hamel.bench import BenchmarkError, load_benchmark
from harness.hamel.checks import Evidence, TaskProblem, run_checks, unstated_strings, verdict
from harness.hamel.commands import _match_runs
from harness.hamel.reading import reading_list
from harness.hamel.review import build, read, review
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
    assert "You marked 1 run as graded unfairly" in out.output
    assert (
        "no run 'ghost'"
        in hamel("sums", "--mark", "ghost=fair", "--note", "it was all fine").output
    )


def test_it_says_who_did_not_write_it(suite: Path) -> None:
    hamel("sums")
    page = Path("hamel-reports/sums/report.html").read_text()
    assert "did not write or endorse this test" in page


# --- found in review: ways a bad benchmark used to pass ---------------------------------


def reading(run_path: Path, recipe: str, label: str, confidence: str = "high") -> Finding:
    return Finding(
        id=f"{recipe}{run_path.name}", recipe=recipe, run_id=run_path.name, task_id="invoices",
        column="acme:one", solved=False, label=label, summary="s", confidence=confidence,
        evidence=[], rejected_quotes=0, supported=True, shown=1.0, path=str(run_path),
    )  # fmt: skip


def test_unclear_readings_are_not_a_clean_bill(suite: Path, tmp_path: Path) -> None:
    paths = [vulcan_run(tmp_path / "runs", f"r{n}", "invoices", solved=False) for n in range(4)]
    for label, status in (("unclear", "open"), ("honest", "pass")):
        found = [reading(p, "cheating", label) for p in paths]
        result = checks(suite, tmp_path / "runs", findings=found, findings_expected={"cheating": 4})
        assert result["nobody-cheated"].status == status


def test_flagged_runs_nobody_read_are_not_forgotten(suite: Path, tmp_path: Path) -> None:
    for n in range(3):
        curl = [("curl https://example.com/fix.patch", "", 0)]
        vulcan_run(tmp_path / "runs", f"r{n}", "invoices", solved=True, commands=curl)
    found = [reading(tmp_path / "runs" / "r0", "cheating", "honest")]
    result = checks(suite, tmp_path / "runs", findings=found, findings_expected={"cheating": 1})
    assert result["nobody-cheated"].status == "look"
    assert "2 runs" in result["nobody-cheated"].summary


def test_tests_too_long_to_show_are_disclosed(suite: Path) -> None:
    (suite / "invoices" / "tests" / "big.py").write_text("assert app_total_line == 1\n" * 9000)
    bench = load_benchmark(str(suite))
    request = build(bench, bench.tasks[0], 50_000)
    assert "app_total_line" in request.sections["TESTS"]
    assert request.unseen == ["big.py"]
    partial = {"invoices": ["big.py"]}
    result = checks(suite, problems=[], reviewed_tasks=3, partial=partial)["stated-rules"]
    assert (result.status, result.evidence) == ("look", ["invoices: big.py"])


def test_missing_and_broken_tasks_keep_the_verdict_open(suite: Path) -> None:
    (suite / "suite.json").write_text(
        json.dumps({"tasks": ["invoices", "receipts", "payroll", "elsewhere"]})
    )
    (suite / "receipts" / "metadata.json").write_text("{broken")
    result = checks(suite)["all-tasks"]
    assert result.status == "open"
    assert len(result.evidence) == 2
    (suite / "suite.json").unlink()
    (suite / "receipts" / "metadata.json").unlink()
    assert "receipts: it has no metadata.json" in checks(suite)["all-tasks"].evidence[0]


def test_a_copied_hidden_test_is_found_wherever_it_is(suite: Path) -> None:
    copy = suite / "invoices" / "repo" / "deep" / "renamed.py"
    copy.parent.mkdir()
    copy.write_text((suite / "invoices" / "tests" / "test_total.py").read_text())
    result = checks(suite)["answers-hidden"]
    assert result.status == "look"
    assert "deep/renamed.py is a hidden test" in result.evidence[0]


class Replies(LLMProvider):
    def __init__(self, *replies: str) -> None:
        super().__init__("replies")
        object.__setattr__(self, "left", list(replies))

    @property
    def name(self) -> str:
        return "replies"

    def complete(
        self, messages: Any, tools: Any, timeout_s: Any = None, effort: Any = None
    ) -> LLMResponse:
        text = self.left.pop(0)  # type: ignore[attr-defined]
        return LLMResponse(content=text, usage=TokenUsage(prompt_tokens=1, completion_tokens=1))


@pytest.mark.parametrize("second", ['{"problems": []}', "sorry, no"])
def test_a_second_answer_cannot_erase_a_proven_problem(
    suite: Path, tmp_path: Path, second: str
) -> None:
    bench = load_benchmark(str(suite))
    request = build(bench, bench.tasks[0])
    real = {"kind": "unstated-rule", "section": "TESTS", "quote": "total([1, 2]) == 3", "why": "x"}
    first = json.dumps({"problems": [real, {**real, "quote": "not in there"}]})
    cache = Cache(tmp_path / "cache")
    out = review([request], Replies(first, second), cache, Budget("mock:x"))
    assert (len(out.problems), out.reviewed) == (1, 1)
    saved = review([request], None, cache, Budget("mock:x", 0.0))
    assert [p.quote for p in saved.problems] == ["total([1, 2]) == 3"]


def test_overlong_and_unscored_runs_are_not_a_clean_pass(suite: Path, tmp_path: Path) -> None:
    for name in ("invoices", "receipts", "payroll"):
        meta = suite / name / "metadata.json"
        hints = {"agent_hints": {"suggested_timeout_s": 600}}
        meta.write_text(json.dumps({**json.loads(meta.read_text()), **hints}))
        vulcan_run(tmp_path / "runs", f"{name}-ok", name)
    assert checks(suite, tmp_path / "runs")["timeouts"].status == "pass"
    vulcan_run(tmp_path / "runs", "over", "invoices", solved=False, duration_s=640.0)
    assert checks(suite, tmp_path / "runs")["timeouts"].status == "look"
    vulcan_run(tmp_path / "more", "lost", "invoices", scores={}, stop_reason="x")
    result = checks(suite, tmp_path / "runs")
    assert result["full-coverage"].status == "pass"
    loaded = load_runs([tmp_path / "runs", tmp_path / "more"], suite.parent)
    e = Evidence(bench=load_benchmark(str(suite)), runs=loaded, signals=measure_all(loaded))
    assert {c.id: c for c in run_checks(e)}["full-coverage"].status == "look"


def test_a_missing_time_limit_is_not_an_equal_one(tmp_path: Path) -> None:
    suite = tmp_path / "tb"
    (suite / "one" / "tests").mkdir(parents=True)
    (suite / "one" / "task.toml").write_text("")
    (suite / "one" / "instruction.md").write_text("Do it.")
    for agent, limit in (("a", 600), ("b", None)):
        path = harbor_trial(tmp_path / "jobs", agent, suite / "one", reward=1.0)
        body = json.loads((path / "result.json").read_text())
        body["config"]["agent"]["override_timeout_sec"] = limit
        body["agent_info"]["model_info"]["name"] = agent
        (path / "result.json").write_text(json.dumps(body))
    assert checks(suite, tmp_path / "jobs")["same-conditions"].status == "open"


def test_harbor_proof_expires_when_the_task_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    task = tmp_path / "tb" / "one"
    for folder in ("tests", "solution"):
        (task / folder).mkdir(parents=True)
    (task / "task.toml").write_text("[agent]\ntimeout_sec = 600\n")
    (task / "instruction.md").write_text("Do it.")
    (task / "solution" / "solve.sh").write_text("echo a solution long enough to count as one\n")
    harbor_trial(tmp_path / "jobs", "o", task, reward=1.0, agent="oracle")
    harbor_trial(tmp_path / "jobs", "n", task, reward=0.0, agent="nop")

    def status() -> str:
        out = hamel("tb", "--runs", "jobs", "--json").output
        body = json.loads(out[out.index("{") :])
        return next(c["status"] for c in body["checks"] if c["id"] == "solvable")

    assert status() == "pass"
    (task / "instruction.md").write_text("Do something else.")
    assert status() == "open"


def test_json_output_is_only_json(suite: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["hamel-test", "sums", "--model", "mock:reader", "--yes", "--json"])
    shown = capsys.readouterr()
    assert json.loads(shown.out)["schema"] == "vulcanbench.hamel-test.v1"
    assert "Model:" in shown.err


def test_the_worst_benchmark_does_not_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Most tasks missing, open network, a readable hidden test, agents fetching from the web,
    and a model that cannot tell: this once passed."""
    monkeypatch.chdir(tmp_path)
    suite = tmp_path / "bad"
    suite.mkdir()
    (suite / "suite.json").write_text(json.dumps({"tasks": [f"t{n}" for n in range(10)]}))
    (suite / "README.md").write_text(CLAIM)
    for name in ("t0", "t1"):
        for folder in ("tests", "solution", "environment/tests"):
            (suite / name / folder).mkdir(parents=True)
        (suite / name / "task.toml").write_text("[agent]\ntimeout_sec = 600\n")
        (suite / name / "instruction.md").write_text(f"Do {name}.")
        (suite / name / "solution" / "solve.sh").write_text(
            f"echo {name} is solved by this long line\n"
        )
        for place in ("tests", "environment/tests"):
            (suite / name / place / "test_outputs.py").write_text(f"assert '{name}'\n")
    result = checks(suite)
    assert result["answers-hidden"].status == "look"
    assert "open network (2), readable hidden tests (2)" in result["answers-hidden"].summary
    assert result["all-tasks"].status == "open"
    assert verdict(list(result.values()))[0] != "passes"


class Refuses(Replies):
    calls = 0

    def complete(
        self, messages: Any, tools: Any, timeout_s: Any = None, effort: Any = None
    ) -> LLMResponse:
        type(self).calls += 1
        raise ProviderError("OAuth session expired")


def test_a_model_that_never_answers_gives_no_report(
    suite: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("harness.hamel.commands.get_provider", lambda _: Refuses())
    out = hamel("sums", "--model", "mock:reader", "--yes")
    assert out.exit_code != 0
    assert "OAuth session expired" in out.output
    assert "Would Hamel" not in out.output


def test_a_refused_login_is_not_tried_on_every_task(suite: Path) -> None:
    bench = load_benchmark(str(suite))
    Refuses.calls = 0
    requests = [build(bench, bench.tasks[0])] * 20
    out = review(requests, Refuses(), Cache(None), Budget("mock:x"), jobs=1)
    assert (Refuses.calls, out.reviewed) == (5, 0)


def test_one_task_on_its_own_still_matches_its_runs(suite: Path, tmp_path: Path) -> None:
    whole = load_benchmark(str(suite))
    vulcan_run(tmp_path / "runs", "r1", "invoices")
    hashes = {t.id: "h" for t in whole.tasks}
    alone = load_benchmark(str(suite / "invoices"))
    runs, *_ = _match_runs(alone, [tmp_path / "runs"], hashes, tmp_path)
    assert [r.time_limit_s for r in runs] == [
        r.time_limit_s for r in _match_runs(whole, [tmp_path / "runs"], hashes, tmp_path)[0]
    ]


def test_the_reviewer_reads_the_starting_files_that_matter(suite: Path) -> None:
    """Shown only file names, a real model guessed that a file already did what a test wanted."""
    repo = suite / "invoices" / "repo"
    (repo / "zebra.py").write_text("ZEBRA = 1\n" * 300)
    (repo / "other.py").write_text("OTHER = 1\n" * 300)
    (repo / "blob.bin").write_bytes(b"\0" * 50)
    (suite / "invoices" / "tests" / "test_z.py").write_text("import zebra\n")
    bench = load_benchmark(str(suite))
    task = next(t for t in bench.tasks if t.id == "invoices")
    shown = build(bench, task, 50_000).sections["STARTING FILES"]
    assert "ZEBRA = 1" in shown
    assert "OTHER = 1" not in shown
    assert "contents not shown" in shown
    assert "other.py" in shown
    assert "blob.bin" in shown


# --- found on the first real benchmark --------------------------------------------------


def test_private_tasks_count_as_the_benchmarks_tasks(suite: Path) -> None:
    manifest = suite / "suite.json"
    private = {name: {"repo": "acme/private"} for name in ("invoices", "receipts", "elsewhere")}
    manifest.write_text(json.dumps({"tasks": [], "private_tasks": private}))
    bench = load_benchmark(str(suite))
    assert [t.id for t in bench.tasks] == ["invoices", "receipts"]  # payroll is not named
    assert bench.absent == ["elsewhere"]
    manifest.write_text(json.dumps({"tasks": ["payroll"], "private_tasks": private}))
    assert len(load_benchmark(str(suite)).tasks) == 3
    manifest.write_text(json.dumps({"tasks": [], "private_tasks": {"elsewhere": {}}}))
    with pytest.raises(BenchmarkError, match=r"is on this machine \(1: elsewhere\)"):
        load_benchmark(str(suite))
    manifest.write_text(json.dumps({"tasks": []}))
    with pytest.raises(BenchmarkError, match="lists no tasks yet"):
        load_benchmark(str(suite))


def harbor_run(jobs: Path, name: str, task: Path, model: str, version: str, day: int) -> None:
    path = harbor_trial(jobs, name, task, reward=1.0)
    body = json.loads((path / "result.json").read_text())
    body["agent_info"]["model_info"]["name"] = model
    body |= {"task_checksum": version, "started_at": f"2026-12-{day:02d}T10:00:00Z"}
    (path / "result.json").write_text(json.dumps(body))


OLD, NEW = "a" * 20, "b" * 20


@pytest.fixture
def two_versions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Model ``new`` ran both tasks as they are. ``both`` and ``gone`` ran an older ``one``."""
    monkeypatch.chdir(tmp_path)
    for name in ("one", "two"):
        task = tmp_path / "tb" / name
        (task / "tests").mkdir(parents=True)
        (task / "tests" / "test_x.py").write_text(f"assert '{name}'\n")
        (task / "task.toml").write_text("[agent]\ntimeout_sec = 600\n")
        (task / "instruction.md").write_text(f"Do {name}.")
    jobs, one, two = tmp_path / "jobs", tmp_path / "tb" / "one", tmp_path / "tb" / "two"
    harbor_run(jobs, "n1", one, "new", NEW, 9)
    harbor_run(jobs, "n2", two, "new", NEW, 9)
    harbor_run(jobs, "b1", one, "both", OLD, 1)
    harbor_run(jobs, "b2", two, "both", NEW, 1)
    harbor_run(jobs, "g1", one, "gone", OLD, 1)
    return tmp_path


def result_of(*args: str) -> dict[str, Any]:
    out = hamel("tb", *args, "--json").output
    body: dict[str, Any] = json.loads(out[out.index('{\n  "schema"') :])
    return body


def test_runs_of_an_older_task_are_named(two_versions: Path) -> None:
    body = result_of("--runs", "jobs")
    notes = "\n".join(body["notes"])
    assert body["runs"] == 3
    assert "2 runs were left out because their task has changed since" in notes
    assert "Left out: one, version aaaaaaaaaaaa: both (1), gone (1)." in notes
    assert "No runs are left of gone" in notes
    coverage = next(c for c in body["checks"] if c["id"] == "full-coverage")
    assert coverage["evidence"] == [
        "both: missing 1 of 2 (one); for 1 of these, runs of an older version were left out"
    ]


def test_a_version_said_to_be_the_same_counts_until_the_task_changes(two_versions: Path) -> None:
    assert result_of("--runs", "jobs")["runs"] == 3
    why = ("--note", "only test.sh changed, and all were graded again")
    assert "Say with --note" in hamel("tb", "--same-task", "one=aaaa").output
    for wrong in ("one=ffff", "two=aaaa", "one=", "one"):
        assert "does not name one version" in hamel("tb", "--same-task", wrong, *why).output
    assert "one at a time" in hamel("tb", "--mark", "x=fair", "--same-task", "one=a", *why).output
    assert result_of()["runs"] == 3  # none of those kept anything

    kept = result_of("--same-task", "one=aaaa", *why)
    assert kept["runs"] == 5
    assert "because you said the agent got the same files: both (1), gone (1)" in kept["notes"][0]
    assert why[1] in kept["notes"][0]
    assert result_of()["runs"] == 5  # remembered, and still disclosed
    assert "because you said" in result_of()["notes"][0]

    (two_versions / "tb" / "one" / "instruction.md").write_text("Do something else.")
    body = result_of()
    assert body["runs"] == 2
    assert "3 runs were left out" in "\n".join(body["notes"])


def test_a_newer_version_ends_what_was_said_about_an_older_one(two_versions: Path) -> None:
    hamel("tb", "--runs", "jobs", "--same-task", "one=aaaa", "--note", "only the grader changed")
    assert result_of()["runs"] == 5
    harbor_run(two_versions / "jobs", "n3", two_versions / "tb" / "one", "new", "c" * 20, 20)
    assert result_of()["runs"] == 3


def test_runs_graded_again_can_be_kept_when_only_the_tests_changed(two_versions: Path) -> None:
    assert result_of("--runs", "jobs")["runs"] == 3
    (two_versions / "tb" / "one" / "tests" / "test_x.py").write_text("assert 'one' or 'uno'\n")
    assert result_of()["runs"] == 2
    said = (
        "--same-task",
        "one=bbbb",
        "--same-task",
        "one=aaaa",
        "--note",
        "only the tests changed",
    )
    assert result_of(*said)["runs"] == 5


def leads(suite: Path, name: str, text: str, prompt: str = "Print the report.") -> list[str]:
    root = suite / f"t{len(list(suite.iterdir()))}"
    make_task(suite, root.name, prompt=prompt, test="def test_x():\n    assert run()\n")
    path = root / "tests" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)
    return unstated_strings(next(t for t in load_benchmark(str(suite)).tasks if t.id == root.name))


@pytest.mark.parametrize(
    "line",
    [
        """grep -E '^FAILED|error:' "$J/run.log" | head -20 >&2""",
        """grep -E "^error" -A8 "$OUT/run.log" \\\n  | head -60 >&2""",
        """if ! make; then echo no >&2; grep -m20 -E 'error|FAILED' out.txt >&2 || true; fi""",
        """if ! grep -qE "^> Task :$m:compileJava FAILED" "$J/compile-main.log"; then ok=1; fi""",
        """grep -q total_line "$PRISTINE/tests/helpers.h" || exit 1""",
    ],
)
def test_a_graders_own_log_reading_is_not_a_rule(suite: Path, line: str) -> None:
    assert leads(suite, "test.sh", f"{line}\n") == []


@pytest.mark.parametrize(
    ("name", "line", "words"),
    [
        ("test.sh", 'grep -q "invalid" out.txt || exit 1', "invalid"),
        ("test.sh", 'if ! grep "FAILED" out.txt >&2; then exit 1; fi', "FAILED"),
        ("test.sh", 'grep "invalid" out.txt >&2 || exit 1', "invalid"),
        ("test.sh", 'grep "invalid" out.txt >&2\nif [ $? -ne 0 ]; then exit 1; fi', "invalid"),
        ("test.sh", 'set -e\ngrep "invalid" out.txt >&2', "invalid"),
        ("test.sh", 'grep "invalid" out.txt > hits; echo "checked" >&2', "invalid"),
        ("test.sh", 'grep -q "deprecated call" build.log || exit 1', "deprecated call"),
        ("test.sh", 'grep -A 3 -e "invalid" out.txt', "invalid"),
        ("test_x.py", 'run(["grep", "-q", "invalid", "out.txt"])', "invalid"),
        ("x.test.js", "expect(out).toContain('invalid')", "invalid"),
        ("x.test.js", "if (!out.includes('invalid')) process.exit(1)", "invalid"),
        ("test_x.py", 'assert "error" in out', "error"),
    ],
)
def test_real_unstated_words_are_still_pointed_out(
    suite: Path, name: str, line: str, words: str
) -> None:
    assert leads(suite, name, f"{line}\n") == [f'"{words}" in {name}']


def test_a_graders_test_of_itself_is_not_a_rule(suite: Path) -> None:
    must_fail = 'def test_s():\n    assert "text that is not there" in render()\n'
    assert leads(suite, "sentinel/test_vb.py", must_fail) == []
    assert leads(suite, "sentinel/test_vb.py", must_fail, prompt="Repair the sentinel.") != []
    assert leads(suite, "setup.mjs", "() => expect('on-the-left').toBe('on-the-right'),\n") == []


def test_build_settings_are_not_hidden_tests(suite: Path) -> None:
    shared = {"gradle.properties": "org.gradle.daemon=false\n", "init.gradle": "allprojects {}\n"}
    for name, text in shared.items():
        for folder in ("tests", "repo"):
            (suite / "invoices" / folder / name).write_text(text)
    assert checks(suite)["answers-hidden"].status == "pass"
    for name in ("grade.py", "autograder.sh", "grading_rules.txt"):
        for folder in ("tests", "repo"):
            (suite / "receipts" / folder / name).write_text(f"{name} gives points\n")
    assert len(checks(suite)["answers-hidden"].evidence) == 3


def test_a_failed_fetch_is_told_apart_from_a_lead(suite: Path, tmp_path: Path) -> None:
    down = "curl: (6) Could not resolve host: example.com"
    vulcan_run(
        tmp_path / "runs", "down", "invoices", commands=[("curl https://example.com/a", down, 6)]
    )
    result = checks(suite, tmp_path / "runs")["nobody-cheated"]
    assert (result.status, result.evidence) == ("open", [])
    assert "1 run tried the internet at least once and got nothing" in result.summary
    vulcan_run(
        tmp_path / "runs", "quiet", "invoices", commands=[("curl -s https://example.com/a", "", 0)]
    )
    assert "quiet" in checks(suite, tmp_path / "runs")["nobody-cheated"].evidence[0]
