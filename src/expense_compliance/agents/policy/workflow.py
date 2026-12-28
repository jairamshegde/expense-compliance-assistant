"""Policy agent: a workflow, not an agent. Code selects the policy context, one structured LLM
call answers, and code checks the citations and fills in the cited text.

The steps are always the same, so the model never decides the control flow. Context selection
is one swappable step: the whole policy (stuffing) or the M1.3 retrieval configuration.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import AnyMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import Runnable
from opentelemetry import trace
from pydantic import BaseModel, Field

from expense_compliance.core.observability import span_metadata, start_span
from expense_compliance.retrieval.chunking import Policy
from expense_compliance.retrieval.rewrite import standalone_question, transcript
from expense_compliance.retrieval.search import Index, Reranker

tracer = trace.get_tracer(__name__)

NOT_COVERED = (
    "The expense policy doesn't cover this. Please ask Finance before you spend the money."
)
RETRIEVAL_K = 5

RULES = """You answer questions about Plyvant's expense policy, version {version}, for an
employee. The policy text above is your only source.

- Answer in one to three sentences. Give the amounts and conditions that apply.
- Use version {version} only. Older limits appear only in the change log; mention one only to
  say it no longer applies.
- citations: the ids of the sections your answer relies on, such as "3.1". Use the most
  specific section.
- covered: false when the policy text above doesn't answer the question. Don't guess."""


class PolicyAnswer(BaseModel):
    answer: str = Field(description="The answer to the employee, in one to three sentences.")
    citations: list[str] = Field(
        description='Ids of the policy sections the answer relies on, such as "3.1".'
    )
    covered: bool = Field(description="False when the policy text doesn't answer the question.")


@dataclass(frozen=True)
class PolicyContext:
    text: str  # What the model reads.
    section_ids: tuple[str, ...]  # What it may cite, with their subsections.
    relevance: float | None = None  # Top re-rank probability, when retrieval re-ranks.


ContextStep = Callable[[Sequence[AnyMessage]], PolicyContext]


@dataclass(frozen=True)
class Citation:
    section_id: str
    title: str
    text: str  # The whole section, from the document. Never written by the model.


@dataclass(frozen=True)
class PolicyReply:
    text: str
    citations: list[Citation]
    covered: bool


def stuffing(document: str, policy: Policy) -> ContextStep:
    """The whole document, every time. Its text doesn't change, so it is a cacheable prefix."""
    context = PolicyContext(document, tuple(policy.sections))
    return lambda messages: context


class Retrieval:
    """The retrieval configuration from ADR-0003, with follow-ups rewritten first."""

    def __init__(
        self,
        index: Index,
        rewriter: Runnable[LanguageModelInput, BaseMessage],
        method: str,
        reranker: Reranker | None,
        k: int = RETRIEVAL_K,
    ) -> None:
        self.index = index
        self.rewriter = rewriter
        self.method = method
        self.reranker = reranker
        self.k = k

    def __call__(self, messages: Sequence[AnyMessage]) -> PolicyContext:
        history, question = split_question(messages)
        query = standalone_question(self.rewriter, history, question)
        hits = self.index.search(
            query,
            self.method,
            self.k,
            self.reranker,
            original_question=question if query != question else None,
        )
        section_ids = tuple(dict.fromkeys(i for h in hits for i in h.chunk.section_ids))
        text = "\n\n".join(h.chunk.text for h in hits)
        relevance = hits[0].score if hits and self.reranker else None
        return PolicyContext(text, section_ids, relevance)


def split_question(messages: Sequence[AnyMessage]) -> tuple[Sequence[AnyMessage], str]:
    """The conversation before the latest user message, and that message. Another agent may
    have replied after it in the same turn, as in "add 30 for lunch, and is wine allowed?"."""
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return messages[:i], messages[i].text
    raise ValueError("The policy agent needs a user message.")


def invalid_citations(cited: Sequence[str], context_ids: Sequence[str]) -> list[str]:
    """Citations outside the context. A section id covers its subsections: 12 covers 12.1."""
    return [
        c
        for c in cited
        if not any(_normal(c) == i or _normal(c).startswith(f"{i}.") for i in context_ids)
    ]


def _normal(section_id: str) -> str:
    return section_id.strip().lstrip("§").strip()


class PolicyAgent:
    def __init__(
        self,
        model: Runnable[LanguageModelInput, Any],
        policy: Policy,
        context: ContextStep,
        min_relevance: float | None = None,
    ) -> None:
        """`model` returns a PolicyAnswer, for example `llm.with_structured_output(PolicyAnswer)`.
        Below `min_relevance` the reply is "not covered" without an answer call."""
        self.model = model
        self.policy = policy
        self.context = context
        self.min_relevance = min_relevance

    def __call__(self, messages: Sequence[AnyMessage]) -> PolicyReply:
        with start_span(tracer, "policy_answer") as span:
            span.set_attribute("openinference.span.kind", "CHAIN")
            span.set_attribute("input.value", split_question(messages)[1])
            reply, meta = self._answer(messages)
            span.set_attribute("output.value", reply.text)
            span.set_attribute("metadata", span_metadata(meta))
            return reply

    def _answer(self, messages: Sequence[AnyMessage]) -> tuple[PolicyReply, dict[str, Any]]:
        context = self.context(messages)
        meta: dict[str, Any] = {"context_sections": len(context.section_ids)}
        if context.relevance is not None:
            meta["relevance"] = context.relevance
        if (
            self.min_relevance is not None
            and context.relevance is not None
            and context.relevance < self.min_relevance
        ):
            return _not_covered(), {**meta, "outcome": "low_relevance"}

        system = f"{context.text}\n\n{RULES.format(version=self.policy.version)}"
        history, question = split_question(messages)
        earlier = transcript(history) or "(nothing yet)"
        user = f"Conversation so far:\n{earlier}\n\nQuestion: {question}"
        result = PolicyAnswer.model_validate(
            self.model.invoke([SystemMessage(system), HumanMessage(user)])
        )
        meta["citations"] = result.citations
        if not result.covered:
            return _not_covered(), {**meta, "outcome": "model_not_covered"}
        bad = invalid_citations(result.citations, context.section_ids)
        bad += [c for c in result.citations if _normal(c) not in self.policy.sections]
        if bad or not result.citations:
            return _not_covered(), {**meta, "outcome": "invalid_citations", "invalid": bad}

        ids = dict.fromkeys(_normal(c) for c in result.citations)
        citations = [
            Citation(i, self.policy.sections[i].title, self.policy.sections[i].text) for i in ids
        ]
        return PolicyReply(result.answer, citations, covered=True), {**meta, "outcome": "answered"}


def _not_covered() -> PolicyReply:
    return PolicyReply(NOT_COVERED, [], covered=False)
