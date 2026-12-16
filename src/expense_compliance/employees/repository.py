"""Employee lookup from the seed file, until users arrive in M3.4."""

import json
from pathlib import Path

from expense_compliance.core.config import DATA_DIR
from expense_compliance.employees.models import Employee

EMPLOYEES_FILE = DATA_DIR / "seed" / "employees.json"


def get_employee(employee_id: str, path: Path = EMPLOYEES_FILE) -> Employee:
    for row in json.loads(path.read_text()):
        if row["employee_id"] == employee_id:
            return Employee.model_validate(row)
    raise LookupError(f"Unknown employee: {employee_id}")
