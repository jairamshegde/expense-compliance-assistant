"""Settings, read from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"


@dataclass(frozen=True)
class Settings:
    openai_api_key: str | None
    model: str | None
    current_employee_id: str
    expenses_file: Path


def get_settings() -> Settings:
    load_dotenv()
    employee_id = os.getenv("CURRENT_EMPLOYEE_ID")
    if not employee_id:
        # No fallback identity: a missing value must stop the run, not act as someone.
        raise RuntimeError("Set CURRENT_EMPLOYEE_ID in .env, for example E1001.")
    return Settings(
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        model=os.getenv("MODEL") or None,
        current_employee_id=employee_id,
        expenses_file=Path(os.getenv("EXPENSES_FILE") or ROOT / "var" / "expenses.json"),
    )
