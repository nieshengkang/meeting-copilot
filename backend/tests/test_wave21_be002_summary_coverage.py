"""M21-BE-002（Wave 21）纪要覆盖所有有效转写 — 回归测试。

覆盖：
- AC-1：混合双路、有段、无段、仅本人、短确认、同毫秒、重聚类、合并段场景下，
  每条有效 utterance_id 在发给桩模型的实际消息里恰好出现一次，名称和顺序正确。
- AC-2：短会恰好一次 LLM 请求；长会全部 Map 输入与 Reduce 均携带首/中/尾承诺；
  6000 字边界按 Contract 05 的 compute_meeting_char_count 计数。
- AC-3：自动解释本人发言开关不变；无发言不虚构结论；旧记录（无 utterances）仍可读；
  人工编辑与导出保持字段。
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from app.core.secrets import InMemorySecretStore
from app.domain.v1enh.service import V1EnhService
from app.domain.v1enh.summary import (
    DEFAULT_MAP_REDUCE_CHAR_THRESHOLD,
    SUMMARY_SECTION_HEADINGS,
    _collect_window_items,
    compute_meeting_char_count,
    generate_meeting_summary,
)
from app.providers.base import ConnectivityResult, LLMProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import Database
from app.storage.explain_repo import (
    CitationRecord,
    ExplainRepository,
    ExplanationRecord,
    SegmentRecord,
)
from app.storage.kb_repo import KBRepository
from app.storage.meeting_repo import MeetingRecord, MeetingRepository, UtteranceView
from app.storage.settings_repo import SettingsRepository, default_settings_dict
from app.storage.v1enh_repo import V1EnhRepository

_MEETING_ID = "mtg_w21_be002"

_VALID_SUMMARY_MD = "\n".join(
    [
        "# 会议纪要：M21-BE-002 纪要覆盖",
        "",
        "## 1. 会议信息",
        "- 主题：M21-BE-002 纪要覆盖",
        "",
        "## 2. 议题列表",
        "- 积分过期规则",
        "",
        "## 3. 核心结论",
        "- 已覆盖",
        "",
        "## 4. 需求变更点",
        "- 无历史出处",
        "",
        "## 5. 待确认问题",
        "- 无",
        "",
        "## 6. Action Items",
        "- 无",
        "",
        "## 7. 风险与依赖",
        "- 无",
    ]
)


class _RecordingLLM(LLMProvider):
    """Non-mock stub that records every message actually sent to the model.

    Map-phase responses echo back the unique markers seen in the prompt so the
    Reduce prompt can be checked for end-to-end propagation.
    """

    def __init__(self) -> None:
        self.calls: list[list[dict[str, str]]] = []

    @property
    def provider_name(self) -> str:
        return "stub"

    @property
    def model_name(self) -> str:
        return "stub-m21-be-002"

    @property
    def is_mock(self) -> bool:
        return False

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        return ConnectivityResult(
            target="llm",
            provider=self.provider_name,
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
        self.calls.append([{"role": m["role"], "content": m["content"]} for m in messages])
        user = messages[-1]["content"]
        if "发言记录：" in user:
            found = re.findall(r"M21BE002-[A-Z0-9_-]+", user)
            yield "阶段摘要：" + (" ".join(found) if found else "无")
            return
        yield _VALID_SUMMARY_MD


def _call_text(call: list[dict[str, str]]) -> str:
    return "\n".join(m["content"] for m in call)


def _all_calls_text(llm: _RecordingLLM) -> str:
    return "\n".join(_call_text(call) for call in llm.calls)


def _meeting() -> MeetingRecord:
    return MeetingRecord(
        id=_MEETING_ID,
        title="M21-BE-002 纪要覆盖",
        kb_ids=[],
        status="ended",
        source_mode="replay",
        started_at="2026-12-22T10:00:00Z",
        ended_at="2026-12-22T10:05:00Z",
        duration_s=300,
        created_at="2026-12-22T10:00:00Z",
    )


def _utt(
    uid: str,
    text: str,
    start_ms: int,
    *,
    speaker_name: str = "产品经理",
    speaker_id: str = "spk_other",
    channel: str = "loopback",
    created_at: str = "2026-12-22T10:00:01Z",
    end_ms: int | None = None,
) -> UtteranceView:
    return UtteranceView(
        utterance_id=uid,
        meeting_id=_MEETING_ID,
        speaker_id=speaker_id,
        speaker_name=speaker_name,
        speaker_color="#2563eb",
        channel=channel,
        text=text,
        start_ms=start_ms,
        end_ms=start_ms + 1000 if end_ms is None else end_ms,
        created_at=created_at,
    )


def _citation(index: int = 1) -> CitationRecord:
    return CitationRecord(
        citation_index=index,
        chunk_id="chk_w21_be002",
        doc_id="doc_w21_be002",
        kb_id="default",
        doc_name="积分规则PRD.md",
        version="v2",
        heading_path="3. 过期规则",
        snippet="原规则每年 12 月 31 日统一清零",
        score=0.9,
    )


def _explanation(
    segment_id: str,
    *,
    talk_md: str = "",
    relation_md: str = "",
    questions_md: str = "",
    content_md: str = "",
    citations: list[CitationRecord] | None = None,
) -> ExplanationRecord:
    return ExplanationRecord(
        segment_id=segment_id,
        meeting_id=_MEETING_ID,
        verbosity="standard",
        talk_md=talk_md,
        logic_md="",
        relation_md=relation_md,
        questions_md=questions_md,
        content_md=content_md,
        citations=list(citations or []),
        model="stub-m21-be-002",
        provider="stub",
        is_mock=False,
        used_fallback=False,
        latency_ms=1,
        feedback=0,
        error_message=None,
        updated_at="2026-12-22T10:00:05Z",
    )


def _segment(
    segment_id: str,
    utterance_ids: list[str],
    *,
    start_ms: int = 0,
    end_ms: int = 1000,
    speaker_name: str = "产品经理",
    speaker_id: str = "spk_other",
    seq_num: int = 1,
    raw_text: str = "",
    is_merged: bool = False,
    explanation: ExplanationRecord | None = None,
) -> SegmentRecord:
    return SegmentRecord(
        segment_id=segment_id,
        meeting_id=_MEETING_ID,
        seq_num=seq_num,
        speaker_id=speaker_id,
        speaker_name=speaker_name,
        speaker_color="#2563eb",
        start_ms=start_ms,
        end_ms=end_ms,
        raw_text=raw_text,
        utterance_ids=list(utterance_ids),
        is_merged=is_merged,
        status="done",
        created_at="2026-12-22T10:00:02Z",
        explanation=explanation,
    )


def _assert_each_once(text: str, markers: list[str]) -> None:
    for marker in markers:
        assert text.count(marker) == 1, f"{marker} appears {text.count(marker)} times"


# ---------------------------------------------------------------------------
# AC-1 — fact input covers every valid utterance_id exactly once
# ---------------------------------------------------------------------------


def test_ac1_collect_window_items_uses_utterance_id_backbone_and_stable_time_order() -> None:
    """Core regression: segments exist but unsegmented (self) utterances must not be lost."""
    utterances = [
        _utt("utt_topic", "M21BE002-TOPIC 远端议题：积分过期规则。", 0),
        _utt(
            "utt_promise",
            "M21BE002-PROMISE 本人承诺：周三前交付验收清单。",
            1500,
            speaker_name="我",
            speaker_id="spk_self",
            channel="mic",
        ),
        _utt("utt_plan", "M21BE002-PLAN 远端测试安排：周五上午冒烟。", 3000),
    ]
    segments = [
        _segment(
            "seg_topic",
            ["utt_topic"],
            start_ms=0,
            raw_text="M21BE002-TOPIC 远端议题：积分过期规则。",
            explanation=_explanation("seg_topic", talk_md="M21BE002-TALK-TOPIC"),
        ),
        _segment(
            "seg_plan",
            ["utt_plan"],
            start_ms=3000,
            raw_text="M21BE002-PLAN 远端测试安排：周五上午冒烟。",
            explanation=_explanation("seg_plan", talk_md="M21BE002-TALK-PLAN"),
        ),
    ]

    items = _collect_window_items(utterances, segments)

    assert [item.utterance_id for item in items] == ["utt_topic", "utt_promise", "utt_plan"]
    assert [item.speaker_name for item in items] == ["产品经理", "我", "产品经理"]
    assert [item.start_ms for item in items] == [0, 1500, 3000]
    _assert_each_once("\n".join(item.text for item in items), ["M21BE002-TOPIC", "M21BE002-PROMISE", "M21BE002-PLAN"])
    # The semantic segment supplement is attached to its covered utterance only.
    assert items[0].explanation_talk == "M21BE002-TALK-TOPIC"
    assert items[1].explanation_talk == ""
    assert items[0].segment_id == "seg_topic"


def test_ac1_mixed_dual_channel_message_contains_every_utterance_id_exactly_once() -> None:
    """The real message sent to the stub model — not only the DB — has all markers once."""
    utterances = [
        _utt("utt_topic", "M21BE002-TOPIC 远端议题：积分过期规则。", 0),
        _utt(
            "utt_promise",
            "M21BE002-PROMISE 本人承诺：周三前交付验收清单。",
            1500,
            speaker_name="我",
            speaker_id="spk_self",
            channel="mic",
        ),
        _utt("utt_plan", "M21BE002-PLAN 远端测试安排：周五上午冒烟。", 3000),
    ]
    segments = [
        _segment("seg_topic", ["utt_topic"], start_ms=0, raw_text="M21BE002-TOPIC 远端议题：积分过期规则。"),
        _segment("seg_plan", ["utt_plan"], start_ms=3000, raw_text="M21BE002-PLAN 远端测试安排：周五上午冒烟。"),
    ]
    llm = _RecordingLLM()

    result = asyncio.run(
        generate_meeting_summary(
            meeting=_meeting(),
            utterances=utterances,
            segments=segments,
            qas=[],
            llm_provider=llm,
            map_reduce_threshold=6000,
        )
    )

    assert result.used_map_reduce is False
    assert len(llm.calls) == 1
    sent = _all_calls_text(llm)
    markers = ["M21BE002-TOPIC", "M21BE002-PROMISE", "M21BE002-PLAN"]
    _assert_each_once(sent, markers)
    assert sent.index(markers[0]) < sent.index(markers[1]) < sent.index(markers[2])
    assert "产品经理: M21BE002-TOPIC" in sent
    assert "我: M21BE002-PROMISE" in sent


def test_ac1_segmented_utterance_text_is_not_repeated_by_segment_raw_text() -> None:
    """A naive union would send the segment's raw_text a second time; assert once only."""
    utterances = [
        _utt("utt_s1", "M21BE002-SEG-A 前半句。", 0),
        _utt("utt_s2", "M21BE002-SEG-B 后半句。", 2000),
        _utt("utt_s3", "M21BE002-SEG-C 收尾句。", 4000),
    ]
    raw = "M21BE002-SEG-A 前半句。M21BE002-SEG-B 后半句。M21BE002-SEG-C 收尾句。"
    segments = [
        _segment("seg_multi", ["utt_s1", "utt_s2", "utt_s3"], start_ms=0, end_ms=5000, raw_text=raw)
    ]
    llm = _RecordingLLM()

    asyncio.run(
        generate_meeting_summary(
            meeting=_meeting(), utterances=utterances, segments=segments, qas=[], llm_provider=llm
        )
    )

    sent = _all_calls_text(llm)
    _assert_each_once(sent, ["M21BE002-SEG-A", "M21BE002-SEG-B", "M21BE002-SEG-C"])


