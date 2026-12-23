"""M21-BE-004 原文件 / SQLite / LanceDB 一致性故障矩阵（red-first 回归）。

使用真实临时 SQLite、LanceDB 和文件；向量提供商为本地 Mock（仅回归，不代表真实模型）。
每个故障点都对比注入前后的集合指纹：文件摘要、版本、chunk_id 集合、维度、内容、
以及真实 LanceDB 查询结果。

基线（develop@f337d8e）在 ``service.py:557`` 的 SQLite 保存异常点复现：
原文件与 SQLite 仍是旧版，LanceDB 已是新版，分块 ID 交集从 1 变 0。
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import lancedb
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import RuntimeConfig


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hash_json(value: Any) -> str:
    return _sha(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8"))


def _vector_table_name(kb_id: str) -> str:
    return f"kb_vectors_{kb_id.replace('-', '_')}"


def _vector_rows(runtime_config: RuntimeConfig, kb_id: str = "default") -> list[dict[str, Any]]:
    db = lancedb.connect(str(runtime_config.lancedb_dir))
    listing = db.list_tables()
    names = set(listing.tables if hasattr(listing, "tables") else listing)
    table_name = _vector_table_name(kb_id)
    if table_name not in names:
        return []
    return db.open_table(table_name).to_arrow().to_pylist()


def _generation_fingerprint(
    app: FastAPI, runtime_config: RuntimeConfig, kb_id: str = "default"
) -> dict[str, Any]:
    """Capture the full observable generation of every doc in a KB."""
    repo = app.state.kb_repo
    rows = _vector_rows(runtime_config, kb_id)
    docs = {}
    for doc in repo.list_documents(kb_id):
        chunks = repo.list_chunks_by_doc(doc.id)
        vector_rows = [r for r in rows if str(r.get("doc_id")) == doc.id]
        path = Path(doc.file_path)
        docs[doc.id] = {
            "file_sha256": _sha(path.read_bytes()) if path.is_file() else None,
            "version": doc.version,
            "content_sha256": _sha(doc.content_md.encode("utf-8")),
            "chunk_count": doc.chunk_count,
            "sqlite_chunk_ids": sorted(c.id for c in chunks),
            "sqlite_chunk_payload_sha256": _hash_json(
                [[c.chunk_index, c.heading_path, c.content, c.char_count] for c in chunks]
            ),
            "vector_chunk_ids": sorted(str(r["chunk_id"]) for r in vector_rows),
            "vector_dims": sorted({len(r["vector"]) for r in vector_rows}),
            "vector_payload_sha256": _hash_json(
                sorted(
                    [
                        str(r["chunk_id"]),
                        str(r["heading_path"]),
                        str(r["content"]),
                        len(r["vector"]),
                    ]
                    for r in vector_rows
                )
            ),
        }
    kb = repo.get_kb(kb_id)
    assert kb is not None
    return {
        "docs": docs,
        "kb": {
            "doc_count": kb.doc_count,
            "chunk_count": kb.chunk_count,
            "embedding_provider": kb.embedding_provider,
            "embedding_model": kb.embedding_model,
            "embedding_dim": kb.embedding_dim,
        },
        "vector_table_rows": sorted(
            [str(r["chunk_id"]) for r in rows]
        ),
    }


def _vector_search_chunk_ids(app: FastAPI, kb_id: str, doc_id: str) -> list[str]:
    """Run a real LanceDB vector query for a doc and return matched chunk ids."""
    from app.providers.mock import MOCK_EMBEDDING_DIM

    hits = app.state.vector_store.search(
        kb_id,
        [0.0] * (MOCK_EMBEDDING_DIM - 1) + [1.0],
        limit=1000,
        allowed_doc_ids={doc_id},
    )
    return sorted(h.chunk_id for h in hits)


def _assert_same_generation(app: FastAPI, runtime_config: RuntimeConfig, before: dict[str, Any]) -> None:
    after = _generation_fingerprint(app, runtime_config)
    assert after == before, "failed operation must leave every store on the same (previous) generation"
    for doc_id, state in before["docs"].items():
        assert _vector_search_chunk_ids(app, "default", doc_id) == state["sqlite_chunk_ids"]


def _upload(client: TestClient, headers: dict[str, str], filename: str, text: str) -> dict[str, Any]:
    resp = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=headers,
        files={"file": (filename, text.encode("utf-8"), "text/markdown")},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _setup_two_docs(
    app_factory: Callable[..., FastAPI], auth_headers: dict[str, str]
) -> tuple[FastAPI, TestClient]:
    app = app_factory()
    client = TestClient(app, raise_server_exceptions=False)
    client.__enter__()
    _upload(client, auth_headers, "alpha.md", "# 甲文档\n\n甲文档第一版正文。\n")
    _upload(client, auth_headers, "beta.md", "# 乙文档\n\n乙文档正文保持不动。\n")
    return app, client


def _install_stage_write_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    original = Path.write_bytes

    def _write(self: Path, data: bytes) -> int:
        if self.name.endswith(".tmp"):
            raise OSError("injected staging write failure")
        return original(self, data)

    monkeypatch.setattr(Path, "write_bytes", _write)


def _install_vector_add_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the first LanceTable.add after its preceding delete() has run."""
    import lancedb.table as lance_table

    original_add = lance_table.LanceTable.add
    calls = {"count": 0}

    def _add(self: Any, *args: Any, **kwargs: Any) -> Any:
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("injected vector add failure after delete")
        return original_add(self, *args, **kwargs)

    monkeypatch.setattr(lance_table.LanceTable, "add", _add)


