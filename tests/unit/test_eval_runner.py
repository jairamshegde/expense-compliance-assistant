import json
from pathlib import Path
from typing import Any

import pytest
from deepeval.config.settings import get_settings
from deepeval.test_case import LLMTestCase, ToolCall

from evals.metrics import CheckMetric, ExpectedToolsMetric
from evals.runner import run_metrics

RIGHT = CheckMetric("Right", lambda facts: facts["bad"])


def case(name: str, split: str, bad: str | None = None) -> LLMTestCase:
    return LLMTestCase(
        name=name, input="q", actual_output="", metadata={"split": split, "bad": bad}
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

    assert run_metrics("s", cases, [RIGHT], 0.95, tmp_path, {"model": "fake"}) is False

    saved = summary(tmp_path)
    assert saved["splits"] == {
        "dev": {"passed": 2, "total": 2, "score": 1.0},
        "holdout": {"passed": 1, "total": 2, "score": 0.5},
    }
    assert saved["model"] == "fake"
    assert [c["passed"] for c in saved["cases"]] == [True, True, True, False]
    out = capsys.readouterr().out
    assert "FAIL d" in out
    assert "wrong agent" in out


def test_a_split_that_did_not_run_is_left_out(tmp_path: Path) -> None:
    assert run_metrics("s", [case("a", "dev")], [RIGHT], 0.95, tmp_path, {}) is True

    assert list(summary(tmp_path)["splits"]) == ["dev"]


def test_blocked_cases_are_listed_and_not_counted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocked = [{"id": "z", "split": "dev", "blocked_by": "M8"}]

    run_metrics("s", [case("a", "dev")], [RIGHT], 0.95, tmp_path, {}, blocked)

    assert "SKIP z  waits for M8" in capsys.readouterr().out
    assert summary(tmp_path)["splits"]["dev"]["total"] == 1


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
