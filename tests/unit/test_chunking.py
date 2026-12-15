import re
from itertools import pairwise

import pytest

from expense_compliance.retrieval.chunking import (
    POLICY_FILE,
    Chunk,
    fixed_size_chunks,
    parse_policy,
    section_chunks,
)

POLICY_TEXT = POLICY_FILE.read_text()
POLICY = parse_policy(POLICY_TEXT)

LEAF_IDS = [
    *("1.1", "1.2", "1.3", "1.4", "1.5"),
    *("2.1", "2.2", "2.3", "2.4", "2.5"),
    *("3.1", "3.2", "3.3", "3.4", "3.5", "3.6"),
    *("4.1", "4.2", "4.3", "4.4"),
    *("5.1", "5.2", "5.3", "5.4", "5.5"),
    *("6.1", "6.2", "6.3", "6.4"),
    *("7.1", "7.2", "8.1", "8.2", "9.1", "9.2", "9.3", "10.1", "10.2", "10.3"),
    *("11", "12.1", "12.2", "13"),
]


def words(text: str) -> int:
    """Stand-in token counter: deterministic and offline."""
    return len(text.split())


def tables(text: str) -> list[str]:
    """Each run of consecutive table rows."""
    return ["\n".join(run) for run in re.findall(r"(?m)((?:^\|.*\n?)+)", text)]


DOC_TABLES = [t.strip() for t in tables(POLICY_TEXT)]


def assert_tables_whole(chunks: list[Chunk]) -> None:
    for chunk in chunks:
        for table in tables(chunk.text):
            assert table.strip() in DOC_TABLES


def test_version_comes_from_the_header() -> None:
    assert POLICY.version == "3.2"


def test_leaf_sections_in_document_order() -> None:
    assert [s.section_id for s in POLICY.leaves] == LEAF_IDS


def test_titles() -> None:
    sections = POLICY.sections
    assert sections["3.1"].title == "Meal limits"
    assert sections["4.3"].title == "Not reimbursable"
    assert sections["1.1"].title == "Purpose and scope"  # no title of its own
    assert sections["11"].title == "Non-reimbursable expenses"
    assert sections["3"].title == "Meals"


def test_bold_title_without_a_period() -> None:
    sections = POLICY.sections
    assert sections["3.4"].title == "Meals in your home city"
    assert sections["10.1"].title == "Receipts"


def test_lookup_has_parent_sections_with_all_their_text() -> None:
    parent = POLICY.sections["12"]

    assert POLICY.sections["12.1"].text in parent.text
    assert POLICY.sections["12.2"].text in parent.text
    assert parent.version == "3.2"


def test_section_text_keeps_tables_and_lists() -> None:
    assert "| Dinner | 90 | 60 |" in POLICY.sections["3.1"].text
    assert "- Gift cards, for anyone" in POLICY.sections["11"].text
    assert "Non-reimbursable expenses" in POLICY.sections["11"].text


def test_every_section_appears_exactly_once_in_section_chunks() -> None:
    chunks = section_chunks(POLICY)

    assert [c.section_ids for c in chunks] == [(i,) for i in LEAF_IDS]
    assert {c.version for c in chunks} == {"3.2"}
    for chunk in chunks:
        assert chunk.text == POLICY.sections[chunk.section_ids[0]].text


def test_section_chunks_keep_tables_whole() -> None:
    chunks = section_chunks(POLICY)

    assert_tables_whole(chunks)
    assert sum(len(tables(c.text)) for c in chunks) == len(DOC_TABLES)


def test_fixed_size_chunks_stay_within_the_limit() -> None:
    chunks = fixed_size_chunks(POLICY, max_tokens=60, overlap_tokens=15, count_tokens=words)

    assert len(chunks) > 1
    for chunk in chunks:
        assert words(chunk.text) <= 60 or len(chunk.text.split("\n\n")) == 1


def test_fixed_size_chunks_keep_tables_whole() -> None:
    chunks = fixed_size_chunks(POLICY, max_tokens=20, overlap_tokens=5, count_tokens=words)

    assert_tables_whole(chunks)


def test_fixed_size_chunks_cover_every_section() -> None:
    chunks = fixed_size_chunks(POLICY, max_tokens=60, overlap_tokens=15, count_tokens=words)

    covered = [i for c in chunks for i in c.section_ids]
    assert set(covered) == set(LEAF_IDS)
    for chunk in chunks:
        for section_id in chunk.section_ids:
            assert any(b in chunk.text for b in POLICY.sections[section_id].blocks)


def test_fixed_size_chunks_overlap_by_whole_blocks() -> None:
    chunks = fixed_size_chunks(POLICY, max_tokens=60, overlap_tokens=15, count_tokens=words)

    for before, after in pairwise(chunks):
        first_block = after.text.split("\n\n")[0]
        shared = before.text.split("\n\n")
        if first_block in shared:
            overlap = "\n\n".join(shared[shared.index(first_block) :])
            assert words(overlap) <= 15


def test_no_overlap_means_no_shared_blocks() -> None:
    chunks = fixed_size_chunks(POLICY, max_tokens=60, overlap_tokens=0, count_tokens=words)

    blocks = [b for c in chunks for b in c.text.split("\n\n")]
    assert len(blocks) == len([b for s in POLICY.leaves for b in s.blocks])


def test_overlap_must_be_smaller_than_the_chunk() -> None:
    with pytest.raises(ValueError):
        fixed_size_chunks(POLICY, max_tokens=50, overlap_tokens=50, count_tokens=words)
