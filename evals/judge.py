"""Answer-correctness judge: one Decisions API predicate per answer.

The same API as the re-ranker (retrieval/rerank.py): the shared input holds the question, the
reference answer and the answer to grade, and one predicate returns the probability that the
answer is correct. No generated text, no rating scale.

The judge is a model, so it is checked before its scores count:

    python -m evals.run judge    agreement with the human labels in judge_check.jsonl

Code still owns the pass/fail gates (citations, not covered); the judge only reports.
"""

from typing import Any

from evals.run import load
from expense_compliance.retrieval.rerank import DECISIONS_MODEL

PASS = 0.5
PREDICATE = (
    "The answer to grade agrees with the reference answer on every limit and condition the "
    "question needs, and adds no limit or condition that the reference answer lacks."
)


class DecisionsJudge:
    """Callable as `judge(question, reference, answer) -> probability correct`."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.calls = 0
        self.input_tokens = 0

    def __call__(self, question: str, reference: str, answer: str) -> float:
        decision = self.client.decisions.create(
            model=DECISIONS_MODEL,
            input=f"Employee's question about Halden & Co's expense policy: {question}\n\n"
            f"Reference answer: {reference}\n\nAnswer to grade: {answer}",
            questions=[{"type": "predicate", "name": "correct", "instructions": PREDICATE}],
        )
        self.calls += 1
        self.input_tokens += decision.usage.input_tokens
        # A refused or missing answer counts as not correct.
        return next(
            (a.probability for a in decision.answers if a.type == "predicate"),
            0.0,
        )


def check_agreement(judge: DecisionsJudge) -> float:
    """Judge each hand-labelled answer and print where it agrees with the label."""
    rows = load("judge_check.jsonl")
    agreed = 0
    for row in rows:
        p = judge(row["question"], row["reference_answer"], row["answer"])
        verdict = "correct" if p >= PASS else "wrong"
        same = verdict == row["label"]
        agreed += same
        mark = "AGREE   " if same else "DISAGREE"
        print(f"{mark} {row['id']}  p={p:.2f}  label={row['label']:<7}  {row['answer']!r}")
        if not same:
            print(f"         ({row['why']})")
    rate = agreed / len(rows)
    print(f"\nJudge agrees with the labels on {agreed}/{len(rows)} = {rate:.0%}")
    return rate
