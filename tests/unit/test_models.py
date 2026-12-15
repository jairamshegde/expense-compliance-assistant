import json
from typing import Any

import pytest
from pydantic import ValidationError

from expense_compliance.config import DATA_DIR
from expense_compliance.models import Expense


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
