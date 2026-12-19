"""The 8 read-only MCP tools for Meeting Copilot (CCR-013 / 22 号裁决).

Every tool opens the SQLite database through a dedicated **read-only** connection
(`mode=ro` URI + `PRAGMA query_only=ON`); a write statement on it raises
`sqlite3.OperationalError`.  Nothing here touches the network, secrets or the forbidden
tables listed in `MCP_FORBIDDEN_TABLES`.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

from app.domain.kb.search import bm25_rank
from app.storage.kb_repo import SearchCandidateChunk

# Hard limits (22 号裁决 §2 第 9 条).
MCP_TRANSCRIPT_PAGE_SIZE = 200
MCP_MAX_CONTENT_CHARS = 4000
MCP_MAX_LIMIT = 100
MCP_MAX_TOP_K = 20

# Never exposed through MCP (22 号裁决 §2 第 5 条).  Kept here as a single source of truth
# for tests: a `tools/list` schema or any tool result must never mention these.
MCP_FORBIDDEN_TABLES = (
    "explanations",
    "meeting_qas",
    "utterance_voiceprints",
    "app_settings",
)

# Tool names (必须与 CCR-013 §3 表一致).
TOOL_NAMES: tuple[str, ...] = (
    "list_meetings",
    "get_meeting",
    "get_transcript",
    "get_summary",
    "search_meetings",
    "search_kb",
    "list_terms",
    "get_usage",
)


class McpToolError(ValueError):
    """A caller-visible tool error (bad arguments / missing row)."""


def open_readonly(db_path: Path) -> sqlite3.Connection:
    """Open `db_path` read-only; any write on the connection fails.

    Uses a SQLite URI with `mode=ro` and additionally sets `PRAGMA query_only=ON` so a
    write statement raises `sqlite3.OperationalError` even if the URI were bypassed.
    """
    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON;")
    return conn


@dataclass
class McpToolbox:
    """Read-only tool implementations bound to one SQLite database path."""

    db_path: Path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = open_readonly(self.db_path)
        try:
            yield conn
        finally:
            conn.close()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _clamp(value: Any, *, default: int, low: int, high: int) -> int:
        try:
            number = int(value)
        except (TypeError, ValueError):
            return default
        return max(low, min(high, number))

    @staticmethod
    def _clip(text: str, limit: int = MCP_MAX_CONTENT_CHARS) -> str:
        if len(text) <= limit:
            return text
        return text[: limit - 3].rstrip() + "..."

    # ------------------------------------------------------------------ tools
    def list_meetings(self, *, limit: Any = 20, offset: Any = 0) -> dict[str, Any]:
        safe_limit = self._clamp(limit, default=20, low=1, high=MCP_MAX_LIMIT)
        safe_offset = self._clamp(offset, default=0, low=0, high=10_000_000)
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) AS cnt FROM meetings").fetchone()["cnt"]
            rows = conn.execute(
                """
                SELECT
                    m.id, m.title, m.status, m.source_mode, m.started_at, m.ended_at,
                    m.duration_s,
                    (SELECT COUNT(DISTINCT u.speaker_id) FROM utterances u WHERE u.meeting_id = m.id)
                        AS speaker_count,
                    (SELECT COUNT(*) FROM utterances u WHERE u.meeting_id = m.id) AS utterance_count,
                    EXISTS(SELECT 1 FROM summaries sm WHERE sm.meeting_id = m.id) AS has_summary
                FROM meetings m
                ORDER BY m.started_at DESC, m.created_at DESC
                LIMIT ? OFFSET ?
                """,
                (safe_limit, safe_offset),
            ).fetchall()
        return {
            "total": int(total),
            "limit": safe_limit,
            "offset": safe_offset,
            "meetings": [
                {
                    "meeting_id": str(r["id"]),
                    "title": str(r["title"] or ""),
                    "status": str(r["status"] or ""),
                    "source_mode": str(r["source_mode"] or ""),
                    "started_at": str(r["started_at"] or ""),
                    "ended_at": r["ended_at"],
                    "duration_s": int(r["duration_s"] or 0),
                    "speaker_count": int(r["speaker_count"] or 0),
                    "utterance_count": int(r["utterance_count"] or 0),
                    "has_summary": bool(r["has_summary"]),
                }
                for r in rows
            ],
        }

    def get_meeting(self, *, meeting_id: str) -> dict[str, Any]:
        if not isinstance(meeting_id, str) or not meeting_id.strip():
            raise McpToolError("meeting_id is required")
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, title, status, source_mode, started_at, ended_at, duration_s
                FROM meetings WHERE id = ?
                """,
                (meeting_id,),
            ).fetchone()
            if row is None:
                raise McpToolError(f"meeting not found: {meeting_id}")
            speakers = conn.execute(
                """
                SELECT id, name, role, color
                FROM speakers
                WHERE meeting_id = ? OR (meeting_id IS NULL AND is_persistent = 1)
                ORDER BY is_persistent DESC, id ASC
                """,
                (meeting_id,),
            ).fetchall()
        return {
            "meeting_id": str(row["id"]),
            "title": str(row["title"] or ""),
            "status": str(row["status"] or ""),
            "source_mode": str(row["source_mode"] or ""),
            "started_at": str(row["started_at"] or ""),
            "ended_at": row["ended_at"],
            "duration_s": int(row["duration_s"] or 0),
            "speakers": [
                {
                    "speaker_id": str(s["id"]),
                    "name": str(s["name"] or ""),
                    "role": str(s["role"] or ""),
                    "color": str(s["color"] or ""),
                }
                for s in speakers
            ],
        }

    def get_transcript(
        self,
        *,
        meeting_id: str,
        limit: Any = MCP_TRANSCRIPT_PAGE_SIZE,
        offset: Any = 0,
    ) -> dict[str, Any]:
        if not isinstance(meeting_id, str) or not meeting_id.strip():
            raise McpToolError("meeting_id is required")
        safe_limit = self._clamp(
            limit, default=MCP_TRANSCRIPT_PAGE_SIZE, low=1, high=MCP_TRANSCRIPT_PAGE_SIZE
        )
        safe_offset = self._clamp(offset, default=0, low=0, high=10_000_000)
        with self._connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM meetings WHERE id = ?", (meeting_id,)
            ).fetchone()
            if exists is None:
                raise McpToolError(f"meeting not found: {meeting_id}")
            total = conn.execute(
                "SELECT COUNT(*) AS cnt FROM utterances WHERE meeting_id = ?", (meeting_id,)
            ).fetchone()["cnt"]
            rows = conn.execute(
                """
                SELECT u.id AS utterance_id, u.speaker_id, s.name AS speaker_name,
                       u.channel, u.text, u.start_ms, u.end_ms
                FROM utterances u
                LEFT JOIN speakers s ON s.id = u.speaker_id
                WHERE u.meeting_id = ?
                ORDER BY u.start_ms ASC, u.created_at ASC, u.id ASC
                LIMIT ? OFFSET ?
                """,
                (meeting_id, safe_limit, safe_offset),
            ).fetchall()
        return {
            "meeting_id": meeting_id,
            "total": int(total),
            "limit": safe_limit,
            "offset": safe_offset,
            "utterances": [
                {
                    "utterance_id": str(r["utterance_id"]),
                    "speaker": str(r["speaker_name"] or r["speaker_id"] or ""),
                    "speaker_id": str(r["speaker_id"] or ""),
                    "channel": str(r["channel"] or ""),
                    "text": self._clip(str(r["text"] or "")),
                    "start_ms": int(r["start_ms"] or 0),
                    "end_ms": int(r["end_ms"] or 0),
                }
                for r in rows
            ],
        }

    def get_summary(self, *, meeting_id: str) -> dict[str, Any]:
        if not isinstance(meeting_id, str) or not meeting_id.strip():
            raise McpToolError("meeting_id is required")
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT meeting_id, content_md, model, provider, is_mock, used_map_reduce,
                       created_at, updated_at
                FROM summaries WHERE meeting_id = ?
                """,
                (meeting_id,),
            ).fetchone()
            if row is None:
                raise McpToolError(f"summary not found: {meeting_id}")
        return {
            "meeting_id": str(row["meeting_id"]),
            "content_md": self._clip(str(row["content_md"] or "")),
            "is_mock": bool(row["is_mock"]),
            "created_at": str(row["created_at"] or ""),
            "updated_at": str(row["updated_at"] or ""),
        }

    def search_meetings(self, *, q: str, limit: Any = 20) -> dict[str, Any]:
        if not isinstance(q, str) or not q.strip():
            raise McpToolError("q (query) is required")
        safe_limit = self._clamp(limit, default=20, low=1, high=MCP_MAX_LIMIT)
        cleaned = q.strip()
        escaped = (
            cleaned.lower()
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        like_pattern = "%" + escaped + "%"
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    u.id AS utterance_id, u.meeting_id, m.title AS meeting_title,
                    m.started_at, s.name AS speaker_name, u.start_ms, u.text AS body
                FROM utterances u
                INNER JOIN meetings m ON m.id = u.meeting_id
                LEFT JOIN speakers s ON s.id = u.speaker_id
                WHERE lower(u.text) LIKE ? ESCAPE '\\'
                ORDER BY m.started_at DESC, u.start_ms ASC
                LIMIT ?
                """,
                (like_pattern, safe_limit),
            ).fetchall()
        return {
            "query": cleaned,
            "limit": safe_limit,
            "hits": [
                {
                    "meeting_id": str(r["meeting_id"]),
                    "meeting_title": str(r["meeting_title"] or ""),
                    "started_at": str(r["started_at"] or ""),
                    "utterance_id": str(r["utterance_id"]),
                    "speaker_name": str(r["speaker_name"] or ""),
                    "start_ms": int(r["start_ms"] or 0),
                    "snippet": self._clip(str(r["body"] or ""), self._SNIPPET_CHARS),
                }
                for r in rows
            ],
        }

    _SNIPPET_CHARS = 400

    def search_kb(self, *, query: str, kb_ids: Any = None, top_k: Any = 5) -> dict[str, Any]:
        """Local BM25 keyword search only (no embedding / vector / network)."""
        if not isinstance(query, str) or not query.strip():
            raise McpToolError("query is required")
        safe_top_k = self._clamp(top_k, default=5, low=1, high=MCP_MAX_TOP_K)
        filter_ids: list[str] | None = None
        if isinstance(kb_ids, (list, tuple)):
            filter_ids = [str(k) for k in kb_ids if isinstance(k, str) and k.strip()]
        elif isinstance(kb_ids, str) and kb_ids.strip():
            filter_ids = [x.strip() for x in kb_ids.split(",") if x.strip()]

        with self._connect() as conn:
            kb_rows = conn.execute(
                "SELECT id FROM knowledge_bases WHERE enabled = 1 ORDER BY id"
            ).fetchall()
            enabled_ids = [str(r["id"]) for r in kb_rows]
            target_ids = (
                [k for k in filter_ids if k in set(enabled_ids)] if filter_ids else enabled_ids
            )
            if not target_ids:
                return {"query": query.strip(), "top_k": safe_top_k, "is_mock": True, "hits": []}
            placeholders = ", ".join("?" for _ in target_ids)
            rows = conn.execute(
                f"""
                SELECT
                    c.id AS chunk_id, c.doc_id, c.kb_id, d.filename AS doc_name,
                    d.version, c.heading_path, c.content, c.chunk_index, c.char_count
                FROM kb_chunks c
                INNER JOIN kb_documents d ON d.id = c.doc_id
                WHERE c.kb_id IN ({placeholders})
                  AND d.enabled = 1
                  AND d.status = 'ready'
                ORDER BY c.kb_id ASC, c.doc_id ASC, c.chunk_index ASC
                """,
                tuple(target_ids),
            ).fetchall()

        candidates = [
            SearchCandidateChunk(
                chunk_id=str(r["chunk_id"]),
                doc_id=str(r["doc_id"]),
                kb_id=str(r["kb_id"]),
                doc_name=str(r["doc_name"] or ""),
                version=str(r["version"] or ""),
                heading_path=str(r["heading_path"] or ""),
                content=str(r["content"] or ""),
                chunk_index=int(r["chunk_index"] or 0),
                char_count=int(r["char_count"] or 0),
            )
            for r in rows
        ]
        by_id = {c.chunk_id: c for c in candidates}
        ranked = bm25_rank(query.strip(), candidates, top_n=safe_top_k)

        hits: list[dict[str, Any]] = []
        for chunk_id, score in ranked:
            cand = by_id.get(chunk_id)
            if cand is None:
                continue
            hits.append(
                {
                    "chunk_id": cand.chunk_id,
                    "doc_id": cand.doc_id,
                    "kb_id": cand.kb_id,
                    "doc_name": cand.doc_name,
                    "version": cand.version,
                    "heading_path": cand.heading_path,
                    "content": self._clip(cand.content),
                    "bm25_score": round(float(score), 4),
                }
            )
        return {"query": query.strip(), "top_k": safe_top_k, "is_mock": True, "hits": hits}

    def list_terms(self, *, kb_id: str | None = None) -> dict[str, Any]:
        with self._connect() as conn:
            if kb_id:
                rows = conn.execute(
                    """
                    SELECT t.kb_id, t.term, t.definition
                    FROM kb_terms t JOIN knowledge_bases b ON b.id = t.kb_id
                    WHERE t.kb_id = ? AND b.enabled = 1 ORDER BY t.term
                    """,
                    (kb_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT t.kb_id, t.term, t.definition
                    FROM kb_terms t JOIN knowledge_bases b ON b.id = t.kb_id
                    WHERE b.enabled = 1 ORDER BY t.kb_id, t.term
                    """
                ).fetchall()
        return {
            "kb_id": kb_id,
            "items": [
                {"kb_id": str(r["kb_id"]), "term": str(r["term"]), "definition": str(r["definition"] or "")}
                for r in rows
            ],
        }

    def get_usage(self, *, range: str = "all") -> dict[str, Any]:
        valid = {"all", "30d", "7d"}
        rng = range if isinstance(range, str) and range in valid else "all"

        # Apply the same local-calendar window as `compute_usage_window` (7d / 30d / all):
        # `[start_iso, end_iso)` in UTC.  `all` has no lower bound.
        from app.domain.v1enh.usage import compute_usage_window

        start_iso, end_iso, _dates = compute_usage_window(range_key=rng, tz_offset_minutes=0)
        where_parts: list[str] = ["created_at < ?"]
        params: list[Any] = [end_iso]
        if start_iso is not None:
            where_parts.insert(0, "created_at >= ?")
            params.insert(0, start_iso)
        where_sql = " AND ".join(where_parts)

        with self._connect() as conn:
            row = conn.execute(
                f"""
                SELECT COUNT(*) AS total_records,
                       COALESCE(SUM(CASE WHEN kind = 'asr' THEN audio_ms ELSE 0 END), 0) AS asr_ms,
                       COALESCE(SUM(CASE WHEN kind = 'llm' THEN input_tokens ELSE 0 END), 0) AS llm_in,
                       COALESCE(SUM(CASE WHEN kind = 'llm' THEN output_tokens ELSE 0 END), 0) AS llm_out,
                       COALESCE(SUM(CASE WHEN kind = 'embedding' THEN input_tokens + output_tokens ELSE 0 END), 0) AS emb_tok,
                       COALESCE(SUM(CASE WHEN is_mock = 0 THEN estimated_cost_cny ELSE 0.0 END), 0.0) AS cost_cny
                FROM usage_records
                WHERE {where_sql}
                """,
                tuple(params),
            ).fetchone()
            by_provider = conn.execute(
                f"""
                SELECT kind, provider, model,
                       COUNT(*) AS records,
                       COALESCE(SUM(audio_ms), 0) AS audio_ms,
                       COALESCE(SUM(input_tokens), 0) AS input_tokens,
                       COALESCE(SUM(output_tokens), 0) AS output_tokens,
                       COALESCE(SUM(estimated_cost_cny), 0.0) AS estimated_cost_cny
                FROM usage_records
                WHERE {where_sql}
                GROUP BY kind, provider, model
                ORDER BY kind, provider, model
                """,
                tuple(params),
            ).fetchall()
            by_day = conn.execute(
                f"""
                SELECT substr(created_at, 1, 10) AS day,
                       COALESCE(SUM(estimated_cost_cny), 0.0) AS estimated_cost_cny,
                       COUNT(*) AS records
                FROM usage_records
                WHERE {where_sql}
                GROUP BY day ORDER BY day
                """,
                tuple(params),
            ).fetchall()
        return {
            "range": rng,
            "window": {"start_iso": start_iso, "end_iso": end_iso},
            "totals": {
                "records": int(row["total_records"] or 0),
                "asr_ms": int(row["asr_ms"] or 0),
                "llm_input_tokens": int(row["llm_in"] or 0),
                "llm_output_tokens": int(row["llm_out"] or 0),
                "embedding_tokens": int(row["emb_tok"] or 0),
                "estimated_cost_cny": float(row["cost_cny"] or 0.0),
            },
            "by_provider": [
                {
                    "kind": str(r["kind"]),
                    "provider": str(r["provider"]),
                    "model": str(r["model"] or ""),
                    "records": int(r["records"] or 0),
                    "audio_ms": int(r["audio_ms"] or 0),
                    "input_tokens": int(r["input_tokens"] or 0),
                    "output_tokens": int(r["output_tokens"] or 0),
                    "estimated_cost_cny": float(r["estimated_cost_cny"] or 0.0),
                }
                for r in by_provider
            ],
            "by_day": [
                {
                    "day": str(r["day"]),
                    "records": int(r["records"] or 0),
                    "estimated_cost_cny": float(r["estimated_cost_cny"] or 0.0),
                }
                for r in by_day
            ],
        }

    # ------------------------------------------------------------------ dispatch
    def dispatch(self, name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        args = arguments or {}
        handlers: dict[str, Callable[..., dict[str, Any]]] = {
            "list_meetings": self.list_meetings,
            "get_meeting": self.get_meeting,
            "get_transcript": self.get_transcript,
            "get_summary": self.get_summary,
            "search_meetings": self.search_meetings,
            "search_kb": self.search_kb,
            "list_terms": self.list_terms,
            "get_usage": self.get_usage,
        }
        handler = handlers.get(name)
        if handler is None:
            raise McpToolError(f"unknown tool: {name}")
        try:
            return handler(**args)
        except TypeError as exc:  # unexpected / missing kwargs
            raise McpToolError(f"invalid arguments for {name}: {exc}") from exc
