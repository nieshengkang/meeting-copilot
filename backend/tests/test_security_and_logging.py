"""AC-2, AC-4 & architecture boundary tests: auth, log redaction, and import rules."""

from __future__ import annotations

import ast
import io
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import APP_VERSION
from app.core.logging import SecretRedactingFilter, redact_text
from app.core.secrets import InMemorySecretStore


def test_health_is_unauthenticated(client: TestClient) -> None:
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["version"] == APP_VERSION
    assert isinstance(body["uptime_ms"], int) and body["uptime_ms"] >= 0
    assert set(body.keys()) == {"status", "version", "uptime_ms"}


@pytest.mark.parametrize(
    ("method", "path", "json_body"),
    [
        ("GET", "/api/v1/settings", None),
        ("PUT", "/api/v1/settings", {}),
        ("PUT", "/api/v1/runtime/secrets", {}),
        ("POST", "/api/v1/connectivity/test", {"target": "llm"}),
        ("POST", "/api/v1/network/diagnose", {"timeout_ms": 500}),
    ],
)
@pytest.mark.parametrize("bad_headers", [{}, {"X-MC-Token": ""}, {"X-MC-Token": "wrong-token"}])
def test_protected_rest_endpoints_require_valid_token(
    client: TestClient,
    method: str,
    path: str,
    json_body: dict | None,
    bad_headers: dict[str, str],
) -> None:
    resp = client.request(method, path, headers=bad_headers, json=json_body)
    assert resp.status_code == 401
    body = resp.json()
    assert body["error"]["code"] == "UNAUTHORIZED"
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    assert isinstance(body["error"]["details"], dict)


def test_log_redacting_filter_masks_patterns_and_runtime_secrets() -> None:
    store = InMemorySecretStore()
    store.sync(
        update_asr=True,
        asr_secret_id="AKID_SENSITIVE_123456",
        asr_secret_key="TENCENT_SECRET_KEY_999999",
        update_llm_keys=True,
        llm_keys={"p1": "sk-proj-supersecretkeyvalue123456"},
        update_embedding_key=True,
        embedding_api_key="embed-raw-secret-abcdefg",
    )

    # repr/str must never leak secrets
    store_repr = repr(store)
    for raw in store.iter_secret_values():
        assert raw not in store_repr

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    redactor = SecretRedactingFilter(secret_values_provider=store.iter_secret_values)
    handler.addFilter(redactor)

    test_logger = logging.getLogger("mc.test.redaction")
    test_logger.handlers.clear()
    test_logger.propagate = False
    test_logger.setLevel(logging.DEBUG)
    test_logger.addHandler(handler)

    test_logger.info(
        "Auth failed: api_key=%s secret_id=%s secret_key=%s header X-MC-Token: tok_abc123 "
        "Authorization: Bearer bearer_xyz999 url=ws://127.0.0.1:9000/ws/events?token=query_tok_777 "
        "raw=%s",
        "sk-proj-supersecretkeyvalue123456",
        "AKID_SENSITIVE_123456",
        "TENCENT_SECRET_KEY_999999",
        "embed-raw-secret-abcdefg",
    )

    output = stream.getvalue()
    for leaked in [
        "sk-proj-supersecretkeyvalue123456",
        "AKID_SENSITIVE_123456",
        "TENCENT_SECRET_KEY_999999",
        "embed-raw-secret-abcdefg",
        "tok_abc123",
        "bearer_xyz999",
        "query_tok_777",
    ]:
        assert leaked not in output
    assert "***" in output


def test_redact_text_handles_json_secrets() -> None:
    raw = '{"api_key": "my-secret-value", "secret_key": "another-secret", "ok": true}'
    redacted = redact_text(raw)
    assert "my-secret-value" not in redacted
    assert "another-secret" not in redacted
    assert '"ok": true' in redacted


def test_log_redacting_filter_masks_exception_traceback() -> None:
    runtime_secret = "raw-runtime-secret-value-98765"
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    handler.addFilter(SecretRedactingFilter(secret_values_provider=lambda: [runtime_secret]))

    test_logger = logging.getLogger("mc.test.redaction.exc")
    test_logger.handlers.clear()
    test_logger.propagate = False
    test_logger.setLevel(logging.DEBUG)
    test_logger.addHandler(handler)

    try:
        raise RuntimeError(
            f"boom sk-secret-999999 ?token=tok-xyz leaked={runtime_secret}"
        )
    except RuntimeError:
        test_logger.exception("Request failed during probe")

    output = stream.getvalue()
    assert "RuntimeError:" in output
    assert "***" in output
    assert "sk-secret-999999" not in output
    assert "tok-xyz" not in output
    assert runtime_secret not in output


@pytest.mark.parametrize(
    "origin",
    ["null", "http://127.0.0.1:5173", "http://localhost:5173"],
)
def test_cors_preflight_allows_local_origins(client: TestClient, origin: str) -> None:
    resp = client.options(
        "/api/v1/settings",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "Content-Type, X-MC-Token",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == origin
    allowed_headers = (resp.headers.get("access-control-allow-headers") or "").lower()
    assert "x-mc-token" in allowed_headers
    assert "content-type" in allowed_headers
    assert resp.headers.get("access-control-allow-credentials") != "true"


def test_cors_rejects_external_origin(client: TestClient) -> None:
    evil_origin = "https://evil.example.com"
    preflight = client.options(
        "/api/v1/settings",
        headers={
            "Origin": evil_origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "X-MC-Token",
        },
    )
    assert preflight.status_code == 400
    assert preflight.headers.get("access-control-allow-origin") != evil_origin
    assert "access-control-allow-origin" not in preflight.headers

    health_resp = client.get("/api/v1/health", headers={"Origin": evil_origin})
    assert health_resp.status_code == 200
    assert health_resp.headers.get("access-control-allow-origin") is None


def test_architecture_import_boundaries() -> None:
    app_root = Path(__file__).resolve().parents[1] / "app"

    # 1. backend/app/api/** must NEVER import sqlite3
    for py_file in (app_root / "api").rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "sqlite3", f"sqlite3 imported in {py_file}"
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "sqlite3", f"sqlite3 imported in {py_file}"

    # 2. backend/app/providers/** must NEVER import app.api
    for py_file in (app_root / "providers").rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("app.api"), f"app.api imported in {py_file}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("app.api"), f"app.api imported in {py_file}"

    # 3. backend/app/domain/** submodules must NEVER import sibling app.domain.* modules
    for py_file in (app_root / "domain").rglob("*.py"):
        if py_file.name == "__init__.py":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("app.domain."), f"cross-domain import in {py_file}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("app.domain."), f"cross-domain import in {py_file}"

    # 4. No wildcard bind address literal anywhere in backend/app/**
    wildcard = ".".join(["0", "0", "0", "0"])
    for py_file in app_root.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        assert wildcard not in content, f"Wildcard host literal found in {py_file}"
