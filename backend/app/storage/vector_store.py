"""LanceDB vector storage adapter (Contract 02 Section 3.2)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any

import lancedb
import pyarrow as pa

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True)
class VectorRecord:
    chunk_id: str
    kb_id: str
    doc_id: str
    vector: list[float]
    heading_path: str
    content: str


@dataclass(frozen=True)
class VectorHit:
    chunk_id: str
    kb_id: str
    doc_id: str
    vector_score: float


def _table_name_for_kb(kb_id: str) -> str:
    if not _SAFE_ID_RE.match(kb_id):
        raise ValueError(f"Unsafe kb_id for LanceDB table name: {kb_id!r}")
    return f"kb_vectors_{kb_id.replace('-', '_')}"


def _escape_sql_literal(value: str) -> str:
    return value.replace("'", "''")


def _build_schema(dim: int) -> pa.Schema:
    return pa.schema(
        [
            pa.field("chunk_id", pa.string()),
            pa.field("kb_id", pa.string()),
            pa.field("doc_id", pa.string()),
            pa.field("vector", pa.list_(pa.float32(), dim)),
            pa.field("heading_path", pa.string()),
            pa.field("content", pa.string()),
        ]
    )


def _records_to_arrow(records: Sequence[VectorRecord], dim: int) -> pa.Table:
    schema = _build_schema(dim)
    data = {
        "chunk_id": [r.chunk_id for r in records],
        "kb_id": [r.kb_id for r in records],
        "doc_id": [r.doc_id for r in records],
        "vector": [[float(x) for x in r.vector] for r in records],
        "heading_path": [r.heading_path for r in records],
        "content": [r.content for r in records],
    }
    return pa.Table.from_pydict(data, schema=schema)


class LanceVectorStore:
    """Thread-safe LanceDB wrapper isolating vectors per knowledge base."""

    def __init__(self, root_dir: Path) -> None:
        self._root_dir = root_dir
        self._lock = RLock()
        self._db: lancedb.DBConnection | None = None

    @property
    def root_dir(self) -> Path:
        return self._root_dir

    def _connect(self) -> lancedb.DBConnection:
        with self._lock:
            if self._db is None:
                self._root_dir.mkdir(parents=True, exist_ok=True)
                self._db = lancedb.connect(str(self._root_dir))
            return self._db

    def _table_names(self, db: lancedb.DBConnection) -> set[str]:
        result = db.list_tables()
        if hasattr(result, "tables"):
            return set(result.tables)
        return set(result)

    def _table_vector_dim(self, table: Any) -> int | None:
        try:
            field = table.schema.field("vector")
            if pa.types.is_fixed_size_list(field.type):
                return int(field.type.list_size)
        except Exception:
            return None
        return None

    def upsert_document_vectors(
        self,
        kb_id: str,
        doc_id: str,
        records: Sequence[VectorRecord],
        dim: int,
    ) -> None:
        """Replace all vectors for `doc_id` inside `kb_vectors_<kb_id>`."""
        table_name = _table_name_for_kb(kb_id)
        safe_doc_id = _escape_sql_literal(doc_id)

        with self._lock:
            db = self._connect()
            existing_tables = self._table_names(db)

            if not records:
                if table_name in existing_tables:
                    table = db.open_table(table_name)
                    table.delete(f"doc_id = '{safe_doc_id}'")
                return

            arrow_table = _records_to_arrow(records, dim)

            if table_name not in existing_tables:
                db.create_table(table_name, data=arrow_table)
                return

            table = db.open_table(table_name)
            existing_dim = self._table_vector_dim(table)
            if existing_dim is not None and existing_dim != dim:
                # If only this doc (or zero rows) remains, recreate table cleanly
                table.delete(f"doc_id = '{safe_doc_id}'")
                if table.count_rows() == 0:
                    db.drop_table(table_name)
                    db.create_table(table_name, data=arrow_table)
                    return
                raise ValueError(
                    f"Vector dimension mismatch for KB {kb_id!r}: table dim={existing_dim}, new dim={dim}"
                )

            table.delete(f"doc_id = '{safe_doc_id}'")
            table.add(arrow_table)

    def delete_document_vectors(self, kb_id: str, doc_id: str) -> None:
        """Remove all vectors belonging to a document."""
        table_name = _table_name_for_kb(kb_id)
        safe_doc_id = _escape_sql_literal(doc_id)
        with self._lock:
            db = self._connect()
            if table_name not in self._table_names(db):
                return
            table = db.open_table(table_name)
            table.delete(f"doc_id = '{safe_doc_id}'")

    def list_all_vectors(self, kb_id: str) -> list[VectorRecord]:
        """Read every vector record of a knowledge base (read-only snapshot helper)."""
        table_name = _table_name_for_kb(kb_id)
        with self._lock:
            db = self._connect()
            if table_name not in self._table_names(db):
                return []
            rows = db.open_table(table_name).to_arrow().to_pylist()
        return [
            VectorRecord(
                chunk_id=str(row["chunk_id"]),
                kb_id=str(row["kb_id"]),
                doc_id=str(row["doc_id"]),
                vector=[float(x) for x in row["vector"]],
                heading_path=str(row["heading_path"]),
                content=str(row["content"]),
            )
            for row in rows
        ]

    def list_document_vectors(self, kb_id: str, doc_id: str) -> list[VectorRecord]:
        """Read the vector records for one document without modifying the table."""
        return [record for record in self.list_all_vectors(kb_id) if record.doc_id == doc_id]

    def list_vector_chunk_ids(self, kb_id: str) -> set[str]:
        """Return every chunk_id currently present in the KB vector table."""
        return {record.chunk_id for record in self.list_all_vectors(kb_id)}

    def replace_kb_vectors(
        self,
        kb_id: str,
        records: Sequence[VectorRecord],
        dim: int,
    ) -> None:
        """Drop and rebuild the entire vector table for a knowledge base."""
        table_name = _table_name_for_kb(kb_id)
        with self._lock:
            db = self._connect()
            if table_name in self._table_names(db):
                db.drop_table(table_name)
            if records and dim > 0:
                arrow_table = _records_to_arrow(records, dim)
                db.create_table(table_name, data=arrow_table)

    def drop_kb_table(self, kb_id: str) -> None:
        """Delete the LanceDB table for a knowledge base."""
        table_name = _table_name_for_kb(kb_id)
        with self._lock:
            db = self._connect()
            if table_name in self._table_names(db):
                db.drop_table(table_name)

    def search(
        self,
        kb_id: str,
        query_vector: Sequence[float],
        *,
        limit: int,
        allowed_doc_ids: set[str] | None = None,
    ) -> list[VectorHit]:
        """Run cosine similarity search on a single KB table."""
        if limit <= 0 or not query_vector:
            return []
        if allowed_doc_ids is not None and len(allowed_doc_ids) == 0:
            return []

        table_name = _table_name_for_kb(kb_id)
        with self._lock:
            db = self._connect()
            if table_name not in self._table_names(db):
                return []
            table = db.open_table(table_name)

            query = table.search([float(x) for x in query_vector]).metric("cosine")
            if allowed_doc_ids is not None:
                in_clause = ", ".join(
                    f"'{_escape_sql_literal(doc_id)}'" for doc_id in sorted(allowed_doc_ids)
                )
                query = query.where(f"doc_id IN ({in_clause})", prefilter=True)

            rows = query.limit(limit).to_list()

        hits: list[VectorHit] = []
        for row in rows:
            raw_dist = row.get("_distance", 1.0)
            distance = float(raw_dist) if raw_dist is not None else 1.0
            # Cosine distance in LanceDB is (1 - cosine_similarity) in [0, 2]
            similarity = max(0.0, min(1.0, 1.0 - distance))
            hits.append(
                VectorHit(
                    chunk_id=str(row["chunk_id"]),
                    kb_id=str(row["kb_id"]),
                    doc_id=str(row["doc_id"]),
                    vector_score=similarity,
                )
            )
        return hits
