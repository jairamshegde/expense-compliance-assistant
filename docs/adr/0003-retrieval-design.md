# ADR-0003: Retrieval design for policy answers

Status: Accepted · Date: 2026-12-10

## Context

The policy agent (M1.4) answers from one document: the Halden & Co expense policy, 43 sections,
1,747 tokens. Answers must cite sections, and must say "not covered" when the policy is silent.

The retrieval eval (`python -m evals.run retrieval`) scores each configuration on 34 labelled
single-turn questions, 2 questions the policy doesn't cover, and 10 multi-turn follow-ups. It
reports Recall@5 (share of the expected sections in the top 5), MRR (1 / rank of the first
relevant result), the tokens returned, latency and cost. Every number below is from one run per
configuration, saved in `evals/.out/`.

Whether retrieval beats sending the whole policy in the prompt is decided separately, in M1.5.

## Evidence

**Chunking and first-stage search** (no re-ranking)

| Chunks | BM25 | Vector | Hybrid (RRF) | Tokens returned |
| --- | --- | --- | --- | --- |
| Section | 0.71 / 0.54 | 0.86 / 0.93 | 0.84 / 0.83 | about 240 |
| Section + heading path | 0.75 / 0.59 | 0.87 / 0.94 | 0.83 / 0.84 | about 230 |
| Section + LLM context | 0.75 / 0.62 | 0.92 / 0.85 | 0.85 / 0.77 | about 230 |
| Fixed 128 tokens, 32 overlap | 0.92 / 0.66 | 0.93 / 0.92 | 0.93 / 0.90 | about 560 |
| Fixed 256 tokens, 64 overlap | 0.99 / 0.77 | 0.94 / 0.80 | 0.99 / 0.83 | about 1,190 |

Cells are Recall@5 / MRR.

- Hybrid search never beat vector search on section chunks. With plain sections, BM25 found no
  section that vector search missed, and equal-weight fusion let its weaker ranking pull results
  down.
- LLM context raised vector recall from 0.86 to 0.92 but lowered MRR from 0.93 to 0.85: every
  chunk starts with similar policy-level wording, so the best chunk stands out less.
- Fixed-size chunks score higher partly because they return more text. At 256 tokens the top 5
  is about 70% of the policy.

**Re-ranking** (section chunks)

| Configuration | Recall@5 | MRR | Latency | Re-rank cost per 1k queries |
| --- | --- | --- | --- | --- |
| Vector | 0.86 | 0.93 | about 410 ms | |
| Hybrid + reasoning-LLM re-ranker (ordered list) | 0.94 | 1.00 | about 2,100 ms | reasoning tokens |
| Vector + Decisions re-ranker | 0.94 | 1.00 | about 600 ms | $0.21 |
| Hybrid + Decisions re-ranker | 0.94 | 0.97 | about 600 ms | $0.21 |
| Section + LLM context, vector + Decisions re-ranker | **0.97** | 0.97 | about 610 ms | $0.26 |
| Section + LLM context, hybrid + Decisions re-ranker | 0.96 | 0.94 | about 580 ms | $0.26 |

The Decisions re-ranker sends one request per query to OpenAI's Decisions API: the question and
the 10 candidate passages are the shared input, and one predicate per passage returns the
probability that the passage helps answer the question. The top 10 are re-scored and the top 5
kept.

**Multi-turn follow-ups** (vector + Decisions re-ranker, Recall@5)

| Chunks | Raw follow-up | Rewritten by the LLM | Labelled rewrite |
| --- | --- | --- | --- |
| Section | 0.70 | 0.73 | 0.93 |
| Section + LLM context | 0.77 | 0.78 | 1.00 |

**"Not covered" signal** (highest score in the results)

| Signal | Answerable: min / median | Not covered: phone bill, childcare |
| --- | --- | --- |
| Cosine similarity, section chunks | 0.37 / 0.55 | 0.49, 0.56 |
| Re-rank probability, section chunks | 0.59 / 1.00 | 0.09, 0.96 |
| Re-rank probability, section + LLM context | 0.67 / 1.00 | 0.01, 0.00 |

