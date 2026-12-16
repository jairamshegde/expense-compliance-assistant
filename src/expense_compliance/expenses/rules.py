"""Policy rules for one expense, checked in code. See ADR-0004.

Every rule takes the expense, the employee's home city and the employee's expenses saved before
this one, and returns a finding or None. The LLM never decides whether a rule is broken; it only
explains the findings.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from expense_compliance.expenses.models import Expense, ExpenseDraft

Verdict = Literal["violation", "needs_approval"]
Tier = Literal[1, 2]


@dataclass(frozen=True)
class Finding:
    section: str
    verdict: Verdict
    message: str


Rule = Callable[[ExpenseDraft, str, Sequence[ExpenseDraft]], Finding | None]

# Section 2.3
TIER_1_CITIES = frozenset({"new york", "san francisco", "london", "singapore", "tokyo"})
# Section 3.1
MEAL_LIMITS: dict[str, dict[Tier, float]] = {
    "breakfast": {1: 25, 2: 18},
    "lunch": {1: 35, 2: 25},
    "dinner": {1: 90, 2: 60},
}
# Section 3.2
DAILY_MEAL_CAP: dict[Tier, float] = {1: 140, 2: 100}
# Section 5.2
CLIENT_PER_PERSON: dict[Tier, float] = {1: 150, 2: 120}
# Section 5.4
CLIENT_PRE_APPROVAL_OVER = 500
# Section 6.1
LODGING_PER_NIGHT: dict[Tier, float] = {1: 300, 2: 180}
# Section 7.1
OFFICE_MONTHLY_FREE = 100
# Section 7.2
EQUIPMENT_OVER = 300
# Section 9.1
TRAINING_PRE_APPROVAL_OVER = 500
# Section 10.1
RECEIPT_REQUIRED_FROM = 25
# Section 10.2
DEADLINE_DAYS = 30
LATE_LIMIT_DAYS = 60


def city_tier(city: str) -> Tier:
    return 1 if _same_text(city) in TIER_1_CITIES else 2


def meal_limit_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.category != "meals" or expense.meal is None:
        return None
    tier = city_tier(expense.city)
    limit = MEAL_LIMITS[expense.meal][tier]
    per_person = _per_person(expense)
    if per_person <= limit:
        return None
    return Finding(
        "3.1",
        "violation",
        f"{expense.meal.capitalize()} is {per_person:.2f} per person; "
        f"the Tier {tier} limit is {limit:g}.",
    )


def home_city_meal_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.category != "meals" or _same_text(expense.city) != _same_text(home_city):
        return None
    if expense.working_late and expense.meal == "dinner":
        return None
    if expense.approved_by == "department_head":
        return None
    return Finding(
        "3.4",
        "violation",
        f"Meals in your home city ({home_city}) are not reimbursable, except a dinner when "
        "working late, a client meal or a team event approved by your department head.",
    )


def alcohol_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.category != "meals" or not expense.has_alcohol:
        return None
    return Finding(
        "3.5",
        "violation",
        "Alcohol is not reimbursable with a meal, only at client entertainment.",
    )


def business_class_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.item_type != "business_class_flight" or expense.approved_by == "vp":
        return None
    return Finding("4.1", "needs_approval", "Business class needs pre-approval from a VP.")


def travel_penalty_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.item_type != "travel_penalty":
        return None
    return Finding(
        "4.3",
        "violation",
        "Traffic fines, parking tickets, lounge passes and self-bought upgrades are not "
        "reimbursable.",
    )


def client_per_person_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.category != "client_entertainment":
        return None
    tier = city_tier(expense.city)
    limit = CLIENT_PER_PERSON[tier]
    per_person = _per_person(expense)
    if per_person <= limit:
        return None
    return Finding(
        "5.2",
        "violation",
        f"Client entertainment is {per_person:.2f} per person; the Tier {tier} limit is {limit:g}.",
    )


def client_total_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.category != "client_entertainment" or expense.approved_by == "director":
        return None
    if round(expense.amount, 2) <= CLIENT_PRE_APPROVAL_OVER:
        return None
    return Finding(
        "5.4",
        "needs_approval",
        f"Client entertainment of {expense.amount:.2f} is over {CLIENT_PRE_APPROVAL_OVER} and "
        "needs pre-approval from a director.",
    )


def lodging_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.category != "lodging" or expense.item_type is not None:
        return None
    tier = city_tier(expense.city)
    limit = LODGING_PER_NIGHT[tier]
    if round(expense.amount, 2) <= limit:
        return None
    return Finding(
        "6.1",
        "violation",
        f"The hotel is {expense.amount:.2f} for the night; the Tier {tier} cap is {limit:g}.",
    )


def hotel_extra_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.item_type != "hotel_extra":
        return None
    return Finding(
        "6.2",
        "violation",
        "Minibar items, in-room movies, spa services and hotel gym fees are not reimbursable.",
    )


def equipment_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.item_type != "equipment" or round(expense.amount, 2) <= EQUIPMENT_OVER:
        return None
    return Finding(
        "7.2",
        "violation",
        f"Equipment over {EQUIPMENT_OVER} per item ({expense.amount:.2f} here) must be ordered "
        "through IT procurement.",
    )


def software_approval_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.category != "software" or expense.approved_by == "it":
        return None
    return Finding("8.1", "needs_approval", "All software needs IT pre-approval.")


def personal_subscription_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.item_type != "personal_subscription":
        return None
    return Finding("8.2", "violation", "Personal subscriptions are not reimbursable.")


def training_approval_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.category != "training" or expense.approved_by == "manager":
        return None
    if round(expense.amount, 2) <= TRAINING_PRE_APPROVAL_OVER:
        return None
    return Finding(
        "9.1",
        "needs_approval",
        f"Training over {TRAINING_PRE_APPROVAL_OVER} ({expense.amount:.2f} here) needs manager "
        "pre-approval.",
    )


def receipt_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.has_receipt or round(expense.amount, 2) < RECEIPT_REQUIRED_FROM:
        return None
    return Finding(
        "10.1",
        "needs_approval",
        f"Expenses of {RECEIPT_REQUIRED_FROM} or more need a receipt, or a signed "
        "missing-receipt declaration.",
    )


def deadline_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    days = (expense.submitted_on - expense.date).days
    if days <= DEADLINE_DAYS:
        return None
    if days <= LATE_LIMIT_DAYS:
        return Finding(
            "10.2",
            "needs_approval",
            f"Submitted {days} days after spending, more than {DEADLINE_DAYS}: your manager "
            "must add a written justification.",
        )
    return Finding(
        "10.2",
        "violation",
        f"Submitted {days} days after spending, more than {LATE_LIMIT_DAYS}: not reimbursed.",
    )


def never_reimbursed_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.item_type == "gym_membership":
        return Finding("11", "violation", "Gym memberships are never reimbursed.")
    if expense.item_type == "gift_card":
        return Finding("11", "violation", "Gift cards are never reimbursed, for anyone.")
    if expense.has_alcohol and expense.category not in ("meals", "client_entertainment"):
        # Alcohol with a meal is section 3.5, which leaves the rest of the meal payable.
        return Finding(
            "11", "violation", "Alcohol is never reimbursed outside client entertainment."
        )
    return None


def daily_meal_cap_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if expense.category != "meals" or _same_text(expense.city) == _same_text(home_city):
        return None
    same_day = [e for e in earlier if e.category == "meals" and e.date == expense.date]
    total = round(sum(_per_person(e) for e in same_day) + _per_person(expense), 2)
    tier = city_tier(expense.city)
    cap = DAILY_MEAL_CAP[tier]
    if total <= cap:
        return None
    return Finding(
        "3.2",
        "violation",
        f"Meals on {expense.date.isoformat()} come to {total:.2f} per person; the Tier {tier} "
        f"daily cap while traveling is {cap:g}.",
    )


def office_monthly_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    if not _claimable_supplies(expense) or expense.approved_by == "manager":
        return None
    month = (expense.date.year, expense.date.month)
    same_month = [
        e for e in earlier if _claimable_supplies(e) and (e.date.year, e.date.month) == month
    ]
    total = round(sum(e.amount for e in same_month) + expense.amount, 2)
    if total <= OFFICE_MONTHLY_FREE:
        return None
    return Finding(
        "7.1",
        "needs_approval",
        f"Office supplies this month come to {total:.2f}, over {OFFICE_MONTHLY_FREE}: your "
        "manager must approve.",
    )


def duplicate_rule(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> Finding | None:
    for other in earlier:
        if (
            round(other.amount, 2) == round(expense.amount, 2)
            and other.date == expense.date
            and _same_text(other.description) == _same_text(expense.description)
        ):
            which = f"expense #{other.id}" if isinstance(other, Expense) else "an earlier expense"
            return Finding(
                "10.3",
                "violation",
                f"This looks like a duplicate of {which}: same amount, date and description.",
            )
    return None


def _claimable_supplies(expense: ExpenseDraft) -> bool:
    """Office supplies that count toward the monthly total. Equipment over the 7.2 limit can't
    be claimed at all, so it doesn't count."""
    if expense.category != "office_supplies":
        return False
    return not (expense.item_type == "equipment" and round(expense.amount, 2) > EQUIPMENT_OVER)


