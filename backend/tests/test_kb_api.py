"""Integration tests for M2 Knowledge Base REST API (AC-2, AC-3, AC-4, AC-5, AC-6 & CORS PATCH)."""

from __future__ import annotations

import asyncio
import io
import json
from collections.abc import Callable
from pathlib import Path

import docx
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import RuntimeConfig
from app.core.errors import AppError, ErrorCode
from app.domain.kb.service import UploadDocumentResult
from app.storage.settings_repo import default_settings_dict


def _build_docx_bytes(title: str, sections: list[tuple[str, str]], table: list[list[str]] | None = None) -> bytes:
    document = docx.Document()
    document.add_heading(title, level=1)
    for heading, body in sections:
        document.add_heading(heading, level=2)
        document.add_paragraph(body)
    if table:
        tbl = document.add_table(rows=len(table), cols=len(table[0]))
        for r_idx, row in enumerate(table):
            for c_idx, val in enumerate(row):
                tbl.cell(r_idx, c_idx).text = val
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize(
    ("path", "origin"),
    [
        ("/api/v1/kbs/default", "http://127.0.0.1:5173"),
        ("/api/v1/kbs/default", "http://localhost:5173"),
        ("/api/v1/documents/doc_1", "null"),
    ],
)
def test_cors_preflight_allows_patch_for_m2_routes(
    client: TestClient,
    path: str,
    origin: str,
) -> None:
    resp = client.options(
        path,
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "Content-Type, X-MC-Token",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == origin
    allowed_methods = (resp.headers.get("access-control-allow-methods") or "").upper()
    assert "PATCH" in allowed_methods


@pytest.mark.parametrize(
    ("method", "path", "json_body"),
    [
        ("GET", "/api/v1/kbs", None),
        ("POST", "/api/v1/kbs", {"name": "未鉴权库"}),
        ("PATCH", "/api/v1/kbs/default", {"name": "改名"}),
        ("DELETE", "/api/v1/kbs/kb_123", None),
        ("POST", "/api/v1/kbs/default/reindex", None),
        ("GET", "/api/v1/kbs/default/documents", None),
        ("POST", "/api/v1/kbs/default/documents/upload", None),
        ("GET", "/api/v1/documents/doc_123", None),
        ("PATCH", "/api/v1/documents/doc_123", {"enabled": False}),
        ("POST", "/api/v1/documents/doc_123/reparse", None),
        ("DELETE", "/api/v1/documents/doc_123", None),
        ("POST", "/api/v1/kb/search", {"query": "积分过期"}),
    ],
)
def test_m2_endpoints_require_valid_token(
    client: TestClient,
    method: str,
    path: str,
    json_body: dict | None,
) -> None:
    for bad_headers in ({}, {"X-MC-Token": "wrong-token"}):
        resp = client.request(method, path, headers=bad_headers, json=json_body)
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "UNAUTHORIZED"


def test_multi_kb_crud_and_default_kb_protection(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    # Startup auto-creates 'default' KB
    list_resp = client.get("/api/v1/kbs", headers=auth_headers)
    assert list_resp.status_code == 200
    data = list_resp.json()
    assert data["active_embedding"] == {
        "provider": "mock",
        "model": "mock-embed",
        "is_mock": True,
    }
    assert len(data["items"]) == 1
    default_kb = data["items"][0]
    assert default_kb["id"] == "default"
    assert default_kb["name"] == "默认知识库"
    assert default_kb["enabled"] is True
    assert default_kb["doc_count"] == 0
    assert default_kb["chunk_count"] == 0
    assert default_kb["needs_reindex"] is False

    # Create a custom KB
    create_resp = client.post(
        "/api/v1/kbs",
        headers=auth_headers,
        json={"name": "积分项目", "description": "会员与积分需求文档"},
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    kb_id = created["id"]
    assert kb_id.startswith("kb_")
    assert created["name"] == "积分项目"
    assert created["description"] == "会员与积分需求文档"
    assert created["enabled"] is True

    # Patch custom KB
    patch_resp = client.patch(
        f"/api/v1/kbs/{kb_id}",
        headers=auth_headers,
        json={"name": "积分项目 V3", "enabled": False},
    )
    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert patched["name"] == "积分项目 V3"
    assert patched["enabled"] is False

    # Default KB cannot be deleted
    del_default = client.delete("/api/v1/kbs/default", headers=auth_headers)
    assert del_default.status_code == 400
    assert del_default.json()["error"]["code"] == "VALIDATION_ERROR"

    # Delete custom KB succeeds
    del_resp = client.delete(f"/api/v1/kbs/{kb_id}", headers=auth_headers)
    assert del_resp.status_code == 200
    assert del_resp.json() == {"deleted": True, "kb_id": kb_id}

    # Deleting non-existent KB returns 404 KB_NOT_FOUND
    missing_resp = client.delete(f"/api/v1/kbs/{kb_id}", headers=auth_headers)
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error"]["code"] == "KB_NOT_FOUND"


def test_upload_validation_400_413_422_and_path_traversal_safety(
    client: TestClient,
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
) -> None:
    # 400 UNSUPPORTED_FILE_TYPE (including legacy .doc hint)
    resp_doc = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={"file": ("legacy_spec.doc", b"legacy binary doc", "application/msword")},
    )
    assert resp_doc.status_code == 400
    assert resp_doc.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"
    assert resp_doc.json()["error"]["details"]["legacy_doc_hint"] is True

    # 413 FILE_TOO_LARGE (> 50 MB)
    oversized = b"x" * (50 * 1024 * 1024 + 64)
    resp_big = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={"file": ("huge.md", oversized, "text/markdown")},
    )
    assert resp_big.status_code == 413
    assert resp_big.json()["error"]["code"] == "FILE_TOO_LARGE"

    # 422 DOC_PARSE_FAILED for corrupted .docx
    resp_corrupt = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={"file": ("broken.docx", b"corrupt-bytes", "application/octet-stream")},
    )
    assert resp_corrupt.status_code == 422
    assert resp_corrupt.json()["error"]["code"] == "DOC_PARSE_FAILED"

    # Path traversal filename must be sanitized and stored strictly under kb_files/default/<doc_id>.md
    resp_safe = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={"file": ("../../outside/safe-V1.2.md", "# 安全测试\n\n正文内容。".encode("utf-8"), "text/markdown")},
    )
    assert resp_safe.status_code == 201
    doc = resp_safe.json()
    assert doc["filename"] == "safe-V1.2.md"
    assert doc["version"] == "V1.2"
    assert doc["is_mock"] is True
    assert "file_path" not in doc

    expected_disk = runtime_config.kb_files_dir / "default" / f"{doc['id']}.md"
    assert expected_disk.is_file()
    assert not (runtime_config.data_dir.parent / "outside").exists()


