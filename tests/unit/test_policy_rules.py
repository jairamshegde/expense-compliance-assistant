import datetime as dt
import json
from typing import Any

import pytest

from expense_compliance.core.config import DATA_DIR
from expense_compliance.employees.repository import get_employee
from expense_compliance.expenses.models import Expense, ExpenseDraft
from expense_compliance.expenses.rules import (
    CITED_SECTIONS,
    Finding,
    Rule,
    alcohol_rule,
    business_class_rule,
    check_expense,
    city_tier,
    client_per_person_rule,
    client_total_rule,
    daily_meal_cap_rule,
    deadline_rule,
    duplicate_rule,
    equipment_rule,
    home_city_meal_rule,
    hotel_extra_rule,
    lodging_rule,
    meal_limit_rule,
    never_reimbursed_rule,
    office_monthly_rule,
    overall_verdict,
    personal_subscription_rule,
    receipt_rule,
    software_approval_rule,
    training_approval_rule,
    travel_penalty_rule,
)
from expense_compliance.retrieval.chunking import load_policy

HOME = "Chicago"


def draft(**overrides: Any) -> ExpenseDraft:
    base: dict[str, Any] = {
        "employee_id": "E1001",
        "amount": 20,
        "category": "travel",
        "description": "taxi",
        "date": dt.date(2026, 10, 1),
        "city": "Denver",
        "attendees": 1,
        "has_receipt": True,
        "submitted_on": dt.date(2026, 10, 5),
    }
    return ExpenseDraft(**(base | overrides))


def run(rule: Rule, **overrides: Any) -> Finding | None:
    return rule(draft(**overrides), HOME, [])


def assert_finding(finding: Finding | None, section: str, verdict: str, limit: str) -> None:
    assert finding is not None
    assert finding.section == section
    assert finding.verdict == verdict
    assert limit in finding.message


@pytest.mark.parametrize(
    ("city", "tier"),
    [("Tokyo", 1), (" new york ", 1), ("SAN FRANCISCO", 1), ("Denver", 2), ("NYC", 2)],
)
def test_city_tier(city: str, tier: int) -> None:
    assert city_tier(city) == tier


# 3.1 Meal limits


def meal(**overrides: Any) -> dict[str, Any]:
    return {"category": "meals", "meal": "lunch"} | overrides


def test_meal_at_limit_passes() -> None:
    assert run(meal_limit_rule, **meal(amount=25)) is None
    assert run(meal_limit_rule, **meal(meal="dinner", amount=90, city="New York")) is None


def test_meal_over_limit_is_a_violation() -> None:
    assert_finding(run(meal_limit_rule, **meal(amount=25.01)), "3.1", "violation", "25")
    assert_finding(
        run(meal_limit_rule, **meal(meal="dinner", amount=90.01, city="New York")),
        "3.1",
        "violation",
        "90",
    )


def test_meal_limit_is_per_person() -> None:
    assert run(meal_limit_rule, **meal(meal="dinner", amount=180, attendees=3)) is None
    assert_finding(
        run(meal_limit_rule, **meal(meal="dinner", amount=180.03, attendees=3)),
        "3.1",
        "violation",
        "60",
    )


# 3.4 Meals in the home city


@pytest.mark.parametrize("city", ["Chicago", " chicago "])
def test_home_city_meal_is_a_violation(city: str) -> None:
    assert_finding(run(home_city_meal_rule, **meal(city=city)), "3.4", "violation", "home")


def test_home_city_meal_exceptions() -> None:
    late_dinner = meal(city=HOME, meal="dinner", working_late=True)
    team_event = meal(city=HOME, approved_by="department_head")
    assert run(home_city_meal_rule, **late_dinner) is None
    assert run(home_city_meal_rule, **team_event) is None
    assert run(home_city_meal_rule, category="client_entertainment", city=HOME) is None


def test_working_late_only_excuses_dinner() -> None:
    finding = run(home_city_meal_rule, **meal(city=HOME, working_late=True))
    assert_finding(finding, "3.4", "violation", "home")


