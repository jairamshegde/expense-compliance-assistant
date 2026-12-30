from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AnyMessage, HumanMessage

from evals.judge import PREDICATE, DecisionsJudge, policy_text
from evals.rag import (
    RagCase,
    answer_case,
    grade,
    judge_rows,
    load_cases,
    select,
    summarize,
    with_cache_key,
)
from evals.run import load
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

    assert len(cases) == len(load("rag.jsonl", "dev")) + len(load("rag_multiturn.jsonl", "dev"))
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
    base = {
        "passed": passed,
        "negative": negative,
        "covered": passed != negative,
        "latency_ms": 100,
        "input_tokens": 1000,
        "cached_tokens": 500,
        "output_tokens": 100,
        "rerank_input_tokens": 0,
    }
    return base | extra


def test_summarize_gates_and_cost() -> None:
    rows = [row(True, judge=0.9), row(True, judge=0.2), row(True, negative=True)]

    s = summarize(rows, prices=(1.0, 0.1, 10.0))

    assert s["citations"] == 1.0
    assert s["not_covered"] == 1.0
    assert s["judged_correct"] == 0.5
    assert s["cached_share"] == 0.5
    # Per turn: 500 * 1.0 + 500 * 0.1 + 100 * 10.0 = 1,550 per million tokens.
    assert s["cost_per_1k"] == pytest.approx(1.55)
    assert s["meets_gates"] is True


def test_one_missed_negative_fails_the_gate() -> None:
    rows = [row(True), row(False, negative=True)]

    assert summarize(rows, prices=None)["meets_gates"] is False


def test_select_cases_by_id_prefix() -> None:
    cases = load_cases()

    picked = select(cases, ["rmt-", "rag-08"])

    assert {c.case_id for c in picked} == {f"rmt-{i:02d}" for i in range(1, 17)} | {"rag-08"}
    assert select(cases, None) == cases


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
