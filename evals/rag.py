"""RAG eval: the policy agent's answers, once per context strategy.

    python -m evals.run rag                                  stuffing and retrieval
    python -m evals.run rag --strategies stuffing,stuffing+cache_key
    python -m evals.run rag --prices 0.25,0.025,2.0          USD per million: input, cached, output
    python -m evals.run rag --cases rmt-,rag-08              only case ids with these prefixes
    python -m evals.run rag --rejudge evals/.out/rag-X.json  judge saved answers again, no answers

Gates, graded by code (roadmap M1.5):
- Citations: an answerable question is answered and cites at least one expected section
  (a section's subsections count). Target 90%.
- Not covered: every question the policy doesn't answer gets the not-covered reply. Target 100%.

Reported, not gated: answer correctness from the Decisions judge (evals/judge.py), tokens,
cached tokens and latency per turn. `stuffing+cache_key` is stuffing with OpenAI's
`prompt_cache_key`, to measure whether it raises the cache hit rate.
"""

import json
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.callbacks import get_usage_metadata_callback
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AnyMessage, HumanMessage
from langchain_openai import ChatOpenAI

from evals.judge import PASS, DecisionsJudge, policy_text
from evals.retrieval import covers, history_messages, table
from evals.run import OUT_DIR, load
from expense_compliance.agents.policy.factory import build_policy_agent
from expense_compliance.agents.policy.workflow import PolicyReply, Retrieval
from expense_compliance.core.config import Settings, get_settings
from expense_compliance.core.llm import make_chat_model, make_openai_client
from expense_compliance.core.observability import setup_tracing
from expense_compliance.retrieval.rerank import DecisionsReranker

STRATEGIES = ("stuffing", "retrieval", "stuffing+cache_key")
CITATION_TARGET = 0.90
NOT_COVERED_TARGET = 1.0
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