def test_ac1_segment_citations_are_attached_to_anchor_utterance_once() -> None:
    """Semantic segment citations are a supplement on the anchor fact only."""
    utterances = [
        _utt("utt_c1", "M21BE002-CITE-1 积分按自然年清零。", 0),
        _utt("utt_c2", "M21BE002-CITE-2 改为滚动十二个月。", 1000),
    ]
    seg = _segment(
        "seg_cite",
        ["utt_c1", "utt_c2"],
        start_ms=0,
        raw_text="M21BE002-CITE-1 积分按自然年清零。M21BE002-CITE-2 改为滚动十二个月。",
        explanation=_explanation(
            "seg_cite", talk_md="M21BE002-CITE-TALK",
            relation_md="原规则每年 12 月 31 日统一清零 [#1]", citations=[_citation(1)],
        ),
    )

    items = _collect_window_items(utterances, [seg])
    assert sum(1 for item in items if item.citations) == 1
    assert items[0].utterance_id == "utt_c1"
    assert items[0].citations[0].doc_name == "积分规则PRD.md"

    llm = _RecordingLLM()
    asyncio.run(
        generate_meeting_summary(
            meeting=_meeting(), utterances=utterances, segments=[seg], qas=[], llm_provider=llm,
            summary_evidence_fn=lambda row: [_citation(1)],
        )
    )
    sent = _all_calls_text(llm)
    assert sent.count("【S1】") == 1
    assert "M21BE002-CITE-1 积分按自然年清零。 【S1】" in sent
    assert "积分规则PRD.md" not in sent and "原规则每年 12 月 31 日统一清零" not in sent


