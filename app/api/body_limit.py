"""Refuses a request body that is too large, before the route reads it."""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

JSON_LIMIT = 512 * 1024
# Above every route's own file limit, so the route can answer with its own words.
UPLOAD_LIMIT = 7 * 1024 * 1024


def _too_large(scope: Scope) -> JSONResponse:
    body = {
        "type": "about:blank",
        "title": "Too large",
        "status": 413,
        "code": "PAYLOAD_TOO_LARGE",
        "detail": "That is too large to send.",
        "request_id": scope.get("state", {}).get("request_id"),
    }
    return JSONResponse(body, status_code=413, media_type="application/problem+json")


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        upload = headers.get(b"content-type", b"").startswith(b"multipart/")
        limit = UPLOAD_LIMIT if upload else JSON_LIMIT
        declared = headers.get(b"content-length", b"")
        if declared.isdigit():  # the server stops a body that runs past its declared length
            if int(declared) > limit:
                await _too_large(scope)(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return

        read: list[Message] = []
        size = 0
        while True:
            message = await receive()
            read.append(message)
            size += len(message.get("body", b""))
            if size > limit:
                await _too_large(scope)(scope, receive, send)
                return
            if message["type"] != "http.request" or not message.get("more_body"):
                break

        async def replay() -> Message:
            return read.pop(0) if read else await receive()

        await self.app(scope, replay, send)
