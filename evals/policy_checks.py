"""Policy-check eval (ADR-0004): the rules in code, and the fields the agent fills for them.

    python -m evals.run policy_checks                    rules only, no LLM calls
    python -m evals.run policy_checks --fields           also the agent's fields (paid)
    python -m evals.run policy_checks --fields --cases pf-16,pf-17 --prices 0.2,0.02,1.2

Rules: `check_expense` on the 371 seed expenses, scored per expense against
evals/datasets/policy_checks.json. `violation` and `needs_approval` both count as a warning.
Gates: recall >= 98%, precision >= 90%. Section matches are reported, not gated.

Fields: the expense agent, with the real LLM and tools, on evals/datasets/policy_fields.jsonl.
Each case runs for E1001 on its own copy of the seed data. A case's later turns answer a
question, so they are sent only while nothing is saved yet. The saved expenses are compared
with the expected ones in order, on the five fields the agent fills for the rules. Gate: at
least 95% of those fields correct, over all cases. Reported: cases with every field right, and
replies that name every expected section.
"""

import json
import re
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from langchain_core.callbacks import get_usage_metadata_callback
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from evals.run import DATASETS, OUT_DIR, load
from expense_compliance.agents.expense.graph import ExpenseGraph, build_expense_graph
from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.core.config import DATA_DIR, get_settings
from expense_compliance.core.llm import make_chat_model
from expense_compliance.core.observability import setup_tracing
from expense_compliance.employees.models import Employee
from expense_compliance.employees.repository import get_employee
from expense_compliance.expenses.models import Expense, ExpenseDraft
from expense_compliance.expenses.repository import JsonExpenseRepository
from expense_compliance.expenses.rules import check_expense, overall_verdict

SEED_FILE = DATA_DIR / "seed" / "team_expenses.json"
RECALL_TARGET = 0.98
PRECISION_TARGET = 0.90
FIELDS_TARGET = 0.95
EMPLOYEE_ID = "E1001"
# The fields the agent fills for the rules (ADR-0004), with their defaults.
NEW_FIELDS: dict[str, Any] = {
    "meal": None,
    "has_alcohol": False,
    "working_late": False,
    "approved_by": None,
    "item_type": None,
}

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


def load_seed(path: Path = SEED_FILE) -> list[Expense]:
    return [Expense.model_validate(row) for row in json.loads(path.read_text())]


@dataclass(frozen=True)
class FieldCase:
    case_id: str
    turns: tuple[str, ...]
    # Expected expenses in save order. A field value may be a list of accepted values.
    expenses: tuple[Row, ...]
    sections: tuple[str, ...]


def load_field_cases(split: str | None = "dev") -> list[FieldCase]:
    return [
        FieldCase(c["id"], tuple(c["turns"]), tuple(c["expenses"]), tuple(c["sections"]))
        for c in load("policy_fields.jsonl", split)
    ]


def accepted(expected: Row, field: str) -> list[Any]:
    value = expected.get(field, NEW_FIELDS[field])
    return value if isinstance(value, list) else [value]


def expected_draft(expected: Row, today: date) -> ExpenseDraft:
    """The expense the case expects, with the first accepted value of each field."""
    return ExpenseDraft(
        employee_id=EMPLOYEE_ID,
        amount=expected["amount"],
        category=expected["category"],
        description="expected",
        date=today - timedelta(days=expected["days_ago"]),
        city=expected["city"],
        attendees=expected.get("attendees", 1),
        has_receipt=expected["has_receipt"],
        submitted_on=today,
        **{field: accepted(expected, field)[0] for field in NEW_FIELDS},
    )


def grade_fields(case: FieldCase, saved: Sequence[Expense]) -> list[Row]:
    """One row per expected field. A missing expense gets every field wrong."""
    rows = []
    for i, expected in enumerate(case.expenses):
        got = saved[i] if i < len(saved) else None
        for field in NEW_FIELDS:
            value = getattr(got, field) if got else None
            ok = got is not None and value in accepted(expected, field)
            rows.append({"expense": i, "field": field, "got": value, "ok": ok})
    return rows


def names_section(reply: str, section: str) -> bool:
    """The reply names the section number, as in "3.4", "section 11" or "§6.1"."""
    return re.search(rf"(?<![\d.$]){re.escape(section)}(?!\.?\d)", reply) is not None


def run_case(graph: ExpenseGraph, employee: Employee, case: FieldCase, seed: Path) -> Row:
    """Run one case on a fresh copy of the seed data. A failed call is a failed case."""
    seed_ids = {e.id for e in load_seed(seed)}
    messages: list[AnyMessage] = []
    saved: list[Expense] = []
    turns = 0
    error = None
    with tempfile.TemporaryDirectory() as tmp, get_usage_metadata_callback() as usage:
        path = Path(tmp) / "expenses.json"
        shutil.copyfile(seed, path)
        repo = JsonExpenseRepository(path)
        context = AgentContext(employee=employee, repo=repo)
        try:
            for turn in case.turns:
                if saved:
                    break
                turns += 1
                messages.append(HumanMessage(turn))
                messages = graph.invoke({"messages": messages}, context=context)["messages"]
                saved = [e for e in repo.for_employee(EMPLOYEE_ID) if e.id not in seed_ids]
        except Exception as exc:  # noqa: BLE001  One bad case must not stop the run.
            error = repr(exc)
    replies = [m for m in messages if isinstance(m, AIMessage)]
    reply = replies[-1].text if replies else ""
    fields = grade_fields(case, saved)
    row: Row = {
        "case_id": case.case_id,
        "turns_sent": turns,
        "reply": reply,
        "saved": [e.model_dump(mode="json") for e in saved],
        "extra_saved": max(0, len(saved) - len(case.expenses)),
        "fields": fields,
        "all_fields": all(f["ok"] for f in fields),
        "sections": list(case.sections),
        "unnamed_sections": [s for s in case.sections if not names_section(reply, s)],
        "llm_calls": len(replies),
        **_tokens(usage.usage_metadata),
    }
    if error:
        row["error"] = error
    return row


