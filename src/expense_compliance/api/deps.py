"""What routes receive, read from `app.state`. `create_app` sets the state; tests can override
any of these with `app.dependency_overrides`."""

from typing import Annotated

from fastapi import Depends, Request

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.orchestration.supervisor import App


def get_graph(request: Request) -> App:
    graph: App = request.app.state.graph
    return graph


def get_context(request: Request) -> AgentContext:
    context: AgentContext = request.app.state.context
    return context


def get_titles(request: Request) -> dict[str, str]:
    """Titles the user chose. Others come from the first message."""
    titles: dict[str, str] = request.app.state.titles
    return titles


def get_model_name(request: Request) -> str | None:
    model: str | None = request.app.state.model
    return model


GraphDep = Annotated[App, Depends(get_graph)]
ContextDep = Annotated[AgentContext, Depends(get_context)]
TitlesDep = Annotated[dict[str, str], Depends(get_titles)]
ModelNameDep = Annotated[str | None, Depends(get_model_name)]
