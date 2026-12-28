"""What routes receive, read from `app.state`. `create_app` sets the state; tests can override
any of these with `app.dependency_overrides`."""

from typing import Annotated

from fastapi import Depends, Request

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.approvals.store import ApprovalLog
from expense_compliance.auth.dependencies import CurrentUserDep
from expense_compliance.auth.limits import LoginAttempts
from expense_compliance.auth.store import UserStore
from expense_compliance.conversations.store import Owner, ThreadStore
from expense_compliance.core.config import Provider, graph_key
from expense_compliance.employees.repository import get_employee
from expense_compliance.limits.running import RunningSessions
from expense_compliance.limits.store import UsageStore
from expense_compliance.orchestration.supervisor import App
from expense_compliance.sandboxes.store import SandboxStore


def get_provider(request: Request, user: CurrentUserDep) -> Provider:
    """The session's provider for new conversations. A session left on a fallback that is no
    longer configured, after a restart, uses the primary model."""
    if graph_key(user.tier, user.provider) in request.app.state.graphs:
        return user.provider
    return "primary"


ProviderDep = Annotated[Provider, Depends(get_provider)]


def get_graph(request: Request, user: CurrentUserDep, provider: ProviderDep) -> App:
    """The graph for a new conversation: the user's tier, on the session's provider."""
    graph: App = request.app.state.graphs[graph_key(user.tier, provider)]
    return graph


def get_approvals(request: Request, user: CurrentUserDep) -> ApprovalLog:
    """The delete decisions of the token's sandbox."""
    approvals: ApprovalLog = request.app.state.approvals_for(user.sid)
    return approvals


ApprovalsDep = Annotated[ApprovalLog, Depends(get_approvals)]


def get_context(request: Request, user: CurrentUserDep, approvals: ApprovalsDep) -> AgentContext:
    """Who the agent acts for: the employee in the verified token, never the request body,
    with the expenses of the token's sandbox."""
    repo = request.app.state.expenses_for(user.sid)
    return AgentContext(employee=get_employee(user.employee_id), repo=repo, approvals=approvals)


def get_owner(user: CurrentUserDep) -> Owner:
    """The owner of the threads this request may see: the session's sandbox and employee."""
    return Owner(user.sid, user.employee_id)


def get_threads(request: Request) -> ThreadStore:
    threads: ThreadStore = request.app.state.threads
    return threads


def get_model_name(request: Request, user: CurrentUserDep, provider: ProviderDep) -> str | None:
    model: str | None = request.app.state.models.get(graph_key(user.tier, provider))
    return model


def get_users(request: Request) -> UserStore:
    users: UserStore = request.app.state.users
    return users


def get_sandboxes(request: Request) -> SandboxStore:
    sandboxes: SandboxStore = request.app.state.sandboxes
    return sandboxes


def get_usage(request: Request) -> UsageStore:
    usage: UsageStore = request.app.state.usage
    return usage


def get_running(request: Request) -> RunningSessions:
    running: RunningSessions = request.app.state.running
    return running


def get_jwt_secret(request: Request) -> str:
    secret: str = request.app.state.jwt_secret
    return secret


def get_login_attempts(request: Request) -> LoginAttempts:
    attempts: LoginAttempts = request.app.state.login_attempts
    return attempts


GraphDep = Annotated[App, Depends(get_graph)]
ContextDep = Annotated[AgentContext, Depends(get_context)]
ThreadsDep = Annotated[ThreadStore, Depends(get_threads)]
OwnerDep = Annotated[Owner, Depends(get_owner)]
ModelNameDep = Annotated[str | None, Depends(get_model_name)]
UsersDep = Annotated[UserStore, Depends(get_users)]
SandboxesDep = Annotated[SandboxStore, Depends(get_sandboxes)]
UsageDep = Annotated[UsageStore, Depends(get_usage)]
RunningDep = Annotated[RunningSessions, Depends(get_running)]
JwtSecretDep = Annotated[str, Depends(get_jwt_secret)]
LoginAttemptsDep = Annotated[LoginAttempts, Depends(get_login_attempts)]
