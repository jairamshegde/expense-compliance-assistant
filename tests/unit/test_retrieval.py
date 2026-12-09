import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding, Embeddings
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from expense_compliance.retrieval.bm25 import BM25, tokenize
from expense_compliance.retrieval.chunking import Chunk, load_policy, section_chunks
from expense_compliance.retrieval.embeddings import CachedEmbeddings
from expense_compliance.retrieval.rewrite import standalone_question
from expense_compliance.retrieval.search import Hit, Index, Ranking, rerank, rrf

CHUNKS = section_chunks(load_policy())


def ids(hits: list[Hit]) -> list[str]:
    return [h.chunk.section_ids[0] for h in hits]


class CountingEmbeddings(Embeddings):
    def __init__(self) -> None:
        self.inner = DeterministicFakeEmbedding(size=16)
        self.documents: list[str] = []
        self.queries: list[str] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.documents.extend(texts)
        return self.inner.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        return self.inner.embed_query(text)


# BM25


def test_tokenize_keeps_decimals_and_section_ids() -> None:
    assert tokenize("Reimbursed at 0.67 per mile (see 4.2).") == [
        "reimbursed",
        "at",
        "0.67",
        "per",
        "mile",
        "see",
        "4.2",
    ]


def test_bm25_ranks_the_exact_term_first() -> None:
    index = BM25([c.text for c in CHUNKS])

    scores = index.scores("minibar")
    best = max(range(len(CHUNKS)), key=scores.__getitem__)

    assert CHUNKS[best].section_ids[0] in {"6.2", "11"}
    assert all(s >= 0 for s in scores)


def test_bm25_scores_zero_for_unknown_words() -> None:
    assert set(BM25(["a b", "c d"]).scores("zebra")) == {0.0}


# Fusion


def test_rrf_rewards_agreement_between_rankings() -> None:
    fused = rrf([[0, 1, 2], [1, 0, 2]], k=60)

    assert [i for i, _ in fused][:2] in ([0, 1], [1, 0])
    assert fused[-1][0] == 2
    assert fused[0][1] == pytest.approx(1 / 61 + 1 / 62)


# Embedding cache


def test_cache_embeds_each_text_once_across_runs(tmp_path: Path) -> None:
    inner = CountingEmbeddings()
    path = tmp_path / "cache.json"

    first = CachedEmbeddings(inner, "m1", path).embed_documents(["a", "b"])
    second = CachedEmbeddings(inner, "m1", path).embed_documents(["a", "b", "c"])

    assert inner.documents == ["a", "b", "c"]
    assert second[:2] == first


def test_cache_key_includes_the_model(tmp_path: Path) -> None:
    inner = CountingEmbeddings()
    path = tmp_path / "cache.json"

    CachedEmbeddings(inner, "m1", path).embed_documents(["a"])
    CachedEmbeddings(inner, "m2", path).embed_documents(["a"])

    assert inner.documents == ["a", "a"]
    assert "a" not in json.loads(path.read_text())  # keys are hashes, not text


# Index


def test_vector_search_finds_an_identical_text() -> None:
    index = Index(CHUNKS, DeterministicFakeEmbedding(size=32))
    target = CHUNKS[10]

    hits = index.search(target.text, method="vector", k=3)

    assert hits[0].chunk == target
    assert hits[0].score == pytest.approx(1.0)


def test_every_method_returns_k_distinct_chunks() -> None:
    index = Index(CHUNKS, DeterministicFakeEmbedding(size=32))

    for method in ("bm25", "vector", "hybrid"):
        hits = index.search("What is the hotel limit in London?", method=method, k=5)
        assert len(hits) == 5
        assert len(set(ids(hits))) == 5


def test_hybrid_with_rerank_uses_the_reranker_order() -> None:
    index = Index(CHUNKS, DeterministicFakeEmbedding(size=32))
    pool = index.search("hotel limit", method="hybrid", k=10)

    def reranker(_: Any) -> Ranking:
        return Ranking(passage_ids=[3, 0])

    hits = index.search("hotel limit", method="hybrid", k=5, reranker=RunnableLambda(reranker))

    assert ids(hits)[:2] == [ids(pool)[3], ids(pool)[0]]
    assert len(hits) == 5


def test_unknown_method_is_rejected() -> None:
    index = Index(CHUNKS[:3], DeterministicFakeEmbedding(size=8))

    with pytest.raises(ValueError):
        index.search("x", method="magic", k=1)


# Re-ranking


def hits(n: int) -> list[Hit]:
    return [Hit(Chunk(f"text {i}", (str(i),), "3.2"), 1.0) for i in range(n)]


def test_rerank_puts_chosen_passages_first_and_keeps_the_rest() -> None:
    ranked = rerank(RunnableLambda(lambda _: Ranking(passage_ids=[2, 2, 9, 1])), "q", hits(4), 4)

    assert ids(ranked) == ["2", "1", "0", "3"]  # duplicate and unknown ids are ignored


def test_rerank_keeps_the_order_when_the_reranker_fails() -> None:
    def broken(_: Any) -> Ranking:
        raise ValueError("bad output")

    assert ids(rerank(RunnableLambda(broken), "q", hits(4), 3)) == ["0", "1", "2"]


# Query rewriting


def test_a_first_question_is_not_rewritten() -> None:
    def fail(_: Any) -> AIMessage:
        raise AssertionError("no LLM call expected")

    assert standalone_question(RunnableLambda(fail), [], "What is the tip limit?") == (
        "What is the tip limit?"
    )


def test_a_follow_up_is_rewritten_from_the_conversation() -> None:
    prompts: list[Any] = []

    def llm(messages: Any) -> AIMessage:
        prompts.append(messages)
        return AIMessage(" What's the hotel limit in Boston? ")

    history = [HumanMessage("What's the hotel limit in London?"), AIMessage("300 per night.")]

    result = standalone_question(RunnableLambda(llm), history, "and in Boston?")

    assert result == "What's the hotel limit in Boston?"
    assert "hotel limit in London" in prompts[0][-1].text
    assert "and in Boston?" in prompts[0][-1].text


def test_an_empty_rewrite_falls_back_to_the_question() -> None:
    history = [HumanMessage("Hi"), AIMessage("Hello")]

    assert standalone_question(RunnableLambda(lambda _: AIMessage("")), history, "q") == "q"


# Tracing


def test_search_records_a_retriever_span(monkeypatch: pytest.MonkeyPatch) -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from expense_compliance.retrieval import search

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(search, "tracer", provider.get_tracer("test"))
    index = Index(CHUNKS, DeterministicFakeEmbedding(size=8))

    found = index.search("Boston hotel limit", k=2, original_question="and in Boston?")

    [span] = exporter.get_finished_spans()
    attrs = dict(span.attributes or {})
    assert span.name == "retrieve"
    assert attrs["openinference.span.kind"] == "RETRIEVER"
    assert attrs["input.value"] == "Boston hotel limit"
    assert json.loads(str(attrs["metadata"]))["original_question"] == "and in Boston?"
    assert attrs["retrieval.documents.0.document.id"] == found[0].chunk.section_ids[0]
    assert "retrieval.documents.2.document.id" not in attrs
