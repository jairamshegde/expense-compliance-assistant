"""Compare the router design with the subagents-as-tools design. Calls the real LLM.

    python -m experiments.subagents_as_tools.eval

Both designs run the same routing cases and the same simple add, with one run each.
"""

import tempfile
import uuid
from pathlib import Path
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from evals.run import Case, case_messages, check_case, load_routing_cases, passes
from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.cli import seed_if_missing
from expense_compliance.core.config import get_settings
from expense_compliance.core.llm import make_chat_model
from expense_compliance.employees.repository import get_employee
from expense_compliance.expenses.repository import JsonExpenseRepository
from expense_compliance.orchestration import supervisor as router_design
from expense_compliance.orchestration.router import Router, make_router
from experiments.subagents_as_tools import graph as tools_design

MAX_STEPS = 4
SIMPLE_ADD = "Add 18 for lunch today"

# Plausible results, so the supervisor carries on as if each specialist did its job.
FAKE_RESULTS = {
    "expense_agent": "Done. Expense #999 recorded.",
    "policy_agent": "That's within policy (section 4.2).",
    "insights_agent": "September 1,240, October 1,610 (+30%), mostly travel.",
    "report_agent": "Report written to reports/october.md.",
}


def first_call(model: tools_design.Supervisor, case: Case) -> tuple[list[str], str]:
    """The supervisor's first decision only."""
    ai = tools_design.supervise(model, case_messages(case))
    calls = ai.tool_calls if isinstance(ai, AIMessage) else []
    return [c["name"] for c in calls], ai.text


def run_path(model: tools_design.Supervisor, case: Case, max_steps: int) -> tuple[list[str], str]:
    """Every specialist the supervisor calls, with fake results, until it replies.
    Hitting the step limit returns no reply, which fails the case."""
    messages = case_messages(case)
    path: list[str] = []
    for _ in range(max_steps):
        ai = tools_design.supervise(model, messages)
        messages.append(ai)  # type: ignore[arg-type]
        calls = ai.tool_calls if isinstance(ai, AIMessage) else []
        if not calls:
            return list(dict.fromkeys(path)), ai.text
        for c in calls:
            path.append(c["name"])
            result = FAKE_RESULTS.get(c["name"], "Unknown tool.")
            messages.append(ToolMessage(result, tool_call_id=c["id"], name=c["name"]))
    return list(dict.fromkeys(path)), ""


def score_tools(model: tools_design.Supervisor, case: Case, path: bool) -> bool:
    try:
        agents, reply = run_path(model, case, MAX_STEPS) if path else first_call(model, case)
    except Exception:  # noqa: BLE001  A failed call is a failed case.
        return False
    return passes(case, agents, reply)


class CallCounter(BaseCallbackHandler):
    def __init__(self) -> None:
        self.calls = 0

    def on_chat_model_start(self, serialized: Any, messages: Any, **kwargs: Any) -> None:
        self.calls += 1


def simple_add(app: Any, context: AgentContext) -> dict[str, Any]:
    """Run one add end to end and see what reaches the user."""
    counter = CallCounter()
    config: Any = {"configurable": {"thread_id": str(uuid.uuid4())}, "callbacks": [counter]}
    out = app.invoke(
        {"messages": [{"role": "user", "content": SIMPLE_ADD}]}, config, context=context
    )
    final = out["messages"][-1].text
    from_tool = [
        m.text for m in out["messages"] if isinstance(m, ToolMessage) and m.name == "expense_agent"
    ]
    # In the router design the expense agent's reply is the reply the user sees.
    specialist = from_tool[-1] if from_tool else final
    city = context.employee.home_city
    if city not in specialist:
        city_kept = "agent did not name it"
    else:
        city_kept = "yes" if city in final else "no"
    return {
        "llm_calls": counter.calls,
        "specialist": specialist,
        "final": final,
        "verbatim": specialist.strip() == final.strip(),
        "city_kept": city_kept,
    }


def main() -> None:
    settings = get_settings()
    employee = get_employee(settings.current_employee_id)
    agent_llm = make_chat_model(settings)
    router: Router = make_router(make_chat_model(settings, for_routing=True))
    model = tools_design.supervisor_model(agent_llm)
    cases = load_routing_cases("dev")
    multi = {c["id"] for c in cases if c.get("history")}

    print(f"{settings.llm_provider} / {settings.model}, {len(cases)} cases, one run\n")
    results: dict[str, dict[str, bool]] = {"router": {}, "first": {}, "path": {}}
    for case in cases:
        results["router"][case["id"]] = check_case(router, case)["passed"]
        results["first"][case["id"]] = score_tools(model, case, path=False)
        results["path"][case["id"]] = score_tools(model, case, path=True)
        marks = "  ".join(
            f"{name}:{'PASS' if results[name][case['id']] else 'FAIL'}" for name in results
        )
        print(f"{case['id']:<9} {marks}  {case['message']!r}")

    with tempfile.TemporaryDirectory() as tmp:
        adds = {}
        for name, app in {
            "router": router_design.build_app(agent_llm, router, InMemorySaver()),
            "tools": tools_design.build_app(agent_llm, InMemorySaver()),
        }.items():
            path = Path(tmp) / f"{name}.json"
            seed_if_missing(path)
            adds[name] = simple_add(app, AgentContext(employee, JsonExpenseRepository(path)))

    def score(name: str, only: set[str] | None = None) -> str:
        picked = [ok for cid, ok in results[name].items() if only is None or cid in only]
        return f"{sum(picked)}/{len(picked)}"

    def wording(add: dict[str, Any]) -> str:
        return f"{'verbatim' if add['verbatim'] else 'reworded'}, city kept: {add['city_kept']}"

    rows = [
        (
            "LLM calls for a simple add",
            str(adds["router"]["llm_calls"]),
            str(adds["tools"]["llm_calls"]),
        ),
        (
            "Routing eval",
            score("router"),
            f"{score('first')} first call, {score('path')} full path",
        ),
        (
            "Follow-ups (multi-turn cases)",
            score("router", multi),
            f"{score('first', multi)} first call, {score('path', multi)} full path",
        ),
        ("Specialist's wording", wording(adds["router"]), wording(adds["tools"])),
    ]
    print("\n| | Router + subgraphs | Subagents as tools |\n| --- | --- | --- |")
    for label, a, b in rows:
        print(f"| {label} | {a} | {b} |")
    print(f"\nFull path: fake specialist results, step limit {MAX_STEPS}.")
    for name, add in adds.items():
        print(
            f"\n{name}, simple add:\n  specialist: {add['specialist']}\n  user sees:  {add['final']}"
        )


if __name__ == "__main__":
    main()
