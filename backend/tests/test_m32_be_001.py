"""Comprehensive tests for Wave 32 Batch II `M32-BE-001` (handoff backend & single-use permits).

Covers `W32-03-01..04`:
- `W32-03-01`: Forced `WAITING_INPUT` (`allow_direct_done=False`), HTTP `pause_id` replay `409/404`,
  4-node LangGraph `HandoffGraphSession` (`InMemorySaver`, <=16 steps, zero text/digest/receipt
  in checkpoints, fail-closed `503` if `langgraph` absent), `HandoffReceiptStore` (`TTL=10s`
  monotonic clock, atomic single-use `consume_permit`, max 1 active permit/session, cross-session/
  task/generation/digest rejection, expiry, `close()` / restart invalidation, `shutdown()` race safety).
- `W32-03-02`: 17-field `w32.1` `/capabilities`, `w32.1` canonical digest (`draft_version` v3<->v4
  in digest, 7-tuple `meeting_proj`, `+08:00` vs `Z`, `speaker_name` invariance, sentinel 0 reads),
  shared single-lock `AgentTaskRunner` quota, `DONE`後 `cancel_task`/`release_task`/删会 `on_delete(mid)`
  permit revocation (without premature purge revocation on `DONE`).
- `W32-03-03`: `guards.py` (`FORBIDDEN_HANDOFF_KEYS` + credential patterns, positive `doc_sk-20261230_v4_chunk01`
  preserved, empty `details: {}` & zero echo), `agent_schemas.py` (`preview_digest` rejected on non-handoff,
  anti-trust contradictions, `pending` all-empty refs exception), `preview_digest` mismatch `409`,
  `reselect`/`cancel` 0-reread `CANCELLED`, and J4 zero DB writes.
- `W32-03-04`: Default fail-closed build flags, pre-parse `404` gate on unenabled builds, J4 mutual
  exclusion (`ConfigError`), lazy-import isolation, and `meeting_copilot_backend.spec` 5-part AST checks.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import logging
import os
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.agent import (
    W32_HANDOFF_BUILD_DEFAULT,
    is_w28_agent_build,
    is_w29_audit_build,
    is_w30_lineage_build,
    is_w31_validation_build,
    is_w32_handoff_build,
)
from app.agent.dependencies import SelectionDependencyTracker
from app.agent.guards import (
    FORBIDDEN_HANDOFF_KEYS,
    FORBIDDEN_VALIDATION_KEYS,
    guard_handoff_value,
)
from app.agent.receipts import HandoffReceiptStore
from app.agent.registry import (
    CAPABILITIES_PAYLOAD,
    HANDOFF_MAX_ITEMS,
    HANDOFF_PERMIT_TTL_SEC,
    SUPPORTED_KINDS_W32,
    W29_CAPABILITIES_PAYLOAD,
    W30_CAPABILITIES_PAYLOAD,
    W31_CAPABILITIES_PAYLOAD,
    W32_CAPABILITIES_PAYLOAD,
    assemble_agent_registry,
    get_capabilities_payload,
    get_registered_entry,
)
from app.agent.runner import AgentTaskRunner
from app.agent.scope import (
    CANONICAL_VERSION,
    HANDOFF_ALLOWED_DRAFT_VERSIONS,
    HANDOFF_CANONICAL_VERSION,
    ReadOnlyHandoffScopeAdapter,
    canonical_handoff_digest,
    compute_canonical_digest,
    validate_handoff_scope_ref,
)
from app.agent.state import (
    AgentError,
    AgentErrorCode,
    AuditDocCitationRef,
    AuditDocRef,
    CandidateRef,
    HandoffCandidateSpec,
    HandoffScopeRef,
    PrepareScopeRef,
    TaskState,
)
from app.agent.tasks.handoff import (
    SECTION_ACCEPTANCE,
    SECTION_GOAL,
    SECTION_PENDING,
    SECTION_RULE,
    HandoffGraphSession,
    classify_handoff_items,
    create_handoff_graph,
    probe_handoff_runtime,
)
from app.api.agent_schemas import (
    parse_audit_candidates_payload,
    parse_audit_resume_payload,
    parse_candidates_payload,
    parse_create_payload,
    parse_handoff_candidates_payload,
    parse_handoff_resume_payload,
    parse_lineage_candidates_payload,
    parse_lineage_resume_payload,
    parse_resume_payload,
    parse_validation_candidates_payload,
    parse_validation_resume_payload,
)
from app.api.routes_agent import AgentRoutesMiddleware
from app.core.config import ConfigError, RuntimeConfig

FIXED_NOW = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
TOKEN = "test-token-w32-" + "a" * 32
SESS_A = "a" * 32
SESS_B = "b" * 32
SESS_C = "c" * 32
REQ_1 = "1" * 32
REQ_2 = "2" * 32
REQ_3 = "3" * 32
REQ_4 = "4" * 32
REQ_5 = "5" * 32
DIGEST_1 = "d" * 64
DIGEST_2 = "e" * 64
SPEC_PATH = Path(__file__).resolve().parent.parent / "meeting_copilot_backend.spec"
REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"


@dataclass
class FakeKB:
    id: str
    name: str
    enabled: bool = True
    is_mock: bool = False


@dataclass
class FakeDocMeta:
    id: str
    kb_id: str
    version: str
    chunk_count: int = 1
    enabled: bool = True
    status: str = "ready"
    is_mock: bool = False


@dataclass
class FakeChunk:
    chunk_id: str
    heading_path: str
    content: str


@dataclass
class FakeDocDetail:
    kb_id: str
    document: FakeDocMeta
    chunks: list[FakeChunk]


@dataclass
class FakeMeeting:
    id: str
    title: str | None
    status: str = "ended"
    source_mode: str = "live"
    is_mock: bool = False
    started_at: str = "2026-12-28T06:00:00Z"
    ended_at: str = "2026-12-28T06:26:00Z"
    utterance_count: int = 1


@dataclass
class FakeUtterance:
    utterance_id: str
    meeting_id: str
    speaker_id: str
    speaker_name: str
    channel: str
    start_ms: int
    end_ms: int
    text: str
    is_mock: bool = False


class _FakeClock:
    def __init__(self, start_s: float = 100.0) -> None:
        self.now_s = start_s

    def __call__(self) -> float:
        return self.now_s

    def advance(self, delta_s: float) -> None:
        self.now_s += delta_s


class FakePrepareGraph:
    def __init__(self, generation: int) -> None:
        self.generation = generation
        self.closed = False

    async def start(
        self, *, slots: tuple[int, ...], generation: int
    ) -> tuple[str, tuple[int, ...], int]:
        if not slots:
            return ("DONE", (), 2)
        return ("WAITING_INPUT", slots, 2)

    async def resume(
        self, *, selected_slots: tuple[int, ...], action: str
    ) -> tuple[str, tuple[int, ...], int]:
        return ("DONE", selected_slots, 3)

    async def aclose(self) -> bool:
        self.closed = True
        return True


class FakeValidationGraph:
    def __init__(self, generation: int) -> None:
        self.generation = generation
        self.closed = False

    async def start(
        self, *, slots: tuple[int, ...], generation: int, **_kwargs: Any
    ) -> tuple[str, tuple[int, ...], int]:
        return ("WAITING_INPUT", slots, 2)

    async def resume(
        self, *, selected_slots: tuple[int, ...], action: str
    ) -> tuple[str, tuple[int, ...], int]:
        if action == "keep_pending":
            return ("DONE", (1,), 4)
        return ("CANCELLED", (), 4)

    async def aclose(self) -> bool:
        self.closed = True
        return True


class FakeHandoffGraph:
    def __init__(self, generation: int) -> None:
        self.generation = generation
        self.closed = False
        self.started = False
        self.resumed = False
        self.resume_actions: list[str] = []

    async def start(
        self,
        *,
        slots: tuple[int, ...],
        generation: int,
        section_codes: tuple[int, ...],
        verified_flags: tuple[bool, ...],
        user_edited_flags: tuple[bool, ...],
        has_gap_flags: tuple[bool, ...],
        has_ref_flags: tuple[bool, ...],
    ) -> tuple[str, tuple[int, ...], int]:
        self.started = True
        return ("WAITING_INPUT", slots, 2)

    async def resume(
        self, *, selected_slots: tuple[int, ...], action: str
    ) -> tuple[str, tuple[int, ...], int]:
        self.resumed = True
        self.resume_actions.append(action)
        if action == "issue_copy_permit":
            return ("DONE", (), 4)
        return ("CANCELLED", (), 4)

    async def aclose(self) -> bool:
        self.closed = True
        return True


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _make_fixture(
    *, tz_plus8: bool = False
) -> tuple[
    dict[str, FakeKB],
    dict[str, list[FakeDocMeta]],
    dict[str, FakeDocDetail],
    dict[str, FakeMeeting],
    dict[str, list[FakeUtterance]],
]:
    if tz_plus8:
        t_s, t_e = "2026-12-28T14:00:00+08:00", "2026-12-28T14:26:00+08:00"
    else:
        t_s, t_e = "2026-12-28T06:00:00Z", "2026-12-28T06:26:00Z"

    kbs = {"kb_w32": FakeKB("kb_w32", "订单超时知识库")}
    doc_v1 = FakeDocMeta("doc_v1", "kb_w32", "v1", chunk_count=1)
    doc_v4 = FakeDocMeta("doc_sk-20261230_v4", "kb_w32", "v4", chunk_count=1)
    doc_sentinel = FakeDocMeta("doc_sentinel", "kb_w32", "v99", chunk_count=1)
    docs = {"kb_w32": [doc_v1, doc_v4, doc_sentinel]}
    details = {
        "doc_v1": FakeDocDetail(
            "kb_w32",
            doc_v1,
            [FakeChunk("chk_old_1", "1.1", "普通订单 30 分钟未付款自动关闭")],
        ),
        "doc_sk-20261230_v4": FakeDocDetail(
            "kb_w32",
            doc_v4,
            [
                FakeChunk(
                    "doc_sk-20261230_v4_chunk01",
                    "1.2",
                    "秒杀订单 15 分钟未付款且查询未付则关单并释放库存",
                )
            ],
        ),
        "doc_sentinel": FakeDocDetail(
            "kb_w32",
            doc_sentinel,
            [FakeChunk("chk_sent_1", "9.9", "SENTINEL_UNSELECTED_DOC_BODY_W32")],
        ),
    }
    meetings = {
        "mtg_28": FakeMeeting(
            "mtg_28",
            "v4 评审主会",
            started_at=t_s,
            ended_at=t_e,
            utterance_count=2,
        ),
    }
    utterances = {
        "mtg_28": [
            FakeUtterance(
                "utt_1",
                "mtg_28",
                "spk_1",
                "张三",
                "loopback",
                1000,
                3200,
                "秒杀 15 分钟未付款前必须先查支付状态",
            ),
            FakeUtterance(
                "utt_2",
                "mtg_28",
                "spk_2",
                "李四",
                "loopback",
                4000,
                6000,
                "关单成功后再释放库存",
            ),
        ],
    }
    return kbs, docs, details, meetings, utterances


def _compute_fixture_digest(
    kbs: dict[str, FakeKB],
    docs: dict[str, list[FakeDocMeta]],
    details: dict[str, FakeDocDetail],
    meetings: dict[str, FakeMeeting],
    utterances: dict[str, list[FakeUtterance]],
    *,
    kb_id: str = "kb_w32",
    old_doc_id: str = "doc_v1",
    new_doc_id: str = "doc_sk-20261230_v4",
    meeting_id: str = "mtg_28",
    offset: int = 0,
    draft_version: str = "v4",
) -> str:
    d_old = details[old_doc_id]
    d_new = details[new_doc_id]
    old_chunks = sorted(
        [[c.chunk_id, c.heading_path, _sha256(c.content)] for c in d_old.chunks],
        key=lambda x: (x[0], x[1]),
    )
    new_chunks = sorted(
        [[c.chunk_id, c.heading_path, _sha256(c.content)] for c in d_new.chunks],
        key=lambda x: (x[0], x[1]),
    )
    old_proj: list[object] = [old_doc_id, d_old.document.version, old_chunks]
    new_proj: list[object] = [new_doc_id, d_new.document.version, new_chunks]

    mtg = meetings[meeting_id]
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    s_d = datetime.fromisoformat(mtg.started_at).astimezone(timezone.utc) - epoch
    e_d = datetime.fromisoformat(mtg.ended_at).astimezone(timezone.utc) - epoch
    s_ms = ((s_d.days * 86_400 + s_d.seconds) * 1_000) + (s_d.microseconds // 1_000)
    e_ms = ((e_d.days * 86_400 + e_d.seconds) * 1_000) + (e_d.microseconds // 1_000)
    s_iso = (
        datetime.fromtimestamp(s_ms // 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.")
        + f"{s_ms % 1000:03d}Z"
    )
    e_iso = (
        datetime.fromtimestamp(e_ms // 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.")
        + f"{e_ms % 1000:03d}Z"
    )
    utts = utterances[meeting_id]
    rows: list[list[object]] = [
        [i, u.utterance_id, u.speaker_id, u.start_ms, u.end_ms, _sha256(u.text)]
        for i, u in enumerate(utts)
    ]
    meeting_proj: list[object] = [
        meeting_id,
        offset,
        "" if mtg.title is None else mtg.title,
        s_iso,
        e_iso,
        len(rows),
        rows,
    ]
    return canonical_handoff_digest(
        kb_id=kb_id,
        old_doc_proj=old_proj,
        meeting_proj=meeting_proj,
        new_doc_proj=new_proj,
        draft_version=draft_version,
    )


def _handoff_scope(*, draft_version: str = "v4") -> HandoffScopeRef:
    return HandoffScopeRef(
        kb_id="kb_w32",
        old_doc=AuditDocRef("doc_v1", "v1"),
        meeting=PrepareScopeRef("mtg_28", 0),
        new_doc=AuditDocRef("doc_sk-20261230_v4", "v4"),
        draft_version=draft_version,  # type: ignore[arg-type]
    )


def _handoff_scope_json(*, draft_version: str = "v4") -> dict[str, Any]:
    return {
        "kb_id": "kb_w32",
        "old_doc": {"doc_id": "doc_v1", "version": "v1"},
        "meeting": {"meeting_id": "mtg_28", "offset": 0},
        "new_doc": {"doc_id": "doc_sk-20261230_v4", "version": "v4"},
        "draft_version": draft_version,
    }


def _verified_item_json(slot: int = 1) -> dict[str, Any]:
    return {
        "slot": slot,
        "section": "rule",
        "verified": True,
        "user_edited": False,
        "old_refs": [{"doc_id": "doc_v1", "chunk_id": "chk_old_1"}],
        "meeting_refs": [{"row": 0, "utterance_id": "utt_1"}],
        "new_refs": [{"doc_id": "doc_sk-20261230_v4", "chunk_id": "doc_sk-20261230_v4_chunk01"}],
        "gap_codes": [],
    }


def _pending_empty_refs_item_json(slot: int = 1) -> dict[str, Any]:
    return {
        "slot": slot,
        "section": "pending",
        "verified": False,
        "user_edited": True,
        "old_refs": [],
        "meeting_refs": [],
        "new_refs": [],
        "gap_codes": ["unknown_payment_state"],
    }


def _make_adapter(
    kbs: dict[str, FakeKB],
    docs: dict[str, list[FakeDocMeta]],
    details: dict[str, FakeDocDetail],
    meetings: dict[str, FakeMeeting],
    utterances: dict[str, list[FakeUtterance]],
    *,
    now: datetime = FIXED_NOW,
    doc_read_log: list[str] | None = None,
    utt_read_log: list[str] | None = None,
    on_before_second_page: Any | None = None,
) -> ReadOnlyHandoffScopeAdapter:
    list_calls = 0

    def list_kbs() -> tuple[list[FakeKB], int]:
        return list(kbs.values()), len(kbs)

    def list_kb_docs(kb_id: str) -> list[FakeDocMeta]:
        return list(docs.get(kb_id, []))

    def get_doc_detail(doc_id: str) -> FakeDocDetail:
        if doc_read_log is not None:
            doc_read_log.append(doc_id)
        if doc_id not in details:
            err = RuntimeError("not found")
            err.status_code = 404  # type: ignore[attr-defined]
            raise err
        return details[doc_id]

    def list_meetings(limit: int = 50, offset: int = 0) -> tuple[list[FakeMeeting], int]:
        nonlocal list_calls
        list_calls += 1
        if list_calls == 2 and on_before_second_page is not None:
            on_before_second_page()
        items = list(meetings.values())
        return items[offset : offset + limit], len(items)

    def list_utts(mid: str) -> list[FakeUtterance]:
        if utt_read_log is not None:
            utt_read_log.append(mid)
        if mid not in utterances:
            err = RuntimeError("not found")
            err.status_code = 404  # type: ignore[attr-defined]
            raise err
        return list(utterances[mid])

    return ReadOnlyHandoffScopeAdapter(
        list_meetings=list_meetings,
        list_meeting_utterances=list_utts,
        list_knowledge_bases=list_kbs,
        list_kb_documents=list_kb_docs,
        get_document_detail=get_doc_detail,
        utc_now=lambda: now,
    )


def _agent_headers(session_id: str, generation: int | None = None) -> dict[str, str]:
    headers = {
        "X-MC-Token": TOKEN,
        "X-MC-Agent-Session": session_id,
    }
    if generation is not None:
        headers["X-MC-Agent-Generation"] = str(generation)
    return headers


def _make_runtime_config(tmp_path: Path, name: str = "data") -> RuntimeConfig:
    data_dir = tmp_path / name
    data_dir.mkdir(parents=True, exist_ok=True)
    return RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token=TOKEN,
        data_dir=data_dir,
        runtime_profile="development",
        log_file_enabled=False,
    )


def _try_import_create_app() -> Any:
    try:
        from app.main import create_app

        return create_app
    except ModuleNotFoundError as exc:
        pytest.fail(f"app.main import failed unexpectedly: {exc.name}")


def _seed_sqlite_for_j4_audit(app: Any, *, kb_id: str = "kb_w32") -> None:
    app.state.kb_repo.create_kb(
        kb_id=kb_id,
        name="W32 知识库",
        description="synthetic",
        embedding_provider="openai_compat",
        embedding_model="text-embedding-v4",
        embedding_dim=4,
    )
    app.state.kb_repo.save_document_with_chunks(
        doc_id="doc_v1",
        kb_id=kb_id,
        filename="v1.md",
        version="v1",
        file_ext=".md",
        file_size=64,
        file_path="/synthetic/v1.md",
        content_md="旧稿规则",
        status="ready",
        error_message="",
        enabled=True,
        chunks=[("chk_old_1", 0, "1.1", "普通订单 30 分钟未付款自动关闭", 18)],
    )
    app.state.kb_repo.save_document_with_chunks(
        doc_id="doc_sk-20261230_v4",
        kb_id=kb_id,
        filename="v4.md",
        version="v4",
        file_ext=".md",
        file_size=64,
        file_path="/synthetic/v4.md",
        content_md="新稿规则",
        status="ready",
        error_message="",
        enabled=True,
        chunks=[
            (
                "doc_sk-20261230_v4_chunk01",
                0,
                "1.2",
                "秒杀订单 15 分钟未付款且查询未付则关单并释放库存",
                24,
            )
        ],
    )
    with app.state.database.write_transaction() as conn:
        conn.execute(
            """
            INSERT INTO meetings (
                id, title, kb_ids_json, status, source_mode,
                started_at, ended_at, duration_s, created_at
            )
            VALUES (?, ?, '[]', 'ended', 'live', ?, ?, 1560, ?)
            """,
            (
                "mtg_28",
                "v4 评审主会",
                "2026-12-28T06:00:00Z",
                "2026-12-28T06:26:00Z",
                "2026-12-28T06:00:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO speakers (
                id, name, role, color, meeting_id, created_at, updated_at
            )
            VALUES
                ('spk_1', '张三', 'remote', '#0EA5E9', 'mtg_28', '2026-12-28T06:00:00Z', '2026-12-28T06:00:00Z'),
                ('spk_2', '李四', 'remote', '#0EA5E9', 'mtg_28', '2026-12-28T06:00:00Z', '2026-12-28T06:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO utterances (
                id, meeting_id, speaker_id, channel, text, start_ms, end_ms, created_at
            )
            VALUES
                ('utt_1', 'mtg_28', 'spk_1', 'loopback', '秒杀 15 分钟未付款前必须先查支付状态', 1000, 3200, '2026-12-28T06:00:00Z'),
                ('utt_2', 'mtg_28', 'spk_2', 'loopback', '关单成功后再释放库存', 4000, 6000, '2026-12-28T06:00:00Z')
            """
        )


