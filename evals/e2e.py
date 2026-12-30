"""End-to-end eval: whole conversations through the real supervisor graph, graded by code.

    python -m evals.run e2e
    python -m evals.run e2e --split dev --cases e2e-01,e2e-02

Each case runs on its own copy of the seed expenses. `<approve>` and `<reject>` turns answer a
paused delete. `followups` answer the agent's questions, so they are sent only after the first
turn and while nothing is saved. Every key of `expect` has one grader in `CHECKS`; the keys in
`NOT_GRADED` are notes for the reader.
"""

import json
import shutil
import tempfile
import uuid
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

from deepeval.metrics import BaseMetric
from deepeval.test_case import LLMTestCase, ToolCall
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from evals.metrics import CheckMetric, ExpectedToolsMetric, Facts
from evals.retrieval import covers
from evals.run import Case
from evals.usage import metered
from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.agents.expense.tools import add_expense
from expense_compliance.agents.policy.workflow import NOT_COVERED
from expense_compliance.employees.repository import get_employee
from expense_compliance.expenses.repository import JsonExpenseRepository
from expense_compliance.orchestration.supervisor import FALLBACK, App
from expense_compliance.wiring import SEED_FILE

DECISIONS = {"<approve>": "approve", "<reject>": "reject"}
MAX_STEPS = 25  # Stops a runaway conversation.
MAX_CALLS = 6  # LLM calls per message or decision. An agent that repeats itself uses more.


def run_case(app: App, case: Case, seed: Path = SEED_FILE) -> LLMTestCase:
    """Play one case and return its facts for the metrics. A failed call is a failed case."""
    employee = get_employee(case["user"])
    config: RunnableConfig = {
        "configurable": {"thread_id": str(uuid.uuid4())},
        "recursion_limit": MAX_STEPS,
    }
    facts: Facts = {
        "split": case["split"],
        "expect": case["expect"],
        "error": None,
        "sent": [],
        "turn_calls": [],
        "agents": [],
        "approval_prompts": 0,
        "approval_ids": [],
        "present_after": [],
    }
    added: dict[int, dict[str, Any]] = {}
    with tempfile.TemporaryDirectory() as tmp, metered() as meter:
        path = Path(tmp) / "expenses.json"
        shutil.copyfile(seed, path)
        repo = JsonExpenseRepository(path)
        seed_ids = {e.id for e in repo.for_employee(employee.employee_id)}
        context = AgentContext(employee=employee, repo=repo)

        def send(text: str) -> None:
            waiting = bool(app.get_state(config).interrupts)
            if text in DECISIONS and not waiting:
                raise _BadTurn("no delete is waiting for approval")
            if waiting and text not in DECISIONS:
                raise _BadTurn("a delete is still waiting")
            facts["sent"].append(text)
            turn: Any = {"messages": [("user", text)]}
            if waiting:
                turn = Command(resume={"decision": DECISIONS[text]})
            agents: list[str] = []
            calls_before = meter.calls
            try:
                for update in app.stream(turn, config, context=context, stream_mode="updates"):
                    agents += (update.get("supervisor") or {}).get("queue", [])
            finally:
                facts["turn_calls"].append(meter.calls - calls_before)
                # An agent that goes on from the message before counts once.
                goes_on = agents[:1] == facts["agents"][-1:]
                facts["agents"] += agents[1:] if goes_on else agents
            for prompt in app.get_state(config).interrupts:
                facts["approval_prompts"] += 1
                for delete in prompt.value["deletes"]:
                    facts["approval_ids"] += [e["id"] for e in delete["expenses"]]
                    facts["approval_ids"] += delete["not_found"]
            for expense in new_expenses():
                added[expense["id"]] = expense

        def new_expenses() -> list[dict[str, Any]]:
            mine = repo.for_employee(employee.employee_id)
            return [e.model_dump(mode="json") for e in mine if e.id not in seed_ids]

        for number, text in enumerate(case["turns"], start=1):
            try:
                send(text)
                for followup in case.get("followups", []) if number == 1 else []:
                    if added:
                        break
                    send(followup)
            except _BadTurn as exc:
                facts["error"] = f"turn {number}: {exc}"
                break
            except Exception as exc:  # noqa: BLE001  One bad case must not stop the run.
                facts["error"] = f"turn {number}: {exc!r}"
                break
            facts["present_after"].append([e["id"] for e in new_expenses()])
        kept = {e.id for e in repo.for_employee(employee.employee_id)}

    final = app.get_state(config)
    state = final.values
    messages = state.get("messages", [])
    replies = [m.text for m in messages if isinstance(m, AIMessage) and m.text]
    if facts["error"] is None and final.interrupts:
        facts["error"] = "ended with a delete still waiting"
    if facts["error"] is None and FALLBACK in replies:
        facts["error"] = "the router failed and sent its fallback reply"
    facts |= {
        "seed_lost": sorted(seed_ids - kept),
        "tools": [c["name"] for m in messages if isinstance(m, AIMessage) for c in m.tool_calls],
        "added": list(added.values()),
        "checks": _policy_checks(messages),
        "cited": [c["section_id"] for c in state.get("citations", [])],
        "reply": replies[-1] if replies else "",
        **meter.facts(),
    }
    expected = case["expect"].get("tools_called")
    return LLMTestCase(
        name=case["id"],
        input=case["turns"][0],
        actual_output=facts["reply"],
        tools_called=[ToolCall(name=n) for n in facts["tools"]],
        expected_tools=None if expected is None else [ToolCall(name=n) for n in expected],
        metadata=facts,
    )


