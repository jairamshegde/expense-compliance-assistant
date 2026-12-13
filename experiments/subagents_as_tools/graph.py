"""Supervisor in which an LLM calls each specialist as a tool, reads the result and writes the
reply itself. Compared with the package's router design in
docs/adr/0001-supervisor-router-over-subgraphs.md.
"""

from functools import partial
from typing import Annotated, Any, TypedDict

from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
)
from langchain_core.runnables import Runnable
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from expense_compliance.agents.expense.graph import ExpenseGraph, build_expense_graph
from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.orchestration.router import ROUTING_RULES

# The specialists that weren't built when this design was compared (ADR-0001).
NOT_AVAILABLE = {
    "policy_agent": "Policy questions aren't available yet.",
    "insights_agent": "Spending trends and comparisons aren't available yet.",
    "report_agent": "Writing reports isn't available yet.",
}

SUPERVISOR_RULES = (
    ROUTING_RULES
    + """

You hand a request to a specialist by calling its tool, then tell the user what it said.
- If the user asks for two things, call a tool for each, in the order asked.
- Pass the request in plain words, with every detail the user gave, including details from
  earlier in the conversation.
- When a tool's reply includes a question or an assumption (a city, a date, a category),
  pass it on.
- Never make up expense data. Only report what the tools return."""
)

SPECIALISTS = {
    "expense_agent": "Add, list, a single total, or delete expenses.",
    "policy_agent": "What the expense policy allows, limits, which approvals an expense needs, "
    "whether something is reimbursable, and whether an expense already recorded is within "
    "policy (it looks the expense up itself).",
    "insights_agent": "Comparisons between periods, trends, unusual spending.",
    "report_agent": "Writing a summary or report.",
}

SPECIALIST_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": f"{what} Pass the request in plain words, with every detail "
            "the user gave.",
            "parameters": {
                "type": "object",
                "properties": {"request": {"type": "string"}},
                "required": ["request"],
            },
        },
    }
    for name, what in SPECIALISTS.items()
]


class State(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


App = CompiledStateGraph[State, AgentContext, State, State]
Supervisor = Runnable[LanguageModelInput, BaseMessage]


def supervisor_model(llm: BaseChatModel) -> Supervisor:
    return llm.bind_tools(SPECIALIST_TOOLS)


def supervise(model: Supervisor, messages: list[AnyMessage]) -> BaseMessage:
    return model.invoke([SystemMessage(SUPERVISOR_RULES), *messages])


def build_app(llm: BaseChatModel, checkpointer: BaseCheckpointSaver[Any] | None) -> App:
    """The outermost graph, and the only one with a checkpointer."""
    builder = StateGraph(State, context_schema=AgentContext)
    builder.add_node("supervisor", partial(_supervisor, supervisor_model(llm)))
    builder.add_node("specialists", partial(_specialists, build_expense_graph(llm)))
    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges("supervisor", _next, ["specialists", END])
    builder.add_edge("specialists", "supervisor")
    return builder.compile(checkpointer=checkpointer)


def _supervisor(model: Supervisor, state: State) -> dict[str, Any]:
    return {"messages": [supervise(model, state["messages"])]}


def _tool_calls(state: State) -> list[ToolCall]:
    last = state["messages"][-1]
    return last.tool_calls if isinstance(last, AIMessage) else []


def _next(state: State) -> str:
    return "specialists" if _tool_calls(state) else END


def _specialists(
    expense_graph: ExpenseGraph, state: State, runtime: Runtime[AgentContext]
) -> dict[str, Any]:
    results = []
    for call in _tool_calls(state):
        name = call["name"]
        if name == "expense_agent":
            request = HumanMessage(str(call["args"].get("request", "")))
            out = expense_graph.invoke({"messages": [request]}, context=runtime.context)
            text = out["messages"][-1].text
        elif name in NOT_AVAILABLE:
            text = NOT_AVAILABLE[name]
        else:
            text = f"Unknown tool {name}. Use one of: {', '.join(SPECIALISTS)}."
        results.append(ToolMessage(text, tool_call_id=call["id"], name=name))
    return {"messages": results}