def test_upload_conflict_policies_ask_overwrite_keep_new_version(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    content_v1 = "# 积分规则 V1.0\n\n## 过期机制\n\n积分有效期为自然年清零，每年底清空。\n".encode("utf-8")
    content_v2 = "# 积分规则 V2.0\n\n## 过期机制\n\n积分有效期改为滚动12个月自动清零。\n".encode("utf-8")

    # Initial upload
    r1 = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={"file": ("积分规则.md", content_v1, "text/markdown")},
    )
    assert r1.status_code == 201
    doc1 = r1.json()
    assert doc1["version"] == "V1.0"

    # Duplicate with default conflict_policy=ask -> 409 DOC_CONFLICT with existing_doc_id
    r_conflict = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={"file": ("积分规则.md", content_v2, "text/markdown")},
    )
    assert r_conflict.status_code == 409
    err = r_conflict.json()["error"]
    assert err["code"] == "DOC_CONFLICT"
    assert err["details"]["existing_doc_id"] == doc1["id"]

    # Overwrite -> updates same doc_id and replaces old vectors/chunks
    r_overwrite = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={"file": ("积分规则.md", content_v2, "text/markdown")},
        data={"conflict_policy": "overwrite"},
    )
    assert r_overwrite.status_code == 201
    overwritten = r_overwrite.json()
    assert overwritten["id"] == doc1["id"]
    assert overwritten["version"] == "V2.0"

    preview = client.get(f"/api/v1/documents/{doc1['id']}", headers=auth_headers).json()
    assert "滚动12个月" in preview["content_md"]
    assert "自然年清零" not in preview["content_md"]

    # keep_new_version -> keeps existing and creates a distinct new document
    content_v3 = "# 积分规则 V3.0\n\n## 过期机制\n\nVIP 会员积分永久有效，普通会员滚动12个月清零。\n".encode("utf-8")
    r_keep = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={"file": ("积分规则.md", content_v3, "text/markdown")},
        data={"conflict_policy": "keep_new_version"},
    )
    assert r_keep.status_code == 201
    doc_new = r_keep.json()
    assert doc_new["id"] != doc1["id"]
    assert doc_new["filename"] != "积分规则.md"
    assert doc_new["version"] == "V3.0"

    docs_list = client.get("/api/v1/kbs/default/documents", headers=auth_headers).json()["items"]
    assert len(docs_list) == 2