def test_ac1_unsegmented_and_short_confirmation_utterances_survive_with_segments() -> None:
    """Short confirmations/comments not included in any segment are still facts."""
    utterances = [
        _utt("utt_covered", "M21BE002-COVERED 远端议题：积分过期规则。", 0),
        _utt("utt_short", "M21BE002-CONFIRM-A 嗯，收到。", 1200),
        _utt("utt_short2", "M21BE002-CONFIRM-B 好的。", 1400),
    ]
    segments = [
        _segment(
            "seg_covered",
            ["utt_covered"],
            start_ms=0,
            raw_text="M21BE002-COVERED 远端议题：积分过期规则。",
        )
    ]
    llm = _RecordingLLM()

    asyncio.run(
        generate_meeting_summary(
            meeting=_meeting(), utterances=utterances, segments=segments, qas=[], llm_provider=llm
        )
    )

    sent = _all_calls_text(llm)
    _assert_each_once(sent, ["M21BE002-COVERED", "M21BE002-CONFIRM-A", "M21BE002-CONFIRM-B"])
    assert sent.index("M21BE002-COVERED") < sent.index("M21BE002-CONFIRM-A")


def test_ac1_only_self_meeting_survives_without_any_segment() -> None:
    """Only-mic meetings (explain_self=False → zero segments) still reach the summary."""
    utterances = [
        _utt("utt_self_1", "M21BE002-SELF-1 我：周三前交付验收清单。", 0, speaker_name="我", speaker_id="spk_self", channel="mic"),
        _utt("utt_self_2", "M21BE002-SELF-2 我：周五约评审。", 1000, speaker_name="我", speaker_id="spk_self", channel="mic"),
    ]
    llm = _RecordingLLM()

    result = asyncio.run(
        generate_meeting_summary(
            meeting=_meeting(), utterances=utterances, segments=[], qas=[], llm_provider=llm
        )
    )

    assert result.used_map_reduce is False
    sent = _all_calls_text(llm)
    _assert_each_once(sent, ["M21BE002-SELF-1", "M21BE002-SELF-2"])
    assert "我: M21BE002-SELF-1" in sent


