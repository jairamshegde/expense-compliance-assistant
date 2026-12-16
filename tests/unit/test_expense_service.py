"""The expense service on its own: no tools and no model."""

import dataclasses
import datetime as dt
from pathlib import Path
from typing import Any

import pytest

from expense_compliance.expenses.models import ExpenseDraft
from expense_compliance.expenses.repository import JsonExpenseRepository
from expense_compliance.expenses.service import ExpenseService
from expense_compliance.retrieval.chunking import load_policy

HOME = "Chicago"
DAY = dt.date(2026, 11, 2)


@pytest.fixture
def service(tmp_path: Path) -> ExpenseService:
    return ExpenseService(JsonExpenseRepository(tmp_path / "expenses.json"))


def draft(**fields: Any) -> ExpenseDraft:
    base: dict[str, Any] = {
        "employee_id": "E1001",
        "amount": 18.0,
        "category": "meals",
        "description": "lunch",
        "date": DAY,
        "city": "Denver",
        "attendees": 1,
        "has_receipt": False,
        "submitted_on": DAY,
        "meal": "lunch",
    }
    return ExpenseDraft(**(base | fields))


def test_add_saves_and_reports_no_findings_when_compliant(service: ExpenseService) -> None:
    expense, check = service.add(draft(), HOME)

    assert expense.id == 1
    assert service.find("E1001") == [expense]
    assert check.verdict == "compliant"
    assert check.findings == []


def test_add_cites_the_section_text(service: ExpenseService) -> None:
    _, check = service.add(
        draft(
            amount=72,
            city=HOME,
            meal="dinner",
            description="dinner, working late",
            has_receipt=True,
            working_late=True,
        ),
        HOME,
    )

    assert check.verdict == "violation"
    [finding] = check.findings
    assert (finding.section, finding.verdict) == ("3.1", "violation")
    assert finding.title == "Meal limits"
    assert finding.text == load_policy().sections["3.1"].text


def test_add_saves_nothing_when_a_cited_section_is_missing(
    service: ExpenseService, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = load_policy()
    sections = {k: v for k, v in policy.sections.items() if k != "3.1"}
    monkeypatch.setattr(
        "expense_compliance.expenses.service._policy",
        lambda: dataclasses.replace(policy, sections=sections),
    )

    with pytest.raises(KeyError):
        service.add(
            draft(amount=72, city=HOME, meal="dinner", has_receipt=True, working_late=True), HOME
        )

    assert service.find("E1001") == []


def test_add_compares_only_earlier_expenses(service: ExpenseService) -> None:
    _, first = service.add(draft(), HOME)
    _, second = service.add(draft(), HOME)

    assert "10.3" not in [f.section for f in first.findings]
    assert "10.3" in [f.section for f in second.findings]


def test_find_filters_by_dates_inclusive_and_category(service: ExpenseService) -> None:
    early = service.add(draft(date=dt.date(2026, 11, 1)), HOME)[0]
    middle = service.add(draft(date=dt.date(2026, 11, 2), category="travel", meal=None), HOME)[0]
    late = service.add(draft(date=dt.date(2026, 11, 3)), HOME)[0]

    assert service.find("E1001", dt.date(2026, 11, 1), dt.date(2026, 11, 2)) == [early, middle]
    assert service.find("E1001", category="meals") == [early, late]


def test_totals_round_and_sort(service: ExpenseService) -> None:
    service.add(draft(amount=10.1), HOME)
    service.add(draft(amount=5.2, date=dt.date(2026, 11, 3)), HOME)
    service.add(draft(amount=3, category="travel", meal=None), HOME)

    totals = service.totals("E1001")

    assert totals.by_category == {"meals": 15.3, "travel": 3.0}
    assert list(totals.by_category) == ["meals", "travel"]
    assert totals.total == 18.3
    assert totals.count == 3


def test_delete_ignores_other_employees(service: ExpenseService) -> None:
    mine = service.add(draft(), HOME)[0]
    theirs = service.add(draft(employee_id="E1002"), HOME)[0]

    assert service.delete("E1001", [mine.id, theirs.id]) == [mine]
    assert service.find("E1002") == [theirs]