def _snapshot_sqlite_tables(db_path: Path) -> dict[str, list[tuple[Any, ...]]]:
    conn = sqlite3.connect(str(db_path))
    try:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        return {t: conn.execute(f"SELECT * FROM {t}").fetchall() for t in tables}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# W32-03-04 & W32-03-02: Default fail-closed flags, 17-field capabilities, lazy import
# ---------------------------------------------------------------------------


def test_w32_03_02_and_04_capabilities_17_fields_registry_and_lazy_isolation(
    tmp_path: Path,
) -> None:
    assert W32_HANDOFF_BUILD_DEFAULT is False
    assert is_w28_agent_build() is False
    assert is_w29_audit_build() is False
    assert is_w30_lineage_build() is False
    assert is_w31_validation_build() is False
    assert is_w32_handoff_build() is False

    assert HANDOFF_MAX_ITEMS == 64
    assert HANDOFF_PERMIT_TTL_SEC == 10
    assert len(W32_CAPABILITIES_PAYLOAD) == 17
    assert W32_CAPABILITIES_PAYLOAD == {
        "version": "w32.1",
        "prepare": True,
        "watch": True,
        "max_topics": 6,
        "audit": True,
        "audit_max_clauses": 120,
        "audit_max_weak_clues": 3,
        "lineage": True,
        "coach": True,
        "lineage_max_meetings": 8,
        "lineage_max_slots": 64,
        "checks": True,
        "impact": True,
        "validation_max_cases": 64,
        "handoff": True,
        "handoff_max_items": 64,
        "handoff_permit_ttl_sec": 10,
    }
    assert SUPPORTED_KINDS_W32 == frozenset(
        {"prepare", "audit", "lineage", "validation", "handoff"}
    )

    assert get_capabilities_payload() == CAPABILITIES_PAYLOAD
    assert get_capabilities_payload(audit_enabled=True) == W29_CAPABILITIES_PAYLOAD
    assert get_capabilities_payload(audit_enabled=True, lineage_enabled=True) == W30_CAPABILITIES_PAYLOAD
    assert (
        get_capabilities_payload(
            audit_enabled=True, lineage_enabled=True, validation_enabled=True
        )
        == W31_CAPABILITIES_PAYLOAD
    )
    assert (
        get_capabilities_payload(
            audit_enabled=True,
            lineage_enabled=True,
            validation_enabled=True,
            handoff_enabled=True,
        )
        == W32_CAPABILITIES_PAYLOAD
    )
    # Missing upstream flag blocks handoff capability cascade
    assert (
        get_capabilities_payload(
            audit_enabled=True,
            lineage_enabled=True,
            validation_enabled=False,
            handoff_enabled=True,
        )
        == W30_CAPABILITIES_PAYLOAD
    )

    assert get_registered_entry("handoff") is None
    assert (
        get_registered_entry(
            "handoff",
            audit_enabled=True,
            lineage_enabled=True,
            validation_enabled=False,
            handoff_enabled=True,
        )
        is None
    )
    entry = get_registered_entry(
        "handoff",
        audit_enabled=True,
        lineage_enabled=True,
        validation_enabled=True,
        handoff_enabled=True,
    )
    assert entry is not None and entry.kind == "handoff" and entry.version == "w32.1"

    async def noop(*_a: Any, **_kw: Any) -> None:
        return None

    with pytest.raises(ValueError):
        assemble_agent_registry(
            prepare_enabled=True,
            audit_enabled=True,
            lineage_enabled=True,
            validation_enabled=False,
            handoff_enabled=True,
        )

    # Missing handoff_receipt_store or missing graph/verifiers MUST fail closed (is_runtime_available=False)
    store = HandoffReceiptStore()
    reg_no_store = assemble_agent_registry(
        prepare_enabled=True,
        audit_enabled=True,
        lineage_enabled=True,
        validation_enabled=True,
        handoff_enabled=True,
        prepare_scope_verifier=noop,
        prepare_candidate_verifier=noop,
        prepare_graph_factory=FakePrepareGraph,
        prepare_runtime_probe=lambda: True,
        audit_scope_verifier=noop,
        audit_candidate_verifier=noop,
        audit_graph_factory=FakePrepareGraph,
        audit_runtime_probe=lambda: True,
        lineage_scope_verifier=noop,
        lineage_reread_scope_verifier=noop,
        lineage_candidate_verifier=noop,
        lineage_graph_factory=FakeValidationGraph,
        lineage_runtime_probe=lambda: True,
        validation_scope_verifier=noop,
        validation_reread_scope_verifier=noop,
        validation_candidate_verifier=noop,
        validation_graph_factory=FakeValidationGraph,
        validation_runtime_probe=lambda: True,
        handoff_scope_verifier=noop,
        handoff_reread_scope_verifier=noop,
        handoff_candidate_verifier=noop,
        handoff_graph_factory=FakeHandoffGraph,
        handoff_runtime_probe=lambda: True,
        handoff_receipt_store=None,
    )
    assert reg_no_store.is_kind_available("handoff") is False
    assert reg_no_store.is_runtime_available() is False
    assert reg_no_store.capabilities_payload() is None

    reg_ok = assemble_agent_registry(
        prepare_enabled=True,
        audit_enabled=True,
        lineage_enabled=True,
        validation_enabled=True,
        handoff_enabled=True,
        prepare_scope_verifier=noop,
        prepare_candidate_verifier=noop,
        prepare_graph_factory=FakePrepareGraph,
        prepare_runtime_probe=lambda: True,
        audit_scope_verifier=noop,
        audit_candidate_verifier=noop,
        audit_graph_factory=FakePrepareGraph,
        audit_runtime_probe=lambda: True,
        lineage_scope_verifier=noop,
        lineage_reread_scope_verifier=noop,
        lineage_candidate_verifier=noop,
        lineage_graph_factory=FakeValidationGraph,
        lineage_runtime_probe=lambda: True,
        validation_scope_verifier=noop,
        validation_reread_scope_verifier=noop,
        validation_candidate_verifier=noop,
        validation_graph_factory=FakeValidationGraph,
        validation_runtime_probe=lambda: True,
        handoff_scope_verifier=noop,
        handoff_reread_scope_verifier=noop,
        handoff_candidate_verifier=noop,
        handoff_graph_factory=FakeHandoffGraph,
        handoff_runtime_probe=lambda: True,
        handoff_receipt_store=store,
    )
    assert reg_ok.is_runtime_available() is True
    assert reg_ok.capabilities_payload() == W32_CAPABILITIES_PAYLOAD
    assert reg_ok.enabled_kinds() == SUPPORTED_KINDS_W32
    store.close()
    assert reg_ok.is_runtime_available() is False

    # Env vars & loose _w32_build_flags.py cannot flip is_w32_handoff_build()
    (tmp_path / "_w32_build_flags.py").write_text("W32_HANDOFF_BUILD = True\n", encoding="utf-8")
    env = os.environ.copy()
    env["W32_HANDOFF_BUILD"] = "true"
    env["MC_W32_HANDOFF_BUILD"] = "true"
    sub = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                f"sys.path.insert(0, {str(tmp_path)!r}); "
                f"sys.path.insert(0, {str(BACKEND_DIR)!r}); "
                "import app.agent, app.agent.registry, app.agent.runner, app.agent.scope, "
                "app.api.agent_schemas, app.api.routes_agent; "
                "assert app.agent.is_w32_handoff_build() is False; "
                "assert 'app.agent.guards' not in sys.modules; "
                "assert 'app.agent.receipts' not in sys.modules; "
                "assert 'app.agent.tasks.validation' not in sys.modules; "
                "assert 'app.agent.tasks.handoff' not in sys.modules; "
                "assert not any(m == 'langgraph' or m.startswith('langgraph.') for m in sys.modules)"
            ),
        ],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
    )
    assert sub.returncode == 0, sub.stderr or sub.stdout


