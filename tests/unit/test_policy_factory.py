from dataclasses import replace
from pathlib import Path

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding

from expense_compliance.agents.policy import factory
from expense_compliance.agents.policy.workflow import Retrieval
from tests.integration.fakes import FakeToolModel
from tests.unit.test_llm import OPENAI

LLM = FakeToolModel(messages=iter([]))


def test_stuffing_by_default_makes_no_retrieval_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(factory, "make_embeddings", lambda s: pytest.fail("embeddings built"))

    agent = factory.build_policy_agent(OPENAI, LLM)

    assert agent.context([]).section_ids[:2] == ("1.1", "1.2")


def test_retrieval_uses_the_retrieval_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(factory, "make_embeddings", lambda s: DeterministicFakeEmbedding(size=8))
    settings = replace(
        OPENAI,
        policy_context="retrieval",
        chunk_context="none",
        retrieval_method="bm25",
        rerank=False,
        embeddings_cache=tmp_path / "e.json",
    )

    agent = factory.build_policy_agent(settings, LLM)

    assert isinstance(agent.context, Retrieval)
    assert agent.context.method == "bm25"
    assert agent.context.reranker is None


def test_a_relevance_threshold_needs_reranking() -> None:
    settings = replace(OPENAI, policy_context="retrieval", rerank=False, policy_min_relevance=0.3)

    with pytest.raises(RuntimeError, match="POLICY_MIN_RELEVANCE"):
        factory.build_policy_agent(settings, LLM)
