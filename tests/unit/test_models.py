import json
from typing import Any

import pytest
from pydantic import ValidationError

from expense_compliance.core.config import DATA_DIR
from expense_compliance.expenses.models import Expense


def record(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": 1,
        "employee_id": "E1001",
        "amount": 18.0,
        "category": "meals",
        "description": "lunch",
        "date": "2026-11-02",
        "city": "Chicago",
        "attendees": 1,
        "has_receipt": False,
        "submitted_on": "2026-11-02",
    }
    return base | overrides


def test_seed_expenses_match_the_schema() -> None:
    rows = json.loads((DATA_DIR / "seed" / "team_expenses.json").read_text())

    expenses = [Expense.model_validate(row) for row in rows]

    assert len(expenses) == 371


@pytest.mark.parametrize(
    "overrides",
    [
        {"amount": 0},
        {"amount": -5},
        {"attendees": 0},
        {"category": "groceries"},
        {"date": "02/11/2026"},
        {"unexpected": "field"},
        {"meal": "brunch"},
        {"approved_by": "ceo"},
        {"item_type": "car"},
    ],
)
def test_invalid_records_are_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Expense.model_validate(record(**overrides))


def test_new_policy_fields_default_when_missing() -> None:
    expense = Expense.model_validate(record())

    assert expense.meal is None
    assert expense.has_alcohol is False
    assert expense.working_late is False
    assert expense.approved_by is None
    assert expense.item_type is None


def _seed(name: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = json.loads((DATA_DIR / "seed" / name).read_text())
    return rows


def test_every_seed_meal_says_which_meal() -> None:
    meals = [row for row in _seed("team_expenses.json") if row["category"] == "meals"]

    assert meals
    assert all(row.get("meal") in {"breakfast", "lunch", "dinner"} for row in meals)


def test_e1001_seed_matches_team_seed() -> None:
    team = [row for row in _seed("team_expenses.json") if row["employee_id"] == "E1001"]

    assert _seed("expenses_e1001.json") == team