def load_cases() -> list[RagCase]:
    cases = [
        RagCase(
            c["id"],
            c["type"],
            [HumanMessage(c["question"])],
            c["reference_answer"],
            tuple(c["source_sections"]),
            c["question"],
        )
        for c in load("rag.jsonl", "dev")
    ]
    for c in load("rag_multiturn.jsonl", "dev"):
        messages = [*history_messages(c["history"]), HumanMessage(c["question"])]
        cases.append(
            RagCase(
                c["id"],
                c["type"],
                messages,
                c["reference_answer"],
                tuple(c["source_sections"]),
                c["standalone_question"],
            )
        )
    return cases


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
    start = time.perf_counter()
    error: str | None = None
    with get_usage_metadata_callback() as usage:
        try:
            reply = agent(case.messages)
        except Exception as exc:  # noqa: BLE001  One bad answer must not stop the run.
            reply, error = PolicyReply("", [], covered=False), repr(exc)
    seconds = time.perf_counter() - start
    totals = _usage(usage.usage_metadata)
    row = {
        "case_id": case.case_id,
        "type": case.type,
        "question": case.messages[-1].text,
        "expected": list(case.expected),
        "answer": reply.text,
        "covered": reply.covered,
        "latency_ms": round(seconds * 1000),
        **totals,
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


def _usage(by_model: dict[str, Any]) -> dict[str, int]:
    """Input, cached and output tokens across every LLM call in the turn (answer and rewrite)."""
    totals = {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0}
    for usage in by_model.values():
        totals["input_tokens"] += usage.get("input_tokens", 0)
        totals["output_tokens"] += usage.get("output_tokens", 0)
        totals["cached_tokens"] += (usage.get("input_token_details") or {}).get("cache_read") or 0
    return totals


def judge_rows(judge: DecisionsJudge, cases: list[RagCase], rows: list[dict[str, Any]]) -> None:
    """Add the judge's probability to answered rows. Refused answerable rows count as wrong."""
    by_id = {c.case_id: c for c in cases}
    for row in rows:
        if row["negative"]:
            continue
        if not row["covered"]:
            row["judge"] = 0.0
            continue
        case = by_id[row["case_id"]]
        policy = policy_text([*row["cited"], *case.expected])
        row["judge"] = judge(case.judge_question, case.reference, row["answer"], policy)


def summarize(rows: list[dict[str, Any]], prices: tuple[float, ...] | None) -> dict[str, Any]:
    answerable = [r for r in rows if not r["negative"]]
    negatives = [r for r in rows if r["negative"]]
    latencies = sorted(r["latency_ms"] for r in rows)
    turns = len(rows)
    input_tokens = sum(r["input_tokens"] for r in rows)
    cached = sum(r["cached_tokens"] for r in rows)
    output_tokens = sum(r["output_tokens"] for r in rows)
    summary: dict[str, Any] = {
        "citations": sum(r["passed"] for r in answerable) / len(answerable) if answerable else 1.0,
        "not_covered": sum(r["passed"] for r in negatives) / len(negatives) if negatives else 1.0,
        "refused": sum(not r["covered"] for r in answerable),
        "input_tokens": input_tokens / turns,
        "cached_share": cached / input_tokens if input_tokens else 0.0,
        "output_tokens": output_tokens / turns,
        "rerank_tokens": sum(r["rerank_input_tokens"] for r in rows) / turns,
        "latency_p50": statistics.median(latencies),
        "latency_p95": latencies[min(len(latencies) - 1, round(0.95 * (len(latencies) - 1)))],
    }
    judged = [r["judge"] for r in answerable if "judge" in r]
    if judged:
        summary["judged_correct"] = sum(p >= PASS for p in judged) / len(judged)
    if prices:
        price_in, price_cached, price_out = prices
        per_turn = (
            ((input_tokens - cached) * price_in + cached * price_cached + output_tokens * price_out)
            / 1e6
            / turns
        )
        summary["cost_per_1k"] = per_turn * 1000
    summary["meets_gates"] = (
        summary["citations"] >= CITATION_TARGET and summary["not_covered"] >= NOT_COVERED_TARGET
    )
    return summary


def report(results: dict[str, list[dict[str, Any]]], summaries: dict[str, dict[str, Any]]) -> str:
    out = ["\nPolicy answers by context strategy\n"]
    headers = [
        "Strategy",
        f"Citations ({CITATION_TARGET:.0%})",
        "Not covered (100%)",
        "Judged correct",
        "Refused answerable",
        "Input tok/turn",
        "Cached",
        "Output tok/turn",
        "Re-rank tok/turn",
        "p50 / p95 ms",
    ]
    with_cost = any("cost_per_1k" in s for s in summaries.values())
    if with_cost:
        headers.append("Answer cost per 1k turns")
    rows = []
    for name, s in summaries.items():
        row = [
            name,
            f"{s['citations']:.2f}",
            f"{s['not_covered']:.2f}",
            f"{s['judged_correct']:.2f}" if "judged_correct" in s else "-",
            str(s["refused"]),
            f"{s['input_tokens']:.0f}",
            f"{s['cached_share']:.0%}",
            f"{s['output_tokens']:.0f}",
            f"{s['rerank_tokens']:.0f}",
            f"{s['latency_p50']:.0f} / {s['latency_p95']:.0f}",
        ]
        if with_cost:
            row.append(f"${s['cost_per_1k']:.2f}" if "cost_per_1k" in s else "-")
        rows.append(row)
    out.append(table(headers, rows))

    out.append("\nPassed (code-graded) by question type\n")
    types = sorted({r["type"] for rs in results.values() for r in rs})
    type_rows = []
    for t in types:
        line = [t, str(sum(r["type"] == t for r in next(iter(results.values()))))]
        for rs in results.values():
            of_type = [r for r in rs if r["type"] == t]
            line.append(f"{sum(r['passed'] for r in of_type)}/{len(of_type)}")
        type_rows.append(line)
    out.append(table(["Type", "Cases", *results], type_rows))

    if len(results) > 1:
        out.append("\nCases where the strategies disagree (code-graded)")
        names = list(results)
        by_case = {n: {r["case_id"]: r for r in results[n]} for n in names}
        for case_id in by_case[names[0]]:
            verdicts = {n: by_case[n][case_id]["passed"] for n in names}
            if len(set(verdicts.values())) > 1:
                marks = ", ".join(f"{n} {'pass' if v else 'FAIL'}" for n, v in verdicts.items())
                out.append(f"  {case_id}  {marks}")

    for name, rs in results.items():
        failed = [r for r in rs if not r["passed"] or r.get("judge", 1.0) < PASS]
        if failed:
            out.append(f"\n{name}: failed or judged wrong")
        for r in failed:
            judge = f" judge={r['judge']:.2f}" if "judge" in r else ""
            out.append(
                f"  {r['case_id']} [{r['type']}] code={'pass' if r['passed'] else 'FAIL'}{judge}"
                f" expected={r['expected']} cited={r['cited']}"
            )
            out.append(f"    Q: {r['question']}")
            out.append(f"    A: {r.get('error') or r['answer']}")
    return "\n".join(out)


def select(cases: list[RagCase], prefixes: Sequence[str] | None) -> list[RagCase]:
    if not prefixes:
        return cases
    return [c for c in cases if c.case_id.startswith(tuple(prefixes))]


def run(
    strategies: list[str],
    with_judge: bool,
    prices: tuple[float, ...] | None,
    case_prefixes: Sequence[str] | None = None,
) -> int:
    settings = get_settings()
    setup_tracing(settings)
    cases = select(load_cases(), case_prefixes)
    if not cases:
        raise SystemExit("No cases match --cases.")
    judge = DecisionsJudge(make_openai_client(settings)) if with_judge else None
    results: dict[str, list[dict[str, Any]]] = {}
    for strategy in strategies:
        agent = build(settings, strategy)
        rows = []
        for case in cases:
            row = answer_case(agent, case)
            rows.append(row)
            print(f"{strategy:<20} {'PASS' if row['passed'] else 'FAIL'} {case.case_id}")
        if judge:
            judge_rows(judge, cases, rows)
        results[strategy] = rows

    meta = {"provider": settings.llm_provider, "model": settings.model}
    return finish(results, judge, prices, meta)


def rejudge(path: Path, prices: tuple[float, ...] | None) -> int:
    """Judge the answers saved by an earlier run again. Makes no answer calls."""
    saved = json.loads(path.read_text())
    judge = DecisionsJudge(make_openai_client(get_settings()))
    cases = load_cases()
    for rows in saved["results"].values():
        judge_rows(judge, cases, rows)
    meta = {"provider": saved.get("provider"), "model": saved.get("model"), "rejudged": str(path)}
    return finish(saved["results"], judge, prices, meta)


def finish(
    results: dict[str, list[dict[str, Any]]],
    judge: DecisionsJudge | None,
    prices: tuple[float, ...] | None,
    meta: dict[str, Any],
) -> int:
    summaries = {name: summarize(rows, prices) for name, rows in results.items()}
    print(report(results, summaries))
    if judge:
        print(f"\nJudge: {judge.calls} Decisions requests, {judge.input_tokens} input tokens")

    stamp = datetime.now(UTC)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = Path(OUT_DIR) / f"rag-{stamp:%Y%m%dT%H%M%SZ}.json"
    summary = {"suite": "rag", "run_at": stamp.isoformat(), **meta, "summaries": summaries}
    path.write_text(json.dumps({**summary, "results": results}, indent=2))
    print(f"Summary: {path}")
    return 0 if any(s["meets_gates"] for s in summaries.values()) else 1
