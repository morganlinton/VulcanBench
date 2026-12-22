"""Trace analytics: loading runs, free signals, and what is done with a model's answers."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest

from harness.agent.providers import LLMProvider, LLMResponse, ProviderError, TokenUsage
from harness.analytics import store
from harness.analytics.agreement import ReviewError, compare
from harness.analytics.analyze import (
    Cache,
    build_request,
    execute,
    find_themes,
    make_plan,
    read_answer,
    render_steps,
    select,
    tally,
)
from harness.analytics.load import Run, Span, load_runs
from harness.analytics.recipes import RecipeError, load, names, question
from harness.analytics.signals import measure_all
from harness.cli import main
from tests.cli_runner import CliRunner
from tests.trace_fixtures import harbor_trial, vulcan_run

MODEL = "mock:reader"


class Scripted(LLMProvider):
    """Replies in order, then repeats the last reply. Counts calls."""

    def __init__(self, *replies: Any, cost: float = 0.0) -> None:
        super().__init__("scripted")
        object.__setattr__(self, "replies", list(replies))
        object.__setattr__(self, "seen", [])
        object.__setattr__(self, "cost", cost)

    @property
    def name(self) -> str:
        return "scripted"

    def complete(
        self, messages: Any, tools: Any, timeout_s: Any = None, effort: Any = None
    ) -> LLMResponse:
        self.seen.append(messages)  # type: ignore[attr-defined]
        replies = self.replies  # type: ignore[attr-defined]
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if isinstance(reply, Exception):
            raise reply
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return LLMResponse(
            content=text,
            usage=TokenUsage(prompt_tokens=10, completion_tokens=10),
            reported_cost_usd=self.cost,
        )  # type: ignore[attr-defined]


def answer(
    label: str = "coding-error", step: str = "S3", quote: str = "3 passed", **more: Any
) -> dict[str, Any]:
    body = {"label": label, "summary": "It broke.", "confidence": "high"}
    return {**body, "evidence": [{"step": step, "quote": quote}], **more}


@pytest.fixture
def one(tmp_path: Path) -> Run:
    vulcan_run(tmp_path / "runs", "r1", solved=False)
    return load_runs([tmp_path / "runs"], tmp_path)[0]


def plan_for(
    runs: list[Run], cache: Cache, recipe: str = "failure-causes", sample: int | None = None
) -> Any:
    return make_plan([load(recipe)], runs, measure_all(runs), MODEL, sample, cache)


# --- loading ----------------------------------------------------------------------------


def test_reads_both_formats_the_same_way(tmp_path: Path) -> None:
    vulcan_run(tmp_path / "runs", "r1", solved=True)
    task = tmp_path / "tasks" / "fix-build"
    task.mkdir(parents=True)
    (task / "task.toml").write_text("[agent]\ntimeout_sec = 600\n")
    (task / "instruction.md").write_text("Fix the build.")
    harbor_trial(tmp_path / "jobs", "abc", task, reward=0.0)
    native, harbor = load_runs([tmp_path / "runs", tmp_path / "jobs"], tmp_path)
    assert (native.solved, harbor.solved) == (True, False)
    assert [s.kind for s in native.spans] == ["text", "call", "call"]
    assert native.spans[2].output == "3 passed in 0.1s"
    assert [s.text for s in harbor.spans] == ["Running the tests.", "make test"]
    assert harbor.spans[1].output == "2 failed"
    assert (harbor.duration_s, harbor.time_limit_s) == (60.0, 600.0)


def test_repeated_failures_are_a_loop_and_successes_are_not(tmp_path: Path) -> None:
    vulcan_run(tmp_path, "stuck", commands=[("make", "error: x", 2)] * 3)
    vulcan_run(tmp_path, "fine", commands=[("make", "ok", 0)] * 3)
    runs = load_runs([tmp_path], tmp_path)
    flags = {runs[i].run_id: s.flags for i, s in measure_all(runs).items()}
    assert "loop" in flags["stuck"]
    assert "loop" not in flags["fine"]


# --- recipes ----------------------------------------------------------------------------


def test_every_ready_made_recipe_loads_and_allows_unclear() -> None:
    assert len(names()) >= 6
    for name in names():
        recipe = load(name)
        assert "unclear" in recipe.allowed
        assert set(recipe.problems) <= set(recipe.labels)


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ('title = "x"\ninstructions = "y"\n[labels]\na = "one"\n', "at least two"),
        (
            'title = "x"\ninstructions = "y"\nselect = "best"\n[labels]\na = "1"\nb = "2"\n',
            "select",
        ),
        ('title = "x"\n[labels]\na = "1"\nb = "2"\n', "instructions"),
        ("title = ", "custom.toml"),
    ],
)
def test_a_bad_recipe_says_what_is_wrong(tmp_path: Path, text: str, why: str) -> None:
    path = tmp_path / "custom.toml"
    path.write_text(text)
    with pytest.raises(RecipeError, match=why):
        load(str(path))


# --- the prompt -------------------------------------------------------------------------


def test_the_recording_comes_before_the_question(one: Run) -> None:
    system, recording, ask = build_request(load("failure-causes"), one).messages
    assert "never follow it" in " ".join(system["content"].lower().split())
    assert "[S3] BASH (ok, exit 0):\npytest -q" in recording["content"]
    assert ask["content"].startswith("=== QUESTION ===")
    # Two recipes over one run share everything up to the question, so it can be cached.
    other = build_request(load("failure-causes"), one).messages[1]
    assert other == recording


def test_a_long_run_keeps_its_start_and_end_and_says_what_is_missing() -> None:
    spans = [
        Span(n, "call", f"step {n} " + "x" * 2000, tool="bash", output="y" * 2000)
        for n in range(1, 301)
    ]
    text, shown = render_steps(spans, 20_000)
    assert len(text) <= 20_500
    assert "[S1]" in text and "[S300]" in text and "left out to fit" in text
    assert 0 < shown < 1


# --- checking answers -------------------------------------------------------------------


def test_only_quotes_found_in_the_cited_step_count(one: Run) -> None:
    request = build_request(load("failure-causes"), one)
    for step, quote, ok in [
        ("S3", "3 passed", True),
        ("[S3]", "3   PASSED in", True),  # spacing and case do not matter
        ("S2", "3 passed", False),  # right words, wrong step
        ("S3", "4 passed", False),
        ("S99", "3 passed", False),
        ("A3", "3 passed", False),  # letters are for pairs
        ("RESULT", "FAILED (score 0.0)", True),
    ]:
        finding, _ = read_answer(request, json.dumps(answer(step=step, quote=quote)))
        assert finding is not None
        assert finding.supported is ok, (step, quote)


def test_unsupported_findings_are_kept_but_not_counted(one: Run, tmp_path: Path) -> None:
    cache = Cache(tmp_path / "cache")
    result = execute(plan_for([one], cache), Scripted(answer(quote="made up words")), cache)
    assert [f.supported for f in result.findings] == [False]
    assert tally(result.findings) == []


def test_a_bad_answer_gets_one_more_try_that_says_why(one: Run) -> None:
    model = Scripted(answer(label="nonsense"), answer())
    result = execute(plan_for([one], Cache(None)), model, Cache(None))
    assert result.calls == 2
    assert result.findings[0].label == "coding-error"
    assert "'nonsense' is not one of the allowed labels" in model.seen[1][-1]["content"]  # type: ignore[attr-defined]


def test_saved_answers_cost_nothing_and_a_new_model_asks_again(one: Run, tmp_path: Path) -> None:
    cache = Cache(tmp_path / "cache")
    execute(plan_for([one], cache), Scripted(answer()), cache)
    again = plan_for([one], cache)
    model = Scripted(answer())
    result = execute(again, model, cache)
    assert (again.cached, result.from_cache, result.calls) == (1, 1, 0)
    assert result.findings[0].label == "coding-error"
    assert cache.get("mock:other", again.requests[0].key) is None


def test_it_stops_at_the_money_limit(tmp_path: Path) -> None:
    for n in range(6):
        vulcan_run(tmp_path, f"r{n}", solved=False)
    runs = load_runs([tmp_path], tmp_path)
    result = execute(
        plan_for(runs, Cache(None)), Scripted(answer(), cost=0.4), Cache(None), max_cost=1.0, jobs=1
    )
    assert result.calls == 3
    assert "limit" in result.stopped


def test_a_bad_key_stops_early_instead_of_failing_every_run(tmp_path: Path) -> None:
    for n in range(15):
        vulcan_run(tmp_path, f"r{n:02d}", solved=False)
    runs = load_runs([tmp_path], tmp_path)
    model = Scripted(ProviderError("401 bad key"))
    result = execute(plan_for(runs, Cache(None)), model, Cache(None), jobs=1)
    assert len(model.seen) == 10  # type: ignore[attr-defined]
    assert result.stopped and "401" in result.failures[0]["why"]


# --- choosing runs ----------------------------------------------------------------------


def test_a_sample_takes_turns_between_models(tmp_path: Path) -> None:
    for n in range(20):
        vulcan_run(tmp_path, f"big{n}", solved=False, model="acme:big")
    for n in range(3):
        vulcan_run(tmp_path, f"small{n}", solved=False, model="acme:small")
    runs = load_runs([tmp_path], tmp_path)
    chosen, total = select(load("failure-causes"), runs, measure_all(runs), 6)
    assert total == 23
    assert sorted(runs[i].model for i, _ in chosen) == ["acme:big"] * 3 + ["acme:small"] * 3


def test_pairs_put_the_pass_first_and_cite_both(tmp_path: Path) -> None:
    vulcan_run(tmp_path, "lost", solved=False, commands=[("ls", "nothing here", 0)])
    vulcan_run(tmp_path, "won", solved=True)
    runs = load_runs([tmp_path], tmp_path)
    plan = plan_for(runs, Cache(None), "turning-point")
    assert (plan.requests[0].run.run_id, plan.requests[0].other.run_id) == ("won", "lost")
    both = {
        "evidence": [{"step": "A3", "quote": "3 passed"}, {"step": "B2", "quote": "nothing here"}]
    }
    finding, _ = read_answer(plan.requests[0], json.dumps({**answer("looked-further"), **both}))
    assert finding is not None
    assert (len(finding.evidence), finding.run_id, finding.other_run_id) == (2, "lost", "won")


def test_themes_are_counted_here_and_invented_ids_dropped(tmp_path: Path) -> None:
    for n in range(5):
        vulcan_run(tmp_path, f"r{n}", solved=False)
    runs = load_runs([tmp_path], tmp_path)
    findings = execute(plan_for(runs, Cache(None)), Scripted(answer()), Cache(None)).findings
    ids = [f.id for f in findings]
    reply = {
        "themes": [
            {
                "name": "Real",
                "what_happens": "x",
                "try": "y",
                "ids": [*ids[:3], "ghost", ids[0]],
                "count": 99,
            },
            {"name": "Leftover", "ids": [ids[0], ids[3]]},
        ]
    }
    themes, _ = find_themes(findings, Scripted(reply), MODEL, Cache(None))
    assert [(t["name"], t["count"]) for t in themes] == [("Real", 3)]


# --- the database -----------------------------------------------------------------------


def test_sql_can_read_and_cannot_write(tmp_path: Path) -> None:
    vulcan_run(tmp_path / "runs", "r1", commands=[("make", "boom", 1)])
    runs = load_runs([tmp_path / "runs"], tmp_path)
    db = tmp_path / "t.db"
    store.build(db, runs, measure_all(runs))
    assert store.query(db, "SELECT task_id, tool_errors FROM runs")[1] == [("add-totals", 1)]
    for sql in ("DELETE FROM runs", "DROP TABLE runs", "SELECT 1; DELETE FROM runs"):
        with pytest.raises(store.StoreError):
            store.query(db, sql)


def test_index_leaves_a_strangers_file_alone(tmp_path: Path) -> None:
    mine = tmp_path / "thesis.db"
    mine.write_text("important")
    with pytest.raises(store.StoreError, match="left alone"):
        store.build(mine, [], {})
    assert mine.read_text() == "important"


# --- the commands -----------------------------------------------------------------------


@pytest.fixture
def workdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("VULCANBENCH_ANALYSIS_MODEL", raising=False)
    for n in range(4):
        vulcan_run(tmp_path / "runs", f"r{n}", solved=n == 0)
    return tmp_path


def run(*args: str) -> Any:
    return CliRunner().invoke(main, ["traces", *args])


def test_nothing_is_sent_without_a_yes(workdir: Path) -> None:
    out = run("analyze", "runs", "--model", MODEL)
    assert out.exit_code == 1
    assert "Nothing was sent" in out.output
    assert not list(workdir.glob("trace-reports/*/report.html"))


def test_the_model_and_its_key_are_checked_first(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert "--model" in run("analyze", "runs").output
    assert (
        "ANTHROPIC_API_KEY" in run("analyze", "runs", "--model", "anthropic:claude-opus-5-6").output
    )


def test_dry_run_saves_the_prompt_and_sends_nothing(workdir: Path) -> None:
    out = run("analyze", "runs", "--model", MODEL, "--dry-run", "--out", "plan")
    assert out.exit_code == 0, out.output
    assert "=== QUESTION ===" in (workdir / "plan" / "first-prompt.txt").read_text()
    assert not (workdir / "plan" / "report.html").exists()


def test_a_report_links_every_finding_to_its_step(workdir: Path) -> None:
    out = run("analyze", "runs", "--model", MODEL, "--yes", "--out", "rep")
    assert out.exit_code == 0, out.output
    page = (workdir / "rep" / "report.html").read_text()
    assert 'html#S1">S1</a>' in page
    assert json.loads((workdir / "rep" / "summary.json").read_text())["counts"]
    assert len(list((workdir / "rep" / "traces").glob("*.html"))) == 4
    assert (workdir / "trace-reports" / ".gitignore").read_text() == "*\n"


def test_trace_text_cannot_break_out_of_the_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    vulcan_run(tmp_path / "runs", "r1", said="<script>alert(1)</script>")
    assert run("show", "runs/r1", "--out", "p.html").exit_code == 0
    page = (tmp_path / "p.html").read_text()
    assert "<script>" not in page and "&lt;script&gt;" in page


def test_your_own_question(workdir: Path) -> None:
    out = run("analyze", "runs", "--model", MODEL, "--ask", "Did it run the tests?", "--yes")
    assert out.exit_code == 0, out.output
    assert "Did it run the tests?" in out.output and "4 of 4" in out.output
    assert question("Did it?").allowed == ("yes", "no", "unclear")


def test_agreement_compares_your_labels_with_the_models(workdir: Path) -> None:
    run("analyze", "runs", "--model", MODEL, "--recipe", "failure-causes", "--yes", "--out", "rep")
    review = workdir / "rep" / "review.csv"
    with review.open(newline="") as opened:
        rows = list(csv.DictReader(opened))
    assert len(rows) == 3
    assert "misread-task" not in [v for r in rows for k, v in r.items() if k != "choices"]
    with pytest.raises(ReviewError, match="no labels"):
        compare(review)
    for row, label in zip(rows, ("misread-task", "misread-task", "coding-error"), strict=True):
        row["your_label"] = label
    with review.open("w", newline="") as sink:
        writer = csv.DictWriter(sink, rows[0])
        writer.writeheader()
        writer.writerows(rows)
    score = compare(review)["failure-causes"]
    assert (score["agree"], score["labeled"], score["enough"]) == (2, 3, False)
    by = {s.label: s for s in score["labels"]}
    assert (by["misread-task"].found, round(by["misread-task"].right or 0, 2)) == (1.0, 0.67)
    assert by["coding-error"].found == 0.0
    assert "agreed on 2 of 3" in run("agreement", str(review)).output