def test_ac1_same_millisecond_utterances_keep_stable_time_order() -> None:
    """Equal start_ms must not rely on dict/set iteration order: created_at then input order."""
    early = _utt("utt_early", "M21BE002-TIE-EARLY 早到先说的。", 5000, created_at="2026-12-22T10:00:01Z")
    middle = _utt("utt_middle", "M21BE002-TIE-MIDDLE 中间说的。", 5000, created_at="2026-12-22T10:00:02Z")
    late = _utt("utt_late", "M21BE002-TIE-LATE 最后说的。", 5000, created_at="2026-12-22T10:00:03Z")

    items = _collect_window_items([late, early, middle], [])
    assert [item.utterance_id for item in items] == ["utt_early", "utt_middle", "utt_late"]

    # Exact ties keep the incoming (list_utterances row) order, i.e. sort is stable.
    a = _utt("utt_a", "M21BE002-TIE-A 甲。", 5000, created_at="2026-12-22T10:00:01Z")
    b = _utt("utt_b", "M21BE002-TIE-B 乙。", 5000, created_at="2026-12-22T10:00:01Z")
    assert [item.utterance_id for item in _collect_window_items([b, a], [])] == ["utt_b", "utt_a"]

    llm = _RecordingLLM()
    asyncio.run(generate_meeting_summary(meeting=_meeting(), utterances=[late, early, middle], segments=[], qas=[], llm_provider=llm))
    sent = _all_calls_text(llm)
    assert sent.index("M21BE002-TIE-EARLY") < sent.index("M21BE002-TIE-MIDDLE") < sent.index("M21BE002-TIE-LATE")


