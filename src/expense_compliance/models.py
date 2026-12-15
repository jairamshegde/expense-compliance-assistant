"""Expense record. Field rules: docs/design-doc.md, section 6."""

import datetime as dt
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

Category = Literal[
    "meals",
    "travel",
    "lodging",
    "client_entertainment",
    "office_supplies",
    "software",
    "training",
    "other",
]
CATEGORIES: tuple[str, ...] = get_args(Category)

# Facts the policy rules need, filled by the agent from what the user says. See ADR-0004.
Meal = Literal["breakfast", "lunch", "dinner"]
Approver = Literal["manager", "department_head", "director", "vp", "it"]
ItemType = Literal[
    "business_class_flight",
    "equipment",
    "gift_card",
    "gym_membership",
    "hotel_extra",
    "personal_subscription",
    "travel_penalty",
]


class ExpenseDraft(BaseModel):
    """An expense before the repository assigns its id."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    employee_id: str
    amount: float = Field(gt=0)
    category: Category
    description: str
    date: dt.date
    city: str
    attendees: int = Field(ge=1)
    has_receipt: bool
    submitted_on: dt.date
    meal: Meal | None = None
    has_alcohol: bool = False
    working_late: bool = False
    approved_by: Approver | None = None
    item_type: ItemType | None = None


class Expense(ExpenseDraft):
    id: int


class Employee(BaseModel):
    model_config = ConfigDict(frozen=True)

    employee_id: str
    name: str
    email: str
    department: str
    title: str
    home_city: str
    manager_id: str | None