With context, each passage states what it covers, so the re-ranker no longer rated section 11
(spouse and family travel) as answering a childcare question.

A later run with 12 not-covered questions (section + LLM context, 2026-12-13):

| Signal | Answerable (34): min / median | Not covered (12): range |
| --- | --- | --- |
| Cosine similarity | 0.35 / 0.52 | 0.38 – 0.70 |
| Re-rank probability | 0.67 / 1.00 | 0.00 – 0.24 |

Cosine ranges overlap. Re-rank probabilities leave a gap from 0.24 (pet boarding, matched in
part to section 11) to 0.67 (a client dinner limit in London).

## Decision

| Setting | Default | Options |
| --- | --- | --- |
| Chunks | One per policy section | Fixed-size chunking stays in the eval |
| `CHUNK_CONTEXT` | `llm` | `llm`, `heading`, `none` |
| `RETRIEVAL_METHOD` | `vector` | `vector`, `hybrid`, `bm25` |
| `RERANK` | `true` | Decisions API, top 10 to top 5 |

Reasons:

- Section chunks with LLM context, vector search and re-ranking scored best: Recall@5 0.97 and
  MRR 0.97 single-turn, 1.00 on follow-ups with a good rewrite.
- One chunk is one citable section, and the top 5 is about 230 tokens. Citations show whole
  sections from the section lookup, never chunk fragments.
- The Decisions re-ranker matched the reasoning-LLM re-ranker's quality with about 1.5 s less
  latency, and its probabilities give a "not covered" signal that cosine similarity doesn't.
- BM25 and hybrid stay available as a setting. They help when documents contain exact codes or
  names that embeddings blur; with context, BM25 alone found "dinner limit in Tokyo" and "gift
  card", which vector search missed before re-ranking.

## Consequences

- **Context costs grow faster than the document.** Writing contexts takes one LLM call per chunk,
  and every call includes the whole document, so total tokens are about chunks × document
  tokens. Doubling the document roughly quadruples the cost. Today it is 60 calls and 111k input
  tokens, paid once per policy version and cached on disk. For larger documents, rerun the eval
  and compare `llm` with `heading` before paying for it.
- **Prompt caching did not happen.** The document comes first in every context prompt, but
  OpenAI reported 0% cached tokens. Passing a `prompt_cache_key` is the documented way to route
  requests to a cached prefix; it is untested here.
- **Query rewriting is now the weak point.** The LLM rewrite (0.78) is far below the labelled
  rewrite (1.00), so the rewrite prompt needs work before more retrieval tuning.
- **The "not covered" threshold is not set yet.** With 12 not-covered questions the re-rank
  probability leaves a gap from 0.24 to 0.67. A threshold only applies to retrieval, so it is
  chosen in M1.5 if retrieval wins, from full answers rather than retrieval scores alone. It
  supports the model's own `covered` judgement and doesn't replace it.
- **Each query costs one embedding call and one Decisions request,** about 600 ms in total. A
  failed re-rank falls back to the search order.
- **A second document needs a `source` field on chunks,** so citations name the document and
  search can filter by it.
- **Weighted fusion is untried.** Equal-weight RRF lost to vector search here; giving BM25 a lower
  weight might keep its exact-term finds without the losses.
- **The vectors live in memory, cached as JSON in `var/`.** At 43 chunks a vector database adds
  nothing. pgvector is the next step if the corpus grows, since M3 brings Postgres.

## Mistakes the eval caught

- **The first re-ranker put the passages in the predicate instructions,** with only the question
  as the shared input. A predicate is a statement about the input, so every passage scored about
  0.5 and Recall@5 fell to 0.58. Moving the passages into the input fixed it.
- **The first latency figures counted the query embedding twice** for whichever configuration
  embedded a query first. The eval now embeds every query before timing.
