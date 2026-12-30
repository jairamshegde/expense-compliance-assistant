from pathlib import Path

import pytest

from evals.run import load

FILES = [
    "routing",
    "routing_multiturn",
    "rag",
    "rag_multiturn",
    "policy_fields",
    "e2e",
    "judge_check",
]


@pytest.mark.parametrize("name", FILES)
def test_every_case_has_a_split_and_a_unique_id(name: str) -> None:
    cases = load(f"{name}.jsonl")

    assert {c["split"] for c in cases} <= {"dev", "holdout"}
    assert len({c["id"] for c in cases}) == len(cases)


def test_load_keeps_only_the_split_asked_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "x.jsonl").write_text('{"id":"a","split":"dev"}\n{"id":"b","split":"holdout"}\n')
    monkeypatch.setattr("evals.run.DATASETS", tmp_path)

    assert [c["id"] for c in load("x.jsonl", "holdout")] == ["b"]
    assert [c["id"] for c in load("x.jsonl")] == ["a", "b"]


def test_load_rejects_a_case_without_a_split(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "x.jsonl").write_text('{"id":"no-split"}\n')
    monkeypatch.setattr("evals.run.DATASETS", tmp_path)

    with pytest.raises(ValueError, match="no-split"):
        load("x.jsonl")
