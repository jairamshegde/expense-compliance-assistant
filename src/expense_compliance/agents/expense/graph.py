"""Expense agent: an assistant node, and a tool node that asks for approval before deletes."""

import datetime as dt
import json
import logging
from functools import partial
from typing import Any

from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
)
from langchain_core.runnables import Runnable
from langgraph.config import get_config
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import ValidationError

from expense_compliance.agents.expense.prompts import system_prompt
from expense_compliance.agents.expense.state import AgentContext, ApprovalDecision, ExpenseState
from expense_compliance.agents.expense.tools import (
    EXPENSE_TOOLS,
    ToolContext,
    add_expense,
    delete_expenses,
    describe_validation_error,
    public_record,
)
from expense_compliance.expenses.service import ExpenseService

logger = logging.getLogger(__name__)

NEEDS_APPROVAL = {delete_expenses.name}
TOOL_FAILED = (
    "This didn't work because of a technical problem. Tell the user it wasn't done. "
    "Do not call the tool again for this request."
)
TOOLS_BY_NAME = {t.name: t for t in EXPENSE_TOOLS}

ExpenseGraph = CompiledStateGraph[ExpenseState, AgentContext, ExpenseState, ExpenseState]


def build_expense_graph(llm: BaseChatModel) -> ExpenseGraph:
    """Compiled without a checkpointer: the outermost graph owns it."""
    builder = StateGraph(ExpenseState, context_schema=AgentContext)
    builder.add_node("assistant", partial(_assistant, llm.bind_tools(EXPENSE_TOOLS)))
    builder.add_node("tools", _tools)
    builder.add_edge(START, "assistant")
    builder.add_conditional_edges("assistant", _next, ["tools", END])
    builder.add_edge("tools", "assistant")
    return builder.compile()


def _assistant(
    model: Runnable[LanguageModelInput, BaseMessage],
    state: ExpenseState,
    runtime: Runtime[AgentContext],
) -> dict[str, Any]:
    prompt = SystemMessage(system_prompt(runtime.context.employee, dt.date.today()))
    return {"messages": [model.invoke([prompt, *state["messages"]])]}


def _tools(state: ExpenseState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    calls = _tool_calls(state)
    risky = [c for c in calls if c["name"] in NEEDS_APPROVAL]
    # The node re-runs from here on resume, so the pause comes before any side effect.
    decision = None
    if risky:
        deletes = _pending_deletes(risky, runtime.context)
        decision = _ask_approval(deletes)
        # Before the delete: a decision that can't be recorded deletes nothing.
        _record(deletes, decision, get_config()["configurable"]["thread_id"], runtime.context)
    employee = runtime.context.employee
    ctx = ToolContext(
        employee_id=employee.employee_id,
        home_city=employee.home_city,
        expenses=ExpenseService(runtime.context.repo),
        today=dt.date.today(),
    )
    messages = [_run(call, ctx, decision) for call in calls]
    update: dict[str, Any] = {"messages": messages}
    citations = _check_citations(state.get("citations", []), messages)
    if citations != state.get("citations", []):
        update["citations"] = citations
    return update


def _check_citations(
    citations: list[dict[str, str]], messages: list[ToolMessage]
) -> list[dict[str, str]]:
    """Adds the sections cited by add_expense policy checks, each section once."""
    cited = list(citations)
    seen = {c["section_id"] for c in cited}
    for message in messages:
        if message.name != add_expense.name:
            continue
        result = json.loads(message.text)
        for finding in result.get("policy_check", {}).get("findings", []):
            if finding["section"] not in seen:
                seen.add(finding["section"])
                cited.append(
                    {
                        "section_id": finding["section"],
                        "title": finding["title"],
                        "text": finding["text"],
                    }
                )
    return cited


def _tool_calls(state: ExpenseState) -> list[ToolCall]:
    last = state["messages"][-1]
    return last.tool_calls if isinstance(last, AIMessage) else []


def _next(state: ExpenseState) -> str:
    return "tools" if _tool_calls(state) else END


def _pending_deletes(calls: list[ToolCall], context: AgentContext) -> list[dict[str, Any]]:
    expenses = ExpenseService(context.repo).find(context.employee.employee_id)
    mine = {e.id: e for e in expenses}
    deletes = []
    for call in calls:
        raw = call["args"].get("expense_ids")
        ids = [i for i in raw if isinstance(i, int)] if isinstance(raw, list) else []
        deletes.append(
            {
                "tool_call_id": call["id"],
                "expenses": [public_record(mine[i]) for i in ids if i in mine],
                "not_found": [i for i in ids if i not in mine],
            }
        )
    return deletes


def _ask_approval(deletes: list[dict[str, Any]]) -> ApprovalDecision:
    answer = interrupt({"deletes": deletes})
    try:
        return ApprovalDecision.model_validate(answer)
    except ValidationError:
        return ApprovalDecision(decision="reject")  # Anything unclear keeps the expenses.


def _record(
    deletes: list[dict[str, Any]],
    decision: ApprovalDecision,
    thread_id: str,
    context: AgentContext,
) -> None:
    """One audit row per delete call. The first decision stays if the node runs again."""
    if context.approvals is None:
        return
    for delete in deletes:
        context.approvals.record(
            context.employee.employee_id,
            thread_id,
            delete["tool_call_id"],
            decision.decision,
            decision.reason,
            sorted([e["id"] for e in delete["expenses"]] + delete["not_found"]),
            delete["expenses"],
        )


def _run(call: ToolCall, ctx: ToolContext, decision: ApprovalDecision | None) -> ToolMessage:
    name = call["name"]
    if name in NEEDS_APPROVAL and (decision is None or decision.decision != "approve"):
        return ToolMessage(_rejection(decision), tool_call_id=call["id"], name=name)
    tool = TOOLS_BY_NAME.get(name)
    if tool is None:
        result: Any = {"error": f"Unknown tool {name}. Use one of: {', '.join(TOOLS_BY_NAME)}."}
    else:
        try:
            # ctx comes last, so a ctx sent by the model is always replaced.
            result = tool.invoke({**call["args"], "ctx": ctx})
        except ValidationError as exc:
            result = {"error": describe_validation_error(exc)}
        except Exception:
            # The details go to the log only: the model could repeat them to the user.
            logger.exception("Tool %s failed", name)
            result = {"error": TOOL_FAILED}
    return ToolMessage(json.dumps(result), tool_call_id=call["id"], name=name)


def _rejection(decision: ApprovalDecision | None) -> str:
    text = "The user rejected this deletion. The expenses were kept. Do not retry this deletion."
    if decision and decision.reason:
        text += f' Their reason: "{decision.reason}". Respond to it.'
    return text