def test_ac1_reclustered_speaker_names_come_from_final_utterance_not_stale_segment() -> None:
    """After global voiceprint recluster, utterance.speaker_name is the final truth."""
    utterances = [
        _utt("utt_rc_1", "M21BE002-RC-1 重聚类后张敏的发言。", 0, speaker_name="客户部-张敏", speaker_id="spk_new_1"),
        _utt("utt_rc_2", "M21BE002-RC-2 重聚类后张敏的第二句。", 2000, speaker_name="客户部-张敏", speaker_id="spk_new_1"),
    ]
    segments = [
        _segment(
            "seg_rc",
            ["utt_rc_1", "utt_rc_2"],
            start_ms=0,
            speaker_name="他人 1",  # 重聚类前旧名，不得当最终名
            speaker_id="spk_old",
            raw_text="M21BE002-RC-1 重聚类后张敏的发言。M21BE002-RC-2 重聚类后张敏的第二句。",
        )
    ]

    items = _collect_window_items(utterances, segments)
    assert [item.speaker_name for item in items] == ["客户部-张敏", "客户部-张敏"]

    llm = _RecordingLLM()
    asyncio.run(generate_meeting_summary(meeting=_meeting(), utterances=utterances, segments=segments, qas=[], llm_provider=llm))
    sent = _all_calls_text(llm)
    assert "客户部-张敏: M21BE002-RC-1" in sent
    assert "他人 1" not in sent


def test_ac1_merged_segment_utterances_each_once_and_explanation_attached_once() -> None:
    """A merged (is_merged=True) segment covers several utterances: one fact each, no repeat."""
    utterances = [
        _utt("utt_m1", "M21BE002-M1 合并段第一句。", 0),
        _utt("utt_m2", "M21BE002-M2 合并段第二句。", 1000),
        _utt("utt_m3", "M21BE002-M3 合并段第三句。", 2000),
    ]
    merged = _segment(
        "seg_merged",
        ["utt_m1", "utt_m2", "utt_m3"],
        start_ms=0,
        end_ms=3000,
        raw_text="M21BE002-M1 合并段第一句。M21BE002-M2 合并段第二句。M21BE002-M3 合并段第三句。",
        is_merged=True,
        explanation=_explanation("seg_merged", talk_md="M21BE002-MERGED-TALK"),
    )

    items = _collect_window_items(utterances, [merged])
    assert [item.utterance_id for item in items] == ["utt_m1", "utt_m2", "utt_m3"]
    assert sum(1 for item in items if item.explanation_talk == "M21BE002-MERGED-TALK") == 1
    assert sum(1 for item in items if item.segment_id == "seg_merged") == 3

    llm = _RecordingLLM()
    asyncio.run(generate_meeting_summary(meeting=_meeting(), utterances=utterances, segments=[merged], qas=[], llm_provider=llm))
    _assert_each_once(_all_calls_text(llm), ["M21BE002-M1", "M21BE002-M2", "M21BE002-M3"])


def test_ac1_legacy_record_without_utterances_falls_back_to_segments() -> None:
    """Old records with no utterance rows stay readable via their existing segments."""
    segment = _segment(
        "seg_legacy",
        [],
        start_ms=0,
        end_ms=1000,
        raw_text="M21BE002-LEGACY 无转写旧记录已有段。",
        explanation=_explanation("seg_legacy", talk_md="M21BE002-LEGACY-TALK"),
    )
    items = _collect_window_items([], [segment])
    assert len(items) == 1
    assert items[0].text == "M21BE002-LEGACY 无转写旧记录已有段。"
    assert items[0].explanation_talk == "M21BE002-LEGACY-TALK"

    llm = _RecordingLLM()
    asyncio.run(generate_meeting_summary(meeting=_meeting(), utterances=[], segments=[segment], qas=[], llm_provider=llm))
    assert "M21BE002-LEGACY" in _all_calls_text(llm)


def test_ac1_unknown_segment_utterance_ids_do_not_create_ghost_facts() -> None:
    """A segment id that refers to no valid utterance must not add a fabricated fact."""
    utterances = [_utt("utt_only", "M21BE002-ONLY 唯一有效转写。", 0)]
    bad = _segment("seg_bad", ["utt_missing"], start_ms=0, raw_text="M21BE002-GHOST 不该出现。")

    items = _collect_window_items(utterances, [bad])
    assert [item.utterance_id for item in items] == ["utt_only"]
    assert all("M21BE002-GHOST" not in item.text for item in items)


