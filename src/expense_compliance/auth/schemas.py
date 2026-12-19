"""Request bodies for the login routes."""

from pydantic import BaseModel, Field

from expense_compliance.core.config import Provider


class EmployeeRequest(BaseModel):
    employee_id: str = Field(max_length=16)


class ProviderRequest(BaseModel):
    provider: Provider


class LoginRequest(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)
