"""SQLite repository for Knowledge Bases, Documents, and Chunks (Contract 02 Section 3.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import hashlib
from typing import Any

from app.storage.database import Database, utc_now_iso


@dataclass(frozen=True)
class KBRecord:
    id: str
    name: str
    description: str
    enabled: bool
    doc_count: int
    chunk_count: int
    embedding_provider: str
    embedding_model: str
    embedding_dim: int
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class KBDocumentRecord:
    id: str
    kb_id: str
    filename: str
    version: str
    file_ext: str
    file_size: int
    file_path: str
    content_md: str
    status: str
    error_message: str
    chunk_count: int
    enabled: bool
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class KBChunkRecord:
    id: str
    kb_id: str
    doc_id: str
    chunk_index: int
    heading_path: str
    content: str
    char_count: int
    created_at: str


@dataclass(frozen=True)
class SearchCandidateChunk:
    chunk_id: str
    doc_id: str
    kb_id: str
    doc_name: str
    version: str
    heading_path: str
    content: str
    chunk_index: int
    char_count: int


def _row_to_kb(row: Any) -> KBRecord:
    return KBRecord(
        id=str(row["id"]),
        name=str(row["name"]),
        description=str(row["description"]),
        enabled=bool(row["enabled"]),
        doc_count=int(row["doc_count"]),
        chunk_count=int(row["chunk_count"]),
        embedding_provider=str(row["embedding_provider"]),
        embedding_model=str(row["embedding_model"]),
        embedding_dim=int(row["embedding_dim"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _row_to_doc(row: Any) -> KBDocumentRecord:
    return KBDocumentRecord(
        id=str(row["id"]),
        kb_id=str(row["kb_id"]),
        filename=str(row["filename"]),
        version=str(row["version"]),
        file_ext=str(row["file_ext"]),
        file_size=int(row["file_size"]),
        file_path=str(row["file_path"]),
        content_md=str(row["content_md"]),
        status=str(row["status"]),
        error_message=str(row["error_message"]),
        chunk_count=int(row["chunk_count"]),
        enabled=bool(row["enabled"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _row_to_chunk(row: Any) -> KBChunkRecord:
    return KBChunkRecord(
        id=str(row["id"]),
        kb_id=str(row["kb_id"]),
        doc_id=str(row["doc_id"]),
        chunk_index=int(row["chunk_index"]),
        heading_path=str(row["heading_path"]),
        content=str(row["content"]),
        char_count=int(row["char_count"]),
        created_at=str(row["created_at"]),
    )


_KB_SUMMARY_SELECT = """
SELECT
    kb.id,
    kb.name,
    kb.description,
    kb.enabled,
    kb.embedding_provider,
    kb.embedding_model,
    kb.embedding_dim,
    kb.created_at,
    kb.updated_at,
    (SELECT COUNT(*) FROM kb_documents d WHERE d.kb_id = kb.id) AS doc_count,
    (SELECT COUNT(*) FROM kb_chunks c WHERE c.kb_id = kb.id) AS chunk_count