# ---------------------------------------------------------------------------
# AC-2 — short meeting one request; long meeting all Map inputs + Reduce
# ---------------------------------------------------------------------------


def test_ac2_short_meeting_sends_exactly_one_llm_request() -> None:
    utterances = [
        _utt("utt_short_1", "M21BE002-SHORT-1 第一句。", 0),
        _utt("utt_short_2", "M21BE002-SHORT-2 第二句。", 1000),
    ]
    llm = _RecordingLLM()

    result = asyncio.run(
        generate_meeting_summary(meeting=_meeting(), utterances=utterances, segments=[], qas=[], llm_provider=llm)
    )

    assert result.used_map_reduce is False
    assert len(llm.calls) == 1
    _assert_each_once(_all_calls_text(llm), ["M21BE002-SHORT-1", "M21BE002-SHORT-2"])


def _long_meeting_utterances() -> list[UtteranceView]:
    marks = ["M21BE002-PROMISE-FIRST", "M21BE002-PROMISE-MIDDLE", "M21BE002-PROMISE-LAST"]
    texts = []
    for i in range(9):
        if i == 0:
            texts.append(f"M21BE002-L00 {marks[0]} 首处承诺：周三交付。")
        elif i == 4:
            texts.append(f"M21BE002-L04 {marks[1]} 中处承诺：周四联调。")
        elif i == 8:
            texts.append(f"M21BE002-L08 {marks[2]} 尾处承诺：周五验收。")
        else:
            texts.append(f"M21BE002-L{i:02d} 普通讨论内容" + "讨论细节" * 20)
    return [_utt(f"utt_long_{i}", texts[i], i * 1000, created_at=f"2026-12-22T10:00:{i:02d}Z") for i in range(9)]


def test_ac2_long_meeting_all_map_inputs_and_reduce_carry_first_mid_last_promises() -> None:
    utterances = _long_meeting_utterances()
    llm = _RecordingLLM()

    result = asyncio.run(
        generate_meeting_summary(
            meeting=_meeting(), utterances=utterances, segments=[], qas=[], llm_provider=llm, map_reduce_threshold=600
        )
    )

    assert result.used_map_reduce is True
    assert len(llm.calls) >= 3  # at least two Map calls plus one Reduce
    map_calls = llm.calls[:-1]
    reduce_call = llm.calls[-1]

    map_user_text = "\n".join(call[-1]["content"] for call in map_calls)
    all_marks = [f"M21BE002-L{i:02d}" for i in range(9)]
    _assert_each_once(map_user_text, all_marks)
    for mark in ["M21BE002-PROMISE-FIRST", "M21BE002-PROMISE-MIDDLE", "M21BE002-PROMISE-LAST"]:
        assert map_user_text.count(mark) == 1

    # "首、中、尾三处承诺均传递": each lands in a distinct Map window, then all in Reduce.
    first_call = next(c for c in map_calls if "M21BE002-PROMISE-FIRST" in c[-1]["content"])
    middle_call = next(c for c in map_calls if "M21BE002-PROMISE-MIDDLE" in c[-1]["content"])
    last_call = next(c for c in map_calls if "M21BE002-PROMISE-LAST" in c[-1]["content"])
    assert first_call is map_calls[0]
    assert last_call is map_calls[-1]
    assert middle_call not in (first_call, last_call)

    reduce_text = _call_text(reduce_call)
    assert "会议记录/阶段摘要" in reduce_text
    for mark in ["M21BE002-PROMISE-FIRST", "M21BE002-PROMISE-MIDDLE", "M21BE002-PROMISE-LAST"]:
        assert mark in reduce_text
    assert reduce_text.count("M21BE002-PROMISE-FIRST") == 1