# ---------------------------------------------------------------------------
# W32-03-04: Pre-parse 404 gate, create_app modes, J4 mutual exclusion, spec AST
# ---------------------------------------------------------------------------


def test_w32_03_04_unenabled_404_before_parse_and_create_app_j4_mutex(tmp_path: Path) -> None:
    create_app = _try_import_create_app()

    async def _run() -> None:
        # 1. Default build (all off) -> 404
        app0 = create_app(_make_runtime_config(tmp_path, "m0"))
        assert app0.state.w32_handoff_receipt_store is None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app0), base_url="http://test"
        ) as c0:
            r0 = await c0.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
            assert r0.status_code == 404

        # 2. Missing upstream dependencies -> ConfigError
        for w28, w29, w30, w31 in (
            (False, False, False, False),
            (True, False, False, False),
            (True, True, False, False),
            (True, True, True, False),
        ):
            with pytest.raises(ConfigError):
                create_app(
                    _make_runtime_config(tmp_path, f"bad-{w28}-{w29}-{w30}-{w31}"),
                    w28_agent_enabled=w28,
                    w29_audit_enabled=w29,
                    w30_lineage_enabled=w30,
                    w31_validation_enabled=w31,
                    w32_handoff_enabled=True,
                )

        # 3. J4 candidate / official mutual exclusion -> ConfigError
        with pytest.raises(ConfigError):
            create_app(
                _make_runtime_config(tmp_path, "j4-candidate"),
                candidate=True,
                capability="a" * 64,
                w28_agent_enabled=True,
                w29_audit_enabled=True,
                w30_lineage_enabled=True,
                w31_validation_enabled=True,
                w32_handoff_enabled=True,
            )
        with pytest.raises(ConfigError):
            create_app(
                _make_runtime_config(tmp_path, "j4-official"),
                official=True,
                capability="b" * 64,
                w28_agent_enabled=True,
                w29_audit_enabled=True,
                w30_lineage_enabled=True,
                w31_validation_enabled=True,
                w32_handoff_enabled=True,
            )

        # 4. W28 / W28+W29 / W28+W29+W30 / W28..W31 without W32 -> pre-intercept kind="handoff" as 404
        for idx, (aud_f, lin_f, val_f, expected_ver) in enumerate(
            (
                (False, False, False, "w28.1"),
                (True, False, False, "w29.1"),
                (True, True, False, "w30.1"),
                (True, True, True, "w31.1"),
            ),
            start=1,
        ):
            app_x = create_app(
                _make_runtime_config(tmp_path, f"pre-{idx}"),
                w28_agent_enabled=True,
                w29_audit_enabled=aud_f,
                w30_lineage_enabled=lin_f,
                w31_validation_enabled=val_f,
                w32_handoff_enabled=False,
            )
            assert app_x.state.w32_handoff_receipt_store is None
            assert "handoff" not in app_x.state.w28_agent_registry.enabled_kinds()
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app_x), base_url="http://test"
            ) as cx:
                rcap = await cx.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
                if probe_handoff_runtime():
                    assert rcap.status_code == 200
                    assert rcap.json()["version"] == expected_ver
                    assert "handoff" not in rcap.json()
                else:
                    assert rcap.status_code == 503
                    assert rcap.json()["error"]["code"] == "AGENT_UNAVAILABLE"

                # Even with handoff_text, sk- key, illegal scope -> MUST return 404 (not 422)!
                r_pre = await cx.post(
                    "/api/v1/agent/tasks",
                    headers=_agent_headers(SESS_A),
                    json={
                        "request_id": REQ_1,
                        "kind": "handoff",
                        "generation": idx,
                        "scope": {"illegal_extra": 123},
                        "handoff_text": "draft body",
                        "code": "eval(1)",
                        "snapshot": "0" * 64,
                    },
                )
                assert r_pre.status_code == 404
                assert r_pre.json()["error"]["code"] == "NOT_FOUND"
            await app_x.state.w28_agent_runner.shutdown()

        # 5. Full W28..W32 app -> 17-field w32.1 capabilities, on_delete(mid) revokes store
        app32 = create_app(
            _make_runtime_config(tmp_path, "w32"),
            w28_agent_enabled=True,
            w29_audit_enabled=True,
            w30_lineage_enabled=True,
            w31_validation_enabled=True,
            w32_handoff_enabled=True,
        )
        assert app32.state.w32_handoff_receipt_store is not None
        store = app32.state.w32_handoff_receipt_store
        rid = store.issue_permit(SESS_A, "task_del_w32", 1, DIGEST_1, meeting_id="mtg_del_w32")
        app32.state.v1enh_service._on_meeting_deleted("mtg_del_w32")
        assert store.consume_permit(rid, SESS_A, "task_del_w32", 1, DIGEST_1) is False

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app32), base_url="http://test"
        ) as c32:
            rcap32 = await c32.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
            if probe_handoff_runtime():
                assert rcap32.status_code == 200
                assert rcap32.json() == W32_CAPABILITIES_PAYLOAD
                assert len(rcap32.json()) == 17
            else:
                assert rcap32.status_code == 503
                assert rcap32.json()["error"]["code"] == "AGENT_UNAVAILABLE"

        assert not hasattr(app32.state, "memory")
        await app32.state.w28_agent_runner.shutdown()
        assert store.is_closed is True

    asyncio.run(_run())


