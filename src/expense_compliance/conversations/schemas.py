"""Request bodies for the conversation routes."""

from pydantic import BaseModel, ConfigDict, Field

from expense_compliance.agents.expense.state import ApprovalDecision


class ChatRequest(BaseModel):
    # The example starts a conversation: an example thread_id would join every try to one.
    model_config = ConfigDict(json_schema_extra={"examples": [{"message": "Add 4 for coffee"}]})

    thread_id: str | None = None  # Leave empty to start a conversation.
    message: str = Field(min_length=1)


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=100)


class ResumeRequest(ApprovalDecision):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"thread_id": "from X-Thread-Id", "decision": "approve"}]}
    )

    thread_id: str
