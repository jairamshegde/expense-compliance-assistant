"""Retrieval eval: which policy sections each configuration finds for the labelled questions.

    python -m evals.run retrieval            no LLM calls except rewriting 12 follow-ups
    python -m evals.run retrieval --rerank   also re-ranks with the Decisions API
    python -m evals.run retrieval --chunkings section,section+context   only these chunkings

Configurations are chunking strategy x search method. Scores at K: precision (share of chunks
that are relevant), recall (share of expected sections found) and MRR (1 / rank of the first
relevant chunk). Not-covered questions have no expected sections and are scored separately.
"""

import json
import statistics
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from evals.run import OUT_DIR, load
from expense_compliance.core.config import get_settings
from expense_compliance.core.llm import make_chat_model, make_embeddings, make_openai_client
from expense_compliance.core.observability import setup_tracing
from expense_compliance.retrieval.chunking import (
    POLICY_FILE,
    Chunk,
    count_tokens,
    fixed_size_chunks,
    load_policy,
    section_chunks,
)
from expense_compliance.retrieval.context import ContextWriter, heading_context, with_context
from expense_compliance.retrieval.embeddings import CachedEmbeddings
from expense_compliance.retrieval.rerank import DecisionsReranker
from expense_compliance.retrieval.rewrite import standalone_question
from expense_compliance.retrieval.search import Hit, Index, Reranker

K = 5
METHODS = [("bm25", False), ("vector", False), ("hybrid", False)]
RERANK_METHODS = [("vector", True), ("hybrid", True)]
# USD per million tokens, list price; check current pricing before relying on it.
EMBEDDING_PRICE = {"text-embedding-3-small": 0.02, "text-embedding-3-large": 0.13}
DECISIONS_PRICE = 0.10  # Uncached input; output tokens are free.


@dataclass(frozen=True)
class Query:
    case_id: str
    type: str
    variant: str  # single, raw, rewritten or standalone
    text: str
    original: str
    expected: tuple[str, ...]


def method_name(method: str, rerank: bool) -> str:
    return f"{method}+rerank" if rerank else method


def covers(chunk_id: str, expected: str) -> bool:
    """A labelled section covers its subsections: 12 covers 12.1."""
    return chunk_id == expected or chunk_id.startswith(expected + ".")


def is_relevant(hit: Hit, expected: tuple[str, ...]) -> bool:
    return any(covers(c, e) for c in hit.chunk.section_ids for e in expected)


def score(hits: list[Hit], expected: tuple[str, ...]) -> dict[str, float]:
    found = [e for e in expected if any(covers(c, e) for h in hits for c in h.chunk.section_ids)]
    first = next((r for r, h in enumerate(hits, 1) if is_relevant(h, expected)), None)
    return {
        "precision": sum(is_relevant(h, expected) for h in hits) / len(hits),
        "recall": len(found) / len(expected),
        "rr": 1 / first if first else 0.0,
    }


class TimedQueries(Embeddings):
    """Embeds each query once and records how long the call took."""

    def __init__(self, inner: Embeddings) -> None:
        self.inner = inner
        self.vectors: dict[str, list[float]] = {}
        self.seconds: list[float] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.inner.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        if text not in self.vectors:
            start = time.perf_counter()
            self.vectors[text] = self.inner.embed_query(text)
            self.seconds.append(time.perf_counter() - start)
        return self.vectors[text]


def history_messages(turns: list[dict[str, str]]) -> list[AnyMessage]:
    return [
        HumanMessage(t["content"]) if t["role"] == "user" else AIMessage(t["content"])
        for t in turns
    ]


def load_queries(rewrite: Callable[[list[AnyMessage], str], str]) -> list[Query]:
    queries = [
        Query(
            c["id"], c["type"], "single", c["question"], c["question"], tuple(c["source_sections"])
        )
        for c in load("rag.jsonl", "dev")
    ]
    for c in load("rag_multiturn.jsonl", "dev"):
        expected = tuple(c["source_sections"])
        rewritten = rewrite(history_messages(c["history"]), c["question"])
        for variant, text in (
            ("raw", c["question"]),
            ("rewritten", rewritten),
            ("standalone", c["standalone_question"]),
        ):
            queries.append(Query(c["id"], c["type"], variant, text, c["question"], expected))
    return queries


@cache
def tokens(text: str) -> int:
    return count_tokens(text)


