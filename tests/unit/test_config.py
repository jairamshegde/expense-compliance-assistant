from pathlib import Path

import pytest

from expense_compliance.config import ROOT, get_settings


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("expense_compliance.config.load_dotenv", lambda: None)
    for name in ("OPENAI_API_KEY", "MODEL", "CURRENT_EMPLOYEE_ID", "EXPENSES_FILE"):
        monkeypatch.delenv(name, raising=False)

    settings = get_settings()

    assert settings.openai_api_key is None
    assert settings.current_employee_id == "E1001"
    assert settings.expenses_file == ROOT / "var" / "expenses.json"


def test_environment_overrides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("expense_compliance.config.load_dotenv", lambda: None)
    monkeypatch.setenv("CURRENT_EMPLOYEE_ID", "E1002")
    monkeypatch.setenv("EXPENSES_FILE", str(tmp_path / "x.json"))

    settings = get_settings()

    assert settings.current_employee_id == "E1002"
    assert settings.expenses_file == tmp_path / "x.json"
