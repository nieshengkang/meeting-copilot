"""Unit tests for TTFT P90 optimizations (HTTP pooling, BM25 overlap, LanceDB cache, fast empty check)."""

from __future__ import annotations

import asyncio
from pathlib import Path
import threading
import time
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from app.core.errors import AppError
from app.core.network import NetworkAttempt, NetworkPolicy, SharedHttpClientPool
from app.core.secrets import InMemorySecretStore
from app.domain.kb.service import KBService
from app.main import search_effective_hits_for_explain
from app.providers.base import ConnectivityResult, EmbeddingBatchResult, EmbeddingProvider
from app.providers.openai_compat import OpenAICompatEmbeddingProvider, OpenAICompatLLMProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import Database
from app.storage.kb_repo import KBRepository
from app.storage.settings_repo import SettingsRepository
from app.storage.vector_store import LanceVectorStore, VectorRecord


def test_shared_http_client_pool_reuses_and_isolates_and_closes() -> None:
    async def _run() -> None:
        pool = SharedHttpClientPool(max_clients=4)
        direct_policy = NetworkPolicy(mode="direct", http_client_pool=pool)
        proxy_a = NetworkPolicy(
            mode="custom",
            proxy_url="http://127.0.0.1:8080",
            proxy_username="alice",
            proxy_password="pw1",
            http_client_pool=pool,
        )
        proxy_b = NetworkPolicy(
            mode="custom",
            proxy_url="http://127.0.0.1:8080",
            proxy_username="alice",
            proxy_password="pw2",
            http_client_pool=pool,
        )

        att_d = direct_policy.iter_attempts("https://dashscope.aliyuncs.com/compatible-mode/v1")[0]
        att_a = proxy_a.iter_attempts("https://dashscope.aliyuncs.com/compatible-mode/v1")[0]
        att_b = proxy_b.iter_attempts("https://dashscope.aliyuncs.com/compatible-mode/v1")[0]

        async with direct_policy.acquire_async_client(att_d, timeout_sec=5.0) as c1:
            pass
        async with direct_policy.acquire_async_client(att_d, timeout_sec=10.0) as c2:
            pass
        assert c1 is c2
        assert not c1.is_closed

        async with proxy_a.acquire_async_client(att_a, timeout_sec=5.0) as ca:
            pass
        async with proxy_b.acquire_async_client(att_b, timeout_sec=5.0) as cb:
            pass
        assert ca is not cb
        assert ca is not c1
        assert pool.cached_count() == 3

        await pool.discard_client(direct_policy, att_d)
        assert c1.is_closed
        assert pool.cached_count() == 2

        await pool.aclose()
        assert ca.is_closed
        assert cb.is_closed
        assert pool.cached_count() == 0

    asyncio.run(_run())


def test_stream_chat_retries_once_on_stale_pooled_remote_protocol_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeStreamCtx:
        def __init__(self, mode: str) -> None:
            self._mode = mode
            self.status_code = 200

        async def __aenter__(self) -> _FakeStreamCtx:
            if self._mode == "stale":
                raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"hello"}}]}'
            yield "data: [DONE]"

    class _FakeClient:
        def __init__(self, mode: str) -> None:
            self._mode = mode
            self.is_closed = False

        def stream(self, *_args: Any, **_kwargs: Any) -> _FakeStreamCtx:
            return _FakeStreamCtx(self._mode)

        async def aclose(self) -> None:
            self.is_closed = True

    calls: list[str] = []

    async def _fake_get_client(self, _policy: NetworkPolicy, _attempt: NetworkAttempt, *, timeout_sec: float):
        mode = "stale" if len(calls) == 0 else "ok"
        calls.append(mode)
        return _FakeClient(mode)

    discarded: list[str] = []

    async def _fake_discard(self, _policy: NetworkPolicy, _attempt: NetworkAttempt) -> None:
        discarded.append("discarded")

    monkeypatch.setattr(SharedHttpClientPool, "get_client", _fake_get_client)
    monkeypatch.setattr(SharedHttpClientPool, "discard_client", _fake_discard)

    pool = SharedHttpClientPool()
    policy = NetworkPolicy(mode="direct", http_client_pool=pool)
    provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key="test-key",
        network_policy=policy,
    )

    async def _collect() -> list[str]:
        return [chunk async for chunk in provider.stream_chat([{"role": "user", "content": "hi"}])]

    chunks = asyncio.run(_collect())
    assert chunks == ["hello"]
    assert calls == ["stale", "ok"]
    assert discarded == ["discarded"]


