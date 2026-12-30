"""Comprehensive tests for Wave 30 Batch II `M30-BE-001` (lineage backend).

Covers `W30-03-01..04`:
- Default fail-closed build flags & 5 `create_app` mode combinations (incl. J4 mutex)
- Cross-end `w30.1` golden SHA-256 vector (two prior orders, `+08:00` equiv, NFKC+trim)
- `ReadOnlyLineageScopeAdapter` (0 prior reads, unselected sentinel, 422 create vs 409 reread,
  413 pre-read/post-read budgets, title/time drift, speaker_name invariance)
- `SelectionDependencyTracker` & `on_delete(mid)` propagation (cross-session isolation)
- Shared single-lock `AgentTaskRunner` quota/replacement, `C3-A` resume (0 reread on exit,
  1 reread on `keep_pending`), cross-task/cross-session/cross-kind error codes
- `classify_lineage_items` cross-slot conflict detection
- `meeting_copilot_backend.spec` AST exclusion & flag-generation checks
- Real async LangGraph `LineageGraphSession` (skips cleanly only when `langgraph` is absent)
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.agent import (
    W30_LINEAGE_BUILD_DEFAULT,
    is_w28_agent_build,
    is_w29_audit_build,
    is_w30_lineage_build,
)
from app.agent.dependencies import SelectionDependencyTracker
from app.agent.registry import (
    CAPABILITIES_PAYLOAD,
    W29_CAPABILITIES_PAYLOAD,
    W30_CAPABILITIES_PAYLOAD,
    assemble_agent_registry,
    get_capabilities_payload,
    get_registered_entry,
)
from app.agent.runner import AgentTaskRunner
from app.agent.scope import (
    ReadOnlyLineageScopeAdapter,
    compute_w30_canonical_digest,
    normalize_lineage_topic,
    validate_lineage_scope_ref,
    verify_lineage_candidate_citations,
)
from app.agent.state import (
    AgentError,
    AgentErrorCode,
    CandidateRef,
    CandidateSpec,
    LineageCandidateSpec,
    LineageCitationRef,
    LineageScopeRef,
    PrepareScopeRef,
    TaskState,
)
from app.agent.tasks.lineage import (
    LineageGraphSession,
    STATUS_ACTIVE,
    STATUS_AMBIGUOUS,
    STATUS_CONFLICT,
    STATUS_SUPERSEDED,
    STATUS_WITHDRAWN,
    classify_lineage_items,
    create_lineage_graph,
    probe_lineage_runtime,
)
from app.api.agent_schemas import (
    parse_create_payload,
    parse_lineage_candidates_payload,
    parse_lineage_resume_payload,
)
from app.api.routes_agent import AgentRoutesMiddleware
from app.core.config import ConfigError, RuntimeConfig
from app.main import create_app

GOLDEN_W30_DIGEST = "6f9427b364757c786d51c75629beb6034709379dd524018cda6a3b702ddb37ef"
FIXED_NOW = datetime(2026, 12, 29, 0, 0, 0, tzinfo=timezone.utc)
TOKEN = "test-token-" + "a" * 32
SESS_A = "a" * 32
SESS_B = "b" * 32
SESS_C = "c" * 32
REQ_1 = "1" * 32
REQ_2 = "2" * 32
REQ_3 = "3" * 32
SPEC_PATH = Path(__file__).resolve().parent.parent / "meeting_copilot_backend.spec"


@dataclass
class FakeMeeting:
    id: str
    title: str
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


class FakeLineageGraph:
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
        status_codes: tuple[int, ...],
        premise_flags: tuple[bool, ...],
        same_name_flags: tuple[bool, ...],
        cross_conflict_flags: tuple[bool, ...],
    ) -> tuple[str, tuple[int, ...], int]:
        self.started = True
        pending = tuple(
            s
            for s, sc, p, sn, cc in zip(
                slots, status_codes, premise_flags, same_name_flags, cross_conflict_flags
            )
            if sc in (STATUS_AMBIGUOUS, STATUS_CONFLICT) or p or sn or cc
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


def _golden_fixture(*, tz_plus8: bool = False) -> tuple[dict[str, FakeMeeting], dict[str, list[FakeUtterance]]]:
    if tz_plus8:
        t28_s, t28_e = "2026-12-28T14:00:00+08:00", "2026-12-28T14:26:00+08:00"
        t21_s, t21_e = "2026-12-21T14:00:00+08:00", "2026-12-21T14:30:00+08:00"
        t22_s, t22_e = "2026-12-22T14:00:00+08:00", "2026-12-22T14:25:00+08:00"
    else:
        t28_s, t28_e = "2026-12-28T06:00:00Z", "2026-12-28T06:26:00Z"
        t21_s, t21_e = "2026-12-21T06:00:00Z", "2026-12-21T06:30:00Z"
        t22_s, t22_e = "2026-12-22T06:00:00Z", "2026-12-22T06:25:00Z"

    meetings = {
        "mtg_28": FakeMeeting("mtg_28", "评审主会", started_at=t28_s, ended_at=t28_e, utterance_count=1),
        "mtg_21": FakeMeeting("mtg_21", "前序讨论", started_at=t21_s, ended_at=t21_e, utterance_count=1),
        "mtg_22": FakeMeeting("mtg_22", "方案复核", started_at=t22_s, ended_at=t22_e, utterance_count=1),
        "mtg_sentinel": FakeMeeting(
            "mtg_sentinel",
            "未选哨兵会议",
            started_at="2026-12-20T06:00:00Z",
            ended_at="2026-12-20T06:10:00Z",
            utterance_count=1,
        ),
    }
    utterances = {
        "mtg_28": [
            FakeUtterance(
                "utt_28_1", "mtg_28", "spk_1", "张三", "loopback", 1000, 3200, "本次秒杀订单付款时限定为 15 分钟"
            )
        ],
        "mtg_21": [
            FakeUtterance(
                "utt_21_1", "mtg_21", "spk_2", "李四", "loopback", 500, 2600, "提议全量订单 15 分钟未付自动关单"
            )
        ],
        "mtg_22": [
            FakeUtterance(
                "utt_22_1", "mtg_22", "spk_2", "李四", "loopback", 800, 2900, "撤回上述全量 15 分钟方案"
            )
        ],
        "mtg_sentinel": [
            FakeUtterance(
                "utt_sent_1", "mtg_sentinel", "spk_9", "哨兵", "mic", 0, 100, "SENTINEL_MUST_NOT_BE_READ"
            )
        ],
    }
    return meetings, utterances


def _golden_scope(*, reverse_prior: bool = False) -> LineageScopeRef:
    p1 = PrepareScopeRef("mtg_21", 0)
    p2 = PrepareScopeRef("mtg_22", 0)
    prior = (p2, p1) if reverse_prior else (p1, p2)
    return LineageScopeRef(
        current=PrepareScopeRef("mtg_28", 0),
        prior=prior,
        topic="  付款时限  ",
    )


def _make_runtime_config(tmp_path: Path, name: str = "data") -> RuntimeConfig:
    data_dir = tmp_path / name
    data_dir.mkdir(parents=True, exist_ok=True)
    return RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token=TOKEN,
        data_dir=data_dir,
        runtime_profile="development",
    )


def _agent_headers(session_id: str, generation: int | None = None) -> dict[str, str]:
    headers = {
        "X-MC-Token": TOKEN,
        "X-MC-Agent-Session": session_id,
    }
    if generation is not None:
        headers["X-MC-Agent-Generation"] = str(generation)
    return headers


def _build_lineage_scope_json(scope: LineageScopeRef) -> dict[str, Any]:
    return {
        "current": {"meeting_id": scope.current.meeting_id, "offset": scope.current.offset},
        "prior": [{"meeting_id": p.meeting_id, "offset": p.offset} for p in scope.prior],
        "topic": scope.topic,
    }


def _make_adapter(
    meetings: dict[str, FakeMeeting],
    utterances: dict[str, list[FakeUtterance]],
    *,
    now: datetime = FIXED_NOW,
    read_log: list[str] | None = None,
    on_before_second_page: Any | None = None,
) -> ReadOnlyLineageScopeAdapter:
    list_calls = 0

    def list_meetings(limit: int = 50, offset: int = 0) -> tuple[list[FakeMeeting], int]:
        nonlocal list_calls
        list_calls += 1
        if list_calls == 2 and on_before_second_page is not None:
            on_before_second_page()
        all_items = list(meetings.values())
        return all_items[offset : offset + limit], len(all_items)

    def list_utts(mid: str) -> list[FakeUtterance]:
        if read_log is not None:
            read_log.append(mid)
        if mid not in utterances:
            err = RuntimeError("not found")
            err.status_code = 404  # type: ignore[attr-defined]
            raise err
        return list(utterances[mid])

    return ReadOnlyLineageScopeAdapter(
        list_meetings=list_meetings,
        list_meeting_utterances=list_utts,
        utc_now=lambda: now,
    )


def _compute_single_meeting_digest(
    meeting: FakeMeeting, utts: list[FakeUtterance], topic: str = "", offset: int = 0
) -> str:
    topic_norm = normalize_lineage_topic(topic, has_prior=False)
    s_ms = int((datetime.fromisoformat(meeting.started_at) - datetime(1970, 1, 1, tzinfo=timezone.utc)).total_seconds() * 1000)
    e_ms = int((datetime.fromisoformat(meeting.ended_at) - datetime(1970, 1, 1, tzinfo=timezone.utc)).total_seconds() * 1000)
    s_iso = datetime.fromtimestamp(s_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{s_ms % 1000:03d}Z"
    e_iso = datetime.fromtimestamp(e_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{e_ms % 1000:03d}Z"
    rows = [[i, u.utterance_id, u.speaker_id, u.start_ms, u.end_ms, _sha256(u.text)] for i, u in enumerate(utts)]
    proj = [meeting.id, offset, meeting.title, s_iso, e_iso, len(rows), rows]
    return compute_w30_canonical_digest(topic_norm, proj, [])


# ---------------------------------------------------------------------------
# 1. Default flags & registry matrix
# ---------------------------------------------------------------------------


def test_default_flags_are_fail_closed() -> None:
    assert W30_LINEAGE_BUILD_DEFAULT is False
    assert is_w28_agent_build() is False
    assert is_w29_audit_build() is False
    assert is_w30_lineage_build() is False
    assert get_capabilities_payload() == CAPABILITIES_PAYLOAD
    assert get_capabilities_payload(audit_enabled=True) == W29_CAPABILITIES_PAYLOAD
    assert get_capabilities_payload(audit_enabled=True, lineage_enabled=True) == W30_CAPABILITIES_PAYLOAD
    assert get_registered_entry("lineage") is None
    assert get_registered_entry("lineage", audit_enabled=True) is None
    assert get_registered_entry("lineage", audit_enabled=True, lineage_enabled=True) is not None
    assert get_registered_entry("lineage", audit_enabled=False, lineage_enabled=True) is None


def test_registry_dependency_chain_validation() -> None:
    async def noop(*_a: Any, **_kw: Any) -> None:
        return None

    with pytest.raises(ValueError):
        assemble_agent_registry(prepare_enabled=True, audit_enabled=False, lineage_enabled=True)
    with pytest.raises(ValueError):
        assemble_agent_registry(prepare_enabled=False, audit_enabled=True, lineage_enabled=True)

    reg = assemble_agent_registry(
        prepare_enabled=True,
        audit_enabled=True,
        lineage_enabled=True,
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
        lineage_graph_factory=FakeLineageGraph,
        lineage_runtime_probe=lambda: True,
    )
    assert reg.capabilities_payload() == W30_CAPABILITIES_PAYLOAD
    assert len(W30_CAPABILITIES_PAYLOAD) == 11


# ---------------------------------------------------------------------------
# 2. Golden vector & scope adapter rules
# ---------------------------------------------------------------------------


def test_golden_w30_digest_order_and_timezone_and_speaker_name_invariance() -> None:
    async def _run() -> None:
        for reverse in (False, True):
            for plus8 in (False, True):
                meetings, utterances = _golden_fixture(tz_plus8=plus8)
                # Mutate speaker_name — must NOT affect w30.1 digest.
                utterances["mtg_28"][0].speaker_name = "改名后的发言人"
                read_log: list[str] = []
                adapter = _make_adapter(meetings, utterances, read_log=read_log)
                verified = await adapter.read_and_verify(
                    _golden_scope(reverse_prior=reverse),
                    GOLDEN_W30_DIGEST,
                    deadline_ms=1e15,
                    is_reread=False,
                )
                assert verified.digest == GOLDEN_W30_DIGEST
                assert "mtg_sentinel" not in read_log
                assert set(read_log) == {"mtg_28", "mtg_21", "mtg_22"}

    asyncio.run(_run())


def test_single_meeting_zero_prior_reads_and_empty_topic_allowed() -> None:
    async def _run() -> None:
        meetings, utterances = _golden_fixture()
        read_log: list[str] = []
        adapter = _make_adapter(meetings, utterances, read_log=read_log)
        digest = _compute_single_meeting_digest(meetings["mtg_28"], utterances["mtg_28"], topic="")
        scope = LineageScopeRef(current=PrepareScopeRef("mtg_28", 0), prior=(), topic="   ")
        verified = await adapter.read_and_verify(scope, digest, deadline_ms=1e15)
        assert verified.digest == digest
        assert read_log == ["mtg_28"]

    asyncio.run(_run())


def test_create_validation_422_vs_reread_stale_409_and_topic_nfkc() -> None:
    # Topic NFKC & code-point length (supplementary emoji counts as 1 code point)
    assert normalize_lineage_topic("  \uff21\uff22  ", has_prior=True) == "AB"
    assert len(normalize_lineage_topic("😀" * 60, has_prior=True)) == 60
    with pytest.raises(AgentError) as exc_info:
        normalize_lineage_topic("   ", has_prior=True)
    assert (exc_info.value.status_code, exc_info.value.code) == (422, AgentErrorCode.VALIDATION_ERROR)
    with pytest.raises(AgentError) as exc_info:
        normalize_lineage_topic("😀" * 61, has_prior=True)
    assert exc_info.value.status_code == 422
    with pytest.raises(AgentError) as exc_info:
        normalize_lineage_topic("\ud800", has_prior=False)
    assert exc_info.value.status_code == 422

    # 9 meetings rejected with 422
    with pytest.raises(AgentError) as exc_info:
        validate_lineage_scope_ref(
            LineageScopeRef(
                current=PrepareScopeRef("m0", 0),
                prior=tuple(PrepareScopeRef(f"m{i}", 0) for i in range(1, 9)),
                topic="ok",
            )
        )
    assert exc_info.value.status_code == 422

    async def _run() -> None:
        # prior.started_ms > current.started_ms -> 422 on create
        meetings, utterances = _golden_fixture()
        meetings["mtg_21"].started_at = "2026-12-28T06:00:00.999Z"
        meetings["mtg_28"].started_at = "2026-12-28T06:00:00.900Z"
        meetings["mtg_28"].ended_at = "2026-12-28T06:26:00.000Z"
        meetings["mtg_21"].ended_at = "2026-12-28T06:10:00.000Z"
        adapter = _make_adapter(meetings, utterances)
        with pytest.raises(AgentError) as e_create:
            await adapter.verify_scope(_golden_scope(), GOLDEN_W30_DIGEST, 1e15)
        assert (e_create.value.status_code, e_create.value.code) == (422, AgentErrorCode.VALIDATION_ERROR)

        # Same exact millisecond -> 422 on create, 409 on reread
        meetings["mtg_21"].started_at = "2026-12-28T06:00:00.5001Z"
        meetings["mtg_28"].started_at = "2026-12-28T06:00:00.5009Z"
        with pytest.raises(AgentError) as e_subms_create:
            await adapter.verify_scope(_golden_scope(), GOLDEN_W30_DIGEST, 1e15)
        assert e_subms_create.value.status_code == 422
        with pytest.raises(AgentError) as e_subms_reread:
            await adapter.verify_reread_scope(_golden_scope(), GOLDEN_W30_DIGEST, 1e15)
        assert (e_subms_reread.value.status_code, e_subms_reread.value.code) == (
            409,
            AgentErrorCode.AGENT_STALE,
        )

        # mock / non-ended / non-live / future -> 422 create, 409 reread
        for mutator in (
            lambda m: setattr(m, "is_mock", True),
            lambda m: setattr(m, "status", "recording"),
            lambda m: setattr(m, "source_mode", "replay"),
            lambda m: setattr(m, "utterance_count", 0),
            lambda m: setattr(m, "ended_at", "2030-01-01T00:00:00Z"),
            lambda m: setattr(m, "started_at", "2026-12-28T06:30:00Z"),
        ):
            mtgs, utts = _golden_fixture()
            mutator(mtgs["mtg_21"])
            ad = _make_adapter(mtgs, utts)
            with pytest.raises(AgentError) as e1:
                await ad.verify_scope(_golden_scope(), GOLDEN_W30_DIGEST, 1e15)
            assert e1.value.status_code == 422
            with pytest.raises(AgentError) as e2:
                await ad.verify_reread_scope(_golden_scope(), GOLDEN_W30_DIGEST, 1e15)
            assert (e2.value.status_code, e2.value.code) == (409, AgentErrorCode.AGENT_STALE)

        # Title / started_at / ended_at change during pre/post read -> 409 AGENT_STALE
        for field, new_val in (
            ("title", "改标题"),
            ("started_at", "2026-12-21T06:01:00Z"),
            ("ended_at", "2026-12-21T06:31:00Z"),
        ):
            mtgs, utts = _golden_fixture()
            ad = _make_adapter(
                mtgs,
                utts,
                on_before_second_page=lambda f=field, v=new_val, ms=mtgs: setattr(ms["mtg_21"], f, v),
            )
            with pytest.raises(AgentError) as e_drift:
                await ad.verify_scope(_golden_scope(), GOLDEN_W30_DIGEST, 1e15)
            assert (e_drift.value.status_code, e_drift.value.code) == (409, AgentErrorCode.AGENT_STALE)

    asyncio.run(_run())


def test_budgets_413_and_zero_utterance_reads_when_over_6000() -> None:
    async def _run() -> None:
        mtgs, utts = _golden_fixture()
        mtgs["mtg_21"].utterance_count = 3001
        mtgs["mtg_28"].utterance_count = 3000
        read_log: list[str] = []
        ad = _make_adapter(mtgs, utts, read_log=read_log)
        with pytest.raises(AgentError) as e_cnt:
            await ad.verify_scope(_golden_scope(), GOLDEN_W30_DIGEST, 1e15)
        assert (e_cnt.value.status_code, e_cnt.value.code) == (413, AgentErrorCode.AGENT_TOO_LARGE)
        assert read_log == []  # ZERO utterance reads!

        # Post-read UTF-16 > 240_000 -> 413
        mtgs2, utts2 = _golden_fixture()
        utts2["mtg_28"][0].text = "中" * 120_001
        utts2["mtg_21"][0].text = "文" * 120_000
        ad2 = _make_adapter(mtgs2, utts2)
        with pytest.raises(AgentError) as e_utf16:
            await ad2.verify_scope(_golden_scope(), GOLDEN_W30_DIGEST, 1e15)
        assert (e_utf16.value.status_code, e_utf16.value.code) == (413, AgentErrorCode.AGENT_TOO_LARGE)

    asyncio.run(_run())


def test_candidate_validation_422_and_cross_slot_conflict() -> None:
    async def _run() -> None:
        mtgs, utts = _golden_fixture()
        read_log: list[str] = []
        ad = _make_adapter(mtgs, utts, read_log=read_log)
        scope = _golden_scope()

        # Unselected meeting fails 422 BEFORE reading utterances
        bad_unselected = (
            LineageCandidateSpec(
                slot=1,
                status="active",
                refs=(LineageCitationRef("mtg_sentinel", 0, "utt_sent_1"),),
                has_unverified_premise=False,
                same_name_distinct_object=False,
            ),
        )
        with pytest.raises(AgentError) as e_unsel:
            await ad.verify_candidates(scope, GOLDEN_W30_DIGEST, bad_unselected, 1e15)
        assert (e_unsel.value.status_code, e_unsel.value.code) == (422, AgentErrorCode.VALIDATION_ERROR)
        assert read_log == []

        # Out-of-range row -> 422
        bad_row = (
            LineageCandidateSpec(
                slot=1,
                status="active",
                refs=(LineageCitationRef("mtg_28", 5, "utt_28_1"),),
                has_unverified_premise=False,
                same_name_distinct_object=False,
            ),
        )
        with pytest.raises(AgentError) as e_row:
            await ad.verify_candidates(scope, GOLDEN_W30_DIGEST, bad_row, 1e15)
        assert e_row.value.status_code == 422

        # Empty / 65 slots / duplicate refs -> 422
        with pytest.raises(AgentError):
            parse_lineage_candidates_payload({"generation": 1, "snapshot": GOLDEN_W30_DIGEST, "items": []})
        with pytest.raises(AgentError):
            parse_lineage_candidates_payload(
                {
                    "generation": 1,
                    "snapshot": GOLDEN_W30_DIGEST,
                    "items": [
                        {
                            "slot": i,
                            "status": "active",
                            "refs": [{"meeting_id": "mtg_28", "row": 0, "utterance_id": "utt_28_1"}],
                            "has_unverified_premise": False,
                            "same_name_distinct_object": False,
                        }
                        for i in range(1, 66)
                    ],
                }
            )
        with pytest.raises(AgentError):
            parse_lineage_candidates_payload(
                {
                    "generation": 1,
                    "snapshot": GOLDEN_W30_DIGEST,
                    "items": [
                        {
                            "slot": 1,
                            "status": "active",
                            "refs": [
                                {"meeting_id": "mtg_28", "row": 0, "utterance_id": "utt_28_1"},
                                {"meeting_id": "mtg_28", "row": 0, "utterance_id": "utt_28_1"},
                            ],
                            "has_unverified_premise": False,
                            "same_name_distinct_object": False,
                        }
                    ],
                }
            )

    asyncio.run(_run())

    # Cross-slot active vs withdrawn marks BOTH slots
    items = (
        LineageCandidateSpec(
            slot=1,
            status="active",
            refs=(LineageCitationRef("mtg_21", 0, "utt_21_1"),),
            has_unverified_premise=False,
            same_name_distinct_object=False,
        ),
        LineageCandidateSpec(
            slot=2,
            status="withdrawn",
            refs=(LineageCitationRef("mtg_21", 0, "utt_21_1"),),
            has_unverified_premise=False,
            same_name_distinct_object=False,
        ),
        LineageCandidateSpec(
            slot=3,
            status="superseded",
            refs=(LineageCitationRef("mtg_22", 0, "utt_22_1"),),
            has_unverified_premise=False,
            same_name_distinct_object=False,
        ),
    )
    slots, codes, prems, same_names, crosses = classify_lineage_items(items)
    assert slots == (1, 2, 3)
    assert codes == (STATUS_ACTIVE, STATUS_WITHDRAWN, STATUS_SUPERSEDED)
    assert prems == (False, False, False)
    assert same_names == (False, False, False)
    assert crosses == (True, True, False)


# ---------------------------------------------------------------------------
# 3. SelectionDependencyTracker unit tests
# ---------------------------------------------------------------------------


def test_dependency_tracker_isolation_and_preserve_invalidated() -> None:
    tracker = SelectionDependencyTracker()
    tracker.register(SESS_A, "task_a", frozenset({"mtg_1", "mtg_2"}))
    tracker.register(SESS_B, "task_b", frozenset({"mtg_3"}))
    assert tracker.active_count() == 2

    affected = tracker.invalidate_meeting("mtg_1")
    assert affected == ["task_a"]
    assert tracker.is_invalidated("task_a") is True
    assert tracker.is_invalidated("task_b") is False
    # Re-registering task_a must NOT clear invalidated marker!
    tracker.register(SESS_A, "task_a", frozenset({"mtg_4"}))
    assert tracker.is_invalidated("task_a") is True
    # Repeat invalidate_meeting returns []
    assert tracker.invalidate_meeting("mtg_1") == []

    tracker.unregister("task_a")
    assert tracker.is_invalidated("task_a") is False
    assert tracker.active_count() == 1
    tracker.unregister("task_b")
    assert tracker.active_count() == 0


# ---------------------------------------------------------------------------
# 4. Shared single-lock Runner + HTTP middleware integration (W30-03-01..04)
# ---------------------------------------------------------------------------


def test_runner_shared_quota_c3a_invalidation_and_cross_errors() -> None:
    async def _run() -> None:
        mtgs, utts = _golden_fixture()
        create_reads: list[str] = []
        reread_calls: list[str] = []
        tracker = SelectionDependencyTracker()

        adapter = _make_adapter(mtgs, utts, read_log=create_reads)

        async def reread_scope(scope: LineageScopeRef, snap: str, dl: float) -> None:
            reread_calls.append(scope.current.meeting_id)
            await adapter.verify_reread_scope(scope, snap, dl)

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
            lineage_scope_verifier=adapter.verify_scope,
            lineage_reread_scope_verifier=reread_scope,
            lineage_candidate_verifier=adapter.verify_candidates,
            lineage_graph_factory=FakeLineageGraph,
            dependency_tracker=tracker,
        )

        # Build FastAPI app? We can wrap directly in AgentRoutesMiddleware!
        async def fallback_app(scope: Any, receive: Any, send: Any) -> None:
            raise AssertionError("should not fall through")

        mw = AgentRoutesMiddleware(
            fallback_app,
            runner=runner,
            token=TOKEN,
            runtime_probe=lambda: True,
            audit_enabled=True,
            lineage_enabled=True,
        )
        transport = httpx.ASGITransport(app=mw)
        scope = _golden_scope()

        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Create lineage in SESS_A and prepare in SESS_B (2 active slots)
            r_lin = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": REQ_1,
                    "kind": "lineage",
                    "generation": 1,
                    "scope": _build_lineage_scope_json(scope),
                    "snapshot": GOLDEN_W30_DIGEST,
                },
            )
            assert r_lin.status_code == 201
            lin_tid = r_lin.json()["task_id"]

            r_prep = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_B),
                json={
                    "request_id": REQ_1,
                    "kind": "prepare",
                    "generation": 1,
                    "scope": {"meeting_id": "mtg_28", "offset": 0},
                    "snapshot": GOLDEN_W30_DIGEST,
                },
            )
            assert r_prep.status_code == 201
            prep_tid = r_prep.json()["task_id"]

            # 3rd session hits shared global cap 2 -> 429
            r_cap = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_C),
                json={
                    "request_id": REQ_1,
                    "kind": "lineage",
                    "generation": 1,
                    "scope": _build_lineage_scope_json(scope),
                    "snapshot": GOLDEN_W30_DIGEST,
                },
            )
            assert r_cap.status_code == 429
            assert r_cap.json()["error"]["code"] == "AGENT_CAPACITY"

            # Submit lineage with cross-slot conflict -> WAITING_INPUT
            r_sub = await client.post(
                f"/api/v1/agent/tasks/{lin_tid}/candidates",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 1,
                    "snapshot": GOLDEN_W30_DIGEST,
                    "items": [
                        {
                            "slot": 1,
                            "status": "active",
                            "refs": [{"meeting_id": "mtg_21", "row": 0, "utterance_id": "utt_21_1"}],
                            "has_unverified_premise": False,
                            "same_name_distinct_object": False,
                        },
                        {
                            "slot": 2,
                            "status": "withdrawn",
                            "refs": [{"meeting_id": "mtg_21", "row": 0, "utterance_id": "utt_21_1"}],
                            "has_unverified_premise": False,
                            "same_name_distinct_object": False,
                        },
                    ],
                },
            )
            assert r_sub.status_code == 200
            assert r_sub.json()["state"] == "WAITING_INPUT"

            r_stat = await client.get(
                f"/api/v1/agent/tasks/{lin_tid}",
                headers=_agent_headers(SESS_A, generation=1),
            )
            assert r_stat.status_code == 200
            pause_id = r_stat.json()["pause_id"]
            assert r_stat.json()["slots"] == [1, 2]

            # Cross-session GET -> 404
            r_x = await client.get(
                f"/api/v1/agent/tasks/{lin_tid}",
                headers=_agent_headers(SESS_B, generation=1),
            )
            assert r_x.status_code == 404

            # Submit prepare in SESS_B and try lineage pause_id against prepare -> 409 AGENT_CONFLICT
            r_psub = await client.post(
                f"/api/v1/agent/tasks/{prep_tid}/candidates",
                headers=_agent_headers(SESS_B),
                json={
                    "generation": 1,
                    "snapshot": GOLDEN_W30_DIGEST,
                    "items": [{"slot": 1, "category": "pending", "refs": [{"row": 0, "utterance_id": "utt_28_1"}]}],
                },
            )
            assert r_psub.status_code == 200
            r_xp = await client.post(
                f"/api/v1/agent/tasks/{prep_tid}/resume",
                headers=_agent_headers(SESS_B),
                json={
                    "generation": 1,
                    "snapshot": GOLDEN_W30_DIGEST,
                    "pause_id": pause_id,
                    "selected_slots": [1],
                },
            )
            assert r_xp.status_code == 409
            assert r_xp.json()["error"]["code"] == "AGENT_CONFLICT"

            # Cross-kind same request_id -> 409 AGENT_CONFLICT
            r_xkind = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": REQ_1,
                    "kind": "prepare",
                    "generation": 1,
                    "scope": {"meeting_id": "mtg_28", "offset": 0},
                    "snapshot": GOLDEN_W30_DIGEST,
                },
            )
            assert r_xkind.status_code == 409
            assert r_xkind.json()["error"]["code"] == "AGENT_CONFLICT"

            # C3-A: keep_pending -> 1 reread, DONE with original pending_slots
            reread_calls.clear()
            r_kp = await client.post(
                f"/api/v1/agent/tasks/{lin_tid}/resume",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 1,
                    "snapshot": GOLDEN_W30_DIGEST,
                    "pause_id": pause_id,
                    "action": "keep_pending",
                },
            )
            assert r_kp.status_code == 200
            assert r_kp.json() == {
                "task_id": lin_tid,
                "generation": 1,
                "state": "DONE",
                "action": "keep_pending",
                "pending_slots": [1, 2],
            }
            assert len(reread_calls) == 1

            # Release old task -> old ticket 404
            r_rel = await client.delete(
                f"/api/v1/agent/tasks/{lin_tid}",
                headers=_agent_headers(SESS_A, generation=1),
            )
            assert r_rel.status_code == 200
            r_old = await client.get(
                f"/api/v1/agent/tasks/{lin_tid}",
                headers=_agent_headers(SESS_A, generation=1),
            )
            assert r_old.status_code == 404

            # C3-A: reselect & cancel -> 0 rereads, CANCELLED
            for idx, act in enumerate(("reselect", "cancel"), start=2):
                r_c = await client.post(
                    "/api/v1/agent/tasks",
                    headers=_agent_headers(SESS_A),
                    json={
                        "request_id": f"{idx}" * 32,
                        "kind": "lineage",
                        "generation": idx,
                        "scope": _build_lineage_scope_json(scope),
                        "snapshot": GOLDEN_W30_DIGEST,
                    },
                )
                assert r_c.status_code == 201
                tid_i = r_c.json()["task_id"]
                await client.post(
                    f"/api/v1/agent/tasks/{tid_i}/candidates",
                    headers=_agent_headers(SESS_A),
                    json={
                        "generation": idx,
                        "snapshot": GOLDEN_W30_DIGEST,
                        "items": [
                            {
                                "slot": 1,
                                "status": "ambiguous",
                                "refs": [{"meeting_id": "mtg_28", "row": 0, "utterance_id": "utt_28_1"}],
                                "has_unverified_premise": False,
                                "same_name_distinct_object": False,
                            }
                        ],
                    },
                )
                st = (
                    await client.get(
                        f"/api/v1/agent/tasks/{tid_i}",
                        headers=_agent_headers(SESS_A, generation=idx),
                    )
                ).json()
                reread_calls.clear()
                r_res = await client.post(
                    f"/api/v1/agent/tasks/{tid_i}/resume",
                    headers=_agent_headers(SESS_A),
                    json={
                        "generation": idx,
                        "snapshot": GOLDEN_W30_DIGEST,
                        "pause_id": st["pause_id"],
                        "action": act,
                    },
                )
                assert r_res.status_code == 200
                assert r_res.json()["state"] == "CANCELLED"
                assert r_res.json()["action"] == act
                assert r_res.json()["pending_slots"] == []
                assert len(reread_calls) == 0

            # Invalidation via tracker.invalidate_meeting("mtg_21") keeps SESS_B prepare untouched!
            r_inv_c = await client.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": "4" * 32,
                    "kind": "lineage",
                    "generation": 4,
                    "scope": _build_lineage_scope_json(scope),
                    "snapshot": GOLDEN_W30_DIGEST,
                },
            )
            assert r_inv_c.status_code == 201
            inv_tid = r_inv_c.json()["task_id"]
            await client.post(
                f"/api/v1/agent/tasks/{inv_tid}/candidates",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 4,
                    "snapshot": GOLDEN_W30_DIGEST,
                    "items": [
                        {
                            "slot": 1,
                            "status": "conflict",
                            "refs": [{"meeting_id": "mtg_21", "row": 0, "utterance_id": "utt_21_1"}],
                            "has_unverified_premise": False,
                            "same_name_distinct_object": False,
                        }
                    ],
                },
            )
            inv_st = (
                await client.get(
                    f"/api/v1/agent/tasks/{inv_tid}",
                    headers=_agent_headers(SESS_A, generation=4),
                )
            ).json()
            assert inv_st["state"] == "WAITING_INPUT"
            inv_pause = inv_st["pause_id"]

            # Also register unrelated tracker key to confirm isolation
            tracker.register("d" * 32, "unrelated_task", frozenset({"mtg_unrelated"}))
            assert tracker.invalidate_meeting("mtg_21") == [inv_tid]
            assert tracker.is_invalidated("unrelated_task") is False

            # SESS_B prepare task still WAITING_INPUT
            r_prep_st = await client.get(
                f"/api/v1/agent/tasks/{prep_tid}",
                headers=_agent_headers(SESS_B, generation=1),
            )
            assert r_prep_st.status_code == 200
            assert r_prep_st.json()["state"] == "WAITING_INPUT"

            # keep_pending after invalidation -> 409 AGENT_STALE (0 reread)
            reread_calls.clear()
            r_stale_kp = await client.post(
                f"/api/v1/agent/tasks/{inv_tid}/resume",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 4,
                    "snapshot": GOLDEN_W30_DIGEST,
                    "pause_id": inv_pause,
                    "action": "keep_pending",
                },
            )
            assert r_stale_kp.status_code == 409
            assert r_stale_kp.json()["error"]["code"] == "AGENT_STALE"
            assert len(reread_calls) == 0

            # GET terminal STALE returns 200 with no pause_id/slots
            r_stale_get = await client.get(
                f"/api/v1/agent/tasks/{inv_tid}",
                headers=_agent_headers(SESS_A, generation=4),
            )
            assert r_stale_get.status_code == 200
            assert r_stale_get.json() == {"task_id": inv_tid, "generation": 4, "state": "STALE"}

            # After STALE transition, even reselect returns 409 AGENT_STALE
            r_stale_re = await client.post(
                f"/api/v1/agent/tasks/{inv_tid}/resume",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 4,
                    "snapshot": GOLDEN_W30_DIGEST,
                    "pause_id": inv_pause,
                    "action": "reselect",
                },
            )
            assert r_stale_re.status_code == 409
            assert r_stale_re.json()["error"]["code"] == "AGENT_STALE"

            tracker.unregister("unrelated_task")
            assert tracker.active_count() == 0

        await runner.shutdown()
        assert tracker.active_count() == 0

    asyncio.run(_run())


def test_invalidation_on_create_and_on_get_and_cancel_before_get() -> None:
    async def _run() -> None:
        mtgs, utts = _golden_fixture()
        tracker = SelectionDependencyTracker()
        adapter = _make_adapter(mtgs, utts)
        reread_calls = 0

        async def slow_create_verifier(scope: LineageScopeRef, snap: str, dl: float) -> None:
            # Simulate concurrent on_delete(mid) during create verification
            tracker.invalidate_meeting("mtg_21")
            await adapter.verify_scope(scope, snap, dl)

        async def reread_verifier(scope: LineageScopeRef, snap: str, dl: float) -> None:
            nonlocal reread_calls
            reread_calls += 1
            await adapter.verify_reread_scope(scope, snap, dl)

        async def noop(*_a: Any, **_kw: Any) -> None:
            return None

        runner = AgentTaskRunner(
            scope_verifier=noop,
            candidate_verifier=noop,
            graph_factory=FakePrepareGraph,
            lineage_enabled=True,
            lineage_scope_verifier=slow_create_verifier,
            lineage_reread_scope_verifier=reread_verifier,
            lineage_candidate_verifier=adapter.verify_candidates,
            lineage_graph_factory=FakeLineageGraph,
            dependency_tracker=tracker,
        )
        with pytest.raises(AgentError) as e_create:
            await runner.create_lineage_task(
                session_id=SESS_A,
                request_id=REQ_1,
                generation=1,
                scope=_golden_scope(),
                snapshot=GOLDEN_W30_DIGEST,
            )
        assert (e_create.value.status_code, e_create.value.code) == (409, AgentErrorCode.AGENT_STALE)
        assert tracker.active_count() == 0

        # Normal create then invalidate before GET -> GET transitions to STALE
        runner._lineage_scope_verifier = adapter.verify_scope
        created = await runner.create_lineage_task(
            session_id=SESS_A,
            request_id=REQ_2,
            generation=2,
            scope=_golden_scope(),
            snapshot=GOLDEN_W30_DIGEST,
        )
        tracker.invalidate_meeting("mtg_22")
        st = await runner.get_status(session_id=SESS_A, task_id=created.task_id, generation=2)
        assert st.state == TaskState.STALE.value
        assert st.pause_id is None
        assert st.slots is None
        assert tracker.active_count() == 0

        # Invalidate while WAITING_INPUT, call reselect BEFORE GET -> CANCELLED with 0 rereads
        created3 = await runner.create_lineage_task(
            session_id=SESS_A,
            request_id=REQ_3,
            generation=3,
            scope=_golden_scope(),
            snapshot=GOLDEN_W30_DIGEST,
        )
        await runner.submit_lineage_candidates(
            session_id=SESS_A,
            task_id=created3.task_id,
            generation=3,
            snapshot=GOLDEN_W30_DIGEST,
            items=(
                LineageCandidateSpec(
                    slot=1,
                    status="ambiguous",
                    refs=(LineageCitationRef("mtg_28", 0, "utt_28_1"),),
                    has_unverified_premise=False,
                    same_name_distinct_object=False,
                ),
            ),
        )
        st3 = await runner.get_status(session_id=SESS_A, task_id=created3.task_id, generation=3)
        assert st3.pause_id is not None
        tracker.invalidate_meeting("mtg_22")
        res3 = await runner.resume_lineage_task(
            session_id=SESS_A,
            task_id=created3.task_id,
            generation=3,
            snapshot=GOLDEN_W30_DIGEST,
            pause_id=st3.pause_id,
            action="reselect",
        )
        assert res3.state == "CANCELLED"
        assert reread_calls == 0

        await runner.shutdown()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 5. create_app 5-mode matrix & pre-parse 404 interception
# ---------------------------------------------------------------------------


def test_create_app_five_modes_and_pre_parse_404(tmp_path: Path) -> None:
    async def _run() -> None:
        # 1. Default (all off) -> 404
        app0 = create_app(_make_runtime_config(tmp_path, "m0"))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app0), base_url="http://test"
        ) as c:
            r = await c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
            assert r.status_code == 404

        # 2. Invalid combos raise ConfigError
        with pytest.raises(ConfigError):
            create_app(
                _make_runtime_config(tmp_path, "bad1"),
                w28_agent_enabled=False,
                w29_audit_enabled=False,
                w30_lineage_enabled=True,
            )
        with pytest.raises(ConfigError):
            create_app(
                _make_runtime_config(tmp_path, "bad2"),
                w28_agent_enabled=True,
                w29_audit_enabled=False,
                w30_lineage_enabled=True,
            )
        with pytest.raises(ConfigError):
            create_app(
                _make_runtime_config(tmp_path, "j4-candidate"),
                candidate=True,
                w28_agent_enabled=True,
                w29_audit_enabled=True,
                w30_lineage_enabled=True,
            )

        # 3. W28-only & W28+W29 pre-intercept kind="lineage" with ILLEGAL scope -> 404 (not 422!)
        for label, w29_flag, expected_ver in (
            ("w28", False, "w28.1"),
            ("w29", True, "w29.1"),
        ):
            app = create_app(
                _make_runtime_config(tmp_path, label),
                w28_agent_enabled=True,
                w29_audit_enabled=w29_flag,
                w30_lineage_enabled=False,
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as c:
                rcap = await c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
                if probe_lineage_runtime():
                    assert rcap.status_code == 200
                    assert rcap.json()["version"] == expected_ver
                else:
                    assert rcap.status_code == 503
                    assert rcap.json()["error"]["code"] == "AGENT_UNAVAILABLE"
                r_pre = await c.post(
                    "/api/v1/agent/tasks",
                    headers=_agent_headers(SESS_A),
                    json={
                        "request_id": REQ_1,
                        "kind": "lineage",
                        "generation": 1,
                        "scope": {"illegal_extra": 123},
                        "snapshot": GOLDEN_W30_DIGEST,
                    },
                )
                assert r_pre.status_code == 404
                assert r_pre.json()["error"]["code"] == "NOT_FOUND"
            await app.state.w28_agent_runner.shutdown()

        # 4. W28+W29+W30 -> exposes tracker wired to on_delete(mid)
        app30 = create_app(
            _make_runtime_config(tmp_path, "w30"),
            w28_agent_enabled=True,
            w29_audit_enabled=True,
            w30_lineage_enabled=True,
        )
        assert app30.state.w30_dependency_tracker is not None
        tracker = app30.state.w30_dependency_tracker
        tracker.register(SESS_A, "t_del_test", frozenset({"mtg_del_1"}))
        # Invoke the real v1enh_service deletion callback
        app30.state.v1enh_service._on_meeting_deleted("mtg_del_1")
        assert tracker.is_invalidated("t_del_test") is True
        tracker.unregister("t_del_test")

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app30), base_url="http://test"
        ) as c:
            rcap30 = await c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
            if probe_lineage_runtime():
                assert rcap30.status_code == 200
                assert rcap30.json() == W30_CAPABILITIES_PAYLOAD
            else:
                assert rcap30.status_code == 503
                assert rcap30.json()["error"]["code"] == "AGENT_UNAVAILABLE"

        # Verify J4 database tables / services untouched
        assert not hasattr(app30.state, "memory")
        await app30.state.w28_agent_runner.shutdown()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 6. AST verification of meeting_copilot_backend.spec
# ---------------------------------------------------------------------------


def test_spec_w30_exclusions_and_filter_via_ast(tmp_path: Path) -> None:
    source = SPEC_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(SPEC_PATH))

    # 1. Verify _W28_EXCLUDED_PACKAGES contains W30 entries
    excluded: list[str] | None = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "_W28_EXCLUDED_PACKAGES":
                    excluded = ast.literal_eval(node.value)
    assert excluded is not None
    for mod in ("app.agent.dependencies", "app.agent.tasks.lineage", "_w30_build_flags"):
        assert mod in excluded

    # 2. Verify _write_isolated_build_flags writes _w30_build_flags.py only when enabled
    helper_nodes = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_write_isolated_build_flags"
    ]
    assert len(helper_nodes) == 1
    ns: dict[str, Any] = {"Path": Path}
    exec(compile(ast.Module(body=helper_nodes, type_ignores=[]), str(SPEC_PATH), "exec"), ns)
    write_fn = ns["_write_isolated_build_flags"]

    d_off = write_fn(tmp_path / "off", True, w29_audit_enabled=True, w30_lineage_enabled=False)
    assert not (d_off / "_w30_build_flags.py").exists()
    d_on = write_fn(tmp_path / "on", True, w29_audit_enabled=True, w30_lineage_enabled=True)
    assert (d_on / "_w30_build_flags.py").exists()
    assert "W30_LINEAGE_BUILD = True" in (d_on / "_w30_build_flags.py").read_text(encoding="utf-8")

    # 3. Verify _candidate_filter gates app.agent.dependencies & app.agent.tasks.*
    filter_nodes = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name == "_candidate_filter"
    ]
    assert len(filter_nodes) == 1
    for w29_opt, w30_opt, expect_audit, expect_lineage in (
        (False, False, False, False),
        (True, False, True, False),
        (True, True, True, True),
    ):
        fns: dict[str, Any] = {"w29_audit_opt_in": w29_opt, "w30_lineage_opt_in": w30_opt}
        exec(compile(ast.Module(body=filter_nodes, type_ignores=[]), str(SPEC_PATH), "exec"), fns)
        flt = fns["_candidate_filter"]
        assert flt("app.agent.probe") is False
        assert flt("app.agent.tasks.audit") is expect_audit
        assert flt("app.agent.tasks.lineage") is expect_lineage
        assert flt("app.agent.dependencies") is expect_lineage
        assert flt("app.agent.tasks.other_unknown") is False

    # 4. Verify invalid MC_W30_LINEAGE_BUILD=true without MC_W29_AUDIT_BUILD=true raises SystemExit
    assert "MC_W30_LINEAGE_BUILD=true requires MC_W29_AUDIT_BUILD=true" in source


# ---------------------------------------------------------------------------
# 7. Real async LangGraph LineageGraphSession tests
# ---------------------------------------------------------------------------


def test_real_lineage_graph_session_clean_conflict_and_zero_sentinel() -> None:
    if not probe_lineage_runtime():
        pytest.skip("langgraph runtime not installed in this environment")

    async def _run() -> None:
        # Clean items go straight to DONE
        g_clean = create_lineage_graph(generation=1)
        status, pending, steps = await g_clean.start(
            slots=(1, 2),
            generation=1,
            status_codes=(STATUS_ACTIVE, STATUS_WITHDRAWN),
            premise_flags=(False, False),
            same_name_flags=(False, False),
            cross_conflict_flags=(False, False),
        )
        assert status == "DONE"
        assert pending == ()
        assert steps <= 16
        assert await g_clean.aclose() is True

        # Conflict + premise + cross-conflict -> WAITING_INPUT -> keep_pending preserves pending_slots
        g = LineageGraphSession(generation=2)
        status, pending, steps = await g.start(
            slots=(1, 2, 3, 4),
            generation=2,
            status_codes=(STATUS_ACTIVE, STATUS_WITHDRAWN, STATUS_CONFLICT, STATUS_ACTIVE),
            premise_flags=(False, False, False, True),
            same_name_flags=(False, False, False, False),
            cross_conflict_flags=(True, True, False, False),
        )
        assert status == "WAITING_INPUT"
        assert pending == (1, 2, 3, 4)

        ckpt = g.dump_checkpoint_text()
        for sentinel in ("mtg_28", "utt_28_1", "付款时限", "评审主会", "SENTINEL"):
            assert sentinel not in ckpt

        res_status, res_pending, res_steps = await g.resume(
            selected_slots=(), action="keep_pending"
        )
        assert res_status == "DONE"
        assert res_pending == (1, 2, 3, 4)
        assert res_steps <= 16
        assert await g.aclose() is True

        # reselect -> CANCELLED
        g2 = create_lineage_graph(generation=3)
        status2, pending2, _ = await g2.start(
            slots=(1,),
            generation=3,
            status_codes=(STATUS_AMBIGUOUS,),
            premise_flags=(False,),
            same_name_flags=(False,),
            cross_conflict_flags=(False,),
        )
        assert (status2, pending2) == ("WAITING_INPUT", (1,))
        r_stat, r_pend, _ = await g2.resume(selected_slots=(), action="reselect")
        assert (r_stat, r_pend) == ("CANCELLED", ())
        assert await g2.aclose() is True

    asyncio.run(_run())


def test_parse_create_payload_lineage_strictness() -> None:
    base = {
        "request_id": REQ_1,
        "kind": "lineage",
        "generation": 1,
        "scope": {
            "current": {"meeting_id": "mtg_28", "offset": 0},
            "prior": [{"meeting_id": "mtg_21", "offset": 0}],
            "topic": "付款时限",
        },
        "snapshot": GOLDEN_W30_DIGEST,
    }
    with pytest.raises(AgentError):
        parse_create_payload(base, allow_audit=True, allow_lineage=False)
    parsed = parse_create_payload(base, allow_audit=True, allow_lineage=True)
    assert parsed.kind == "lineage"

    # Reject bool row, unknown action, extra key
    with pytest.raises(AgentError):
        parse_lineage_candidates_payload(
            {
                "generation": 1,
                "snapshot": GOLDEN_W30_DIGEST,
                "items": [
                    {
                        "slot": 1,
                        "status": "active",
                        "refs": [{"meeting_id": "mtg_28", "row": False, "utterance_id": "utt_28_1"}],
                        "has_unverified_premise": False,
                        "same_name_distinct_object": False,
                    }
                ],
            }
        )
    with pytest.raises(AgentError):
        parse_lineage_resume_payload(
            {
                "generation": 1,
                "snapshot": GOLDEN_W30_DIGEST,
                "pause_id": REQ_1,
                "action": "force_confirm",
            }
        )


def test_m1_invalidation_during_graph_resume_returns_409_stale() -> None:
    """M-1: if meeting deletion fires while graph.resume() is awaited, task becomes STALE (409)."""
    from app.agent.dependencies import SelectionDependencyTracker

    tracker = SelectionDependencyTracker()

    class _DeletingDuringResumeGraph:
        async def start(
            self,
            *,
            slots: tuple[int, ...],
            generation: int,
            status_codes: tuple[int, ...],
            premise_flags: tuple[bool, ...],
            same_name_flags: tuple[bool, ...],
            cross_conflict_flags: tuple[bool, ...],
        ) -> tuple[str, tuple[int, ...], int]:
            return ("WAITING_INPUT", slots, 2)

        async def resume(
            self,
            *,
            selected_slots: tuple[int, ...],
            action: str,
        ) -> tuple[str, tuple[int, ...], int]:
            tracker.invalidate_meeting("mtg_21")
            return ("DONE", selected_slots, 4)

        async def aclose(self) -> bool:
            return True

    async def _run() -> None:
        mtgs, utts = _golden_fixture()
        adapter = _make_adapter(mtgs, utts)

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
            lineage_scope_verifier=adapter.verify_scope,
            lineage_reread_scope_verifier=adapter.verify_reread_scope,
            lineage_candidate_verifier=adapter.verify_candidates,
            lineage_graph_factory=lambda _g: _DeletingDuringResumeGraph(),
            dependency_tracker=tracker,
        )

        async def fallback_app(scope: Any, receive: Any, send: Any) -> None:
            raise AssertionError("should not fall through")

        mw = AgentRoutesMiddleware(
            fallback_app,
            runner=runner,
            token=TOKEN,
            runtime_probe=lambda: True,
            audit_enabled=True,
            lineage_enabled=True,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=mw), base_url="http://test"
        ) as c:
            created = await c.post(
                "/api/v1/agent/tasks",
                headers=_agent_headers(SESS_A),
                json={
                    "request_id": REQ_1,
                    "kind": "lineage",
                    "generation": 1,
                    "scope": _build_lineage_scope_json(_golden_scope()),
                    "snapshot": GOLDEN_W30_DIGEST,
                },
            )
            assert created.status_code == 201
            tid = created.json()["task_id"]
            sub = await c.post(
                f"/api/v1/agent/tasks/{tid}/candidates",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 1,
                    "snapshot": GOLDEN_W30_DIGEST,
                    "items": [
                        {
                            "slot": 1,
                            "status": "ambiguous",
                            "refs": [{"meeting_id": "mtg_21", "row": 0, "utterance_id": "utt_21_1"}],
                            "has_unverified_premise": False,
                            "same_name_distinct_object": False,
                        }
                    ],
                },
            )
            assert sub.status_code == 200
            st = await c.get(f"/api/v1/agent/tasks/{tid}", headers=_agent_headers(SESS_A, 1))
            pause_id = st.json()["pause_id"]
            res = await c.post(
                f"/api/v1/agent/tasks/{tid}/resume",
                headers=_agent_headers(SESS_A),
                json={
                    "generation": 1,
                    "snapshot": GOLDEN_W30_DIGEST,
                    "pause_id": pause_id,
                    "action": "keep_pending",
                },
            )
            assert res.status_code == 409
            assert res.json()["error"]["code"] == "AGENT_STALE"
            st_after = await c.get(f"/api/v1/agent/tasks/{tid}", headers=_agent_headers(SESS_A, 1))
            assert st_after.status_code == 200
            assert st_after.json()["state"] == "STALE"
        await runner.shutdown()

    asyncio.run(_run())


def test_l5_64_slot_payload_fits_64k_and_rejects_row_6000() -> None:
    """L-5: valid 64-slot lineage payload fits within 65,536 B cap; row=6000 rejected."""
    payload_64 = {
        "generation": 1,
        "snapshot": GOLDEN_W30_DIGEST,
        "items": [
            {
                "slot": i,
                "status": "active",
                "refs": [{"meeting_id": "mtg_28", "row": 0, "utterance_id": "utt_28_1"}],
                "has_unverified_premise": False,
                "same_name_distinct_object": False,
            }
            for i in range(1, 65)
        ],
    }
    raw = json.dumps(payload_64, separators=(",", ":")).encode("utf-8")
    assert len(raw) < 65_536
    parsed = parse_lineage_candidates_payload(payload_64)
    assert len(parsed.items) == 64

    bad_row = {
        "generation": 1,
        "snapshot": GOLDEN_W30_DIGEST,
        "items": [
            {
                "slot": 1,
                "status": "active",
                "refs": [{"meeting_id": "mtg_28", "row": 6000, "utterance_id": "utt_28_1"}],
                "has_unverified_premise": False,
                "same_name_distinct_object": False,
            }
        ],
    }
    with pytest.raises(AgentError) as exc_info:
        parse_lineage_candidates_payload(bad_row)
    assert exc_info.value.status_code == 422
