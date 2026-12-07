from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel


class FakeToolModel(GenericFakeChatModel):
    """Replays fixed replies. Tools are accepted and ignored."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self