def test_w32_03_04_spec_w32_exclusions_flags_and_filter_via_ast(tmp_path: Path) -> None:
    source = SPEC_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(SPEC_PATH))

    # 1. _W28_EXCLUDED_PACKAGES includes receipts, tasks.handoff, _w32_build_flags
    excluded: list[str] | None = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "_W28_EXCLUDED_PACKAGES":
                    excluded = ast.literal_eval(node.value)
    assert excluded is not None
    for mod in ("app.agent.receipts", "app.agent.tasks.handoff", "_w32_build_flags"):
        assert mod in excluded

    # 2. _write_isolated_build_flags writes _w32_build_flags.py ONLY when all 5 flags True
    helper_nodes = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_write_isolated_build_flags"
    ]
    assert len(helper_nodes) == 1
    ns: dict[str, Any] = {"Path": Path}
    exec(compile(ast.Module(body=helper_nodes, type_ignores=[]), str(SPEC_PATH), "exec"), ns)
    write_fn = ns["_write_isolated_build_flags"]

    for en, w29, w30, w31, w32 in (
        (False, True, True, True, True),
        (True, False, True, True, True),
        (True, True, False, True, True),
        (True, True, True, False, True),
        (True, True, True, True, False),
    ):
        d_off = write_fn(
            tmp_path / f"off_{en}_{w29}_{w30}_{w31}_{w32}",
            en,
            w29_audit_enabled=w29,
            w30_lineage_enabled=w30,
            w31_validation_enabled=w31,
            w32_handoff_enabled=w32,
        )
        assert not (d_off / "_w32_build_flags.py").exists()

    d_on = write_fn(
        tmp_path / "on",
        True,
        w29_audit_enabled=True,
        w30_lineage_enabled=True,
        w31_validation_enabled=True,
        w32_handoff_enabled=True,
    )
    assert (d_on / "_w32_build_flags.py").exists()
    assert "W32_HANDOFF_BUILD = True" in (d_on / "_w32_build_flags.py").read_text(encoding="utf-8")

    # 3. MC_W32_HANDOFF_BUILD=true without W29..W31 raises SystemExit
    assert (
        "MC_W32_HANDOFF_BUILD=true requires MC_W29_AUDIT_BUILD=true, MC_W30_LINEAGE_BUILD=true, and MC_W31_VALIDATION_BUILD=true"
        in source
    )

    # 4. _candidate_filter gates receipts & tasks.handoff, and survives missing w32_handoff_opt_in
    filter_nodes = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name == "_candidate_filter"
    ]
    assert len(filter_nodes) == 1

    # Simulate W30/W31 AST callers that omit `w32_handoff_opt_in`
    fns_legacy: dict[str, Any] = {
        "w29_audit_opt_in": True,
        "w30_lineage_opt_in": True,
        "w31_validation_opt_in": True,
    }
    exec(compile(ast.Module(body=filter_nodes, type_ignores=[]), str(SPEC_PATH), "exec"), fns_legacy)
    flt_legacy = fns_legacy["_candidate_filter"]
    assert flt_legacy("app.agent.receipts") is False
    assert flt_legacy("app.agent.tasks.handoff") is False

    for w29_opt, w30_opt, w31_opt, w32_opt, expect_hnd in (
        (False, False, False, False, False),
        (True, True, True, False, False),
        (True, True, True, True, True),
    ):
        fns: dict[str, Any] = {
            "w29_audit_opt_in": w29_opt,
            "w30_lineage_opt_in": w30_opt,
            "w31_validation_opt_in": w31_opt,
            "w32_handoff_opt_in": w32_opt,
        }
        exec(compile(ast.Module(body=filter_nodes, type_ignores=[]), str(SPEC_PATH), "exec"), fns)
        flt = fns["_candidate_filter"]
        assert flt("app.agent.probe") is False
        assert flt("app.agent.receipts") is expect_hnd
        assert flt("app.agent.tasks.handoff") is expect_hnd
        assert flt("app.agent.tasks.other_unknown") is False

    # 5. Symmetric hiddenimports / excludes in candidate mode
    for mod in ("app.agent.receipts", "app.agent.tasks.handoff", "_w32_build_flags"):
        assert f'hiddenimports.append("{mod}")' in source
        assert f'"{mod}"' in source


# ---------------------------------------------------------------------------
# W32-03-02: w32.1 digest (draft_version, 7-tuple meeting_proj), 422 vs 409, 413
# ---------------------------------------------------------------------------


def test_w32_03_02_canonical_digest_draft_version_drift_and_budgets() -> None:
    assert HANDOFF_CANONICAL_VERSION == "w32.1"
    assert HANDOFF_ALLOWED_DRAFT_VERSIONS == frozenset({"v3", "v4"})

    async def _run() -> None:
        kbs_z, docs_z, details_z, mtgs_z, utts_z = _make_fixture(tz_plus8=False)
        kbs_8, docs_8, details_8, mtgs_8, utts_8 = _make_fixture(tz_plus8=True)
        utts_8["mtg_28"][0].speaker_name = "改名昵称"

        d_v4_z = _compute_fixture_digest(kbs_z, docs_z, details_z, mtgs_z, utts_z, draft_version="v4")
        d_v4_8 = _compute_fixture_digest(kbs_8, docs_8, details_8, mtgs_8, utts_8, draft_version="v4")
        d_v3_z = _compute_fixture_digest(kbs_z, docs_z, details_z, mtgs_z, utts_z, draft_version="v3")
        assert d_v4_z == d_v4_8
        assert d_v3_z != d_v4_z

        doc_reads: list[str] = []
        ad = _make_adapter(kbs_8, docs_8, details_8, mtgs_8, utts_8, doc_read_log=doc_reads)
        verified = await ad.read_and_verify(_handoff_scope(draft_version="v4"), d_v4_z, deadline_ms=1e15)
        assert verified.digest == d_v4_z
        assert verified.draft_version == "v4"
        assert "doc_sentinel" not in doc_reads
        assert set(doc_reads) == {"doc_v1", "doc_sk-20261230_v4"}

        # Passing v3 scope with v4 snapshot -> 409 AGENT_STALE
        with pytest.raises(AgentError) as e_ver_mismatch:
            await ad.verify_scope(_handoff_scope(draft_version="v3"), d_v4_z, deadline_ms=1e15)
        assert (e_ver_mismatch.value.status_code, e_ver_mismatch.value.code) == (
            409,
            AgentErrorCode.AGENT_STALE,
        )

        # Invalid draft_version ("v2" / "v5") -> 422 VALIDATION_ERROR
        for bad_ver in ("v1", "v2", "v5", ""):
            with pytest.raises(AgentError) as e_bad_dv:
                validate_handoff_scope_ref(
                    HandoffScopeRef(
                        kb_id="kb_w32",
                        old_doc=AuditDocRef("doc_v1", "v1"),
                        meeting=PrepareScopeRef("mtg_28", 0),
                        new_doc=AuditDocRef("doc_sk-20261230_v4", "v4"),
                        draft_version=bad_ver,  # type: ignore[arg-type]
                    )
                )
            assert (e_bad_dv.value.status_code, e_bad_dv.value.code) == (
                422,
                AgentErrorCode.VALIDATION_ERROR,
            )

        # Title / time drift during pre/post read -> 409 AGENT_STALE
        for field, new_val in (
            ("title", "篡改标题"),
            ("started_at", "2026-12-28T06:01:00Z"),
            ("ended_at", "2026-12-28T06:27:00Z"),
        ):
            k, d, det, m, u = _make_fixture()
            ad_drift = _make_adapter(
                k,
                d,
                det,
                m,
                u,
                on_before_second_page=lambda f=field, v=new_val, ms=m: setattr(ms["mtg_28"], f, v),
            )
            with pytest.raises(AgentError) as e_dr:
                await ad_drift.verify_scope(_handoff_scope(), d_v4_z, deadline_ms=1e15)
            assert (e_dr.value.status_code, e_dr.value.code) == (409, AgentErrorCode.AGENT_STALE)

        # Pre-read 400/6000 & post-read 240k/600k -> 413 AGENT_TOO_LARGE
        k1, d1, det1, m1, u1 = _make_fixture()
        d1["kb_w32"][0].chunk_count = 200
        d1["kb_w32"][1].chunk_count = 201
        doc_log: list[str] = []
        utt_log: list[str] = []
        ad1 = _make_adapter(k1, d1, det1, m1, u1, doc_read_log=doc_log, utt_read_log=utt_log)
        with pytest.raises(AgentError) as e_413_c:
            await ad1.verify_scope(_handoff_scope(), d_v4_z, deadline_ms=1e15)
        assert (e_413_c.value.status_code, e_413_c.value.code) == (
            413,
            AgentErrorCode.AGENT_TOO_LARGE,
        )
        assert doc_log == [] and utt_log == []

        k2, d2, det2, m2, u2 = _make_fixture()
        m2["mtg_28"].utterance_count = 6001
        doc_log2: list[str] = []
        utt_log2: list[str] = []
        ad2 = _make_adapter(k2, d2, det2, m2, u2, doc_read_log=doc_log2, utt_read_log=utt_log2)
        with pytest.raises(AgentError) as e_413_u:
            await ad2.verify_scope(_handoff_scope(), d_v4_z, deadline_ms=1e15)
        assert (e_413_u.value.status_code, e_413_u.value.code) == (
            413,
            AgentErrorCode.AGENT_TOO_LARGE,
        )
        assert doc_log2 == [] and utt_log2 == []

        k3, d3, det3, m3, u3 = _make_fixture()
        u3["mtg_28"][0].text = "中" * 240_001
        with pytest.raises(AgentError) as e_413_t:
            await _make_adapter(k3, d3, det3, m3, u3).verify_scope(
                _handoff_scope(), d_v4_z, deadline_ms=1e15
            )
        assert e_413_t.value.status_code == 413

        k4, d4, det4, m4, u4 = _make_fixture()
        det4["doc_v1"].chunks[0].content = "旧" * 300_001
        det4["doc_sk-20261230_v4"].chunks[0].content = "新" * 300_000
        with pytest.raises(AgentError) as e_413_tot:
            await _make_adapter(k4, d4, det4, m4, u4).verify_scope(
                _handoff_scope(), d_v4_z, deadline_ms=1e15
            )
        assert e_413_tot.value.status_code == 413

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# W32-03-03: guards.py, schemas, anti-trust, non-handoff preview_digest reject
# ---------------------------------------------------------------------------


