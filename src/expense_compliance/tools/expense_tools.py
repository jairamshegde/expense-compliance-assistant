"""Expense tools.

Identity comes from `ToolContext`, an injected argument: it is not part of the schema the model
sees, so the model cannot choose whose expenses a tool reads or changes. The tool node supplies
it from the session.
"""

import datetime as dt
import functools
from collections.abc import Iterable
from typing import Annotated, Any

from langchain_core.tools import InjectedToolArg, tool
from pydantic import ValidationError

from expense_compliance.expenses.models import (
    Approver,
    Category,
    Expense,
    ExpenseDraft,
    ItemType,
    Meal,
)
from expense_compliance.expenses.repository import ExpenseRepository
from expense_compliance.expenses.rules import (
    RECEIPT_REQUIRED_FROM,
    Finding,
    check_expense,
    overall_verdict,
)
from expense_compliance.retrieval.chunking import Policy, load_policy

Result = dict[str, Any]


class ToolContext:
    """Who the tools act for. Built by code from the session, never by the model."""

    __slots__ = ("employee_id", "home_city", "repo", "today")

    def __init__(
        self, employee_id: str, home_city: str, repo: ExpenseRepository, today: dt.date
    ) -> None:
        self.employee_id = employee_id
        self.home_city = home_city
        self.repo = repo
        self.today = today


Context = Annotated[ToolContext, InjectedToolArg]


@tool
def add_expense(
    amount: float,
    category: Category,
    description: str,
    ctx: Context,
    spent_on: str | None = None,
    city: str | None = None,
    attendees: int = 1,
    has_receipt: bool | None = None,
    meal: Meal | None = None,
    has_alcohol: bool = False,
    working_late: bool | None = None,
    approved_by: Approver | None = None,
    item_type: ItemType | None = None,
) -> Result:
    """Record a new expense for the current employee.

    amount: how much was spent, a positive number in USD.
    category: the closest category. Meals or events with clients are client_entertainment.
    description: a short note, like "client dinner with Dana Price (Acme Freight)".
        Include client names and any approval the user mentions, like "(IT approved)".
    spent_on: the date in YYYY-MM-DD format. Leave empty for today.
    city: where the money was spent. Leave empty if the user didn't say; the
        employee's home city is used.
    attendees: how many people the expense covers, including the employee. Default 1.
    has_receipt: whether the user has a receipt. Required for amounts of 25 or more:
        if the user didn't say, ask them before calling this tool.
    meal: breakfast, lunch or dinner. Required when category is meals.
    has_alcohol: true if the expense includes alcohol.
    working_late: true for a dinner because the user worked late to meet a deadline.
        Required for a dinner in the employee's home city: if the user didn't say, ask.
    approved_by: who approved it, if the user says: manager, department_head, director,
        vp or it.
    item_type: only for these items: business_class_flight; equipment (a monitor, chair
        or other hardware); gift_card; gym_membership; hotel_extra (minibar, in-room
        movies, spa, hotel gym); personal_subscription (streaming, music, personal cloud
        storage); travel_penalty (traffic fine, parking ticket, airport lounge,
        self-bought seat upgrade). Leave it empty otherwise.
    For lodging, the amount is one night. For a longer stay, record each night as its
    own expense.
    """
    if category == "meals" and meal is None:
        return _error(
            "For meals, say which meal: breakfast, lunch or dinner. Ask the user if they "
            "didn't say, then call add_expense again with meal."
        )
    home_city_dinner = (
        category == "meals"
        and meal == "dinner"
        and (city or ctx.home_city).strip().casefold() == ctx.home_city.casefold()
    )
    if home_city_dinner and working_late is None and approved_by != "department_head":
        # 3.4 (b) pays a home-city dinner only when working late, and there is no update tool.
        return _error(
            "A dinner in the employee's home city is paid only when they worked late to meet "
            "a deadline. Ask the user if they did, then call add_expense again with "
            "working_late."
        )
    if has_receipt is None:
        if amount >= RECEIPT_REQUIRED_FROM:
            return _error(
                f"Receipts are required for {RECEIPT_REQUIRED_FROM} or more. Ask the user "
                "whether they have a receipt, then call add_expense again with has_receipt."
            )
        has_receipt = False
    try:
        draft = ExpenseDraft(
            employee_id=ctx.employee_id,
            amount=amount,
            category=category,
            description=description,
            date=_parse_date(spent_on, "spent_on") or ctx.today,
            city=city or ctx.home_city,
            attendees=attendees,
            has_receipt=has_receipt,
            submitted_on=ctx.today,
            meal=meal,
            has_alcohol=has_alcohol,
            working_late=bool(working_late),
            approved_by=approved_by,
            item_type=item_type,
        )
    except ValidationError as exc:
        return _error(describe_validation_error(exc))
    except ValueError as exc:
        return _error(str(exc))
    added = ctx.repo.add(draft)
    earlier = [e for e in ctx.repo.for_employee(ctx.employee_id) if e.id < added.id]
    findings = check_expense(added, ctx.home_city, earlier)
    return {"added": public_record(added), "policy_check": _policy_check(findings)}


