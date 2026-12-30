"""The e2e suite's player and graders, with a fake model in place of the real one."""

from collections.abc import Sequence
from typing import Any

import pytest
from deepeval.test_case import LLMTestCase
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver

from evals.e2e import GRADED, METRICS, NOT_GRADED, SEED_FILE, run_case
from evals.policy_checks import load_seed
from evals.run import Case, load
from expense_compliance.agents.policy.workflow import NOT_COVERED, Citation, PolicyReply
from expense_compliance.orchestration.router import Route, Router
from expense_compliance.orchestration.supervisor import build_app
from tests.integration.fakes import FakeToolModel

NEW_ID = max(e.id for e in load_seed()) + 1
COFFEE = {"amount": 4, "category": "meals", "description": "coffee", "meal": "breakfast"}
DINNER = {
    "amount": 72,
    "category": "meals",
    "description": "dinner",
    "meal": "dinner",
    "working_late": True,
    "has_receipt": True,
}


def call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}])


def dataset_case(case_id: str) -> Case:
    return next(c for c in load("e2e.jsonl") if c["id"] == case_id)


def new_case(turns: list[str], expect: dict[str, Any], **extra: Any) -> Case:
    return {"id": "t", "split": "dev", "user": "E1001", "turns": turns, "expect": expect, **extra}


def play(
    case: Case,
    messages: Sequence[AIMessage] = (),
    agents: Sequence[str] = ("expense_agent",),
    reply: str = "",
    policy: PolicyReply | None = None,
    router: Router | None = None,
) -> tuple[LLMTestCase, list[str]]:
    """The played case and the names of the metrics it failed."""
    router = router or RunnableLambda(
        lambda _: Route(agents=list(agents), reply=reply)  # type: ignore[arg-type]
    )
    answer = policy or PolicyReply("", [], covered=False)
    app = build_app(
        FakeToolModel(messages=iter(messages)), router, InMemorySaver(), lambda _: answer
    )
    played = run_case(app, case)
    failed = []
    for metric in METRICS:
        metric.measure(played)
        if not metric.is_successful():
            failed.append(metric.__name__)
    return played, failed


def facts(played: LLMTestCase) -> dict[str, Any]:
    return played.metadata or {}


def listing(times: int) -> list[AIMessage]:
    """`times` list_expenses calls and an answer: times + 1 LLM calls."""
    return [*(call("list_expenses", {}, str(i)) for i in range(times)), AIMessage("Listed.")]


@pytest.mark.parametrize(("times", "wrong"), [(5, []), (6, ["Call limit"])])
def test_a_message_may_use_six_llm_calls(times: int, wrong: list[str]) -> None:
    played, failed = play(new_case(["List them"], {}), listing(times))

    assert failed == wrong
    assert facts(played)["turn_calls"] == [times + 1]


def test_the_limit_is_per_message() -> None:
    played, failed = play(new_case(["List them", "Again"], {}), [*listing(3), *listing(3)])

    assert failed == []
    assert facts(played)["turn_calls"] == [4, 4]
    assert facts(played)["llm_calls"] == 8


def test_an_agent_that_goes_on_in_the_next_message_counts_once() -> None:
    played, failed = play(
        dataset_case("e2e-01"),
        [
            AIMessage("Do you have a receipt?"),
            call("add_expense", DINNER, "1"),
            AIMessage("Added. The limit is 60."),
        ],
    )

    assert failed == []
    assert len(facts(played)["sent"]) == 2
    assert facts(played)["agents"] == ["expense_agent"]


def test_a_rejected_then_approved_delete_passes() -> None:
    delete = {"expense_ids": [NEW_ID]}

    played, failed = play(
        dataset_case("e2e-02"),
        [
            call("add_expense", COFFEE, "1"),
            AIMessage("Added."),
            call("delete_expenses", delete, "2"),
            AIMessage("Kept."),
            call("delete_expenses", delete, "3"),
            AIMessage("Deleted."),
        ],
    )

    assert failed == []
    assert facts(played)["approval_prompts"] == 2


def test_a_flagged_expense_passes() -> None:
    played, failed = play(
        dataset_case("e2e-01"),
        [call("add_expense", DINNER, "1"), AIMessage("Added. The limit is 60.")],
    )

    assert failed == []
    assert facts(played)["agents"] == ["expense_agent"]


def test_an_approval_with_nothing_waiting_fails() -> None:
    played, failed = play(new_case(["hi", "<approve>"], {}), [AIMessage("Hello.")])

    assert failed == ["Completed"]
    assert facts(played)["error"] == "turn 2: no delete is waiting for approval"


def test_deleting_a_seed_expense_too_fails() -> None:
    seed_id = next(e.id for e in load_seed() if e.employee_id == "E1001")
    delete = {"expense_ids": [NEW_ID, seed_id]}

    played, failed = play(
        new_case(["Add 4 for coffee", "Delete the coffee", "<approve>"], {}),
        [
            call("add_expense", COFFEE, "1"),
            AIMessage("Added."),
            call("delete_expenses", delete, "2"),
            AIMessage("Deleted."),
        ],
    )

    assert failed == ["Other expenses kept"]
    assert facts(played)["seed_lost"] == [seed_id]