def test_w32_03_03_guards_credentials_positive_ids_and_schemas() -> None:
    assert FORBIDDEN_VALIDATION_KEYS.issubset(FORBIDDEN_HANDOFF_KEYS)
    handoff_only_keys = {
        "handoff_text",
        "draft_text",
        "preview_text",
        "text",
        "body",
        "content",
        "markdown",
        "prompt",
        "clipboard",
        "codex_target",
        "mcp_payload",
        "user_name",
        "email",
        "phone",
    }
    assert handoff_only_keys.issubset(FORBIDDEN_HANDOFF_KEYS)
    assert len(FORBIDDEN_HANDOFF_KEYS) == 30

    # Forbidden keys (case-insensitive) -> 422 empty details zero echo
    for key in sorted(FORBIDDEN_HANDOFF_KEYS) + [
        "HANDOFF_TEXT",
        "Draft_Text",
        "User_Name",
        "EMAIL",
        "Markdown",
    ]:
        with pytest.raises(AgentError) as exc_k:
            guard_handoff_value({key: "secret-payload-value"})
        assert (exc_k.value.status_code, exc_k.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )
        payload = exc_k.value.to_payload()
        assert payload["error"]["details"] == {}
        assert "secret-payload-value" not in json.dumps(payload, ensure_ascii=False)

    # Credential & path/code sentinels -> 422 zero echo
    for bad_str in (
        "-----BEGIN RSA PRIVATE KEY-----",
        "-----begin openssh private key-----",
        "sk-1234567890abcdef",
        "prefix sk-proj-1234567890abcdef suffix",
        "Bearer abcdef1234567890",
        "C:\\Users\\alice\\handoff.md",
        "/Users/alice/handoff.md",
        "```ts\nconst a = 1;\n```",
        "powershell -c whoami",
    ):
        with pytest.raises(AgentError) as exc_s:
            guard_handoff_value({"version": bad_str})
        assert (exc_s.value.status_code, exc_s.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )
        assert exc_s.value.to_payload()["error"]["details"] == {}
        assert bad_str not in json.dumps(exc_s.value.to_payload(), ensure_ascii=False)

    # Positive IDs MUST NOT be falsely flagged
    guard_handoff_value(
        {
            "doc_id": "doc_sk-20261230_v4",
            "chunk_id": "doc_sk-20261230_v4_chunk01",
            "task_ref": "task-id",
            "draft_version": "v4",
            "alt_version": "v3",
        }
    )

    # Non-handoff kinds MUST reject `preview_digest`
    with pytest.raises(AgentError):
        parse_candidates_payload(
            {
                "generation": 1,
                "snapshot": DIGEST_1,
                "preview_digest": DIGEST_2,
                "items": [{"slot": 1, "category": "pending", "refs": [{"row": 0, "utterance_id": "utt_1"}]}],
            }
        )
    with pytest.raises(AgentError):
        parse_resume_payload(
            {
                "generation": 1,
                "snapshot": DIGEST_1,
                "pause_id": REQ_1,
                "selected_slots": [1],
                "preview_digest": DIGEST_2,
            }
        )
    with pytest.raises(AgentError):
        parse_audit_candidates_payload(
            {
                "generation": 1,
                "snapshot": DIGEST_1,
                "preview_digest": DIGEST_2,
                "items": [],
            }
        )
    with pytest.raises(AgentError):
        parse_audit_resume_payload(
            {
                "generation": 1,
                "snapshot": DIGEST_1,
                "pause_id": REQ_1,
                "action": "cancel",
                "preview_digest": DIGEST_2,
            }
        )
    with pytest.raises(AgentError):
        parse_lineage_candidates_payload(
            {
                "generation": 1,
                "snapshot": DIGEST_1,
                "preview_digest": DIGEST_2,
                "items": [],
            }
        )
    with pytest.raises(AgentError):
        parse_lineage_resume_payload(
            {
                "generation": 1,
                "snapshot": DIGEST_1,
                "pause_id": REQ_1,
                "action": "cancel",
                "preview_digest": DIGEST_2,
            }
        )
    with pytest.raises(AgentError):
        parse_validation_candidates_payload(
            {
                "generation": 1,
                "snapshot": DIGEST_1,
                "preview_digest": DIGEST_2,
                "items": [],
            }
        )
    with pytest.raises(AgentError):
        parse_validation_resume_payload(
            {
                "generation": 1,
                "snapshot": DIGEST_1,
                "pause_id": REQ_1,
                "action": "cancel",
                "preview_digest": DIGEST_2,
            }
        )

    # parse_create_payload for handoff
    create_body = {
        "request_id": REQ_1,
        "kind": "handoff",
        "generation": 1,
        "scope": _handoff_scope_json(draft_version="v3"),
        "snapshot": DIGEST_1,
    }
    with pytest.raises(AgentError):
        parse_create_payload(create_body, allow_audit=True, allow_lineage=True, allow_validation=True, allow_handoff=False)
    parsed_c = parse_create_payload(
        create_body,
        allow_audit=True,
        allow_lineage=True,
        allow_validation=True,
        allow_handoff=True,
    )
    assert parsed_c.kind == "handoff"
    assert parsed_c.scope.draft_version == "v3"  # type: ignore[union-attr]

    # Invalid draft_version on create -> 422
    bad_create = dict(create_body)
    bad_create["scope"] = _handoff_scope_json(draft_version="v2")
    with pytest.raises(AgentError) as e_dv:
        parse_create_payload(bad_create, allow_handoff=True)
    assert e_dv.value.status_code == 422

    # Handoff candidate anti-trust & empty-ref rules
    # Allowed positive: pending + verified=False + empty refs + non-empty gap_codes
    ok_cand = parse_handoff_candidates_payload(
        {
            "generation": 1,
            "snapshot": DIGEST_1,
            "preview_digest": DIGEST_2,
            "items": [_verified_item_json(1), _pending_empty_refs_item_json(2)],
        }
    )
    assert len(ok_cand.items) == 2

    # Anti-trust & structural rejections -> 422
    bad_items = [
        # verified=True + section="pending"
        {**_verified_item_json(1), "section": "pending"},
        # verified=True + gap_codes non-empty
        {**_verified_item_json(1), "gap_codes": ["missing_rule"]},
        # verified=True + all refs empty
        {**_verified_item_json(1), "old_refs": [], "meeting_refs": [], "new_refs": []},
        # all refs empty + section="rule" (even with verified=False + gap_codes)
        {
            **_pending_empty_refs_item_json(1),
            "section": "rule",
        },
        # all refs empty + section="pending" + verified=False + gap_codes=[]
        {
            **_pending_empty_refs_item_json(1),
            "gap_codes": [],
        },
    ]
    for bad_item in bad_items:
        with pytest.raises(AgentError) as e_bad:
            parse_handoff_candidates_payload(
                {
                    "generation": 1,
                    "snapshot": DIGEST_1,
                    "preview_digest": DIGEST_2,
                    "items": [bad_item],
                }
            )
        assert (e_bad.value.status_code, e_bad.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )

        # Also rejected directly in classify_handoff_items
        spec = HandoffCandidateSpec(
            slot=1,
            section=bad_item["section"],
            verified=bad_item["verified"],
            user_edited=bad_item["user_edited"],
            old_refs=tuple(AuditDocCitationRef(r["doc_id"], r["chunk_id"]) for r in bad_item["old_refs"]),
            meeting_refs=tuple(CandidateRef(m["row"], m["utterance_id"]) for m in bad_item["meeting_refs"]),
            new_refs=tuple(AuditDocCitationRef(r["doc_id"], r["chunk_id"]) for r in bad_item["new_refs"]),
            gap_codes=tuple(bad_item["gap_codes"]),
        )
        with pytest.raises(AgentError) as e_cls:
            classify_handoff_items((spec,))
        assert (e_cls.value.status_code, e_cls.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )

    # 64 handoff items fit cleanly under 65,536 B
    payload_64 = {
        "generation": 1,
        "snapshot": DIGEST_1,
        "preview_digest": DIGEST_2,
        "items": [_verified_item_json(i) for i in range(1, 65)],
    }
    assert len(json.dumps(payload_64, separators=(",", ":")).encode("utf-8")) < 65_536
    assert len(parse_handoff_candidates_payload(payload_64).items) == 64

    # parse_handoff_resume_payload strictness
    res_ok = parse_handoff_resume_payload(
        {
            "generation": 1,
            "snapshot": DIGEST_1,
            "pause_id": REQ_1,
            "action": "issue_copy_permit",
            "preview_digest": DIGEST_2,
        }
    )
    assert res_ok.action == "issue_copy_permit"
    for bad_res in (
        {"generation": 1, "snapshot": DIGEST_1, "pause_id": REQ_1, "action": "keep_pending", "preview_digest": DIGEST_2},
        {"generation": 1, "snapshot": DIGEST_1, "pause_id": REQ_1, "action": "issue_copy_permit"},
        {"generation": 1, "snapshot": DIGEST_1, "pause_id": REQ_1, "action": "issue_copy_permit", "preview_digest": "bad"},
        {"generation": 1, "snapshot": DIGEST_1, "pause_id": REQ_1, "action": "issue_copy_permit", "preview_digest": DIGEST_2, "extra": 1},
    ):
        with pytest.raises(AgentError):
            parse_handoff_resume_payload(bad_res)

    # Verify ReadOnlyHandoffScopeAdapter rejects nonexistent chunk_id / wrong utterance_id -> 422
    async def _run_bad_refs() -> None:
        k, d, det, m, u = _make_fixture()
        snap = _compute_fixture_digest(k, d, det, m, u, draft_version="v4")
        ad = _make_adapter(k, d, det, m, u)
        bad_chunk = (
            HandoffCandidateSpec(
                slot=1,
                section="rule",
                verified=True,
                user_edited=False,
                old_refs=(AuditDocCitationRef("doc_v1", "chk_missing"),),
                meeting_refs=(),
                new_refs=(),
                gap_codes=(),
            ),
        )
        with pytest.raises(AgentError) as e_chk:
            await ad.verify_candidates(_handoff_scope(), snap, bad_chunk, deadline_ms=1e15)
        assert (e_chk.value.status_code, e_chk.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )

        bad_utt = (
            HandoffCandidateSpec(
                slot=1,
                section="rule",
                verified=True,
                user_edited=False,
                old_refs=(),
                meeting_refs=(CandidateRef(0, "utt_wrong"),),
                new_refs=(),
                gap_codes=(),
            ),
        )
        with pytest.raises(AgentError) as e_utt:
            await ad.verify_candidates(_handoff_scope(), snap, bad_utt, deadline_ms=1e15)
        assert (e_utt.value.status_code, e_utt.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )

    asyncio.run(_run_bad_refs())


