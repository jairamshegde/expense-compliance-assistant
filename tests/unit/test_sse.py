"""Usage is recorded when a run ends, including when the client disconnects."""

from collections.abc import AsyncIterator
from typing import Any, cast

import anyio
import anyio.lowlevel

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.auth.models import CurrentUser
from expense_compliance.conversations.sse import stream_response
from expense_compliance.orchestration.supervisor import App


class HangingGraph:
    """A run that never produces an event, like a slow model call."""

    async def astream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        await anyio.sleep_forever()
        yield  # pragma: no cover


def test_stopped_run_is_still_recorded() -> None:
    recorded: list[tuple[int, int]] = []

    async def on_done(input_tokens: int, output_tokens: int) -> None:
        await anyio.lowlevel.checkpoint()  # A database write awaits.
        recorded.append((input_tokens, output_tokens))

    async def main() -> None:
        response = stream_response(
            cast(App, HangingGraph()),
            {},
            "t1",
            cast(AgentContext, None),
            CurrentUser(1, "demo", "demo", "E1001", "s1"),
            on_done=on_done,
        )

        async def read() -> None:
            async for _ in response.body_iterator:
                pass

        # Starlette cancels the response's task group when the client disconnects.
        with anyio.move_on_after(0.05):
            await read()

    anyio.run(main)

    assert recorded == [(0, 0)]
