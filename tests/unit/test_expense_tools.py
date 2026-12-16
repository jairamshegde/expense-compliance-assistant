import datetime as dt
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from expense_compliance.agents.expense.tools import (
    EXPENSE_TOOLS,
    ToolContext,
    add_expense,
    delete_expenses,
    list_expenses,
    total_expenses,
)
from expense_compliance.expenses.repository import JsonExpenseRepository
from expense_compliance.expenses.service import ExpenseService
from expense_compliance.retrieval.chunking import load_policy

TODAY = dt.date(2026, 11, 20)


@pytest.fixture
def repo(tmp_path: Path) -> JsonExpenseRepository:
    return JsonExpenseRepository(tmp_path / "expenses.json")


def ctx(repo: JsonExpenseRepository, employee_id: str = "E1001") -> ToolContext:
    return ToolContext(
        employee_id=employee_id, home_city="Chicago", expenses=ExpenseService(repo), today=TODAY
    )


def add(context: ToolContext, **args: Any) -> dict[str, Any]:
    call = {"amount": 18, "category": "meals", "description": "lunch", "meal": "lunch"} | args
    result: dict[str, Any] = add_expense.invoke(call | {"ctx": context})
    return result


# Receipt rule


def test_25_or_more_without_receipt_answer_is_rejected(repo: JsonExpenseRepository) -> None:
    result = add(ctx(repo), amount=25)

    assert "error" in result
    assert "receipt" in result["error"]
    assert repo.for_employee("E1001") == []


def test_under_25_without_receipt_answer_is_accepted(repo: JsonExpenseRepository) -> None:
    result = add(ctx(repo), amount=24.99)

    assert result["added"]["has_receipt"] is False


def test_25_with_receipt_answer_is_accepted(repo: JsonExpenseRepository) -> None:
    assert add(ctx(repo), amount=25, has_receipt=False)["added"]["amount"] == 25


# Policy facts


def test_meals_without_meal_is_rejected(repo: JsonExpenseRepository) -> None:
    result = add(ctx(repo), meal=None)

    assert "breakfast, lunch or dinner" in result["error"]
    assert repo.for_employee("E1001") == []


def test_meal_not_needed_outside_meals(repo: JsonExpenseRepository) -> None:
    assert "added" in add(ctx(repo), category="travel", meal=None)


@pytest.mark.parametrize("city", [None, "chicago "])
def test_home_city_dinner_without_working_late_answer_is_rejected(
    repo: JsonExpenseRepository, city: str | None
) -> None:
    result = add(ctx(repo), meal="dinner", city=city)

    assert "worked late" in result["error"]
    assert repo.for_employee("E1001") == []


@pytest.mark.parametrize("working_late", [True, False])
def test_home_city_dinner_with_working_late_answer_is_accepted(
    repo: JsonExpenseRepository, working_late: bool
) -> None:
    result = add(ctx(repo), meal="dinner", working_late=working_late)

    assert result["added"]["working_late"] is working_late


@pytest.mark.parametrize(
    "args",
    [
        {"meal": "dinner", "city": "Denver"},
        {"meal": "lunch"},
        {"meal": "dinner", "approved_by": "department_head"},
        {"meal": "dinner", "category": "client_entertainment"},
    ],
)
def test_working_late_answer_not_needed_elsewhere(
    repo: JsonExpenseRepository, args: dict[str, Any]
) -> None:
    assert add(ctx(repo), **args)["added"]["working_late"] is False


def test_policy_fields_are_saved(repo: JsonExpenseRepository) -> None:
    dinner = add(
        ctx(repo),
        amount=40,
        has_receipt=True,
        has_alcohol=True,
        working_late=True,
        meal="dinner",
        approved_by="manager",
    )["added"]
    gym = add(ctx(repo), category="other", meal=None, item_type="gym_membership")["added"]

    assert dinner["meal"] == "dinner"
    assert dinner["has_alcohol"] is True
    assert dinner["working_late"] is True
    assert dinner["approved_by"] == "manager"
    assert gym["item_type"] == "gym_membership"


# Policy check after the save


def test_compliant_add_reports_no_findings(repo: JsonExpenseRepository) -> None:
    result = add(ctx(repo), city="Denver")

    assert result["policy_check"] == {"verdict": "compliant", "findings": []}


def test_add_over_a_limit_reports_the_section(repo: JsonExpenseRepository) -> None:
    result = add(
        ctx(repo),
        amount=72,
        has_receipt=True,
        meal="dinner",
        working_late=True,
        description="dinner, working late",
    )

    check = result["policy_check"]
    assert check["verdict"] == "violation"
    [finding] = check["findings"]
    assert finding["section"] == "3.1"
    assert finding["verdict"] == "violation"
    assert "60" in finding["message"]
    assert finding["title"] == "Meal limits"
    assert finding["text"] == load_policy().sections["3.1"].text


def test_check_sees_earlier_expenses_only(repo: JsonExpenseRepository) -> None:
    first = add(ctx(repo), city="Denver")
    second = add(ctx(repo), city="Denver")

    assert first["policy_check"]["findings"] == []
    [duplicate] = second["policy_check"]["findings"]
    assert duplicate["section"] == "10.3"
    assert f"#{first['added']['id']}" in duplicate["message"]