# 3.5 Alcohol


def test_alcohol_with_a_meal_is_a_violation() -> None:
    assert_finding(run(alcohol_rule, **meal(has_alcohol=True)), "3.5", "violation", "lcohol")


def test_alcohol_at_client_entertainment_passes() -> None:
    assert run(alcohol_rule, category="client_entertainment", has_alcohol=True) is None


# 4.1 Business class


def test_business_class_needs_vp_approval() -> None:
    flight = {"item_type": "business_class_flight", "amount": 1480}
    assert_finding(run(business_class_rule, **flight), "4.1", "needs_approval", "VP")
    assert run(business_class_rule, **flight, approved_by="vp") is None
    assert_finding(
        run(business_class_rule, **flight, approved_by="manager"), "4.1", "needs_approval", "VP"
    )


# Items never reimbursed


@pytest.mark.parametrize(
    ("rule", "item_type", "section"),
    [
        (travel_penalty_rule, "travel_penalty", "4.3"),
        (hotel_extra_rule, "hotel_extra", "6.2"),
        (personal_subscription_rule, "personal_subscription", "8.2"),
        (never_reimbursed_rule, "gym_membership", "11"),
        (never_reimbursed_rule, "gift_card", "11"),
    ],
)
def test_never_reimbursed_items(rule: Rule, item_type: str, section: str) -> None:
    finding = run(rule, item_type=item_type)
    assert finding is not None
    assert (finding.section, finding.verdict) == (section, "violation")
    assert run(rule, item_type=None) is None


# 5.2 and 5.4 Client entertainment


def client(**overrides: Any) -> dict[str, Any]:
    return {"category": "client_entertainment", "attendees": 2} | overrides


def test_client_per_person_limit() -> None:
    assert run(client_per_person_rule, **client(amount=240)) is None
    assert_finding(run(client_per_person_rule, **client(amount=240.02)), "5.2", "violation", "120")
    assert run(client_per_person_rule, **client(amount=300, city="New York")) is None


def test_client_total_over_500_needs_director_approval() -> None:
    assert run(client_total_rule, **client(amount=500, attendees=5)) is None
    assert_finding(
        run(client_total_rule, **client(amount=500.01, attendees=5)),
        "5.4",
        "needs_approval",
        "500",
    )
    assert run(client_total_rule, **client(amount=600, attendees=5, approved_by="director")) is None


# 6.1 Lodging


def test_lodging_nightly_cap() -> None:
    assert run(lodging_rule, category="lodging", amount=180) is None
    assert_finding(run(lodging_rule, category="lodging", amount=180.01), "6.1", "violation", "180")
    assert run(lodging_rule, category="lodging", amount=300, city="San Francisco") is None
    assert_finding(
        run(lodging_rule, category="lodging", amount=300.01, city="San Francisco"),
        "6.1",
        "violation",
        "300",
    )


def test_hotel_extras_are_not_checked_against_the_nightly_cap() -> None:
    assert run(lodging_rule, category="lodging", amount=250, item_type="hotel_extra") is None


# 7.2 Equipment


def test_equipment_over_300_is_a_violation() -> None:
    office = {"category": "office_supplies"}
    assert run(equipment_rule, **office, item_type="equipment", amount=300) is None
    assert_finding(
        run(equipment_rule, **office, item_type="equipment", amount=300.01),
        "7.2",
        "violation",
        "300",
    )
    assert run(equipment_rule, **office, amount=400) is None


# 8.1 Software, 9.1 Training


def test_software_needs_it_approval() -> None:
    assert_finding(run(software_approval_rule, category="software"), "8.1", "needs_approval", "IT")
    assert run(software_approval_rule, category="software", approved_by="it") is None


def test_training_over_500_needs_manager_approval() -> None:
    assert run(training_approval_rule, category="training", amount=500) is None
    assert_finding(
        run(training_approval_rule, category="training", amount=500.01),
        "9.1",
        "needs_approval",
        "500",
    )
    assert (
        run(training_approval_rule, category="training", amount=650, approved_by="manager") is None
    )


