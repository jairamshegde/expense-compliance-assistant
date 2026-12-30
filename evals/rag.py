"""RAG eval: the policy agent's answers.

    python -m evals.run rag                                  the whole policy in the prompt
    python -m evals.run rag --strategies stuffing,retrieval  each one has to meet the gates
    python -m evals.run rag --prices 0.25,0.025,2.0          USD per million: input, cached, output
    python -m evals.run rag --cases rmt-,rag-08              only case ids with these prefixes
    python -m evals.run rag --rejudge evals/.out/rag-X.json  judge saved answers again, no answers

Gates, graded by code (roadmap M1.5), on each split:
- Citations: an answerable question is answered and cites at least one expected section
  (a section's subsections count). Target 90%.
- Not covered: every question the policy doesn't answer gets the not-covered reply. Target 100%.

Shown, not gated: answer correctness from the Decisions judge (evals/judge.py), tokens, cached
tokens and latency per case. `stuffing` is what the app uses. `stuffing+cache_key` is stuffing with
OpenAI's `prompt_cache_key`, to measure whether it raises the cache hit rate.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from deepeval.test_case import LLMTestCase
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AnyMessage, HumanMessage
from langchain_openai import ChatOpenAI

from evals.judge import PASS, DecisionsJudge, policy_text
from evals.metrics import CheckMetric, Facts
from evals.retrieval import covers, history_messages
from evals.run import OUT_DIR, Case, load, select
from evals.runner import Gate, play_all, run_metrics
from evals.usage import Prices, metered
from expense_compliance.agents.policy.factory import build_policy_agent
from expense_compliance.agents.policy.workflow import PolicyReply, Retrieval
from expense_compliance.core.config import Settings, get_settings
from expense_compliance.core.llm import make_chat_model, make_openai_client
from expense_compliance.core.observability import setup_tracing
from expense_compliance.retrieval.rerank import DecisionsReranker

STRATEGIES = ("stuffing", "retrieval", "stuffing+cache_key")
CACHE_KEY = "plyvant-policy"


@dataclass(frozen=True)
class RagCase:
    case_id: str
    type: str
    messages: list[AnyMessage]
    reference: str
    expected: tuple[str, ...]  # Empty when the policy doesn't answer the question.
    # What the judge is told was asked. For a follow-up, the labelled standalone question:
    # "what's my dinner limit there?" alone can't show that "90 or 60" misses Tokyo.
    judge_question: str
    split: str = "dev"


def rag_case(row: Case) -> RagCase:
    """A row of rag.jsonl, or of rag_multiturn.jsonl, which has a history."""
    return RagCase(
        row["id"],
        row["type"],
        [*history_messages(row.get("history", [])), HumanMessage(row["question"])],
        row["reference_answer"],
        tuple(row["source_sections"]),
        row.get("standalone_question", row["question"]),
        row["split"],
    )


def load_rows(split: str | None = None) -> list[Case]:
    return load("rag.jsonl", split) + load("rag_multiturn.jsonl", split)


def load_cases(split: str | None = None) -> list[RagCase]:
    return [rag_case(row) for row in load_rows(split)]


def grade(case: RagCase, reply: PolicyReply) -> dict[str, Any]:
    """Code-graded result. A negative case passes on the not-covered reply; an answerable case
    passes when it is answered and cites an expected section."""
    cited = [c.section_id for c in reply.citations]
    if not case.expected:
        return {"negative": True, "cited": cited, "passed": not reply.covered}
    found = [e for e in case.expected if any(covers(c, e) for c in cited)]
    return {
        "negative": False,
        "cited": cited,
        "citation_recall": len(found) / len(case.expected),
        "passed": reply.covered and bool(found),
    }


def with_cache_key(llm: BaseChatModel) -> BaseChatModel:
    if not isinstance(llm, ChatOpenAI):
        raise TypeError("stuffing+cache_key needs LLM_PROVIDER=openai.")
    kwargs = {**llm.model_kwargs, "prompt_cache_key": CACHE_KEY}
    return llm.model_copy(update={"model_kwargs": kwargs})


def build(settings: Settings, strategy: str) -> Callable[[Sequence[AnyMessage]], PolicyReply]:
    llm = make_chat_model(settings, for_routing=True)
    if strategy == "stuffing+cache_key":
        llm = with_cache_key(llm)
    context = "retrieval" if strategy == "retrieval" else "stuffing"
    return build_policy_agent(replace(settings, policy_context=context), llm)


def answer_case(
    agent: Callable[[Sequence[AnyMessage]], PolicyReply], case: RagCase
) -> dict[str, Any]:
    """Answer one case and record tokens and latency. A failed call is a failed case."""
    rerank = _reranker(agent)
    rerank_before = rerank.input_tokens if rerank else 0
    error: str | None = None
    with metered() as meter:
        try:
            reply = agent(case.messages)
        except Exception as exc:  # noqa: BLE001  One bad answer must not stop the run.
            reply, error = PolicyReply("", [], covered=False), repr(exc)
    row = {
        "case_id": case.case_id,
        "split": case.split,
        "type": case.type,
        "question": case.messages[-1].text,
        "expected": list(case.expected),
        "answer": reply.text,
        "covered": reply.covered,
        **meter.facts(),
        "rerank_input_tokens": (rerank.input_tokens - rerank_before) if rerank else 0,
        **grade(case, reply),
    }
    if error:
        row["error"] = error
        row["passed"] = False
    return row


def _reranker(agent: Any) -> DecisionsReranker | None:
    context = getattr(agent, "context", None)
    if isinstance(context, Retrieval) and isinstance(context.reranker, DecisionsReranker):
        return context.reranker
    return None


def judge_rows(judge: DecisionsJudge, cases: list[RagCase], rows: list[dict[str, Any]]) -> None:
    """Add the judge's probability to answered rows. Refused answerable rows count as wrong. A
    failed judge call leaves the row unjudged, so the answers are still saved."""
    by_id = {c.case_id: c for c in cases}
    for row in rows:
        if row["negative"]:
            continue
        if not row["covered"]:
            row["judge"] = 0.0
            continue
        case = by_id[row["case_id"]]
        policy = policy_text([*row["cited"], *case.expected])
        row.pop("judge", None)
        row.pop("judge_error", None)
        try:
            row["judge"] = judge(case.judge_question, case.reference, row["answer"], policy)
        except Exception as exc:  # noqa: BLE001
            row["judge_error"] = repr(exc)


def _wrong_answer(facts: Facts) -> str | None:
    if facts["passed"]:
        return None
    got = facts.get("error") or facts["answer"]
    return f"expected {facts['expected'] or 'not covered'}, cited {facts['cited']}: {got}"


ANSWER = CheckMetric("Answer", _wrong_answer)
GATES = [
    Gate("Citations", 0.90, lambda r: (0, 0) if r["negative"] else (int(r["passed"]), 1)),
    Gate("Not covered", 1.0, lambda r: (int(r["passed"]), 1) if r["negative"] else (0, 0)),
    Gate(
        "Judged correct", None, lambda r: (int(r["judge"] >= PASS), 1) if "judge" in r else (0, 0)
    ),
]


def rag_test_case(row: dict[str, Any]) -> LLMTestCase:
    return LLMTestCase(
        name=row["case_id"], input=row["question"], actual_output=row["answer"], metadata=row
    )


def run(
    strategies: list[str],
    with_judge: bool,
    prices: Prices | None,
    case_prefixes: Sequence[str] | None = None,
    split: str | None = None,
    repeat: int = 1,
) -> int:
    ready, _ = select(load_rows(split), case_prefixes)
    cases = [rag_case(row) for row in ready]
    settings = get_settings()
    setup_tracing(settings)
    met = []
    for strategy in strategies:
        judge = DecisionsJudge(make_openai_client(settings)) if with_judge else None
        agent = build(settings, strategy)
        played = play_all(cases, lambda case, a=agent: rag_test_case(answer_case(a, case)), repeat)
        meta = {
            "provider": settings.llm_provider,
            "model": settings.model,
            "strategy": strategy,
        }
        met.append(_score(f"rag-{strategy}", played, cases, judge, prices, meta))
    return 0 if all(met) else 1


def rejudge(path: Path, prices: Prices | None) -> int:
    """Judge the answers saved by an earlier run again. Makes no answer calls."""
    saved = json.loads(path.read_text())
    if not saved.get("cases"):
        raise SystemExit("This run file has no cases to judge.")
    judge = DecisionsJudge(make_openai_client(get_settings()))
    played = [rag_test_case(row) for row in saved["cases"]]
    meta = {k: saved.get(k) for k in ("provider", "model", "strategy")} | {"rejudged": str(path)}
    name = f"rag-{saved.get('strategy')}-rejudged"
    return 0 if _score(name, played, load_cases(), judge, prices, meta) else 1


def _score(
    suite: str,
    played: list[LLMTestCase],
    cases: list[RagCase],
    judge: DecisionsJudge | None,
    prices: Prices | None,
    meta: dict[str, Any],
) -> bool:
    if judge:
        judge_rows(judge, cases, [case.metadata or {} for case in played])
    print(f"\n{suite}")
    met = run_metrics(suite, played, [ANSWER], GATES, OUT_DIR, meta, prices=prices)
    if judge:
        failed = sum("judge_error" in (case.metadata or {}) for case in played)
        print(
            f"Judge: {judge.calls} Decisions requests, {judge.input_tokens} input tokens,"
            f" {failed} failed"
        )
    rerank_tokens = sum((case.metadata or {})["rerank_input_tokens"] for case in played)
    if rerank_tokens:
        print(f"Re-ranker: {rerank_tokens} input tokens, not in the cost")
    return met