def test_ac2_6000_char_boundary_uses_contract_05_count() -> None:
    """Contract 05 §1.1 count: utterances + segments (raw_text + explanation.content_md)."""
    exactly = "甲" * DEFAULT_MAP_REDUCE_CHAR_THRESHOLD
    assert DEFAULT_MAP_REDUCE_CHAR_THRESHOLD == 6000
    assert compute_meeting_char_count([_utt("utt_b1", exactly, 0)], []) == 6000

    llm_at = _RecordingLLM()
    at_result = asyncio.run(
        generate_meeting_summary(meeting=_meeting(), utterances=[_utt("utt_b1", exactly, 0)], segments=[], qas=[], llm_provider=llm_at)
    )
    assert at_result.used_map_reduce is False
    assert len(llm_at.calls) == 1

    over = "甲" * (DEFAULT_MAP_REDUCE_CHAR_THRESHOLD + 1)
    llm_over = _RecordingLLM()
    over_result = asyncio.run(
        generate_meeting_summary(meeting=_meeting(), utterances=[_utt("utt_b2", over, 0)], segments=[], qas=[], llm_provider=llm_over)
    )
    assert over_result.used_map_reduce is True
    assert len(llm_over.calls) >= 2

    # The same boundary counts segment raw_text and explanation.content_md.
    seg = _segment(
        "seg_boundary",
        ["utt_b3"],
        start_ms=0,
        raw_text="乙" * 2000,
        explanation=_explanation("seg_boundary", content_md="丙" * 1000),
    )
    assert compute_meeting_char_count([_utt("utt_b3", "甲" * 3000, 0)], [seg]) == 6000
    seg_over = _segment(
        "seg_boundary_over",
        ["utt_b3"],
        start_ms=0,
        raw_text="乙" * 2000,
        explanation=_explanation("seg_boundary_over", content_md="丙" * 1001),
    )
    assert compute_meeting_char_count([_utt("utt_b3", "甲" * 3000, 0)], [seg_over]) == 6001


# ---------------------------------------------------------------------------
# AC-3 — switch unchanged, empty meeting, manual edit / export
# ---------------------------------------------------------------------------


def test_ac3_explain_self_default_switch_is_unchanged() -> None:
    cfg = default_settings_dict()
    assert cfg["explain"]["explain_self"] is False
    from app.domain.explain.segmenter import ExplainSettingsConfig

    assert ExplainSettingsConfig().explain_self is False


def test_ac3_empty_meeting_does_not_fabricate_conclusions() -> None:
    llm = _RecordingLLM()
    result = asyncio.run(
        generate_meeting_summary(meeting=_meeting(), utterances=[], segments=[], qas=[], llm_provider=llm)
    )
    assert result.used_map_reduce is False
    assert len(llm.calls) == 1
    assert "（无发言记录）" in _all_calls_text(llm)
    assert _collect_window_items([], []) == []


def _make_v1enh_service(tmp_path: Path) -> tuple[V1EnhService, dict[str, Any]]:
    db = Database(tmp_path / "w21_be002_service.db")
    db.initialize()
    settings_repo = SettingsRepository(db)
    meeting_repo = MeetingRepository(db)
    explain_repo = ExplainRepository(db)
    kb_repo = KBRepository(db)
    v1enh_repo = V1EnhRepository(db)
    secret_store = InMemorySecretStore()
    registry = ProviderRegistry()
    service = V1EnhService(
        v1enh_repo=v1enh_repo,
        meeting_repo=meeting_repo,
        explain_repo=explain_repo,
        kb_repo=kb_repo,
        settings_repo=settings_repo,
        secret_store=secret_store,
        provider_registry=registry,
    )
    return service, {"meeting_repo": meeting_repo, "registry": registry}


def test_ac3_manual_edit_and_export_keep_all_fields(tmp_path: Path) -> None:
    service, ctx = _make_v1enh_service(tmp_path)
    ctx["meeting_repo"].create_meeting(
        meeting_id="mtg_w21_be002_edit", title="M21-BE-002 编辑导出", kb_ids=[], source_mode="replay", status="ended"
    )
    ctx["registry"].resolve_llm = lambda *args, **kwargs: _RecordingLLM()  # type: ignore[method-assign]

    async def _run() -> None:
        original = await service.generate_summary("mtg_w21_be002_edit")
        assert original.is_mock is False
        assert all(h in original.content_md for h in SUMMARY_SECTION_HEADINGS)

        edited_md = original.content_md + "\n- 人工编辑：M21BE002-MANUAL 保留。\n"
        updated = service.update_summary(
            "mtg_w21_be002_edit", content_md=edited_md, expected_revision=original.revision
        )
        assert updated.content_md == edited_md
        for field in ("model", "provider", "is_mock", "used_map_reduce"):
            assert getattr(updated, field) == getattr(original, field)

        artifact = service.export_summary("mtg_w21_be002_edit", format="md")
        assert artifact.content.decode("utf-8") == edited_md
        assert "M21BE002-MANUAL" in artifact.content.decode("utf-8")

    asyncio.run(_run())
