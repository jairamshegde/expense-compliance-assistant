"""The cap on one user message, counted in model tokens before any LLM call."""

from functools import cache

import tiktoken
from fastapi import HTTPException

MAX_MESSAGE_TOKENS = 200
# No 200-token message is this long, so a longer one is refused without encoding it.
MAX_MESSAGE_CHARS = 4000


@cache
def _encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("o200k_base")


def count_tokens(text: str) -> int:
    return len(_encoding().encode(text))


def check_message(text: str | None) -> None:
    """Refuses a message over the cap with 422."""
    if text and (len(text) > MAX_MESSAGE_CHARS or count_tokens(text) > MAX_MESSAGE_TOKENS):
        raise HTTPException(422, f"Keep your message under {MAX_MESSAGE_TOKENS} tokens.")
