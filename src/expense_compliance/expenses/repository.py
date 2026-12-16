"""Expense storage. The JSON file store serves the terminal client and offline tests."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from expense_compliance.expenses.models import Expense, ExpenseDraft


class ExpenseRepository(Protocol):
    def for_employee(self, employee_id: str) -> list[Expense]: ...

    def add(self, draft: ExpenseDraft) -> Expense: ...

    def delete(self, employee_id: str, ids: Sequence[int]) -> list[Expense]:
        """Delete the employee's expenses with these ids. Returns the ones deleted."""
        ...


class JsonExpenseRepository:
    def __init__(self, path: Path) -> None:
        self._path = path

    def for_employee(self, employee_id: str) -> list[Expense]:
        return [e for e in self._load() if e.employee_id == employee_id]

    def add(self, draft: ExpenseDraft) -> Expense:
        expenses = self._load()
        new_id = max((e.id for e in expenses), default=0) + 1
        expense = Expense(id=new_id, **draft.model_dump())
        self._save([*expenses, expense])
        return expense

    def delete(self, employee_id: str, ids: Sequence[int]) -> list[Expense]:
        expenses = self._load()
        wanted = set(ids)
        deleted = [e for e in expenses if e.employee_id == employee_id and e.id in wanted]
        if deleted:
            deleted_ids = {e.id for e in deleted}
            self._save([e for e in expenses if e.id not in deleted_ids])
        return deleted

    def _load(self) -> list[Expense]:
        if not self._path.exists():
            return []
        return [Expense.model_validate(row) for row in json.loads(self._path.read_text())]

    def _save(self, expenses: list[Expense]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        rows = [e.model_dump(mode="json") for e in expenses]
        self._path.write_text(json.dumps(rows, indent=2))
