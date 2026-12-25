"""Standard error codes, domain exception type, and FastAPI error handlers."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from enum import Enum
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)

_SENSITIVE_FIELD_NAMES = frozenset(
    {
        "api_key",
        "secret_id",
        "secret_key",
        "embedding_api_key",
        "llm_keys",
        "token",
        "auth_token",
        "password",
        "proxy_password",
        "authorization",
    }
)


class ErrorCode(str, Enum):
    """Contract-defined error codes for Meeting Copilot (M1 & M2)."""

    UNAUTHORIZED = "UNAUTHORIZED"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    PROVIDER_NOT_CONFIGURED = "PROVIDER_NOT_CONFIGURED"
    PROVIDER_AUTH_FAILED = "PROVIDER_AUTH_FAILED"
    PROVIDER_TIMEOUT = "PROVIDER_TIMEOUT"
    PROVIDER_UNREACHABLE = "PROVIDER_UNREACHABLE"
    NETWORK_DNS_FAILED = "NETWORK_DNS_FAILED"
    NETWORK_PROXY_FAILED = "NETWORK_PROXY_FAILED"
    NETWORK_TLS_FAILED = "NETWORK_TLS_FAILED"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"

    # M2 Knowledge Base error codes (Contract 02 Section 1.1)
    KB_NOT_FOUND = "KB_NOT_FOUND"
    DOC_NOT_FOUND = "DOC_NOT_FOUND"
    CHUNK_NOT_FOUND = "CHUNK_NOT_FOUND"
    UNSUPPORTED_FILE_TYPE = "UNSUPPORTED_FILE_TYPE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    DOC_CONFLICT = "DOC_CONFLICT"
    DOC_PARSE_FAILED = "DOC_PARSE_FAILED"
    KB_REINDEX_REQUIRED = "KB_REINDEX_REQUIRED"

    # M3 Realtime Audio & ASR error codes (Contract 03 Section 4.4)
    MEETING_NOT_FOUND = "MEETING_NOT_FOUND"
    SPEAKER_NOT_FOUND = "SPEAKER_NOT_FOUND"
    MEETING_ALREADY_ACTIVE = "MEETING_ALREADY_ACTIVE"
    AUDIO_DEVICE_UNAVAILABLE = "AUDIO_DEVICE_UNAVAILABLE"
    REAL_CAPTURE_DISABLED = "REAL_CAPTURE_DISABLED"
    UNSUPPORTED_AUDIO_FORMAT = "UNSUPPORTED_AUDIO_FORMAT"

    # M4 Semantic Explain & Follow-up Ask error codes (Contract 04 Section 3.6)
    SEGMENT_NOT_FOUND = "SEGMENT_NOT_FOUND"
    ASK_NOT_FOUND = "ASK_NOT_FOUND"
    NO_UTTERANCE_TO_EXPLAIN = "NO_UTTERANCE_TO_EXPLAIN"
    EXPLAIN_TIMEOUT = "EXPLAIN_TIMEOUT"

    # M5 Summary, History Search, Glossary & Usage error codes (Contract 05 Section 3.5)
    SUMMARY_NOT_FOUND = "SUMMARY_NOT_FOUND"
    TERM_NOT_FOUND = "TERM_NOT_FOUND"
    TERM_CONFLICT = "TERM_CONFLICT"
    TRANSCRIPT_NOT_FOUND = "TRANSCRIPT_NOT_FOUND"

    # Wave 22 Action Items & Summary Revision error codes (Contract 05 Section 3.5, CCR-024)
    ACTION_ITEM_NOT_FOUND = "ACTION_ITEM_NOT_FOUND"
    ACTION_ITEM_CONFLICT = "ACTION_ITEM_CONFLICT"
    SUMMARY_CONFLICT = "SUMMARY_CONFLICT"


# Frozen 7-value `details.reason` enum for ACTION_ITEM_CONFLICT / SUMMARY_CONFLICT (REV-M-01).
CONFLICT_REASONS: frozenset[str] = frozenset(
    {
        "stale_revision",
        "stale_input",
        "already_processed",
        "inflight_conflict",
        "policy_conflict",
        "evidence_conflict",
        "replace_not_eligible",
    }
)


class AppError(Exception):
    """Structured application error mapped directly to Contract 01 error envelope."""

    def __init__(
        self,
        code: ErrorCode,
        status_code: int,
        message: str,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.message = message
        self.details = details or {}
        self.headers = dict(headers) if headers else None


def error_payload(
    code: ErrorCode | str,
    message: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    code_str = code.value if isinstance(code, ErrorCode) else str(code)
    return {
        "error": {
            "code": code_str,
            "message": message,
            "details": details if details is not None else {},
        }
    }


def _sanitize_validation_errors(errors: Sequence[Any]) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    for item in errors:
        if not isinstance(item, dict):
            continue
        loc = [str(part) for part in item.get("loc", ())]
        entry: dict[str, Any] = {
            "loc": loc,
            "msg": str(item.get("msg", "Invalid value")),
            "type": str(item.get("type", "value_error")),
        }
        # Never echo back raw input values for sensitive fields or arbitrary payloads
        if any(part.lower() in _SENSITIVE_FIELD_NAMES for part in loc):
            entry["msg"] = "Invalid credential value"
        sanitized.append(entry)
    return sanitized


def register_exception_handlers(app: FastAPI) -> None:
    """Attach Contract 01 uniform error handlers to a FastAPI app."""

    @app.exception_handler(AppError)
    async def _handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(exc.code, exc.message, exc.details),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=error_payload(
                ErrorCode.VALIDATION_ERROR,
                "Request validation failed",
                {"errors": _sanitize_validation_errors(exc.errors())},
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        if exc.status_code == 401:
            code = ErrorCode.UNAUTHORIZED
        elif exc.status_code == 404:
            code = ErrorCode.NOT_FOUND
        elif exc.status_code == 405:
            code = ErrorCode.METHOD_NOT_ALLOWED
        else:
            code = ErrorCode.INTERNAL_ERROR
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code, detail, {}),
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled internal error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content=error_payload(
                ErrorCode.INTERNAL_ERROR,
                "Internal server error",
                {},
            ),
        )
