from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from expense_compliance.limits.counter import UsageCounter


def result(input_tokens: int, output_tokens: int, model: str | None) -> LLMResult:
    message = AIMessage(
        "ok",
        usage_metadata={
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        },
        response_metadata={"model_name": model} if model else {},
    )
    return LLMResult(generations=[[ChatGeneration(message=message)]])


def test_counter_sums_every_model_call() -> None:
    counter = UsageCounter()

    counter.on_llm_end(result(100, 20, "gpt-router"))
    counter.on_llm_end(result(300, 50, "gpt-agent"))
    counter.on_llm_end(result(7, 3, None))  # No model name: still counted.
    counter.on_llm_end(LLMResult(generations=[[]]))

    assert (counter.input_tokens, counter.output_tokens) == (407, 73)
