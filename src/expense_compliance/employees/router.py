"""Employee routes."""

from typing import Any

from fastapi import APIRouter

from expense_compliance.api.deps import ContextDep, ModelNameDep

router = APIRouter(tags=["employees"])


@router.get("/me")
async def me(context: ContextDep, model: ModelNameDep) -> dict[str, Any]:
    """The employee the assistant acts for, and the chat model in use."""
    employee = context.employee
    return {
        "employee_id": employee.employee_id,
        "name": employee.name,
        "title": employee.title,
        "model": model,
    }
