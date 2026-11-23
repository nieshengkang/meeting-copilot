"""Unit tests for M2 Embedding providers (Mock & OpenAI-compat) and Hybrid RRF search (AC-6)."""

from __future__ import annotations

import asyncio
import json
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import httpx
import pytest

from app.core.errors import AppError, ErrorCode
from app.domain.kb.search import bm25_rank, build_effective_query, rrf_fuse
from app.providers.mock import MOCK_EMBEDDING_DIM, MockEmbeddingProvider
from app.providers.openai_compat import OpenAICompatEmbeddingProvider
from app.storage.kb_repo import SearchCandidateChunk
from app.storage.vector_store import VectorHit


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_mock_embedding_deterministic_64d_normalized_and_is_mock_true() -> None:
    provider = MockEmbeddingProvider()
    texts = [
        "积分过期策略：滚动12个月自动清零",
        "积分过期策略：滚动12个月自动清零",
        "滚动12个月积分过期清零规则",
        "数据库连接池最大并发配置参数",
    ]
    res1 = asyncio.run(provider.embed_texts(texts))
    res2 = asyncio.run(provider.embed_texts(texts))

    assert res1.is_mock is True
    assert res1.provider == "mock"
    assert res1.model == "mock-embed"
    assert res1.dim == MOCK_EMBEDDING_DIM == 64
    assert len(res1.vectors) == len(texts)
    assert res1.vectors == res2.vectors  # 100% deterministic

    for vec in res1.vectors:
        assert len(vec) == 64
        norm = math.sqrt(sum(v * v for v in vec))
        assert abs(norm - 1.0) < 1e-6

    # Identical texts have cosine == 1.0
    assert abs(_cosine(res1.vectors[0], res1.vectors[1]) - 1.0) < 1e-6
    # Semantically overlapping Chinese text ranks closer than unrelated text
    assert _cosine(res1.vectors[0], res1.vectors[2]) > _cosine(res1.vectors[0], res1.vectors[3])


def test_openai_compat_embedding_posts_embeddings_and_sorts_by_index() -> None:
    captured: list[tuple[str, str, str | None, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append(
            (request.method, str(request.url), request.headers.get("Authorization"), body)
        )
        # Intentionally return reversed index order to test index alignment
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.0, 1.0, 0.0, 0.0]},
                    {"index": 0, "embedding": [1.0, 0.0, 0.0, 0.0]},
                ]
            },
        )

    provider = OpenAICompatEmbeddingProvider(
        provider="openai",
        base_url="https://embed.example.test/v1/",
        model="text-embedding-3-small",
        api_key="sk-embed-secret-test",
        transport=httpx.MockTransport(handler),
    )

    result = asyncio.run(provider.embed_texts(["first", "second"]))
    assert result.is_mock is False
    assert result.provider == "openai"
    assert result.model == "text-embedding-3-small"
    assert result.dim == 4
    assert result.vectors == [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]]

    assert len(captured) == 1
    method, url, auth, req_body = captured[0]
    assert method == "POST"
    assert url == "https://embed.example.test/v1/embeddings"
    assert auth == "Bearer sk-embed-secret-test"
    assert req_body == {"model": "text-embedding-3-small", "input": ["first", "second"]}


def test_openai_compat_embedding_missing_key_rejected_except_ollama() -> None:
    openai_provider = OpenAICompatEmbeddingProvider(
        provider="openai",
        base_url="https://embed.example.test/v1",
        model="text-embedding-3-small",
        api_key=None,
    )
    with pytest.raises(AppError) as exc:
        asyncio.run(openai_provider.embed_texts(["hello"]))
    assert exc.value.code == ErrorCode.PROVIDER_NOT_CONFIGURED
    assert exc.value.status_code == 400


