"""Counts the LLM calls, tokens and time of a case."""

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from langchain_core.tracers.context import register_configure_hook

# USD per million tokens: input, cached input, output.
Prices = tuple[float, ...]


class Meter(BaseCallbackHandler):
    """Sums every chat model call it sees. A failed call counts as a call without tokens."""

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self.calls = 0
        self.input_tokens = 0
        self.cached_tokens = 0
        self.output_tokens = 0
        self.latency_ms = 0

    def on_chat_model_start(self, *args: Any, **kwargs: Any) -> None:
        with self._lock:
            self.calls += 1

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        for generation in (g for row in response.generations for g in row):
            message = generation.message if isinstance(generation, ChatGeneration) else None
            usage = message.usage_metadata if isinstance(message, AIMessage) else None
            if usage:
                with self._lock:
                    self.input_tokens += usage["input_tokens"]
                    self.output_tokens += usage["output_tokens"]
                    details = usage.get("input_token_details") or {}
                    self.cached_tokens += details.get("cache_read") or 0

    def facts(self) -> dict[str, int]:
        return {
            "llm_calls": self.calls,
            "input_tokens": self.input_tokens,
            "cached_tokens": self.cached_tokens,
            "output_tokens": self.output_tokens,
            "latency_ms": self.latency_ms,
        }


_meter: ContextVar[Meter | None] = ContextVar("eval_meter", default=None)
register_configure_hook(_meter, inheritable=True)


@contextmanager
def metered() -> Iterator[Meter]:
    """Count every LLM call made inside the block, also by agents that take no callbacks."""
    meter = Meter()
    token = _meter.set(meter)
    start = time.perf_counter()
    try:
        yield meter
    finally:
        meter.latency_ms = round((time.perf_counter() - start) * 1000)
        _meter.reset(token)


def cost_usd(row: dict[str, Any], prices: Prices) -> float:
    price_in, price_cached, price_out = prices
    uncached = row["input_tokens"] - row["cached_tokens"]
    return (
        float(
            uncached * price_in
            + row["cached_tokens"] * price_cached
            + row["output_tokens"] * price_out
        )
        / 1e6
    )