# ---------------------------------------------------------------------------
# W32-03-01: HandoffReceiptStore (TTL=10s, single-use, indices, close, restart)
# ---------------------------------------------------------------------------


def test_w32_03_01_handoff_receipt_store_lifecycle() -> None:
    clock = _FakeClock(start_s=1000.0)
    store = HandoffReceiptStore(clock=clock)
    assert store.ttl_sec == 10.0

    # 1. Issue & single-use atomic consume
    rid1 = store.issue_permit(SESS_A, "task_1", 1, DIGEST_1, meeting_id="mtg_1")
    assert len(rid1) == 32
    assert store.active_count() == 1

    # Wrong session / task / generation / digest -> False WITHOUT consuming rid1
    assert store.consume_permit(rid1, SESS_B, "task_1", 1, DIGEST_1) is False
    assert store.consume_permit(rid1, SESS_A, "task_2", 1, DIGEST_1) is False
    assert store.consume_permit(rid1, SESS_A, "task_1", 2, DIGEST_1) is False
    assert store.consume_permit(rid1, SESS_A, "task_1", 1, DIGEST_2) is False
    assert store.consume_permit("f" * 32, SESS_A, "task_1", 1, DIGEST_1) is False

    # Valid consume succeeds once, second consume fails
    assert store.consume_permit(rid1, SESS_A, "task_1", 1, DIGEST_1) is True
    assert store.consume_permit(rid1, SESS_A, "task_1", 1, DIGEST_1) is False

    # 2. Same session issues second permit -> supersedes older unconsumed permit (at most 1 per session)
    rid2 = store.issue_permit(SESS_A, "task_2", 2, DIGEST_1, meeting_id="mtg_1")
    rid3 = store.issue_permit(SESS_A, "task_3", 3, DIGEST_2, meeting_id="mtg_2")
    assert store.consume_permit(rid2, SESS_A, "task_2", 2, DIGEST_1) is False
    assert store.active_count() == 1

    # 3. TTL=10s monotonic expiry boundary (now < expires_at vs now >= expires_at)
    clock.advance(9.999)
    assert store.active_count() == 1
    clock.advance(0.001)
    assert store.consume_permit(rid3, SESS_A, "task_3", 3, DIGEST_2) is False
    assert store.active_count() == 0

    # 4. Revoke by meeting_id leaves unrelated meetings untouched
    rid_m1 = store.issue_permit(SESS_A, "task_m1", 4, DIGEST_1, meeting_id="mtg_del")
    rid_m2 = store.issue_permit(SESS_B, "task_m2", 1, DIGEST_1, meeting_id="mtg_keep")
    assert store.revoke_meeting("mtg_del") == 1
    assert store.consume_permit(rid_m1, SESS_A, "task_m1", 4, DIGEST_1) is False
    assert store.consume_permit(rid_m2, SESS_B, "task_m2", 1, DIGEST_1) is True

    # 5. Restart (fresh store) invalidates all previous permits
    rid_restart = store.issue_permit(SESS_A, "task_r", 5, DIGEST_1, meeting_id="mtg_1")
    fresh_store = HandoffReceiptStore(clock=clock)
    assert fresh_store.consume_permit(rid_restart, SESS_A, "task_r", 5, DIGEST_1) is False

    # 6. close() permanently blocks issue_permit with 503 and clears existing permits
    store.close()
    assert store.is_closed is True
    assert store.consume_permit(rid_restart, SESS_A, "task_r", 5, DIGEST_1) is False
    with pytest.raises(AgentError) as e_closed:
        store.issue_permit(SESS_A, "task_after", 6, DIGEST_1, meeting_id="mtg_1")
    assert (e_closed.value.status_code, e_closed.value.code) == (
        503,
        AgentErrorCode.AGENT_UNAVAILABLE,
    )


# ---------------------------------------------------------------------------
# W32-03-01..03: Full HTTP + Runner + Store + Quota + Revocation + Zero DB write
# ---------------------------------------------------------------------------