def test_ollama_embedding_loopback_bypasses_env_proxy_and_allows_empty_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_auth: list[str | None] = []
    seen_paths: list[str] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            seen_paths.append(self.path)
            seen_auth.append(self.headers.get("Authorization"))
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            body = json.dumps(
                {"data": [{"index": 0, "embedding": [0.25, 0.5, 0.75]}]}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)

    try:
        provider = OpenAICompatEmbeddingProvider(
            provider="ollama",
            base_url=f"http://127.0.0.1:{port}/v1",
            model="nomic-embed-text",
            api_key=None,
        )
        result = asyncio.run(provider.embed_texts(["测试本地 Ollama Embedding"]))
        assert result.is_mock is False
        assert result.provider == "ollama"
        assert result.dim == 3
        assert result.vectors == [[0.25, 0.5, 0.75]]
        assert seen_paths == ["/v1/embeddings"]
        assert seen_auth == [None]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_build_effective_query_matches_contract_expansion() -> None:
    eff = build_effective_query(
        "积分过期是自然年清零还是滚动12个月",
        meeting_topic="会员积分 V3 评审",
        terms=["滚动12个月", "自然年清零"],
    )
    assert eff == "积分过期是自然年清零还是滚动12个月 会员积分 V3 评审 滚动12个月 自然年清零"


def test_bm25_and_rrf_fusion_ranking() -> None:
    candidates = [
        SearchCandidateChunk(
            chunk_id="chk_1",
            doc_id="doc_1",
            kb_id="default",
            doc_name="积分体系PRD-V2.docx",
            version="V2",
            heading_path="积分体系 V2 › 3. 规则 › 3.2 过期策略",
            content="会员积分采用滚动12个月过期清零策略，到期前7天推送提醒。",
            chunk_index=0,
            char_count=31,
        ),
        SearchCandidateChunk(
            chunk_id="chk_2",
            doc_id="doc_1",
            kb_id="default",
            doc_name="积分体系PRD-V2.docx",
            version="V2",
            heading_path="积分体系 V2 › 4. 退款",
            content="订单发生全额退款时，系统自动扣减已发放积分。",
            chunk_index=1,
            char_count=24,
        ),
        SearchCandidateChunk(
            chunk_id="chk_3",
            doc_id="doc_2",
            kb_id="default",
            doc_name="风控规范-V1.md",
            version="V1",
            heading_path="风控规范 › 限流",
            content="接口限流阈值为每秒100次请求。",
            chunk_index=0,
            char_count=16,
        ),
    ]

    bm25_hits = bm25_rank("积分过期 滚动12个月 清零", candidates, top_n=5)
    assert bm25_hits
    assert bm25_hits[0][0] == "chk_1"
    assert bm25_hits[0][1] > 0

    vector_hits = [
        VectorHit(chunk_id="chk_3", kb_id="default", doc_id="doc_2", vector_score=0.95),
        VectorHit(chunk_id="chk_1", kb_id="default", doc_id="doc_1", vector_score=0.88),
        VectorHit(chunk_id="chk_2", kb_id="default", doc_id="doc_1", vector_score=0.82),
    ]

    fused = rrf_fuse(
        vector_hits=vector_hits,
        bm25_hits=bm25_hits,
        candidates_by_id={c.chunk_id: c for c in candidates},
        top_k=5,
        rrf_k=60,
    )
    # chk_1 (vec rank 2 + bm25 rank 1 = 1/62 + 1/61) outranks chk_3 (vec rank 1 only = 1/61)
    assert fused[0].chunk_id == "chk_1"
    expected_rrf = round(1.0 / 62 + 1.0 / 61, 6)
    assert abs(fused[0].score - expected_rrf) < 1e-6
    assert fused[0].vector_score == 0.88
    assert fused[0].bm25_score > 0
    # chk_3 only matched vector so bm25_score == 0.0
    chk3_hit = next(h for h in fused if h.chunk_id == "chk_3")
    assert chk3_hit.bm25_score == 0.0
    assert chk3_hit.score == round(1.0 / 61, 6)
