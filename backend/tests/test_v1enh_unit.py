"""M5 unit tests: Schema v5 migration, 7-section summary + Map-Reduce, glossary extraction, hotwords & usage."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from app.domain.v1enh.glossary import (
    MAX_ACTIVE_HOTWORDS,
    build_active_hotwords,
    extract_terms_rule_based,
)
from app.domain.v1enh.summary import (
    SUMMARY_SECTION_HEADINGS,
    build_export_filename,
    generate_meeting_summary,
)
from app.domain.v1enh.usage import estimate_cost_cny, estimate_tokens
from app.providers.base import ConnectivityResult, LLMProvider
from app.providers.mock import MockLLMProvider
from app.storage.database import SCHEMA_VERSION, Database
from app.storage.explain_repo import CitationRecord, ExplanationRecord, MeetingQARecord, SegmentRecord
from app.storage.kb_repo import SearchCandidateChunk
from app.storage.meeting_repo import MeetingRecord, UtteranceView


class _StubCloudLLM(LLMProvider):
    """Deterministic non-mock LLM stub recording every stream_chat call."""

    def __init__(self) -> None:
        self.calls: list[list[dict[str, str]]] = []

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return "gpt-4o-mini"

    @property
    def is_mock(self) -> bool:
        return False

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        return ConnectivityResult(
            target="llm",
            provider="openai",
            ok=True,
            latency_ms=1,
            message="ok",
            is_mock=False,
        )

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        self.calls.append(messages)
        user_msg = messages[-1]["content"]
        if "阶段" in user_msg and "发言记录" in user_msg:
            yield "- 阶段要点：讨论了滚动12个月与退款回滚规则。"
            return
        yield "\n".join(
            [
                "# 会议纪要：云端测试",
                "",
                "## 1. 会议信息",
                "- 主题：云端测试",
                "",
                "## 2. 议题列表",
                "1. 积分过期策略",
                "",
                "## 3. 核心结论",
                "- 改为滚动12个月过期",
                "",
                "## 4. 需求变更点",
                "- 过期策略变更（📎 会员积分PRD-v2.md › 3. 过期规则）",
                "",
                "## 5. 待确认问题",
                "- 老用户存量积分迁移口径",
                "",
                "## 6. Action Items",
                "- [ ] @他人：补充迁移方案",
                "",
                "## 7. 风险与依赖",
                "- 存量数据兼容风险",
            ]
        )


def test_sqlite_smooth_migration_from_v4_to_v6(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v4.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at_ms INTEGER NOT NULL)"
    )
    conn.execute("INSERT INTO schema_migrations VALUES (1, 1000), (2, 2000), (3, 3000), (4, 4000)")
    conn.commit()
    conn.close()

    db = Database(db_path)
    db.initialize()

    assert SCHEMA_VERSION == 6
    with db.connection() as conn:
        versions = {
            int(r["version"])
            for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        assert {1, 2, 3, 4, 5, 6}.issubset(versions)

        tables = {
            str(r["name"])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {"summaries", "kb_terms", "usage_records"}.issubset(tables)

        # Verify case-insensitive uniqueness on (kb_id, lower(term))
        conn.execute(
            """
            INSERT INTO kb_terms (id, kb_id, term, definition, created_at, updated_at)
            VALUES ('trm_1', 'default', 'SKU', '库存量单位', '2026-11-21T00:00:00Z', '2026-11-21T00:00:00Z')
            """
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO kb_terms (id, kb_id, term, definition, created_at, updated_at)
                VALUES ('trm_2', 'default', 'sku', '重复大小写', '2026-11-21T00:00:00Z', '2026-11-21T00:00:00Z')
                """
            )


def _sample_meeting() -> MeetingRecord:
    return MeetingRecord(
        id="mtg_unit_1",
        title="会员积分V3评审",
        kb_ids=["default"],
        status="ended",
        source_mode="replay",
        started_at="2026-11-21T10:00:00Z",
        ended_at="2026-11-21T10:20:00Z",
        duration_s=1200,
        created_at="2026-11-21T10:00:00Z",
    )


