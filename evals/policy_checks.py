"""Policy-check eval (ADR-0004): the rules in code, and the fields the agent fills for them.

    python -m evals.run policy_checks            rules only, no LLM calls

Rules: `check_expense` on the 371 seed expenses, scored per expense against
evals/datasets/policy_checks.json. `violation` and `needs_approval` both count as a warning.
Gates: recall >= 98%, precision >= 90%. Section matches are reported, not gated.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.run import DATASETS, OUT_DIR
from expense_compliance.config import DATA_DIR
from expense_compliance.db.employees import get_employee
from expense_compliance.models import Expense
from expense_compliance.policy_rules import check_expense, overall_verdict

SEED_FILE = DATA_DIR / "seed" / "team_expenses.json"
RECALL_TARGET = 0.98
PRECISION_TARGET = 0.90

Row = dict[str, Any]


def check_seed(expenses: list[Expense], labels: list[Row]) -> list[Row]:
    """One row per labelled expense: expected and computed verdict and sections. An expense's
    earlier expenses are the same employee's with a smaller id."""
    by_id = {e.id: e for e in expenses}
    homes: dict[str, str] = {}
    rows = []
    for label in labels:
        expense = by_id[label["expense_id"]]
        if expense.employee_id not in homes:
            homes[expense.employee_id] = get_employee(expense.employee_id).home_city
        earlier = [
            e for e in expenses if e.employee_id == expense.employee_id and e.id < expense.id
        ]
        findings = check_expense(expense, homes[expense.employee_id], earlier)
        rows.append(
            {
                "expense_id": expense.id,
                "description": expense.description,
                "expected": label["verdict"],
                "expected_sections": sorted({r["section"] for r in label["reasons"]}),
                "got": overall_verdict(findings),
                "got_sections": sorted({f.section for f in findings}),
                "messages": [f"{f.section}: {f.message}" for f in findings],
            }
        )
    return rows


def score_rules(rows: list[Row]) -> Row:
    """Recall and precision of warnings per expense, and section matches where both warn."""
    expected = {r["expense_id"] for r in rows if r["expected"] != "compliant"}
    got = {r["expense_id"] for r in rows if r["got"] != "compliant"}
    both = [r for r in rows if r["expense_id"] in expected & got]
    recall = len(expected & got) / len(expected) if expected else 1.0
    precision = len(expected & got) / len(got) if got else 1.0
    return {
        "expenses": len(rows),
        "expected_warnings": len(expected),
        "warnings": len(got),
        "found": len(expected & got),
        "recall": recall,
        "precision": precision,
        "sections_same": sum(r["expected_sections"] == r["got_sections"] for r in both),
        "sections_overlap": sum(
            bool(set(r["expected_sections"]) & set(r["got_sections"])) for r in both
        ),
        "both_warn": len(both),
        "meets_gates": recall >= RECALL_TARGET and precision >= PRECISION_TARGET,
    }


def rules_report(rows: list[Row], score: Row) -> str:
    found, both = score["found"], score["both_warn"]
    out = [
        "Rules: code verdicts on the seed expenses",
        f"  Recall     {found}/{score['expected_warnings']} = {score['recall']:.1%}",
        f"  Precision  {found}/{score['warnings']} = {score['precision']:.1%}",
        f"  Targets    recall {RECALL_TARGET:.0%}, precision {PRECISION_TARGET:.0%}",
        f"  Sections   same {score['sections_same']}/{both}, any {score['sections_overlap']}/{both}",
    ]
    differ = [
        r
        for r in rows
        if (r["expected"] == "compliant") != (r["got"] == "compliant")
        or r["expected_sections"] != r["got_sections"]
    ]
    for r in differ:
        out.append(
            f"  #{r['expense_id']} {r['description']!r}: expected {r['expected']}"
            f" {r['expected_sections']}, got {r['got']} {r['got_sections']}"
        )
    return "\n".join(out)


def load_seed() -> list[Expense]:
    return [Expense.model_validate(row) for row in json.loads(SEED_FILE.read_text())]


def run() -> int:
    labels = json.loads((DATASETS / "policy_checks.json").read_text())
    rows = check_seed(load_seed(), labels)
    score = score_rules(rows)
    print(rules_report(rows, score))
    write("policy_checks", {"rules": score}, {"rules": rows})
    return 0 if score["meets_gates"] else 1


def write(suite: str, summaries: Row, results: Row) -> Path:
    stamp = datetime.now(UTC)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"{suite}-{stamp:%Y%m%dT%H%M%SZ}.json"
    body = {"suite": suite, "run_at": stamp.isoformat(), "summaries": summaries}
    path.write_text(json.dumps({**body, "results": results}, indent=2))
    print(f"Summary: {path}")
    return path
