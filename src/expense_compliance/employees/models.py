"""Employee record."""

from pydantic import BaseModel, ConfigDict


class Employee(BaseModel):
    model_config = ConfigDict(frozen=True)

    employee_id: str
    name: str
    email: str
    department: str
    title: str
    home_city: str
    manager_id: str | None
