"""The terminal client prints the shared stream events."""

from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from expense_compliance.cli import stream_run
from tests.integration.test_supervisor import App, ScriptedRouter, plan

DINNER = {
    "amount": 72,
    "category": "meals",
    "description": "dinner",
    "meal": "dinner",
    "has_receipt": True,
    "working_late": False,
}


def call(args: dict[str, object]) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": "add_expense", "args": args, "id": "c1"}])


def test_terminal_client_prints_the_same_events(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = App(
        tmp_path,
        ScriptedRouter(plan("policy_agent", "expense_agent")),
        [call(DINNER), AIMessage("Saved the dinner.")],
    )

    paused = stream_run(app.app, {"messages": [HumanMessage("Add it")]}, app.config, app.context)

    lines = capsys.readouterr().out.splitlines()
    assert paused is None
    assert lines[0] == "   route: ['policy_agent', 'expense_agent']"
    assert lines[1] == "assistant: Dinner is limited to 60."
    assert lines[2] == "   cited: §3.1 Meal limits"
    assert lines[3].startswith("   tool: add_expense {")
    assert lines[4].startswith('   result: {"added": {')
    assert lines[5] == "assistant: Saved the dinner."
    assert lines[6].startswith("   cited: §3.4 ")
