from typing import Any

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from expense_compliance.agents.policy.workflow import (
    NOT_COVERED,
    PolicyAgent,
    PolicyContext,
    Retrieval,
    invalid_citations,
    stuffing,
)
from expense_compliance.retrieval.chunking import POLICY_FILE, load_policy, section_chunks
from expense_compliance.retrieval.search import Hit, Index

POLICY = load_policy()


class FakeAnswerModel:
    """Returns a fixed structured answer and records each prompt."""

    def __init__(self, answer: str, citations: list[str], covered: bool = True) -> None:
        self.result = {"answer": answer, "citations": citations, "covered": covered}
        self.prompts: list[Any] = []

    def __call__(self, prompt: Any) -> dict[str, Any]:
        self.prompts.append(prompt)
        return self.result


def fixed_context(*section_ids: str, relevance: float | None = None) -> Any:
    text = "\n\n".join(POLICY.sections[i].text for i in section_ids)
    return lambda messages: PolicyContext(text, section_ids, relevance)


def agent(model: FakeAnswerModel, context: Any, min_relevance: float | None = None) -> PolicyAgent:
    return PolicyAgent(RunnableLambda(model), POLICY, context, min_relevance)


def ask(question: str) -> list[AnyMessage]:
    return [HumanMessage(question)]


@pytest.mark.parametrize(
    ("cited", "context", "bad"),
    [
        (["3.1"], ("3.1",), []),
        (["12.1"], ("12",), []),  # A section covers its subsections.
        (["3"], ("3.1",), ["3"]),  # Not the other way round: 3 includes text outside the context.
        (["3.10"], ("3.1",), ["3.10"]),
        (["6.1"], ("3.1",), ["6.1"]),
        (["§3.1", " 3.1 "], ("3.1",), []),
    ],
)
def test_invalid_citations(cited: list[str], context: tuple[str, ...], bad: list[str]) -> None:
    assert invalid_citations(cited, context) == bad


def test_citation_text_comes_from_the_policy() -> None:
    model = FakeAnswerModel("Dinner in Chicago is limited to 60.", ["3.1", "2.3", "3.1"])

    reply = agent(model, stuffing(POLICY_FILE.read_text(), POLICY))(ask("Dinner in Chicago?"))

    assert reply.covered
    assert reply.text == "Dinner in Chicago is limited to 60."
    assert [c.section_id for c in reply.citations] == ["3.1", "2.3"]
    assert reply.citations[0].title == "Meal limits"
    assert reply.citations[0].text == POLICY.sections["3.1"].text


def test_stuffing_puts_the_whole_policy_first_in_the_system_prompt() -> None:
    model = FakeAnswerModel("60.", ["3.1"])
    text = POLICY_FILE.read_text()

    agent(model, stuffing(text, POLICY))(ask("Dinner in Chicago?"))

    system, user = model.prompts[0]
    assert system.content.startswith(text)
    assert "Dinner in Chicago?" in user.content


def test_the_answer_model_sees_the_conversation() -> None:
    model = FakeAnswerModel("180.", ["6.1"])
    messages = [
        HumanMessage("What's the hotel cap in Boston?"),
        AIMessage("300 per night."),
        HumanMessage("And in Denver?"),
    ]

    agent(model, fixed_context("6.1"))(messages)

    user = model.prompts[0][1].content
    assert "User: What's the hotel cap in Boston?" in user
    assert "Assistant: 300 per night." in user
    assert "And in Denver?" in user


@pytest.mark.parametrize(
    "model",
    [
        FakeAnswerModel("Phone bills are fine.", [], covered=False),  # The model says so.
        FakeAnswerModel("Phone bills are fine.", ["6.1"]),  # Cites outside the context.
        FakeAnswerModel("Phone bills are fine.", ["99"]),  # Cites a section that doesn't exist.
        FakeAnswerModel("Phone bills are fine.", ["3.1.9"]),  # Under 3.1, but doesn't exist.
        FakeAnswerModel("Phone bills are fine.", []),  # Covered, but cites nothing.
    ],
)
def test_unsupported_answers_become_not_covered(model: FakeAnswerModel) -> None:
    reply = agent(model, fixed_context("3.1"))(ask("Is my phone bill reimbursable?"))

    assert not reply.covered
    assert reply.text == NOT_COVERED
    assert reply.citations == []


