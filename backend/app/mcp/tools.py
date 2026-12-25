"""The 8 read-only MCP tools for Meeting Copilot (CCR-013 / 22 号裁决).

Every tool opens the SQLite database through a dedicated **read-only** connection
(`mode=ro` URI + `PRAGMA query_only=ON`); a write statement on it raises
`sqlite3.OperationalError`.  Nothing here touches the network, secrets or the forbidden
tables listed in `MCP_FORBIDDEN_TABLES`.
"""

from __future__ import annotations

import json
import sqlite3
import urllib.parse
from contextlib import contextmanager
from dataclasses import dataclass, field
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

# Tool names (必须与 CCR-013 §3 表一致; 保持默认 8 工具常量不变).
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

# Wave 22 / CCR-025 (24 号裁决): conditional 9th read-only tool.
# Unique code-level build gate: MUST default to False and MUST NOT support any env override.
MCP_ACTION_ITEMS_BUILD_ENABLED: bool = False
MCP_ACTION_ITEMS_TOOL_NAME = "list_action_items"
MCP_ACTION_ITEMS_DEFAULT_LIMIT = 20
MCP_ACTION_ITEMS_MAX_LIMIT = 100
MCP_ACTION_ITEMS_MAX_OFFSET = 2147483647
_ACTION_ITEM_ALLOWED_STATUSES = frozenset({"open", "done", "cancelled", "all"})
_ACTION_ITEM_ROW_STATUSES = frozenset({"open", "done", "cancelled"})
_ACTION_ITEM_PRIORITIES = frozenset({"high", "medium", "low"})
_ACTION_ITEM_ORIGINS = frozenset({"ai", "manual"})
_ACTION_ITEM_EVIDENCE = frozenset({"verified", "unverified"})
_ACTION_ITEM_ALLOWED_ARGS = frozenset({"meeting_id", "status", "owner", "limit", "offset"})
_ACTION_ITEM_REQUIRED_TABLES = (
    "meetings",
    "summaries",
    "action_items",
    "action_item_requests",
    "action_item_suppressions",
)
_ACTION_ITEM_EXPECTED_COL_SPECS: dict[str, dict[str, tuple[str, int, int]]] = {
    "summaries": {
        "template_id": ("TEXT", 1, 0),
        "revision": ("INTEGER", 1, 0),
    },
    "meetings": {
        "id": ("TEXT", 0, 1),
        "status": ("TEXT", 1, 0),
        "source_mode": ("TEXT", 1, 0),
        "action_revision": ("INTEGER", 1, 0),
    },
    "action_items": {
        "id": ("TEXT", 1, 1),
        "meeting_id": ("TEXT", 1, 0),
        "title": ("TEXT", 1, 0),
        "owner_speaker_id": ("TEXT", 0, 0),
        "owner_name": ("TEXT", 1, 0),
        "due_text": ("TEXT", 1, 0),
        "priority": ("TEXT", 1, 0),
        "status": ("TEXT", 1, 0),
        "source_utterance_id": ("TEXT", 0, 0),
        "source_start_ms": ("INTEGER", 0, 0),
        "evidence_quote": ("TEXT", 1, 0),
        "evidence_status": ("TEXT", 1, 0),
        "origin": ("TEXT", 1, 0),
        "edited_by_user": ("INTEGER", 1, 0),
        "model": ("TEXT", 1, 0),
        "provider": ("TEXT", 1, 0),
        "is_mock": ("INTEGER", 1, 0),
        "identity_key": ("TEXT", 0, 0),
        "created_at": ("TEXT", 1, 0),
        "updated_at": ("TEXT", 1, 0),
    },
    "action_item_requests": {
        "meeting_id": ("TEXT", 1, 1),
        "request_id": ("TEXT", 1, 2),
        "operation": ("TEXT", 1, 0),
        "run_id": ("TEXT", 1, 0),
        "request_digest": ("TEXT", 1, 0),
        "state": ("TEXT", 1, 0),
        "owner_instance_id": ("TEXT", 1, 0),
        "created_at_ms": ("INTEGER", 1, 0),
        "lease_expires_at_ms": ("INTEGER", 1, 0),
    },
    "action_item_suppressions": {
        "meeting_id": ("TEXT", 1, 1),
        "identity_key": ("TEXT", 1, 2),
    },
}
_ACTION_ITEM_EXPECTED_INDEXES: dict[str, tuple[str, int]] = {
    "idx_action_items_meeting_status": ("action_items", 0),
    "idx_action_items_status_updated": ("action_items", 0),
    "idx_action_items_owner": ("action_items", 0),
    "idx_action_items_source": ("action_items", 0),
    "idx_action_items_identity": ("action_items", 1),
    "idx_action_item_requests_run": ("action_item_requests", 0),
    "idx_action_item_requests_active_extract": ("action_item_requests", 1),
}


