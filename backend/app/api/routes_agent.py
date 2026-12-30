"""Narrow ASGI boundary & access-log redaction for Wave 28 Agent routes (M28-BE-003).

Placement invariant (`HTTP.md §1`):
- Installed INSIDE `CORSMiddleware` (so valid CORS preflight OPTIONS and CORS headers
  keep working) and BEFORE FastAPI routing (so `/api/v1/agent/*` never hits 307 redirects,
  default 405 responses, or FastAPI 422 validation echoes).
- Auth (`X-MC-Token`) runs FIRST on every non-OPTIONS request under `/api/v1/agent`.
- Query strings, trailing slashes, unmatched paths, and wrong methods return uniform
  404 `NOT_FOUND` with `Cache-Control: no-store` and without reading the body.
- Access log filter rewrites raw `/api/v1/agent/*` paths and queries to fixed templates.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.agent.prepare import probe_prepare_runtime
from app.agent.registry import (
    AssembledAgentRegistry,
    get_capabilities_payload,
    is_w29_audit_build,
    is_w30_lineage_build,
    is_w31_validation_build,
    is_w32_handoff_build,
)
from app.agent.runner import AgentTaskRunner
from app.agent.state import AgentError, AgentErrorCode
from app.api.agent_schemas import (
    ensure_empty_body,
    parse_audit_candidates_payload,
    parse_audit_resume_payload,
    parse_cancel_payload,
    parse_candidates_payload,
    parse_create_payload,
    parse_generation_header,
    parse_handoff_candidates_payload,
    parse_handoff_resume_payload,
    parse_lineage_candidates_payload,
    parse_lineage_resume_payload,
    parse_resume_payload,
    parse_session_header,
    parse_validation_candidates_payload,
    parse_validation_resume_payload,
    read_strict_json,
)
from app.core.security import AUTH_HEADER_NAME, verify_token

AGENT_PREFIX = "/api/v1/agent"

_CAPABILITIES_PATH = "/api/v1/agent/capabilities"
_TASKS_PATH = "/api/v1/agent/tasks"
_TASK_RE = re.compile(r"^/api/v1/agent/tasks/([a-f0-9]{32})$")
_CANDIDATES_RE = re.compile(r"^/api/v1/agent/tasks/([a-f0-9]{32})/candidates$")
_RESUME_RE = re.compile(r"^/api/v1/agent/tasks/([a-f0-9]{32})/resume$")
_CANCEL_RE = re.compile(r"^/api/v1/agent/tasks/([a-f0-9]{32})/cancel$")

_LOG_REDACT_RE = re.compile(
    r"/api/v1/agent/tasks/[a-f0-9]{32}/candidates(?:\?[^\s\"]*)?"
    r"|/api/v1/agent/tasks/[a-f0-9]{32}/resume(?:\?[^\s\"]*)?"
    r"|/api/v1/agent/tasks/[a-f0-9]{32}/cancel(?:\?[^\s\"]*)?"
    r"|/api/v1/agent/tasks/[a-f0-9]{32}(?:\?[^\s\"]*)?"
    r"|/api/v1/agent/capabilities(?:\?[^\s\"]*)?"
    r"|/api/v1/agent/tasks(?:\?[^\s\"]*)?"
    r"|/api/v1/agent(?:/[^\s\"]*)?(?:\?[^\s\"]*)?"
)


def _template_for_match(match: re.Match[str]) -> str:
    raw = match.group(0).split("?", 1)[0]
    if raw == "/api/v1/agent/capabilities":
        return "/api/v1/agent/capabilities"
    if raw == "/api/v1/agent/tasks":
        return "/api/v1/agent/tasks"
    if raw.endswith("/candidates") and _CANDIDATES_RE.fullmatch(raw):
        return "/api/v1/agent/tasks/{task_id}/candidates"
    if raw.endswith("/resume") and _RESUME_RE.fullmatch(raw):
        return "/api/v1/agent/tasks/{task_id}/resume"
    if raw.endswith("/cancel") and _CANCEL_RE.fullmatch(raw):
        return "/api/v1/agent/tasks/{task_id}/cancel"
    if _TASK_RE.fullmatch(raw):
        return "/api/v1/agent/tasks/{task_id}"
    return "/api/v1/agent/{redacted}"


def _redact_agent_path(text: str) -> str:
    if "/api/v1/agent" not in text:
        return text
    return _LOG_REDACT_RE.sub(_template_for_match, text)


class AgentAccessLogFilter(logging.Filter):
    """Redacts `/api/v1/agent/*` task IDs, invalid paths, and queries in `uvicorn.access` logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str) and "/api/v1/agent" in record.msg:
            record.msg = _redact_agent_path(record.msg)
        if isinstance(record.args, tuple):
            new_args = tuple(
                _redact_agent_path(a) if isinstance(a, str) else a
                for a in record.args
            )
            record.args = new_args
        elif isinstance(record.args, dict):
            record.args = {
                k: (_redact_agent_path(v) if isinstance(v, str) else v)
                for k, v in record.args.items()
            }
        return True


