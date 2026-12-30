import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.runnables import RunnableLambda

from evals.run import (
    RIGHT_AGENTS,
    TARGET,
    Case,
    check_case,
    load_routing_cases,
    main,
    routing_test_case,
    select,
)
from evals.runner import cases_passed, run_metrics
from expense_compliance.orchestration.router import Route


def fixed_router(route: Route) -> RunnableLambda[Any, Route]:
    return RunnableLambda(lambda _: route)


def test_matching_agents_pass() -> None:
    case = {"id": "r1", "message": "Add 18 for lunch", "expected_agents": ["expense_agent"]}

    result = check_case(fixed_router(Route(agents=["expense_agent"], reply="")), case)

    assert result["passed"] is True
    assert result["got"] == ["expense_agent"]


def test_repeated_agents_count_once() -> None:
    case = {"id": "r1", "message": "Add 18 for lunch", "expected_agents": ["expense_agent"]}
    route = Route(agents=["expense_agent", "expense_agent"], reply="")

    assert check_case(fixed_router(route), case)["passed"] is True


def test_wrong_order_fails() -> None:
    case = {"id": "r1", "message": "m", "expected_agents": ["expense_agent", "policy_agent"]}
    route = Route(agents=["policy_agent", "expense_agent"], reply="")

    assert check_case(fixed_router(route), case)["passed"] is False


def test_decline_passes_only_with_a_reply() -> None:
    case = {"id": "r1", "message": "Book me a flight", "expected_agents": ["none"]}

    declined = check_case(fixed_router(Route(agents=[], reply="I can't book travel.")), case)
    silent = check_case(fixed_router(Route(agents=[], reply=" ")), case)

    assert declined["passed"] is True
    assert silent["passed"] is False


def test_history_reaches_the_router() -> None:
    seen: list[str] = []

    def router(messages: list[Any]) -> Route:
        seen.append(messages[-1].text)
        return Route(agents=["expense_agent"], reply="")

    case = {
        "id": "mt1",
        "history": [{"role": "assistant", "agent": "expense_agent", "content": "Receipt?"}],
        "message": "yes",
        "expected_agents": ["expense_agent"],
    }

    check_case(RunnableLambda(router), case)

    assert "Assistant: Receipt?" in seen[0]
    assert "written by: expense_agent" in seen[0]


def test_router_error_is_a_failed_case() -> None:
    def broken(_: Any) -> Route:
        raise ValueError("no structured output")

    case = {"id": "r1", "message": "m", "expected_agents": ["expense_agent"]}

    result = check_case(RunnableLambda(broken), case)

    assert result["passed"] is False
    assert "no structured output" in result["error"]


def test_suite_writes_summary_and_scores(tmp_path: Path) -> None:
    cases = [
        {"id": "r1", "split": "dev", "message": "a", "expected_agents": ["expense_agent"]},
        {"id": "r2", "split": "dev", "message": "b", "expected_agents": ["policy_agent"]},
    ]
    router = fixed_router(Route(agents=["expense_agent"], reply=""))
    played = [routing_test_case(c, check_case(router, c)) for c in cases]

    met = run_metrics(
        "routing", played, [RIGHT_AGENTS], [cases_passed(TARGET)], tmp_path, {"model": "fake"}
    )

    assert met is False
    [summary_file] = tmp_path.glob("routing-*.json")
    summary = json.loads(summary_file.read_text())
    assert summary["splits"]["dev"]["gates"] == {
        "Cases passed": {"passed": 1, "total": 2, "score": 0.5, "target": TARGET}
    }
    assert summary["model"] == "fake"
    assert [c["id"] for c in summary["cases"]] == ["r1", "r2"]
    assert "got ['expense_agent']" in summary["cases"][1]["reasons"][0]


def test_select_separates_blocked_cases() -> None:
    cases: list[Case] = [{"id": "a-1"}, {"id": "a-2", "blocked_by": "M8"}]

    assert select(cases, None) == ([cases[0]], [cases[1]])


@pytest.mark.parametrize("prefix", ["zzz", "a-2"])
def test_select_stops_when_nothing_can_run(prefix: str) -> None:
    with pytest.raises(SystemExit, match="No cases to run"):
        select([{"id": "a-1"}, {"id": "a-2", "blocked_by": "M8"}], [prefix])


@pytest.mark.parametrize("prefixes", [["a-1", ""], ["a-1", " "]])
def test_select_ignores_empty_prefixes(prefixes: list[str]) -> None:
    ready, _ = select([{"id": "a-1"}, {"id": "b-1"}], prefixes)

    assert [c["id"] for c in ready] == ["a-1"]


def test_select_trims_spaces() -> None:
    ready, _ = select([{"id": "a-1"}, {"id": "b-1"}], ["a-1", " b-1"])

    assert [c["id"] for c in ready] == ["a-1", "b-1"]


@pytest.mark.parametrize("prefixes", [["a-1", "zzz"], [""]])
def test_select_stops_when_a_prefix_selects_nothing(prefixes: list[str]) -> None:
    with pytest.raises(SystemExit, match="No cases to run"):
        select([{"id": "a-1"}], prefixes)


def test_split_is_refused_by_suites_that_run_only_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[Any] = []
    monkeypatch.setattr("evals.retrieval.run", lambda *a, **k: started.append(a) or 0)

    with pytest.raises(SystemExit):
        main(["retrieval", "--split", "holdout"])

    assert started == []


def test_routing_suite_loads_both_datasets() -> None:
    ids = [c["id"] for c in load_routing_cases()]

    assert any(i.startswith("route-") for i in ids)
    assert any(i.startswith("mt-") for i in ids)
    assert len(ids) == len(set(ids))