def _install_sqlite_save_failure(monkeypatch: pytest.MonkeyPatch, app: FastAPI) -> None:
    repo = app.state.kb_repo
    original = repo.save_document_with_chunks
    calls = {"count": 0}

    def _save(*args: Any, **kwargs: Any) -> Any:
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("injected sqlite save failure")
        return original(*args, **kwargs)

    monkeypatch.setattr(repo, "save_document_with_chunks", _save)


def _install_embedding_meta_failure(monkeypatch: pytest.MonkeyPatch, app: FastAPI) -> None:
    repo = app.state.kb_repo
    original = repo.update_kb_embedding_meta
    calls = {"count": 0}

    def _update(*args: Any, **kwargs: Any) -> Any:
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("injected embedding metadata write failure")
        return original(*args, **kwargs)

    monkeypatch.setattr(repo, "update_kb_embedding_meta", _update)


def _install_file_replace_failure(monkeypatch: pytest.MonkeyPatch, disk_path: Path) -> None:
    original = os.replace

    def _replace(src: Any, dst: Any) -> None:
        if Path(dst) == disk_path:
            raise OSError("injected file replace failure")
        original(src, dst)

    monkeypatch.setattr(os, "replace", _replace)


@pytest.mark.parametrize(
    "fault",
    ["stage_write", "vector_add_after_delete", "sqlite_save", "file_replace"],
)
def test_upload_overwrite_fault_matrix_restores_previous_generation(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    app, client = _setup_two_docs(app_factory, auth_headers)
    try:
        docs = app.state.kb_repo.list_documents("default")
        target = next(d for d in docs if d.filename == "alpha.md")
        before = _generation_fingerprint(app, runtime_config)
        disk_path = Path(target.file_path)

        if fault == "stage_write":
            _install_stage_write_failure(monkeypatch)
        elif fault == "vector_add_after_delete":
            _install_vector_add_failure(monkeypatch)
        elif fault == "sqlite_save":
            _install_sqlite_save_failure(monkeypatch, app)
        elif fault == "file_replace":
            _install_file_replace_failure(monkeypatch, disk_path)

        resp = client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=auth_headers,
            files={
                "file": (
                    "alpha.md",
                    "# 甲文档\n\n甲文档第二版完全是新内容。\n".encode("utf-8"),
                    "text/markdown",
                )
            },
            data={"conflict_policy": "overwrite"},
        )
        assert resp.status_code == 500, (fault, resp.status_code, resp.text)

        _assert_same_generation(app, runtime_config, before)
        assert list((runtime_config.kb_files_dir / "default").glob("*.tmp")) == []
    finally:
        client.__exit__(None, None, None)


def test_embedding_meta_write_failure_restores_previous_generation(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """单文档 KB（other_chunk_count == 0）的 update_kb_embedding_meta 故障点。"""
    app = app_factory()
    with TestClient(app, raise_server_exceptions=False) as client:
        up = _upload(client, auth_headers, "solo.md", "# 单独文档\n\n单独文档第一版。\n")
        doc_id = up["id"]
        before = _generation_fingerprint(app, runtime_config)
        _install_embedding_meta_failure(monkeypatch, app)

        resp = client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=auth_headers,
            files={
                "file": (
                    "solo.md",
                    "# 单独文档\n\n单独文档第二版新内容。\n".encode("utf-8"),
                    "text/markdown",
                )
            },
            data={"conflict_policy": "overwrite"},
        )
        assert resp.status_code == 500
        _assert_same_generation(app, runtime_config, before)
        assert doc_id in before["docs"]


