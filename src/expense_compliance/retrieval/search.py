"""Search over policy chunks: BM25, vectors, or both fused with reciprocal rank fusion, with
optional re-ranking by relevance scores. Every search records a `retrieve` span."""

import logging
import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from langchain_core.embeddings import Embeddings
from opentelemetry import trace
from opentelemetry.trace import Span

from expense_compliance.core.observability import span_metadata, start_span
from expense_compliance.retrieval.bm25 import BM25
from expense_compliance.retrieval.chunking import Chunk

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

METHODS = ("bm25", "vector", "hybrid")
RRF_K = 60  # The usual constant; it damps the weight of the very top ranks.
RERANK_POOL = 10  # Candidates the re-ranker scores.


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    # BM25 score, cosine similarity or fused RRF score by method; relevance after re-ranking.
    score: float


# Scores each candidate for the query: one score per hit, higher is more relevant.
Reranker = Callable[[str, list[Hit]], list[float]]


def rrf(rankings: list[list[int]], k: int = RRF_K) -> list[tuple[int, float]]:
    """Fuse rankings of item ids: each item scores the sum of 1 / (k + rank)."""
    scores: dict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] += 1 / (k + rank)
    return sorted(scores.items(), key=lambda pair: -pair[1])


def rerank(reranker: Reranker, query: str, hits: list[Hit], k: int) -> list[Hit]:
    """The top k by relevance score; ties keep the search order. Any failure keeps the search
    order, so re-ranking can improve retrieval but never break it."""
    try:
        scores = reranker(query, hits)
        if len(scores) != len(hits):
            raise ValueError(f"{len(scores)} scores for {len(hits)} passages")
    except Exception:
        logger.exception("Re-ranking failed; keeping the search order")
        return hits[:k]
    order = sorted(range(len(hits)), key=lambda i: -scores[i])  # sorted() is stable
    return [Hit(hits[i].chunk, scores[i]) for i in order[:k]]


def _unit(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norm for x in vector]


class Index:
    def __init__(self, chunks: list[Chunk], embeddings: Embeddings) -> None:
        self.chunks = chunks
        self.embeddings = embeddings
        texts = [c.search_text for c in chunks]
        self.bm25 = BM25(texts)
        self.vectors = [_unit(v) for v in embeddings.embed_documents(texts)]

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
        with start_span(tracer, "retrieve") as span:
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
    span.set_attribute("metadata", span_metadata(meta))
    for i, hit in enumerate(hits):
        prefix = f"retrieval.documents.{i}.document"
        span.set_attribute(f"{prefix}.id", ",".join(hit.chunk.section_ids))
        span.set_attribute(f"{prefix}.score", hit.score)
        span.set_attribute(f"{prefix}.content", hit.chunk.search_text)
