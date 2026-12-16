import pytest

from expense_compliance.employees.repository import get_employee


def test_get_employee() -> None:
    employee = get_employee("E1001")

    assert employee.name == "Priya Sharma"
    assert employee.home_city == "Chicago"


def test_unknown_employee_raises() -> None:
    with pytest.raises(LookupError):
        get_employee("E9999")
