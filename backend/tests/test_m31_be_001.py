"""Comprehensive tests for Wave 31 Batch II `M31-BE-001` (validation backend & guards).

Covers `W31-04-01..04`:
- Default fail-closed build flags, 14-field `w31.1` `/capabilities` (no `local_files`),
  dependency chain (W28+W29+W30), J4 mutual exclusion (`ConfigError`), lazy-import isolation
- `guards.py`: forbidden keys (`code/snippet/file_path/grant_id/command/...`),
  case-insensitive Windows/UNC/device/`file://`/POSIX paths, Markdown fences,
  command injection signatures, controlled `gap_codes`, empty `details: {}` & zero echo;
  MUST ONLY run in `validation` branch AFTER unenabled-build 404 gate
- `ReadOnlyValidationScopeAdapter`: `w31.1` 7-element `meeting_proj` digest (`+08:00` vs `Z`,
  title/time drift -> 409, speaker_name invariance, unselected doc sentinel 0 reads),
  create-time qualification 422 (no 409 leak), pre-read 400/6000 & post-read 240k/600k 413 budgets
- `ValidationGraphSession` (4-node LangGraph + `InMemorySaver`, 16-step cap, zero sentinel
  checkpoints) & structural anti-trust contradiction gate (`determinable=true` contradictions -> 422,
  pending/gap items forced to `WAITING_INPUT`, `keep_pending` stays pending)
- Shared single-lock `AgentTaskRunner` (global 2 slots across `prepare`/`audit`/`lineage`/`validation`,
  `SelectionDependencyTracker` + `on_delete(mid)` propagation, immediate `unregister` on terminal)
- `meeting_copilot_backend.spec` AST 5-part symmetric isolation verification
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import logging
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.agent import (
    W31_VALIDATION_BUILD_DEFAULT,
    is_w28_agent_build,
    is_w29_audit_build,
    is_w30_lineage_build,
    is_w31_validation_build,
)
from app.agent.dependencies import SelectionDependencyTracker
from app.agent.guards import (
    FORBIDDEN_VALIDATION_KEYS,
    guard_validation_value,
    validate_gap_codes,
)
from app.agent.registry import (
    CAPABILITIES_PAYLOAD,
    SUPPORTED_KINDS_W31,
    W29_CAPABILITIES_PAYLOAD,
    W30_CAPABILITIES_PAYLOAD,
    W31_CAPABILITIES_PAYLOAD,
    assemble_agent_registry,
    get_capabilities_payload,
    get_registered_entry,
)
from app.agent.runner import AgentTaskRunner
from app.agent.scope import (
    ReadOnlyValidationScopeAdapter,
    compute_w31_canonical_digest,
    validate_validation_scope_ref,
)
from app.agent.state import (
    AgentError,
    AgentErrorCode,
    AuditDocCitationRef,
    AuditDocRef,
    CandidateRef,
    CandidateSpec,
    PrepareScopeRef,
    TaskState,
    ValidationCandidateSpec,
    ValidationScopeRef,
)
from app.agent.tasks.validation import (
    CATEGORY_BOUNDARY,
    CATEGORY_EXCEPTION,
    CATEGORY_PENDING,
    CATEGORY_POSITIVE,
    ValidationGraphSession,
    classify_validation_items,
    create_validation_graph,
    probe_validation_runtime,
)
from app.api.agent_schemas import (
    parse_create_payload,
    parse_validation_candidates_payload,
    parse_validation_resume_payload,
)
from app.api.routes_agent import AgentRoutesMiddleware
from app.core.config import ConfigError, RuntimeConfig

FIXED_NOW = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
TOKEN = "test-token-w31-" + "a" * 32
SESS_A = "a" * 32
SESS_B = "b" * 32
SESS_C = "c" * 32
REQ_1 = "1" * 32
REQ_2 = "2" * 32
REQ_3 = "3" * 32
REQ_4 = "4" * 32
SPEC_PATH = Path(__file__).resolve().parent.parent / "meeting_copilot_backend.spec"
REPO_ROOT = Path(__file__).resolve().parents[2]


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
        self.started = False
        self.resumed = False
        self.last_pending: tuple[int, ...] = ()

    async def start(
        self,
        *,
        slots: tuple[int, ...],
        generation: int,
        category_codes: tuple[int, ...],
        determinable_flags: tuple[bool, ...],
        four_tuple_flags: tuple[bool, ...],
        has_gap_flags: tuple[bool, ...],
    ) -> tuple[str, tuple[int, ...], int]:
        self.started = True
        pending = tuple(
            s
            for s, cc, det, four, gap in zip(
                slots, category_codes, determinable_flags, four_tuple_flags, has_gap_flags
            )
            if (not det) or cc == CATEGORY_PENDING or gap or (not four)
        )
        self.last_pending = pending
        if not pending:
            return ("DONE", (), 2)
        return ("WAITING_INPUT", pending, 3)

    async def resume(
        self, *, selected_slots: tuple[int, ...], action: str
    ) -> tuple[str, tuple[int, ...], int]:
        self.resumed = True
        if action == "keep_pending":
            return ("DONE", self.last_pending, 4)
        return ("CANCELLED", (), 4)

    async def aclose(self) -> bool:
        self.closed = True
        return True


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _make_fixture(*, tz_plus8: bool = False) -> tuple[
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

    kbs = {"kb_w31": FakeKB("kb_w31", "订单超时知识库")}
    doc_v1 = FakeDocMeta("doc_v1", "kb_w31", "v1", chunk_count=1)
    doc_v4 = FakeDocMeta("doc_v4", "kb_w31", "v4", chunk_count=1)
    doc_sentinel = FakeDocMeta("doc_sentinel", "kb_w31", "v99", chunk_count=1)
    docs = {"kb_w31": [doc_v1, doc_v4, doc_sentinel]}
    details = {
        "doc_v1": FakeDocDetail(
            "kb_w31",
            doc_v1,
            [FakeChunk("chk_old_1", "1.1", "普通订单 30 分钟未付款自动关闭")],
        ),
        "doc_v4": FakeDocDetail(
            "kb_w31",
            doc_v4,
            [FakeChunk("chk_new_1", "1.2", "秒杀订单 15 分钟未付款且查询未付则关单并释放库存")],
        ),
        "doc_sentinel": FakeDocDetail(
            "kb_w31",
            doc_sentinel,
            [FakeChunk("chk_sent_1", "9.9", "SENTINEL_UNSELECTED_DOC_BODY_W31")],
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
    kb_id: str = "kb_w31",
    old_doc_id: str = "doc_v1",
    new_doc_id: str = "doc_v4",
    meeting_id: str = "mtg_28",
    offset: int = 0,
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
    return compute_w31_canonical_digest(
        kb_id=kb_id,
        old_doc_proj=old_proj,
        meeting_proj=meeting_proj,
        new_doc_proj=new_proj,
    )


def _validation_scope() -> ValidationScopeRef:
    return ValidationScopeRef(
        kb_id="kb_w31",
        old_doc=AuditDocRef("doc_v1", "v1"),
        meeting=PrepareScopeRef("mtg_28", 0),
        new_doc=AuditDocRef("doc_v4", "v4"),
    )


def _validation_scope_json() -> dict[str, Any]:
    return {
        "kb_id": "kb_w31",
        "old_doc": {"doc_id": "doc_v1", "version": "v1"},
        "meeting": {"meeting_id": "mtg_28", "offset": 0},
        "new_doc": {"doc_id": "doc_v4", "version": "v4"},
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
) -> ReadOnlyValidationScopeAdapter:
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

    return ReadOnlyValidationScopeAdapter(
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
        pytest.skip(f"app.main optional audio runtime not available in this Python env: {exc.name}")


# ---------------------------------------------------------------------------
# W31-04-02: Default flags, 14-field capabilities, registry, lazy imports
# ---------------------------------------------------------------------------


def test_w31_04_02_capabilities_14_fields_no_local_files_and_registry_chain() -> None:
    assert W31_VALIDATION_BUILD_DEFAULT is False
    assert is_w28_agent_build() is False
    assert is_w29_audit_build() is False
    assert is_w30_lineage_build() is False
    assert is_w31_validation_build() is False

    assert len(W31_CAPABILITIES_PAYLOAD) == 14
    assert W31_CAPABILITIES_PAYLOAD == {
        "version": "w31.1",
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
    }
    assert "local_files" not in W31_CAPABILITIES_PAYLOAD
    assert SUPPORTED_KINDS_W31 == frozenset({"prepare", "audit", "lineage", "validation"})

    assert get_capabilities_payload() == CAPABILITIES_PAYLOAD
    assert get_capabilities_payload(audit_enabled=True) == W29_CAPABILITIES_PAYLOAD
    assert get_capabilities_payload(audit_enabled=True, lineage_enabled=True) == W30_CAPABILITIES_PAYLOAD
    assert (
        get_capabilities_payload(
            audit_enabled=True, lineage_enabled=True, validation_enabled=True
        )
        == W31_CAPABILITIES_PAYLOAD
    )
    assert get_capabilities_payload(audit_enabled=True, lineage_enabled=False, validation_enabled=True) == W29_CAPABILITIES_PAYLOAD

    assert get_registered_entry("validation") is None
    assert get_registered_entry("validation", audit_enabled=True, lineage_enabled=False, validation_enabled=True) is None
    assert get_registered_entry("validation", audit_enabled=True, lineage_enabled=True, validation_enabled=False) is None
    entry = get_registered_entry("validation", audit_enabled=True, lineage_enabled=True, validation_enabled=True)
    assert entry is not None and entry.kind == "validation" and entry.version == "w31.1"

    async def noop(*_a: Any, **_kw: Any) -> None:
        return None

    with pytest.raises(ValueError):
        assemble_agent_registry(
            prepare_enabled=True,
            audit_enabled=True,
            lineage_enabled=False,
            validation_enabled=True,
        )
    with pytest.raises(ValueError):
        assemble_agent_registry(
            prepare_enabled=True,
            audit_enabled=False,
            lineage_enabled=False,
            validation_enabled=True,
        )

    reg = assemble_agent_registry(
        prepare_enabled=True,
        audit_enabled=True,
        lineage_enabled=True,
        validation_enabled=True,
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
    )
    assert reg.capabilities_payload() == W31_CAPABILITIES_PAYLOAD
    assert reg.enabled_kinds() == SUPPORTED_KINDS_W31


def test_w31_04_02_lazy_import_isolation_in_subprocess() -> None:
    sub = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "import app.agent, app.agent.registry, app.agent.runner, app.agent.scope, "
                "app.api.agent_schemas, app.api.routes_agent; "
                "assert 'app.agent.guards' not in sys.modules; "
                "assert 'app.agent.tasks.validation' not in sys.modules"
            ),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert sub.returncode == 0, sub.stderr or sub.stdout


# ---------------------------------------------------------------------------
# W31-04-02: w31.1 7-tuple meeting_proj digest, drift -> 409, sentinel 0 read
# ---------------------------------------------------------------------------


def test_w31_04_02_w31_canonical_digest_7_tuple_and_drift_409() -> None:
    async def _run() -> None:
        # 1. +08:00 and Z produce identical w31.1 digest; speaker_name is invariant; sentinel unread.
        kbs_z, docs_z, details_z, mtgs_z, utts_z = _make_fixture(tz_plus8=False)
        kbs_8, docs_8, details_8, mtgs_8, utts_8 = _make_fixture(tz_plus8=True)
        utts_8["mtg_28"][0].speaker_name = "修改后的昵称"

        digest_z = _compute_fixture_digest(kbs_z, docs_z, details_z, mtgs_z, utts_z)
        digest_8 = _compute_fixture_digest(kbs_8, docs_8, details_8, mtgs_8, utts_8)
        assert digest_z == digest_8

        doc_reads: list[str] = []
        ad = _make_adapter(kbs_8, docs_8, details_8, mtgs_8, utts_8, doc_read_log=doc_reads)
        verified = await ad.read_and_verify(_validation_scope(), digest_z, deadline_ms=1e15)
        assert verified.digest == digest_z
        assert "doc_sentinel" not in doc_reads
        assert set(doc_reads) == {"doc_v1", "doc_v4"}

        # 2. title=None normalizes to ""
        mtgs_none = dict(mtgs_z)
        mtgs_none["mtg_28"] = FakeMeeting(
            "mtg_28", None, started_at=mtgs_z["mtg_28"].started_at, ended_at=mtgs_z["mtg_28"].ended_at, utterance_count=2
        )
        d_none = _compute_fixture_digest(kbs_z, docs_z, details_z, mtgs_none, utts_z)
        assert d_none != digest_z
        ad_none = _make_adapter(kbs_z, docs_z, details_z, mtgs_none, utts_z)
        v_none = await ad_none.read_and_verify(_validation_scope(), d_none, deadline_ms=1e15)
        assert v_none.digest == d_none

        # 3. Title / started_at / ended_at drift during pre/post read -> 409 AGENT_STALE
        for field, new_val in (
            ("title", "篡改后的标题"),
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
            with pytest.raises(AgentError) as exc_info:
                await ad_drift.verify_scope(_validation_scope(), digest_z, deadline_ms=1e15)
            assert (exc_info.value.status_code, exc_info.value.code) == (
                409,
                AgentErrorCode.AGENT_STALE,
            )

        # 4. Title or timestamp drift BEFORE reread -> 409 AGENT_STALE
        for field, new_val in (
            ("title", "会后被改名"),
            ("started_at", "2026-12-28T06:05:00Z"),
            ("ended_at", "2026-12-28T06:30:00Z"),
        ):
            k, d, det, m, u = _make_fixture()
            setattr(m["mtg_28"], field, new_val)
            ad_reread = _make_adapter(k, d, det, m, u)
            with pytest.raises(AgentError) as exc_re:
                await ad_reread.verify_reread_scope(_validation_scope(), digest_z, deadline_ms=1e15)
            assert (exc_re.value.status_code, exc_re.value.code) == (
                409,
                AgentErrorCode.AGENT_STALE,
            )

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# W31-04-04: Create-time 422 qualification vs 413 pre/post budgets
# ---------------------------------------------------------------------------


def test_w31_04_04_create_qualification_422_and_budgets_413() -> None:
    async def _run() -> None:
        base_k, base_d, base_det, base_m, base_u = _make_fixture()
        digest = _compute_fixture_digest(base_k, base_d, base_det, base_m, base_u)

        # Same doc ID -> 422
        with pytest.raises(AgentError) as e_same:
            validate_validation_scope_ref(
                ValidationScopeRef(
                    kb_id="kb_w31",
                    old_doc=AuditDocRef("doc_v1", "v1"),
                    meeting=PrepareScopeRef("mtg_28", 0),
                    new_doc=AuditDocRef("doc_v1", "v4"),
                )
            )
        assert (e_same.value.status_code, e_same.value.code) == (422, AgentErrorCode.VALIDATION_ERROR)

        # Qualification errors during create (is_reread=False) MUST return 422, NEVER 409;
        # during reread (is_reread=True) return 409 AGENT_STALE.
        mutators = [
            lambda k, d, det, m, u: k.clear(),
            lambda k, d, det, m, u: setattr(k["kb_w31"], "enabled", False),
            lambda k, d, det, m, u: setattr(k["kb_w31"], "is_mock", True),
            lambda k, d, det, m, u: d["kb_w31"].remove(d["kb_w31"][1]),
            lambda k, d, det, m, u: setattr(d["kb_w31"][0], "enabled", False),
            lambda k, d, det, m, u: setattr(d["kb_w31"][1], "status", "indexing"),
            lambda k, d, det, m, u: setattr(d["kb_w31"][0], "is_mock", True),
            lambda k, d, det, m, u: setattr(d["kb_w31"][0], "chunk_count", 0),
            lambda k, d, det, m, u: m.clear(),
            lambda k, d, det, m, u: setattr(m["mtg_28"], "is_mock", True),
            lambda k, d, det, m, u: setattr(m["mtg_28"], "status", "recording"),
            lambda k, d, det, m, u: setattr(m["mtg_28"], "source_mode", "replay"),
            lambda k, d, det, m, u: setattr(m["mtg_28"], "utterance_count", 0),
            lambda k, d, det, m, u: setattr(m["mtg_28"], "ended_at", "2030-01-01T00:00:00Z"),
            lambda k, d, det, m, u: setattr(m["mtg_28"], "started_at", "2026-12-28T06:30:00Z"),
        ]
        for mut in mutators:
            k, d, det, m, u = _make_fixture()
            mut(k, d, det, m, u)
            ad = _make_adapter(k, d, det, m, u)
            with pytest.raises(AgentError) as e_create:
                await ad.verify_scope(_validation_scope(), digest, deadline_ms=1e15)
            assert (e_create.value.status_code, e_create.value.code) == (
                422,
                AgentErrorCode.VALIDATION_ERROR,
            )
            with pytest.raises(AgentError) as e_reread:
                await ad.verify_reread_scope(_validation_scope(), digest, deadline_ms=1e15)
            assert (e_reread.value.status_code, e_reread.value.code) == (
                409,
                AgentErrorCode.AGENT_STALE,
            )

        # Pre-read chunk budget > 400 -> 413 with ZERO body reads
        k1, d1, det1, m1, u1 = _make_fixture()
        d1["kb_w31"][0].chunk_count = 200
        d1["kb_w31"][1].chunk_count = 201
        doc_log: list[str] = []
        utt_log: list[str] = []
        ad1 = _make_adapter(k1, d1, det1, m1, u1, doc_read_log=doc_log, utt_read_log=utt_log)
        with pytest.raises(AgentError) as e_chunk:
            await ad1.verify_scope(_validation_scope(), digest, deadline_ms=1e15)
        assert (e_chunk.value.status_code, e_chunk.value.code) == (
            413,
            AgentErrorCode.AGENT_TOO_LARGE,
        )
        assert doc_log == [] and utt_log == []

        # Pre-read utterance budget > 6000 -> 413 with ZERO body reads
        k2, d2, det2, m2, u2 = _make_fixture()
        m2["mtg_28"].utterance_count = 6001
        doc_log2: list[str] = []
        utt_log2: list[str] = []
        ad2 = _make_adapter(k2, d2, det2, m2, u2, doc_read_log=doc_log2, utt_read_log=utt_log2)
        with pytest.raises(AgentError) as e_utt_cnt:
            await ad2.verify_scope(_validation_scope(), digest, deadline_ms=1e15)
        assert (e_utt_cnt.value.status_code, e_utt_cnt.value.code) == (
            413,
            AgentErrorCode.AGENT_TOO_LARGE,
        )
        assert doc_log2 == [] and utt_log2 == []

        # Post-read transcript UTF-16 > 240,000 -> 413
        k3, d3, det3, m3, u3 = _make_fixture()
        u3["mtg_28"][0].text = "中" * 240_001
        ad3 = _make_adapter(k3, d3, det3, m3, u3)
        with pytest.raises(AgentError) as e_tr_utf16:
            await ad3.verify_scope(_validation_scope(), digest, deadline_ms=1e15)
        assert (e_tr_utf16.value.status_code, e_tr_utf16.value.code) == (
            413,
            AgentErrorCode.AGENT_TOO_LARGE,
        )

        # Post-read total UTF-16 (transcript + old_doc + new_doc) > 600,000 -> 413
        k4, d4, det4, m4, u4 = _make_fixture()
        det4["doc_v1"].chunks[0].content = "旧" * 300_001
        det4["doc_v4"].chunks[0].content = "新" * 300_000
        ad4 = _make_adapter(k4, d4, det4, m4, u4)
        with pytest.raises(AgentError) as e_tot_utf16:
            await ad4.verify_scope(_validation_scope(), digest, deadline_ms=1e15)
        assert (e_tot_utf16.value.status_code, e_tot_utf16.value.code) == (
            413,
            AgentErrorCode.AGENT_TOO_LARGE,
        )

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# W31-04-03: guards.py + schema + anti-trust contradictions + zero echo
# ---------------------------------------------------------------------------


def test_w31_04_03_guards_keys_paths_fences_commands_and_zero_echo() -> None:
    # 1. Forbidden keys (including case variants)
    for bad_key in sorted(FORBIDDEN_VALIDATION_KEYS) + ["filePath", "localPath", "grantId", "materialRef", "sourceCode"]:
        with pytest.raises(AgentError) as exc_info:
            guard_validation_value({bad_key: "benign"})
        assert (exc_info.value.status_code, exc_info.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )
        payload = exc_info.value.to_payload()
        assert payload == {
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "请求参数不符合契约",
                "details": {},
            }
        }
        assert "benign" not in json.dumps(payload, ensure_ascii=False)
        if bad_key != "code":
            assert bad_key not in json.dumps(payload, ensure_ascii=False)

    # 2. Case-insensitive path / UNC / device / file:// / POSIX / fence / command sentinels
    sentinel_strings = [
        "C:\\repo\\order.ts",
        "d:/project/app.py",
        "\\\\fileserver\\share\\secret.ts",
        "\\\\.\\COM1",
        "\\\\?\\C:\\secret.ts",
        "file:///C:/repo/order.ts",
        "FILE:///etc/passwd",
        "/Users/alice/app.ts",
        "/users/alice/app.ts",
        "/home/dev/order.py",
        "/ETC/passwd",
        "/var/log/syslog",
        "/proc/self/environ",
        "```ts\nconst timeout = 15;\n```",
        "rm -rf /tmp/x",
        "RM -RF .",
        "powershell -NoProfile -Command whoami",
        "PowerShell ",
        "CMD.EXE /c dir",
        "subprocess.Popen(['ls'])",
        "os.system('id')",
        "eval('1+1')",
        "EVAL (x)",
    ]
    for s in sentinel_strings:
        with pytest.raises(AgentError) as exc_info:
            guard_validation_value({"version": s})
        assert (exc_info.value.status_code, exc_info.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )
        err_json = json.dumps(exc_info.value.to_payload(), ensure_ascii=False)
        assert exc_info.value.to_payload()["error"]["details"] == {}
        assert s not in err_json

    # 3. Direct HTTP middleware enforcement on POST /tasks, /candidates, /resume
    async def _run_http() -> None:
        k, d, det, m, u = _make_fixture()
        digest = _compute_fixture_digest(k, d, det, m, u)
        ad = _make_adapter(k, d, det, m, u)

        async def noop(*_a: Any, **_kw: Any) -> None:
            return None

        runner = AgentTaskRunner(
            scope_verifier=noop,
            candidate_verifier=noop,
            graph_factory=FakePrepareGraph,
            audit_enabled=True,
            audit_scope_verifier=noop,
            audit_candidate_verifier=noop,
            audit_graph_factory=FakePrepareGraph,
            lineage_enabled=True,
            lineage_scope_verifier=noop,
            lineage_candidate_verifier=noop,
            lineage_graph_factory=FakeValidationGraph,
            validation_enabled=True,
            validation_scope_verifier=ad.verify_scope,
            validation_reread_scope_verifier=ad.verify_reread_scope,
            validation_candidate_verifier=ad.verify_candidates,
            validation_graph_factory=FakeValidationGraph,
        )

        async def fallback_app(_s: Any, _r: Any, _se: Any) -> None:
            raise AssertionError("should not fall through")

        mw = AgentRoutesMiddleware(
            fallback_app,
            runner=runner,
            token=TOKEN,
            runtime_probe=lambda: True,
            audit_enabled=True,
            lineage_enabled=True,
            validation_enabled=True,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=mw), base_url="http://test"
        ) as client:
            # Unknown key `code` on create when validation enabled -> 422 empty details zero echo
            r_bad_key = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": REQ_1,
                    "kind": "validation",
                    "generation": 1,
                    "scope": _validation_scope_json(),
                    "snapshot": digest,
                    "code": "const TIMEOUT_MS = 1800000;",
                },
            )
            assert r_bad_key.status_code == 422
            assert r_bad_key.json()["error"]["code"] == "VALIDATION_ERROR"
            assert r_bad_key.json()["error"]["details"] == {}
            assert "TIMEOUT_MS" not in r_bad_key.text

            # Path sentinel inside old_doc.version -> 422 zero echo
            bad_scope = _validation_scope_json()
            bad_scope["old_doc"]["version"] = "C:\\secret\\order.ts"
            r_bad_path = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": REQ_1,
                    "kind": "validation",
                    "generation": 1,
                    "scope": bad_scope,
                    "snapshot": digest,
                },
            )
            assert r_bad_path.status_code == 422
            assert r_bad_path.json()["error"]["details"] == {}
            assert "order.ts" not in r_bad_path.text

            # Valid create
            r_ok = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": REQ_1,
                    "kind": "validation",
                    "generation": 1,
                    "scope": _validation_scope_json(),
                    "snapshot": digest,
                },
            )
            assert r_ok.status_code == 201
            tid = r_ok.json()["task_id"]

            # Candidates with `grant_id` or `file_path` -> 422
            r_cand_bad = await client.post(
                f"/api/v1/agent/tasks/{tid}/candidates",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 1,
                    "snapshot": digest,
                    "grant_id": "g" * 32,
                    "items": [
                        {
                            "slot": 1,
                            "category": "pending",
                            "determinable": False,
                            "four_tuple_complete": False,
                            "old_refs": [{"doc_id": "doc_v1", "chunk_id": "chk_old_1"}],
                            "meeting_refs": [],
                            "new_refs": [],
                            "gap_codes": ["missing_premise"],
                        }
                    ],
                },
            )
            assert r_cand_bad.status_code == 422
            assert r_cand_bad.json()["error"]["details"] == {}

            # Valid pending candidate -> WAITING_INPUT
            r_cand_ok = await client.post(
                f"/api/v1/agent/tasks/{tid}/candidates",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 1,
                    "snapshot": digest,
                    "items": [
                        {
                            "slot": 1,
                            "category": "pending",
                            "determinable": False,
                            "four_tuple_complete": False,
                            "old_refs": [{"doc_id": "doc_v1", "chunk_id": "chk_old_1"}],
                            "meeting_refs": [{"row": 0, "utterance_id": "utt_1"}],
                            "new_refs": [{"doc_id": "doc_v4", "chunk_id": "chk_new_1"}],
                            "gap_codes": ["missing_retry_policy"],
                        }
                    ],
                },
            )
            assert r_cand_ok.status_code == 200
            st = (
                await client.get(
                    f"/api/v1/agent/tasks/{tid}", headers=_agent_headers(SESS_A, generation=1)
                )
            ).json()

            # Resume with `command` extra key or `file://` sentinel -> 422
            r_res_bad = await client.post(
                f"/api/v1/agent/tasks/{tid}/resume",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 1,
                    "snapshot": digest,
                    "pause_id": st["pause_id"],
                    "action": "keep_pending",
                    "command": "powershell -c ls",
                },
            )
            assert r_res_bad.status_code == 422
            assert r_res_bad.json()["error"]["details"] == {}

        await runner.shutdown()

    asyncio.run(_run_http())


def test_w31_04_03_gap_codes_antitrust_contradictions_and_bounds() -> None:
    k, d, det, m, u = _make_fixture()
    digest = _compute_fixture_digest(k, d, det, m, u)

    # Controlled gap_codes: unique ^[a-z][a-z0-9_]{1,63}$, max 8
    assert validate_gap_codes(["missing_premise", "unknown_payment_state"]) == (
        "missing_premise",
        "unknown_payment_state",
    )
    assert validate_gap_codes([f"gap_{i}" for i in range(8)]) == tuple(f"gap_{i}" for i in range(8))
    for bad_gaps in (
        ["a"],  # length 1 < 2
        ["Bad_Gap"],  # uppercase
        ["1abc"],  # starts with digit
        ["has-hyphen"],  # hyphen
        ["a" * 65],  # length 65 > 64
        ["dup_gap", "dup_gap"],  # duplicate
        [f"gap_{i}" for i in range(9)],  # > 8
        ["/etc/passwd"],  # path
    ):
        with pytest.raises(AgentError) as exc_info:
            validate_gap_codes(bad_gaps)
        assert (exc_info.value.status_code, exc_info.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )

    def _base_item(**overrides: Any) -> dict[str, Any]:
        item: dict[str, Any] = {
            "slot": 1,
            "category": "positive",
            "determinable": True,
            "four_tuple_complete": True,
            "old_refs": [{"doc_id": "doc_v1", "chunk_id": "chk_old_1"}],
            "meeting_refs": [{"row": 0, "utterance_id": "utt_1"}],
            "new_refs": [{"doc_id": "doc_v4", "chunk_id": "chk_new_1"}],
            "gap_codes": [],
        }
        item.update(overrides)
        return item

    # Anti-trust contradiction cases -> 422
    for contradiction in (
        _base_item(determinable=True, four_tuple_complete=False),
        _base_item(determinable=True, category="pending"),
        _base_item(determinable=True, gap_codes=["missing_premise"]),
    ):
        with pytest.raises(AgentError) as exc_c:
            parse_validation_candidates_payload(
                {"generation": 1, "snapshot": digest, "items": [contradiction]}
            )
        assert (exc_c.value.status_code, exc_c.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )

        # Also rejected directly in classify_validation_items
        spec = ValidationCandidateSpec(
            slot=1,
            category=contradiction["category"],
            determinable=contradiction["determinable"],
            four_tuple_complete=contradiction["four_tuple_complete"],
            old_refs=(AuditDocCitationRef("doc_v1", "chk_old_1"),),
            meeting_refs=(CandidateRef(0, "utt_1"),),
            new_refs=(AuditDocCitationRef("doc_v4", "chk_new_1"),),
            gap_codes=tuple(contradiction["gap_codes"]),
        )
        with pytest.raises(AgentError) as exc_cls:
            classify_validation_items((spec,))
        assert (exc_cls.value.status_code, exc_cls.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )

    # Structural bounds: empty items, >64 items, duplicate refs, >32 refs, zero refs, invalid action
    with pytest.raises(AgentError):
        parse_validation_candidates_payload({"generation": 1, "snapshot": digest, "items": []})
    with pytest.raises(AgentError):
        parse_validation_candidates_payload(
            {
                "generation": 1,
                "snapshot": digest,
                "items": [_base_item(slot=i) for i in range(1, 66)],
            }
        )
    with pytest.raises(AgentError):
        parse_validation_candidates_payload(
            {
                "generation": 1,
                "snapshot": digest,
                "items": [
                    _base_item(
                        old_refs=[
                            {"doc_id": "doc_v1", "chunk_id": "chk_old_1"},
                            {"doc_id": "doc_v1", "chunk_id": "chk_old_1"},
                        ]
                    )
                ],
            }
        )
    with pytest.raises(AgentError):
        parse_validation_candidates_payload(
            {
                "generation": 1,
                "snapshot": digest,
                "items": [
                    _base_item(
                        old_refs=[{"doc_id": "doc_v1", "chunk_id": f"c_{i}"} for i in range(33)]
                    )
                ],
            }
        )
    with pytest.raises(AgentError):
        parse_validation_candidates_payload(
            {
                "generation": 1,
                "snapshot": digest,
                "items": [
                    _base_item(old_refs=[], meeting_refs=[], new_refs=[]),
                ],
            }
        )
    with pytest.raises(AgentError):
        parse_validation_resume_payload(
            {
                "generation": 1,
                "snapshot": digest,
                "pause_id": REQ_1,
                "action": "force_confirm",
            }
        )

    # 64 realistic slots fit well under 65,536 B
    payload_64 = {
        "generation": 1,
        "snapshot": digest,
        "items": [_base_item(slot=i) for i in range(1, 65)],
    }
    assert len(json.dumps(payload_64, separators=(",", ":")).encode("utf-8")) < 65_536
    parsed_64 = parse_validation_candidates_payload(payload_64)
    assert len(parsed_64.items) == 64

    # Out-of-range row / unknown chunk_id rejected with 422 by ReadOnlyValidationScopeAdapter
    async def _run_refs() -> None:
        ad = _make_adapter(k, d, det, m, u)
        bad_chunk = (
            ValidationCandidateSpec(
                slot=1,
                category="positive",
                determinable=True,
                four_tuple_complete=True,
                old_refs=(AuditDocCitationRef("doc_v1", "chk_nonexistent"),),
                meeting_refs=(),
                new_refs=(),
                gap_codes=(),
            ),
        )
        with pytest.raises(AgentError) as e_chk:
            await ad.verify_candidates(_validation_scope(), digest, bad_chunk, deadline_ms=1e15)
        assert (e_chk.value.status_code, e_chk.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )

        bad_utt = (
            ValidationCandidateSpec(
                slot=1,
                category="positive",
                determinable=True,
                four_tuple_complete=True,
                old_refs=(),
                meeting_refs=(CandidateRef(0, "utt_wrong"),),
                new_refs=(),
                gap_codes=(),
            ),
        )
        with pytest.raises(AgentError) as e_utt:
            await ad.verify_candidates(_validation_scope(), digest, bad_utt, deadline_ms=1e15)
        assert (e_utt.value.status_code, e_utt.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )

    asyncio.run(_run_refs())


# ---------------------------------------------------------------------------
# W31-04-04: Unenabled 404 before parse_create_payload & create_app J4 mutex
# ---------------------------------------------------------------------------


def test_w31_04_04_unenabled_404_before_parse_even_with_code() -> None:
    async def _run() -> None:
        async def noop(*_a: Any, **_kw: Any) -> None:
            return None

        runner = AgentTaskRunner(
            scope_verifier=noop,
            candidate_verifier=noop,
            graph_factory=FakePrepareGraph,
            audit_enabled=True,
            audit_scope_verifier=noop,
            audit_candidate_verifier=noop,
            audit_graph_factory=FakePrepareGraph,
            lineage_enabled=True,
            lineage_scope_verifier=noop,
            lineage_candidate_verifier=noop,
            lineage_graph_factory=FakeValidationGraph,
            validation_enabled=False,
        )

        async def fallback_app(_s: Any, _r: Any, _se: Any) -> None:
            raise AssertionError("should not fall through")

        for iter_idx, (aud_flag, lin_flag, expected_ver) in enumerate(
            (
                (False, False, "w28.1"),
                (True, False, "w29.1"),
                (True, True, "w30.1"),
            ),
            start=1,
        ):
            mw = AgentRoutesMiddleware(
                fallback_app,
                runner=runner,
                token=TOKEN,
                runtime_probe=lambda: True,
                audit_enabled=aud_flag,
                lineage_enabled=lin_flag,
                validation_enabled=False,
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=mw), base_url="http://test"
            ) as client:
                cap = await client.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
                assert cap.status_code == 200
                assert cap.json()["version"] == expected_ver
                assert "checks" not in cap.json()
                assert "local_files" not in cap.json()

                # Even with unknown `code` & `file_path` & illegal scope, MUST return 404 (not 422)!
                r_pre = await client.post(
                    "/api/v1/agent/tasks",
                    headers=_agent_headers(SESS_A),
                    json={
                        "request_id": REQ_1,
                        "kind": "validation",
                        "generation": iter_idx,
                        "scope": {"illegal_extra": 123},
                        "code": "eval(1)",
                        "file_path": "C:\\secret\\a.ts",
                        "snapshot": "0" * 64,
                    },
                )
                assert r_pre.status_code == 404
                assert r_pre.json()["error"]["code"] == "NOT_FOUND"

                # Verify read_strict_json still accepts normal prepare payloads cleanly
                r_prep = await client.post(
                    "/api/v1/agent/tasks",
                    headers=_agent_headers(SESS_B),
                    json={
                        "request_id": f"{iter_idx + 1}" * 32,
                        "kind": "prepare",
                        "generation": iter_idx,
                        "scope": {"meeting_id": "mtg_28", "offset": 0},
                        "snapshot": "0" * 64,
                    },
                )
                assert r_prep.status_code == 201
                tid_p = r_prep.json()["task_id"]
                await client.delete(
                    f"/api/v1/agent/tasks/{tid_p}",
                    headers=_agent_headers(SESS_B, generation=iter_idx),
                )

        await runner.shutdown()

    asyncio.run(_run())


def test_w31_04_04_create_app_modes_j4_mutex_and_on_delete(tmp_path: Path) -> None:
    create_app = _try_import_create_app()

    async def _run() -> None:
        # 1. Default build (all off) -> 404
        app0 = create_app(_make_runtime_config(tmp_path, "m0"))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app0), base_url="http://test"
        ) as c0:
            r0 = await c0.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
            assert r0.status_code == 404

        # 2. Missing dependencies -> ConfigError
        for w28, w29, w30 in (
            (False, False, False),
            (True, False, False),
            (True, True, False),
        ):
            with pytest.raises(ConfigError):
                create_app(
                    _make_runtime_config(tmp_path, f"bad-{w28}-{w29}-{w30}"),
                    w28_agent_enabled=w28,
                    w29_audit_enabled=w29,
                    w30_lineage_enabled=w30,
                    w31_validation_enabled=True,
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
            )

        # 4. W28+W29+W30 without W31 -> stays w30.1 and intercepts kind="validation" with code as 404
        app30 = create_app(
            _make_runtime_config(tmp_path, "w30"),
            w28_agent_enabled=True,
            w29_audit_enabled=True,
            w30_lineage_enabled=True,
            w31_validation_enabled=False,
        )
        assert "validation" not in app30.state.w28_agent_registry.enabled_kinds()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app30), base_url="http://test"
        ) as c30:
            r_pre = await c30.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": REQ_1,
                    "kind": "validation",
                    "generation": 1,
                    "scope": _validation_scope_json(),
                    "code": "eval(1)",
                    "snapshot": "0" * 64,
                },
            )
            assert r_pre.status_code == 404
        await app30.state.w28_agent_runner.shutdown()

        # 5. W28+W29+W30+W31 -> shares tracker with on_delete(mid), w31.1 14-field capabilities
        app31 = create_app(
            _make_runtime_config(tmp_path, "w31"),
            w28_agent_enabled=True,
            w29_audit_enabled=True,
            w30_lineage_enabled=True,
            w31_validation_enabled=True,
        )
        assert app31.state.w30_dependency_tracker is not None
        tracker = app31.state.w30_dependency_tracker
        tracker.register(SESS_A, "val_del_test", frozenset({"mtg_del_w31"}))
        app31.state.v1enh_service._on_meeting_deleted("mtg_del_w31")
        assert tracker.is_invalidated("val_del_test") is True
        tracker.unregister("val_del_test")

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app31), base_url="http://test"
        ) as c31:
            rcap31 = await c31.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
            if probe_validation_runtime():
                assert rcap31.status_code == 200
                assert rcap31.json() == W31_CAPABILITIES_PAYLOAD
                assert len(rcap31.json()) == 14
                assert "local_files" not in rcap31.json()
            else:
                assert rcap31.status_code == 503
                assert rcap31.json()["error"]["code"] == "AGENT_UNAVAILABLE"

        assert not hasattr(app31.state, "memory")
        await app31.state.w28_agent_runner.shutdown()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# W31-04-01 & W31-04-02: Shared single-lock Runner, C3-A resume, tracker, zero sentinels
# ---------------------------------------------------------------------------


def test_w31_04_01_and_02_shared_runner_c3a_invalidation_and_zero_sentinels(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    async def _run() -> None:
        k, d, det, m, u = _make_fixture()
        digest = _compute_fixture_digest(k, d, det, m, u)
        tracker = SelectionDependencyTracker()
        reread_calls: list[str] = []

        ad = _make_adapter(k, d, det, m, u)

        async def reread_scope(scope: ValidationScopeRef, snap: str, dl: float) -> None:
            reread_calls.append(scope.meeting.meeting_id)
            await ad.verify_reread_scope(scope, snap, dl)

        async def prep_noop(*_a: Any, **_kw: Any) -> None:
            return None

        runner = AgentTaskRunner(
            scope_verifier=prep_noop,
            candidate_verifier=prep_noop,
            graph_factory=FakePrepareGraph,
            audit_enabled=True,
            audit_scope_verifier=prep_noop,
            audit_candidate_verifier=prep_noop,
            audit_graph_factory=FakePrepareGraph,
            lineage_enabled=True,
            lineage_scope_verifier=prep_noop,
            lineage_candidate_verifier=prep_noop,
            lineage_graph_factory=FakeValidationGraph,
            validation_enabled=True,
            validation_scope_verifier=ad.verify_scope,
            validation_reread_scope_verifier=reread_scope,
            validation_candidate_verifier=ad.verify_candidates,
            validation_graph_factory=FakeValidationGraph,
            dependency_tracker=tracker,
        )

        async def fallback_app(_s: Any, _r: Any, _se: Any) -> None:
            raise AssertionError("should not fall through")

        mw = AgentRoutesMiddleware(
            fallback_app,
            runner=runner,
            token=TOKEN,
            runtime_probe=lambda: True,
            audit_enabled=True,
            lineage_enabled=True,
            validation_enabled=True,
        )

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=mw), base_url="http://test"
        ) as client:
            # 1. Mixed validation (SESS_A) + prepare (SESS_B) share global 2-slot cap
            r_val = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": REQ_1,
                    "kind": "validation",
                    "generation": 1,
                    "scope": _validation_scope_json(),
                    "snapshot": digest,
                },
            )
            assert r_val.status_code == 201
            val_tid = r_val.json()["task_id"]
            assert tracker.active_count() == 1

            r_prep = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_B),
                json={
                    "request_id": REQ_1,
                    "kind": "prepare",
                    "generation": 1,
                    "scope": {"meeting_id": "mtg_28", "offset": 0},
                    "snapshot": digest,
                },
            )
            assert r_prep.status_code == 201
            prep_tid = r_prep.json()["task_id"]

            r_cap = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_C),
                json={
                    "request_id": REQ_1,
                    "kind": "validation",
                    "generation": 1,
                    "scope": _validation_scope_json(),
                    "snapshot": digest,
                },
            )
            assert r_cap.status_code == 429
            assert r_cap.json()["error"]["code"] == "AGENT_CAPACITY"

            # 2. Pure determinable cases go straight to DONE and IMMEDIATELY unregister tracker
            r_done = await client.post(
                f"/api/v1/agent/tasks/{val_tid}/candidates",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 1,
                    "snapshot": digest,
                    "items": [
                        {
                            "slot": 1,
                            "category": "positive",
                            "determinable": True,
                            "four_tuple_complete": True,
                            "old_refs": [{"doc_id": "doc_v1", "chunk_id": "chk_old_1"}],
                            "meeting_refs": [{"row": 0, "utterance_id": "utt_1"}],
                            "new_refs": [{"doc_id": "doc_v4", "chunk_id": "chk_new_1"}],
                            "gap_codes": [],
                        }
                    ],
                },
            )
            assert r_done.status_code == 200
            assert r_done.json()["state"] == "DONE"
            assert tracker.active_count() == 0

            # 3. Pending/gap item -> WAITING_INPUT -> keep_pending (1 reread, DONE preserving pending_slots)
            r_val2 = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": REQ_2,
                    "kind": "validation",
                    "generation": 2,
                    "scope": _validation_scope_json(),
                    "snapshot": digest,
                },
            )
            assert r_val2.status_code == 201
            val2_tid = r_val2.json()["task_id"]

            r_sub2 = await client.post(
                f"/api/v1/agent/tasks/{val2_tid}/candidates",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 2,
                    "snapshot": digest,
                    "items": [
                        {
                            "slot": 1,
                            "category": "positive",
                            "determinable": True,
                            "four_tuple_complete": True,
                            "old_refs": [{"doc_id": "doc_v1", "chunk_id": "chk_old_1"}],
                            "meeting_refs": [{"row": 0, "utterance_id": "utt_1"}],
                            "new_refs": [{"doc_id": "doc_v4", "chunk_id": "chk_new_1"}],
                            "gap_codes": [],
                        },
                        {
                            "slot": 2,
                            "category": "pending",
                            "determinable": False,
                            "four_tuple_complete": False,
                            "old_refs": [{"doc_id": "doc_v1", "chunk_id": "chk_old_1"}],
                            "meeting_refs": [],
                            "new_refs": [],
                            "gap_codes": ["missing_payment_rule"],
                        },
                    ],
                },
            )
            assert r_sub2.status_code == 200
            assert r_sub2.json()["state"] == "WAITING_INPUT"

            st2 = (
                await client.get(
                    f"/api/v1/agent/tasks/{val2_tid}",
                    headers=_agent_headers(SESS_A, generation=2),
                )
            ).json()
            assert st2["slots"] == [2]
            pause2 = st2["pause_id"]

            # Cross-task pause_id on SESS_B prepare -> 409 AGENT_CONFLICT
            await client.post(
                f"/api/v1/agent/tasks/{prep_tid}/candidates",
                headers=_agent_headers(SESS_B),
                json={
                    "generation": 1,
                    "snapshot": digest,
                    "items": [
                        {
                            "slot": 1,
                            "category": "pending",
                            "refs": [{"row": 0, "utterance_id": "utt_1"}],
                        }
                    ],
                },
            )
            r_xpause = await client.post(
                f"/api/v1/agent/tasks/{prep_tid}/resume",
                headers=_agent_headers(SESS_B),
                json={
                    "generation": 1,
                    "snapshot": digest,
                    "pause_id": pause2,
                    "selected_slots": [1],
                },
            )
            assert r_xpause.status_code == 409
            assert r_xpause.json()["error"]["code"] == "AGENT_CONFLICT"

            # keep_pending -> 1 reread, closed 5-key result, pending_slots=[2], tracker unregistered
            reread_calls.clear()
            r_kp = await client.post(
                f"/api/v1/agent/tasks/{val2_tid}/resume",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 2,
                    "snapshot": digest,
                    "pause_id": pause2,
                    "action": "keep_pending",
                },
            )
            assert r_kp.status_code == 200
            assert r_kp.json() == {
                "task_id": val2_tid,
                "generation": 2,
                "state": "DONE",
                "action": "keep_pending",
                "pending_slots": [2],
            }
            assert list(r_kp.json().keys()) == [
                "task_id",
                "generation",
                "state",
                "action",
                "pending_slots",
            ]
            assert len(reread_calls) == 1
            assert tracker.active_count() == 0

            # 4. reselect & cancel -> 0 rereads, CANCELLED, tracker unregistered
            for idx, act in enumerate(("reselect", "cancel"), start=3):
                rc = await client.post(
                    "/api/v1/agent/tasks",
                    headers=_agent_headers(SESS_A),
                    json={
                        "request_id": f"{idx}" * 32,
                        "kind": "validation",
                        "generation": idx,
                        "scope": _validation_scope_json(),
                        "snapshot": digest,
                    },
                )
                assert rc.status_code == 201
                tid_i = rc.json()["task_id"]
                await client.post(
                    f"/api/v1/agent/tasks/{tid_i}/candidates",
                    headers=_agent_headers(SESS_A),
                    json={
                        "generation": idx,
                        "snapshot": digest,
                        "items": [
                            {
                                "slot": 1,
                                "category": "boundary",
                                "determinable": False,
                                "four_tuple_complete": False,
                                "old_refs": [{"doc_id": "doc_v1", "chunk_id": "chk_old_1"}],
                                "meeting_refs": [],
                                "new_refs": [],
                                "gap_codes": ["unknown_cutoff"],
                            }
                        ],
                    },
                )
                st_i = (
                    await client.get(
                        f"/api/v1/agent/tasks/{tid_i}",
                        headers=_agent_headers(SESS_A, generation=idx),
                    )
                ).json()
                reread_calls.clear()
                rr = await client.post(
                    f"/api/v1/agent/tasks/{tid_i}/resume",
                    headers=_agent_headers(SESS_A),
                    json={
                        "generation": idx,
                        "snapshot": digest,
                        "pause_id": st_i["pause_id"],
                        "action": act,
                    },
                )
                assert rr.status_code == 200
                assert rr.json() == {
                    "task_id": tid_i,
                    "generation": idx,
                    "state": "CANCELLED",
                    "action": act,
                    "pending_slots": [],
                }
                assert len(reread_calls) == 0
                assert tracker.active_count() == 0

            # 5. Invalidate meeting via tracker -> validation returns 409 STALE while prepare stays alive
            r_inv = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": "5" * 32,
                    "kind": "validation",
                    "generation": 5,
                    "scope": _validation_scope_json(),
                    "snapshot": digest,
                },
            )
            assert r_inv.status_code == 201
            inv_tid = r_inv.json()["task_id"]
            await client.post(
                f"/api/v1/agent/tasks/{inv_tid}/candidates",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 5,
                    "snapshot": digest,
                    "items": [
                        {
                            "slot": 1,
                            "category": "pending",
                            "determinable": False,
                            "four_tuple_complete": False,
                            "old_refs": [],
                            "meeting_refs": [{"row": 0, "utterance_id": "utt_1"}],
                            "new_refs": [],
                            "gap_codes": [],
                        }
                    ],
                },
            )
            inv_st = (
                await client.get(
                    f"/api/v1/agent/tasks/{inv_tid}",
                    headers=_agent_headers(SESS_A, generation=5),
                )
            ).json()
            assert tracker.invalidate_meeting("mtg_28") == [inv_tid]

            r_prep_alive = await client.get(
                f"/api/v1/agent/tasks/{prep_tid}",
                headers=_agent_headers(SESS_B, generation=1),
            )
            assert r_prep_alive.status_code == 200
            assert r_prep_alive.json()["state"] == "WAITING_INPUT"

            reread_calls.clear()
            r_stale_kp = await client.post(
                f"/api/v1/agent/tasks/{inv_tid}/resume",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 5,
                    "snapshot": digest,
                    "pause_id": inv_st["pause_id"],
                    "action": "keep_pending",
                },
            )
            assert r_stale_kp.status_code == 409
            assert r_stale_kp.json()["error"]["code"] == "AGENT_STALE"
            assert len(reread_calls) == 0
            assert tracker.active_count() == 0

            # Logs carry zero code/path/grantId/transcript sentinels
            log_text = caplog.text
            for forbidden in (
                "grantId",
                "materialRef",
                "TIMEOUT_MS",
                "C:\\",
                "普通订单 30 分钟",
                "秒杀 15 分钟",
            ):
                assert forbidden not in log_text

        await runner.shutdown()
        assert tracker.active_count() == 0

    asyncio.run(_run())


def test_w31_04_02_invalidation_during_create_get_and_resume() -> None:
    async def _run() -> None:
        k, d, det, m, u = _make_fixture()
        digest = _compute_fixture_digest(k, d, det, m, u)
        tracker = SelectionDependencyTracker()
        ad = _make_adapter(k, d, det, m, u)

        class _DeletingDuringResumeGraph(FakeValidationGraph):
            async def start(self, **kwargs: Any) -> tuple[str, tuple[int, ...], int]:
                return ("WAITING_INPUT", kwargs["slots"], 2)

            async def resume(self, *, selected_slots: tuple[int, ...], action: str) -> tuple[str, tuple[int, ...], int]:
                tracker.invalidate_meeting("mtg_28")
                return ("DONE", (1,), 4)

        async def slow_create_verifier(scope: ValidationScopeRef, snap: str, dl: float) -> None:
            tracker.invalidate_meeting("mtg_28")
            await ad.verify_scope(scope, snap, dl)

        async def noop(*_a: Any, **_kw: Any) -> None:
            return None

        runner = AgentTaskRunner(
            scope_verifier=noop,
            candidate_verifier=noop,
            graph_factory=FakePrepareGraph,
            validation_enabled=True,
            validation_scope_verifier=slow_create_verifier,
            validation_reread_scope_verifier=ad.verify_reread_scope,
            validation_candidate_verifier=ad.verify_candidates,
            validation_graph_factory=lambda g: _DeletingDuringResumeGraph(g),
            dependency_tracker=tracker,
        )

        # 1. Invalidated during create -> 409 AGENT_STALE and tracker cleared
        with pytest.raises(AgentError) as e_create:
            await runner.create_validation_task(
                session_id=SESS_A,
                request_id=REQ_1,
                generation=1,
                scope=_validation_scope(),
                snapshot=digest,
            )
        assert (e_create.value.status_code, e_create.value.code) == (
            409,
            AgentErrorCode.AGENT_STALE,
        )
        assert tracker.active_count() == 0

        # 2. Invalidated before GET -> STALE and tracker cleared
        runner._validation_scope_verifier = ad.verify_scope
        created2 = await runner.create_validation_task(
            session_id=SESS_A,
            request_id=REQ_2,
            generation=2,
            scope=_validation_scope(),
            snapshot=digest,
        )
        assert tracker.active_count() == 1
        tracker.invalidate_meeting("mtg_28")
        st2 = await runner.get_status(session_id=SESS_A, task_id=created2.task_id, generation=2)
        assert st2.state == TaskState.STALE.value
        assert tracker.active_count() == 0

        # 3. Invalidated during graph.resume() -> 409 AGENT_STALE and tracker cleared
        created3 = await runner.create_validation_task(
            session_id=SESS_A,
            request_id=REQ_3,
            generation=3,
            scope=_validation_scope(),
            snapshot=digest,
        )
        await runner.submit_validation_candidates(
            session_id=SESS_A,
            task_id=created3.task_id,
            generation=3,
            snapshot=digest,
            items=(
                ValidationCandidateSpec(
                    slot=1,
                    category="pending",
                    determinable=False,
                    four_tuple_complete=False,
                    old_refs=(AuditDocCitationRef("doc_v1", "chk_old_1"),),
                    meeting_refs=(),
                    new_refs=(),
                    gap_codes=("missing_premise",),
                ),
            ),
        )
        st3 = await runner.get_status(session_id=SESS_A, task_id=created3.task_id, generation=3)
        assert st3.pause_id is not None
        with pytest.raises(AgentError) as e_res:
            await runner.resume_validation_task(
                session_id=SESS_A,
                task_id=created3.task_id,
                generation=3,
                snapshot=digest,
                pause_id=st3.pause_id,
                action="keep_pending",
            )
        assert (e_res.value.status_code, e_res.value.code) == (
            409,
            AgentErrorCode.AGENT_STALE,
        )
        assert tracker.active_count() == 0

        # 4. cancel_task immediately unregisters tracker without waiting for 30s TTL
        created4 = await runner.create_validation_task(
            session_id=SESS_A,
            request_id="6" * 32,
            generation=4,
            scope=_validation_scope(),
            snapshot=digest,
        )
        assert tracker.active_count() == 1
        term4 = await runner.cancel_task(
            session_id=SESS_A, task_id=created4.task_id, generation=4
        )
        assert term4.state == TaskState.CANCELLED.value
        assert tracker.active_count() == 0

        # 5. Direct ReadOnlyValidationScopeAdapter rejects code/path sentinels in scope
        bad_scope = ValidationScopeRef(
            kb_id="kb_w31",
            old_doc=AuditDocRef("doc_v1", "C:\\leak\\v1.ts"),
            meeting=PrepareScopeRef("mtg_28", 0),
            new_doc=AuditDocRef("doc_v4", "v4"),
        )
        with pytest.raises(AgentError) as e_guard:
            await ad.verify_scope(bad_scope, digest, 1e15)
        assert (e_guard.value.status_code, e_guard.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )

        await runner.shutdown()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# W31-04-04: meeting_copilot_backend.spec AST 5-part symmetric isolation
# ---------------------------------------------------------------------------


def test_w31_04_04_spec_w31_exclusions_flags_and_filter_via_ast(tmp_path: Path) -> None:
    source = SPEC_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(SPEC_PATH))

    # 1. _W28_EXCLUDED_PACKAGES contains guards, tasks.validation, and _w31_build_flags
    excluded: list[str] | None = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "_W28_EXCLUDED_PACKAGES":
                    excluded = ast.literal_eval(node.value)
    assert excluded is not None
    for mod in ("app.agent.guards", "app.agent.tasks.validation", "_w31_build_flags"):
        assert mod in excluded

    # 2. _write_isolated_build_flags generates _w31_build_flags.py ONLY when all enabled
    helper_nodes = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_write_isolated_build_flags"
    ]
    assert len(helper_nodes) == 1
    ns: dict[str, Any] = {"Path": Path}
    exec(compile(ast.Module(body=helper_nodes, type_ignores=[]), str(SPEC_PATH), "exec"), ns)
    write_fn = ns["_write_isolated_build_flags"]

    for en, w29, w30, w31 in (
        (False, True, True, True),
        (True, False, True, True),
        (True, True, False, True),
        (True, True, True, False),
    ):
        d_off = write_fn(
            tmp_path / f"off_{en}_{w29}_{w30}_{w31}",
            en,
            w29_audit_enabled=w29,
            w30_lineage_enabled=w30,
            w31_validation_enabled=w31,
        )
        assert not (d_off / "_w31_build_flags.py").exists()

    d_on = write_fn(
        tmp_path / "on",
        True,
        w29_audit_enabled=True,
        w30_lineage_enabled=True,
        w31_validation_enabled=True,
    )
    assert (d_on / "_w31_build_flags.py").exists()
    assert "W31_VALIDATION_BUILD = True" in (d_on / "_w31_build_flags.py").read_text(encoding="utf-8")

    # 3. MC_W31_VALIDATION_BUILD=true without W29 or W30 raises SystemExit
    assert (
        "MC_W31_VALIDATION_BUILD=true requires MC_W29_AUDIT_BUILD=true and MC_W30_LINEAGE_BUILD=true"
        in source
    )

    # 4. _candidate_filter gates app.agent.guards & app.agent.tasks.validation
    filter_nodes = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name == "_candidate_filter"
    ]
    assert len(filter_nodes) == 1
    for w29_opt, w30_opt, w31_opt, expect_val in (
        (False, False, False, False),
        (True, False, False, False),
        (True, True, False, False),
        (True, True, True, True),
    ):
        fns: dict[str, Any] = {
            "w29_audit_opt_in": w29_opt,
            "w30_lineage_opt_in": w30_opt,
            "w31_validation_opt_in": w31_opt,
        }
        exec(compile(ast.Module(body=filter_nodes, type_ignores=[]), str(SPEC_PATH), "exec"), fns)
        flt = fns["_candidate_filter"]
        assert flt("app.agent.probe") is False
        assert flt("app.agent.guards") is expect_val
        assert flt("app.agent.tasks.validation") is expect_val
        assert flt("app.agent.tasks.other_unknown") is False

    # 5. Symmetric hiddenimports / excludes in candidate mode
    for mod in ("app.agent.guards", "app.agent.tasks.validation", "_w31_build_flags"):
        assert f'hiddenimports.append("{mod}")' in source
        assert f'"{mod}"' in source


# ---------------------------------------------------------------------------
# W31-04-01: Real async LangGraph ValidationGraphSession (fail-closed if absent)
# ---------------------------------------------------------------------------


def test_w31_04_01_real_langgraph_validation_graph_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not probe_validation_runtime():
        pytest.skip("langgraph runtime not installed in this environment")

    async def _run() -> None:
        # 1. All determinable -> direct DONE (no human_review_interrupt)
        g_clean = create_validation_graph(generation=1)
        status, pending, steps = await g_clean.start(
            slots=(1, 2, 3),
            generation=1,
            category_codes=(CATEGORY_POSITIVE, CATEGORY_BOUNDARY, CATEGORY_EXCEPTION),
            determinable_flags=(True, True, True),
            four_tuple_flags=(True, True, True),
            has_gap_flags=(False, False, False),
        )
        assert status == "DONE"
        assert pending == ()
        assert steps <= 16
        assert await g_clean.aclose() is True

        # 2. Non-determinable / pending / gap -> WAITING_INPUT -> keep_pending stays pending
        g = ValidationGraphSession(generation=2)
        status2, pending2, steps2 = await g.start(
            slots=(1, 2, 3, 4),
            generation=2,
            category_codes=(
                CATEGORY_POSITIVE,
                CATEGORY_PENDING,
                CATEGORY_BOUNDARY,
                CATEGORY_EXCEPTION,
            ),
            determinable_flags=(True, False, False, False),
            four_tuple_flags=(True, False, True, False),
            has_gap_flags=(False, True, False, True),
        )
        assert status2 == "WAITING_INPUT"
        assert pending2 == (2, 3, 4)
        assert steps2 <= 16

        ckpt = g.dump_checkpoint_text()
        for sentinel in (
            "doc_v1",
            "doc_v4",
            "mtg_28",
            "utt_1",
            "chk_old_1",
            "C:\\",
            "grantId",
            "materialRef",
            "TIMEOUT_MS",
            "普通订单",
        ):
            assert sentinel not in ckpt

        res_status, res_pending, res_steps = await g.resume(
            selected_slots=(), action="keep_pending"
        )
        assert res_status == "DONE"
        assert res_pending == (2, 3, 4)
        assert res_steps <= 16
        assert await g.aclose() is True

        # 3. reselect & cancel -> CANCELLED
        for gen_idx, act in ((3, "reselect"), (4, "cancel")):
            gx = create_validation_graph(generation=gen_idx)
            sx, px, _ = await gx.start(
                slots=(1,),
                generation=gen_idx,
                category_codes=(CATEGORY_PENDING,),
                determinable_flags=(False,),
                four_tuple_flags=(False,),
                has_gap_flags=(True,),
            )
            assert (sx, px) == ("WAITING_INPUT", (1,))
            rs, rp, rsteps = await gx.resume(selected_slots=(), action=act)
            assert (rs, rp) == ("CANCELLED", ())
            assert rsteps <= 16
            assert await gx.aclose() is True

        # 4. Direct graph-node anti-trust check: determinable=True + CATEGORY_PENDING -> 422
        g_bad = create_validation_graph(generation=5)
        with pytest.raises(AgentError) as e_bad:
            await g_bad.start(
                slots=(1,),
                generation=5,
                category_codes=(CATEGORY_PENDING,),
                determinable_flags=(True,),
                four_tuple_flags=(True,),
                has_gap_flags=(False,),
            )
        assert (e_bad.value.status_code, e_bad.value.code) == (
            422,
            AgentErrorCode.VALIDATION_ERROR,
        )
        assert await g_bad.aclose() is True

    asyncio.run(_run())

    # 5. Step cap > 16 raises 500 INTERNAL_ERROR
    import app.agent.tasks.validation as val_mod
    from app.agent.runtime import GraphUnavailableError

    with pytest.raises(AgentError) as e_steps:
        val_mod._next_step(16)
    assert (e_steps.value.status_code, e_steps.value.code) == (
        500,
        AgentErrorCode.INTERNAL_ERROR,
    )

    # 6. Missing optional langgraph fails closed with 503 AGENT_UNAVAILABLE (zero mock fallback)
    def _boom() -> Any:
        raise GraphUnavailableError("missing")

    monkeypatch.setattr(val_mod, "_load_langgraph", _boom)
    assert val_mod.probe_validation_runtime() is False
    with pytest.raises(AgentError) as e_unavail:
        val_mod.create_validation_graph(generation=1)
    assert (e_unavail.value.status_code, e_unavail.value.code) == (
        503,
        AgentErrorCode.AGENT_UNAVAILABLE,
    )
