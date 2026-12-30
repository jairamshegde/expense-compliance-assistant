import datetime as dt
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from evals.policy_checks import (
    EMPLOYEE_ID,
    FIELD_GATES,
    SEED_FILE,
    FieldCase,
    check_seed,
    expected_draft,
    grade_fields,
    load_field_cases,
    load_seed,
    names_section,
    run,
    run_case,
    score_rules,
)
from expense_compliance.agents.expense.graph import build_expense_graph
from expense_compliance.employees.repository import get_employee
from expense_compliance.expenses.models import Expense, ExpenseDraft
from expense_compliance.expenses.rules import check_expense
from tests.integration.fakes import FakeToolModel
from tests.unit.test_llm import OPENAI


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


def test_expected_sections_match_the_rules() -> None:
    """Each case's sections are what the rules give for its expected fields, after E1001's seed
    expenses and the case's earlier expenses."""
    today = dt.date.today()
    seed = [e for e in load_seed() if e.employee_id == EMPLOYEE_ID]
    for case in load_field_cases(split=None):
        earlier: list[ExpenseDraft] = list(seed)
        sections: set[str] = set()
        for expected in case.expenses:
            draft = expected_draft(expected, today)
            sections |= {f.section for f in check_expense(draft, "Chicago", earlier)}
            earlier.append(draft)
        assert sorted(sections) == sorted(case.sections), case.case_id


def field_case(*expenses: dict[str, Any]) -> FieldCase:
    return FieldCase("pf-x", ("Add it",), expenses, ())


def saved(**fields: Any) -> Expense:
    return lunch(400).model_copy(update=fields)


def test_grade_fields_accepts_listed_values_and_fails_missing_expenses() -> None:
    case = field_case({"meal": ["dinner", None], "has_alcohol": True}, {"meal": "lunch"})

    rows = grade_fields(case, [saved(meal=None, has_alcohol=True)])

    assert [r["ok"] for r in rows] == [True] * 5 + [False] * 5


def test_names_section_ignores_amounts_and_longer_numbers() -> None:
    assert names_section("See section 3.4.", "3.4")
    assert names_section("Gift cards are never paid (§11).", "11")
    assert not names_section("That's 11.00 over.", "11")
    assert not names_section("Section 3.15 applies", "3.1")
    assert not names_section("It came to 16.1 per person", "6.1")


def call(**args: Any) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": "add_expense", "args": args, "id": "c1"}])


def test_run_case_sends_follow_up_turns_only_until_a_save() -> None:
    replies = [
        AIMessage("Was that because you worked late?"),
        call(
            amount=42,
            category="meals",
            description="dinner",
            has_receipt=True,
            meal="dinner",
            working_late=True,
        ),
        AIMessage("Saved."),
    ]
    graph = build_expense_graph(FakeToolModel(messages=iter(replies)))
    expected = {
        "amount": 42,
        "category": "meals",
        "city": "Chicago",
        "days_ago": 0,
        "has_receipt": True,
        "meal": "dinner",
        "working_late": True,
    }
    case = FieldCase("pf-x", ("Add 42 for dinner", "Yes, worked late", "Unused"), (expected,), ())

    row = run_case(graph, get_employee(EMPLOYEE_ID), case, SEED_FILE)

    assert row["turns_sent"] == 2
    assert row["all_fields"]
    assert row["reply"] == "Saved."
    assert row["llm_calls"] == 3


DINNER = {
    "amount": 42,
    "category": "meals",
    "description": "dinner",
    "has_receipt": True,
    "meal": "dinner",
    "working_late": True,
}


def test_saved_details_are_counted_one_by_one() -> None:
    details = next(g for g in FIELD_GATES if g.name == "Saved details")
    fields = [{"field": str(i), "ok": i != 0} for i in range(5)]

    assert details.count({"fields": fields}) == (4, 5)
    assert details.target == 0.95


def test_sections_and_extra_expenses_are_shown_and_not_gated() -> None:
    shown = {g.name: g for g in FIELD_GATES if g.target is None}

    assert set(shown) == {"Names sections", "No extra expenses"}
    assert shown["Names sections"].count({"sections": [], "unnamed_sections": []}) == (0, 0)
    assert shown["Names sections"].count({"sections": ["3.1"], "unnamed_sections": []}) == (1, 1)
    assert shown["No extra expenses"].count({"extra_saved": 1}) == (0, 1)


def test_an_error_after_a_save_makes_every_detail_wrong() -> None:
    def replies() -> Iterator[AIMessage]:
        yield call(**DINNER)
        raise RuntimeError("down")

    graph = build_expense_graph(FakeToolModel(messages=replies()))
    case = FieldCase("pf-x", ("Add 42 for dinner",), ({"meal": "dinner"},), ())

    row = run_case(graph, get_employee(EMPLOYEE_ID), case, SEED_FILE)

    assert "down" in row["error"]
    assert [f["ok"] for f in row["fields"]] == [False] * 5


def test_fields_must_pass_as_well_as_the_rules(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    silent = FakeToolModel(messages=iter([AIMessage("I can't.")] * 10))
    monkeypatch.setattr("evals.policy_checks.get_settings", lambda: OPENAI)
    monkeypatch.setattr("evals.policy_checks.setup_tracing", lambda settings: None)
    monkeypatch.setattr("evals.policy_checks.make_chat_model", lambda settings: silent)
    monkeypatch.setattr("evals.policy_checks.OUT_DIR", tmp_path)

    assert run() == 0
    assert run(with_fields=True, case_prefixes=["pf-01", "pf-27"]) == 1

    [fields] = tmp_path.glob("policy_fields-*.json")
    assert set(json.loads(fields.read_text())["splits"]) == {"dev", "holdout"}
    assert list(tmp_path.glob("policy_checks-*.json"))