def _json_response(payload: dict[str, object], status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        content=payload,
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


def _error_response(err: AgentError) -> JSONResponse:
    return _json_response(err.to_payload(), status_code=err.status_code)


class AgentRoutesMiddleware:
    """Self-contained ASGI handler for `/api/v1/agent` (mounted inside CORSMiddleware)."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        runner: AgentTaskRunner,
        token: str,
        runtime_probe: Callable[[], bool] = probe_prepare_runtime,
        audit_enabled: bool | None = None,
        lineage_enabled: bool | None = None,
        validation_enabled: bool | None = None,
        handoff_enabled: bool | None = None,
        registry: AssembledAgentRegistry | None = None,
    ) -> None:
        self._app = app
        self._runner = runner
        self._token = token
        self._runtime_probe = runtime_probe
        self._registry = registry
        if registry is not None:
            self._audit_enabled = bool(registry.audit_enabled)
            self._lineage_enabled = bool(registry.lineage_enabled)
            self._validation_enabled = bool(registry.validation_enabled)
            self._handoff_enabled = bool(registry.handoff_enabled)
        else:
            self._audit_enabled = bool(is_w29_audit_build() if audit_enabled is None else audit_enabled)
            self._lineage_enabled = bool(
                (is_w30_lineage_build() if lineage_enabled is None else lineage_enabled)
                if self._audit_enabled
                else False
            )
            self._validation_enabled = bool(
                (is_w31_validation_build() if validation_enabled is None else validation_enabled)
                if self._lineage_enabled
                else False
            )
            self._handoff_enabled = bool(
                (is_w32_handoff_build() if handoff_enabled is None else handoff_enabled)
                if self._validation_enabled
                else False
            )

    def _capabilities_or_raise(self) -> dict[str, object]:
        if self._runner.is_disabled:
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
        if self._registry is not None:
            payload = self._registry.capabilities_payload()
            if payload is None:
                raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
            return payload
        if not self._runtime_probe():
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
        return get_capabilities_payload(
            audit_enabled=self._audit_enabled,
            lineage_enabled=self._lineage_enabled,
            validation_enabled=self._validation_enabled,
            handoff_enabled=self._handoff_enabled,
        )

    def _ensure_kind_available_or_raise(self, kind: str) -> None:
        if kind == "audit" and not self._audit_enabled:
            raise AgentError(404, AgentErrorCode.NOT_FOUND)
        if kind == "lineage" and not self._lineage_enabled:
            raise AgentError(404, AgentErrorCode.NOT_FOUND)
        if kind == "validation" and not self._validation_enabled:
            raise AgentError(404, AgentErrorCode.NOT_FOUND)
        if kind == "handoff" and not self._handoff_enabled:
            raise AgentError(404, AgentErrorCode.NOT_FOUND)
        if self._runner.is_disabled:
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
        if self._registry is not None:
            if not self._registry.is_kind_enabled(kind):
                raise AgentError(404, AgentErrorCode.NOT_FOUND)
            if not self._registry.is_runtime_available():
                raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        path: str = scope.get("path", "")
        if path != AGENT_PREFIX and not path.startswith(AGENT_PREFIX + "/"):
            await self._app(scope, receive, send)
            return

        # CORS preflight (already validated by outer CORSMiddleware if origin matched).
        # If an OPTIONS request reaches here without Origin preflight handling, reject as 404.
        request = Request(scope, receive)
        try:
            response = await self._dispatch(request)
        except AgentError as exc:
            response = _error_response(exc)
        except Exception:
            response = _error_response(AgentError(500, AgentErrorCode.INTERNAL_ERROR))

        response.headers["Cache-Control"] = "no-store"
        await response(scope, receive, send)

    async def _dispatch(self, request: Request) -> JSONResponse:
        # 1. Authenticate FIRST on every non-OPTIONS request.
        auth_values = request.headers.getlist(AUTH_HEADER_NAME.lower())
        if len(auth_values) != 1 or not verify_token(auth_values[0], self._token):
            raise AgentError(401, AgentErrorCode.UNAUTHORIZED)

        # 2. Reject any query string or encoded slash/mismatch against raw_path.
        path: str = request.scope.get("path", "")
        raw_path: bytes = request.scope.get("raw_path", path.encode("utf-8"))
        if request.scope.get("query_string") or raw_path != path.encode("utf-8"):
            raise AgentError(404, AgentErrorCode.NOT_FOUND)

        method = request.method

        # 3. Route strictly by canonical path + method; unmatched/wrong method/trailing slash -> 404.
        if path == _CAPABILITIES_PATH:
            if method != "GET":
                raise AgentError(404, AgentErrorCode.NOT_FOUND)
            await ensure_empty_body(request)
            return _json_response(self._capabilities_or_raise(), status_code=200)

        if path == _TASKS_PATH:
            if method != "POST":
                raise AgentError(404, AgentErrorCode.NOT_FOUND)
            session_id = parse_session_header(request)
            body = await read_strict_json(request)
            if not self._audit_enabled and isinstance(body, dict) and body.get("kind") == "audit":
                raise AgentError(404, AgentErrorCode.NOT_FOUND)
            if not self._lineage_enabled and isinstance(body, dict) and body.get("kind") == "lineage":
                raise AgentError(404, AgentErrorCode.NOT_FOUND)
            if not self._validation_enabled and isinstance(body, dict) and body.get("kind") == "validation":
                raise AgentError(404, AgentErrorCode.NOT_FOUND)
            if not self._handoff_enabled and isinstance(body, dict) and body.get("kind") == "handoff":
                raise AgentError(404, AgentErrorCode.NOT_FOUND)
            payload = parse_create_payload(
                body,
                allow_audit=self._audit_enabled,
                allow_lineage=self._lineage_enabled,
                allow_validation=self._validation_enabled,
                allow_handoff=self._handoff_enabled,
            )
            self._ensure_kind_available_or_raise(payload.kind)
            if payload.kind == "audit":
                created = await self._runner.create_audit_task(
                    session_id=session_id,
                    request_id=payload.request_id,
                    generation=payload.generation,
                    scope=payload.scope,
                    snapshot=payload.snapshot,
                )
            elif payload.kind == "lineage":
                created = await self._runner.create_lineage_task(
                    session_id=session_id,
                    request_id=payload.request_id,
                    generation=payload.generation,
                    scope=payload.scope,
                    snapshot=payload.snapshot,
                )
            elif payload.kind == "validation":
                created = await self._runner.create_validation_task(
                    session_id=session_id,
                    request_id=payload.request_id,
                    generation=payload.generation,
                    scope=payload.scope,
                    snapshot=payload.snapshot,
                )
            elif payload.kind == "handoff":
                created = await self._runner.create_handoff_task(
                    session_id=session_id,
                    request_id=payload.request_id,
                    generation=payload.generation,
                    scope=payload.scope,
                    snapshot=payload.snapshot,
                )
            else:
                created = await self._runner.create_task(
                    session_id=session_id,
                    request_id=payload.request_id,
                    kind=payload.kind,
                    generation=payload.generation,
                    scope=payload.scope,
                    snapshot=payload.snapshot,
                )
            return _json_response(created.to_dict(), status_code=201)

        m_cand = _CANDIDATES_RE.fullmatch(path)
        if m_cand is not None:
            if method != "POST":
                raise AgentError(404, AgentErrorCode.NOT_FOUND)
            session_id = parse_session_header(request)
            body = await read_strict_json(request)
            task_id = m_cand.group(1)
            task_kind = self._runner.get_task_kind(session_id, task_id)
            if task_kind is None:
                raise AgentError(404, AgentErrorCode.NOT_FOUND)
            self._ensure_kind_available_or_raise(task_kind)
            if self._audit_enabled and task_kind == "audit":
                audit_payload = parse_audit_candidates_payload(body)
                submitted = await self._runner.submit_audit_candidates(
                    session_id=session_id,
                    task_id=task_id,
                    generation=audit_payload.generation,
                    snapshot=audit_payload.snapshot,
                    items=audit_payload.items,
                )
            elif self._lineage_enabled and task_kind == "lineage":
                lineage_payload = parse_lineage_candidates_payload(body)
                submitted = await self._runner.submit_lineage_candidates(
                    session_id=session_id,
                    task_id=task_id,
                    generation=lineage_payload.generation,
                    snapshot=lineage_payload.snapshot,
                    items=lineage_payload.items,
                )
            elif self._validation_enabled and task_kind == "validation":
                validation_payload = parse_validation_candidates_payload(body)
                submitted = await self._runner.submit_validation_candidates(
                    session_id=session_id,
                    task_id=task_id,
                    generation=validation_payload.generation,
                    snapshot=validation_payload.snapshot,
                    items=validation_payload.items,
                )
            elif self._handoff_enabled and task_kind == "handoff":
                handoff_payload = parse_handoff_candidates_payload(body)
                submitted = await self._runner.submit_handoff_candidates(
                    session_id=session_id,
                    task_id=task_id,
                    generation=handoff_payload.generation,
                    snapshot=handoff_payload.snapshot,
                    preview_digest=handoff_payload.preview_digest,
                    items=handoff_payload.items,
                )
            else:
                payload = parse_candidates_payload(body)
                submitted = await self._runner.submit_candidates(
                    session_id=session_id,
                    task_id=task_id,
                    generation=payload.generation,
                    snapshot=payload.snapshot,
                    items=payload.items,
                )
            return _json_response(submitted.to_dict(), status_code=200)

        m_resume = _RESUME_RE.fullmatch(path)
        if m_resume is not None:
            if method != "POST":
                raise AgentError(404, AgentErrorCode.NOT_FOUND)
            session_id = parse_session_header(request)
            body = await read_strict_json(request)
            task_id = m_resume.group(1)
            task_kind = self._runner.get_task_kind(session_id, task_id)
            if task_kind is None:
                raise AgentError(404, AgentErrorCode.NOT_FOUND)
            self._ensure_kind_available_or_raise(task_kind)
            if self._audit_enabled and task_kind == "audit":
                audit_resume = parse_audit_resume_payload(body)
                resumed_audit = await self._runner.resume_audit_task(
                    session_id=session_id,
                    task_id=task_id,
                    generation=audit_resume.generation,
                    snapshot=audit_resume.snapshot,
                    pause_id=audit_resume.pause_id,
                    action=audit_resume.action,
                )
                return _json_response(resumed_audit.to_dict(), status_code=200)
            if self._lineage_enabled and task_kind == "lineage":
                lineage_resume = parse_lineage_resume_payload(body)
                resumed_lineage = await self._runner.resume_lineage_task(
                    session_id=session_id,
                    task_id=task_id,
                    generation=lineage_resume.generation,
                    snapshot=lineage_resume.snapshot,
                    pause_id=lineage_resume.pause_id,
                    action=lineage_resume.action,
                )
                return _json_response(resumed_lineage.to_dict(), status_code=200)
            if self._validation_enabled and task_kind == "validation":
                validation_resume = parse_validation_resume_payload(body)
                resumed_validation = await self._runner.resume_validation_task(
                    session_id=session_id,
                    task_id=task_id,
                    generation=validation_resume.generation,
                    snapshot=validation_resume.snapshot,
                    pause_id=validation_resume.pause_id,
                    action=validation_resume.action,
                )
                return _json_response(resumed_validation.to_dict(), status_code=200)
            if self._handoff_enabled and task_kind == "handoff":
                handoff_resume = parse_handoff_resume_payload(body)
                resumed_handoff = await self._runner.resume_handoff_task(
                    session_id=session_id,
                    task_id=task_id,
                    generation=handoff_resume.generation,
                    snapshot=handoff_resume.snapshot,
                    pause_id=handoff_resume.pause_id,
                    action=handoff_resume.action,
                    preview_digest=handoff_resume.preview_digest,
                )
                return _json_response(resumed_handoff.to_dict(), status_code=200)
            payload = parse_resume_payload(body)
            resumed = await self._runner.resume_task(
                session_id=session_id,
                task_id=task_id,
                generation=payload.generation,
                snapshot=payload.snapshot,
                pause_id=payload.pause_id,
                selected_slots=payload.selected_slots,
            )
            return _json_response(resumed.to_dict(), status_code=200)

        m_cancel = _CANCEL_RE.fullmatch(path)
        if m_cancel is not None:
            if method != "POST":
                raise AgentError(404, AgentErrorCode.NOT_FOUND)
            session_id = parse_session_header(request)
            body = await read_strict_json(request)
            payload = parse_cancel_payload(body)
            terminal = await self._runner.cancel_task(
                session_id=session_id,
                task_id=m_cancel.group(1),
                generation=payload.generation,
            )
            return _json_response(terminal.to_dict(), status_code=200)

        m_task = _TASK_RE.fullmatch(path)
        if m_task is not None:
            if method == "GET":
                session_id = parse_session_header(request)
                generation = parse_generation_header(request)
                await ensure_empty_body(request)
                status_res = await self._runner.get_status(
                    session_id=session_id,
                    task_id=m_task.group(1),
                    generation=generation,
                )
                return _json_response(status_res.to_dict(), status_code=200)
            if method == "DELETE":
                session_id = parse_session_header(request)
                generation = parse_generation_header(request)
                await ensure_empty_body(request)
                released = await self._runner.release_task(
                    session_id=session_id,
                    task_id=m_task.group(1),
                    generation=generation,
                )
                return _json_response(released.to_dict(), status_code=200)
            raise AgentError(404, AgentErrorCode.NOT_FOUND)

        raise AgentError(404, AgentErrorCode.NOT_FOUND)
