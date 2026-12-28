"""Terminal client: streams replies, shows routing and tool steps, asks for delete approval.

It keeps expenses in the JSON file and conversations in memory, even when DATABASE_URL is set:
it runs the graph sync, and the Postgres checkpointer is async only.

Run with `python -m expense_compliance.cli`.
"""

import json
import sys
import uuid
from collections.abc import Callable
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from openinference.instrumentation import using_session

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.conversations.events import stream_events
from expense_compliance.core.config import get_settings
from expense_compliance.core.observability import setup_tracing
from expense_compliance.expenses.repository import JsonExpenseRepository
from expense_compliance.orchestration.supervisor import App
from expense_compliance.wiring import build_from_settings, seed_if_missing

APPROVE = {"approve", "a", "yes", "y"}
REJECT = {"reject", "r", "no", "n"}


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
    speaking = None  # The id of the reply being printed.
    for name, payload in stream_events(app, run_input, config, context):
        if name == "token":
            if payload["id"] != speaking:
                if speaking:
                    print()
                print("assistant: ", end="", flush=True)
                speaking = payload["id"]
            print(payload["text"], end="", flush=True)
            continue
        if speaking:
            print()
            speaking = None
        if name == "route":
            print(f"   route: {payload['agents']}")
        elif name == "tool_call":
            print(f"   tool: {payload['name']} {payload['args']}")
        elif name == "tool_result":
            content = payload["content"]
            print(f"   result: {content if isinstance(content, str) else json.dumps(content)}")
        elif name == "citations":
            for citation in payload["citations"]:
                print(f"   cited: {describe_citation(citation)}")
        elif name == "interrupt":
            paused = payload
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
        tracing = setup_tracing(settings)
        repo = JsonExpenseRepository(settings.expenses_file)
        app, context = build_from_settings(settings, InMemorySaver(), repo)
    except (RuntimeError, LookupError) as exc:
        sys.exit(f"Setup error: {exc}")

    if seed_if_missing(settings.expenses_file):
        print(f"   Created {settings.expenses_file} from the seed data.")
    employee = context.employee
    config = new_conversation()

    print(f"Plyvant expense assistant, for {employee.name} ({employee.employee_id}).")
    print("Type 'new' for a fresh conversation, 'quit' to exit.")
    if tracing:
        print(
            f"   Tracing to {'Arize AX' if settings.arize_api_key else settings.phoenix_endpoint}"
        )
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
