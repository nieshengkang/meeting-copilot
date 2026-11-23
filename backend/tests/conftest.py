"""Shared pytest fixtures for M1 backend tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import RuntimeConfig
from app.main import create_app


@pytest.fixture()
def auth_token() -> str:
    return "mc-test-high-entropy-token-0123456789abcdef0123456789abcdef"


@pytest.fixture()
def auth_headers(auth_token: str) -> dict[str, str]:
    return {"X-MC-Token": auth_token}


@pytest.fixture()
def runtime_config(tmp_path: Path, auth_token: str) -> RuntimeConfig:
    return RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token=auth_token,
        data_dir=tmp_path / "data",
        log_level="INFO",
    )


@pytest.fixture()
def app_factory(
    runtime_config: RuntimeConfig,
) -> Callable[..., FastAPI]:
    def _make(
        *,
        config: RuntimeConfig | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
        **kwargs: object,
    ) -> FastAPI:
        return create_app(
            config or runtime_config,
            http_transport=http_transport,
            **kwargs,  # type: ignore[arg-type]
        )

    return _make


@pytest.fixture()
def client(app_factory: Callable[..., FastAPI]) -> TestClient:
    app = app_factory()
    with TestClient(app) as test_client:
        yield test_client
