"""Chat model factory. Provider, model and reasoning effort come from settings.

Both providers run reasoning models with tools, and both need the model's earlier reasoning
sent back with the conversation. See docs/adr/0002-model-providers-and-reasoning-replay.md.
"""

from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage
from langchain_deepseek import ChatDeepSeek
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from openai import OpenAI
from pydantic import SecretStr

from expense_compliance.core.config import Settings

PROVIDERS = ("openai", "deepseek")

# The clients wait 600 s by default. A stream that sends nothing for this long fails too.
TIMEOUT_SECONDS = 30
# With backoff, for timeouts, connection errors, rate limits and server errors.
MAX_RETRIES = 2


class ReasoningChatDeepSeek(ChatDeepSeek):
    """ChatDeepSeek that sends earlier `reasoning_content` back.

    With tools, DeepSeek's thinking mode requires the reasoning of every earlier assistant
    message in each request, or it returns a 400 error. ChatDeepSeek reads that reasoning
    into `additional_kwargs` but does not send it back.
    """

    def _get_request_payload(
        self, input_: LanguageModelInput, *, stop: list[str] | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        messages = self._convert_input(input_).to_messages()
        for message, sent in zip(messages, payload["messages"], strict=True):
            if isinstance(message, AIMessage):
                reasoning = message.additional_kwargs.get("reasoning_content")
                if reasoning:
                    sent["reasoning_content"] = reasoning
        return payload


def make_chat_model(settings: Settings, *, for_routing: bool = False) -> BaseChatModel:
    """Build the chat model. `for_routing` turns DeepSeek's thinking off for the router,
    which forces a tool call for structured output."""
    if not settings.model:
        raise RuntimeError("Set MODEL in .env.")
    if settings.llm_provider == "openai":
        return ChatOpenAI(
            model=settings.model,
            api_key=SecretStr(_require(settings.openai_api_key, "OPENAI_API_KEY")),
            use_responses_api=True,
            output_version="responses/v1",
            # Stateless: OpenAI keeps nothing, and the encrypted reasoning travels with
            # our own message history, so any checkpointer or process can continue a run.
            store=False,
            include=["reasoning.encrypted_content"],
            reasoning={"effort": settings.reasoning_effort},
            max_completion_tokens=settings.max_output_tokens,
            timeout=TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,
        )
    if settings.llm_provider == "deepseek":
        thinking = "disabled" if for_routing else "enabled"
        return ReasoningChatDeepSeek(
            model=settings.model,
            api_key=SecretStr(_require(settings.deepseek_api_key, "DEEPSEEK_API_KEY")),
            reasoning_effort=None if for_routing else settings.reasoning_effort,
            extra_body={"thinking": {"type": thinking}},
            max_tokens=settings.max_output_tokens,
            # Off by default for a custom base URL; the daily token ceiling needs it.
            stream_usage=True,
            timeout=TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,
        )
    raise RuntimeError(
        f"Unknown LLM_PROVIDER {settings.llm_provider!r}. Use one of: {', '.join(PROVIDERS)}."
    )


def make_embeddings(settings: Settings) -> Embeddings:
    """OpenAI embeddings, whichever provider serves chat."""
    return OpenAIEmbeddings(
        model=settings.embedding_model,
        api_key=SecretStr(_require(settings.openai_api_key, "OPENAI_API_KEY")),
        timeout=TIMEOUT_SECONDS,
        max_retries=MAX_RETRIES,
    )


def make_openai_client(settings: Settings) -> OpenAI:
    """Plain OpenAI client, for APIs LangChain doesn't wrap, such as Decisions."""
    return OpenAI(
        api_key=_require(settings.openai_api_key, "OPENAI_API_KEY"),
        timeout=TIMEOUT_SECONDS,
        max_retries=MAX_RETRIES,
    )


def _require(value: str | None, name: str) -> str:
    if not value:
        raise RuntimeError(f"Set {name} in .env.")
    return value
