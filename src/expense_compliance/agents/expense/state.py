"""Expense agent state, run context and approval decision."""

from dataclasses import dataclass
from typing import Annotated, Literal, NotRequired, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel

from expense_compliance.approvals.store import ApprovalLog
from expense_compliance.employees.models import Employee
from expense_compliance.expenses.repository import ExpenseRepository


class ExpenseState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    # Sections cited by policy checks this turn: section_id, title and text. Shared with the
    # supervisor, which clears it before each agent runs.
    citations: NotRequired[list[dict[str, str]]]


@dataclass(frozen=True)
class AgentContext:
    """Who the agent acts for. The caller sets it on every run, including resumes."""

    employee: Employee
    repo: ExpenseRepository
    approvals: ApprovalLog | None = None  # None keeps no audit trail, as in the terminal client.


class ApprovalDecision(BaseModel):
    """The resume value for a paused delete."""

    decision: Literal["approve", "reject"]
    reason: str | None = None
