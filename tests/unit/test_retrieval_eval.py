import pytest

from evals.retrieval import covers, score
from expense_compliance.retrieval.chunking import Chunk
from expense_compliance.retrieval.search import Hit


def hit(*section_ids: str) -> Hit:
    return Hit(Chunk("text", section_ids, "3.2"), 1.0)


def test_a_section_covers_its_subsections_only() -> None:
    assert covers("12.1", "12")
    assert covers("3.1", "3.1")
    assert not covers("3.1", "3.10")
    assert not covers("13", "1")


def test_scores_for_a_ranked_list() -> None:
    hits = [hit("4.1"), hit("2.3"), hit("6.1"), hit("9.9")]

    result = score(hits, ("2.3", "6.1", "13"))

    assert result["precision"] == pytest.approx(2 / 4)
    assert result["recall"] == pytest.approx(2 / 3)
    assert result["rr"] == pytest.approx(1 / 2)


def test_a_chunk_spanning_sections_counts_once_for_precision() -> None:
    result = score([hit("2.3", "3.1"), hit("5.1")], ("2.3", "3.1"))

    assert result["precision"] == pytest.approx(1 / 2)
    assert result["recall"] == 1.0
    assert result["rr"] == 1.0


def test_no_relevant_chunk_scores_zero() -> None:
    assert score([hit("1.1")], ("6.3",)) == {"precision": 0.0, "recall": 0.0, "rr": 0.0}
