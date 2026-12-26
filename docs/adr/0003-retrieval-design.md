# ADR-0003: Retrieval design for policy answers

Status: Accepted · Date: 2026-12-10 · Context strategy added 2026-12-13

## Context

The policy agent (M1.4) answers from one document: the Plyvant expense policy, 43 sections,
1,747 tokens. Answers must cite sections, and must say "not covered" when the policy is silent.

The retrieval eval (`python -m evals.run retrieval`) scores each configuration on 34 labelled
single-turn questions, 2 questions the policy doesn't cover, and 10 multi-turn follow-ups. It
reports Recall@5 (share of the expected sections in the top 5), MRR (1 / rank of the first
relevant result), the tokens returned, latency and cost. Every number below is from one run per
configuration, saved in `evals/.out/`.

Whether retrieval beats sending the whole policy in the prompt was decided in M1.5; see
[Stuffing against retrieval](#stuffing-against-retrieval). It doesn't.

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
- **Prompt caching needed the document in its own message.** With document and chunk in one
  message, OpenAI served 0 of 3 context calls from cache. With the document as a separate first
  message, 3 of 3 calls read 1,740 of about 1,850 input tokens from cache. `prompt_cache_key`
  made no difference. This is observed behaviour on a few calls, not a documented rule.
- **Query rewriting is now the weak point.** The LLM rewrite (0.78) is far below the labelled
  rewrite (1.00), so the rewrite prompt needs work before more retrieval tuning.
- **The "not covered" threshold is not set.** With 12 not-covered questions the re-rank
  probability leaves a gap from 0.24 to 0.67. A threshold only applies to retrieval, and
  stuffing won, so `POLICY_MIN_RELEVANCE` stays unset until retrieval is chosen.
- **Each query costs one embedding call and one Decisions request,** about 600 ms in total. A
  failed re-rank falls back to the search order.
- **A second document needs a `source` field on chunks,** so citations name the document and
  search can filter by it.
- **Weighted fusion is untried.** Equal-weight RRF lost to vector search here; giving BM25 a lower
  weight might keep its exact-term finds without the losses.
- **The vectors live in memory, cached as JSON in `var/`.** At 43 chunks a vector database adds
  nothing. pgvector is the next step if the corpus grows, since M3 brings Postgres.

## Stuffing against retrieval

The RAG eval (`python -m evals.run rag`, M1.5) runs the policy agent end to end with each context
strategy on 62 cases: 47 answerable (single-turn, follow-ups and 4 conversations with 5 earlier
turns) and 15 the policy doesn't cover. Code grades the gates; a Decisions API judge scores
correctness against the reference answer. One run per strategy, 2026-12-13.

| | Stuffing | Retrieval (the configuration above) |
| --- | --- | --- |
| Citations, answerable (gate 90%) | **0.98** | 0.85 |
| Not covered (gate 100%) | 1.00 | 1.00 |
| Judged correct (revised judge, see below) | 0.96 | 0.83 |
| Answerable questions refused | 1 | 7 |
| Input tokens per turn | 2,004, 96% cached | 522, plus 2,576 for re-ranking |
| Latency p50 / p95 | 1.5 s / 3.4 s | 2.1 s / 4.0 s |
| Cost per 1k turns | $0.086 | $0.394: $0.136 answers + $0.258 re-ranking |

Costs use the `gpt-6-luna` list prices on 2026-12-25: 0.10 input, 0.01 cached input and 0.50
output per million tokens, and 0.10 per million for Decisions input.

**Why retrieval lost.** All seven refusals were questions that depend on a city ("client dinner
in London", "and in Boston?"). The answer needs two sections: the limit, which retrieval found,
and the city tier table in section 2.3, which it usually didn't. Without the tier table the
model can't tell London's tier, so it correctly said "not covered". Recall@5 of 0.97 hid this:
it gives credit for each expected section found, while an answer needs all of them, including a
definitions section that looks nothing like the question.

**Decision:** the policy agent uses stuffing (`POLICY_CONTEXT=stuffing`, the default). Retrieval
stays wired and measured, behind the setting.

**When the answer changes.** Stuffing's input grows with the document; retrieval's doesn't.

- With the cache warm (96% cached here), stuffing's answer cost matches retrieval's total cost
  at about 25k tokens of policy.
- With a cold cache, as with sparse traffic, since cached prefixes expire after minutes of
  inactivity, the cost crossover is about 3k tokens. The policy is about 1,750 today.
- On quality, stuffing won at this size. If a larger corpus forces retrieval, include definition
  sections such as 2.3 with every retrieval, and re-run this eval.

**Found by this eval:**

- **History window, fixed.** Stuffing missed rmt-13 and rmt-14: the city was named in the first
  of 5 earlier turns, and the answer and rewrite steps saw only the last 3 turns, so the model
  never received that turn. With the last 10 turns, a re-run of the 16 follow-ups on stuffing
  answered "In Tokyo (Tier 1), up to 90" and "up to 60" for Chicago, where it had answered
  "90 or 60, depending on the city". Code-graded results were unchanged (12 of 13).
- **The judge, revised once.** The first predicate ("adds no condition the reference lacks")
  agreed with 15 of 16 hand labels, but on real answers it marked correct answers with true
  extra detail as wrong (stuffing 0.85, retrieval 0.74). The revised judge also sees the cited
  and expected policy sections, and for a follow-up the labelled standalone question; extra
  conditions must be supported by the policy. It agrees with 20 of 21 labels, including an
  invented tip cap it rejects (0.01), and re-scored the saved answers without new answer calls.
  Known limits, left as they are rather than tuned on the same check set: it passes an answer
  that omits a required pre-approval (jc-14), and it caught only 1 of 3 answers that list both
  tiers instead of naming the city's. The gates are graded by code and are unaffected.

## Mistakes the eval caught

- **The first re-ranker put the passages in the predicate instructions,** with only the question
  as the shared input. A predicate is a statement about the input, and the input had no passages,
  so the scores were unreliable: on one laundry question the right section scored 0.39, below
  nine others at 0.47 to 0.50. Recall@5 fell to 0.58. Moving the passages into the input fixed it.
- **The first latency figures counted the query embedding twice** for whichever configuration
  embedded a query first. The eval now embeds every query before timing.
