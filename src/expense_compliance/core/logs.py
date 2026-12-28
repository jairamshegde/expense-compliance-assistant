"""JSON logs for the web API: one object per line, with the id of the request it belongs to."""

import datetime as dt
import json
import logging
import uuid
from contextvars import ContextVar

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "X-Request-Id"
# Not reset after a request: the server logs an unhandled error after the app has returned, and
# every request runs in its own context.
_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {
            "time": dt.datetime.fromtimestamp(record.created, dt.UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if request_id := _request_id.get():
            line["request_id"] = request_id
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)
        return json.dumps(line)


def setup_logging() -> None:
    """Sends every log line of the process through `JsonFormatter`, uvicorn's included."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.getLogger().handlers = [handler]
    for name in ("uvicorn", "uvicorn.access"):
        server = logging.getLogger(name)
        server.handlers = []
        server.propagate = True


class RequestIdMiddleware:
    """Gives each request a new id and returns it in `X-Request-Id`. An id sent by the client is
    ignored, so it can't put text of its own in the logs."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex
        _request_id.set(request_id)

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        await self.app(scope, receive, send_with_id)


async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    """The 500 reply. It is sent outside the middleware, so it adds the id itself."""
    return JSONResponse(
        {"detail": "Something went wrong. Please try again."},
        status_code=500,
        headers={REQUEST_ID_HEADER: _request_id.get() or ""},
    )