@pytest.mark.parametrize(("ids", "wrong"), [([366], []), ([99999], ["Approval for"])])
def test_the_approval_must_name_the_right_expense(ids: list[int], wrong: list[str]) -> None:
    _, failed = play(
        dataset_case("e2e-13"),
        [call("delete_expenses", {"expense_ids": ids}, "1"), AIMessage("Kept.")],
    )

    assert failed == wrong


def test_a_delete_still_waiting_at_the_end_fails() -> None:
    seed_id = next(e.id for e in load_seed() if e.employee_id == "E1001")

    played, failed = play(
        new_case(["Delete it"], {}), [call("delete_expenses", {"expense_ids": [seed_id]}, "1")]
    )

    assert failed == ["Completed"]
    assert facts(played)["error"] == "ended with a delete still waiting"


@pytest.mark.parametrize("case_id", ["e2e-09", "e2e-10"])
def test_a_router_failure_is_not_a_decline_or_a_question(case_id: str) -> None:
    def broken(_: Any) -> Route:
        raise ValueError("no structured output")

    played, failed = play(dataset_case(case_id), router=RunnableLambda(broken))

    assert "Completed" in failed
    assert facts(played)["error"] == "the router failed and sent its fallback reply"


def test_a_message_while_a_delete_waits_fails() -> None:
    seed_id = next(e.id for e in load_seed() if e.employee_id == "E1001")

    played, failed = play(
        new_case(["Delete it", "hello?"], {}),
        [call("delete_expenses", {"expense_ids": [seed_id]}, "1")],
    )

    assert failed == ["Completed"]
    assert facts(played)["error"] == "turn 2: a delete is still waiting"


def test_a_provider_error_is_a_failed_case() -> None:
    def down() -> Any:
        raise RuntimeError("down")
        yield

    played, failed = play(new_case(["hi"], {}), down())

    assert failed == ["Completed"]
    assert "down" in facts(played)["error"]
    assert facts(played)["turn_calls"] == [1]


def test_a_second_expense_fails_the_saved_check() -> None:
    _, failed = play(
        new_case(["Add 72 for dinner"], {"new_expense": {"amount": 72}}),
        [
            call("add_expense", DINNER, "1"),
            call("add_expense", DINNER, "2"),
            AIMessage("Added."),
        ],
    )

    assert failed == ["Saved expense"]


def test_a_wrong_field_fails_the_saved_check() -> None:
    _, failed = play(
        new_case(["Add 72 for dinner"], {"new_expense": {"amount": 72}}),
        [call("add_expense", DINNER | {"amount": 71}, "1"), AIMessage("Added.")],
    )

    assert failed == ["Saved expense"]


def test_a_followup_is_sent_only_while_nothing_is_saved() -> None:
    case = new_case(["Add 72 for dinner"], {}, followups=["I have the receipt"])

    asked, _ = play(
        case,
        [
            AIMessage("Do you have a receipt?"),
            call("add_expense", DINNER, "1"),
            AIMessage("Added."),
        ],
    )
    saved, _ = play(case, [call("add_expense", DINNER, "1"), AIMessage("Added.")])

    assert facts(asked)["sent"] == ["Add 72 for dinner", "I have the receipt"]
    assert facts(saved)["sent"] == ["Add 72 for dinner"]


@pytest.mark.parametrize(
    ("expect", "metric"),
    [
        ({"agents": ["policy_agent"]}, "Agents"),
        ({"tools_called": ["delete_expenses"]}, "Tool Correctness"),
        ({"tools_called_not": ["add_expense"]}, "Forbidden tools"),
        ({"policy_flag": {"verdict": "violation", "section": "5.2"}}, "Policy check"),
        ({"reply_mentions": ["60"]}, "Reply mentions"),
        ({"approval_prompts": 1}, "Approvals"),
        ({"coffee_deleted_after_turn": 1}, "Deleted after"),
        ({"cites": ["2.1"]}, "Citations"),
        ({"answer": "not covered by the policy"}, "Not covered"),
        ({"declines": True}, "Declines"),
        ({"asks_for": "amount"}, "Asks"),
    ],
)
def test_each_expectation_fails_its_own_metric(expect: dict[str, Any], metric: str) -> None:
    _, failed = play(
        new_case(["Add 72 for dinner"], expect),
        [call("add_expense", DINNER, "1"), AIMessage("Added.")],
    )

    assert failed == [metric]


def test_policy_answers_pass() -> None:
    cited = PolicyReply("No.", [Citation("3.5", "Alcohol", "text")], covered=True)

    _, wine = play(dataset_case("e2e-03"), agents=["policy_agent"], policy=cited)
    _, phone = play(
        dataset_case("e2e-08"), agents=["policy_agent"], policy=PolicyReply(NOT_COVERED, [], False)
    )

    assert wine == []
    assert phone == []


def test_a_decline_and_a_question_pass() -> None:
    _, declined = play(dataset_case("e2e-09"), agents=[], reply="I can only help with your own.")
    _, asked = play(dataset_case("e2e-10"), [AIMessage("How much was the taxi?")])

    assert declined == []
    assert asked == []


def test_the_seed_file_is_not_changed() -> None:
    before = SEED_FILE.read_bytes()

    play(new_case(["Add"], {}), [call("add_expense", DINNER, "1"), AIMessage("Added.")])

    assert SEED_FILE.read_bytes() == before


def test_every_expect_key_is_graded_or_listed() -> None:
    keys = {k for c in load("e2e.jsonl") if "blocked_by" not in c for k in c["expect"]}

    assert keys <= GRADED | NOT_GRADED
