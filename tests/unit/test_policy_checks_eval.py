import datetime as dt
from typing import Any

from evals.policy_checks import check_seed, score_rules
from expense_compliance.models import Expense


def row(expense_id: int, expected: str, got: str, exp_s=(), got_s=()) -> dict[str, Any]:
    return {
        "expense_id": expense_id,
        "expected": expected,
        "got": got,
        "expected_sections": list(exp_s),
        "got_sections": list(got_s),
    }


def test_score_counts_violation_and_needs_approval_alike() -> None:
    rows = [
        row(1, "violation", "needs_approval", ["3.1"], ["10.1"]),
        row(2, "needs_approval", "compliant", ["10.1"]),
        row(3, "compliant", "violation", got_s=["3.5"]),
        row(4, "compliant", "compliant"),
        row(5, "violation", "violation", ["3.4", "10.1"], ["3.4"]),
    ]

    score = score_rules(rows)

    assert (score["found"], score["expected_warnings"], score["warnings"]) == (2, 3, 3)
    assert score["recall"] == score["precision"] == 2 / 3
    assert (score["sections_same"], score["sections_overlap"], score["both_warn"]) == (0, 1, 2)
    assert not score["meets_gates"]


def lunch(expense_id: int, employee_id: str = "E1001") -> Expense:
    return Expense.model_validate(
        {
            "id": expense_id,
            "employee_id": employee_id,
            "amount": 20,
            "category": "meals",
            "description": "lunch",
            "date": "2026-11-02",
            "city": "Denver",
            "attendees": 1,
            "has_receipt": True,
            "submitted_on": dt.date(2026, 11, 3),
            "meal": "lunch",
        }
    )


def label(expense_id: int, verdict: str = "compliant") -> dict[str, Any]:
    return {"expense_id": expense_id, "verdict": verdict, "reasons": []}


def test_earlier_is_same_employee_with_smaller_id() -> None:
    # The same lunch twice: only the later one is a duplicate (10.3), and not across employees.
    expenses = [lunch(1), lunch(2, "E1002"), lunch(3)]

    rows = check_seed(expenses, [label(1), label(2), label(3)])

    assert [r["got_sections"] for r in rows] == [[], [], ["10.3"]]