def test_failed_add_has_no_policy_check(repo: JsonExpenseRepository) -> None:
    assert "policy_check" not in add(ctx(repo), meal=None)


# Fields set by code


def test_code_sets_id_employee_and_submitted_on(repo: JsonExpenseRepository) -> None:
    add(ctx(repo), spent_on="2026-11-02")

    [saved] = repo.for_employee("E1001")
    assert saved.id == 1
    assert saved.employee_id == "E1001"
    assert saved.submitted_on == TODAY
    assert saved.date == dt.date(2026, 11, 2)


def test_defaults_to_today_and_home_city(repo: JsonExpenseRepository) -> None:
    added = add(ctx(repo))["added"]

    assert added["date"] == TODAY.isoformat()
    assert added["city"] == "Chicago"


@pytest.mark.parametrize("tool", EXPENSE_TOOLS, ids=lambda t: t.name)
def test_model_cannot_supply_identity(tool: Any) -> None:
    visible = tool.tool_call_schema.model_json_schema()["properties"]

    assert not {"ctx", "id", "employee_id", "submitted_on"} & visible.keys()


def test_forged_context_is_rejected(repo: JsonExpenseRepository) -> None:
    with pytest.raises(ValidationError):
        list_expenses.invoke({"ctx": {"employee_id": "E1002"}})


# Another employee's data


def test_other_employees_expenses_are_not_listed_or_totalled(
    repo: JsonExpenseRepository,
) -> None:
    add(ctx(repo, "E1002"), amount=40, has_receipt=True)
    mine = ctx(repo)

    assert list_expenses.invoke({"ctx": mine}) == {"expenses": [], "count": 0}
    assert total_expenses.invoke({"ctx": mine}) == {"by_category": {}, "total": 0, "count": 0}


def test_other_employees_expenses_cannot_be_deleted(repo: JsonExpenseRepository) -> None:
    theirs = add(ctx(repo, "E1002"))["added"]

    result = delete_expenses.invoke({"expense_ids": [theirs["id"]], "ctx": ctx(repo)})

    assert result == {"deleted": [], "not_found": [theirs["id"]]}
    assert len(repo.for_employee("E1002")) == 1


def test_results_do_not_include_employee_id(repo: JsonExpenseRepository) -> None:
    add(ctx(repo))

    [listed] = list_expenses.invoke({"ctx": ctx(repo)})["expenses"]

    assert "employee_id" not in listed


# Totals and filters


def test_totals_per_category_and_overall(repo: JsonExpenseRepository) -> None:
    context = ctx(repo)
    add(context, amount=0.1)
    add(context, amount=0.2)
    add(context, amount=30, category="travel", has_receipt=True)

    result = total_expenses.invoke({"ctx": context})

    assert result == {"by_category": {"meals": 0.3, "travel": 30.0}, "total": 30.3, "count": 3}


def test_date_range_is_inclusive(repo: JsonExpenseRepository) -> None:
    context = ctx(repo)
    for day in ("2026-10-31", "2026-11-01", "2026-11-30", "2026-12-01"):
        add(context, spent_on=day)

    result = total_expenses.invoke(
        {"ctx": context, "start_date": "2026-11-01", "end_date": "2026-11-30"}
    )

    assert result["count"] == 2


def test_list_filters_by_category(repo: JsonExpenseRepository) -> None:
    context = ctx(repo)
    add(context)
    add(context, category="software")

    result = list_expenses.invoke({"ctx": context, "category": "software"})

    assert [e["category"] for e in result["expenses"]] == ["software"]


def test_delete_returns_deleted_and_missing_ids(repo: JsonExpenseRepository) -> None:
    context = ctx(repo)
    first = add(context)["added"]
    add(context)

    result = delete_expenses.invoke({"expense_ids": [first["id"], 99], "ctx": context})

    assert [e["id"] for e in result["deleted"]] == [first["id"]]
    assert result["not_found"] == [99]
    assert len(repo.for_employee("E1001")) == 1


# Invalid input


@pytest.mark.parametrize(
    ("args", "field"),
    [
        ({"amount": 0}, "amount"),
        ({"amount": -5}, "amount"),
        ({"attendees": 0}, "attendees"),
        ({"spent_on": "02/11/2026"}, "spent_on"),
    ],
)
def test_invalid_values_return_an_error(
    repo: JsonExpenseRepository, args: dict[str, Any], field: str
) -> None:
    result = add(ctx(repo), **args)

    assert field in result["error"]
    assert repo.for_employee("E1001") == []


def test_bad_filter_date_returns_an_error(repo: JsonExpenseRepository) -> None:
    result = list_expenses.invoke({"ctx": ctx(repo), "start_date": "last week"})

    assert "start_date" in result["error"]


def test_unknown_category_is_rejected_by_the_schema(repo: JsonExpenseRepository) -> None:
    with pytest.raises(ValidationError):
        add(ctx(repo), category="groceries")
