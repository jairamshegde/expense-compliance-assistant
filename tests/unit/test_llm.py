from dataclasses import replace
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from openai import OpenAI

from expense_compliance.core.config import Settings
from expense_compliance.core.llm import (
    ReasoningChatDeepSeek,
    make_chat_model,
    make_embeddings,
    make_openai_client,
)

OPENAI = Settings(
    llm_provider="openai",
    model="gpt-5-mini",
    reasoning_effort="low",
    openai_api_key="sk-test",
    deepseek_api_key=None,
    current_employee_id="E1001",
    expenses_file=Path("var/expenses.json"),
)
DEEPSEEK = replace(
    OPENAI, llm_provider="deepseek", model="deepseek-flash", deepseek_api_key="ds-test"
)


def test_openai_uses_stateless_responses_with_encrypted_reasoning() -> None:
    model = make_chat_model(OPENAI)

    assert isinstance(model, ChatOpenAI)
    assert model.use_responses_api is True
    assert model.store is False
    assert model.include == ["reasoning.encrypted_content"]
    assert model.reasoning == {"effort": "low"}


def test_deepseek_thinks_for_agents_and_not_for_routing() -> None:
    agent = make_chat_model(DEEPSEEK)
    router = make_chat_model(DEEPSEEK, for_routing=True)

    assert isinstance(agent, ReasoningChatDeepSeek)
    assert agent.extra_body == {"thinking": {"type": "enabled"}}
    assert agent.reasoning_effort == "low"
    assert isinstance(router, ReasoningChatDeepSeek)
    assert router.extra_body == {"thinking": {"type": "disabled"}}
    assert router.reasoning_effort is None


def test_deepseek_sends_earlier_reasoning_back() -> None:
    model = make_chat_model(DEEPSEEK)
    assert isinstance(model, ReasoningChatDeepSeek)
    call = {"name": "list_expenses", "args": {}, "id": "c1"}
    history = [
        SystemMessage("rules"),
        HumanMessage("show my expenses"),
        AIMessage("", tool_calls=[call], additional_kwargs={"reasoning_content": "first"}),
        ToolMessage("{}", tool_call_id="c1"),
        AIMessage("None found.", additional_kwargs={"reasoning_content": "second"}),
        HumanMessage("thanks"),
    ]

    payload = model._get_request_payload(history)

    sent = [m.get("reasoning_content") for m in payload["messages"]]
    assert sent == [None, None, "first", None, "second", None]


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        (replace(OPENAI, model=None), "MODEL"),
        (replace(OPENAI, openai_api_key=None), "OPENAI_API_KEY"),
        (replace(DEEPSEEK, deepseek_api_key=None), "DEEPSEEK_API_KEY"),
        (replace(OPENAI, llm_provider="mistral"), "LLM_PROVIDER"),
    ],
)
def test_missing_or_unknown_settings_fail_clearly(settings: Settings, message: str) -> None:
    with pytest.raises(RuntimeError, match=message):
        make_chat_model(settings)


def test_only_the_selected_providers_key_is_needed() -> None:
    make_chat_model(replace(OPENAI, deepseek_api_key=None))
    make_chat_model(replace(DEEPSEEK, openai_api_key=None))


def test_embeddings_use_openai_even_with_deepseek_chat() -> None:
    embeddings = make_embeddings(replace(DEEPSEEK, openai_api_key="sk-test"))

    assert isinstance(embeddings, OpenAIEmbeddings)
    assert embeddings.model == "text-embedding-3-small"


def test_embeddings_need_an_openai_key() -> None:
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        make_embeddings(replace(DEEPSEEK, openai_api_key=None))


def test_openai_client_needs_an_openai_key() -> None:
    assert isinstance(make_openai_client(DEEPSEEK), OpenAI)
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        make_openai_client(replace(DEEPSEEK, openai_api_key=None))


def test_max_output_tokens_reach_the_model() -> None:
    openai = make_chat_model(replace(OPENAI, max_output_tokens=800))
    deepseek = make_chat_model(replace(DEEPSEEK, max_output_tokens=800))

    assert isinstance(openai, ChatOpenAI)
    assert openai.max_tokens == 800
    assert isinstance(deepseek, ReasoningChatDeepSeek)
    assert deepseek.max_tokens == 800


def test_deepseek_streams_its_usage() -> None:
    """A custom base URL turns stream usage off, so the token ceiling would see nothing."""
    deepseek = make_chat_model(DEEPSEEK)

    assert isinstance(deepseek, ReasoningChatDeepSeek)
    assert deepseek.stream_usage is True


def test_every_client_has_a_timeout_and_two_retries() -> None:
    openai = make_chat_model(OPENAI)
    deepseek = make_chat_model(DEEPSEEK)
    embeddings = make_embeddings(OPENAI)
    client = make_openai_client(OPENAI)

    assert isinstance(openai, ChatOpenAI)
    assert isinstance(deepseek, ReasoningChatDeepSeek)
    assert isinstance(embeddings, OpenAIEmbeddings)
    for model in (openai, deepseek, embeddings):
        assert (model.request_timeout, model.max_retries) == (30, 2)
    assert (client.timeout, client.max_retries) == (30, 2)
