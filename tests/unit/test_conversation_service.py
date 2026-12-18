from expense_compliance.conversations.service import thread_config


def test_step_limit_sets_the_recursion_limit() -> None:
    assert thread_config("t", 15) == {"configurable": {"thread_id": "t"}, "recursion_limit": 15}
    assert thread_config("t") == {"configurable": {"thread_id": "t"}}