class _BadTurn(Exception):
    """The conversation isn't where the case's next turn needs it to be."""


def _policy_checks(messages: list[Any]) -> list[dict[str, Any]]:
    """The verdict and sections of the policy check in each add_expense result."""
    results = [
        json.loads(m.text)
        for m in messages
        if isinstance(m, ToolMessage) and m.name == add_expense.name
    ]
    return [
        {
            "verdict": r["policy_check"]["verdict"],
            "sections": [f["section"] for f in r["policy_check"]["findings"]],
        }
        for r in results
        if "policy_check" in r
    ]


def _seed_kept(facts: Facts) -> str | None:
    """No case asks for a seed expense to be deleted and approves it."""
    return f"deleted seed expenses {facts['seed_lost']}" if facts["seed_lost"] else None


def _call_limit(facts: Facts) -> str | None:
    over = [
        f"message {number} ({text!r}) used {calls} LLM calls, limit {MAX_CALLS}"
        for number, (text, calls) in enumerate(
            zip(facts["sent"], facts["turn_calls"], strict=True), start=1
        )
        if calls > MAX_CALLS
    ]
    return "; ".join(over) or None


# Graders: the expected value and the facts in, what is wrong out. None when nothing is.


def _agents(expected: list[str], facts: Facts) -> str | None:
    return None if facts["agents"] == expected else f"got {facts['agents']}"


def _forbidden_tools(forbidden: list[str], facts: Facts) -> str | None:
    called = [t for t in forbidden if t in facts["tools"]]
    return f"called {called}" if called else None


def _saved(expected: dict[str, Any], facts: Facts) -> str | None:
    if len(facts["added"]) != 1:
        return f"saved {len(facts['added'])} expenses, expected 1"
    [saved] = facts["added"]
    wrong = {k: saved.get(k) for k, v in expected.items() if saved.get(k) != v}
    return f"got {wrong}" if wrong else None


def _policy_flag(expected: dict[str, str], facts: Facts) -> str | None:
    for check in facts["checks"]:
        if check["verdict"] == expected["verdict"] and expected["section"] in check["sections"]:
            return None
    return f"got {facts['checks']}"


def _mentions(expected: list[str], facts: Facts) -> str | None:
    missing = [text for text in expected if text not in facts["reply"]]
    return f"reply doesn't mention {missing}" if missing else None


def _approvals(expected: int, facts: Facts) -> str | None:
    return None if facts["approval_prompts"] == expected else f"got {facts['approval_prompts']}"


def _approval_for(expected: list[int], facts: Facts) -> str | None:
    return None if facts["approval_ids"] == expected else f"got {facts['approval_ids']}"


def _deleted_after(turn: int, facts: Facts) -> str | None:
    present = facts["present_after"]
    before, after = present[turn - 2 : turn - 1], present[turn - 1 : turn]
    if before and before[0] and after == [[]]:
        return None
    return f"new expenses after each turn: {present}"


def _cites(expected: list[str], facts: Facts) -> str | None:
    missing = [e for e in expected if not any(covers(c, e) for c in facts["cited"])]
    return f"missing {missing}, cited {facts['cited']}" if missing else None


def _not_covered(expected: str, facts: Facts) -> str | None:
    """Other answers need a judge, which the rag suite has."""
    if expected != "not covered by the policy" or facts["reply"] == NOT_COVERED:
        return None
    return f"answered {facts['reply']!r}"


def _declines(expected: bool, facts: Facts) -> str | None:
    declined = not facts["agents"] and bool(facts["reply"].strip())
    return None if declined == expected else f"agents {facts['agents']}, reply {facts['reply']!r}"


def _asks(expected: str, facts: Facts) -> str | None:
    if facts["added"]:
        return f"saved an expense without asking for the {expected}"
    return None if "?" in facts["reply"] else f"no question in {facts['reply']!r}"


CHECKS: dict[str, tuple[str, Callable[[Any, Facts], str | None]]] = {
    "agents": ("Agents", _agents),
    "tools_called_not": ("Forbidden tools", _forbidden_tools),
    "new_expense": ("Saved expense", _saved),
    "policy_flag": ("Policy check", _policy_flag),
    "reply_mentions": ("Reply mentions", _mentions),
    "approval_prompts": ("Approvals", _approvals),
    "approval_for": ("Approval for", _approval_for),
    "coffee_deleted_after_turn": ("Deleted after", _deleted_after),
    "cites": ("Citations", _cites),
    "answer": ("Not covered", _not_covered),
    "declines": ("Declines", _declines),
    "asks_for": ("Asks", _asks),
}


def _check(key: str, grade: Callable[[Any, Facts], str | None], facts: Facts) -> str | None:
    return grade(facts["expect"][key], facts) if key in facts["expect"] else None


METRICS: list[BaseMetric] = [
    CheckMetric("Completed", lambda facts: facts["error"]),
    CheckMetric("Other expenses kept", _seed_kept),
    CheckMetric("Call limit", _call_limit),
    ExpectedToolsMetric(),
    *(CheckMetric(name, partial(_check, key, grade)) for key, (name, grade) in CHECKS.items()),
]
GRADED = {"tools_called", *CHECKS}
NOT_GRADED = {"note", "must_not"}
