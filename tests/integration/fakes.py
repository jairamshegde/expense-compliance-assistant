import json
import re
from collections.abc import Iterator
from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk


class FakeToolModel(GenericFakeChatModel):
    """Replays fixed replies. Tools are accepted and ignored. When streamed, the text comes
    word by word and the tool calls as one chunk, which the parent class leaves out. Token
    usage, when the reply has it, comes last, as real providers send it."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self

    def _stream(
        self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
    ) -> Iterator[ChatGenerationChunk]:
        message = self._generate(messages, stop=stop, **kwargs).generations[0].message
        for token in re.split(r"(\s)", message.text) if message.text else []:
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=token, id=message.id))
            if run_manager:
                run_manager.on_llm_new_token(token, chunk=chunk)
            yield chunk
        calls = getattr(message, "tool_calls", [])
        if calls:
            tool_chunks = [
                {"name": c["name"], "args": json.dumps(c["args"]), "id": c["id"], "index": i}
                for i, c in enumerate(calls)
            ]
            yield ChatGenerationChunk(
                message=AIMessageChunk(content="", tool_call_chunks=tool_chunks, id=message.id)
            )
        usage = getattr(message, "usage_metadata", None)
        if usage:
            yield ChatGenerationChunk(
                message=AIMessageChunk(content="", usage_metadata=usage, id=message.id)
            )
