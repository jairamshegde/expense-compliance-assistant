"""Relevance scores for retrieved passages from OpenAI's Decisions API.

One request per query. The shared input holds the question and the numbered candidate
passages; each predicate asks whether one passage helps answer it, and its answer is a
probability. A predicate is a statement about the input, so the passages must be in the input:
with only the question there, every passage scores about 0.5. The probabilities feed the
"not covered" threshold later.
"""

from typing import Any

from expense_compliance.retrieval.search import Hit

DECISIONS_MODEL = "gpt-6-luna"  # The only model the Decisions API supports.


class DecisionsReranker:
    """Callable as `reranker(query, hits) -> scores`. Counts tokens for cost reporting."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.calls = 0
        self.input_tokens = 0
        self.cached_tokens = 0

    def __call__(self, query: str, hits: list[Hit]) -> list[float]:
        passages = "\n\n".join(f"[{i}] {hit.chunk.search_text}" for i, hit in enumerate(hits))
        questions = [
            {
                "type": "predicate",
                "name": f"p{i}",
                "instructions": f"Passage [{i}] contains information needed to answer the "
                "employee's question.",
            }
            for i in range(len(hits))
        ]
        decision = self.client.decisions.create(
            model=DECISIONS_MODEL,
            input=f"Employee's question: {query}\n\nPassages from Halden & Co's expense "
            f"policy:\n\n{passages}",
            questions=questions,
        )
        self.calls += 1
        self.input_tokens += decision.usage.input_tokens
        self.cached_tokens += decision.usage.input_tokens_details.cached_tokens
        # A refused or missing answer gives no evidence of relevance.
        probability = {a.name: a.probability for a in decision.answers if a.type == "predicate"}
        return [probability.get(f"p{i}", 0.0) for i in range(len(hits))]