# 10.1 Receipts, 10.2 Deadlines


def test_receipt_rule() -> None:
    assert run(receipt_rule, amount=24.99, has_receipt=False) is None
    assert_finding(run(receipt_rule, amount=25, has_receipt=False), "10.1", "needs_approval", "25")
    assert run(receipt_rule, amount=25, has_receipt=True) is None


@pytest.mark.parametrize(
    ("days", "verdict"),
    [(30, None), (31, "needs_approval"), (60, "needs_approval"), (61, "violation"), (-1, None)],
)
def test_deadline_rule(days: int, verdict: str | None) -> None:
    spent = dt.date(2026, 9, 1)
    finding = run(deadline_rule, date=spent, submitted_on=spent + dt.timedelta(days=days))
    if verdict is None:
        assert finding is None
    else:
        assert_finding(finding, "10.2", verdict, str(days))


# Rules that read earlier expenses

OCT_8 = dt.date(2026, 10, 8)


def ny_meal(name: str, amount: float, date: dt.date = OCT_8, **extra: Any) -> ExpenseDraft:
    return draft(category="meals", meal=name, amount=amount, city="New York", date=date, **extra)


def test_daily_meal_cap_on_a_travel_day() -> None:
    earlier = [ny_meal("breakfast", 20), ny_meal("lunch", 30)]
    assert daily_meal_cap_rule(ny_meal("dinner", 90), HOME, earlier) is None
    finding = daily_meal_cap_rule(ny_meal("dinner", 90.01), HOME, earlier)
    assert_finding(finding, "3.2", "violation", "140")


def test_daily_meal_cap_counts_only_the_same_day() -> None:
    other_day = OCT_8 - dt.timedelta(days=1)
    earlier = [ny_meal("breakfast", 20, other_day), ny_meal("lunch", 30, other_day)]
    assert daily_meal_cap_rule(ny_meal("dinner", 90.01), HOME, earlier) is None


def test_daily_meal_cap_skips_the_home_city() -> None:
    home = {"city": HOME, "date": OCT_8}
    earlier = [draft(category="meals", meal="lunch", amount=80, **home)]
    expense = draft(category="meals", meal="dinner", amount=60, **home)
    assert daily_meal_cap_rule(expense, HOME, earlier) is None


def test_daily_meal_cap_rounds_to_cents() -> None:
    earlier = [ny_meal("breakfast", 46.67), ny_meal("lunch", 46.67)]
    assert daily_meal_cap_rule(ny_meal("dinner", 46.66), HOME, earlier) is None


def supplies(amount: float, date: dt.date = dt.date(2026, 10, 20), **extra: Any) -> ExpenseDraft:
    return draft(category="office_supplies", amount=amount, date=date, **extra)


def test_office_supplies_over_100_in_a_month_need_approval() -> None:
    earlier = [supplies(60, dt.date(2026, 10, 2))]
    assert office_monthly_rule(supplies(40), HOME, earlier) is None
    finding = office_monthly_rule(supplies(40.01), HOME, earlier)
    assert_finding(finding, "7.1", "needs_approval", "100")


def test_office_supplies_count_only_the_same_month() -> None:
    earlier = [supplies(60, dt.date(2026, 9, 28))]
    assert office_monthly_rule(supplies(40.01), HOME, earlier) is None


def test_office_supplies_alone_over_100() -> None:
    assert_finding(office_monthly_rule(supplies(129), HOME, []), "7.1", "needs_approval", "100")
    assert office_monthly_rule(supplies(129, approved_by="manager"), HOME, []) is None


def saved(expense_id: int, **overrides: Any) -> Expense:
    return Expense(id=expense_id, **draft(**overrides).model_dump())


