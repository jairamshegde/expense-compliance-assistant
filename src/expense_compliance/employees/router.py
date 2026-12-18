"""Employee routes."""

from typing import Any

from fastapi import APIRouter, Depends

from expense_compliance.api.deps import ContextDep, ModelNameDep, UsageDep
from expense_compliance.auth.dependencies import CurrentUserDep, current_user
from expense_compliance.core.config import PRESENTER_EMPLOYEES
from expense_compliance.employees.repository import get_employee
from expense_compliance.limits.checks import turns_left

router = APIRouter(tags=["employees"], dependencies=[Depends(current_user)])


@router.get("/me")
async def me(
    context: ContextDep, user: CurrentUserDep, model: ModelNameDep, usage: UsageDep
) -> dict[str, Any]:
    """The logged-in account, the employee the assistant acts for, the chat model in use, and
    the chat messages left in this session (None when the tier has no limit)."""
    employee = context.employee
    return {
        "username": user.username,
        "tier": user.tier,
        "employee_id": employee.employee_id,
        "name": employee.name,
        "title": employee.title,
        "model": model,
        "turns_left": await turns_left(user, usage),
        # The employees this account can switch to: only the presenter has any.
        "employees": [{"employee_id": e, "name": get_employee(e).name} for e in PRESENTER_EMPLOYEES]
        if user.tier == "presenter"
        else [],
    }
