"""Terminal client: streams replies, shows routing and tool steps, asks for delete approval.

Run with `python -m expense_compliance.cli`.
"""

import shutil
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from openinference.instrumentation import using_session

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.agents.policy.factory import build_policy_agent
from expense_compliance.config import DATA_DIR, get_settings
from expense_compliance.db.employees import get_employee
from expense_compliance.db.expenses import JsonExpenseRepository
from expense_compliance.llm import make_chat_model
from expense_compliance.observability import setup_tracing
from expense_compliance.orchestration.router import make_router
from expense_compliance.orchestration.supervisor import App, build_app

SEED_FILE = DATA_DIR / "seed" / "team_expenses.json"
APPROVE = {"approve", "a", "yes", "y"}
REJECT = {"reject", "r", "no", "n"}


def seed_if_missing(path: Path, seed: Path = SEED_FILE) -> bool:
    """Start a new store from the team seed data. Returns True if it copied the seed."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(seed, path)
    return True


def describe(expense: dict[str, Any]) -> str:
    return (
        f"#{expense['id']}: {expense['amount']:.2f} for {expense['description']} "
        f"({expense['category']}) on {expense['date']}"
    )


def describe_citation(citation: dict[str, str]) -> str:
    return f"§{citation['section_id']} {citation['title']}"


def ask_decision(ask: Callable[[str], str] = input) -> dict[str, Any]:
    """Ask until the answer is approve or reject. A reject may carry a reason."""
    while True:
        answer = ask("      approve / reject: ").strip().lower()
        if answer in APPROVE:
            return {"decision": "approve"}
        if answer in REJECT:
            reason = ask("      Reason (optional): ").strip()
            return {"decision": "reject", "reason": reason or None}
        print("      Please type approve or reject.")


def show_approval_request(request: dict[str, Any]) -> None:
    print("   Approval needed to delete:")
    for delete in request["deletes"]:
        for expense in delete["expenses"]:
            print(f"      {describe(expense)}")
        for missing in delete["not_found"]:
            print(f"      #{missing}: not found")


def stream_run(app: App, run_input: Any, config: Any, context: AgentContext) -> Any:
    """Run until the graph ends or pauses. Returns the pause payload, or None."""
    paused = None
    speaking = False
    events = app.stream(
        run_input,
        config,
        context=context,
        stream_mode=["updates", "messages"],
        subgraphs=True,
    )
    for event in events:
        # With subgraphs and two modes, each event is (namespace, mode, data).
        _namespace, mode, data = cast(tuple[Any, str, Any], event)
        if mode == "messages":
            chunk, metadata = data
            if metadata.get("langgraph_node") == "assistant" and chunk.text:
                if not speaking:
                    print("assistant: ", end="", flush=True)
                    speaking = True
                print(chunk.text, end="", flush=True)
            continue
        if speaking:
            print()
            speaking = False
        for node, update in data.items():
            if node == "__interrupt__":
                paused = update[0].value
            elif not update:
                continue
            elif node == "supervisor":
                if update.get("queue"):
                    print(f"   route: {update['queue']}")
                for message in update.get("messages", []):
                    print(f"assistant: {message.text}")
            elif node == "dispatch":
                for message in update.get("messages", []):
                    print(f"assistant: {message.text}")
            elif node == "policy_agent":
                for message in update["messages"]:
                    print(f"assistant: {message.text}")
                for citation in update["citations"]:
                    print(f"   cited: {describe_citation(citation)}")
            elif node == "expense_agent":
                for citation in update.get("citations", []):
                    print(f"   cited: {describe_citation(citation)}")
            elif node == "assistant":
                last = update["messages"][-1]
                if isinstance(last, AIMessage):
                    for call in last.tool_calls:
                        print(f"   tool: {call['name']} {call['args']}")
            elif node == "tools":
                for message in update["messages"]:
                    print(f"   result: {message.content}")
    if speaking:
        print()
    return paused


def chat_turn(app: App, text: str, config: Any, context: AgentContext) -> None:
    # Groups a conversation's traces in Phoenix. Does nothing when tracing is off.
    with using_session(config["configurable"]["thread_id"]):
        paused = stream_run(app, {"messages": [HumanMessage(text)]}, config, context)
        while paused:
            show_approval_request(paused)
            paused = stream_run(app, Command(resume=ask_decision()), config, context)


def new_conversation() -> Any:
    return {"configurable": {"thread_id": str(uuid.uuid4())}}


def main() -> None:
    try:
        settings = get_settings()
        employee = get_employee(settings.current_employee_id)
        agent_llm = make_chat_model(settings)
        # Structured output: DeepSeek runs with thinking off for the router and policy answers.
        structured_llm = make_chat_model(settings, for_routing=True)
        router = make_router(structured_llm)
        tracing = setup_tracing(settings)
        policy = build_policy_agent(settings, structured_llm)
    except (RuntimeError, LookupError) as exc:
        sys.exit(f"Setup error: {exc}")

    if seed_if_missing(settings.expenses_file):
        print(f"   Created {settings.expenses_file} from the seed data.")
    context = AgentContext(employee=employee, repo=JsonExpenseRepository(settings.expenses_file))
    app = build_app(agent_llm, router, InMemorySaver(), policy)
    config = new_conversation()

    print(f"Halden & Co expense assistant, for {employee.name} ({employee.employee_id}).")
    print("Type 'new' for a fresh conversation, 'quit' to exit.")
    if tracing:
        print(f"   Tracing to {settings.phoenix_endpoint}")
    print(f"   Policy answers from: {settings.policy_context}")
    while True:
        try:
            text = input("\nyou: ").strip()
        except (KeyboardInterrupt, EOFError):
            print()
            break
        if not text:
            continue
        if text.lower() in {"quit", "exit"}:
            break
        if text.lower() == "new":
            config = new_conversation()
            print("   New conversation. Your expenses are still saved.")
            continue
        try:
            chat_turn(app, text, config, context)
        except Exception as exc:  # noqa: BLE001  Top level: keep the session alive.
            print(f"   Something went wrong: {type(exc).__name__}: {exc}")
            print("   Type 'new' to start a fresh conversation if this repeats.")


if __name__ == "__main__":
    main()
