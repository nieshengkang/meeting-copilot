"""Narrow ASGI boundary, before CORS and body decoding."""

import json
import re

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.api.decision_memory_schemas import validate
from app.core.security import verify_token
from app.domain.decision_memory import Rejected, require

PREFIX = "/api/v1/decision-memory/"
OPS = {"list", "detail", "prepare", "commit", "cancel", "result"}
CODES = {
    401: "UNAUTHORIZED",
    403: "MEMORY_FORBIDDEN",
    404: "MEMORY_NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "MEMORY_CONFLICT",
    410: "MEMORY_PREVIEW_EXPIRED",
    413: "MEMORY_TOO_LARGE",
    415: "MEMORY_MEDIA_TYPE",
    422: "VALIDATION_ERROR",
    503: "MEMORY_UNAVAILABLE",
    500: "INTERNAL_ERROR",
}
REASONS = {
    "stale_source",
    "stale_target",
    "stale_cursor",
    "already_used",
    "ineligible",
    "limit_reached",
    "unavailable",
}


def error(status, reason=None):
    details = {}
    if status == 409:
        details["reason"] = reason if reason in REASONS else "unavailable"
    return JSONResponse(
        {
            "error": {
                "code": CODES[status],
                "message": "资料或版本已变化，请重新核对。" if status == 409 else "无法完成本次操作。",
                "details": details,
            }
        },
        status,
        headers={"Allow": "POST"} if status == 405 else {},
    )


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), status=422)
    return result


class MemoryRoutes:
    def __init__(self, app, service, token, capability):
        self.app, self.service = app, service
        self.token, self.capability = token, capability

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(PREFIX):
            return await self.app(scope, receive, send)
        try:
            response = await self.dispatch(Request(scope, receive))
        except Rejected as exc:
            response = error(exc.status, exc.reason)
        except (OSError, MemoryError):
            response = error(503)
        except Exception:  # noqa: BLE001 - private boundary, never log a traceback
            response = error(500)
        response.headers["Cache-Control"] = "no-store"
        await response(scope, receive, send)

    async def dispatch(self, request):
        headers = request.headers
        for header, expected, status in (
            ("x-mc-token", self.token, 401),
            ("x-mc-j4-capability", self.capability, 403),
        ):
            values = headers.getlist(header)
            require(len(values) == 1 and verify_token(values[0], expected), status=status)
        require("origin" not in headers, status=403)
        op = request.scope["path"][len(PREFIX) :]
        require(op in OPS and request.scope["raw_path"] == (PREFIX + op).encode(), status=404)
        require(request.method == "POST", status=405)
        require(not request.scope["query_string"], status=422)
        media = headers.getlist("content-type")
        require(
            len(media) == 1
            and re.fullmatch(r"application/json(?:[ \t]*;[ \t]*charset=utf-8)?", media[0], re.IGNORECASE | re.ASCII)
            and "content-encoding" not in headers,
            status=415,
        )
        body = bytearray()
        async for chunk in request.stream():
            require(len(body) + len(chunk) <= 16384, status=413)
            body.extend(chunk)
        try:
            data = json.loads(body.decode(), object_pairs_hook=unique)
        except (ValueError, RecursionError):
            raise Rejected(status=422) from None
        validate(op, data)
        response = JSONResponse(await run_in_threadpool(self.service.execute, op, data))
        require(len(response.body) <= 131072, status=413)
        return response