def test_docx_preview_patch_reparse_search_and_delete_cleanup(
    client: TestClient,
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
) -> None:
    docx_bytes = _build_docx_bytes(
        title="积分体系 V2",
        sections=[
            ("1. 过期策略", "普通会员积分采用滚动12个月过期清零，过期前7天发送短信提醒。"),
            ("2. 退款扣回", "发生订单退款时按原比例扣减对应已发放积分。"),
        ],
        table=[
            ["会员等级", "倍率", "清零方式"],
            ["普通会员", "1x", "滚动12个月"],
            ["黑卡会员", "3x", "永久有效"],
        ],
    )

    up = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={"file": ("积分体系PRD-V2.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert up.status_code == 201
    doc = up.json()
    doc_id = doc["id"]
    assert doc["status"] == "ready"
    assert doc["version"] == "V2"
    assert doc["chunk_count"] >= 2
    assert doc["is_mock"] is True

    # Preview returns markdown with table and chunks
    preview_resp = client.get(f"/api/v1/documents/{doc_id}", headers=auth_headers)
    assert preview_resp.status_code == 200
    preview = preview_resp.json()
    assert "| 会员等级 | 倍率 | 清零方式 |" in preview["content_md"]
    assert len(preview["chunks"]) == doc["chunk_count"]
    chunk_ids = {c["id"] for c in preview["chunks"]}

    # Hybrid search with meeting_topic & terms expansion
    search_resp = client.post(
        "/api/v1/kb/search",
        headers=auth_headers,
        json={
            "query": "积分过期怎么清零",
            "top_k": 5,
            "meeting_topic": "会员积分 V3 评审",
            "terms": ["滚动12个月"],
        },
    )
    assert search_resp.status_code == 200
    search_data = search_resp.json()
    assert search_data["is_mock"] is True
    assert search_data["embedding_provider"] == "mock"
    assert search_data["effective_query"] == "积分过期怎么清零 会员积分 V3 评审 滚动12个月"
    assert len(search_data["hits"]) >= 1
    top_hit = search_data["hits"][0]
    assert top_hit["doc_id"] == doc_id
    assert top_hit["chunk_id"] in chunk_ids
    assert top_hit["doc_name"] == "积分体系PRD-V2.docx"
    assert top_hit["version"] == "V2"
    assert "›" in top_hit["heading_path"]
    assert top_hit["vector_score"] > 0
    assert top_hit["bm25_score"] > 0

    # PATCH document: disable + update version -> excluded from search
    patch_resp = client.patch(
        f"/api/v1/documents/{doc_id}",
        headers=auth_headers,
        json={"enabled": False, "version": "V2.1"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["enabled"] is False
    assert patch_resp.json()["version"] == "V2.1"

    search_disabled = client.post(
        "/api/v1/kb/search",
        headers=auth_headers,
        json={"query": "积分过期 滚动12个月"},
    )
    assert search_disabled.status_code == 200
    assert search_disabled.json()["hits"] == []

    # Re-enable and reparse
    assert client.patch(
        f"/api/v1/documents/{doc_id}",
        headers=auth_headers,
        json={"enabled": True},
    ).status_code == 200

    reparse_resp = client.post(f"/api/v1/documents/{doc_id}/reparse", headers=auth_headers)
    assert reparse_resp.status_code == 200
    reparsed = reparse_resp.json()
    assert reparsed["status"] == "ready"
    assert reparsed["version"] == "V2.1"
    assert reparsed["is_mock"] is True

    # Delete cleans up DB, LanceDB vectors, and raw disk file
    raw_file = runtime_config.kb_files_dir / "default" / f"{doc_id}.docx"
    assert raw_file.is_file()

    del_resp = client.delete(f"/api/v1/documents/{doc_id}", headers=auth_headers)
    assert del_resp.status_code == 200
    assert del_resp.json() == {"deleted": True, "doc_id": doc_id}
    assert not raw_file.exists()

    assert client.get(f"/api/v1/documents/{doc_id}", headers=auth_headers).status_code == 404
    after_del_search = client.post(
        "/api/v1/kb/search",
        headers=auth_headers,
        json={"query": "积分过期 滚动12个月"},
    )
    assert after_del_search.status_code == 200
    assert after_del_search.json()["hits"] == []


def test_embedding_model_and_dimension_change_requires_reindex_then_recovers(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    current_dim = {"value": 128}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/embeddings"):
            payload = json.loads(request.content.decode("utf-8"))
            inputs = payload["input"]
            dim = current_dim["value"]
            data = []
            for idx, text in enumerate(inputs):
                vec = [0.0] * dim
                vec[idx % dim] = 1.0
                if "滚动12个月" in text or "积分" in text:
                    vec[0] = 1.0
                data.append({"index": idx, "embedding": vec})
            return httpx.Response(200, json={"data": data})
        return httpx.Response(200, json={"data": []})

    app = app_factory(http_transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        # 1. Upload document using default Mock Embedding (64-dim)
        up = client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=auth_headers,
            files={
                "file": (
                    "积分体系-V2.md",
                    "# 积分体系 V2\n\n## 过期策略\n\n普通会员积分滚动12个月清零。\n".encode("utf-8"),
                    "text/markdown",
                )
            },
        )
        assert up.status_code == 201
        assert up.json()["is_mock"] is True

        # 2. Switch settings to OpenAI embedding (128-dim)
        settings = default_settings_dict()
        settings["embedding"] = {
            "provider": "openai",
            "base_url": "https://embed.example.test/v1",
            "model": "text-embedding-3-small",
        }
        assert client.put("/api/v1/settings", headers=auth_headers, json=settings).status_code == 200
        assert (
            client.put(
                "/api/v1/runtime/secrets",
                headers=auth_headers,
                json={"embedding_api_key": "sk-embed-real-123"},
            ).status_code
            == 200
        )

        # 3. GET /api/v1/kbs must flag needs_reindex=True
        kbs_data = client.get("/api/v1/kbs", headers=auth_headers).json()
        assert kbs_data["active_embedding"] == {
            "provider": "openai",
            "model": "text-embedding-3-small",
            "is_mock": False,
        }
        default_kb = kbs_data["items"][0]
        assert default_kb["embedding_dim"] == 64
        assert default_kb["needs_reindex"] is True

        # 4. Search before reindex must return 409 KB_REINDEX_REQUIRED
        blocked_search = client.post(
            "/api/v1/kb/search",
            headers=auth_headers,
            json={"query": "积分滚动12个月清零"},
        )
        assert blocked_search.status_code == 409
        assert blocked_search.json()["error"]["code"] == "KB_REINDEX_REQUIRED"

        # 5. Reindex updates LanceDB + metadata to 128-dim
        reindex_resp = client.post("/api/v1/kbs/default/reindex", headers=auth_headers)
        assert reindex_resp.status_code == 200
        reindex_data = reindex_resp.json()
        assert reindex_data == {
            "kb_id": "default",
            "reindexed_docs": 1,
            "reindexed_chunks": 1,
            "embedding_dim": 128,
            "is_mock": False,
        }

        # 6. GET /api/v1/kbs now shows needs_reindex=False and dim=128
        kbs_after = client.get("/api/v1/kbs", headers=auth_headers).json()
        assert kbs_after["items"][0]["needs_reindex"] is False
        assert kbs_after["items"][0]["embedding_dim"] == 128
        assert kbs_after["items"][0]["embedding_provider"] == "openai"

        # 7. Search now succeeds with is_mock=False
        ok_search = client.post(
            "/api/v1/kb/search",
            headers=auth_headers,
            json={"query": "积分滚动12个月清零"},
        )
        assert ok_search.status_code == 200
        assert ok_search.json()["is_mock"] is False
        assert len(ok_search.json()["hits"]) == 1

        # 8. Same model name but remote vector dimension drifts 128 -> 256 -> caught as 409 KB_REINDEX_REQUIRED
        current_dim["value"] = 256
        drift_search = client.post(
            "/api/v1/kb/search",
            headers=auth_headers,
            json={"query": "积分滚动12个月清零"},
        )
        assert drift_search.status_code == 409
        assert drift_search.json()["error"]["code"] == "KB_REINDEX_REQUIRED"

        # Reindex recovers to 256-dim
        reindex_256 = client.post("/api/v1/kbs/default/reindex", headers=auth_headers)
        assert reindex_256.status_code == 200
        assert reindex_256.json()["embedding_dim"] == 256

        recovered = client.post(
            "/api/v1/kb/search",
            headers=auth_headers,
            json={"query": "积分滚动12个月清零"},
        )
        assert recovered.status_code == 200
        assert len(recovered.json()["hits"]) == 1


def test_multi_kb_search_respects_enabled_flag_explicit_kb_ids_and_delete(
    client: TestClient,
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
) -> None:
    # Create a second KB
    kb2_resp = client.post(
        "/api/v1/kbs",
        headers=auth_headers,
        json={"name": "支付网关", "description": "结算与对账规范"},
    )
    assert kb2_resp.status_code == 201
    kb2_id = kb2_resp.json()["id"]

    # Upload distinct docs into default KB and kb2
    assert (
        client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=auth_headers,
            files={
                "file": (
                    "积分-V1.md",
                    "# 积分体系\n\n积分规则支持订单抵扣与过期清零。\n".encode("utf-8"),
                    "text/markdown",
                )
            },
        ).status_code
        == 201
    )
    up2 = client.post(
        f"/api/v1/kbs/{kb2_id}/documents/upload",
        headers=auth_headers,
        files={
            "file": (
                "对账-V1.md",
                "# 支付对账\n\n每日凌晨两点执行银联清算对账任务。\n".encode("utf-8"),
                "text/markdown",
            )
        },
    )
    assert up2.status_code == 201
    doc2_id = up2.json()["id"]
    assert (runtime_config.kb_files_dir / kb2_id / f"{doc2_id}.md").is_file()

    # Disable kb2 -> default search (kb_ids omitted) must NOT return kb2 hits
    assert (
        client.patch(
            f"/api/v1/kbs/{kb2_id}",
            headers=auth_headers,
            json={"enabled": False},
        ).status_code
        == 200
    )
    res_default_only = client.post(
        "/api/v1/kb/search",
        headers=auth_headers,
        json={"query": "银联清算对账任务"},
    ).json()
    assert all(h["kb_id"] != kb2_id for h in res_default_only["hits"])

    # Explicit kb_ids=[kb2_id] searches kb2 directly
    res_explicit = client.post(
        "/api/v1/kb/search",
        headers=auth_headers,
        json={"query": "银联清算对账任务", "kb_ids": [kb2_id]},
    ).json()
    assert len(res_explicit["hits"]) == 1
    assert res_explicit["hits"][0]["kb_id"] == kb2_id

    # Deleting kb2 removes disk directory and KB metadata
    del_resp = client.delete(f"/api/v1/kbs/{kb2_id}", headers=auth_headers)
    assert del_resp.status_code == 200
    assert not (runtime_config.kb_files_dir / kb2_id).exists()


def test_overwrite_preserves_original_file_on_persistence_failure(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_factory()
    original_bytes = "# 原始规范 V1.0\n\n原始磁盘内容必须保持完好。\n".encode("utf-8")
    new_bytes = "# 新版规范 V2.0\n\n写入异常时不得覆盖旧磁盘文件。\n".encode("utf-8")

    with TestClient(app, raise_server_exceptions=False) as client:
        up1 = client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=auth_headers,
            files={"file": ("atomic-test.md", original_bytes, "text/markdown")},
        )
        assert up1.status_code == 201
        doc_id = up1.json()["id"]
        disk_file = runtime_config.kb_files_dir / "default" / f"{doc_id}.md"
        assert disk_file.read_bytes() == original_bytes
        old_chunk_ids = sorted(
            c["id"] for c in client.get(f"/api/v1/documents/{doc_id}", headers=auth_headers).json()["chunks"]
        )

        def _vector_ids() -> list[str]:
            import lancedb

            db = lancedb.connect(str(runtime_config.lancedb_dir))
            return sorted(
                str(row["chunk_id"])
                for row in db.open_table("kb_vectors_default").to_arrow().to_pylist()
                if str(row["doc_id"]) == doc_id
            )

        assert _vector_ids() == old_chunk_ids

        # Simulate failure during SQLite commit after temp staging & vector update
        def _boom(*args: object, **kwargs: object) -> object:
            raise RuntimeError("simulated sqlite commit failure")

        monkeypatch.setattr(app.state.kb_repo, "save_document_with_chunks", _boom)

        up2 = client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=auth_headers,
            files={"file": ("atomic-test.md", new_bytes, "text/markdown")},
            data={"conflict_policy": "overwrite"},
        )
        assert up2.status_code == 500

        # Original disk file must remain completely untouched, with zero leftover .tmp files
        assert disk_file.read_bytes() == original_bytes
        leftover_tmps = list((runtime_config.kb_files_dir / "default").glob("*.tmp"))
        assert leftover_tmps == []

        # Original preview record in SQLite is still intact
        preview = client.get(f"/api/v1/documents/{doc_id}", headers=auth_headers)
        assert preview.status_code == 200
        assert "原始磁盘内容必须保持完好" in preview.json()["content_md"]

        # M21-BE-004: LanceDB must NOT be left on the new generation. The SQLite chunk_id
        # set and the LanceDB chunk_id set must still intersect (same generation).
        assert _vector_ids() == old_chunk_ids


def test_concurrent_same_filename_uploads_serialized_by_per_kb_lock(
    app_factory: Callable[..., FastAPI],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_factory()
    service = app.state.kb_service

    # Add an async delay inside embed_texts so unserialized callers would race past conflict checks
    real_resolve = service._resolve_embedding_provider

    def _delayed_resolve() -> object:
        provider = real_resolve()
        orig_embed = provider.embed_texts

        async def _slow_embed(texts: list[str], *, timeout_ms: int = 30000) -> object:
            await asyncio.sleep(0.05)
            return await orig_embed(texts, timeout_ms=timeout_ms)

        monkeypatch.setattr(provider, "embed_texts", _slow_embed)
        return provider

    monkeypatch.setattr(service, "_resolve_embedding_provider", _delayed_resolve)

    payload = "# 并发冲突测试 V1.0\n\n验证同一知识库同名文件并发上传串行保护。\n".encode("utf-8")

    async def _run_concurrent() -> list[object]:
        return await asyncio.gather(
            service.upload_document(
                kb_id="default",
                raw_filename="concurrent-doc.md",
                file_bytes=payload,
                conflict_policy="ask",
            ),
            service.upload_document(
                kb_id="default",
                raw_filename="concurrent-doc.md",
                file_bytes=payload,
                conflict_policy="ask",
            ),
            return_exceptions=True,
        )

    results = asyncio.run(_run_concurrent())
    successes = [r for r in results if isinstance(r, UploadDocumentResult)]
    conflicts = [
        r for r in results if isinstance(r, AppError) and r.code == ErrorCode.DOC_CONFLICT
    ]

    assert len(successes) == 1
    assert len(conflicts) == 1
    assert conflicts[0].status_code == 409
    assert conflicts[0].details["existing_doc_id"] == successes[0].document.id
    assert len(service.list_documents("default")) == 1
