"""Expense business logic: save, check, list, total and delete.

Callers are entry points: the expense agent's tools today, a web form or a batch job later. They
pass an employee id that comes from the session, never from the model. Storage comes in through
the `ExpenseRepository` contract, so the service works with any store.
"""

import datetime as dt
import functools
from collections.abc import Sequence
from dataclasses import dataclass

from expense_compliance.expenses.models import Category, Expense, ExpenseDraft
from expense_compliance.expenses.repository import ExpenseRepository
from expense_compliance.expenses.rules import CheckVerdict, Verdict, check_expense, overall_verdict
from expense_compliance.retrieval.chunking import Policy, load_policy


@dataclass(frozen=True)
class CitedFinding:
    """A broken or flagged rule, with the cited section's title and text from the policy."""

    section: str
    verdict: Verdict
    message: str
    title: str
    text: str


@dataclass(frozen=True)
class PolicyCheck:
    verdict: CheckVerdict
    findings: list[CitedFinding]


@dataclass(frozen=True)
class Totals:
    by_category: dict[str, float]
    total: float
    count: int


class ExpenseService:
    def __init__(self, repo: ExpenseRepository) -> None:
        self._repo = repo

    def add(self, draft: ExpenseDraft, home_city: str) -> tuple[Expense, PolicyCheck]:
        """Checks the expense against the employee's earlier expenses, then saves it.

        The check and the citation lookup run first, so a failure saves nothing.
        """
        earlier = self._repo.for_employee(draft.employee_id)
        findings = check_expense(draft, home_city, earlier)
        sections = _policy().sections
        cited = [
            CitedFinding(
                section=f.section,
                verdict=f.verdict,
                message=f.message,
                title=sections[f.section].title,
                text=sections[f.section].text,
            )
            for f in findings
        ]
        added = self._repo.add(draft)
        return added, PolicyCheck(verdict=overall_verdict(findings), findings=cited)

    def find(
        self,
        employee_id: str,
        start: dt.date | None = None,
        end: dt.date | None = None,
        category: Category | None = None,
    ) -> list[Expense]:
        """The employee's expenses from `start` to `end`, both included."""
        return [
            e
            for e in self._repo.for_employee(employee_id)
            if (start is None or e.date >= start)
            and (end is None or e.date <= end)
            and (category is None or e.category == category)
        ]

    def totals(
        self, employee_id: str, start: dt.date | None = None, end: dt.date | None = None
    ) -> Totals:
        """Spending per category, sorted by category, and overall. Rounded to cents."""
        found = self.find(employee_id, start, end)
        by_category: dict[str, float] = {}
        for e in found:
            by_category[e.category] = by_category.get(e.category, 0) + e.amount
        return Totals(
            by_category={k: round(v, 2) for k, v in sorted(by_category.items())},
            total=round(sum(e.amount for e in found), 2),
            count=len(found),
        )

    def delete(self, employee_id: str, ids: Sequence[int]) -> list[Expense]:
        """Deletes the employee's expenses with these ids. Returns the ones deleted."""
        return self._repo.delete(employee_id, ids)


@functools.cache
def _policy() -> Policy:
    return load_policy()