def _tokens(by_model: dict[str, Any]) -> dict[str, int]:
    totals = {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0}
    for usage in by_model.values():
        totals["input_tokens"] += usage.get("input_tokens", 0)
        totals["output_tokens"] += usage.get("output_tokens", 0)
        totals["cached_tokens"] += (usage.get("input_token_details") or {}).get("cache_read") or 0
    return totals


def score_fields(rows: list[Row], prices: tuple[float, ...] | None) -> Row:
    fields = [f for r in rows for f in r["fields"]]
    cited = [r for r in rows if r["sections"]]
    correct = sum(f["ok"] for f in fields) / len(fields)
    score: Row = {
        "cases": len(rows),
        "fields": len(fields),
        "fields_correct": correct,
        "cases_all_fields": sum(r["all_fields"] for r in rows),
        "cites_expected": sum(not r["unnamed_sections"] for r in cited),
        "cases_with_sections": len(cited),
        "llm_calls": sum(r["llm_calls"] for r in rows),
        **{k: sum(r[k] for r in rows) for k in ("input_tokens", "cached_tokens", "output_tokens")},
        "meets_gates": correct >= FIELDS_TARGET,
    }
    if prices:
        price_in, price_cached, price_out = prices
        uncached = score["input_tokens"] - score["cached_tokens"]
        score["cost_usd"] = (
            uncached * price_in
            + score["cached_tokens"] * price_cached
            + score["output_tokens"] * price_out
        ) / 1e6
    return score


def fields_report(rows: list[Row], score: Row) -> str:
    out = [
        "\nFields and explanation: the expense agent on new wording",
        f"  Fields     {score['fields_correct']:.1%} of {score['fields']}"
        + f" (target {FIELDS_TARGET:.0%})",
        f"  Cases      {score['cases_all_fields']}/{score['cases']} with every field right",
        f"  Cites      {score['cites_expected']}/{score['cases_with_sections']} replies name"
        + " every expected section",
        f"  Usage      {score['llm_calls']} LLM calls, {score['input_tokens']} input"
        + f" ({score['cached_tokens']} cached), {score['output_tokens']} output tokens",
    ]
    if "cost_usd" in score:
        out.append(f"  Cost       ${score['cost_usd']:.4f}")
    for r in rows:
        wrong = [f for f in r["fields"] if not f["ok"]]
        if not (wrong or r["unnamed_sections"] or r["extra_saved"] or "error" in r):
            continue
        out.append(f"  {r['case_id']}: saved {len(r['saved'])}, turns sent {r['turns_sent']}")
        for f in wrong:
            out.append(f"    expense {f['expense']} {f['field']}: got {f['got']!r}")
        if r["unnamed_sections"]:
            out.append(f"    reply doesn't name {r['unnamed_sections']}")
        if r["extra_saved"]:
            out.append(f"    {r['extra_saved']} more expenses saved than expected")
        out.append(f"    A: {r.get('error') or r['reply']}")
    return "\n".join(out)


def run(
    with_fields: bool = False,
    prices: tuple[float, ...] | None = None,
    case_prefixes: Sequence[str] | None = None,
) -> int:
    labels = json.loads((DATASETS / "policy_checks.json").read_text())
    rows = check_seed(load_seed(), labels)
    score = score_rules(rows)
    print(rules_report(rows, score))
    summaries, results = {"rules": score}, {"rules": rows}
    if with_fields:
        settings = get_settings()
        setup_tracing(settings)
        graph = build_expense_graph(make_chat_model(settings))
        employee = get_employee(EMPLOYEE_ID)
        cases = [
            c
            for c in load_field_cases()
            if not case_prefixes or c.case_id.startswith(tuple(case_prefixes))
        ]
        if not cases:
            raise SystemExit("No cases match --cases.")
        field_rows = []
        for case in cases:
            row = run_case(graph, employee, case, SEED_FILE)
            field_rows.append(row)
            print(f"{'PASS' if row['all_fields'] else 'FAIL'} {case.case_id}")
        field_score = score_fields(field_rows, prices)
        print(fields_report(field_rows, field_score))
        summaries["fields"] = field_score | {
            "provider": settings.llm_provider,
            "model": settings.model,
        }
        results["fields"] = field_rows
    write("policy_checks", summaries, results)
    return 0 if all(s["meets_gates"] for s in summaries.values()) else 1


def write(suite: str, summaries: Row, results: Row) -> Path:
    stamp = datetime.now(UTC)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"{suite}-{stamp:%Y%m%dT%H%M%SZ}.json"
    body = {"suite": suite, "run_at": stamp.isoformat(), "summaries": summaries}
    path.write_text(json.dumps({**body, "results": results}, indent=2))
    print(f"Summary: {path}")
    return path
