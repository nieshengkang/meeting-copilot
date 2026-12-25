"""Wave 22 M22-BE-003 tests: 4 built-in summary templates, strict validation, CAS, and usage settlement."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import RuntimeConfig
from app.core.errors import AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.domain.v1enh.service import V1EnhService
from app.domain.v1enh.summary import (
    DEFAULT_SUMMARY_TEMPLATE_ID,
    SUMMARY_TEMPLATES,
    VALID_SUMMARY_TEMPLATE_IDS,
    SummaryUsageTracker,
    _validate_summary_sections,
    generate_meeting_summary,
    get_summary_template,
)
from app.main import create_app
from app.providers.registry import ProviderRegistry
from app.storage.database import Database
from app.storage.explain_repo import ExplainRepository
from app.storage.kb_repo import KBRepository
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository
from app.storage.v1enh_repo import V1EnhRepository

TOKEN = "tok_wave22_summary_secret_1234567890"
HEADERS = {"X-MC-Token": TOKEN}


class _DuckLLM:
    """Duck-typed LLM stub (intentionally does NOT subclass LLMProvider directly)."""

    def __init__(self, handler: Any, *, provider: str = "dashscope", model: str = "qwen-plus", is_mock: bool = False) -> None:
        self._handler = handler
        self._provider = provider
        self._model = model
        self._is_mock = is_mock
        self.calls: list[list[dict[str, str]]] = []

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_mock(self) -> bool:
        return self._is_mock

    async def stream_chat(
        self, messages: list[dict[str, str]], *, timeout_ms: int = 15000, temperature: float = 0.2
    ) -> AsyncIterator[str]:
        _ = (timeout_ms, temperature)
        self.calls.append(messages)
        text = await self._handler(len(self.calls), messages)
        if text:
            yield text


class _StubRegistry(ProviderRegistry):
    def __init__(self, llm: Any) -> None:
        super().__init__(allow_mock=True)
        self._llm = llm

    def resolve_llm(self, _settings: Any, _secrets: Any, profile_id: str | None = None) -> Any:
        _ = profile_id
        return self._llm


def _build_md_for_template(template_id: str, marker: str = "内容") -> str:
    spec = SUMMARY_TEMPLATES[template_id]
    parts = [f"# 会议纪要：{template_id}", ""]
    for sec in spec.sections:
        parts.append(sec.canonical_heading)
        parts.append(f"- {marker}（{sec.title}）")
        parts.append("")
    return "\n".join(parts).strip() + "\n"


def _make_service(tmp_path: Path, llm: Any) -> tuple[Database, MeetingRepository, V1EnhRepository, V1EnhService]:
    db = Database(tmp_path / "summary_w22.db")
    db.initialize()
    mrepo = MeetingRepository(db)
    vrepo = V1EnhRepository(db)
    service = V1EnhService(
        v1enh_repo=vrepo,
        meeting_repo=mrepo,
        explain_repo=ExplainRepository(db),
        kb_repo=KBRepository(db),
        settings_repo=SettingsRepository(db),
        secret_store=InMemorySecretStore(),
        provider_registry=_StubRegistry(llm),
    )
    mrepo.create_meeting(meeting_id="mtg_s", title="模板测试会", source_mode="live", status="ended")
    mrepo.create_utterance(
        utterance_id="u1",
        meeting_id="mtg_s",
        speaker_id="spk_other",
        channel="loopback",
        text="我们确认下周上线，张三负责压测报告",
        start_ms=0,
        end_ms=2000,
    )
    return db, mrepo, vrepo, service


def _make_client(tmp_path: Path) -> tuple[TestClient, object]:
    cfg = RuntimeConfig(
        host="127.0.0.1",
        port=0,
        data_dir=tmp_path,
        auth_token=TOKEN,
        log_file_enabled=False,
    )
    app = create_app(cfg)
    return TestClient(app), app


def test_template_registry_counts_positions_and_no_default_fallback() -> None:
    expected = {
        "prd_review": (7, 6),
        "weekly_sync": (5, 5),
        "tech_design": (6, 6),
        "brief_followup": (4, 3),
    }
    assert set(VALID_SUMMARY_TEMPLATE_IDS) == set(expected)
    assert DEFAULT_SUMMARY_TEMPLATE_ID == "prd_review"
    for tid, (count, ai_pos) in expected.items():
        spec = get_summary_template(tid)
        assert len(spec.sections) == count
        assert spec.action_items_index == ai_pos
        assert spec.sections[ai_pos - 1].role == "action_items"

    poison = "EVIL_TEMPLATE_999"
    with pytest.raises(AppError) as exc:
        get_summary_template(poison)
    assert exc.value.status_code == 422
    assert poison not in exc.value.message
    assert poison not in str(exc.value.details)


@pytest.mark.parametrize("template_id", VALID_SUMMARY_TEMPLATE_IDS)
def test_all_four_templates_work_across_mock_short_and_map_reduce(tmp_path: Path, template_id: str) -> None:
    spec = SUMMARY_TEMPLATES[template_id]

    async def _run() -> None:
        # 1. Mock path
        mock_llm = _DuckLLM(None, provider="mock", model="mock-gpt", is_mock=True)
        db, mrepo, _vrepo, _svc = _make_service(tmp_path / f"mock_{template_id}", mock_llm)
        mtg = mrepo.get_meeting("mtg_s")
        assert mtg is not None
        utts = mrepo.list_utterances("mtg_s")
        res_mock = await generate_meeting_summary(
            meeting=mtg, utterances=utts, segments=[], qas=[], llm_provider=mock_llm, template_id=template_id
        )
        assert res_mock.is_mock is True
        assert res_mock.template_id == template_id
        _validate_summary_sections(res_mock.content_md, stage="mock", template_id=template_id)

        # 2. Short real-LLM path
        async def _short_handler(_call: int, _msgs: list[dict[str, str]]) -> str:
            return _build_md_for_template(template_id, "短会正文")

        short_llm = _DuckLLM(_short_handler)
        res_short = await generate_meeting_summary(
            meeting=mtg, utterances=utts, segments=[], qas=[], llm_provider=short_llm, template_id=template_id
        )
        assert res_short.used_map_reduce is False
        assert res_short.template_id == template_id
        for h in spec.headings:
            assert h in res_short.content_md

        # 3. Map-Reduce real-LLM path
        mrepo.create_utterance(
            utterance_id="u2",
            meeting_id="mtg_s",
            speaker_id="spk_other",
            channel="loopback",
            text="第二段详细讨论接口边界与监控指标 " * 12,
            start_ms=3000,
            end_ms=6000,
        )
        utts_long = mrepo.list_utterances("mtg_s")

        async def _mr_handler(call: int, msgs: list[dict[str, str]]) -> str:
            if "阶段" in msgs[1]["content"] and "发言记录" in msgs[1]["content"]:
                return f"阶段 {call} 摘要：讨论了关键接口与风险。"
            return _build_md_for_template(template_id, "长会归并正文")

        mr_llm = _DuckLLM(_mr_handler)
        tracker = SummaryUsageTracker()
        res_mr = await generate_meeting_summary(
            meeting=mtg,
            utterances=utts_long,
            segments=[],
            qas=[],
            llm_provider=mr_llm,
            template_id=template_id,
            map_reduce_threshold=100,
            usage_tracker=tracker,
        )
        assert res_mr.used_map_reduce is True
        assert tracker.consumed_any is True
        assert tracker.input_tokens == res_mr.input_tokens
        assert tracker.output_tokens == res_mr.output_tokens
        assert len(mr_llm.calls) >= 3  # >=2 map + 1 reduce
        _ = db

    asyncio.run(_run())


def test_semantic_heading_variants_and_strict_rejections() -> None:
    # Action Items variants work in EVERY template's position (no num == "6" hardcode!).
    brief_variant = "\n\n".join(
        [
            "## 1. 一句话结论：\n- 维持当前方案",
            "## **2、关键决定**\n- 本周冻结接口",
            "## 3. action items（责任人与排期）\n- [ ] @张三 跟进压测",
            "## 4. 待确认问题\n- 暂无",
        ]
    )
    out = _validate_summary_sections(brief_variant, stage="reduce", template_id="brief_followup")
    assert "## 3. Action Items" in out
    assert "## 1. 一句话结论" in out
    assert "## 2. 关键决定" in out

    # Rejections: 4-space indented, tab indented, extra H2, out-of-order H2, fenced, HTML comment, empty.
    bad_cases: list[tuple[str, str, str]] = [
        (
            "four_space_indented_h2",
            "weekly_sync",
            "\n\n".join(
                f"    {h}\n- 缩进假标题" if i == 2 else f"{h}\n- 正常内容"
                for i, h in enumerate(SUMMARY_TEMPLATES["weekly_sync"].headings)
            ),
        ),
        (
            "tab_indented_h2",
            "brief_followup",
            "\n\n".join(
                f"\t{h}\n- 制表符假标题" if i == 1 else f"{h}\n- 正常内容"
                for i, h in enumerate(SUMMARY_TEMPLATES["brief_followup"].headings)
            ),
        ),
        (
            "extra_h2",
            "brief_followup",
            _build_md_for_template("brief_followup") + "\n## 5. 多余章节\n- 不应出现\n",
        ),
        (
            "out_of_order_h2",
            "brief_followup",
            "\n\n".join(
                [
                    "## 2. 关键决定\n- 先写决定",
                    "## 1. 一句话结论\n- 后写结论",
                    "## 3. Action Items\n- 暂无",
                    "## 4. 待确认问题\n- 暂无",
                ]
            ),
        ),
        (
            "wrong_number_for_role",
            "brief_followup",
            "\n\n".join(
                [
                    "## 1. 一句话结论\n- 内容",
                    "## 2. 关键决定\n- 内容",
                    "## 6. Action Items\n- 旧硬编码编号不应命中",
                    "## 4. 待确认问题\n- 暂无",
                ]
            ),
        ),
        (
            "fenced_pseudo_h2",
            "tech_design",
            "\n\n".join(
                f"```\n{h}\n- 假内容\n```" if i == 3 else f"{h}\n- 内容"
                for i, h in enumerate(SUMMARY_TEMPLATES["tech_design"].headings)
            ),
        ),
        (
            "html_comment_pseudo_h2",
            "tech_design",
            "\n\n".join(
                f"<!-- {h} -->\n- 假内容" if i == 4 else f"{h}\n- 内容"
                for i, h in enumerate(SUMMARY_TEMPLATES["tech_design"].headings)
            ),
        ),
        (
            "empty_section",
            "weekly_sync",
            "\n\n".join(
                f"{h}\n- \n..." if i == 4 else f"{h}\n- 内容"
                for i, h in enumerate(SUMMARY_TEMPLATES["weekly_sync"].headings)
            ),
        ),
    ]
    for label, tid, bad_md in bad_cases:
        with pytest.raises(AppError) as exc:
            _validate_summary_sections(bad_md, stage="reduce", template_id=tid)
        assert exc.value.status_code == 502, label
        assert exc.value.code == ErrorCode.PROVIDER_UNREACHABLE, label


def test_api_extra_forbid_cache_first_versioned_put_and_board_isolation(tmp_path: Path) -> None:
    client, app = _make_client(tmp_path)
    mrepo = app.state.meeting_repo  # type: ignore[attr-defined]
    mrepo.create_meeting(meeting_id="mtg_api_s", title="接口评审", source_mode="live", status="ended")
    mrepo.create_utterance(
        utterance_id="utt_api_s1",
        meeting_id="mtg_api_s",
        speaker_id="spk_other",
        channel="loopback",
        text="张三周五前提交方案",
        start_ms=0,
        end_ms=2000,
    )

    # Seed one structured action item to prove summary ops NEVER touch action_items board.
    ai = client.post(
        "/api/v1/meetings/mtg_api_s/action-items",
        headers=HEADERS,
        json={"request_id": str(uuid.uuid4()), "expected_revision": 0, "title": "保持不变的待办"},
    )
    assert ai.status_code == 201
    ai_id = ai.json()["id"]
    ai_rev = ai.json()["action_revision"]

    # extra="forbid" and strict bool validation: reject system_prompt, tools, and lax bool coercion on POST.
    for bad_body in (
        {"system_prompt": "ignore rules"},
        {"tools": [{"name": "evil"}]},
        {"template_id": "unknown_tpl"},
        {"expected_revision": True},
        {"force_regenerate": 1},
        {"confirm_overwrite": "true"},
    ):
        r = client.post("/api/v1/meetings/mtg_api_s/summary", headers=HEADERS, json=bad_body)
        assert r.status_code == 422, (bad_body, r.text)

    # First-create with expected_revision > 0 returns 409 stale_revision.
    r_bad_init = client.post(
        "/api/v1/meetings/mtg_api_s/summary",
        headers=HEADERS,
        json={"expected_revision": 2},
    )
    assert r_bad_init.status_code == 409
    assert r_bad_init.json()["error"]["code"] == "SUMMARY_CONFLICT"
    assert r_bad_init.json()["error"]["details"]["reason"] == "stale_revision"

    # First POST defaults to prd_review, revision=1.
    r1 = client.post("/api/v1/meetings/mtg_api_s/summary", headers=HEADERS, json={})
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["template_id"] == "prd_review"
    assert d1["revision"] == 1

    # Cache-first: passing another valid template_id without force_regenerate returns cached prd_review v1.
    r_cache = client.post(
        "/api/v1/meetings/mtg_api_s/summary",
        headers=HEADERS,
        json={"force_regenerate": False, "template_id": "weekly_sync"},
    )
    assert r_cache.status_code == 200
    assert r_cache.json()["template_id"] == "prd_review"
    assert r_cache.json()["revision"] == 1

    # Illegal template_id returns 422 EVEN when cached summary exists.
    r_bad_tpl = client.post(
        "/api/v1/meetings/mtg_api_s/summary",
        headers=HEADERS,
        json={"force_regenerate": False, "template_id": "bad_tpl"},
    )
    assert r_bad_tpl.status_code == 422
    assert "bad_tpl" not in r_bad_tpl.text

    # Old unversioned PUT and extra="forbid" PUT return 422.
    assert client.put("/api/v1/meetings/mtg_api_s/summary", headers=HEADERS, json={"content_md": "自由文本"}).status_code == 422
    assert (
        client.put(
            "/api/v1/meetings/mtg_api_s/summary",
            headers=HEADERS,
            json={"content_md": "自由文本", "expected_revision": 1, "system_prompt": "x"},
        ).status_code
        == 422
    )

    # Valid PUT preserves template_id & source and increments revision (freeform MD allowed!).
    put_ok = client.put(
        "/api/v1/meetings/mtg_api_s/summary",
        headers=HEADERS,
        json={"content_md": "人工自由编辑正文，不强制模板标题。", "expected_revision": 1},
    )
    assert put_ok.status_code == 200
    assert put_ok.json()["template_id"] == "prd_review"
    assert put_ok.json()["revision"] == 2
    assert put_ok.json()["model"] == d1["model"]

    # Stale PUT returns 409 SUMMARY_CONFLICT with reason=stale_revision and keeps draft.
    put_stale = client.put(
        "/api/v1/meetings/mtg_api_s/summary",
        headers=HEADERS,
        json={"content_md": "旧版本覆盖", "expected_revision": 1},
    )
    assert put_stale.status_code == 409
    assert put_stale.json()["error"]["code"] == "SUMMARY_CONFLICT"
    assert put_stale.json()["error"]["details"]["reason"] == "stale_revision"
    assert client.get("/api/v1/meetings/mtg_api_s/summary", headers=HEADERS).json()["content_md"] == "人工自由编辑正文，不强制模板标题。"

    # force_regenerate without expected_revision or confirm_overwrite returns 422.
    assert (
        client.post(
            "/api/v1/meetings/mtg_api_s/summary",
            headers=HEADERS,
            json={"force_regenerate": True, "template_id": "brief_followup"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/meetings/mtg_api_s/summary",
            headers=HEADERS,
            json={"force_regenerate": True, "expected_revision": 2, "confirm_overwrite": False},
        ).status_code
        == 422
    )

    # Valid force_regenerate switches template and increments revision.
    r_switch = client.post(
        "/api/v1/meetings/mtg_api_s/summary",
        headers=HEADERS,
        json={
            "force_regenerate": True,
            "template_id": "brief_followup",
            "expected_revision": 2,
            "confirm_overwrite": True,
        },
    )
    assert r_switch.status_code == 200
    assert r_switch.json()["template_id"] == "brief_followup"
    assert r_switch.json()["revision"] == 3
    for h in SUMMARY_TEMPLATES["brief_followup"].headings:
        assert h in r_switch.json()["content_md"]

    # Force regenerate without template_id keeps current template (brief_followup).
    r_keep = client.post(
        "/api/v1/meetings/mtg_api_s/summary",
        headers=HEADERS,
        json={"force_regenerate": True, "expected_revision": 3, "confirm_overwrite": True},
    )
    assert r_keep.status_code == 200
    assert r_keep.json()["template_id"] == "brief_followup"
    assert r_keep.json()["revision"] == 4

    # Action items board is completely untouched.
    board = client.get("/api/v1/meetings/mtg_api_s/action-items", headers=HEADERS).json()
    assert board["action_revision"] == ai_rev
    assert len(board["items"]) == 1 and board["items"][0]["id"] == ai_id


def test_inflight_intent_conflict_partial_map_reduce_usage_and_delete_zero_usage(tmp_path: Path) -> None:
    gate = asyncio.Event()
    entered = asyncio.Event()

    async def _handler(call: int, msgs: list[dict[str, str]]) -> str:
        entered.set()
        await gate.wait()
        tid = "brief_followup" if "短报跟进" in msgs[0]["content"] else "weekly_sync"
        return _build_md_for_template(tid, f"v{call}")

    llm = _DuckLLM(_handler)
    db, mrepo, _vrepo, service = _make_service(tmp_path, llm)

    async def _run() -> None:
        # 1. Different-intent concurrent generation raises 409 inflight_conflict; same-intent coalesces.
        t1 = asyncio.create_task(service.generate_summary("mtg_s", template_id="weekly_sync"))
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        with pytest.raises(AppError) as ei_diff:
            await service.generate_summary("mtg_s", template_id="tech_design")
        assert ei_diff.value.code == ErrorCode.SUMMARY_CONFLICT
        assert ei_diff.value.status_code == 409
        assert ei_diff.value.details["reason"] == "inflight_conflict"

        t_same = asyncio.create_task(service.generate_summary("mtg_s", template_id="weekly_sync"))
        gate.set()
        r1, r_same = await asyncio.gather(t1, t_same)
        assert r1.revision == r_same.revision == 1
        assert len(llm.calls) == 1

        # 2. Mid-flight PUT wins; regenerate gets 409 SUMMARY_CONFLICT, keeps manual edit, AND settles usage.
        entered.clear()
        gate.clear()
        t_regen = asyncio.create_task(
            service.generate_summary(
                "mtg_s",
                force_regenerate=True,
                template_id="brief_followup",
                expected_revision=1,
                confirm_overwrite=True,
            )
        )
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        service.update_summary("mtg_s", content_md="人工抢先保存稿", expected_revision=1)
        gate.set()
        with pytest.raises(AppError) as ei_cas:
            await t_regen
        assert ei_cas.value.code == ErrorCode.SUMMARY_CONFLICT
        assert ei_cas.value.details["reason"] == "stale_revision"
        assert service.get_summary("mtg_s").content_md == "人工抢先保存稿"
        with db.connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM usage_records WHERE meeting_id = 'mtg_s'").fetchone()[0] == 2

        # 3. Map-Reduce stage 2 failure settles stage 1 known usage & keeps old summary.
        service.set_map_reduce_threshold(100)
        mrepo.create_utterance(
            utterance_id="u_long",
            meeting_id="mtg_s",
            speaker_id="spk_other",
            channel="loopback",
            text="很长一段讨论内容用于触发多批阶段摘要 " * 15,
            start_ms=5000,
            end_ms=9000,
        )
        stage_calls = 0

        async def _fail_stage2(_call: int, _msgs: list[dict[str, str]]) -> str:
            nonlocal stage_calls
            stage_calls += 1
            if stage_calls == 1:
                return "第一阶段正常摘要输出。"
            return ""  # empty stage 2 triggers 502

        llm._handler = _fail_stage2
        with pytest.raises(AppError) as ei_mr:
            await service.generate_summary(
                "mtg_s",
                force_regenerate=True,
                expected_revision=2,
                confirm_overwrite=True,
            )
        assert ei_mr.value.status_code == 502
        assert service.get_summary("mtg_s").content_md == "人工抢先保存稿"
        with db.connection() as conn:
            rows = conn.execute(
                "SELECT input_tokens, output_tokens FROM usage_records WHERE meeting_id = 'mtg_s' ORDER BY rowid ASC"
            ).fetchall()
            assert len(rows) == 3
            assert int(rows[2]["input_tokens"]) > 0 and int(rows[2]["output_tokens"]) > 0

        # 4. Mid-flight delete_meeting cancels generation, returns 404 MEETING_NOT_FOUND, and writes ZERO usage.
        mrepo.create_meeting(meeting_id="mtg_del", title="待删会", source_mode="live", status="ended")
        mrepo.create_utterance(
            utterance_id="ud1", meeting_id="mtg_del", speaker_id="spk_other",
            channel="loopback", text="删会测试", start_ms=0, end_ms=1000,
        )
        del_started = asyncio.Event()
        del_never = asyncio.Event()

        async def _hang(_call: int, _msgs: list[dict[str, str]]) -> str:
            del_started.set()
            await del_never.wait()
            return ""

        llm._handler = _hang
        t_del = asyncio.create_task(service.generate_summary("mtg_del", template_id="brief_followup"))
        await asyncio.wait_for(del_started.wait(), timeout=2.0)
        service.delete_meeting("mtg_del")
        with pytest.raises(AppError) as ei_del:
            await t_del
        assert ei_del.value.status_code == 404
        assert ei_del.value.code == ErrorCode.MEETING_NOT_FOUND
        with db.connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM usage_records WHERE meeting_id = 'mtg_del'").fetchone()[0] == 0

    asyncio.run(_run())
