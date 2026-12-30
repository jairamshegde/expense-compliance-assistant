import json
from pathlib import Path
from typing import Any

import pytest
from deepeval.config.settings import get_settings
from deepeval.test_case import LLMTestCase, ToolCall

from evals.metrics import CheckMetric, ExpectedToolsMetric
from evals.run import main
from evals.runner import Gate, cases_passed, play_all, run_metrics

RIGHT = CheckMetric("Right", lambda facts: facts["bad"])
GATES = [cases_passed(0.95)]
DETAILS = Gate("Details", 0.9, lambda row: (row["right"], row["of"]))


def case(name: str, split: str, bad: str | None = None, **facts: Any) -> LLMTestCase:
    return LLMTestCase(
        name=name, input="q", actual_output="", metadata={"split": split, "bad": bad, **facts}
    )


def summary(folder: Path) -> dict[str, Any]:
    [path] = folder.glob("s-*.json")
    return dict(json.loads(path.read_text()))


def tools(names: list[str]) -> list[ToolCall]:
    return [ToolCall(name=n) for n in names]


def test_each_split_is_scored_apart_and_one_low_split_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = [
        case("a", "dev"),
        case("b", "dev"),
        case("c", "holdout"),
        case("d", "holdout", "wrong agent"),
    ]

    assert run_metrics("s", cases, [RIGHT], GATES, tmp_path, {"model": "fake"}) is False

    saved = summary(tmp_path)
    assert saved["splits"] == {
        "dev": {"gates": {"Cases passed": {"passed": 2, "total": 2, "score": 1.0, "target": 0.95}}},
        "holdout": {
            "gates": {"Cases passed": {"passed": 1, "total": 2, "score": 0.5, "target": 0.95}}
        },
    }
    assert saved["model"] == "fake"
    assert [c["passed"] for c in saved["cases"]] == [True, True, True, False]
    out = capsys.readouterr().out
    assert "FAIL d" in out
    assert "wrong agent" in out


def test_a_split_that_did_not_run_is_left_out(tmp_path: Path) -> None:
    assert run_metrics("s", [case("a", "dev")], [RIGHT], GATES, tmp_path, {}) is True

    assert list(summary(tmp_path)["splits"]) == ["dev"]


def test_blocked_cases_are_listed_and_not_counted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocked = [{"id": "z", "split": "dev", "blocked_by": "M8"}]

    run_metrics("s", [case("a", "dev")], [RIGHT], GATES, tmp_path, {}, blocked)

    assert "SKIP z  waits for M8" in capsys.readouterr().out
    assert summary(tmp_path)["splits"]["dev"]["gates"]["Cases passed"]["total"] == 1


def test_a_gate_counts_details_not_cases(tmp_path: Path) -> None:
    cases = [case("a", "dev", "one wrong", right=9, of=10), case("b", "dev", right=10, of=10)]

    assert run_metrics("s", cases, [RIGHT], [DETAILS], tmp_path, {}) is True

    gate = summary(tmp_path)["splits"]["dev"]["gates"]["Details"]
    assert gate == {"passed": 19, "total": 20, "score": 0.95, "target": 0.9}


def test_every_gate_must_be_met(tmp_path: Path) -> None:
    cases = [case("a", "dev", right=0, of=10)]

    assert run_metrics("s", cases, [RIGHT], [*GATES, DETAILS], tmp_path, {}) is False


def test_a_gate_with_nothing_to_count_is_left_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = [case("a", "dev", right=0, of=0)]

    assert run_metrics("s", cases, [RIGHT], [*GATES, DETAILS], tmp_path, {}) is True

    assert "no cases" in capsys.readouterr().out
    assert summary(tmp_path)["splits"]["dev"]["gates"]["Details"]["score"] is None


def test_a_gate_without_a_target_never_fails_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    shown = Gate("Judged", None, lambda row: (0, 1))

    assert run_metrics("s", [case("a", "dev")], [RIGHT], [shown], tmp_path, {}) is True

    [line] = [x for x in capsys.readouterr().out.splitlines() if "Judged" in x]
    assert "0/1" in line
    assert "(not gated)" in line
    assert line.endswith("a")


def test_every_run_counts_and_a_mixed_case_is_unstable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = [case("a", "dev"), case("b", "dev")] * 2 + [case("a", "dev"), case("b", "dev", "no")]

    assert run_metrics("s", cases, [RIGHT], [cases_passed(0.8)], tmp_path, {}) is True

    saved = summary(tmp_path)
    assert saved["splits"]["dev"]["gates"]["Cases passed"]["passed"] == 5
    assert saved["splits"]["dev"]["every_run"] == {"passed": 1, "total": 2}
    assert saved["unstable"] == {"b": [2, 3]}
    out = capsys.readouterr().out
    assert "UNSTABLE b: 2 of 3 passed" in out
    assert "UNSTABLE a" not in out


def test_a_case_that_fails_every_run_is_not_unstable(tmp_path: Path) -> None:
    run_metrics("s", [case("a", "dev", "no")] * 3, [RIGHT], GATES, tmp_path, {})

    assert summary(tmp_path)["unstable"] == {}


def test_cost_per_case_and_in_total(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    usage = {
        "llm_calls": 2,
        "input_tokens": 1000,
        "cached_tokens": 500,
        "output_tokens": 100,
        "latency_ms": 1500,
    }

    run_metrics(
        "s", [case("a", "dev", **usage)] * 2, [RIGHT], GATES, tmp_path, {}, prices=(1.0, 0.1, 10.0)
    )

    assert summary(tmp_path)["cases"][0]["cost_usd"] == pytest.approx(0.00155)
    out = capsys.readouterr().out
    assert "4 LLM calls" in out
    assert "$0.0031" in out


def test_play_all_repeats_in_order() -> None:
    played = play_all(["a", "b"], lambda name: case(name, "dev"), repeat=2)

    assert [c.name for c in played] == ["a", "b", "a", "b"]


@pytest.mark.parametrize(
    "args",
    [
        ["routing", "--repeat", "0"],
        ["retrieval", "--repeat", "3"],
        ["judge", "--split", "dev"],
        ["judge", "--prices", "1,1,1"],
        ["policy_checks", "--split", "dev"],
        ["policy_checks", "--prices", "1,1,1"],
    ],
)
def test_flags_a_suite_cannot_use_are_refused(
    args: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def started() -> None:
        raise AssertionError("the suite started")

    monkeypatch.setattr("evals.run.get_settings", started)

    with pytest.raises(SystemExit) as stopped:
        main(args)

    assert stopped.value.code == 2


@pytest.mark.parametrize(
    ("called", "expected", "ok"),
    [
        (["list_expenses", "add_expense"], ["add_expense"], True),
        ([], ["add_expense"], False),
        (["add_expense"], None, True),
    ],
)
def test_expected_tools(
    called: list[str], expected: list[str] | None, ok: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    metric = ExpectedToolsMetric()

    metric.measure(
        LLMTestCase(
            input="q",
            actual_output="",
            tools_called=tools(called),
            expected_tools=None if expected is None else tools(expected),
        )
    )

    assert metric.success is ok


def test_deepeval_stays_out_of_the_test_setup(pytestconfig: pytest.Config) -> None:
    """Its pytest plugin would load .env into every test run and send usage data."""
    assert not pytestconfig.pluginmanager.hasplugin("deepeval")
    assert get_settings().DEEPEVAL_TELEMETRY_OPT_OUT is True
    assert get_settings().DEEPEVAL_DISABLE_DOTENV is True
