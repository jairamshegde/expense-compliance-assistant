"""Supervisor: the router plans which agents to visit; code visits them in order."""

import logging
from collections.abc import Callable, Sequence
from dataclasses import asdict
from functools import partial
from typing import Annotated, Any, NotRequired, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from openai import APIError

from expense_compliance.agents.expense.graph import build_expense_graph
from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.agents.policy.workflow import PolicyReply
from expense_compliance.orchestration.router import Router, decide

logger = logging.getLogger(__name__)

FALLBACK = "Sorry, I didn't catch that. Want to log an expense or check what you've spent?"
BUILT_AGENTS = ("expense_agent", "policy_agent")
NOT_AVAILABLE = {
    "insights_agent": "Spending trends and comparisons aren't available yet.",
    "report_agent": "Writing reports isn't available yet.",
}


class SupervisorState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    last_agent: NotRequired[str]  # Who wrote the last reply. Set by code.
    queue: NotRequired[list[str]]  # Agents still to visit for this message.
    # Sections cited by the policy agent's latest reply: section_id, title and text.
    citations: NotRequired[list[dict[str, str]]]


App = CompiledStateGraph[SupervisorState, AgentContext, SupervisorState, SupervisorState]
PolicyAnswerer = Callable[[Sequence[AnyMessage]], PolicyReply]


def build_app(
    agent_llm: BaseChatModel,
    router: Router,
    checkpointer: BaseCheckpointSaver[Any] | None,
    policy: PolicyAnswerer,
) -> App:
    """The outermost graph, and the only one with a checkpointer."""
    builder = StateGraph(SupervisorState, context_schema=AgentContext)
    builder.add_node("supervisor", partial(_supervisor, router), destinations=("dispatch", END))
    builder.add_node("dispatch", _dispatch, destinations=(*BUILT_AGENTS, "dispatch", END))
    builder.add_node("expense_agent", build_expense_graph(agent_llm))
    builder.add_node("policy_agent", partial(_policy_agent, policy))
    builder.add_edge(START, "supervisor")
    builder.add_edge("expense_agent", "dispatch")
    builder.add_edge("policy_agent", "dispatch")
    return builder.compile(checkpointer=checkpointer)


def _supervisor(router: Router, state: SupervisorState) -> Command[Any]:
    try:
        route = decide(router, state["messages"], state.get("last_agent"))
    except APIError:
        raise  # The provider failed. Asking the user to rephrase would not help.
    except Exception:
        logger.exception("Router failed; replying with the fallback")
        return _reply(FALLBACK)
    agents = list(dict.fromkeys(route.agents))
    if agents:
        return Command(update={"queue": agents}, goto="dispatch")
    return _reply(route.reply.strip() or FALLBACK)


def _dispatch(state: SupervisorState) -> Command[Any]:
    queue = state.get("queue", [])
    if not queue:
        return Command(goto=END)
    agent, rest = queue[0], queue[1:]
    if agent in BUILT_AGENTS:
        # Citations belong to one reply, so an agent starts with none.
        return Command(update={"queue": rest, "last_agent": agent, "citations": []}, goto=agent)
    # A fixed reply is not an agent's reply, so last_agent stays as it was.
    return Command(
        update={"queue": rest, "messages": [AIMessage(NOT_AVAILABLE[agent])]}, goto="dispatch"
    )


def _policy_agent(policy: PolicyAnswerer, state: SupervisorState) -> dict[str, Any]:
    reply = policy(state["messages"])
    return {
        "messages": [AIMessage(reply.text)],
        "citations": [asdict(c) for c in reply.citations],
    }


def _reply(text: str) -> Command[Any]:
    update = {"messages": [AIMessage(text)], "last_agent": "supervisor", "citations": []}
    return Command(update=update, goto=END)
