"""Settings, read from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
DEFAULT_EMPLOYEE_ID = "E1001"


@dataclass(frozen=True)
class Settings:
    openai_api_key: str | None
    model: str | None
    current_employee_id: str
    expenses_file: Path


def get_settings() -> Settings:
    load_dotenv()
    return Settings(
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        model=os.getenv("MODEL") or None,
        current_employee_id=os.getenv("CURRENT_EMPLOYEE_ID") or DEFAULT_EMPLOYEE_ID,
        expenses_file=Path(os.getenv("EXPENSES_FILE") or ROOT / "var" / "expenses.json"),
    )
