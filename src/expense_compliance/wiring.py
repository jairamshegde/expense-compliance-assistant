"""Builds the app and its run context from settings, for the terminal and web clients."""

import shutil
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.agents.policy.factory import build_policy_agent
from expense_compliance.core.config import DATA_DIR, Settings
from expense_compliance.core.llm import make_chat_model
from expense_compliance.employees.repository import get_employee
from expense_compliance.expenses.repository import JsonExpenseRepository
from expense_compliance.orchestration.router import make_router
from expense_compliance.orchestration.supervisor import App, build_app

SEED_FILE = DATA_DIR / "seed" / "team_expenses.json"


def seed_if_missing(path: Path, seed: Path = SEED_FILE) -> bool:
    """Start a new store from the team seed data. Returns True if it copied the seed."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(seed, path)
    return True


def build_from_settings(
    settings: Settings, checkpointer: BaseCheckpointSaver[Any]
) -> tuple[App, AgentContext]:
    """The app for the configured employee and the JSON expense store."""
    employee = get_employee(settings.current_employee_id)
    agent_llm = make_chat_model(settings)
    # Structured output: DeepSeek runs with thinking off for the router and policy answers.
    structured_llm = make_chat_model(settings, for_routing=True)
    policy = build_policy_agent(settings, structured_llm)
    app = build_app(agent_llm, make_router(structured_llm), checkpointer, policy)
    context = AgentContext(employee=employee, repo=JsonExpenseRepository(settings.expenses_file))
    return app, context
