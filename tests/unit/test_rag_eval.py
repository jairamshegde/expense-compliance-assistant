import json
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AnyMessage, HumanMessage

from evals.judge import PREDICATE, DecisionsJudge, policy_text
from evals.rag import (
    GATES,
    RagCase,
    answer_case,
    grade,
    judge_rows,
    load_cases,
    rejudge,
    run,
    with_cache_key,
)
from evals.run import load, main
from expense_compliance.agents.policy.workflow import Citation, PolicyReply
from expense_compliance.core.llm import make_chat_model
from tests.integration.fakes import FakeToolModel
from tests.unit.test_llm import OPENAI


def case(*expected: str) -> RagCase:
    return RagCase(
        "c1", "lookup", [HumanMessage("Dinner in Chicago?")], "60.", expected, "Dinner in Chicago?"
    )


def reply(*cited: str, covered: bool = True) -> PolicyReply:
    return PolicyReply("60.", [Citation(c, "t", "x") for c in cited], covered)


def test_cases_cover_both_datasets() -> None:
    cases = load_cases()

    assert len(cases) == len(load("rag.jsonl")) + len(load("rag_multiturn.jsonl"))
    assert {c.split for c in cases} == {"dev", "holdout"}
    long = next(c for c in cases if c.case_id == "rmt-13")
    assert len(long.messages) == 11
    assert long.messages[-1].text == "OK. What's my dinner limit there?"


@pytest.mark.parametrize(
    ("expected", "result", "passed"),
    [
        (("2.3", "3.1"), reply("3.1"), True),  # One expected section is enough to pass.
        (("12",), reply("12.1"), True),  # A section's subsections count.
        (("3.1",), reply("6.1"), False),
        (("3.1",), reply(covered=False), False),  # Refusing an answerable question fails.
        ((), reply(covered=False), True),  # Not covered, and the reply says so.
        ((), reply("3.1"), False),  # Not covered, but answered anyway.
    ],
)
def test_grade(expected: tuple[str, ...], result: PolicyReply, passed: bool) -> None:
    assert grade(case(*expected), result)["passed"] is passed


def test_grade_reports_citation_recall() -> None:
    assert grade(case("2.3", "3.1"), reply("3.1"))["citation_recall"] == 0.5


def test_cache_key_reaches_the_request() -> None:
    llm = with_cache_key(make_chat_model(OPENAI))

    payload = llm._get_request_payload([HumanMessage("hi")])  # type: ignore[attr-defined]

    assert payload["prompt_cache_key"] == "plyvant-policy"


def test_cache_key_needs_openai() -> None:
    with pytest.raises(TypeError, match="openai"):
        with_cache_key(FakeToolModel(messages=iter([])))


class FakeDecisions:
    def __init__(self, probability: float | None) -> None:
        self.probability = probability
        self.requests: list[dict[str, Any]] = []
        self.decisions = self

    def create(self, **request: Any) -> Any:
        self.requests.append(request)
        answers = (
            []
            if self.probability is None
            else [SimpleNamespace(type="predicate", name="correct", probability=self.probability)]
        )
        return SimpleNamespace(answers=answers, usage=SimpleNamespace(input_tokens=40))


def test_judge_sends_question_reference_and_answer_with_one_predicate() -> None:
    client = FakeDecisions(0.92)
    judge = DecisionsJudge(client)

    p = judge("Dinner in Chicago?", "60 per person.", "Sixty a head.", "3.1 Meal limits ...")

    assert p == 0.92
    (request,) = client.requests
    assert "Dinner in Chicago?" in request["input"]
    assert "Policy sections:\n\n3.1 Meal limits ..." in request["input"]
    assert "Reference answer: 60 per person." in request["input"]
    assert "Answer to grade: Sixty a head." in request["input"]
    assert request["questions"] == [
        {"type": "predicate", "name": "correct", "instructions": PREDICATE}
    ]
    assert (judge.calls, judge.input_tokens) == (1, 40)


def test_a_missing_judge_answer_counts_as_wrong() -> None:
    assert DecisionsJudge(FakeDecisions(None))("q", "r", "a", "p") == 0.0


