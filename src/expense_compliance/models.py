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


class Expense(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int
    employee_id: str
    amount: float = Field(gt=0)
    category: Category
    description: str
    date: dt.date
    city: str
    attendees: int = Field(ge=1)
    has_receipt: bool
    submitted_on: dt.date
