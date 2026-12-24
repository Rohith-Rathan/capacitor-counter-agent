"""Request body size guard (ASGI). Rejects oversized uploads before they are parsed/buffered."""
from __future__ import annotations

import json

from app.core.schemas import ErrorCode, InspectionError


class _TooLarge(Exception):
    pass


def inspection_type_for_path(path: str) -> str:
    prefix = "/api/inspection/"
    if path.startswith(prefix):
        head = path[len(prefix):].split("/", 1)[0]
        if head:
            return head.replace("-", "_")
    return "unknown"


class BodySizeLimitMiddleware:
    def __init__(self, app, max_body_bytes: int, path_prefix: str = "/api/inspection"):
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.path_prefix = path_prefix

    async def _reject(self, scope, send) -> None:
        body = InspectionError(
            inspection_type=inspection_type_for_path(scope["path"]),
            error_code=ErrorCode.FILE_TOO_LARGE,
            message="The upload is larger than the allowed size.",
        )
        payload = json.dumps(body.model_dump(mode="json")).encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(payload)).encode())]})
        await send({"type": "http.response.body", "body": payload})

    async def __call__(self, scope, receive, send):
        guarded = (
            scope["type"] == "http"
            and scope["method"] == "POST"
            and scope["path"].startswith(self.path_prefix)
        )
        if not guarded:
            return await self.app(scope, receive, send)

        content_length = dict(scope["headers"]).get(b"content-length")
        if content_length and content_length.isdigit() and int(content_length) > self.max_body_bytes:
            return await self._reject(scope, send)

        state = {"received": 0, "too_large": False, "replaced": False}

        async def limited_receive():
            message = await receive()
            if message["type"] == "http.request":
                state["received"] += len(message.get("body", b""))
                if state["received"] > self.max_body_bytes:
                    state["too_large"] = True
                    raise _TooLarge()
            return message

        async def guarded_send(message):
            if state["too_large"]:
                if not state["replaced"]:
                    state["replaced"] = True
                    await self._reject(scope, send)
                return
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _TooLarge:
            pass
        if state["too_large"] and not state["replaced"]:
            await self._reject(scope, send)