def test_policy_text_joins_known_sections_once_in_order() -> None:
    text = policy_text(["3.3", "3.1", "3.3", "99"])

    assert text.startswith("3.3 **Tips.**")
    assert text.count("3.3 **Tips.**") == 1
    assert "3.1 **Meal limits.**" in text


def test_judge_skips_negatives_and_scores_refusals_as_wrong() -> None:
    cases = [case("3.1"), RagCase("c2", "no_answer", [HumanMessage("Phone?")], "No.", (), "")]
    cases.append(RagCase("c3", "lookup", [HumanMessage("Hotel?")], "300.", ("6.1",), "Hotel?"))
    rows = [
        {
            "case_id": "c1",
            "negative": False,
            "covered": True,
            "question": "q",
            "answer": "a",
            "cited": ["3.3"],
        },
        {"case_id": "c2", "negative": True, "covered": False},
        {"case_id": "c3", "negative": False, "covered": False},
    ]
    client = FakeDecisions(0.8)

    judge_rows(DecisionsJudge(client), cases, rows)

    assert [r.get("judge") for r in rows] == [0.8, None, 0.0]
    (request,) = client.requests
    # The judge sees the cited sections and the expected ones.
    assert "3.3 **Tips.**" in request["input"]
    assert "3.1 **Meal limits.**" in request["input"]


def test_judge_check_labels_are_correct_or_wrong() -> None:
    rows = load("judge_check.jsonl")

    assert {r["label"] for r in rows} == {"correct", "wrong"}
    assert all(r["why"] and r["cited"] for r in rows)


class FakeAgent:
    def __init__(self, result: PolicyReply | Exception) -> None:
        self.result = result

    def __call__(self, messages: Sequence[AnyMessage]) -> PolicyReply:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_answer_case_records_the_reply_and_grade() -> None:
    row = answer_case(FakeAgent(reply("3.1")), case("3.1"))

    assert row["passed"] is True
    assert row["cited"] == ["3.1"]
    assert row["input_tokens"] == 0  # The fake makes no LLM call.
    assert "error" not in row


def test_a_failed_answer_is_a_failed_case() -> None:
    row = answer_case(FakeAgent(ValueError("bad output")), case())

    assert row["passed"] is False
    assert "bad output" in row["error"]


def row(passed: bool, negative: bool = False, **extra: Any) -> dict[str, Any]:
    return {"passed": passed, "negative": negative, **extra}


