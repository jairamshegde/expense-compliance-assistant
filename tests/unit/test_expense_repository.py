import datetime as dt
from pathlib import Path

from expense_compliance.expenses.models import ExpenseDraft
from expense_compliance.expenses.repository import JsonExpenseRepository


def draft(employee_id: str = "E1001", amount: float = 18.0) -> ExpenseDraft:
    return ExpenseDraft(
        employee_id=employee_id,
        amount=amount,
        category="meals",
        description="lunch",
        date=dt.date(2026, 11, 2),
        city="Chicago",
        attendees=1,
        has_receipt=False,
        submitted_on=dt.date(2026, 11, 2),
    )


def test_missing_file_is_empty(tmp_path: Path) -> None:
    repo = JsonExpenseRepository(tmp_path / "expenses.json")

    assert repo.for_employee("E1001") == []


def test_add_assigns_ids_across_employees_and_persists(tmp_path: Path) -> None:
    path = tmp_path / "expenses.json"
    repo = JsonExpenseRepository(path)

    first = repo.add(draft("E1001"))
    second = repo.add(draft("E1002"))

    assert (first.id, second.id) == (1, 2)
    assert JsonExpenseRepository(path).for_employee("E1001") == [first]


def test_delete_removes_only_the_employees_own_expenses(tmp_path: Path) -> None:
    repo = JsonExpenseRepository(tmp_path / "expenses.json")
    mine = repo.add(draft("E1001"))
    theirs = repo.add(draft("E1002"))

    deleted = repo.delete("E1001", [mine.id, theirs.id, 999])

    assert deleted == [mine]
    assert repo.for_employee("E1001") == []
    assert repo.for_employee("E1002") == [theirs]
