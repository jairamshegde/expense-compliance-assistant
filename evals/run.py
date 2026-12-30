"""Evals against the real LLM. These cost tokens and vary between runs.

    python -m evals.run routing
    python -m evals.run retrieval    see evals/retrieval.py
    python -m evals.run rag          see evals/rag.py
    python -m evals.run judge        see evals/judge.py
    python -m evals.run policy_checks    see evals/policy_checks.py
    python -m evals.run e2e          see evals/e2e.py

Prints a pass/fail line per case and the score, writes a JSON summary to evals/.out/, and
exits non-zero when the score is below the target. The suites that run the agents score the dev
and holdout splits apart, and each has to meet the targets. `--split` and `--cases` run fewer cases, and
`--repeat 3` runs each case three times.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from deepeval.test_case import LLMTestCase
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from evals.metrics import CheckMetric, Facts
from evals.usage import metered
from expense_compliance.core.config import get_settings
from expense_compliance.core.llm import make_chat_model, make_openai_client
from expense_compliance.core.observability import setup_tracing
from expense_compliance.orchestration.router import Router, decide, make_router
from expense_compliance.wiring import build_graph

DATASETS = Path(__file__).parent / "datasets"
OUT_DIR = Path(__file__).parent / ".out"
TARGET = 0.95
SUITES = ("routing", "retrieval", "rag", "judge", "policy_checks", "e2e")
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


def _wrong_agents(facts: Facts) -> str | None:
    if facts["passed"]:
        return None
    got = facts.get("error") or facts["got"] or "no agent"
    note = f" ({facts['note']})" if facts.get("note") else ""
    return f"expected {facts['expected'] or 'no agent'}, got {got}{note}"


RIGHT_AGENTS = CheckMetric("Right agents", _wrong_agents)


def routing_test_case(case: Case, result: dict[str, Any]) -> LLMTestCase:
    return LLMTestCase(
        name=case["id"],
        input=case["message"],
        actual_output=result["reply"],
        metadata={"split": case["split"], "note": case.get("note"), **result},
    )


def play_routing(router: Router, case: Case) -> LLMTestCase:
    with metered() as meter:
        result = check_case(router, case)
    return routing_test_case(case, result | meter.facts())


def select(cases: list[Case], prefixes: Sequence[str] | None) -> tuple[list[Case], list[Case]]:
    """The cases to run and the blocked ones, of those whose id starts with a prefix. A prefix
    that selects nothing stops the run, so a typo can't pass as a full or a partial run."""
    if prefixes is not None:
        wanted = [p.strip() for p in prefixes if p.strip()]
        unknown = [p for p in wanted if not any(c["id"].startswith(p) for c in cases)]
        if unknown or not wanted:
            raise SystemExit(f"No cases to run for {', '.join(unknown) or 'an empty --cases'}.")
        cases = [c for c in cases if c["id"].startswith(tuple(wanted))]
    ready = [c for c in cases if "blocked_by" not in c]
    if not ready:
        raise SystemExit("No cases to run.")
    return ready, [c for c in cases if "blocked_by" in c]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.run")
    parser.add_argument("suite", choices=SUITES)
    parser.add_argument("--rerank", action="store_true", help="retrieval: also re-rank")
    parser.add_argument("--chunkings", help="retrieval: comma-separated chunkings to run")
    parser.add_argument(
        "--strategies",
        default="stuffing",
        help="rag: comma-separated strategies; each has to meet the targets",
    )
    parser.add_argument("--no-judge", action="store_true", help="rag: code-graded checks only")
    parser.add_argument(
        "--cases",
        help="routing, e2e, rag, policy_checks: comma-separated case id prefixes, such as rmt-",
    )
    parser.add_argument(
        "--split", choices=SPLITS, help="all but retrieval and judge: run only this split"
    )
    parser.add_argument(
        "--repeat", type=int, help="all but retrieval and judge: runs of every case (default 1)"
    )
    parser.add_argument("--rejudge", type=Path, help="rag: judge the answers in this run file")
    parser.add_argument(
        "--prices",
        help="all but retrieval and judge: USD per million tokens for input,cached,output, for cost",
    )
    parser.add_argument(
        "--fields", action="store_true", help="policy_checks: also the agent's fields (paid)"
    )
    args = parser.parse_args(argv)
    prices = tuple(float(p) for p in args.prices.split(",")) if args.prices else None
    if prices is not None and len(prices) != 3:
        parser.error("--prices needs three numbers: input,cached,output")
    if args.repeat is not None and args.repeat < 1:
        parser.error("--repeat needs 1 or more")
    calls_agents = args.suite in ("routing", "e2e", "rag") or (
        args.suite == "policy_checks" and args.fields
    )
    if not calls_agents and (args.split or args.repeat or prices):
        parser.error(
            "--split, --repeat and --prices work with routing, e2e, rag and policy_checks --fields."
        )
    if args.rejudge and (args.split or args.repeat or args.cases is not None):
        parser.error("--rejudge judges the whole file: leave out --split, --repeat and --cases.")
    repeat = args.repeat or 1
    cases = args.cases.split(",") if args.cases is not None else None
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
        return run_rag(strategies, not args.no_judge, prices, cases, args.split, repeat)
    if args.suite == "policy_checks":
        from evals.policy_checks import run as run_policy_checks

        return run_policy_checks(args.fields, prices, cases, args.split, repeat)
    if args.suite == "judge":
        from evals.judge import DecisionsJudge, check_agreement

        check_agreement(DecisionsJudge(make_openai_client(get_settings())))
        return 0
    if args.suite == "retrieval":
        from evals.retrieval import run  # Imports evals.run, so it loads here, not at the top.

        only = args.chunkings.split(",") if args.chunkings else None
        return run(with_rerank=args.rerank, only=only)

    from evals.runner import (
        cases_passed,
        play_all,
        run_metrics,
    )  # Imports evals.run, like the suites above.

    settings = get_settings()
    meta = {"provider": settings.llm_provider, "model": settings.model}
    gates = [cases_passed(TARGET)]
    if args.suite == "e2e":
        from evals.e2e import METRICS, run_case

        ready, blocked = select(load("e2e.jsonl", args.split), cases)
        setup_tracing(settings)
        app = build_graph(settings, InMemorySaver())
        played = play_all(ready, lambda case: run_case(app, case), repeat)
        met = run_metrics("e2e", played, METRICS, gates, OUT_DIR, meta, blocked, prices)
        return 0 if met else 1

    ready, blocked = select(load_routing_cases(args.split), cases)
    router = make_router(make_chat_model(settings, for_routing=True))
    played = play_all(ready, lambda case: play_routing(router, case), repeat)
    met = run_metrics("routing", played, [RIGHT_AGENTS], gates, OUT_DIR, meta, blocked, prices)
    return 0 if met else 1


if __name__ == "__main__":
    sys.exit(main())