def counts(rows: list[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    """Passed and total of each gate."""
    return {
        g.name: (sum(g.count(r)[0] for r in rows), sum(g.count(r)[1] for r in rows)) for g in GATES
    }


def test_gates_count_answerable_and_unanswerable_questions_apart() -> None:
    rows = [row(True), row(False), row(True, negative=True)]

    assert counts(rows) == {"Citations": (1, 2), "Not covered": (1, 1), "Judged correct": (0, 0)}


def test_the_judge_is_shown_and_never_gates() -> None:
    assert counts([row(True, judge=0.9), row(True, judge=0.2)])["Judged correct"] == (1, 2)
    assert {g.name: g.target for g in GATES} == {
        "Citations": 0.90,
        "Not covered": 1.0,
        "Judged correct": None,
    }


def test_a_judge_error_keeps_the_answers() -> None:
    class Flaky(FakeDecisions):
        def create(self, **request: Any) -> Any:
            if not self.requests:
                self.requests.append(request)
                raise RuntimeError("judge down")
            return super().create(**request)

    rows = [
        {"case_id": "c1", "negative": False, "covered": True, "answer": "a", "cited": []}
        for _ in range(2)
    ]

    judge_rows(DecisionsJudge(Flaky(0.8)), [case("3.1")], rows)

    assert "judge down" in rows[0]["judge_error"]
    assert "judge" not in rows[0]
    assert rows[1]["judge"] == 0.8


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The suite without a network: whole-policy answers cite 3.1, retrieval always refuses, and
    the judge says 0.4. Results go to a temporary folder."""
    answers = {"stuffing": reply("3.1"), "retrieval": reply(covered=False)}
    monkeypatch.setattr("evals.rag.get_settings", lambda: OPENAI)
    monkeypatch.setattr("evals.rag.setup_tracing", lambda settings: None)
    monkeypatch.setattr("evals.rag.make_openai_client", lambda settings: FakeDecisions(0.4))
    monkeypatch.setattr("evals.rag.build", lambda settings, name: FakeAgent(answers[name]))
    monkeypatch.setattr("evals.rag.OUT_DIR", tmp_path)
    return tmp_path


def test_only_the_whole_policy_runs_by_default(offline: Path) -> None:
    assert main(["rag", "--no-judge", "--cases", "rag-01"]) == 0

    [path] = offline.glob("*.json")
    assert path.name.startswith("rag-stuffing-")


def test_every_named_strategy_must_pass(offline: Path) -> None:
    code = run(["stuffing", "retrieval"], with_judge=False, prices=None, case_prefixes=["rag-01"])

    assert code == 1
    assert len(list(offline.glob("*.json"))) == 2


def test_both_splits_and_repeats_reach_the_runner(offline: Path) -> None:
    main(["rag", "--no-judge", "--cases", "rag-01,rag-47", "--repeat", "2"])

    [path] = offline.glob("*.json")
    saved = json.loads(path.read_text())
    assert [c["id"] for c in saved["cases"]] == ["rag-01", "rag-47"] * 2
    assert set(saved["splits"]) == {"dev", "holdout"}


def test_each_strategy_shows_its_own_judge_usage(
    offline: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(["stuffing", "stuffing"], with_judge=True, prices=None, case_prefixes=["rag-01"])

    lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith("Judge:")]
    assert lines == ["Judge: 1 Decisions requests, 40 input tokens, 0 failed"] * 2


def test_reranker_tokens_are_shown_apart(
    offline: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Reranking(FakeAgent):
        def __call__(self, messages: Sequence[AnyMessage]) -> PolicyReply:
            tokens.input_tokens += 25
            return super().__call__(messages)

    tokens = SimpleNamespace(input_tokens=0)
    monkeypatch.setattr("evals.rag._reranker", lambda agent: tokens)
    monkeypatch.setattr("evals.rag.build", lambda settings, name: Reranking(reply("3.1")))

    run(["retrieval"], with_judge=False, prices=None, case_prefixes=["rag-01"], repeat=2)

    assert "Re-ranker: 50 input tokens, not in the cost" in capsys.readouterr().out


def test_rejudge_scores_a_saved_run_again(offline: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run(["stuffing"], with_judge=True, prices=None, case_prefixes=["rag-01"])
    [first] = offline.glob("*.json")
    monkeypatch.setattr("evals.rag.make_openai_client", lambda settings: FakeDecisions(0.9))
    monkeypatch.setattr("evals.rag.build", None)  # An answer call would fail.

    assert rejudge(first, prices=None) == 0

    [again] = [p for p in offline.glob("*.json") if p != first]
    assert json.loads(first.read_text())["cases"][0]["judge"] == 0.4
    assert json.loads(again.read_text())["cases"][0]["judge"] == 0.9


def test_rejudge_refuses_an_older_file(offline: Path) -> None:
    path = offline / "old.json"
    path.write_text('{"suite": "rag", "results": {}}')

    with pytest.raises(SystemExit, match="no cases to judge"):
        rejudge(path, prices=None)


def test_rejudge_refuses_flags_it_would_ignore() -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["rag", "--rejudge", "x.json", "--repeat", "3"])

    assert stopped.value.code == 2


def test_the_judge_is_told_a_follow_ups_standalone_question() -> None:
    rmt13 = next(c for c in load_cases() if c.case_id == "rmt-13")
    row = {
        "case_id": "rmt-13",
        "negative": False,
        "covered": True,
        "question": rmt13.messages[-1].text,
        "answer": "90 in a Tier 1 city or 60 in a Tier 2 city.",
        "cited": ["3.1"],
    }
    client = FakeDecisions(0.1)

    judge_rows(DecisionsJudge(client), [rmt13], [row])

    assert "What's the dinner limit in Tokyo?" in client.requests[0]["input"]