def evaluate(
    index: Index, queries: list[Query], method: str, reranker: Reranker | None
) -> list[dict[str, Any]]:
    rows = []
    for q in queries:
        start = time.perf_counter()
        hits = index.search(
            q.text,
            method=method,
            k=K,
            reranker=reranker,
            original_question=q.original if q.text != q.original else None,
        )
        seconds = time.perf_counter() - start
        row: dict[str, Any] = {
            **asdict(q),
            "found": [",".join(h.chunk.section_ids) for h in hits],
            "top_score": hits[0].score,
            "context_tokens": sum(tokens(h.chunk.text) for h in hits),
            "search_ms": seconds * 1000,
        }
        if q.expected:
            row |= score(hits, q.expected)
        rows.append(row)
    return rows


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def run(with_rerank: bool = False, only: list[str] | None = None) -> int:
    settings = get_settings()
    setup_tracing(settings)
    small_llm = make_chat_model(settings, for_routing=True)
    client = make_openai_client(settings) if with_rerank else None
    methods = METHODS + (RERANK_METHODS if with_rerank else [])
    queries_embedder = TimedQueries(make_embeddings(settings))
    embedder = CachedEmbeddings(
        queries_embedder, settings.embedding_model, settings.embeddings_cache
    )
    policy = load_policy()
    writer = ContextWriter(
        small_llm, settings.model or "", POLICY_FILE.read_text(), settings.context_cache
    )
    section = section_chunks(policy)
    fixed_128 = fixed_size_chunks(policy, 128, 32)
    print("Writing chunk contexts (cached after the first run)...")
    chunkings: dict[str, list[Chunk]] = {
        "section": section,
        "section+heading": with_context(section, lambda c: heading_context(policy, c)),
        "section+context": with_context(section, writer),
        "fixed-128/32": fixed_128,
        "fixed-128/32+context": with_context(fixed_128, writer),
        "fixed-256/64": fixed_size_chunks(policy, 256, 64),
    }

    print("Rewriting multi-turn follow-ups...")
    queries = load_queries(lambda history, q: standalone_question(small_llm, history, q))
    single = [q for q in queries if q.variant == "single"]
    answerable = [q for q in single if q.expected]
    multi = [q for q in queries if q.variant != "single" and q.expected]
    for q in single + multi:  # Embed every query before any search is timed.
        queries_embedder.embed_query(q.text)

    results: dict[tuple[str, str], list[dict[str, Any]]] = {}
    index_rows = []
    rerank_rows = []
    if only:
        unknown = sorted(set(only) - set(chunkings))
        if unknown:
            raise SystemExit(f"Unknown chunkings {unknown}. Use: {', '.join(chunkings)}.")
        chunkings = {name: c for name, c in chunkings.items() if name in only}
    for chunking, chunks in chunkings.items():
        index = Index(chunks, embedder)
        index_tokens = sum(tokens(c.search_text) for c in chunks)
        price = EMBEDDING_PRICE.get(settings.embedding_model)
        cost = f"${index_tokens * price / 1e6:.6f}" if price else "unknown"
        index_rows.append([chunking, str(len(chunks)), str(index_tokens), cost])
        for method, rerank in methods:
            name = method_name(method, rerank)
            print(f"  {chunking} / {name}")
            reranker = DecisionsReranker(client) if rerank else None
            rows = evaluate(index, single + multi, method, reranker)
            results[(chunking, name)] = rows
            if reranker:
                per_query = reranker.input_tokens / reranker.calls
                rerank_rows.append(
                    [
                        chunking,
                        name,
                        str(reranker.calls),
                        f"{per_query:.0f}",
                        f"{reranker.cached_tokens / reranker.input_tokens:.0%}",
                        f"${per_query * 1000 * DECISIONS_PRICE / 1e6:.3f}",
                    ]
                )

    embed_ms = statistics.median(queries_embedder.seconds) * 1000
    names = [method_name(m, r) for m, r in methods]

    def rows_for(
        chunking: str, name: str, variant: str, only_answerable: bool = True
    ) -> list[dict[str, Any]]:
        return [
            r
            for r in results[(chunking, name)]
            if r["variant"] == variant and (r["expected"] or not only_answerable)
        ]

    summary = (
        f"\n{settings.embedding_model}, K={K}, {len(answerable)} single-turn questions with "
        f"expected sections, {len(multi) // 3} multi-turn follow-ups\n"
    )
    out = [summary]
    out.append("Index build\n")
    out.append(table(["Chunking", "Chunks", "Embedding tokens", "Cost"], index_rows))
    if writer.calls:
        out.append(
            f"\nChunk contexts written this run: {writer.calls} LLM calls, "
            f"{writer.input_tokens} input tokens, "
            f"{writer.cached_tokens / max(writer.input_tokens, 1):.0%} from the prompt cache"
        )

    main_rows = []
    for chunking, name in results:
        rows = rows_for(chunking, name, "single")
        latency = statistics.median(r["search_ms"] for r in rows)
        if name != "bm25":
            latency += embed_ms
        main_rows.append(
            [
                chunking,
                name,
                f"{mean([r['precision'] for r in rows]):.2f}",
                f"{mean([r['recall'] for r in rows]):.2f}",
                f"{mean([r['rr'] for r in rows]):.2f}",
                f"{statistics.median(r['context_tokens'] for r in rows):g}",
                f"{latency:.0f}",
            ]
        )
    out.append(
        f"\nSingle-turn retrieval (query embedding median {embed_ms:.0f} ms, included "
        "in latency for vector methods)\n"
    )
    out.append(
        table(
            ["Chunking", "Method", f"P@{K}", f"R@{K}", "MRR", f"Context tokens@{K}", "Latency ms"],
            main_rows,
        )
    )

    multi_rows = []
    for chunking, name in results:
        recalls = [
            f"{mean([r['recall'] for r in rows_for(chunking, name, v)]):.2f}"
            for v in ("raw", "rewritten", "standalone")
        ]
        multi_rows.append([chunking, name, *recalls])
    out.append(f"\nMulti-turn follow-ups, R@{K} by query\n")
    out.append(
        table(["Chunking", "Method", "Raw follow-up", "Rewritten", "Labelled rewrite"], multi_rows)
    )

    for chunking in chunkings:
        by_type: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        for name in names:
            for r in rows_for(chunking, name, "single"):
                by_type[r["type"]][name].append(r["recall"])
        type_rows = [
            [t, str(len(by_type[t][names[0]])), *(f"{mean(by_type[t][n]):.2f}" for n in names)]
            for t in sorted(by_type)
        ]
        out.append(f"\n{chunking}: R@{K} by question type\n")
        out.append(table(["Type", "Cases", *names], type_rows))

        hit = {
            n: {r["case_id"]: r["recall"] == 1 for r in rows_for(chunking, n, "single")}
            for n in ("bm25", "vector")
        }
        text = {q.case_id: q.text for q in single}
        only_bm25 = [c for c in hit["bm25"] if hit["bm25"][c] and not hit["vector"][c]]
        only_vector = [c for c in hit["vector"] if hit["vector"][c] and not hit["bm25"][c]]
        out.append(f"\n{chunking}: all expected sections found by only one method")
        for label, ids in (("BM25 only", only_bm25), ("vector only", only_vector)):
            out.append(f"  {label}: {len(ids)}")
            out.extend(f"    {c}  {text[c]!r}" for c in ids)

    if rerank_rows:
        out.append("\nRe-ranking cost (Decisions API, list price for uncached input)\n")
        out.append(
            table(
                [
                    "Chunking",
                    "Method",
                    "Requests",
                    "Input tokens/query",
                    "Cached",
                    "Per 1k queries",
                ],
                rerank_rows,
            )
        )

    # Can a score threshold tell answerable questions from questions the policy doesn't cover?
    signals = [("vector", "cosine similarity")]
    if with_rerank:
        signals.append(("vector+rerank", "relevance probability"))
    for (chunking, name), label in (
        ((c, n), label) for c in chunkings if c.startswith("section") for n, label in signals
    ):
        rows = rows_for(chunking, name, "single", only_answerable=False)
        covered = [r["top_score"] for r in rows if r["expected"]]
        missing = [r["top_score"] for r in rows if not r["expected"]]
        out.append(f"\nTop {label}, {chunking}, {name}")
        out.append(f"  answerable: min {min(covered):.3f}, median {statistics.median(covered):.3f}")
        out.append(f"  not covered: {', '.join(f'{s:.3f}' for s in missing)}")

    report = "\n".join(out)
    print(report)
    stamp = datetime.now(UTC)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = Path(OUT_DIR) / f"retrieval-{stamp:%Y%m%dT%H%M%SZ}.json"
    path.write_text(
        json.dumps(
            {
                "suite": "retrieval",
                "run_at": stamp.isoformat(),
                "k": K,
                "embedding_model": settings.embedding_model,
                "provider": settings.llm_provider,
                "model": settings.model,
                "query_embedding_ms": embed_ms,
                "report": report,
                "results": {f"{c}/{n}": rows for (c, n), rows in results.items()},
            },
            indent=2,
        )
    )
    print(f"\nSummary: {path}")
    return 0