def serialize_mcp_json(payload: Any) -> str:
    """Single compact JSON serializer shared by paging budget checks and server framing."""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class McpToolError(ValueError):
    """A caller-visible tool error (bad arguments / missing row / -32602)."""


class McpInternalError(RuntimeError):
    """Fixed safe internal error (-32603) that never echoes SQL, paths, or caller input."""


def build_readonly_uri(db_path: Path) -> str:
    """Build a safe SQLite `file:` read-only URI percent-encoding `?`, `#`, `%`, etc."""
    encoded_path = urllib.parse.quote(db_path.resolve().as_posix(), safe="/:")
    return f"file:{encoded_path}?mode=ro"


def open_readonly(db_path: Path, *, isolation_level: str | None = "") -> sqlite3.Connection:
    """Open `db_path` read-only; any write on the connection fails.

    Percent-encodes `?`, `#`, `%` (and other reserved URI chars) before building the
    `file:<encoded>?mode=ro` URI, and enforces `PRAGMA query_only=ON`.
    """
    uri = build_readonly_uri(db_path)
    conn = sqlite3.connect(uri, uri=True, timeout=5.0, isolation_level=isolation_level)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON;")
        row = conn.execute("PRAGMA query_only;").fetchone()
        if row is None or int(row[0]) != 1:
            raise McpInternalError("read-only mode could not be verified")
    except Exception:
        conn.close()
        raise
    return conn


