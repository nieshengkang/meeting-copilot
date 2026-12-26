"""Knowledge Base orchestration service (Contract 02 Sections 2, 3, 4)."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import shutil
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from app.core.errors import AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.providers.base import EmbeddingProvider
from app.providers.mock import MOCK_EMBEDDING_DIM
from app.providers.openai_compat import OpenAICompatEmbeddingProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import DEFAULT_KB_ID
from app.storage.kb_repo import KBChunkRecord, KBDocumentRecord, KBRecord, KBRepository
from app.storage.settings_repo import SettingsRepository
from app.storage.vector_store import LanceVectorStore, VectorHit, VectorRecord

from .chunker import chunk_markdown
from .parser import MAX_UPLOAD_BYTES, parse_document_bytes, sanitize_filename
from .search import (
    BoundedBM25Cache,
    HybridSearchHit,
    bm25_rank,
    build_bm25_entry,
    build_effective_query,
    rrf_fuse,
    score_bm25_entry,
)
from .versioning import apply_version_weights

logger = logging.getLogger(__name__)

ConflictPolicy = Literal["ask", "overwrite", "keep_new_version"]
VALID_CONFLICT_POLICIES = frozenset({"ask", "overwrite", "keep_new_version"})


@dataclass(frozen=True)
class ActiveEmbeddingInfo:
    provider: str
    model: str
    is_mock: bool


@dataclass(frozen=True)
class KBSummaryView:
    kb: KBRecord
    needs_reindex: bool


@dataclass(frozen=True)
class ReindexResult:
    kb_id: str
    reindexed_docs: int
    reindexed_chunks: int
    embedding_dim: int
    is_mock: bool


@dataclass(frozen=True)
class UploadDocumentResult:
    document: KBDocumentRecord
    is_mock: bool


@dataclass(frozen=True)
class KBConsistencyIssue:
    """One observable mismatch between SQLite, LanceDB and the original file."""

    kb_id: str
    doc_id: str
    kind: str
    detail: str


@dataclass(frozen=True)
class KBConsistencyReport:
    """Result of the read-only set reconciliation (集合对账)."""

    ok: bool
    checked_docs: int
    issues: tuple[KBConsistencyIssue, ...] = ()


@dataclass(frozen=True)
class _DocumentGenerationSnapshot:
    """In-memory, same-process snapshot used for compensating restore only.

    Deliberately NOT a persisted recovery record: durable journals / new files are a D3
    adjudication item and are not implemented here.
    """

    document: KBDocumentRecord | None
    chunks: tuple[KBChunkRecord, ...]
    vectors: tuple[VectorRecord, ...]


@dataclass(frozen=True)
class DocumentPreviewResult:
    document: KBDocumentRecord
    content_md: str
    chunks: list[KBChunkRecord]


@dataclass(frozen=True)
class HybridSearchResult:
    query: str
    effective_query: str
    latency_ms: int
    is_mock: bool
    embedding_provider: str
    embedding_model: str
    hits: list[HybridSearchHit]


def _make_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _embed_input_for_chunk(heading_path: str, content: str) -> str:
    return f"{heading_path}\n{content}" if heading_path else content


def _build_unique_versioned_filename(
    base_filename: str,
    extracted_version: str,
    existing_filenames: set[str],
) -> str:
    """Create a non-colliding filename for keep_new_version uploads."""
    path = Path(base_filename)
    stem = path.stem
    ext = path.suffix

    if extracted_version and extracted_version.lower() not in stem.lower():
        candidate = f"{stem}-{extracted_version}{ext}"
        if candidate not in existing_filenames:
            return candidate

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    candidate = f"{stem}-{stamp}{ext}"
    if candidate not in existing_filenames:
        return candidate

    counter = 2
    while True:
        candidate = f"{stem}-{stamp}-{counter}{ext}"
        if candidate not in existing_filenames:
            return candidate
        counter += 1


class KBService:
    """Coordinates SQLite, LanceDB, file storage, parsing, chunking, and hybrid retrieval."""

    def __init__(
        self,
        *,
        kb_repo: KBRepository,
        settings_repo: SettingsRepository,
        secret_store: InMemorySecretStore,
        provider_registry: ProviderRegistry,
        vector_store: LanceVectorStore,
        kb_files_dir: Path,
        usage_recorder: Callable[..., Any] | None = None,
    ) -> None:
        self._kb_repo = kb_repo
        self._settings_repo = settings_repo
        self._secret_store = secret_store
        self._provider_registry = provider_registry
        self._vector_store = vector_store
        self._kb_files_dir = kb_files_dir
        self._usage_recorder = usage_recorder
        self._kb_locks: dict[str, asyncio.Lock] = {}
        self._kb_sync_locks: dict[str, threading.RLock] = {}
        self._kb_epochs: dict[str, int] = {}
        self._meta_lock = threading.Lock()
        self._bm25_cache = BoundedBM25Cache()

    def _record_embedding_usage(
        self,
        *,
        texts: Sequence[str],
        provider: str,
        model: str,
        is_mock: bool,
    ) -> None:
        if self._usage_recorder is None or not texts:
            return
        total_chars = sum(len(t.strip()) for t in texts if t)
        if total_chars <= 0:
            return
        est_tokens = max(1, (total_chars + 1) // 2)
        try:
            self._usage_recorder(
                meeting_id=None,
                kind="embedding",
                provider=provider,
                model=model,
                is_mock=is_mock,
                input_tokens=est_tokens,
                output_tokens=0,
            )
        except Exception as exc:
            logger.warning("Failed to record embedding usage: %s", exc)

    def _get_kb_lock(self, kb_id: str) -> asyncio.Lock:
        """Return a per-KB asyncio lock serializing mutating operations."""
        lock = self._kb_locks.get(kb_id)
        if lock is None:
            lock = asyncio.Lock()
            self._kb_locks[kb_id] = lock
        return lock

    def _get_kb_sync_lock(self, kb_id: str) -> threading.RLock:
        """Return a per-KB sync RLock guarding SQLite+LanceDB commit windows (R6)."""
        with self._meta_lock:
            lock = self._kb_sync_locks.get(kb_id)
            if lock is None:
                lock = threading.RLock()
                self._kb_sync_locks[kb_id] = lock
            return lock

    def _bump_kb_epoch(self, kb_id: str) -> int:
        self._bm25_cache.invalidate()
        with self._meta_lock:
            next_val = self._kb_epochs.get(kb_id, 0) + 1
            self._kb_epochs[kb_id] = next_val
            return next_val

    def bm25_cache_stats(self) -> dict[str, int]:
        """Expose bounded BM25 cache counters for diagnostics and regression tests (M21-BE-008)."""
        return self._bm25_cache.stats()

    @staticmethod
    def _file_sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for block in iter(lambda: fh.read(65536), b""):
                digest.update(block)
        return digest.hexdigest()

    @staticmethod
    def _staging_owner_disk_path(tmp_path: Path) -> Path | None:
        match = re.match(r"^\.(.+)\.[0-9a-f]{8}\.tmp$", tmp_path.name)
        if not match:
            return None
        return tmp_path.parent / match.group(1)

    # ------------------------------------------------------------------
    # Active Embedding & Reindex Consistency
    # ------------------------------------------------------------------

    def _active_embedding_info(self) -> ActiveEmbeddingInfo:
        settings = self._settings_repo.get_settings()
        embed_cfg = settings.get("embedding", {})
        provider = str(embed_cfg.get("provider", "mock")).strip().lower() or "mock"
        model = str(embed_cfg.get("model", "")).strip()
        if provider == "mock" and not model:
            model = "mock-embed"
        return ActiveEmbeddingInfo(
            provider=provider,
            model=model,
            is_mock=(provider == "mock"),
        )

    def _resolve_embedding_provider(self) -> EmbeddingProvider:
        settings = self._settings_repo.get_settings()
        return self._provider_registry.resolve_embedding(settings, self._secret_store)

    def _compute_needs_reindex(
        self,
        kb: KBRecord,
        active: ActiveEmbeddingInfo,
    ) -> bool:
        if kb.chunk_count <= 0:
            return False
        if kb.embedding_provider.strip().lower() != active.provider.lower():
            return True
        if kb.embedding_model.strip() != active.model:
            return True
        if kb.embedding_dim <= 0:
            return True
        if active.is_mock and kb.embedding_dim != MOCK_EMBEDDING_DIM:
            return True
        return False

    def _require_kb(self, kb_id: str) -> KBRecord:
        kb = self._kb_repo.get_kb(kb_id)
        if kb is None:
            raise AppError(
                code=ErrorCode.KB_NOT_FOUND,
                status_code=404,
                message=f"Knowledge base {kb_id!r} not found",
                details={"kb_id": kb_id},
            )
        return kb

    def _require_doc(self, doc_id: str) -> KBDocumentRecord:
        doc = self._kb_repo.get_document(doc_id)
        if doc is None:
            raise AppError(
                code=ErrorCode.DOC_NOT_FOUND,
                status_code=404,
                message=f"Document {doc_id!r} not found",
                details={"doc_id": doc_id},
            )
        return doc

    def _safe_disk_path(self, kb_id: str, doc_id: str, file_ext: str) -> Path:
        kb_dir = (self._kb_files_dir / kb_id).resolve()
        root = self._kb_files_dir.resolve()
        if root not in kb_dir.parents and kb_dir != root:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=400,
                message="Invalid knowledge base storage path",
            )
        kb_dir.mkdir(parents=True, exist_ok=True)
        return kb_dir / f"{doc_id}{file_ext.lower()}"

    # ------------------------------------------------------------------
    # M21-BE-004: same-process compensating generation snapshot & set reconciliation
    # ------------------------------------------------------------------

    def _capture_document_generation(self, kb_id: str, doc_id: str) -> _DocumentGenerationSnapshot:
        """Capture the current (SQLite + LanceDB) generation of one document in memory."""
        return _DocumentGenerationSnapshot(
            document=self._kb_repo.get_document(doc_id),
            chunks=tuple(self._kb_repo.list_chunks_by_doc(doc_id)),
            vectors=tuple(self._vector_store.list_document_vectors(kb_id, doc_id)),
        )

    def _restore_document_generation(
        self, kb_id: str, doc_id: str, snapshot: _DocumentGenerationSnapshot
    ) -> None:
        """Best-effort compensating restore after an in-process exception.

        This restores the in-memory snapshot from before the mutation. It cannot survive a
        process kill (no durable record exists; that is the D3 BLOCKED part).
        """
        try:
            if snapshot.vectors:
                dim = len(snapshot.vectors[0].vector)
                self._vector_store.upsert_document_vectors(
                    kb_id, doc_id, list(snapshot.vectors), dim
                )
            else:
                self._vector_store.delete_document_vectors(kb_id, doc_id)
        except Exception:
            logger.exception("Failed to restore vectors for doc %s after error", doc_id)
        try:
            document = snapshot.document
            if document is None:
                self._kb_repo.delete_document(doc_id)
            else:
                self._kb_repo.save_document_with_chunks(
                    doc_id=document.id,
                    kb_id=document.kb_id,
                    filename=document.filename,
                    version=document.version,
                    file_ext=document.file_ext,
                    file_size=document.file_size,
                    file_path=document.file_path,
                    content_md=document.content_md,
                    status=document.status,
                    error_message=document.error_message,
                    enabled=document.enabled,
                    chunks=[
                        (c.id, c.chunk_index, c.heading_path, c.content, c.char_count)
                        for c in snapshot.chunks
                    ],
                    overwrite=self._kb_repo.get_document(document.id) is not None,
                )
        except Exception:
            logger.exception("Failed to restore SQLite generation for doc %s after error", doc_id)

    def _restore_kb_embedding_meta(self, kb_id: str, before: tuple[str, str, int]) -> None:
        """Restore a KB's embedding metadata tuple if a failed operation changed it."""
        try:
            current = self._kb_repo.get_kb(kb_id)
            if current is None:
                return
            now = (current.embedding_provider, current.embedding_model, current.embedding_dim)
            if now != before:
                self._kb_repo.update_kb_embedding_meta(
                    kb_id,
                    embedding_provider=before[0],
                    embedding_model=before[1],
                    embedding_dim=before[2],
                )
        except Exception:
            logger.exception("Failed to restore embedding metadata for KB %s after error", kb_id)

    def audit_consistency(self) -> KBConsistencyReport:
        """Read-only set reconciliation across SQLite, LanceDB and original files (集合对账).

        Reports mismatches only. It never deletes or rewrites the original document file and
        never attempts an automatic repair: the operator is prompted to rebuild (reindex).
        """
        issues: list[KBConsistencyIssue] = []
        checked_docs = 0
        kbs = self._kb_repo.list_kbs()
        for kb in kbs:
            documents = self._kb_repo.list_documents(kb.id)
            vector_records = self._vector_store.list_all_vectors(kb.id)
            vector_by_chunk = {record.chunk_id: record for record in vector_records}
            all_sqlite_chunk_ids: set[str] = set()
            docs_chunks: dict[str, list[KBChunkRecord]] = {}
            for document in documents:
                chunks = self._kb_repo.list_chunks_by_doc(document.id)
                docs_chunks[document.id] = chunks
                all_sqlite_chunk_ids.update(c.id for c in chunks)
            orphan_ids = sorted(set(vector_by_chunk) - all_sqlite_chunk_ids)
            for chunk_id in orphan_ids:
                issues.append(
                    KBConsistencyIssue(
                        kb_id=kb.id,
                        doc_id=vector_by_chunk[chunk_id].doc_id,
                        kind="orphan_vectors",
                        detail=f"vector chunk_id {chunk_id} has no SQLite chunk row",
                    )
                )
            for document in documents:
                checked_docs += 1
                chunks = docs_chunks[document.id]
                sqlite_ids = {c.id for c in chunks}
                vector_ids = {record.chunk_id for record in vector_records if record.doc_id == document.id}
                missing = sorted(sqlite_ids - vector_ids)
                for chunk_id in missing:
                    issues.append(
                        KBConsistencyIssue(
                            kb_id=kb.id,
                            doc_id=document.id,
                            kind="missing_vectors",
                            detail=f"SQLite chunk {chunk_id} has no LanceDB vector",
                        )
                    )
                if document.chunk_count != len(chunks):
                    issues.append(
                        KBConsistencyIssue(
                            kb_id=kb.id,
                            doc_id=document.id,
                            kind="chunk_count_mismatch",
                            detail=f"chunk_count={document.chunk_count}, actual={len(chunks)}",
                        )
                    )
                for chunk in chunks:
                    record = vector_by_chunk.get(chunk.id)
                    if record is not None and (
                        record.content != chunk.content or record.heading_path != chunk.heading_path
                    ):
                        issues.append(
                            KBConsistencyIssue(
                                kb_id=kb.id,
                                doc_id=document.id,
                                kind="vector_content_mismatch",
                                detail=f"chunk {chunk.id} content/heading differs from SQLite",
                            )
                        )
                doc_vector_dims = {len(record.vector) for record in vector_records if record.doc_id == document.id}
                if doc_vector_dims and doc_vector_dims != {kb.embedding_dim}:
                    issues.append(
                        KBConsistencyIssue(
                            kb_id=kb.id,
                            doc_id=document.id,
                            kind="embedding_dim_mismatch",
                            detail=f"vector dims={sorted(doc_vector_dims)}, kb.embedding_dim={kb.embedding_dim}",
                        )
                    )
                path = Path(document.file_path)
                matching_staging = [
                    p
                    for p in (
                        list(path.parent.glob(f".{path.name}.*.tmp"))
                        if path.parent.is_dir()
                        else []
                    )
                    if p.is_file() and self._staging_owner_disk_path(p) == path
                ]
                for stg in matching_staging:
                    issues.append(
                        KBConsistencyIssue(
                            kb_id=kb.id,
                            doc_id=document.id,
                            kind="staging_file_present",
                            detail=f"preserved staging candidate file: {stg.name}",
                        )
                    )
                if not path.is_file():
                    issues.append(
                        KBConsistencyIssue(
                            kb_id=kb.id,
                            doc_id=document.id,
                            kind="file_missing",
                            detail=f"original file missing: {path}",
                        )
                    )
                elif document.file_size and path.stat().st_size != document.file_size:
                    issues.append(
                        KBConsistencyIssue(
                            kb_id=kb.id,
                            doc_id=document.id,
                            kind="file_size_mismatch",
                            detail=f"file_size={document.file_size}, actual={path.stat().st_size}",
                        )
                    )
                else:
                    # R5: equal-length overwrites cannot be distinguished by file_size alone.
                    content_mismatch = False
                    if matching_staging:
                        disk_sha = self._file_sha256(path)
                        if any(self._file_sha256(stg) != disk_sha for stg in matching_staging):
                            content_mismatch = True
                    elif document.file_ext.lower() in {".md", ".txt", ".csv"}:
                        try:
                            reparsed = parse_document_bytes(
                                document.filename, document.file_ext, path.read_bytes()
                            )
                            if reparsed.content_md != document.content_md:
                                content_mismatch = True
                        except Exception:
                            content_mismatch = True
                    if content_mismatch:
                        issues.append(
                            KBConsistencyIssue(
                                kb_id=kb.id,
                                doc_id=document.id,
                                kind="file_content_mismatch",
                                detail=f"disk file content differs from SQLite generation for {path.name}",
                            )
                        )
        # Also flag any remaining unattributed staging files (no matching document row).
        if self._kb_files_dir.exists():
            known_staging: set[Path] = set()
            for kb in kbs:
                for doc in self._kb_repo.list_documents(kb.id):
                    p = Path(doc.file_path)
                    if p.parent.is_dir():
                        for stg in p.parent.glob(f".{p.name}.*.tmp"):
                            if stg.is_file() and self._staging_owner_disk_path(stg) == p:
                                known_staging.add(stg.resolve())
            for stg in self._kb_files_dir.rglob("*.tmp"):
                if stg.is_file() and stg.name.startswith(".") and stg.resolve() not in known_staging:
                    issues.append(
                        KBConsistencyIssue(
                            kb_id=stg.parent.name,
                            doc_id="",
                            kind="staging_file_present",
                            detail=f"unattributed staging file preserved: {stg.name}",
                        )
                    )
        return KBConsistencyReport(ok=not issues, checked_docs=checked_docs, issues=tuple(issues))

    def cleanup_staging_files(self) -> int:
        """Remove ONLY staging files proven redundant (identical bytes to the committed disk file).

        R5: Before D3 durable crash recovery is adjudicated, any staging file whose bytes
        differ from the disk file (or whose target disk file is missing) is preserved so an
        equal-length interrupted overwrite is never masked or silently discarded.
        """
        if not self._kb_files_dir.exists():
            return 0
        removed = 0
        for path in self._kb_files_dir.rglob("*.tmp"):
            if not (path.is_file() and path.name.startswith(".")):
                continue
            owner_disk = self._staging_owner_disk_path(path)
            if owner_disk is None or not owner_disk.is_file():
                logger.warning("Preserving uncertain staging file %s (target missing/unknown)", path)
                continue
            try:
                if self._file_sha256(path) == self._file_sha256(owner_disk):
                    path.unlink()
                    removed += 1
                else:
                    logger.warning(
                        "Preserving staging file %s: bytes differ from committed disk file %s",
                        path,
                        owner_disk,
                    )
            except OSError:
                logger.warning("Failed to inspect/remove staging file %s", path)
        return removed

    def recover_after_restart(self) -> KBConsistencyReport:
        """Idempotent startup hook: clean only verified-redundant staging files, then audit.

        Uncertain staging candidates are preserved (R5). Durable crash recovery records
        (needed for full AC-3) remain a D3 adjudication item (BLOCKED).
        """
        removed = self.cleanup_staging_files()
        if removed:
            logger.warning("Removed %d verified-redundant knowledge-base staging file(s) at startup", removed)
        report = self.audit_consistency()
        if not report.ok:
            logger.warning(
                "Knowledge base consistency audit found %d issue(s); reindex/review is required "
                "(original and uncertain staging files are preserved)",
                len(report.issues),
            )
        return report

    # ------------------------------------------------------------------
    # Knowledge Base CRUD & Reindex (Contract 02 Section 4.1)
    # ------------------------------------------------------------------

    def list_kbs(self) -> tuple[list[KBSummaryView], ActiveEmbeddingInfo]:
        active = self._active_embedding_info()
        kbs = self._kb_repo.list_kbs()
        views = [
            KBSummaryView(kb=kb, needs_reindex=self._compute_needs_reindex(kb, active))
            for kb in kbs
        ]
        return views, active

    def create_kb(self, *, name: str, description: str = "") -> KBSummaryView:
        cleaned_name = name.strip()
        if not cleaned_name:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Knowledge base name must not be empty",
            )
        active = self._active_embedding_info()
        kb_id = _make_id("kb")
        initial_dim = MOCK_EMBEDDING_DIM if active.is_mock else 0
        created = self._kb_repo.create_kb(
            kb_id=kb_id,
            name=cleaned_name,
            description=description.strip(),
            embedding_provider=active.provider,
            embedding_model=active.model,
            embedding_dim=initial_dim,
        )
        return KBSummaryView(kb=created, needs_reindex=False)

    def update_kb(
        self,
        kb_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        enabled: bool | None = None,
    ) -> KBSummaryView:
        self._require_kb(kb_id)
        cleaned_name: str | None = None
        if name is not None:
            cleaned_name = name.strip()
            if not cleaned_name:
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message="Knowledge base name must not be empty",
                )
        cleaned_desc = description.strip() if description is not None else None
        updated = self._kb_repo.update_kb(
            kb_id,
            name=cleaned_name,
            description=cleaned_desc,
            enabled=enabled,
        )
        if updated is None:
            raise AppError(
                code=ErrorCode.KB_NOT_FOUND,
                status_code=404,
                message=f"Knowledge base {kb_id!r} not found",
                details={"kb_id": kb_id},
            )
        if enabled is not None:
            self._bump_kb_epoch(kb_id)
        active = self._active_embedding_info()
        return KBSummaryView(
            kb=updated,
            needs_reindex=self._compute_needs_reindex(updated, active),
        )

    async def delete_kb(self, kb_id: str) -> None:
        if kb_id == DEFAULT_KB_ID:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=400,
                message="Default knowledge base cannot be deleted",
                details={"kb_id": kb_id},
            )
        async with self._get_kb_lock(kb_id):
            with self._get_kb_sync_lock(kb_id):
                self._require_kb(kb_id)
                self._vector_store.drop_kb_table(kb_id)
                kb_dir = self._kb_files_dir / kb_id
                if kb_dir.exists():
                    shutil.rmtree(kb_dir, ignore_errors=True)
                self._kb_repo.delete_kb(kb_id)
                self._bump_kb_epoch(kb_id)

    async def reindex_kb(self, kb_id: str) -> ReindexResult:
        async with self._get_kb_lock(kb_id):
            kb = self._require_kb(kb_id)
            provider = self._resolve_embedding_provider()
            ready_chunks = self._kb_repo.list_ready_chunks_for_kb(kb_id)
            doc_ids = {c.doc_id for c in ready_chunks}

            if not ready_chunks:
                self._vector_store.drop_kb_table(kb_id)
                new_dim = MOCK_EMBEDDING_DIM if provider.is_mock else 0
                self._kb_repo.update_kb_embedding_meta(
                    kb_id,
                    embedding_provider=provider.provider_name,
                    embedding_model=provider.model_name,
                    embedding_dim=new_dim,
                )
                return ReindexResult(
                    kb_id=kb_id,
                    reindexed_docs=0,
                    reindexed_chunks=0,
                    embedding_dim=new_dim,
                    is_mock=provider.is_mock,
                )

            texts = [_embed_input_for_chunk(c.heading_path, c.content) for c in ready_chunks]
            embed_result = await provider.embed_texts(texts)
            self._record_embedding_usage(
                texts=texts,
                provider=embed_result.provider,
                model=embed_result.model,
                is_mock=embed_result.is_mock,
            )

            embedded_by_chunk_id = {
                chunk.id: (chunk, vector)
                for chunk, vector in zip(ready_chunks, embed_result.vectors, strict=True)
            }

            with self._get_kb_sync_lock(kb_id):
                # R6: re-check KB and surviving ready chunks after awaiting embed_texts so a
                # concurrent delete_document never has its vectors written back as orphans.
                current_kb = self._require_kb(kb_id)
                current_ready_chunks = self._kb_repo.list_ready_chunks_for_kb(kb_id)
                surviving_records: list[VectorRecord] = []
                surviving_doc_ids: set[str] = set()
                for cur_chunk in current_ready_chunks:
                    emb_pair = embedded_by_chunk_id.get(cur_chunk.id)
                    if emb_pair is None:
                        continue
                    orig_chunk, vector = emb_pair
                    if (
                        orig_chunk.doc_id != cur_chunk.doc_id
                        or orig_chunk.content != cur_chunk.content
                        or orig_chunk.heading_path != cur_chunk.heading_path
                    ):
                        continue
                    surviving_records.append(
                        VectorRecord(
                            chunk_id=cur_chunk.id,
                            kb_id=kb_id,
                            doc_id=cur_chunk.doc_id,
                            vector=vector,
                            heading_path=cur_chunk.heading_path,
                            content=cur_chunk.content,
                        )
                    )
                    surviving_doc_ids.add(cur_chunk.doc_id)

                if not surviving_records:
                    self._vector_store.drop_kb_table(kb_id)
                    new_dim = MOCK_EMBEDDING_DIM if provider.is_mock else 0
                    self._kb_repo.update_kb_embedding_meta(
                        kb_id,
                        embedding_provider=provider.provider_name,
                        embedding_model=provider.model_name,
                        embedding_dim=new_dim,
                    )
                    self._bump_kb_epoch(kb_id)
                    return ReindexResult(
                        kb_id=kb_id,
                        reindexed_docs=0,
                        reindexed_chunks=0,
                        embedding_dim=new_dim,
                        is_mock=provider.is_mock,
                    )

                vector_snapshot = self._vector_store.list_all_vectors(kb_id)
                kb_meta_before = (
                    current_kb.embedding_provider,
                    current_kb.embedding_model,
                    current_kb.embedding_dim,
                )
                try:
                    self._vector_store.replace_kb_vectors(
                        kb_id, surviving_records, embed_result.dim
                    )
                    self._kb_repo.update_kb_embedding_meta(
                        kb_id,
                        embedding_provider=embed_result.provider,
                        embedding_model=embed_result.model,
                        embedding_dim=embed_result.dim,
                    )
                    self._bump_kb_epoch(kb_id)
                except Exception:
                    try:
                        old_dim = (
                            len(vector_snapshot[0].vector)
                            if vector_snapshot
                            else current_kb.embedding_dim
                        )
                        self._vector_store.replace_kb_vectors(kb_id, vector_snapshot, old_dim)
                    except Exception:
                        logger.exception("Failed to restore vector table for KB %s after error", kb_id)
                    self._restore_kb_embedding_meta(kb_id, kb_meta_before)
                    raise

            return ReindexResult(
                kb_id=kb_id,
                reindexed_docs=len(surviving_doc_ids),
                reindexed_chunks=len(surviving_records),
                embedding_dim=embed_result.dim,
                is_mock=embed_result.is_mock,
            )

    # ------------------------------------------------------------------
    # Documents (Contract 02 Section 4.2)
    # ------------------------------------------------------------------

    def list_documents(self, kb_id: str) -> list[KBDocumentRecord]:
        self._require_kb(kb_id)
        return self._kb_repo.list_documents(kb_id)

    async def upload_document(
        self,
        *,
        kb_id: str,
        raw_filename: str | None,
        file_bytes: bytes,
        conflict_policy: str = "ask",
    ) -> UploadDocumentResult:
        policy = conflict_policy.strip().lower()
        if policy not in VALID_CONFLICT_POLICIES:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message=f"Invalid conflict_policy {conflict_policy!r}",
                details={"allowed": sorted(VALID_CONFLICT_POLICIES)},
            )

        safe_filename, file_ext = sanitize_filename(raw_filename)
        if len(file_bytes) > MAX_UPLOAD_BYTES:
            raise AppError(
                code=ErrorCode.FILE_TOO_LARGE,
                status_code=413,
                message="Uploaded file exceeds the 50 MB size limit",
                details={"max_bytes": MAX_UPLOAD_BYTES, "actual_bytes": len(file_bytes)},
            )

        async with self._get_kb_lock(kb_id):
            kb = self._require_kb(kb_id)

            existing = self._kb_repo.find_document_by_filename(kb_id, safe_filename)
            is_overwrite = False
            target_doc_id = _make_id("doc")
            target_filename = safe_filename
            target_enabled = True

            if existing is not None:
                if policy == "ask":
                    raise AppError(
                        code=ErrorCode.DOC_CONFLICT,
                        status_code=409,
                        message=f"Document {safe_filename!r} already exists in knowledge base {kb_id!r}",
                        details={
                            "existing_doc_id": existing.id,
                            "filename": safe_filename,
                            "kb_id": kb_id,
                        },
                    )
                if policy == "overwrite":
                    is_overwrite = True
                    target_doc_id = existing.id
                    target_enabled = existing.enabled

            # Parse & chunk off the asyncio event loop so real-time audio streaming stays responsive
            parsed = await asyncio.to_thread(
                parse_document_bytes, safe_filename, file_ext, file_bytes
            )
            if existing is not None and policy == "keep_new_version":
                existing_names = self._kb_repo.list_filenames_in_kb(kb_id)
                target_filename = _build_unique_versioned_filename(
                    safe_filename,
                    parsed.version,
                    existing_names,
                )

            text_chunks = await asyncio.to_thread(chunk_markdown, parsed.content_md)
            if not text_chunks:
                raise AppError(
                    code=ErrorCode.DOC_PARSE_FAILED,
                    status_code=422,
                    message="Document produced zero indexable text chunks",
                )

            provider = self._resolve_embedding_provider()
            other_chunk_count = self._kb_repo.count_other_chunks_in_kb(
                kb_id,
                exclude_doc_id=target_doc_id if is_overwrite else None,
            )
            if other_chunk_count > 0:
                if (
                    kb.embedding_provider.strip().lower() != provider.provider_name.strip().lower()
                    or kb.embedding_model.strip() != provider.model_name.strip()
                ):
                    raise AppError(
                        code=ErrorCode.KB_REINDEX_REQUIRED,
                        status_code=409,
                        message=(
                            f"Knowledge base {kb_id!r} uses {kb.embedding_provider}/{kb.embedding_model} "
                            f"which differs from active embedding settings; reindex required first"
                        ),
                        details={"kb_id": kb_id},
                    )

            embed_inputs = [_embed_input_for_chunk(c.heading_path, c.content) for c in text_chunks]
            embed_result = await provider.embed_texts(embed_inputs)
            self._record_embedding_usage(
                texts=embed_inputs,
                provider=embed_result.provider,
                model=embed_result.model,
                is_mock=embed_result.is_mock,
            )

            if other_chunk_count > 0 and kb.embedding_dim > 0 and embed_result.dim != kb.embedding_dim:
                raise AppError(
                    code=ErrorCode.KB_REINDEX_REQUIRED,
                    status_code=409,
                    message=(
                        f"Knowledge base {kb_id!r} vector dimension ({kb.embedding_dim}) does not match "
                        f"active embedding dimension ({embed_result.dim}); reindex required first"
                    ),
                    details={
                        "kb_id": kb_id,
                        "expected_dim": kb.embedding_dim,
                        "actual_dim": embed_result.dim,
                    },
                )

            chunk_rows: list[tuple[str, int, str, str, int]] = []
            vector_records: list[VectorRecord] = []
            for chunk, vec in zip(text_chunks, embed_result.vectors, strict=True):
                chunk_id = _make_id("chk")
                chunk_rows.append(
                    (chunk_id, chunk.chunk_index, chunk.heading_path, chunk.content, chunk.char_count)
                )
                vector_records.append(
                    VectorRecord(
                        chunk_id=chunk_id,
                        kb_id=kb_id,
                        doc_id=target_doc_id,
                        vector=vec,
                        heading_path=chunk.heading_path,
                        content=chunk.content,
                    )
                )

            # Stage raw bytes into a same-directory temp file so the existing disk file
            # stays intact until both LanceDB and SQLite commits succeed.
            with self._get_kb_sync_lock(kb_id):
                current_kb = self._require_kb(kb_id)
                if is_overwrite and self._kb_repo.get_document(target_doc_id) is None:
                    raise AppError(
                        code=ErrorCode.DOC_NOT_FOUND,
                        status_code=404,
                        message=f"Document {target_doc_id!r} was deleted during upload",
                        details={"doc_id": target_doc_id},
                    )
                other_chunk_count = self._kb_repo.count_other_chunks_in_kb(
                    kb_id,
                    exclude_doc_id=target_doc_id if is_overwrite else None,
                )
                disk_path = self._safe_disk_path(kb_id, target_doc_id, file_ext)
                tmp_path = disk_path.with_name(f".{disk_path.name}.{uuid.uuid4().hex[:8]}.tmp")
                generation_before = self._capture_document_generation(kb_id, target_doc_id)
                kb_meta_before = (
                    current_kb.embedding_provider,
                    current_kb.embedding_model,
                    current_kb.embedding_dim,
                )
                try:
                    tmp_path.write_bytes(file_bytes)

                    if other_chunk_count == 0:
                        self._vector_store.replace_kb_vectors(
                            kb_id, vector_records, embed_result.dim
                        )
                    else:
                        self._vector_store.upsert_document_vectors(
                            kb_id, target_doc_id, vector_records, embed_result.dim
                        )

                    saved_doc = self._kb_repo.save_document_with_chunks(
                        doc_id=target_doc_id,
                        kb_id=kb_id,
                        filename=target_filename,
                        version=parsed.version,
                        file_ext=file_ext,
                        file_size=len(file_bytes),
                        file_path=str(disk_path),
                        content_md=parsed.content_md,
                        status="ready",
                        error_message="",
                        enabled=target_enabled,
                        chunks=chunk_rows,
                        overwrite=is_overwrite,
                    )

                    if other_chunk_count == 0:
                        self._kb_repo.update_kb_embedding_meta(
                            kb_id,
                            embedding_provider=embed_result.provider,
                            embedding_model=embed_result.model,
                            embedding_dim=embed_result.dim,
                        )

                    os.replace(tmp_path, disk_path)
                    self._bump_kb_epoch(kb_id)
                except Exception:
                    tmp_path.unlink(missing_ok=True)
                    # M21-BE-004: same-process compensating restore to the pre-mutation generation.
                    self._restore_document_generation(kb_id, target_doc_id, generation_before)
                    self._restore_kb_embedding_meta(kb_id, kb_meta_before)
                    self._bump_kb_epoch(kb_id)
                    raise

            # Clean up stale file path if an overwrite changed extension
            if is_overwrite and existing is not None and existing.file_path != str(disk_path):
                old_path = Path(existing.file_path)
                if old_path.is_file():
                    old_path.unlink(missing_ok=True)

            return UploadDocumentResult(document=saved_doc, is_mock=embed_result.is_mock)

    def get_document_preview(self, doc_id: str) -> DocumentPreviewResult:
        doc = self._require_doc(doc_id)
        chunks = self._kb_repo.list_chunks_by_doc(doc_id)
        return DocumentPreviewResult(
            document=doc,
            content_md=doc.content_md,
            chunks=chunks,
        )

    def update_document(
        self,
        doc_id: str,
        *,
        enabled: bool | None = None,
        version: str | None = None,
    ) -> KBDocumentRecord:
        initial = self._require_doc(doc_id)
        with self._get_kb_sync_lock(initial.kb_id):
            self._require_doc(doc_id)
            cleaned_version = version.strip() if version is not None else None
            updated = self._kb_repo.update_document(
                doc_id,
                enabled=enabled,
                version=cleaned_version,
            )
            if updated is None:
                raise AppError(
                    code=ErrorCode.DOC_NOT_FOUND,
                    status_code=404,
                    message=f"Document {doc_id!r} not found",
                    details={"doc_id": doc_id},
                )
            self._bump_kb_epoch(initial.kb_id)
            return updated

    async def reparse_document(self, doc_id: str) -> UploadDocumentResult:
        initial_doc = self._require_doc(doc_id)
        async with self._get_kb_lock(initial_doc.kb_id):
            doc = self._require_doc(doc_id)
            kb = self._require_kb(doc.kb_id)

            raw_path = Path(doc.file_path)
            if not raw_path.is_file():
                raise AppError(
                    code=ErrorCode.DOC_PARSE_FAILED,
                    status_code=422,
                    message="Original document file is missing on disk; cannot reparse",
                    details={"doc_id": doc_id},
                )

            file_bytes = await asyncio.to_thread(raw_path.read_bytes)
            parsed = await asyncio.to_thread(
                parse_document_bytes, doc.filename, doc.file_ext, file_bytes
            )
            text_chunks = await asyncio.to_thread(chunk_markdown, parsed.content_md)
            if not text_chunks:
                raise AppError(
                    code=ErrorCode.DOC_PARSE_FAILED,
                    status_code=422,
                    message="Reparsed document produced zero text chunks",
                )

            provider = self._resolve_embedding_provider()
            other_chunk_count = self._kb_repo.count_other_chunks_in_kb(
                doc.kb_id, exclude_doc_id=doc.id
            )
            if other_chunk_count > 0:
                if (
                    kb.embedding_provider.strip().lower() != provider.provider_name.strip().lower()
                    or kb.embedding_model.strip() != provider.model_name.strip()
                ):
                    raise AppError(
                        code=ErrorCode.KB_REINDEX_REQUIRED,
                        status_code=409,
                        message=(
                            f"Knowledge base {doc.kb_id!r} requires reindex before reparsing "
                            "under a different embedding model"
                        ),
                        details={"kb_id": doc.kb_id},
                    )

            embed_inputs = [_embed_input_for_chunk(c.heading_path, c.content) for c in text_chunks]
            embed_result = await provider.embed_texts(embed_inputs)
            self._record_embedding_usage(
                texts=embed_inputs,
                provider=embed_result.provider,
                model=embed_result.model,
                is_mock=embed_result.is_mock,
            )

            if other_chunk_count > 0 and kb.embedding_dim > 0 and embed_result.dim != kb.embedding_dim:
                raise AppError(
                    code=ErrorCode.KB_REINDEX_REQUIRED,
                    status_code=409,
                    message="Vector dimension mismatch; reindex knowledge base first",
                    details={
                        "kb_id": doc.kb_id,
                        "expected_dim": kb.embedding_dim,
                        "actual_dim": embed_result.dim,
                    },
                )

            chunk_rows: list[tuple[str, int, str, str, int]] = []
            vector_records: list[VectorRecord] = []
            for chunk, vec in zip(text_chunks, embed_result.vectors, strict=True):
                chunk_id = _make_id("chk")
                chunk_rows.append(
                    (chunk_id, chunk.chunk_index, chunk.heading_path, chunk.content, chunk.char_count)
                )
                vector_records.append(
                    VectorRecord(
                        chunk_id=chunk_id,
                        kb_id=doc.kb_id,
                        doc_id=doc.id,
                        vector=vec,
                        heading_path=chunk.heading_path,
                        content=chunk.content,
                    )
                )

            with self._get_kb_sync_lock(doc.kb_id):
                current_kb = self._require_kb(doc.kb_id)
                current_doc = self._require_doc(doc.id)
                other_chunk_count = self._kb_repo.count_other_chunks_in_kb(
                    current_doc.kb_id, exclude_doc_id=current_doc.id
                )
                generation_before = self._capture_document_generation(
                    current_doc.kb_id, current_doc.id
                )
                kb_meta_before = (
                    current_kb.embedding_provider,
                    current_kb.embedding_model,
                    current_kb.embedding_dim,
                )
                try:
                    if other_chunk_count == 0:
                        self._vector_store.replace_kb_vectors(
                            current_doc.kb_id, vector_records, embed_result.dim
                        )
                        self._kb_repo.update_kb_embedding_meta(
                            current_doc.kb_id,
                            embedding_provider=embed_result.provider,
                            embedding_model=embed_result.model,
                            embedding_dim=embed_result.dim,
                        )
                    else:
                        self._vector_store.upsert_document_vectors(
                            current_doc.kb_id, current_doc.id, vector_records, embed_result.dim
                        )

                    version_to_save = current_doc.version if current_doc.version else parsed.version
                    saved = self._kb_repo.save_document_with_chunks(
                        doc_id=current_doc.id,
                        kb_id=current_doc.kb_id,
                        filename=current_doc.filename,
                        version=version_to_save,
                        file_ext=current_doc.file_ext,
                        file_size=len(file_bytes),
                        file_path=current_doc.file_path,
                        content_md=parsed.content_md,
                        status="ready",
                        error_message="",
                        enabled=current_doc.enabled,
                        chunks=chunk_rows,
                        overwrite=True,
                    )
                    self._bump_kb_epoch(current_doc.kb_id)
                except Exception:
                    self._restore_document_generation(
                        current_doc.kb_id, current_doc.id, generation_before
                    )
                    self._restore_kb_embedding_meta(current_doc.kb_id, kb_meta_before)
                    self._bump_kb_epoch(current_doc.kb_id)
                    raise
            return UploadDocumentResult(document=saved, is_mock=embed_result.is_mock)

    def delete_document(self, doc_id: str) -> None:
        initial = self._require_doc(doc_id)
        with self._get_kb_sync_lock(initial.kb_id):
            doc = self._require_doc(doc_id)
            generation_before = self._capture_document_generation(doc.kb_id, doc.id)
            try:
                self._vector_store.delete_document_vectors(doc.kb_id, doc.id)
                self._kb_repo.delete_document(doc.id)
                raw_path = Path(doc.file_path)
                if raw_path.is_file():
                    raw_path.unlink(missing_ok=True)
                self._bump_kb_epoch(doc.kb_id)
            except Exception:
                self._restore_document_generation(doc.kb_id, doc.id, generation_before)
                self._bump_kb_epoch(doc.kb_id)
                raise

    # ------------------------------------------------------------------
    # Hybrid Search (Contract 02 Section 4.3)
    # ------------------------------------------------------------------

    async def search(
        self,
        *,
        query: str,
        kb_ids: Sequence[str] | None = None,
        top_k: int = 5,
        meeting_topic: str | None = None,
        terms: Sequence[str] | None = None,
        require_vector_index: bool = False,
    ) -> HybridSearchResult:
        start = time.perf_counter()
        cleaned_query = query.strip()
        if not cleaned_query:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Search query must not be empty",
            )

        effective_query = build_effective_query(
            cleaned_query,
            meeting_topic=meeting_topic,
            terms=terms,
        )

        # Resolve target KBs
        target_kbs: list[KBRecord] = []
        if kb_ids:
            seen_ids: set[str] = set()
            for kb_id in kb_ids:
                if kb_id in seen_ids:
                    continue
                seen_ids.add(kb_id)
                target_kbs.append(self._require_kb(kb_id))
        else:
            target_kbs = [kb for kb in self._kb_repo.list_kbs() if kb.enabled]

        active = self._active_embedding_info()

        # Model/provider consistency check before executing retrieval
        mismatched_kbs = [
            kb.id for kb in target_kbs if self._compute_needs_reindex(kb, active)
        ]
        if mismatched_kbs:
            raise AppError(
                code=ErrorCode.KB_REINDEX_REQUIRED,
                status_code=409,
                message=(
                    "Active embedding model or dimension does not match indexed knowledge base(s); "
                    "please reindex before searching"
                ),
                details={"kb_ids": mismatched_kbs},
            )

        target_kb_ids = tuple(sorted({kb.id for kb in target_kbs}))
        chunk_count, gen_fingerprint = self._kb_repo.get_searchable_generation(target_kb_ids)
        if chunk_count == 0:
            latency_ms = max(0, int((time.perf_counter() - start) * 1000))
            return HybridSearchResult(
                query=cleaned_query,
                effective_query=effective_query,
                latency_ms=latency_ms,
                is_mock=active.is_mock,
                embedding_provider=active.provider,
                embedding_model=active.model,
                hits=[],
            )

        recall_n = top_k * 3

        def _prepare_bm25_snapshot(expected_fp: str):
            cache_key = (target_kb_ids, expected_fp)
            entry = self._bm25_cache.get_or_build(
                cache_key,
                lambda: build_bm25_entry(self._kb_repo.list_searchable_chunks(target_kb_ids)),
            )
            return entry, score_bm25_entry(effective_query, entry, top_n=recall_n)

        provider = self._resolve_embedding_provider()
        if require_vector_index and isinstance(provider, OpenAICompatEmbeddingProvider):
            provider = provider.for_checked_query()
        bm25_task = asyncio.create_task(
            asyncio.to_thread(_prepare_bm25_snapshot, gen_fingerprint)
        )
        bm25_prepared = None
        try:
            embed_result = await provider.embed_texts([effective_query])
            try:
                bm25_prepared = await bm25_task
            except Exception:
                bm25_prepared = None
        finally:
            if not bm25_task.done():
                bm25_task.cancel()
                try:
                    await bm25_task
                except BaseException:
                    pass

        self._record_embedding_usage(
            texts=[effective_query],
            provider=embed_result.provider,
            model=embed_result.model,
            is_mock=embed_result.is_mock,
        )
        query_vector = embed_result.vectors[0]

        # Dimension consistency check after receiving actual embedding dimension
        dim_mismatched = [
            kb.id
            for kb in target_kbs
            if kb.chunk_count > 0 and kb.embedding_dim > 0 and kb.embedding_dim != embed_result.dim
        ]
        if dim_mismatched:
            raise AppError(
                code=ErrorCode.KB_REINDEX_REQUIRED,
                status_code=409,
                message=(
                    f"Active embedding dimension ({embed_result.dim}) does not match indexed "
                    "knowledge base vector dimension; please reindex first"
                ),
                details={"kb_ids": dim_mismatched, "actual_dim": embed_result.dim},
            )

        # Re-read the generation key right after `await embed_texts(...)` so an interleaved write
        # cannot pair a fresh chunk snapshot with a stale pre-await fingerprint.
        post_chunk_count, post_gen_fingerprint = self._kb_repo.get_searchable_generation(
            target_kb_ids
        )
        if post_chunk_count == 0:
            latency_ms = max(0, int((time.perf_counter() - start) * 1000))
            return HybridSearchResult(
                query=cleaned_query,
                effective_query=effective_query,
                latency_ms=latency_ms,
                is_mock=embed_result.is_mock,
                embedding_provider=embed_result.provider,
                embedding_model=embed_result.model,
                hits=[],
            )
        if bm25_prepared is not None and post_gen_fingerprint == gen_fingerprint:
            bm25_entry, top_bm25_hits = bm25_prepared
        else:
            bm25_entry, top_bm25_hits = await asyncio.to_thread(
                _prepare_bm25_snapshot, post_gen_fingerprint
            )

        def _run_vector_search() -> list[VectorHit]:
            hits_acc: list[VectorHit] = []
            for kb_id, allowed_docs in bm25_entry.allowed_docs_by_kb.items():
                kb_hits = self._vector_store.search(
                    kb_id,
                    query_vector,
                    limit=recall_n,
                    allowed_doc_ids=allowed_docs,
                )
                if require_vector_index and allowed_docs and not kb_hits:
                    # Unthresholded nearest-neighbour search must return at
                    # least one row for a nonempty searchable document set.
                    raise AppError(
                        code=ErrorCode.KB_REINDEX_REQUIRED, status_code=409,
                        message="知识库缺少可用的向量索引，请重建索引。",
                    )
                hits_acc.extend(kb_hits)
            hits_acc.sort(key=lambda h: h.vector_score, reverse=True)
            return hits_acc[:recall_n]

        top_vector_hits = await asyncio.to_thread(_run_vector_search)

        hits = rrf_fuse(
            vector_hits=top_vector_hits,
            bm25_hits=top_bm25_hits,
            candidates_by_id=bm25_entry.candidates_by_id,
            top_k=top_k,
        )

        # OD-038: version-aware weighting after RRF fusion (explicit version wins, otherwise the
        # highest version of a multi-version family wins; other versions are demoted, not dropped).
        hits = apply_version_weights(hits, cleaned_query)

        latency_ms = max(0, int((time.perf_counter() - start) * 1000))
        return HybridSearchResult(
            query=cleaned_query,
            effective_query=effective_query,
            latency_ms=latency_ms,
            is_mock=embed_result.is_mock,
            embedding_provider=embed_result.provider,
            embedding_model=embed_result.model,
            hits=hits,
        )
