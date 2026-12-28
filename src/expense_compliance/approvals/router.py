"""The delete decisions of the session's employee."""

import datetime as dt
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends

from expense_compliance.api.deps import ApprovalsDep
from expense_compliance.auth.dependencies import CurrentUserDep, current_user

router = APIRouter(tags=["approvals"], dependencies=[Depends(current_user)])


@router.get("/approvals")
def list_approvals(approvals: ApprovalsDep, user: CurrentUserDep) -> list[dict[str, Any]]:
    """Newest first. Includes decisions from conversations that were deleted since."""
    return [
        asdict(row) | {"decided_at": row.decided_at.astimezone(dt.UTC).isoformat()}
        for row in approvals.recent(user.employee_id)
    ]