def test_low_relevance_is_not_covered_without_an_answer_call() -> None:
    model = FakeAnswerModel("Phone bills are fine.", ["3.1"])

    reply = agent(model, fixed_context("3.1", relevance=0.02), min_relevance=0.3)(ask("Phone?"))

    assert reply.text == NOT_COVERED
    assert model.prompts == []


def test_relevance_at_the_threshold_is_answered() -> None:
    model = FakeAnswerModel("60.", ["3.1"])

    reply = agent(model, fixed_context("3.1", relevance=0.3), min_relevance=0.3)(ask("Dinner?"))

    assert reply.covered


def test_retrieval_rewrites_follow_ups_and_offers_the_sections_found() -> None:
    rewrites: list[Any] = []

    def rewriter(prompt: Any) -> AIMessage:
        rewrites.append(prompt)
        return AIMessage("What is the nightly hotel cap in Denver?")

    def reranker(query: str, hits: list[Hit]) -> list[float]:
        return [0.9 if h.chunk.section_ids == ("6.1",) else 0.1 for h in hits]

    index = Index(section_chunks(POLICY), DeterministicFakeEmbedding(size=8))
    step = Retrieval(index, RunnableLambda(rewriter), method="bm25", reranker=reranker, k=3)
    messages = [HumanMessage("Hotel cap in Boston?"), AIMessage("300."), HumanMessage("Denver?")]

    context = step(messages)

    assert len(rewrites) == 1
    assert context.section_ids[0] == "6.1"
    assert len(context.section_ids) == 3
    assert context.relevance == 0.9
    assert POLICY.sections["6.1"].text in context.text


def test_retrieval_without_a_reranker_has_no_relevance() -> None:
    index = Index(section_chunks(POLICY), DeterministicFakeEmbedding(size=8))
    step = Retrieval(index, RunnableLambda(lambda p: AIMessage("")), method="bm25", reranker=None)

    context = step(ask("hotel nightly cap"))

    assert context.relevance is None


def test_rejected_citations_are_recorded_on_the_span(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from expense_compliance.agents.policy import workflow

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(workflow, "tracer", provider.get_tracer("test"))
    model = FakeAnswerModel("Phone bills are fine.", ["3.1", "6.1"])

    agent(model, fixed_context("3.1"))(ask("Is my phone bill reimbursable?"))

    (span,) = exporter.get_finished_spans()
    assert span.name == "policy_answer"
    assert span.attributes is not None
    meta = json.loads(str(span.attributes["metadata"]))
    assert meta["outcome"] == "invalid_citations"
    assert meta["invalid"] == ["6.1"]
    assert span.attributes["output.value"] == NOT_COVERED


def test_the_question_is_the_latest_user_message_after_another_agent_replied() -> None:
    model = FakeAnswerModel("Wine is only allowed at client entertainment.", ["3.5"])
    messages = [
        HumanMessage("Add 30 for lunch and tell me if wine is allowed with dinner"),
        AIMessage("Recorded 30 for lunch in Chicago."),
    ]

    agent(model, fixed_context("3.5"))(messages)

    user = model.prompts[0][1].content
    assert user.endswith("Question: Add 30 for lunch and tell me if wine is allowed with dinner")
    assert "Recorded 30" not in user


def test_retrieval_searches_for_the_latest_user_message() -> None:
    index = Index(section_chunks(POLICY), DeterministicFakeEmbedding(size=8))
    step = Retrieval(index, RunnableLambda(lambda p: AIMessage("")), method="bm25", reranker=None)
    messages = [HumanMessage("hotel nightly cap"), AIMessage("Recorded 30 for lunch.")]

    context = step(messages)

    assert "6.1" in context.section_ids


def test_a_city_from_the_first_of_five_turns_reaches_the_answer_model() -> None:
    from evals.rag import load_cases

    rmt13 = next(c for c in load_cases() if c.case_id == "rmt-13")
    model = FakeAnswerModel("90.", ["3.1"])

    agent(model, fixed_context("3.1"))(rmt13.messages)

    assert "Tokyo" in model.prompts[0][1].content