def test_stream_chat_does_not_retry_after_emitting_token(monkeypatch: pytest.MonkeyPatch) -> None:
    class _PartialStreamCtx:
        status_code = 200

        async def __aenter__(self) -> _PartialStreamCtx:
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"partial"}}]}'
            raise httpx.RemoteProtocolError("dropped mid-stream")

    class _FakeClient:
        is_closed = False

        def stream(self, *_args: Any, **_kwargs: Any) -> _PartialStreamCtx:
            return _PartialStreamCtx()

        async def aclose(self) -> None:
            self.is_closed = True

    calls = 0

    async def _fake_get_client(self, _policy: NetworkPolicy, _attempt: NetworkAttempt, *, timeout_sec: float):
        nonlocal calls
        calls += 1
        return _FakeClient()

    discarded = 0

    async def _fake_discard(self, _policy: NetworkPolicy, _attempt: NetworkAttempt) -> None:
        nonlocal discarded
        discarded += 1

    monkeypatch.setattr(SharedHttpClientPool, "get_client", _fake_get_client)
    monkeypatch.setattr(SharedHttpClientPool, "discard_client", _fake_discard)

    pool = SharedHttpClientPool()
    policy = NetworkPolicy(mode="direct", http_client_pool=pool)
    provider = OpenAICompatLLMProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus",
        api_key="test-key",
        network_policy=policy,
    )

    async def _collect() -> list[str]:
        out: list[str] = []
        async for chunk in provider.stream_chat([{"role": "user", "content": "hi"}]):
            out.append(chunk)
        return out

    with pytest.raises(AppError):
        asyncio.run(_collect())
    assert calls == 1
    assert discarded == 0


