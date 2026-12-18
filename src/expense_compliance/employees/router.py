"""Employee routes."""

from typing import Any

from fastapi import APIRouter, Depends

from expense_compliance.api.deps import ContextDep, ModelNameDep
from expense_compliance.auth.dependencies import CurrentUserDep, current_user

router = APIRouter(tags=["employees"], dependencies=[Depends(current_user)])


@router.get("/me")
async def me(context: ContextDep, user: CurrentUserDep, model: ModelNameDep) -> dict[str, Any]:
    """The logged-in account, the employee the assistant acts for, and the chat model in use."""
    employee = context.employee
    return {
        "username": user.username,
        "tier": user.tier,
        "employee_id": employee.employee_id,
        "name": employee.name,
        "title": employee.title,
        "model": model,
    }
