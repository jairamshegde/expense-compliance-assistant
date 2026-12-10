from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from expense_compliance.retrieval.policy_index import build_policy_index
from tests.unit.test_llm import OPENAI


def build(tmp_path: Path, chunk_context: str, llm: Any = None) -> Any:
    settings = replace(
        OPENAI,
        chunk_context=chunk_context,
        embeddings_cache=tmp_path / "e.json",
        context_cache=tmp_path / "c.json",
    )
    return build_policy_index(settings, llm, DeterministicFakeEmbedding(size=8))


def test_no_context(tmp_path: Path) -> None:
    index = build(tmp_path, "none")

    assert len(index.chunks) == 43
    assert {c.context for c in index.chunks} == {""}


def test_heading_context(tmp_path: Path) -> None:
    index = build(tmp_path, "heading")

    assert index.chunks[0].context == "Section 1 Purpose and scope > 1.1"


def test_llm_context(tmp_path: Path) -> None:
    llm = RunnableLambda(lambda _: AIMessage("Written context."))

    index = build(tmp_path, "llm", llm)

    assert {c.context for c in index.chunks} == {"Written context."}
    assert (tmp_path / "c.json").exists()


def test_llm_context_needs_a_model(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="llm"):
        build(tmp_path, "llm", None)
