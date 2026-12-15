from collections.abc import Callable
from pathlib import Path

import pytest

from expense_compliance.cli import ask_decision, describe, describe_citation
from expense_compliance.wiring import seed_if_missing


def answers(*replies: str) -> Callable[[str], str]:
    queue = list(replies)
    return lambda _prompt: queue.pop(0)


def test_approve() -> None:
    assert ask_decision(answers("Approve")) == {"decision": "approve"}


def test_reject_with_a_reason() -> None:
    result = ask_decision(answers("reject", " wrong one "))

    assert result == {"decision": "reject", "reason": "wrong one"}


def test_reject_without_a_reason() -> None:
    assert ask_decision(answers("n", "")) == {"decision": "reject", "reason": None}


def test_asks_again_until_the_answer_is_clear(capsys: pytest.CaptureFixture[str]) -> None:
    assert ask_decision(answers("maybe", "yes")) == {"decision": "approve"}
    assert "Please type approve or reject." in capsys.readouterr().out


def test_seed_copies_only_when_missing(tmp_path: Path) -> None:
    seed = tmp_path / "seed.json"
    seed.write_text("[]")
    store = tmp_path / "var" / "expenses.json"

    assert seed_if_missing(store, seed) is True
    store.write_text('[{"kept": true}]')
    assert seed_if_missing(store, seed) is False
    assert store.read_text() == '[{"kept": true}]'


def test_describe() -> None:
    expense = {
        "id": 7,
        "amount": 4,
        "description": "coffee",
        "category": "meals",
        "date": "2026-11-02",
    }

    assert describe(expense) == "#7: 4.00 for coffee (meals) on 2026-11-02"


def test_describe_citation() -> None:
    citation = {"section_id": "3.1", "title": "Meal limits", "text": "3.1 **Meal limits.** ..."}

    assert describe_citation(citation) == "§3.1 Meal limits"
