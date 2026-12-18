"""Reset: the session's conversations go and its expenses return to the sample data."""

from fastapi import APIRouter, Depends, Response

from expense_compliance.api.deps import GraphDep, SandboxesDep, ThreadsDep
from expense_compliance.auth.dependencies import CurrentUserDep, current_user
from expense_compliance.conversations.service import checkpointer

router = APIRouter(tags=["sandboxes"], dependencies=[Depends(current_user)])


@router.post("/reset", status_code=204)
async def reset(
    user: CurrentUserDep, graph: GraphDep, threads: ThreadsDep, sandboxes: SandboxesDep
) -> Response:
    """Keeps the session id, so a reset never gives a session more turns.

    Not one transaction: if it stops part way, running it again finishes the job.
    """
    for thread_id in await threads.delete_sandbox(user.sid):
        await checkpointer(graph).adelete_thread(thread_id)
    await sandboxes.refill(user.sid)
    return Response(status_code=204)
