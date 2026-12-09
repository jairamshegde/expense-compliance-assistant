"""Relevance scores for retrieved passages from OpenAI's Decisions API.

One request per query: the question is the shared input, and each candidate passage is a
predicate question whose answer is the probability that the passage helps answer it. Passages
are scored independently, like a cross-encoder, and the probabilities feed the "not covered"
threshold later.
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
        questions = [
            {
                "type": "predicate",
                "name": f"p{i}",
                "instructions": "This passage from Halden & Co's expense policy contains "
                f"information needed to answer the employee's question.\n\nPassage:\n"
                f"{hit.chunk.text}",
            }
            for i, hit in enumerate(hits)
        ]
        decision = self.client.decisions.create(
            model=DECISIONS_MODEL,
            input=f"Employee's question: {query}",
            questions=questions,
        )
        self.calls += 1
        self.input_tokens += decision.usage.input_tokens
        self.cached_tokens += decision.usage.input_tokens_details.cached_tokens
        # A refused or missing answer gives no evidence of relevance.
        probability = {a.name: a.probability for a in decision.answers if a.type == "predicate"}
        return [probability.get(f"p{i}", 0.0) for i in range(len(hits))]