def _sample_utterances(count: int = 3, repeat_pad: int = 1) -> list[UtteranceView]:
    pad = "详细说明积分过期与退款逆向扣减的业务规则。" * repeat_pad
    return [
        UtteranceView(
            utterance_id=f"utt_{i}",
            meeting_id="mtg_unit_1",
            speaker_id="spk_other" if i % 2 == 0 else "spk_self",
            speaker_name="产品经理" if i % 2 == 0 else "我",
            speaker_color="#2563eb" if i % 2 == 0 else "#059669",
            channel="loopback" if i % 2 == 0 else "mic",
            text=f"第{i + 1}条发言：滚动12个月过期规则 {pad}",
            start_ms=i * 15_000,
            end_ms=i * 15_000 + 8_000,
            created_at="2026-11-21T10:01:00Z",
        )
        for i in range(count)
    ]


def _sample_segments(with_citation: bool = True) -> list[SegmentRecord]:
    cites = (
        [
            CitationRecord(
                citation_index=1,
                chunk_id="chk_1",
                doc_id="doc_1",
                kb_id="default",
                doc_name="会员积分PRD-v2.md",
                version="v2",
                heading_path="3. 过期规则",
                snippet="原规则每年12月31日统一清零",
                score=0.92,
            )
        ]
        if with_citation
        else []
    )
    exp = ExplanationRecord(
        segment_id="seg_1",
        meeting_id="mtg_unit_1",
        verbosity="standard",
        talk_md="把年底清零改成滚动12个月。",
        logic_md="- 按入账时间顺延12个月",
        relation_md="对比历史PRD有调整",
        questions_md="1. 老用户存量积分如何迁移？\n2. 退款后过期时间是否顺延？",
        content_md="完整解释",
        citations=cites,
        model="mock-gpt",
        provider="mock",
        is_mock=True,
        used_fallback=False,
        latency_ms=10,
        feedback=0,
        error_message=None,
        updated_at="2026-11-21T10:02:00Z",
    )
    return [
        SegmentRecord(
            segment_id="seg_1",
            meeting_id="mtg_unit_1",
            seq_num=1,
            speaker_id="spk_other",
            speaker_name="产品经理",
            speaker_color="#2563eb",
            start_ms=0,
            end_ms=8000,
            raw_text="积分过期从年底清零改为滚动12个月。",
            utterance_ids=["utt_0"],
            is_merged=False,
            status="done",
            created_at="2026-11-21T10:01:00Z",
            explanation=exp,
        )
    ]


def test_summary_seven_sections_and_unanswered_question_filter() -> None:
    qas = [
        MeetingQARecord(
            ask_id="ask_1",
            meeting_id="mtg_unit_1",
            segment_id="seg_1",
            selected_text=None,
            question="老用户存量积分如何迁移？",
            answer_md="老用户按原规则年底清零一次后再切换。",
            citations=[],
            model="mock-gpt",
            provider="mock",
            is_mock=True,
            status="done",
            error_message=None,
            created_at="2026-11-21T10:05:00Z",
        )
    ]
    res = asyncio.run(
        generate_meeting_summary(
            meeting=_sample_meeting(),
            utterances=_sample_utterances(2, repeat_pad=1),
            segments=_sample_segments(with_citation=True),
            qas=qas,
            llm_provider=MockLLMProvider(),
            map_reduce_threshold=6000,
        )
    )
    assert res.is_mock is True
    assert res.used_map_reduce is False
    for heading in SUMMARY_SECTION_HEADINGS:
        assert heading in res.content_md
    assert "📎 会员积分PRD-v2.md › 3. 过期规则" in res.content_md
    # Answered question should be filtered out, unanswered one kept
    sec5 = res.content_md.split("## 5. 待确认问题")[1].split("## 6. Action Items")[0]
    assert "老用户存量积分如何迁移" not in sec5
    assert "退款后过期时间是否顺延" in sec5


