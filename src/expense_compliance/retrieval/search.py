"""Search over policy chunks: BM25, vectors, or both fused with reciprocal rank fusion, with
optional LLM re-ranking. Every search records a `retrieve` span."""

import json
import logging
import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable
from opentelemetry import trace
from opentelemetry.trace import Span
from pydantic import BaseModel, Field

from expense_compliance.retrieval.bm25 import BM25
from expense_compliance.retrieval.chunking import Chunk

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

METHODS = ("bm25", "vector", "hybrid")
RRF_K = 60  # The usual constant; it damps the weight of the very top ranks.
RERANK_POOL = 10  # Candidates the re-ranker sees.

Reranker = Runnable[LanguageModelInput, Any]

RERANK_RULES = """You rank passages from Halden & Co's expense policy by how well they help
answer an employee's question. Return the ids of the passages that help, most useful first.
Leave out passages that don't help."""


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float  # BM25 score, cosine similarity, or fused RRF score, depending on the method.


class Ranking(BaseModel):
    passage_ids: list[int] = Field(description="Ids of the helpful passages, most useful first.")


def make_reranker(llm: BaseChatModel) -> Reranker:
    return llm.with_structured_output(Ranking)


def rrf(rankings: list[list[int]], k: int = RRF_K) -> list[tuple[int, float]]:
    """Fuse rankings of item ids: each item scores the sum of 1 / (k + rank)."""
    scores: dict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] += 1 / (k + rank)
    return sorted(scores.items(), key=lambda pair: -pair[1])


def rerank(reranker: Reranker, query: str, hits: list[Hit], k: int) -> list[Hit]:
    """The chosen passages first, then the rest in their original order. Any failure keeps the
    original order."""
    passages = "\n\n".join(f"[{i}] {h.chunk.text}" for i, h in enumerate(hits))
    prompt = [
        SystemMessage(RERANK_RULES),
        HumanMessage(f"Question: {query}\n\nPassages:\n\n{passages}"),
    ]
    try:
        chosen = Ranking.model_validate(reranker.invoke(prompt)).passage_ids
    except Exception:
        logger.exception("Re-ranking failed; keeping the retrieval order")
        return hits[:k]
    order = [i for i in dict.fromkeys(chosen) if 0 <= i < len(hits)]
    order += [i for i in range(len(hits)) if i not in order]
    return [hits[i] for i in order[:k]]


def _unit(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norm for x in vector]


class Index:
    def __init__(self, chunks: list[Chunk], embeddings: Embeddings) -> None:
        self.chunks = chunks
        self.embeddings = embeddings
        self.bm25 = BM25([c.text for c in chunks])
        self.vectors = [_unit(v) for v in embeddings.embed_documents([c.text for c in chunks])]

    def _bm25(self, query: str) -> list[tuple[int, float]]:
        scores = self.bm25.scores(query)
        return sorted(enumerate(scores), key=lambda pair: -pair[1])

    def _vector(self, query: str) -> list[tuple[int, float]]:
        q = _unit(self.embeddings.embed_query(query))
        scores = [sum(a * b for a, b in zip(q, v, strict=True)) for v in self.vectors]
        return sorted(enumerate(scores), key=lambda pair: -pair[1])

    def _ranking(self, query: str, method: str) -> list[tuple[int, float]]:
        if method == "bm25":
            return self._bm25(query)
        if method == "vector":
            return self._vector(query)
        if method == "hybrid":
            rankings = [self._bm25(query), self._vector(query)]
            return rrf([[i for i, _ in r] for r in rankings])
        raise ValueError(f"Unknown method {method!r}. Use one of: {', '.join(METHODS)}.")

    def search(
        self,
        query: str,
        method: str = "hybrid",
        k: int = 5,
        reranker: Reranker | None = None,
        original_question: str | None = None,
    ) -> list[Hit]:
        """Top k chunks. With a re-ranker, the top RERANK_POOL are re-ordered first.
        `original_question` is the user's wording when `query` is a rewrite of it."""
        with tracer.start_as_current_span("retrieve") as span:
            ranking = self._ranking(query, method)
            hits = [Hit(self.chunks[i], score) for i, score in ranking]
            if reranker is not None:
                hits = rerank(reranker, query, hits[: max(k, RERANK_POOL)], k)
            hits = hits[:k]
            meta = {"method": method, "k": k, "rerank": reranker is not None}
            if original_question is not None:
                meta["original_question"] = original_question
            _record(span, query, meta, hits)
            return hits


def _record(span: Span, query: str, meta: dict[str, Any], hits: list[Hit]) -> None:
    """OpenInference retriever attributes, so Phoenix shows the documents and scores."""
    span.set_attribute("openinference.span.kind", "RETRIEVER")
    span.set_attribute("input.value", query)
    span.set_attribute("metadata", json.dumps(meta))
    for i, hit in enumerate(hits):
        prefix = f"retrieval.documents.{i}.document"
        span.set_attribute(f"{prefix}.id", ",".join(hit.chunk.section_ids))
        span.set_attribute(f"{prefix}.score", hit.score)
        span.set_attribute(f"{prefix}.content", hit.chunk.text)
