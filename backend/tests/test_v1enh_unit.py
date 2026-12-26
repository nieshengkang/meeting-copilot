"""M5 unit tests: Schema v5 migration, 7-section summary + Map-Reduce, glossary extraction, hotwords & usage."""

from __future__ import annotations

import asyncio
import io
import sqlite3
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path

import docx
import pytest

from app.domain.v1enh.export import (
    ExportArtifact,
    build_summary_export_filename,
    build_transcript_export_filename,
    render_summary_docx,
    render_summary_html,
    render_transcript_md,
    render_transcript_srt,
    render_transcript_txt,
    render_transcript_vtt,
)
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

    assert SCHEMA_VERSION == 8
    with db.connection() as conn:
        versions = {
            int(r["version"])
            for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        assert {1, 2, 3, 4, 5, 6, 7, 8}.issubset(versions)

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
        relation_md="原规则每年12月31日统一清零 [#1]" if with_citation else "",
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
    segments = _sample_segments(with_citation=True)
    cites = segments[0].explanation.citations
    # The old PRD supports only the historical rule, not this meeting's proposal.
    segments[0] = replace(
        segments[0], raw_text="原规则每年12月31日统一清零。" + segments[0].raw_text,
    )
    utterances = _sample_utterances(2, repeat_pad=1)
    utterances[0] = replace(utterances[0], text=segments[0].raw_text)
    qas = [
        MeetingQARecord(
            ask_id="ask_1",
            meeting_id="mtg_unit_1",
            segment_id="seg_1",
            selected_text=None,
            question="老用户存量积分如何迁移？",
            answer_md="原规则每年12月31日统一清零 [#1]。",
            citations=cites,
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
            utterances=utterances,
            segments=segments,
            qas=qas,
            llm_provider=MockLLMProvider(),
            map_reduce_threshold=6000,
            summary_evidence_fn=lambda row: cites,
        )
    )
    assert res.is_mock is True
    assert res.used_map_reduce is False
    for heading in SUMMARY_SECTION_HEADINGS:
        assert heading in res.content_md
    assert "📎 会员积分PRD-v2.md（v2） › 3. 过期规则" in res.content_md
    changes = res.content_md.split("## 4. 需求变更点")[1].split("## 5. 待确认问题")[0]
    assert "原规则每年12月31日统一清零（📎" in changes
    assert "滚动12个月" not in changes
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
    assert "无可核对的历史 PRD 出处" in sec4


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


def _export_utterances() -> list[UtteranceView]:
    return [
        UtteranceView(
            utterance_id="utt_0",
            meeting_id="mtg_unit_1",
            speaker_id="spk_other",
            speaker_name="产品经理",
            speaker_color="#2563eb",
            channel="loopback",
            text="积分过期改成滚动12个月。",
            start_ms=0,
            end_ms=2200,
            created_at="2026-11-21T10:01:00Z",
        ),
        UtteranceView(
            utterance_id="utt_1",
            meeting_id="mtg_unit_1",
            speaker_id="spk_self",
            speaker_name="我",
            speaker_color="#059669",
            channel="mic",
            text="收到，那退款回滚时\n怎么处理？",
            start_ms=2600,
            end_ms=4800,
            created_at="2026-11-21T10:01:05Z",
        ),
        UtteranceView(
            utterance_id="utt_2",
            meeting_id="mtg_unit_1",
            speaker_id="spk_other",
            speaker_name="产品经理",
            speaker_color="#2563eb",
            channel="loopback",
            text="零时长兜底",
            start_ms=5000,
            end_ms=5000,
            created_at="2026-11-21T10:01:09Z",
        ),
    ]


def test_transcript_export_srt_vtt_txt_md_generators() -> None:
    utterances = _export_utterances()

    srt = render_transcript_srt(utterances)
    blocks = srt.strip().split("\n\n")
    assert len(blocks) == 3
    assert blocks[0].splitlines() == [
        "1",
        "00:00:00,000 --> 00:00:02,200",
        "产品经理：积分过期改成滚动12个月。",
    ]
    # Multi-line utterance text is normalized into a single cue line
    assert blocks[1].splitlines() == [
        "2",
        "00:00:02,600 --> 00:00:04,800",
        "我：收到，那退款回滚时 怎么处理？",
    ]
    # Zero-length utterance still yields a syntactically valid cue (end > start)
    assert blocks[2].splitlines() == [
        "3",
        "00:00:05,000 --> 00:00:05,001",
        "产品经理：零时长兜底",
    ]
    for expected_index, block in enumerate(blocks, start=1):
        lines = block.splitlines()
        assert lines[0] == str(expected_index)
        start_ts, end_ts = lines[1].split(" --> ")
        assert len(start_ts) == len("00:00:00,000") and len(end_ts) == len("00:00:00,000")
        assert end_ts > start_ts

    vtt = render_transcript_vtt(utterances)
    assert vtt.startswith("WEBVTT\n\n1\n00:00:00.000 --> 00:00:02.200\n")
    assert "00:00:05.000 --> 00:00:05.001" in vtt

    txt = render_transcript_txt(utterances)
    assert txt.splitlines() == [
        "[00:00:00] 产品经理：积分过期改成滚动12个月。",
        "[00:00:02] 我：收到，那退款回滚时 怎么处理？",
        "[00:00:05] 产品经理：零时长兜底",
    ]

    md = render_transcript_md("会员积分V3评审", utterances)
    md_lines = md.splitlines()
    assert md_lines[0] == "# 会议转写：会员积分V3评审"
    assert "- [00:00:00] **产品经理**：积分过期改成滚动12个月。" in md_lines
    assert "- [00:00:05] **产品经理**：零时长兜底" in md_lines

    # Empty input must not raise
    assert render_transcript_srt([]) == ""
    assert render_transcript_txt([]) == ""
    assert render_transcript_vtt([]).startswith("WEBVTT")
    assert render_transcript_md("", []).startswith("# 会议转写：未命名会议")


_EXPORT_SUMMARY_MD = (
    "# 会议纪要：导出测试\n\n"
    "## 1. 会议信息\n"
    "- 主题：导出测试\n"
    "- 时长：20 分钟\n\n"
    "## 2. 议题列表\n"
    "1. 积分过期策略\n"
    "2. 存量迁移\n\n"
    "## 3. 核心结论\n"
    "> 引用：结论需人工确认\n\n"
    "```text\n"
    "raw <script>alert(1)</script>\n"
    "```\n\n"
    "## 4. 需求变更点\n"
    "| 变更 | 说明 |\n"
    "| --- | --- |\n"
    "| 过期策略 | 滚动12个月 |\n\n"
    "## 5. 待确认问题\n"
    "正文包含 <script>alert('x')</script> 与 & 与 \"引号\"。\n"
)


def test_summary_export_docx_renders_headings_lists_code_and_table() -> None:
    docx_bytes = render_summary_docx(_EXPORT_SUMMARY_MD, title="导出测试")
    assert docx_bytes[:2] == b"PK"

    document = docx.Document(io.BytesIO(docx_bytes))
    headings = [(p.style.name, p.text) for p in document.paragraphs if p.style.name.startswith("Heading")]
    assert ("Heading 1", "会议纪要：导出测试") in headings
    assert ("Heading 2", "1. 会议信息") in headings
    assert ("Heading 2", "5. 待确认问题") in headings

    bullet_texts = [p.text for p in document.paragraphs if p.style.name == "List Bullet"]
    assert "主题：导出测试" in bullet_texts
    number_texts = [p.text for p in document.paragraphs if p.style.name == "List Number"]
    assert "积分过期策略" in number_texts

    all_text = "\n".join(p.text for p in document.paragraphs)
    # Script-like content stays literal text (never executable markup)
    assert "<script>alert('x')</script>" in all_text
    assert "raw <script>alert(1)</script>" in all_text

    assert len(document.tables) == 1
    table = document.tables[0]
    assert table.rows[0].cells[0].text == "变更"
    assert table.rows[1].cells[1].text == "滚动12个月"


def test_summary_export_html_is_self_contained_and_escaped() -> None:
    html_doc = render_summary_html(_EXPORT_SUMMARY_MD, title="导出测试")
    assert html_doc.startswith("<!DOCTYPE html>")
    assert "<title>导出测试</title>" in html_doc
    assert "<h1>会议纪要：导出测试</h1>" in html_doc
    assert "<h2>1. 会议信息</h2>" in html_doc
    assert "<ul><li>主题：导出测试</li>" in html_doc
    assert "<ol><li>积分过期策略</li>" in html_doc
    assert "<blockquote><p>引用：结论需人工确认</p></blockquote>" in html_doc
    assert "<pre><code>raw &lt;script&gt;alert(1)&lt;/script&gt;</code></pre>" in html_doc
    assert "<table><thead><tr><th>变更</th><th>说明</th></tr></thead>" in html_doc

    # Every piece of body text is HTML-escaped
    assert "<script>alert('x')</script>" not in html_doc
    assert "&lt;script&gt;alert(&#x27;x&#x27;)&lt;/script&gt;" in html_doc
    assert "&amp;" in html_doc
    assert "&quot;引号&quot;" in html_doc

    # Self-contained: no external resources / scripts / imports
    for forbidden in ("http://", "https://", "<link", "<script", "@import", "url("):
        assert forbidden not in html_doc

    # Fallback title derives from the first heading when no explicit title is given
    fallback = render_summary_html(_EXPORT_SUMMARY_MD)
    assert "<title>会议纪要：导出测试</title>" in fallback


def test_export_filenames_sanitize_and_use_expected_extensions() -> None:
    for extension in (".md", ".docx", ".html"):
        name = build_summary_export_filename('会员/积分:V3*评审?', "mtg_1", extension)
        assert name.endswith(f"-会议纪要{extension}")
        for forbidden in '<>:"/\\|?*':
            assert forbidden not in name
    for extension in (".srt", ".vtt", ".txt", ".md"):
        name = build_transcript_export_filename('会员/积分:V3*评审?', "mtg_1", extension)
        assert name.endswith(f"-会议转写{extension}")
        for forbidden in '<>:"/\\|?*':
            assert forbidden not in name

    # Empty title falls back to meeting id; overlong titles are truncated
    assert build_transcript_export_filename("   ", "mtg_1", ".srt") == "mtg_1-会议转写.srt"
    long_name = build_summary_export_filename("评" * 200, "mtg_1", ".docx")
    assert len(long_name) <= 64 + len("-会议纪要.docx")

    artifact = ExportArtifact(filename="会议-会议转写.srt", content=b"x", media_type="text/plain")
    assert artifact.extension == ".srt"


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
