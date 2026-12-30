"""Evals against the real LLM. These cost tokens and vary between runs.

    python -m evals.run routing
    python -m evals.run retrieval    see evals/retrieval.py
    python -m evals.run rag          see evals/rag.py
    python -m evals.run judge        see evals/judge.py
    python -m evals.run policy_checks    see evals/policy_checks.py

Prints a pass/fail line per case and the score, writes a JSON summary to evals/.out/, and
exits non-zero when the score is below the target.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from expense_compliance.core.config import get_settings
from expense_compliance.core.llm import make_chat_model, make_openai_client
from expense_compliance.orchestration.router import Router, decide, make_router

DATASETS = Path(__file__).parent / "datasets"
OUT_DIR = Path(__file__).parent / ".out"
TARGET = 0.95
SPLITS = ("dev", "holdout")

Case = dict[str, Any]


def load(name: str, split: str | None = None) -> list[Case]:
    """The cases of one dataset, or only those of one split. Prompts may be tuned on `dev`
    cases; `holdout` cases are only scored."""
    lines = (DATASETS / name).read_text().splitlines()
    cases = [json.loads(line) for line in lines if line.strip()]
    for case in cases:
        if case.get("split") not in SPLITS:
            raise ValueError(f"{name}: case {case['id']} needs a split: {' or '.join(SPLITS)}.")
    return [c for c in cases if split in (None, c["split"])]


def load_routing_cases(split: str | None = None) -> list[Case]:
    return load("routing.jsonl", split) + load("routing_multiturn.jsonl", split)


def case_messages(case: Case) -> list[AnyMessage]:
    """The case's earlier turns, then its message."""
    messages: list[AnyMessage] = [
        HumanMessage(t["content"]) if t["role"] == "user" else AIMessage(t["content"])
        for t in case.get("history", [])
    ]
    messages.append(HumanMessage(case["message"]))
    return messages


def expected_agents(case: Case) -> list[str]:
    return [] if case["expected_agents"] == ["none"] else list(case["expected_agents"])


def passes(case: Case, agents: Sequence[str], reply: str) -> bool:
    """Right agents, in order. A decline must say something to the user."""
    got = list(dict.fromkeys(agents))
    return got == expected_agents(case) and bool(got or reply.strip())


def check_case(router: Router, case: Case) -> dict[str, Any]:
    history = case.get("history", [])
    last_agent = history[-1].get("agent") if history else None
    expected = expected_agents(case)
    result: dict[str, Any] = {"id": case["id"], "message": case["message"], "expected": expected}
    # Any router failure, such as a parse error, is a failed case, not a failed run.
    try:
        route = decide(router, case_messages(case), last_agent)
    except Exception as exc:  # noqa: BLE001
        return result | {"got": None, "reply": "", "passed": False, "error": repr(exc)}
    got = list(dict.fromkeys(route.agents))
    return result | {"got": got, "reply": route.reply, "passed": passes(case, got, route.reply)}


def run_suite(router: Router, cases: list[Case], out_dir: Path, meta: dict[str, Any]) -> float:
    results = []
    for case in cases:
        result = check_case(router, case)
        results.append(result)
        print(f"{'PASS' if result['passed'] else 'FAIL'} {case['id']}  {case['message']!r}")
        if not result["passed"]:
            got = result.get("error") or result["got"] or "no agent"
            print(f"     expected {result['expected'] or 'no agent'}, got {got}")
            if case.get("note"):
                print(f"     ({case['note']})")

    passed = sum(r["passed"] for r in results)
    score = passed / len(results)
    print(f"\n{passed}/{len(results)} = {score:.1%} (target {TARGET:.0%})")

    stamp = datetime.now(UTC)
    summary = {
        "suite": "routing",
        **meta,
        "run_at": stamp.isoformat(),
        "passed": passed,
        "total": len(results),
        "score": score,
        "target": TARGET,
        "cases": results,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"routing-{stamp:%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(summary, indent=2))
    print(f"Summary: {path}")
    return score


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.run")
    parser.add_argument("suite", choices=["routing", "retrieval", "rag", "judge", "policy_checks"])
    parser.add_argument("--rerank", action="store_true", help="retrieval: also re-rank")
    parser.add_argument("--chunkings", help="retrieval: comma-separated chunkings to run")
    parser.add_argument(
        "--strategies", default="stuffing,retrieval", help="rag: comma-separated strategies"
    )
    parser.add_argument("--no-judge", action="store_true", help="rag: code-graded checks only")
    parser.add_argument(
        "--cases", help="rag, policy_checks: comma-separated case id prefixes, such as rmt-"
    )
    parser.add_argument("--rejudge", type=Path, help="rag: judge the answers in this run file")
    parser.add_argument(
        "--prices",
        help="rag, policy_checks: USD per million tokens for input,cached,output, for cost",
    )
    parser.add_argument(
        "--fields", action="store_true", help="policy_checks: also the agent's fields (paid)"
    )
    args = parser.parse_args(argv)
    prices = tuple(float(p) for p in args.prices.split(",")) if args.prices else None
    if prices is not None and len(prices) != 3:
        parser.error("--prices needs three numbers: input,cached,output")
    cases = args.cases.split(",") if args.cases else None
    if args.suite == "rag":
        from evals.rag import STRATEGIES
        from evals.rag import run as run_rag

        strategies = args.strategies.split(",")
        unknown = set(strategies) - set(STRATEGIES)
        if unknown:
            parser.error(f"unknown strategies {sorted(unknown)}; use {', '.join(STRATEGIES)}")
        if args.rejudge:
            from evals.rag import rejudge

            return rejudge(args.rejudge, prices)
        return run_rag(strategies, with_judge=not args.no_judge, prices=prices, case_prefixes=cases)
    if args.suite == "policy_checks":
        from evals.policy_checks import run as run_policy_checks

        return run_policy_checks(args.fields, prices, cases)
    if args.suite == "judge":
        from evals.judge import DecisionsJudge, check_agreement

        check_agreement(DecisionsJudge(make_openai_client(get_settings())))
        return 0
    if args.suite == "retrieval":
        from evals.retrieval import run  # Imports evals.run, so it loads here, not at the top.

        only = args.chunkings.split(",") if args.chunkings else None
        return run(with_rerank=args.rerank, only=only)

    settings = get_settings()
    router = make_router(make_chat_model(settings, for_routing=True))
    meta = {"provider": settings.llm_provider, "model": settings.model}
    score = run_suite(router, load_routing_cases(), OUT_DIR, meta)
    return 0 if score >= TARGET else 1


if __name__ == "__main__":
    sys.exit(main())
