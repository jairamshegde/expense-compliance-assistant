"""Router: one structured LLM call that plans which agents handle a message."""

from collections.abc import Sequence
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langchain_core.runnables import Runnable
from pydantic import BaseModel, Field

AgentName = Literal["expense_agent", "policy_agent", "insights_agent", "report_agent"]

Router = Runnable[LanguageModelInput, Any]


class Route(BaseModel):
    agents: list[AgentName] = Field(
        description="Specialists for the message, in the order asked. Empty if none fits."
    )
    reply: str = Field(
        description="Only when agents is empty: one or two short, polite sentences "
        "to the user. Otherwise an empty string."
    )


ROUTING_RULES = """You route messages for Plyvant's employee expense assistant.
You never answer requests yourself. You pick which specialist handles the message.

- expense_agent: add, list, a single total, or delete expenses.
- policy_agent: what the expense policy allows, limits, which approvals an expense needs,
  whether something is reimbursable, the rules for booking travel and submitting claims, and
  whether an expense already recorded is within policy.
- insights_agent: comparisons between periods, trends, unusual spending.
- report_agent: writing a summary or report.

Return no specialists for:
- Greetings and thanks with no request. Reply warmly in one short sentence and invite a request,
  for example "Hi! Want to log an expense or check what you've spent?"
- Making a booking, weather, and anything else unrelated to expenses. Say briefly that you
  can't help with that, then name one thing you can do.
- Approving expenses (a manager's job) and changing the policy (Finance's job).
  Say briefly who can do it.
- Expenses that another employee made. Say you can only help with the user's own. A person named
  in an expense, such as a client at a dinner or who a gift was for, doesn't make it theirs:
  the user's own expenses often name other people."""

HISTORY_LINES = 6


def make_router(llm: BaseChatModel) -> Router:
    return llm.with_structured_output(Route)


def conversation_view(messages: Sequence[AnyMessage], last_agent: str | None) -> str:
    """The latest message, the recent conversation, and who wrote the last reply."""
    lines = []
    for m in messages[:-1]:
        if isinstance(m, HumanMessage):
            lines.append(f"User: {m.text}")
        elif isinstance(m, AIMessage) and m.text and not m.tool_calls:
            lines.append(f"Assistant: {m.text}")
    earlier = "\n".join(lines[-HISTORY_LINES:]) or "(nothing yet)"
    return (
        f"Conversation so far:\n{earlier}\n\n"
        f"The assistant's last reply was written by: {last_agent or 'nobody yet'}\n\n"
        f"Latest user message:\n{messages[-1].text}"
    )


def decide(router: Router, messages: Sequence[AnyMessage], last_agent: str | None) -> Route:
    result = router.invoke(
        [SystemMessage(ROUTING_RULES), HumanMessage(conversation_view(messages, last_agent))]
    )
    return Route.model_validate(result)
