"""Counts the tokens of every model call in one run."""

import threading
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult


class UsageCounter(BaseCallbackHandler):
    """Sums `usage_metadata` over every model call of a run: router, agents and policy.

    LangChain's UsageMetadataCallbackHandler skips a response without a model name; this
    counts every response, so the daily ceiling never misses tokens.
    """

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self.input_tokens = 0
        self.output_tokens = 0

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        for generations in response.generations:
            for generation in generations:
                if not isinstance(generation, ChatGeneration):
                    continue
                message = generation.message
                usage = message.usage_metadata if isinstance(message, AIMessage) else None
                if usage:
                    with self._lock:
                        self.input_tokens += usage["input_tokens"]
                        self.output_tokens += usage["output_tokens"]
