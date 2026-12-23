"""M21-BE-010 (Wave 21) — 限制长会议上下文查询回归与一致性测试。

覆盖：
- AC-1：0、1、3、11、12、1000 段下 `build_rolling_context` 输出与旧全量读取切片逐字节一致；
        重生成早期段不会混入其后段落。
- AC-2：`list_prior_segments` SQL 返回不超过 11 段，且不反序列化 `explanations` 表。
- AC-3：多会议严格隔离，无串会。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.explain.explainer import build_rolling_context
from app.storage.database import Database
from app.storage.explain_repo import ExplainRepository
from app.storage.meeting_repo import MeetingRepository


def _seed_segments(repo: ExplainRepository, meeting_id: str, count: int) -> list[str]:
    ids: list[str] = []
    for idx in range(1, count + 1):
        seg_id = f"{meeting_id}_seg_{idx:04d}"
        repo.create_segment(
            segment_id=seg_id,
            meeting_id=meeting_id,
            speaker_id="spk_other",
            speaker_name=f"发言人{idx % 3}",
            speaker_color="#2563eb",
            start_ms=(idx - 1) * 1000,
            end_ms=idx * 1000,
            raw_text=f"第 {idx} 段关于业务规则 {idx} 的讨论。",
            utterance_ids=[f"u_{idx}"],
            status="done",
            seq_num=idx,
        )
        repo.upsert_explanation(
            segment_id=seg_id,
            meeting_id=meeting_id,
            verbosity="standard",
            talk_md=f"t{idx}",
            logic_md=f"l{idx}",
            relation_md=f"r{idx}",
            questions_md=f"q{idx}",
            content_md=f"c{idx}" * 40,
            citations=[],
            model="stub",
            provider="stub",
            is_mock=True,
            used_fallback=False,
            latency_ms=10,
        )
        ids.append(seg_id)
    return ids


@pytest.mark.parametrize("total_segments", [0, 1, 3, 11, 12, 1000])
def test_rolling_context_matches_legacy_slice_for_all_lengths(
    tmp_path: Path, total_segments: int
) -> None:
    db = Database(tmp_path / f"ctx_{total_segments}.db")
    db.initialize()
    MeetingRepository(db).create_meeting(
        meeting_id="mtg_main", title="长会上下文校验", kb_ids=[], source_mode="mock"
    )
    MeetingRepository(db).create_meeting(
        meeting_id="mtg_other", title="其他会议", kb_ids=[], source_mode="mock"
    )
    repo = ExplainRepository(db)
    _seed_segments(repo, "mtg_main", total_segments)
    _seed_segments(repo, "mtg_other", 5)

    # Simulate generating a new segment after `total_segments`
    target_seq = total_segments + 1
    legacy_all = repo.list_segments("mtg_main")
    legacy_prior = [s for s in legacy_all if s.seq_num < target_seq]
    bounded_prior = repo.list_prior_segments(
        "mtg_main",
        before_seq_num=target_seq,
        exclude_segment_id=f"mtg_main_seg_{target_seq:04d}",
        limit=11,
    )

    assert len(bounded_prior) <= 11
    assert len(bounded_prior) == min(total_segments, 11)
    assert all(s.meeting_id == "mtg_main" for s in bounded_prior)
    assert all(s.explanation is None for s in bounded_prior)
    assert build_rolling_context(bounded_prior) == build_rolling_context(legacy_prior)

    # Ask path (no before_seq_num) also matches legacy tail
    ask_bounded = repo.list_prior_segments("mtg_main", limit=11)
    assert len(ask_bounded) <= 11
    assert build_rolling_context(ask_bounded) == build_rolling_context(legacy_all)


def test_regenerate_early_segment_never_sees_later_segments(tmp_path: Path) -> None:
    db = Database(tmp_path / "regen_early.db")
    db.initialize()
    MeetingRepository(db).create_meeting(
        meeting_id="mtg_early", title="早期重生成", kb_ids=[], source_mode="mock"
    )
    repo = ExplainRepository(db)
    ids = _seed_segments(repo, "mtg_early", 25)

    prior_for_5 = repo.list_prior_segments(
        "mtg_early",
        before_seq_num=5,
        exclude_segment_id=ids[4],
        limit=11,
    )
    assert [s.seq_num for s in prior_for_5] == [1, 2, 3, 4]
    ctx = build_rolling_context(prior_for_5)
    assert "第 5 段" not in ctx
    assert "第 25 段" not in ctx

    prior_for_1 = repo.list_prior_segments(
        "mtg_early",
        before_seq_num=1,
        exclude_segment_id=ids[0],
        limit=11,
    )
    assert prior_for_1 == []
