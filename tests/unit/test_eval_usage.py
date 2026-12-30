import time
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.messages.ai import UsageMetadata

from evals.usage import cost_usd, metered
from tests.integration.fakes import FakeToolModel

USAGE = UsageMetadata(
    input_tokens=1000,
    output_tokens=100,
    total_tokens=1100,
    input_token_details={"cache_read": 500},
)


class DownModel(FakeToolModel):
    def _generate(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("down")


def test_calls_and_tokens_are_counted_without_passing_a_callback() -> None:
    model = FakeToolModel(messages=iter([AIMessage("a", usage_metadata=USAGE)] * 2))

    with metered() as meter:
        model.invoke("hi")
        model.invoke("hi")

    facts = meter.facts()
    assert facts.pop("latency_ms") >= 0
    assert facts == {
        "llm_calls": 2,
        "input_tokens": 2000,
        "cached_tokens": 1000,
        "output_tokens": 200,
    }


def test_a_failed_call_counts_as_a_call() -> None:
    with metered() as meter, pytest.raises(RuntimeError, match="down"):
        DownModel(messages=iter([])).invoke("hi")

    assert meter.calls == 1
    assert meter.input_tokens == 0


def test_calls_outside_the_block_are_not_counted() -> None:
    with metered() as meter:
        pass

    FakeToolModel(messages=iter([AIMessage("a")])).invoke("hi")

    assert meter.calls == 0


def test_the_time_is_recorded_when_the_block_raises() -> None:
    with pytest.raises(ValueError), metered() as meter:
        time.sleep(0.02)
        raise ValueError

    assert meter.latency_ms >= 10


def test_cost_charges_cached_tokens_at_their_own_price() -> None:
    row = {"input_tokens": 1000, "cached_tokens": 500, "output_tokens": 100}

    # 500 * 1.0 + 500 * 0.1 + 100 * 10.0 = 1,550 per million tokens.
    assert cost_usd(row, (1.0, 0.1, 10.0)) == pytest.approx(0.00155)