def _verify_schema_v8_readonly(conn: sqlite3.Connection) -> bool:
    """Validate Schema v8 metadata ONLY (never reads auxiliary table contents)."""
    mig_tbl = conn.execute(
        "SELECT type FROM sqlite_master WHERE name = 'schema_migrations'"
    ).fetchone()
    if mig_tbl is None or str(mig_tbl["type"]) != "table":
        return False

    ver_row = conn.execute(
        "SELECT MAX(version) AS max_ver, SUM(CASE WHEN version = 8 THEN 1 ELSE 0 END) AS has_v8 "
        "FROM schema_migrations"
    ).fetchone()
    if ver_row is None or ver_row["max_ver"] is None:
        return False
    if int(ver_row["max_ver"]) != 8 or int(ver_row["has_v8"] or 0) != 1:
        return False

    for table in _ACTION_ITEM_REQUIRED_TABLES:
        row = conn.execute(
            "SELECT type FROM sqlite_master WHERE name = ?",
            (table,),
        ).fetchone()
        if row is None or str(row["type"]) != "table":
            return False

    for table, specs in _ACTION_ITEM_EXPECTED_COL_SPECS.items():
        actual_info = {
            str(r["name"]): (str(r["type"]).upper(), int(r["notnull"]), int(r["pk"]))
            for r in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for col_name, exp in specs.items():
            if actual_info.get(col_name) != exp:
                return False

    for idx_name, (tbl, exp_unique) in _ACTION_ITEM_EXPECTED_INDEXES.items():
        idx_row = conn.execute(
            "SELECT tbl_name FROM sqlite_master WHERE type = 'index' AND name = ?",
            (idx_name,),
        ).fetchone()
        if idx_row is None or str(idx_row["tbl_name"]) != tbl:
            return False
        idx_list = {
            str(r["name"]): int(r["unique"])
            for r in conn.execute(f"PRAGMA index_list({tbl})").fetchall()
        }
        if idx_list.get(idx_name) != exp_unique:
            return False

    return True


def _strict_int_arg(value: Any, *, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise McpToolError(f"invalid {name} for list_action_items")
    if value < low or value > high:
        raise McpToolError(f"invalid {name} for list_action_items")
    return value


def _validate_action_items_args(raw_arguments: Any) -> tuple[str | None, str, str | None, int, int]:
    """Validate raw `arguments` strictly (CCR-025 §3: explicit null MUST be rejected)."""
    if not isinstance(raw_arguments, dict):
        raise McpToolError("invalid arguments for list_action_items")
    args = raw_arguments

    if any(not isinstance(k, str) or k not in _ACTION_ITEM_ALLOWED_ARGS for k in args.keys()):
        raise McpToolError("invalid arguments for list_action_items")

    meeting_id: str | None = None
    if "meeting_id" in args:
        raw_mid = args["meeting_id"]
        if not isinstance(raw_mid, str):
            raise McpToolError("invalid meeting_id for list_action_items")
        cleaned_mid = raw_mid.strip()
        if not cleaned_mid or len(cleaned_mid) > 128:
            raise McpToolError("invalid meeting_id for list_action_items")
        meeting_id = cleaned_mid

    status_filter = "open"
    if "status" in args:
        raw_status = args["status"]
        if not isinstance(raw_status, str) or raw_status not in _ACTION_ITEM_ALLOWED_STATUSES:
            raise McpToolError("invalid status for list_action_items")
        status_filter = raw_status

    owner: str | None = None
    if "owner" in args:
        raw_owner = args["owner"]
        if not isinstance(raw_owner, str):
            raise McpToolError("invalid owner for list_action_items")
        cleaned_owner = raw_owner.strip()
        if not cleaned_owner or len(cleaned_owner) > 120:
            raise McpToolError("invalid owner for list_action_items")
        owner = cleaned_owner

    limit = (
        _strict_int_arg(
            args["limit"],
            name="limit",
            low=1,
            high=MCP_ACTION_ITEMS_MAX_LIMIT,
        )
        if "limit" in args
        else MCP_ACTION_ITEMS_DEFAULT_LIMIT
    )
    offset = (
        _strict_int_arg(
            args["offset"],
            name="offset",
            low=0,
            high=MCP_ACTION_ITEMS_MAX_OFFSET,
        )
        if "offset" in args
        else 0
    )
    return meeting_id, status_filter, owner, limit, offset


@dataclass
class McpToolbox:
    """Read-only tool implementations bound to one SQLite database path."""

    db_path: Path
    enable_action_items: bool = False
    action_items_build_enabled: bool | None = None
    _action_items_revoked: bool = field(default=False, init=False, repr=False)
    _action_items_gate: bool = field(default=False, init=False, repr=False)

    def __post_init__(self) -> None:
        build_enabled = (
            MCP_ACTION_ITEMS_BUILD_ENABLED
            if self.action_items_build_enabled is None
            else bool(self.action_items_build_enabled)
        )
        self._action_items_gate = bool(build_enabled and self.enable_action_items)
        if self._action_items_gate:
            # Startup probe: fail closed & permanently revoke on this instance if DB is not valid v8.
            if not self._probe_action_items_schema():
                self._action_items_revoked = True

    def _probe_action_items_schema(self) -> bool:
        try:
            conn = open_readonly(self.db_path, isolation_level=None)
        except Exception:
            return False
        try:
            conn.execute("BEGIN")
            return _verify_schema_v8_readonly(conn)
        except Exception:
            return False
        finally:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            conn.close()

    def is_action_items_enabled(self) -> bool:
        """Unified gate check shared by tools/list, tools/call, and dispatch."""
        if not self._action_items_gate or self._action_items_revoked:
            return False
        if not self._probe_action_items_schema():
            self._action_items_revoked = True
            return False
        return True

    def active_tool_names(self) -> tuple[str, ...]:
        if self.is_action_items_enabled():
            return (*TOOL_NAMES, MCP_ACTION_ITEMS_TOOL_NAME)
        return TOOL_NAMES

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

    def list_action_items(self, raw_arguments: Any = None) -> dict[str, Any]:
        """Conditional 9th read-only tool (CCR-025 / 24 号裁决).

        Runs schema v8 verification and the fixed-column SELECT inside ONE read-only
        `isolation_level=None` transaction snapshot (`BEGIN` / `finally: ROLLBACK`).
        All unexpected exceptions are mapped to fixed safe errors with zero echo.
        """
        if not self._action_items_gate or self._action_items_revoked:
            raise McpToolError(f"unknown tool: {MCP_ACTION_ITEMS_TOOL_NAME}")

        meeting_id, status_filter, owner, limit, offset = _validate_action_items_args(raw_arguments)

        conn: sqlite3.Connection | None = None
        try:
            conn = open_readonly(self.db_path, isolation_level=None)
            conn.execute("BEGIN")
            if not _verify_schema_v8_readonly(conn):
                self._action_items_revoked = True
                raise McpToolError(f"unknown tool: {MCP_ACTION_ITEMS_TOOL_NAME}")

            where_parts = [
                "m.status = 'ended'",
                "m.source_mode = 'live'",
                "a.is_mock = 0",
            ]
            params: list[Any] = []
            if meeting_id is not None:
                where_parts.append("a.meeting_id = ?")
                params.append(meeting_id)
            if status_filter != "all":
                where_parts.append("a.status = ?")
                params.append(status_filter)
            if owner is not None:
                where_parts.append("a.owner_name = ?")
                params.append(owner)
            where_sql = " AND ".join(where_parts)
            params.extend((limit + 1, offset))

            rows = conn.execute(
                f"""
                SELECT
                    a.meeting_id, a.title, a.owner_name, a.due_text,
                    a.priority, a.status, a.origin, a.evidence_status,
                    m.source_mode, a.is_mock
                FROM action_items a
                INNER JOIN meetings m ON m.id = a.meeting_id
                WHERE {where_sql}
                ORDER BY a.updated_at DESC, a.id ASC
                LIMIT ? OFFSET ?
                """,
                tuple(params),
            ).fetchall()
        except McpToolError:
            raise
        except McpInternalError:
            raise
        except Exception:
            self._action_items_revoked = True
            raise McpInternalError("action items query failed") from None
        finally:
            if conn is not None:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                try:
                    conn.close()
                except Exception:
                    pass

        has_more_from_db = len(rows) > limit
        candidates = rows[:limit]
        formatted_items: list[dict[str, Any]] = []
        for r in candidates:
            mid_val = r["meeting_id"]
            title_val = r["title"]
            owner_val = r["owner_name"]
            due_val = r["due_text"]
            prio_val = r["priority"]
            st_val = r["status"]
            orig_val = r["origin"]
            ev_val = r["evidence_status"]
            src_val = r["source_mode"]
            mock_val = r["is_mock"]
            if (
                not isinstance(mid_val, str)
                or not mid_val
                or not isinstance(title_val, str)
                or not isinstance(owner_val, str)
                or not isinstance(due_val, str)
                or prio_val not in _ACTION_ITEM_PRIORITIES
                or st_val not in _ACTION_ITEM_ROW_STATUSES
                or orig_val not in _ACTION_ITEM_ORIGINS
                or ev_val not in _ACTION_ITEM_EVIDENCE
                or src_val != "live"
                or mock_val != 0
                or isinstance(mock_val, bool)
            ):
                raise McpInternalError("action items data integrity error")
            formatted_items.append(
                {
                    "meeting_id": mid_val,
                    "title": title_val,
                    "owner_name": owner_val,
                    "due_text": due_val,
                    "priority": prio_val,
                    "status": st_val,
                    "origin": orig_val,
                    "evidence_status": ev_val,
                    "source_mode": "live",
                    "is_mock": False,
                }
            )

        if not formatted_items:
            payload: dict[str, Any] = {"items": [], "has_more": False, "next_offset": None}
            if len(serialize_mcp_json(payload)) > MCP_MAX_CONTENT_CHARS:
                raise McpInternalError("action items page exceeds size limit")
            return payload

        # Shrink by whole items until the shared compact JSON fits within 4,000 Unicode chars.
        count = len(formatted_items)
        while count > 0:
            page_items = formatted_items[:count]
            has_more = has_more_from_db or (count < len(formatted_items))
            if has_more:
                next_off = offset + count
                if next_off > MCP_ACTION_ITEMS_MAX_OFFSET or next_off <= offset:
                    raise McpInternalError("action items cursor overflow")
            else:
                next_off = None
            candidate_payload: dict[str, Any] = {
                "items": page_items,
                "has_more": has_more,
                "next_offset": next_off,
            }
            if len(serialize_mcp_json(candidate_payload)) <= MCP_MAX_CONTENT_CHARS:
                return candidate_payload
            count -= 1

        # Single item still exceeds 4,000 chars -> fail explicitly with -32603 (never truncate JSON).
        raise McpInternalError("action items page exceeds size limit")

    # ------------------------------------------------------------------ dispatch
    def dispatch(self, name: str, arguments: Any) -> dict[str, Any]:
        if name == MCP_ACTION_ITEMS_TOOL_NAME:
            return self.list_action_items(arguments)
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