def _per_person(expense: ExpenseDraft) -> float:
    return round(expense.amount / expense.attendees, 2)


def _same_text(text: str) -> str:
    return text.strip().casefold()


CheckVerdict = Literal["compliant", "needs_approval", "violation"]

ALWAYS_RULES: tuple[Rule, ...] = (receipt_rule, deadline_rule, duplicate_rule)
# An expense these rules catch is never paid, so no limit or approval applies to it.
NEVER_PAID_RULES: tuple[Rule, ...] = (
    home_city_meal_rule,
    travel_penalty_rule,
    hotel_extra_rule,
    personal_subscription_rule,
    never_reimbursed_rule,
)
LIMIT_RULES: tuple[Rule, ...] = (
    meal_limit_rule,
    daily_meal_cap_rule,
    alcohol_rule,
    business_class_rule,
    client_per_person_rule,
    client_total_rule,
    lodging_rule,
    office_monthly_rule,
    equipment_rule,
    software_approval_rule,
    training_approval_rule,
)
CITED_SECTIONS: tuple[str, ...] = (
    "3.1", "3.2", "3.4", "3.5", "4.1", "4.3", "5.2", "5.4", "6.1", "6.2",
    "7.1", "7.2", "8.1", "8.2", "9.1", "10.1", "10.2", "10.3", "11",
)  # fmt: skip


def check_expense(
    expense: ExpenseDraft, home_city: str, earlier: Sequence[ExpenseDraft]
) -> list[Finding]:
    """Check one expense. `earlier` is the same employee's expenses saved before it."""

    def run(rules: tuple[Rule, ...]) -> list[Finding]:
        return [f for rule in rules if (f := rule(expense, home_city, earlier))]

    findings = run(ALWAYS_RULES)
    never_paid = run(NEVER_PAID_RULES)
    findings += never_paid or run(LIMIT_RULES)
    return sorted(findings, key=lambda f: CITED_SECTIONS.index(f.section))


def overall_verdict(findings: Sequence[Finding]) -> CheckVerdict:
    verdicts = {f.verdict for f in findings}
    if "violation" in verdicts:
        return "violation"
    return "needs_approval" if verdicts else "compliant"