def test_first_upload_sqlite_failure_leaves_kb_unchanged(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_factory()
    with TestClient(app, raise_server_exceptions=False) as client:
        _upload(client, auth_headers, "base.md", "# 基线文档\n\n基线正文。\n")
        before = _generation_fingerprint(app, runtime_config)
        _install_sqlite_save_failure(monkeypatch, app)

        resp = client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=auth_headers,
            files={"file": ("new.md", b"# New doc\n\nNew body.\n", "text/markdown")},
        )
        assert resp.status_code == 500
        _assert_same_generation(app, runtime_config, before)


def test_reparse_sqlite_failure_restores_previous_generation(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_factory()
    with TestClient(app, raise_server_exceptions=False) as client:
        up = _upload(client, auth_headers, "reparse.md", "# 重解析\n\n重解析第一版。\n")
        doc_id = up["id"]
        before = _generation_fingerprint(app, runtime_config)
        _install_sqlite_save_failure(monkeypatch, app)

        resp = client.post(f"/api/v1/documents/{doc_id}/reparse", headers=auth_headers)
        assert resp.status_code == 500
        _assert_same_generation(app, runtime_config, before)


def test_delete_document_sqlite_failure_restores_previous_generation(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_factory()
    with TestClient(app, raise_server_exceptions=False) as client:
        up = _upload(client, auth_headers, "delete-me.md", "# 待删文档\n\n待删正文。\n")
        doc_id = up["id"]
        before = _generation_fingerprint(app, runtime_config)

        repo = app.state.kb_repo
        original = repo.delete_document
        calls = {"count": 0}

        def _delete(doc_id_arg: str) -> Any:
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("injected sqlite delete failure")
            return original(doc_id_arg)

        monkeypatch.setattr(repo, "delete_document", _delete)

        resp = client.delete(f"/api/v1/documents/{doc_id}", headers=auth_headers)
        assert resp.status_code == 500
        _assert_same_generation(app, runtime_config, before)


def test_consistency_audit_detects_orphan_vectors_without_deleting_files(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
) -> None:
    """已有不一致可被集合对账检测到；不得自动删除原文。"""
    app = app_factory()
    with TestClient(app) as client:
        up = _upload(client, auth_headers, "audit.md", "# 对账文档\n\n对账正文。\n")
        doc_id = up["id"]

        report = app.state.kb_service.audit_consistency()
        assert report.ok is True
        assert report.checked_docs == 1
        assert report.issues == ()

        # 人为制造“SQLite 有 chunk、LanceDB 无向量”的不一致（模拟中途失败残留）。
        rows = _vector_rows(runtime_config, "default")
        db = lancedb.connect(str(runtime_config.lancedb_dir))
        db.open_table(_vector_table_name("default")).delete(f"doc_id = '{doc_id}'")

        broken = app.state.kb_service.audit_consistency()
        assert broken.ok is False
        assert any(i.kind == "missing_vectors" and i.doc_id == doc_id for i in broken.issues)
        assert Path(app.state.kb_repo.get_document(doc_id).file_path).is_file()
        assert len(rows) >= 1


def test_startup_recovery_cleans_orphan_staging_files_idempotently(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        up = _upload(client, auth_headers, "stage.md", "# 暂存\n\n暂存清理测试。\n")
        doc_id = up["id"]
        kb_dir = runtime_config.kb_files_dir / "default"
        committed_bytes = (kb_dir / f"{doc_id}.md").read_bytes()

        # Verified-redundant staging file (identical bytes to committed file) is removed cleanly.
        redundant = kb_dir / f".{doc_id}.md.aaaa1111.tmp"
        redundant.write_bytes(committed_bytes)
        clean = app.state.kb_service.recover_after_restart()
        assert clean.ok is True
        assert not redundant.exists()

        # Uncertain staging file (bytes differ from committed file) MUST be preserved (R5).
        uncertain = kb_dir / f".{doc_id}.md.deadbeef.tmp"
        uncertain.write_bytes(b"leftover")
        first = app.state.kb_service.recover_after_restart()
        assert first.ok is False
        assert uncertain.exists()
        assert any(i.kind == "staging_file_present" and i.doc_id == doc_id for i in first.issues)
        second = app.state.kb_service.recover_after_restart()
        assert second.ok is False
        assert uncertain.exists()