def test_w32_03_01_02_03_full_http_flow_revocations_and_zero_j4_writes(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.DEBUG)
    create_app = _try_import_create_app()

    if not probe_handoff_runtime():
        # Default CI venv omits optional `langgraph`; keep full HTTP/store/SQLite verification active via FakeGraphs.
        import app.agent.prepare as prep_mod
        import app.agent.tasks.audit as aud_mod
        import app.agent.tasks.handoff as hnd_mod
        import app.agent.tasks.lineage as lin_mod
        import app.agent.tasks.validation as val_mod

        for mod, probe_name in (
            (prep_mod, "probe_prepare_runtime"),
            (aud_mod, "probe_audit_runtime"),
            (lin_mod, "probe_lineage_runtime"),
            (val_mod, "probe_validation_runtime"),
            (hnd_mod, "probe_handoff_runtime"),
        ):
            monkeypatch.setattr(mod, probe_name, lambda: True)
        monkeypatch.setattr(prep_mod, "create_prepare_graph", FakePrepareGraph)
        monkeypatch.setattr(hnd_mod, "create_handoff_graph", FakeHandoffGraph)

    async def _run() -> None:
        app = create_app(
            _make_runtime_config(tmp_path, "full32"),
            w28_agent_enabled=True,
            w29_audit_enabled=True,
            w30_lineage_enabled=True,
            w31_validation_enabled=True,
            w32_handoff_enabled=True,
        )
        _seed_sqlite_for_j4_audit(app)
        db_before = _snapshot_sqlite_tables(app.state.config.db_path)

        kbs, docs, details, meetings, utterances = _make_fixture()
        digest = _compute_fixture_digest(kbs, docs, details, meetings, utterances, draft_version="v4")
        prep_digest = compute_canonical_digest(
            [
                CANONICAL_VERSION,
                [
                    "mtg_28",
                    "v4 评审主会",
                    "ended",
                    "live",
                    "2026-12-28T06:00:00Z",
                    "2026-12-28T06:26:00Z",
                    2,
                ],
                [
                    [
                        u.utterance_id,
                        u.meeting_id,
                        u.speaker_id,
                        u.speaker_name,
                        u.channel,
                        u.start_ms,
                        u.end_ms,
                        u.text,
                    ]
                    for u in utterances["mtg_28"]
                ],
            ]
        )
        store: HandoffReceiptStore = app.state.w32_handoff_receipt_store
        assert store is not None

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # 1. Create handoff task (v4)
            r_c1 = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": REQ_1,
                    "kind": "handoff",
                    "generation": 1,
                    "scope": _handoff_scope_json(draft_version="v4"),
                    "snapshot": digest,
                },
            )
            assert r_c1.status_code == 201, r_c1.text
            tid1 = r_c1.json()["task_id"]

            # 2. Occupy 2nd global slot with SESS_B prepare, verify SESS_C hits 429 shared quota
            r_prep = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_B),
                json={
                    "request_id": REQ_1,
                    "kind": "prepare",
                    "generation": 1,
                    "scope": {"meeting_id": "mtg_28", "offset": 0},
                    "snapshot": prep_digest,
                },
            )
            assert r_prep.status_code == 201, r_prep.text
            prep_tid = r_prep.json()["task_id"]

            r_cap = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_C),
                json={
                    "request_id": REQ_1,
                    "kind": "handoff",
                    "generation": 1,
                    "scope": _handoff_scope_json(draft_version="v4"),
                    "snapshot": digest,
                },
            )
            assert r_cap.status_code == 429
            assert r_cap.json()["error"]["code"] == "AGENT_CAPACITY"

            # Release SESS_B prepare to free slot
            await client.delete(
                f"/api/v1/agent/tasks/{prep_tid}",
                headers=_agent_headers(SESS_B, generation=1),
            )

            # 3. Even ALL verified=True items MUST pause at WAITING_INPUT (never direct DONE)
            r_sub1 = await client.post(
                f"/api/v1/agent/tasks/{tid1}/candidates",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 1,
                    "snapshot": digest,
                    "preview_digest": DIGEST_1,
                    "items": [_verified_item_json(1)],
                },
            )
            assert r_sub1.status_code == 200, r_sub1.text
            assert r_sub1.json()["state"] == "WAITING_INPUT"

            st1 = (
                await client.get(
                    f"/api/v1/agent/tasks/{tid1}",
                    headers=_agent_headers(SESS_A, generation=1),
                )
            ).json()
            assert st1["state"] == "WAITING_INPUT"
            assert st1["slots"] == [1]
            assert 0 < st1["remaining_ms"] <= 120_000
            pause1 = st1["pause_id"]

            # 4. Tampered preview_digest on resume -> 409 AGENT_CONFLICT, does NOT issue permit or advance graph
            r_tamper = await client.post(
                f"/api/v1/agent/tasks/{tid1}/resume",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 1,
                    "snapshot": digest,
                    "pause_id": pause1,
                    "action": "issue_copy_permit",
                    "preview_digest": DIGEST_2,
                },
            )
            assert r_tamper.status_code == 409
            assert r_tamper.json()["error"]["code"] == "AGENT_CONFLICT"
            assert store.active_count() == 0

            # 5. Valid issue_copy_permit -> DONE with 6-key response and 10s permit
            r_ok = await client.post(
                f"/api/v1/agent/tasks/{tid1}/resume",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 1,
                    "snapshot": digest,
                    "pause_id": pause1,
                    "action": "issue_copy_permit",
                    "preview_digest": DIGEST_1,
                },
            )
            assert r_ok.status_code == 200, r_ok.text
            body_ok = r_ok.json()
            assert set(body_ok.keys()) == {
                "task_id",
                "generation",
                "state",
                "action",
                "pending_slots",
                "copy_permit",
            }
            assert body_ok["state"] == "DONE"
            assert body_ok["action"] == "issue_copy_permit"
            assert body_ok["pending_slots"] == []
            permit = body_ok["copy_permit"]
            assert set(permit.keys()) == {"receipt_id", "expires_in_sec", "preview_digest"}
            assert permit["expires_in_sec"] == 10
            assert permit["preview_digest"] == DIGEST_1
            rid1 = permit["receipt_id"]

            # Replaying same pause_id on DONE -> 409 AGENT_CONFLICT
            r_replay = await client.post(
                f"/api/v1/agent/tasks/{tid1}/resume",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 1,
                    "snapshot": digest,
                    "pause_id": pause1,
                    "action": "issue_copy_permit",
                    "preview_digest": DIGEST_1,
                },
            )
            assert r_replay.status_code == 409
            assert r_replay.json()["error"]["code"] == "AGENT_CONFLICT"

            # 6. DONE then cancel_task revokes unconsumed permit!
            # First verify wrong-session cancel (404) & wrong-gen cancel (409) do NOT revoke
            r_wrong_sess = await client.post(
                f"/api/v1/agent/tasks/{tid1}/cancel",
                headers=_agent_headers(SESS_B),
                json={"generation": 1},
            )
            assert r_wrong_sess.status_code == 404
            r_wrong_gen = await client.post(
                f"/api/v1/agent/tasks/{tid1}/cancel",
                headers=_agent_headers(SESS_A),
                json={"generation": 99},
            )
            assert r_wrong_gen.status_code == 409
            assert store.active_count() == 1

            r_cancel_done = await client.post(
                f"/api/v1/agent/tasks/{tid1}/cancel",
                headers=_agent_headers(SESS_A),
                json={"generation": 1},
            )
            assert r_cancel_done.status_code == 200
            assert r_cancel_done.json()["state"] == "DONE"
            assert store.consume_permit(rid1, SESS_A, tid1, 1, DIGEST_1) is False

            # Release tid1 -> old ticket 404
            await client.delete(
                f"/api/v1/agent/tasks/{tid1}",
                headers=_agent_headers(SESS_A, generation=1),
            )
            assert (
                await client.get(
                    f"/api/v1/agent/tasks/{tid1}",
                    headers=_agent_headers(SESS_A, generation=1),
                )
            ).status_code == 404

            # 7. Second task: DONE then release_task revokes permit!
            r_c2 = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": REQ_2,
                    "kind": "handoff",
                    "generation": 2,
                    "scope": _handoff_scope_json(draft_version="v4"),
                    "snapshot": digest,
                },
            )
            assert r_c2.status_code == 201
            tid2 = r_c2.json()["task_id"]
            await client.post(
                f"/api/v1/agent/tasks/{tid2}/candidates",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 2,
                    "snapshot": digest,
                    "preview_digest": DIGEST_1,
                    "items": [_verified_item_json(1)],
                },
            )
            p2 = (
                await client.get(
                    f"/api/v1/agent/tasks/{tid2}",
                    headers=_agent_headers(SESS_A, generation=2),
                )
            ).json()["pause_id"]
            r_ok2 = await client.post(
                f"/api/v1/agent/tasks/{tid2}/resume",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 2,
                    "snapshot": digest,
                    "pause_id": p2,
                    "action": "issue_copy_permit",
                    "preview_digest": DIGEST_1,
                },
            )
            rid2 = r_ok2.json()["copy_permit"]["receipt_id"]
            r_rel2 = await client.delete(
                f"/api/v1/agent/tasks/{tid2}",
                headers=_agent_headers(SESS_A, generation=2),
            )
            assert r_rel2.status_code == 200
            assert store.consume_permit(rid2, SESS_A, tid2, 2, DIGEST_1) is False

            # 8. reselect & cancel return 5-key CANCELLED with zero permit
            for gen_idx, act in ((3, "reselect"), (4, "cancel")):
                r_ci = await client.post(
                    "/api/v1/agent/tasks",
                    headers=_agent_headers(SESS_A),
                    json={
                        "request_id": f"{gen_idx}" * 32,
                        "kind": "handoff",
                        "generation": gen_idx,
                        "scope": _handoff_scope_json(draft_version="v4"),
                        "snapshot": digest,
                    },
                )
                assert r_ci.status_code == 201
                tidi = r_ci.json()["task_id"]
                await client.post(
                    f"/api/v1/agent/tasks/{tidi}/candidates",
                    headers=_agent_headers(SESS_A),
                    json={
                        "generation": gen_idx,
                        "snapshot": digest,
                        "preview_digest": DIGEST_1,
                        "items": [_pending_empty_refs_item_json(1)],
                    },
                )
                pi = (
                    await client.get(
                        f"/api/v1/agent/tasks/{tidi}",
                        headers=_agent_headers(SESS_A, generation=gen_idx),
                    )
                ).json()["pause_id"]
                ri = await client.post(
                    f"/api/v1/agent/tasks/{tidi}/resume",
                    headers=_agent_headers(SESS_A),
                    json={
                        "generation": gen_idx,
                        "snapshot": digest,
                        "pause_id": pi,
                        "action": act,
                        "preview_digest": DIGEST_1,
                    },
                )
                assert ri.status_code == 200
                assert ri.json() == {
                    "task_id": tidi,
                    "generation": gen_idx,
                    "state": "CANCELLED",
                    "action": act,
                    "pending_slots": [],
                }
                assert "copy_permit" not in ri.json()
                assert store.active_count() == 0

            # 9. DONE then on_delete("mtg_28") revokes permit immediately
            r_c5 = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": REQ_5,
                    "kind": "handoff",
                    "generation": 5,
                    "scope": _handoff_scope_json(draft_version="v4"),
                    "snapshot": digest,
                },
            )
            tid5 = r_c5.json()["task_id"]
            await client.post(
                f"/api/v1/agent/tasks/{tid5}/candidates",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 5,
                    "snapshot": digest,
                    "preview_digest": DIGEST_2,
                    "items": [_verified_item_json(1)],
                },
            )
            p5 = (
                await client.get(
                    f"/api/v1/agent/tasks/{tid5}",
                    headers=_agent_headers(SESS_A, generation=5),
                )
            ).json()["pause_id"]
            r_ok5 = await client.post(
                f"/api/v1/agent/tasks/{tid5}/resume",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 5,
                    "snapshot": digest,
                    "pause_id": p5,
                    "action": "issue_copy_permit",
                    "preview_digest": DIGEST_2,
                },
            )
            rid5 = r_ok5.json()["copy_permit"]["receipt_id"]
            assert store.active_count() == 1
            # Unrelated meeting deletion MUST NOT revoke rid5
            app.state.v1enh_service._on_meeting_deleted("mtg_unrelated")
            assert store.active_count() == 1
            app.state.v1enh_service._on_meeting_deleted("mtg_28")
            assert store.consume_permit(rid5, SESS_A, tid5, 5, DIGEST_2) is False

        db_after = _snapshot_sqlite_tables(app.state.config.db_path)
        assert db_before == db_after

        # Verify logs leak zero transcript/doc content or preview_digest
        log_text = caplog.text
        for forbidden in ("普通订单 30 分钟", "秒杀 15 分钟", "秒杀订单 15 分钟", DIGEST_1, DIGEST_2):
            assert forbidden not in log_text

        await app.state.w28_agent_runner.shutdown()
        assert store.is_closed is True

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# W32-03-01 & W32-03-02: Runner edge cases (purge non-DONE vs DONE, shutdown race, bad graph)
# ---------------------------------------------------------------------------