def test_duplicate_of_an_earlier_expense() -> None:
    earlier = [saved(76, amount=38, description="taxi to client office")]
    finding = duplicate_rule(draft(amount=38, description="taxi to client office"), HOME, earlier)
    assert_finding(finding, "10.3", "violation", "76")


def test_duplicate_ignores_case_and_spaces() -> None:
    earlier = [saved(5, description="taxi to client")]
    finding = duplicate_rule(draft(description="Taxi to client "), HOME, earlier)
    assert_finding(finding, "10.3", "violation", "5")


def test_not_a_duplicate_when_date_or_amount_differs() -> None:
    earlier = [saved(5, description="taxi")]
    assert (
        duplicate_rule(draft(description="taxi", date=dt.date(2026, 10, 2)), HOME, earlier) is None
    )
    assert duplicate_rule(draft(description="taxi", amount=21), HOME, earlier) is None


# The combined check


def sections(findings: list[Finding]) -> list[str]:
    return [f.section for f in findings]


def test_overall_verdict() -> None:
    approval = Finding("10.1", "needs_approval", "")
    violation = Finding("3.1", "violation", "")
    assert overall_verdict([]) == "compliant"
    assert overall_verdict([approval]) == "needs_approval"
    assert overall_verdict([approval, violation]) == "violation"


def test_never_paid_skips_limits_and_approvals() -> None:
    spotify = draft(category="software", item_type="personal_subscription")
    home_dinner = draft(category="meals", meal="dinner", amount=90, city=HOME)
    assert sections(check_expense(spotify, HOME, [])) == ["8.2"]
    assert sections(check_expense(home_dinner, HOME, [])) == ["3.4"]


def test_never_paid_still_checks_deadline() -> None:
    late_gym = draft(
        category="other", item_type="gym_membership", submitted_on=dt.date(2026, 12, 10)
    )
    assert sections(check_expense(late_gym, HOME, [])) == ["10.2", "11"]


def test_duplicate_and_late_both_reported() -> None:
    taxi = {"amount": 38, "description": "taxi to client office", "date": dt.date(2026, 9, 1)}
    earlier = [saved(76, **taxi, submitted_on=dt.date(2026, 10, 15))]
    findings = check_expense(draft(**taxi, submitted_on=dt.date(2026, 10, 16)), HOME, earlier)
    assert sections(findings) == ["10.2", "10.3"]
    assert overall_verdict(findings) == "violation"


def test_every_cited_section_exists_in_the_policy() -> None:
    policy_sections = load_policy().sections
    assert len(CITED_SECTIONS) == 19
    assert all(section in policy_sections for section in CITED_SECTIONS)


def test_seed_findings_cite_known_sections() -> None:
    rows = json.loads((DATA_DIR / "seed" / "team_expenses.json").read_text())
    expenses = sorted((Expense.model_validate(r) for r in rows), key=lambda e: e.id)
    for expense in expenses:
        earlier = [
            e for e in expenses if e.employee_id == expense.employee_id and e.id < expense.id
        ]
        home = get_employee(expense.employee_id).home_city
        for finding in check_expense(expense, home, earlier):
            assert finding.section in CITED_SECTIONS


def test_office_supplies_total_leaves_out_equipment_that_cannot_be_claimed() -> None:
    monitor = supplies(349, dt.date(2026, 10, 2), item_type="equipment")
    assert office_monthly_rule(supplies(10), HOME, [monitor]) is None
    assert office_monthly_rule(monitor, HOME, []) is None


@pytest.mark.parametrize("category", ["other", "lodging", "travel"])
def test_alcohol_outside_meals_and_client_entertainment_is_never_reimbursed(category: str) -> None:
    finding = run(never_reimbursed_rule, category=category, has_alcohol=True)
    assert finding is not None
    assert (finding.section, finding.verdict) == ("11", "violation")


@pytest.mark.parametrize("category", ["meals", "client_entertainment"])
def test_alcohol_with_meals_or_clients_is_not_a_section_11_finding(category: str) -> None:
    assert run(never_reimbursed_rule, category=category, has_alcohol=True) is None