def test_summary_no_citation_does_not_hallucinate() -> None:
    res = asyncio.run(
        generate_meeting_summary(
            meeting=_sample_meeting(),
            utterances=_sample_utterances(1),
            segments=_sample_segments(with_citation=False),
            qas=[],
            llm_provider=MockLLMProvider(),
        )
    )
    sec4 = res.content_md.split("## 4. 需求变更点")[1].split("## 5. 待确认问题")[0]
    assert "知识库中未找到历史 PRD 对比出处" in sec4


def test_summary_triggers_map_reduce_for_long_meeting_mock_and_cloud() -> None:
    long_utts = _sample_utterances(count=6, repeat_pad=10)
    mock_res = asyncio.run(
        generate_meeting_summary(
            meeting=_sample_meeting(),
            utterances=long_utts,
            segments=[],
            qas=[],
            llm_provider=MockLLMProvider(),
            map_reduce_threshold=300,
        )
    )
    assert mock_res.used_map_reduce is True
    assert mock_res.is_mock is True
    assert "Map-Reduce" in mock_res.content_md
    for heading in SUMMARY_SECTION_HEADINGS:
        assert heading in mock_res.content_md

    cloud_llm = _StubCloudLLM()
    cloud_res = asyncio.run(
        generate_meeting_summary(
            meeting=_sample_meeting(),
            utterances=long_utts,
            segments=[],
            qas=[],
            llm_provider=cloud_llm,
            map_reduce_threshold=300,
        )
    )
    assert cloud_res.used_map_reduce is True
    assert cloud_res.is_mock is False
    # At least 2 map calls + 1 reduce call
    assert len(cloud_llm.calls) >= 3
    assert cloud_res.input_tokens > 0
    assert cloud_res.output_tokens > 0


def test_build_export_filename_sanitizes_invalid_chars() -> None:
    name = build_export_filename('会员/积分:V3*评审?', "mtg_1")
    assert "/" not in name and ":" not in name and "*" not in name and "?" not in name
    assert name.endswith(".md")


def test_glossary_rule_based_extraction_and_hotword_cap() -> None:
    chunks = [
        SearchCandidateChunk(
            chunk_id="chk_1",
            doc_id="doc_1",
            kb_id="default",
            doc_name="会员积分PRD.md",
            version="v2",
            heading_path="2. 积分过期",
            content=(
                "**滚动12个月**：每笔积分自获得起满12个月过期。\n"
                "系统支持积分冻结期（退款审核期间积分暂时不可用），并同步校验 SLA 指标。\n"
                "- 退款回滚：订单退款时按比例扣回已发放积分。"
            ),
            chunk_index=0,
            char_count=120,
        )
    ]
    extracted = extract_terms_rule_based(chunks)
    term_names = {c.term for c in extracted}
    assert "滚动12个月" in term_names
    assert "积分冻结期" in term_names
    assert "退款回滚" in term_names

    # Hotword cap & deduplication (case-insensitive)
    raw_terms = ["SKU", "sku", "滚动12个月"] + [f"术语{i}" for i in range(150)]
    hotwords = build_active_hotwords(raw_terms)
    assert len(hotwords) == MAX_ACTIVE_HOTWORDS == 100
    assert hotwords[0] == "SKU"
    assert hotwords[1] == "滚动12个月"


def test_usage_token_and_cost_estimation_formula() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("会员积分滚动12个月过期规则") > 0

    # Mock ALWAYS costs 0.0
    assert estimate_cost_cny(kind="asr", is_mock=True, audio_ms=60_000) == 0.0
    assert (
        estimate_cost_cny(kind="llm", is_mock=True, input_tokens=10_000, output_tokens=5_000)
        == 0.0
    )
    assert estimate_cost_cny(kind="embedding", is_mock=True, input_tokens=10_000) == 0.0

    # Non-mock produces positive CNY estimates
    assert estimate_cost_cny(kind="asr", is_mock=False, audio_ms=60_000) > 0.0
    assert (
        estimate_cost_cny(kind="llm", is_mock=False, input_tokens=1000, output_tokens=500)
        == pytest.approx(0.005, rel=1e-4)
    )
    assert (
        estimate_cost_cny(kind="embedding", is_mock=False, input_tokens=2000)
        == pytest.approx(0.001, rel=1e-4)
    )
