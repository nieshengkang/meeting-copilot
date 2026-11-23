"""Authentication helpers for REST (X-MC-Token) and WebSocket (/ws/events)."""

from __future__ import annotations

import hmac

from fastapi import Request, WebSocket

from app.core.errors import AppError, ErrorCode

AUTH_HEADER_NAME = "X-MC-Token"
WS_CLOSE_UNAUTHORIZED = 4401


def verify_token(candidate: str | None, expected: str) -> bool:
    """Constant-time token comparison."""
    if not candidate or not expected:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def require_auth_token(request: Request) -> None:
    """FastAPI dependency enforcing X-MC-Token on protected REST routes."""
    expected: str = request.app.state.config.auth_token
    provided = request.headers.get(AUTH_HEADER_NAME)
    if not verify_token(provided, expected):
        raise AppError(
            code=ErrorCode.UNAUTHORIZED,
            status_code=401,
            message="Invalid or missing auth token",
            details={},
        )


def authenticate_websocket(websocket: WebSocket, expected: str) -> tuple[bool, str | None]:
    """Validate WebSocket auth via subprotocol, query `?token=`, or X-MC-Token header.

    Returns (is_authorized, selected_subprotocol).
    """
    raw_protocols = websocket.headers.get("sec-websocket-protocol", "")
    protocols = [p.strip() for p in raw_protocols.split(",") if p.strip()]

    # 1. Subprotocol authentication (preferred for browser/Electron clients)
    for idx, proto in enumerate(protocols):
        if verify_token(proto, expected):
            return True, proto
        if proto.startswith("mc-token.") and verify_token(proto[len("mc-token."):], expected):
            return True, proto
        if proto in {"mc-auth", "bearer"} and idx + 1 < len(protocols):
            if verify_token(protocols[idx + 1], expected):
                return True, proto

    # 2. Query parameter ?token=<MC_AUTH_TOKEN> (loopback only)
    query_token = websocket.query_params.get("token")
    if verify_token(query_token, expected):
        return True, (protocols[0] if protocols else None)

    # 3. Direct header X-MC-Token (CLI / Python client convenience)
    header_token = websocket.headers.get(AUTH_HEADER_NAME)
    if verify_token(header_token, expected):
        return True, (protocols[0] if protocols else None)

    return False, None