FROM knowledge_bases kb
"""


class KBRepository:
    """Data-access layer for M2 knowledge bases, documents, and chunks."""

    def __init__(self, db: Database) -> None:
        self._db = db

    # ------------------------------------------------------------------
    # Knowledge Bases
    # ------------------------------------------------------------------

    def list_kbs(self) -> list[KBRecord]:
        with self._db.connection() as conn:
            rows = conn.execute(
                _KB_SUMMARY_SELECT + " ORDER BY CASE WHEN kb.id = 'default' THEN 0 ELSE 1 END, kb.created_at ASC"
            ).fetchall()
            return [_row_to_kb(row) for row in rows]

    def get_kb(self, kb_id: str) -> KBRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                _KB_SUMMARY_SELECT + " WHERE kb.id = ?",
                (kb_id,),
            ).fetchone()
            return _row_to_kb(row) if row is not None else None

    def create_kb(
        self,
        *,
        kb_id: str,
        name: str,
        description: str,
        embedding_provider: str,
        embedding_model: str,
        embedding_dim: int,
    ) -> KBRecord:
        now = utc_now_iso()
        with self._db.connection() as conn:
            conn.execute(
                """
                INSERT INTO knowledge_bases (
                    id, name, description, enabled,
                    embedding_provider, embedding_model, embedding_dim,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)
                """,
                (
                    kb_id,
                    name,
                    description,
                    embedding_provider,
                    embedding_model,
                    embedding_dim,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                _KB_SUMMARY_SELECT + " WHERE kb.id = ?",
                (kb_id,),
            ).fetchone()
            assert row is not None
            return _row_to_kb(row)

    def update_kb(
        self,
        kb_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        enabled: bool | None = None,
    ) -> KBRecord | None:
        updates: list[str] = []
        params: list[Any] = []
        if name is not None:
            updates.append("name = ?")
            params.append(name)
        if description is not None:
            updates.append("description = ?")
            params.append(description)
        if enabled is not None:
            updates.append("enabled = ?")
            params.append(1 if enabled else 0)

        now = utc_now_iso()
        updates.append("updated_at = ?")
        params.append(now)
        params.append(kb_id)

        with self._db.connection() as conn:
            cur = conn.execute(
                f"UPDATE knowledge_bases SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                _KB_SUMMARY_SELECT + " WHERE kb.id = ?",
                (kb_id,),
            ).fetchone()
            return _row_to_kb(row) if row is not None else None

    def update_kb_embedding_meta(
        self,
        kb_id: str,
        *,
        embedding_provider: str,
        embedding_model: str,
        embedding_dim: int,
    ) -> KBRecord | None:
        now = utc_now_iso()
        with self._db.connection() as conn:
            cur = conn.execute(
                """
                UPDATE knowledge_bases
                SET embedding_provider = ?, embedding_model = ?, embedding_dim = ?, updated_at = ?
                WHERE id = ?
                """,
                (embedding_provider, embedding_model, embedding_dim, now, kb_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                _KB_SUMMARY_SELECT + " WHERE kb.id = ?",
                (kb_id,),
            ).fetchone()
            return _row_to_kb(row) if row is not None else None

    def delete_kb(self, kb_id: str) -> bool:
        with self._db.connection() as conn:
            cur = conn.execute("DELETE FROM knowledge_bases WHERE id = ?", (kb_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Documents
    # ------------------------------------------------------------------

    def list_documents(self, kb_id: str) -> list[KBDocumentRecord]:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM kb_documents
                WHERE kb_id = ?
                ORDER BY created_at DESC, id DESC
                """,
                (kb_id,),
            ).fetchall()
            return [_row_to_doc(row) for row in rows]

    def get_document(self, doc_id: str) -> KBDocumentRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM kb_documents WHERE id = ?",
                (doc_id,),
            ).fetchone()
            return _row_to_doc(row) if row is not None else None

    def find_document_by_filename(self, kb_id: str, filename: str) -> KBDocumentRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM kb_documents
                WHERE kb_id = ? AND filename = ?
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (kb_id, filename),
            ).fetchone()
            return _row_to_doc(row) if row is not None else None

    def list_filenames_in_kb(self, kb_id: str) -> set[str]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT filename FROM kb_documents WHERE kb_id = ?",
                (kb_id,),
            ).fetchall()
            return {str(row["filename"]) for row in rows}

    def save_document_with_chunks(
        self,
        *,
        doc_id: str,
        kb_id: str,
        filename: str,
        version: str,
        file_ext: str,
        file_size: int,
        file_path: str,
        content_md: str,
        status: str,
        error_message: str,
        enabled: bool,
        chunks: Sequence[tuple[str, int, str, str, int]],
        overwrite: bool = False,
    ) -> KBDocumentRecord:
        """Atomically insert or overwrite a document and its chunks."""
        now = utc_now_iso()
        chunk_count = len(chunks)
        with self._db.connection() as conn:
            if overwrite:
                conn.execute(
                    """
                    UPDATE kb_documents
                    SET filename = ?, version = ?, file_ext = ?, file_size = ?,
                        file_path = ?, content_md = ?, status = ?, error_message = ?,
                        chunk_count = ?, enabled = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        filename,
                        version,
                        file_ext,
                        file_size,
                        file_path,
                        content_md,
                        status,
                        error_message,
                        chunk_count,
                        1 if enabled else 0,
                        now,
                        doc_id,
                    ),
                )
                conn.execute("DELETE FROM kb_chunks WHERE doc_id = ?", (doc_id,))
            else:
                conn.execute(
                    """
                    INSERT INTO kb_documents (
                        id, kb_id, filename, version, file_ext, file_size, file_path,
                        content_md, status, error_message, chunk_count, enabled,
                        created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc_id,
                        kb_id,
                        filename,
                        version,
                        file_ext,
                        file_size,
                        file_path,
                        content_md,
                        status,
                        error_message,
                        chunk_count,
                        1 if enabled else 0,
                        now,
                        now,
                    ),
                )

            if chunks:
                conn.executemany(
                    """
                    INSERT INTO kb_chunks (
                        id, kb_id, doc_id, chunk_index, heading_path, content, char_count, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (cid, kb_id, doc_id, idx, heading_path, content, char_count, now)
                        for cid, idx, heading_path, content, char_count in chunks
                    ],
                )

            conn.execute(
                "UPDATE knowledge_bases SET updated_at = ? WHERE id = ?",
                (now, kb_id),
            )
            row = conn.execute(
                "SELECT * FROM kb_documents WHERE id = ?",
                (doc_id,),
            ).fetchone()
            assert row is not None
            return _row_to_doc(row)

    def update_document(
        self,
        doc_id: str,
        *,
        enabled: bool | None = None,
        version: str | None = None,
    ) -> KBDocumentRecord | None:
        updates: list[str] = []
        params: list[Any] = []
        if enabled is not None:
            updates.append("enabled = ?")
            params.append(1 if enabled else 0)
        if version is not None:
            updates.append("version = ?")
            params.append(version)

        now = utc_now_iso()
        updates.append("updated_at = ?")
        params.append(now)
        params.append(doc_id)

        with self._db.connection() as conn:
            cur = conn.execute(
                f"UPDATE kb_documents SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM kb_documents WHERE id = ?",
                (doc_id,),
            ).fetchone()
            return _row_to_doc(row) if row is not None else None

    def delete_document(self, doc_id: str) -> KBDocumentRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM kb_documents WHERE id = ?",
                (doc_id,),
            ).fetchone()
            if row is None:
                return None
            doc = _row_to_doc(row)
            conn.execute("DELETE FROM kb_documents WHERE id = ?", (doc_id,))
            conn.execute(
                "UPDATE knowledge_bases SET updated_at = ? WHERE id = ?",
                (utc_now_iso(), doc.kb_id),
            )
            return doc

    # ------------------------------------------------------------------
    # Chunks & Search Candidates
    # ------------------------------------------------------------------

    def list_chunks_by_doc(self, doc_id: str) -> list[KBChunkRecord]:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM kb_chunks
                WHERE doc_id = ?
                ORDER BY chunk_index ASC
                """,
                (doc_id,),
            ).fetchall()
            return [_row_to_chunk(row) for row in rows]

    def list_ready_chunks_for_kb(self, kb_id: str) -> list[KBChunkRecord]:
        """List all chunks belonging to ready documents in a KB (used by reindex)."""
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT c.*
                FROM kb_chunks c
                INNER JOIN kb_documents d ON d.id = c.doc_id
                WHERE c.kb_id = ? AND d.status = 'ready'
                ORDER BY d.id ASC, c.chunk_index ASC
                """,
                (kb_id,),
            ).fetchall()
            return [_row_to_chunk(row) for row in rows]

    def count_other_chunks_in_kb(self, kb_id: str, *, exclude_doc_id: str | None = None) -> int:
        with self._db.connection() as conn:
            if exclude_doc_id is None:
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM kb_chunks WHERE kb_id = ?",
                    (kb_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM kb_chunks WHERE kb_id = ? AND doc_id != ?",
                    (kb_id, exclude_doc_id),
                ).fetchone()
            return int(row["cnt"]) if row is not None else 0

    def get_searchable_generation(self, kb_ids: Sequence[str]) -> tuple[int, str]:
        """Return ``(chunk_count, fingerprint)`` for enabled & ready chunks in ``kb_ids`` (M21-BE-008).

        Used as an authoritative, cheap SQLite generation key so BM25/token caches never serve
        stale results after upload, overwrite, reindex, delete, toggle, or rollback.
        """
        if not kb_ids:
            return (0, "")
        ordered_ids = tuple(sorted({kid for kid in kb_ids if kid}))
        if not ordered_ids:
            return (0, "")
        placeholders = ", ".join("?" for _ in ordered_ids)
        with self._db.connection() as conn:
            doc_rows = conn.execute(
                f"""
                SELECT id, kb_id, filename, version, updated_at, chunk_count
                FROM kb_documents
                WHERE kb_id IN ({placeholders})
                  AND enabled = 1
                  AND status = 'ready'
                ORDER BY kb_id ASC, id ASC
                """,
                ordered_ids,
            ).fetchall()
            chunk_rows = conn.execute(
                f"""
                SELECT c.id, LENGTH(c.heading_path) AS hlen, c.char_count
                FROM kb_chunks c
                INNER JOIN kb_documents d ON d.id = c.doc_id
                WHERE c.kb_id IN ({placeholders})
                  AND d.enabled = 1
                  AND d.status = 'ready'
                ORDER BY c.kb_id ASC, c.doc_id ASC, c.chunk_index ASC, c.id ASC
                """,
                ordered_ids,
            ).fetchall()
        chunk_count = len(chunk_rows)
        if chunk_count == 0:
            return (0, "")
        h = hashlib.sha256()
        h.update(f"kbs:{','.join(ordered_ids)}|c:{chunk_count}\n".encode())
        for row in doc_rows:
            h.update(
                f"{row['kb_id']}|{row['id']}|{row['filename']}|{row['version']}|{row['updated_at']}|{row['chunk_count']}\n".encode()
            )
        for row in chunk_rows:
            h.update(f"{row['id']}:{row['hlen']}:{row['char_count']}\n".encode())
        return (chunk_count, h.hexdigest()[:24])

    def list_searchable_chunks(self, kb_ids: Sequence[str]) -> list[SearchCandidateChunk]:
        """List all chunks from enabled & ready documents inside the target KBs."""
        if not kb_ids:
            return []
        placeholders = ", ".join("?" for _ in kb_ids)
        sql = f"""
        SELECT
            c.id AS chunk_id,
            c.doc_id AS doc_id,
            c.kb_id AS kb_id,
            d.filename AS doc_name,
            d.version AS version,
            c.heading_path AS heading_path,
            c.content AS content,
            c.chunk_index AS chunk_index,
            c.char_count AS char_count
        FROM kb_chunks c
        INNER JOIN kb_documents d ON d.id = c.doc_id
        WHERE c.kb_id IN ({placeholders})
          AND d.enabled = 1
          AND d.status = 'ready'
        ORDER BY c.kb_id ASC, c.doc_id ASC, c.chunk_index ASC
        """
        with self._db.connection() as conn:
            rows = conn.execute(sql, tuple(kb_ids)).fetchall()
            return [
                SearchCandidateChunk(
                    chunk_id=str(row["chunk_id"]),
                    doc_id=str(row["doc_id"]),
                    kb_id=str(row["kb_id"]),
                    doc_name=str(row["doc_name"]),
                    version=str(row["version"]),
                    heading_path=str(row["heading_path"]),
                    content=str(row["content"]),
                    chunk_index=int(row["chunk_index"]),
                    char_count=int(row["char_count"]),
                )
                for row in rows
            ]
