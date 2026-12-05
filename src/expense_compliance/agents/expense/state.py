"""Expense agent state, run context and approval decision."""

from dataclasses import dataclass
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel

from expense_compliance.db.expenses import ExpenseRepository
from expense_compliance.models import Employee


class ExpenseState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


@dataclass(frozen=True)
class AgentContext:
    """Who the agent acts for. The caller sets it on every run, including resumes."""

    employee: Employee
    repo: ExpenseRepository


class ApprovalDecision(BaseModel):
    """The resume value for a paused delete."""

    decision: Literal["approve", "reject"]
    reason: str | None = None