def test_embed_texts_retries_once_on_stale_pooled_remote_protocol_error(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class _FakeResponse:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {"data": [{"index": 0, "embedding": [1.0, 0.0, 0.0, 0.0]}]}

    class _FakeClient:
        def __init__(self, mode: str) -> None:
            self._mode = mode
            self.is_closed = False

        async def post(self, *_args: Any, **_kwargs: Any) -> _FakeResponse:
            if self._mode == "stale":
                raise httpx.RemoteProtocolError("stale keep-alive closed")
            return _FakeResponse()

        async def aclose(self) -> None:
            self.is_closed = True

    async def _fake_get_client(self, _policy: NetworkPolicy, _attempt: NetworkAttempt, *, timeout_sec: float):
        mode = "stale" if not calls else "ok"
        calls.append(mode)
        return _FakeClient(mode)

    discarded = 0

    async def _fake_discard(self, _policy: NetworkPolicy, _attempt: NetworkAttempt) -> None:
        nonlocal discarded
        discarded += 1

    monkeypatch.setattr(SharedHttpClientPool, "get_client", _fake_get_client)
    monkeypatch.setattr(SharedHttpClientPool, "discard_client", _fake_discard)

    pool = SharedHttpClientPool()
    policy = NetworkPolicy(mode="direct", http_client_pool=pool)
    provider = OpenAICompatEmbeddingProvider(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="text-embedding-v4",
        api_key="test-key",
        network_policy=policy,
    )
    res = asyncio.run(provider.embed_texts(["hello"]))
    assert res.dim == 4
    assert calls == ["stale", "ok"]
    assert discarded == 1


def test_kb_search_overlaps_bm25_with_embed_and_handles_write_and_error(tmp_path: Path) -> None:
    db = Database(tmp_path / "overlap.db")
    db.initialize()
    kb_repo = KBRepository(db)
    settings_repo = SettingsRepository(db)
    secret_store = InMemorySecretStore()
    registry = ProviderRegistry()
    vector_store = LanceVectorStore(tmp_path / "lancedb")

    kb_repo.save_document_with_chunks(
        doc_id="doc_1",
        kb_id="default",
        filename="订单超时规则-V2.md",
        version="V2",
        file_ext=".md",
        file_size=128,
        file_path=str(tmp_path / "kb" / "doc_1.md"),
        content_md="# 订单超时\n\n普通用户30分钟自动取消。",
        status="ready",
        error_message="",
        enabled=True,
        chunks=[("chk_1", 0, "# 订单超时", "普通用户未支付订单30分钟自动取消", 18)],
    )
    kb_repo.update_kb_embedding_meta(
        "default",
        embedding_provider="stub-embed",
        embedding_model="stub-model",
        embedding_dim=4,
    )
    vector_store.upsert_document_vectors(
        "default",
        "doc_1",
        [VectorRecord("chk_1", "default", "doc_1", [1.0, 0.0, 0.0, 0.0], "# 订单超时", "普通用户未支付订单30分钟自动取消")],
        4,
    )

    bm25_started = threading.Event()
    overlap_seen = False

    class _SlowEmbed(EmbeddingProvider):
        @property
        def provider_name(self) -> str:
            return "stub-embed"

        @property
        def model_name(self) -> str:
            return "stub-model"

        @property
        def is_mock(self) -> bool:
            return False

        async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
            return ConnectivityResult(target="embedding", provider="stub-embed", ok=True, latency_ms=1, message="ok", is_mock=False)

        async def embed_texts(self, texts: list[str], *, timeout_ms: int = 30000) -> EmbeddingBatchResult:
            nonlocal overlap_seen
            for _ in range(150):
                if bm25_started.is_set():
                    overlap_seen = True
                    break
                await asyncio.sleep(0.01)
            return EmbeddingBatchResult(
                vectors=[[1.0, 0.0, 0.0, 0.0]],
                dim=4,
                provider="stub-embed",
                model="stub-model",
                is_mock=False,
            )

    service = KBService(
        kb_repo=kb_repo,
        settings_repo=settings_repo,
        secret_store=secret_store,
        provider_registry=registry,
        vector_store=vector_store,
        kb_files_dir=tmp_path / "kb",
    )
    orig_build = service._bm25_cache.get_or_build

    def _wrapped_get_or_build(key, builder):
        bm25_started.set()
        return orig_build(key, builder)

    service._bm25_cache.get_or_build = _wrapped_get_or_build  # type: ignore[method-assign]
    service._resolve_embedding_provider = lambda: _SlowEmbed()  # type: ignore[method-assign]
    service._active_embedding_info = lambda: MagicMock(provider="stub-embed", model="stub-model", is_mock=False)  # type: ignore[method-assign]

    res = asyncio.run(service.search(query="订单超时取消", kb_ids=["default"], top_k=5))
    assert overlap_seen is True
    assert len(res.hits) == 1
    assert res.hits[0].chunk_id == "chk_1"


def test_lance_vector_store_caches_connection_and_handles_empty_table(tmp_path: Path) -> None:
    store = LanceVectorStore(tmp_path / "lancedb")
    store.upsert_document_vectors(
        "kb_a",
        "doc_a",
        [VectorRecord("c1", "kb_a", "doc_a", [1.0, 0.0, 0.0, 0.0], "h", "body")],
        4,
    )
    conn1 = store._connect()
    conn2 = store._connect()
    assert conn1 is conn2

    store.delete_document_vectors("kb_a", "doc_a")
    assert store.search("kb_a", [1.0, 0.0, 0.0, 0.0], limit=5) == []


def test_search_effective_hits_fast_empty_check_skips_list_searchable_chunks(tmp_path: Path) -> None:
    db = Database(tmp_path / "fast_empty.db")
    db.initialize()
    kb_repo = KBRepository(db)
    kb_repo.list_searchable_chunks = MagicMock(side_effect=AssertionError("must not read full chunks"))  # type: ignore[method-assign]
    res = asyncio.run(
        search_effective_hits_for_explain(
            kb_repo=kb_repo,
            kb_service=MagicMock(),
            query="hello",
            kb_ids=["default"],
            meeting_topic="t",
            top_k=5,
        )
    )
    assert res.kb_empty is True
    assert res.hits == []
