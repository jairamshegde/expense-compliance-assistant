from expense_compliance.limits.running import RUN_TIMEOUT_SECONDS, RunningSessions


def test_one_run_at_a_time_per_session() -> None:
    clock = [0.0]
    running = RunningSessions(clock=lambda: clock[0])

    assert running.start("s1")
    assert not running.start("s1")
    assert running.start("s2")

    running.finish("s1")
    assert running.start("s1")


def test_a_run_that_never_finished_frees_the_session_after_the_timeout() -> None:
    clock = [0.0]
    running = RunningSessions(clock=lambda: clock[0])
    running.start("s1")

    clock[0] = RUN_TIMEOUT_SECONDS - 1
    assert not running.start("s1")
    clock[0] = RUN_TIMEOUT_SECONDS + 1
    assert running.start("s1")