@tool
def list_expenses(
    ctx: Context,
    category: Category | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> Result:
    """List the current employee's expenses, optionally filtered.

    category: only show this category. Leave empty for all.
    start_date, end_date: only show expenses in this range, YYYY-MM-DD, inclusive.
    """
    try:
        found = _in_range(ctx.repo.for_employee(ctx.employee_id), start_date, end_date)
    except ValueError as exc:
        return _error(str(exc))
    if category:
        found = [e for e in found if e.category == category]
    return {"expenses": [public_record(e) for e in found], "count": len(found)}


@tool
def total_expenses(
    ctx: Context, start_date: str | None = None, end_date: str | None = None
) -> Result:
    """Add up the current employee's spending per category, plus an overall total.

    start_date, end_date: only count expenses in this range, YYYY-MM-DD, inclusive.
    """
    try:
        found = _in_range(ctx.repo.for_employee(ctx.employee_id), start_date, end_date)
    except ValueError as exc:
        return _error(str(exc))
    by_category: dict[str, float] = {}
    for e in found:
        by_category[e.category] = by_category.get(e.category, 0) + e.amount
    return {
        "by_category": {k: round(v, 2) for k, v in sorted(by_category.items())},
        "total": round(sum(e.amount for e in found), 2),
        "count": len(found),
    }


@tool
def delete_expenses(expense_ids: list[int], ctx: Context) -> Result:
    """Delete some of the current employee's expenses by id. Use list_expenses first to find
    the ids. The user is asked to approve before anything is deleted.
    """
    deleted = ctx.repo.delete(ctx.employee_id, expense_ids)
    deleted_ids = {e.id for e in deleted}
    return {
        "deleted": [public_record(e) for e in deleted],
        "not_found": [i for i in expense_ids if i not in deleted_ids],
    }


EXPENSE_TOOLS = [add_expense, list_expenses, total_expenses, delete_expenses]


def _error(message: str) -> Result:
    return {"error": message}


@functools.cache
def _policy() -> Policy:
    return load_policy()


def _policy_check(findings: list[Finding]) -> Result:
    """Findings with the cited section's title and text, taken from the policy document."""
    sections = _policy().sections
    return {
        "verdict": overall_verdict(findings),
        "findings": [
            {
                "section": f.section,
                "verdict": f.verdict,
                "message": f.message,
                "title": sections[f.section].title,
                "text": sections[f.section].text,
            }
            for f in findings
        ],
    }


def public_record(expense: Expense) -> Result:
    return expense.model_dump(mode="json", exclude={"employee_id"})


def describe_validation_error(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())


def _parse_date(value: str | None, name: str) -> dt.date | None:
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{name} must be a date in YYYY-MM-DD format.") from None


def _in_range(
    expenses: Iterable[Expense], start_date: str | None, end_date: str | None
) -> list[Expense]:
    start = _parse_date(start_date, "start_date")
    end = _parse_date(end_date, "end_date")
    return [
        e for e in expenses if (start is None or e.date >= start) and (end is None or e.date <= end)
    ]