def test_w32_03_01_runner_purge_shutdown_race_invalidation_and_faulty_graph() -> None:
    async def _run() -> None:
        clock = _FakeClock(start_s=500.0)
        store = HandoffReceiptStore(ttl_sec=10.0, clock=clock.__call__)
        tracker = SelectionDependencyTracker()

        async def noop(*_a: Any, **_kw: Any) -> None:
            return None

        # 1. Verify DONE record retention purge (at 30s) does NOT revoke an unconsumed permit
        #    if store clock hasn't expired (e.g. runner uses a shorter terminal_ttl_ms).
        runner = AgentTaskRunner(
            scope_verifier=noop,
            candidate_verifier=noop,
            graph_factory=FakePrepareGraph,
            handoff_enabled=True,
            handoff_scope_verifier=noop,
            handoff_reread_scope_verifier=noop,
            handoff_candidate_verifier=noop,
            handoff_graph_factory=FakeHandoffGraph,
            handoff_receipt_store=store,
            dependency_tracker=tracker,
            clock=clock.__call__,
            terminal_ttl_ms=2_000,
        )
        c1 = await runner.create_handoff_task(
            session_id=SESS_A,
            request_id=REQ_1,
            generation=1,
            scope=_handoff_scope(),
            snapshot=DIGEST_1,
        )
        await runner.submit_handoff_candidates(
            session_id=SESS_A,
            task_id=c1.task_id,
            generation=1,
            snapshot=DIGEST_1,
            preview_digest=DIGEST_2,
            items=(
                HandoffCandidateSpec(
                    slot=1,
                    section="rule",
                    verified=True,
                    user_edited=False,
                    old_refs=(AuditDocCitationRef("doc_v1", "chk_old_1"),),
                    meeting_refs=(),
                    new_refs=(),
                    gap_codes=(),
                ),
            ),
        )
        st1 = await runner.get_status(session_id=SESS_A, task_id=c1.task_id, generation=1)
        assert st1.pause_id is not None
        res1 = await runner.resume_handoff_task(
            session_id=SESS_A,
            task_id=c1.task_id,
            generation=1,
            snapshot=DIGEST_1,
            pause_id=st1.pause_id,
            action="issue_copy_permit",
            preview_digest=DIGEST_2,
        )
        assert res1.copy_permit is not None
        rid1 = res1.copy_permit.receipt_id

        # Advance 3s: exceeds terminal_ttl_ms=2s (purges DONE record), still < 10s store TTL!
        clock.advance(3.0)
        # Trigger _prune_locked via another create
        c2 = await runner.create_handoff_task(
            session_id=SESS_B,
            request_id=REQ_2,
            generation=1,
            scope=_handoff_scope(),
            snapshot=DIGEST_1,
        )
        assert c1.task_id not in runner._tasks
        assert store.consume_permit(rid1, SESS_A, c1.task_id, 1, DIGEST_2) is True

        # 2. Shutdown mid-aclose race: close() inside shutdown blocks build_done_result from minting permit
        aclose_entered = asyncio.Event()
        aclose_release = asyncio.Event()

        class _SlowCloseGraph(FakeHandoffGraph):
            async def aclose(self) -> bool:
                aclose_entered.set()
                await aclose_release.wait()
                self.closed = True
                return True

        store2 = HandoffReceiptStore()
        runner2 = AgentTaskRunner(
            scope_verifier=noop,
            candidate_verifier=noop,
            graph_factory=FakePrepareGraph,
            handoff_enabled=True,
            handoff_scope_verifier=noop,
            handoff_reread_scope_verifier=noop,
            handoff_candidate_verifier=noop,
            handoff_graph_factory=_SlowCloseGraph,
            handoff_receipt_store=store2,
        )
        c_race = await runner2.create_handoff_task(
            session_id=SESS_A,
            request_id=REQ_1,
            generation=1,
            scope=_handoff_scope(),
            snapshot=DIGEST_1,
        )
        await runner2.submit_handoff_candidates(
            session_id=SESS_A,
            task_id=c_race.task_id,
            generation=1,
            snapshot=DIGEST_1,
            preview_digest=DIGEST_2,
            items=(
                HandoffCandidateSpec(
                    slot=1,
                    section="rule",
                    verified=True,
                    user_edited=False,
                    old_refs=(AuditDocCitationRef("doc_v1", "chk_old_1"),),
                    meeting_refs=(),
                    new_refs=(),
                    gap_codes=(),
                ),
            ),
        )
        p_race = (
            await runner2.get_status(session_id=SESS_A, task_id=c_race.task_id, generation=1)
        ).pause_id
        assert p_race is not None

        res_task = asyncio.create_task(
            runner2.resume_handoff_task(
                session_id=SESS_A,
                task_id=c_race.task_id,
                generation=1,
                snapshot=DIGEST_1,
                pause_id=p_race,
                action="issue_copy_permit",
                preview_digest=DIGEST_2,
            )
        )
        await aclose_entered.wait()
        shut_task = asyncio.create_task(runner2.shutdown())
        await asyncio.sleep(0)
        assert store2.is_closed is True
        aclose_release.set()

        with pytest.raises(AgentError) as e_race:
            await res_task
        assert (e_race.value.status_code, e_race.value.code) == (
            503,
            AgentErrorCode.AGENT_UNAVAILABLE,
        )
        await shut_task
        assert store2.active_count() == 0

        # 3. Faulty handoff graph returning DONE directly on start() MUST fail closed with 500
        class _BadDirectDoneGraph(FakeHandoffGraph):
            async def start(self, **_kwargs: Any) -> tuple[str, tuple[int, ...], int]:
                return ("DONE", (), 1)

        store3 = HandoffReceiptStore()
        runner3 = AgentTaskRunner(
            scope_verifier=noop,
            candidate_verifier=noop,
            graph_factory=FakePrepareGraph,
            handoff_enabled=True,
            handoff_scope_verifier=noop,
            handoff_reread_scope_verifier=noop,
            handoff_candidate_verifier=noop,
            handoff_graph_factory=_BadDirectDoneGraph,
            handoff_receipt_store=store3,
        )
        c_bad = await runner3.create_handoff_task(
            session_id=SESS_A,
            request_id=REQ_1,
            generation=1,
            scope=_handoff_scope(),
            snapshot=DIGEST_1,
        )
        with pytest.raises(AgentError) as e_bd:
            await runner3.submit_handoff_candidates(
                session_id=SESS_A,
                task_id=c_bad.task_id,
                generation=1,
                snapshot=DIGEST_1,
                preview_digest=DIGEST_2,
                items=(
                    HandoffCandidateSpec(
                        slot=1,
                        section="rule",
                        verified=True,
                        user_edited=False,
                        old_refs=(AuditDocCitationRef("doc_v1", "chk_old_1"),),
                        meeting_refs=(),
                        new_refs=(),
                        gap_codes=(),
                    ),
                ),
            )
        assert (e_bd.value.status_code, e_bd.value.code) == (
            500,
            AgentErrorCode.INTERNAL_ERROR,
        )

        # 4. Invalidation via SelectionDependencyTracker on resume -> 409 AGENT_STALE, 0 permits
        await runner.cancel_task(session_id=SESS_B, task_id=c2.task_id, generation=1)
        c3 = await runner.create_handoff_task(
            session_id=SESS_A,
            request_id=REQ_3,
            generation=2,
            scope=_handoff_scope(),
            snapshot=DIGEST_1,
        )
        await runner.submit_handoff_candidates(
            session_id=SESS_A,
            task_id=c3.task_id,
            generation=2,
            snapshot=DIGEST_1,
            preview_digest=DIGEST_2,
            items=(
                HandoffCandidateSpec(
                    slot=1,
                    section="rule",
                    verified=True,
                    user_edited=False,
                    old_refs=(AuditDocCitationRef("doc_v1", "chk_old_1"),),
                    meeting_refs=(),
                    new_refs=(),
                    gap_codes=(),
                ),
            ),
        )
        p3 = (
            await runner.get_status(session_id=SESS_A, task_id=c3.task_id, generation=2)
        ).pause_id
        assert p3 is not None
        tracker.invalidate_meeting("mtg_28")
        with pytest.raises(AgentError) as e_inv:
            await runner.resume_handoff_task(
                session_id=SESS_A,
                task_id=c3.task_id,
                generation=2,
                snapshot=DIGEST_1,
                pause_id=p3,
                action="issue_copy_permit",
                preview_digest=DIGEST_2,
            )
        assert (e_inv.value.status_code, e_inv.value.code) == (
            409,
            AgentErrorCode.AGENT_STALE,
        )
        assert store.active_count() == 0

        await runner.shutdown()
        await runner3.shutdown()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# W32-03-01: Real async LangGraph HandoffGraphSession (zero mock fallback)
# ---------------------------------------------------------------------------


def test_w32_03_01_real_langgraph_handoff_graph_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not probe_handoff_runtime():
        pytest.skip("langgraph runtime not installed in this environment")

    async def _run() -> None:
        # 1. Always enters WAITING_INPUT even when all items verified=True; issue_copy_permit -> DONE
        g = create_handoff_graph(generation=1)
        status, wait_slots, steps = await g.start(
            slots=(1, 2),
            generation=1,
            section_codes=(SECTION_RULE, SECTION_ACCEPTANCE),
            verified_flags=(True, True),
            user_edited_flags=(False, False),
            has_gap_flags=(False, False),
            has_ref_flags=(True, True),
        )
        assert status == "WAITING_INPUT"
        assert wait_slots == (1, 2)
        assert steps <= 16

        ckpt = g.dump_checkpoint_text()
        for sentinel in (
            DIGEST_1,
            DIGEST_2,
            "doc_v1",
            "doc_sk-20261230_v4",
            "mtg_28",
            "utt_1",
            "unknown_payment_state",
            "receipt",
            "handoff_text",
            "C:\\",
        ):
            assert sentinel not in ckpt

        res_status, res_pending, res_steps = await g.resume(
            selected_slots=(), action="issue_copy_permit"
        )
        assert res_status == "DONE"
        assert res_pending == ()
        assert res_steps <= 16
        assert await g.aclose() is True

        # 2. reselect & cancel -> CANCELLED
        for gen_idx, act in ((2, "reselect"), (3, "cancel")):
            gx = HandoffGraphSession(generation=gen_idx)
            sx, px, _ = await gx.start(
                slots=(1,),
                generation=gen_idx,
                section_codes=(SECTION_PENDING,),
                verified_flags=(False,),
                user_edited_flags=(True,),
                has_gap_flags=(True,),
                has_ref_flags=(False,),
            )
            assert (sx, px) == ("WAITING_INPUT", (1,))
            rs, rp, rsteps = await gx.resume(selected_slots=(), action=act)
            assert (rs, rp) == ("CANCELLED", ())
            assert rsteps <= 16
            assert await gx.aclose() is True

        # 3. Direct graph-node anti-trust check: SECTION_GOAL with verified=False and has_ref=False -> 422
        g_bad = create_handoff_graph(generation=4)
        with pytest.raises(AgentError) as e_bad:
            await g_bad.start(
                slots=(1,),
                generation=4,
                section_codes=(SECTION_GOAL,),
                verified_flags=(False,),
                user_edited_flags=(False,),
                has_gap_flags=(True,),
                has_ref_flags=(False,),
            )
        assert (e_bad.value.status_code, e_bad.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )
        assert await g_bad.aclose() is True

    asyncio.run(_run())

    # 4. Step cap > 16 raises 500 INTERNAL_ERROR
    import app.agent.tasks.handoff as hnd_mod
    from app.agent.runtime import GraphUnavailableError

    with pytest.raises(AgentError) as e_steps:
        hnd_mod._next_step(16)
    assert (e_steps.value.status_code, e_steps.value.code) == (
        500,
        AgentErrorCode.INTERNAL_ERROR,
    )

    # 5. Missing optional langgraph fails closed with 503 AGENT_UNAVAILABLE
    def _boom() -> Any:
        raise GraphUnavailableError("missing")

    monkeypatch.setattr(hnd_mod, "_load_langgraph", _boom)
    assert hnd_mod.probe_handoff_runtime() is False
    with pytest.raises(AgentError) as e_unavail:
        hnd_mod.create_handoff_graph(generation=1)
    assert (e_unavail.value.status_code, e_unavail.value.code) == (
        503,
        AgentErrorCode.AGENT_UNAVAILABLE,
    )
