"""Rewrite a follow-up question into a standalone query before retrieval."""

from collections.abc import Sequence

from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import AIMessage, AnyMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import Runnable

# The last 10 turns. With 3, the RAG eval lost a city named 5 turns earlier (ADR-0003).
HISTORY_LINES = 20

REWRITE_RULES = """Rewrite the user's latest message as one standalone question about
Halden & Co's expense policy. Use the conversation to fill in what the message leaves out,
such as the city, the expense or the amount. Keep the user's meaning and do not answer it.
Return only the question."""


def standalone_question(
    llm: Runnable[LanguageModelInput, BaseMessage],
    history: Sequence[AnyMessage],
    question: str,
) -> str:
    """The question itself when there is no conversation yet, so no LLM call is made."""
    conversation = transcript(history)
    if not conversation:
        return question
    prompt = [
        SystemMessage(REWRITE_RULES),
        HumanMessage(f"Conversation:\n{conversation}\n\nLatest message: {question}"),
    ]
    return llm.invoke(prompt).text.strip() or question


def transcript(history: Sequence[AnyMessage], lines: int = HISTORY_LINES) -> str:
    """The last user and assistant texts, one per line. Tool calls and results are left out."""
    out = []
    for m in history:
        if isinstance(m, HumanMessage):
            out.append(f"User: {m.text}")
        elif isinstance(m, AIMessage) and m.text and not m.tool_calls:
            out.append(f"Assistant: {m.text}")
    return "\n".join(out[-lines:])
