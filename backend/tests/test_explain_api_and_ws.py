"""M4 integration tests: SQLite v3->v4 migration, Contract 04 REST endpoints, and WS streaming events."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.errors import AppError, ErrorCode
from app.domain.explain.explainer import NO_KB_CONTENT_EMPTY_MSG
from app.providers.base import ConnectivityResult, LLMProvider
from app.storage.database import SCHEMA_VERSION, Database


def _collect_ws_until_idle(ws: Any, *, max_events: int = 100) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    saw_listening = False
    for _ in range(max_events):
        msg = ws.receive_json()
        events.append(msg)
        if msg["type"] == "status":
            state = msg["payload"]["state"]
            if state == "listening":
                saw_listening = True
            elif state == "idle" and saw_listening:
                break
    return events


def _collect_ws_until_type(
    ws: Any,
    expected_type: str,
    *,
    predicate: Any = None,
    max_events: int = 60,
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for _ in range(max_events):
        msg = ws.receive_json()
        events.append(msg)
        if (expected_type == "explain.done" and msg["type"] == "error"
                and msg["payload"].get("segment_id") and (predicate is None or predicate(msg))):
            raise AssertionError(f"Received terminal explain error: {msg['payload'].get('code')}")
        if msg["type"] == expected_type and (predicate is None or predicate(msg)):
            return events
    raise AssertionError(
        f"Did not receive WS event type={expected_type!r} within {max_events} frames; seen={events}"
    )


# ---------------------------------------------------------------------------
# AC-1: SQLite Smooth Migration v3 -> v4
# ---------------------------------------------------------------------------


def test_sqlite_smooth_migration_from_v3_to_v4(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v3.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at_ms INTEGER NOT NULL)")
    conn.execute("CREATE TABLE app_settings (key TEXT PRIMARY KEY, value_json TEXT NOT NULL, updated_at_ms INTEGER NOT NULL)")
    conn.execute("INSERT INTO schema_migrations VALUES (1, 1000), (2, 2000), (3, 3000)")
    conn.execute("INSERT INTO app_settings VALUES ('app_settings_v1', '{\"explain\":{\"verbosity\":\"standard\"}}', 3000)")
    conn.commit()
    conn.close()

    db = Database(db_path)
    db.initialize()

    with db.connection() as conn:
        assert SCHEMA_VERSION >= 4
        versions = {
            int(row["version"])
            for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        assert {1, 2, 3, 4}.issubset(versions)

        tables = {
            str(row["name"])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {"segments", "explanations", "meeting_qas"}.issubset(tables)

        row = conn.execute(
            "SELECT value_json FROM app_settings WHERE key = 'app_settings_v1'"
        ).fetchone()
        assert row is not None and "standard" in str(row["value_json"])


# ---------------------------------------------------------------------------
# AC-6: All M4 Contract 04 REST Endpoints Require X-MC-Token Auth
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "json_body"),
    [
        ("GET", "/api/v1/meetings/mtg_123/segments", None),
        ("POST", "/api/v1/meetings/mtg_123/explain-now", {}),
        ("POST", "/api/v1/segments/seg_123/regenerate", {}),
        ("PATCH", "/api/v1/segments/seg_123/feedback", {"feedback": 1}),
        ("POST", "/api/v1/meetings/mtg_123/ask", {"question": "老逻辑是什么？"}),
        ("GET", "/api/v1/meetings/mtg_123/qas", None),
    ],
)
def test_m4_rest_endpoints_require_auth_token(
    client: TestClient,
    method: str,
    path: str,
    json_body: dict[str, Any] | None,
) -> None:
    for headers in ({}, {"X-MC-Token": "wrong-token"}):
        resp = client.request(method, path, headers=headers, json=json_body)
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "UNAUTHORIZED"


def test_m4_rest_404_error_codes(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    r_seg_list = client.get("/api/v1/meetings/mtg_missing/segments", headers=auth_headers)
    assert r_seg_list.status_code == 404
    assert r_seg_list.json()["error"]["code"] == "MEETING_NOT_FOUND"

    r_exp_now = client.post("/api/v1/meetings/mtg_missing/explain-now", headers=auth_headers, json={})
    assert r_exp_now.status_code == 404
    assert r_exp_now.json()["error"]["code"] == "MEETING_NOT_FOUND"

    r_regen = client.post("/api/v1/segments/seg_missing/regenerate", headers=auth_headers, json={})
    assert r_regen.status_code == 404
    assert r_regen.json()["error"]["code"] == "SEGMENT_NOT_FOUND"

    r_fb = client.patch(
        "/api/v1/segments/seg_missing/feedback",
        headers=auth_headers,
        json={"feedback": 1},
    )
    assert r_fb.status_code == 404
    assert r_fb.json()["error"]["code"] == "SEGMENT_NOT_FOUND"

    r_ask = client.post(
        "/api/v1/meetings/mtg_missing/ask",
        headers=auth_headers,
        json={"question": "测试问题"},
    )
    assert r_ask.status_code == 404
    assert r_ask.json()["error"]["code"] == "MEETING_NOT_FOUND"

    r_qas = client.get("/api/v1/meetings/mtg_missing/qas", headers=auth_headers)
    assert r_qas.status_code == 404
    assert r_qas.json()["error"]["code"] == "MEETING_NOT_FOUND"


# ---------------------------------------------------------------------------
# AC-2, AC-3, AC-4, AC-6: Replay -> Auto Segment -> RAG Explain WS Stream & Citations
# ---------------------------------------------------------------------------


def test_replay_auto_flush_rag_explain_with_kb_citations_and_empty_kb(
    client: TestClient,
    auth_token: str,
    auth_headers: dict[str, str],
) -> None:
    # Opt in to auto_explain for this legacy auto-segmentation test
    cur_settings = client.get("/api/v1/settings", headers=auth_headers).json()
    cur_settings.setdefault("explain", {})["auto_explain"] = True
    assert client.put("/api/v1/settings", headers=auth_headers, json=cur_settings).status_code == 200

    # 1. Replay with empty KB first -> verify anti-hallucination empty KB message & citations=[]
    script_empty_kb = {
        "title": "空知识库评审测试",
        "utterances": [
            {
                "channel": "loopback",
                "text": "这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
                "start_ms": 0,
                "end_ms": 1500,
            },
            {
                # Greeting (< 15 chars) -> must be filtered from auto-segmentation
                "channel": "loopback",
                "text": "好的，收到！",
                "start_ms": 1600,
                "end_ms": 2000,
            },
            {
                # Mic channel -> must be excluded from auto-segmentation by default (explain_self=False)
                "channel": "mic",
                "text": "我是开发，我这边已经把数据库迁移脚本准备好了。",
                "start_ms": 2100,
                "end_ms": 3200,
            },
        ],
    }

    with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
        assert ws.receive_json()["type"] == "status"
        resp1 = client.post(
            "/api/v1/meetings/replay",
            headers=auth_headers,
            files={
                "file": (
                    "empty_kb_replay.json",
                    json.dumps(script_empty_kb, ensure_ascii=False).encode("utf-8"),
                    "application/json",
                )
            },
            data={"speed": "20.0"},
        )
        assert resp1.status_code == 202
        mtg_empty_id = resp1.json()["meeting_id"]
        events_empty = _collect_ws_until_idle(ws)

    seg_created_1 = [e for e in events_empty if e["type"] == "segment.created"]
    exp_deltas_1 = [e for e in events_empty if e["type"] == "explain.delta"]
    exp_done_1 = [e for e in events_empty if e["type"] == "explain.done"]

    # Only the 1 valid loopback utterance (>= 15 chars, non-greeting, non-mic) auto-segments
    assert len(seg_created_1) == 1
    assert len(exp_done_1) == 1
    done_payload_1 = exp_done_1[0]["payload"]
    assert done_payload_1["is_mock"] is True
    assert done_payload_1["citations"] == []
    assert NO_KB_CONTENT_EMPTY_MSG in done_payload_1["sections"]["relation"]

    # Verify delta concatenation matches done sections for all 4 sections
    for sec_key in ("talk", "logic", "relation", "questions"):
        joined = "".join(
            e["payload"]["delta"]
            for e in exp_deltas_1
            if e["payload"]["section"] == sec_key
        )
        assert joined == done_payload_1["sections"][sec_key]

    # 2. Upload historical PRD into default KB and replay again -> verify citations & [#1]
    prd_md = (
        "# 积分体系 V2.0\n\n"
        "## 3. 核心规则\n\n"
        "### 3.2 过期策略\n\n"
        "V2 规定所有会员积分按自然年每年底（12月31日24:00）统一清零，不支持跨年滚动延期。\n"
    )
    up_resp = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={"file": ("01-PRD-积分体系-V2.0.md", prd_md.encode("utf-8"), "text/markdown")},
        data={"conflict_policy": "overwrite"},
    )
    assert up_resp.status_code == 201
    uploaded_doc_id = up_resp.json()["id"]

    script_with_kb = {
        "title": "会员积分 V3 需求评审",
        "utterances": [
            {
                "channel": "loopback",
                "text": "这次会员积分过期策略改成滚动12个月，和V2的自然年统一清零不一样。",
                "start_ms": 0,
                "end_ms": 1800,
            }
        ],
    }

    with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
        assert ws.receive_json()["type"] == "status"
        resp2 = client.post(
            "/api/v1/meetings/replay",
            headers=auth_headers,
            files={
                "file": (
                    "with_kb_replay.json",
                    json.dumps(script_with_kb, ensure_ascii=False).encode("utf-8"),
                    "application/json",
                )
            },
            data={"speed": "20.0"},
        )
        assert resp2.status_code == 202
        mtg_kb_id = resp2.json()["meeting_id"]
        events_kb = _collect_ws_until_idle(ws)

    exp_done_2 = [e for e in events_kb if e["type"] == "explain.done"]
    assert len(exp_done_2) == 1
    done_payload_2 = exp_done_2[0]["payload"]
    assert done_payload_2["is_mock"] is True
    assert len(done_payload_2["citations"]) >= 1
    first_cite = done_payload_2["citations"][0]
    assert first_cite["citation_index"] == 1
    assert first_cite["doc_id"] == uploaded_doc_id
    assert first_cite["kb_id"] == "default"
    assert first_cite["doc_name"] == "01-PRD-积分体系-V2.0.md"
    assert "过期策略" in first_cite["heading_path"]
    assert "自然年" in first_cite["snippet"]
    assert "[#1]" in done_payload_2["sections"]["relation"]

    # Verify GET /api/v1/meetings/{meeting_id}/segments matches WS payload
    segs_resp = client.get(f"/api/v1/meetings/{mtg_kb_id}/segments", headers=auth_headers)
    assert segs_resp.status_code == 200
    segs_data = segs_resp.json()
    assert segs_data["meeting_id"] == mtg_kb_id
    assert len(segs_data["items"]) == 1
    seg_item = segs_data["items"][0]
    assert seg_item["status"] == "done"
    assert seg_item["is_merged"] is False
    assert seg_item["explanation"]["is_mock"] is True
    assert seg_item["explanation"]["citations"][0]["chunk_id"] == first_cite["chunk_id"]


# ---------------------------------------------------------------------------
# AC-6: explain-now (REST & WS), regenerate, feedback, ask & qas
# ---------------------------------------------------------------------------


def test_explain_now_regenerate_feedback_and_followup_ask_lifecycle(
    client: TestClient,
    auth_token: str,
    auth_headers: dict[str, str],
) -> None:
    with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
        assert ws.receive_json()["type"] == "status"

        # 1. Start a live/mock listening session via WS control
        ws.send_json(
            {
                "type": "control",
                "payload": {"action": "start", "meeting_title": "M4 交互闭环评审"},
            }
        )
        started = ws.receive_json()
        assert started["type"] == "status"
        assert started["payload"]["state"] == "listening"
        meeting_id = started["payload"]["meeting_id"]
        assert meeting_id is not None

        # 2. Calling REST explain-now when meeting has 0 utterances -> 400 NO_UTTERANCE_TO_EXPLAIN
        empty_exp = client.post(
            f"/api/v1/meetings/{meeting_id}/explain-now",
            headers=auth_headers,
            json={},
        )
        assert empty_exp.status_code == 400
        assert empty_exp.json()["error"]["code"] == "NO_UTTERANCE_TO_EXPLAIN"

        # 3. Seed a short utterance (< 15 chars, so it does NOT auto-trigger) via meeting_repo
        meeting_repo = client.app.state.meeting_repo  # type: ignore[union-attr]
        saved_utt = meeting_repo.create_utterance(
            utterance_id="utt_short_manual",
            meeting_id=meeting_id,
            speaker_id="spk_other",
            channel="loopback",
            text="积分清零改滚动制",
            start_ms=100,
            end_ms=900,
        )
        assert saved_utt.utterance_id == "utt_short_manual"

        # 4. Trigger REST POST /api/v1/meetings/{meeting_id}/explain-now -> 202 Accepted
        exp_now_resp = client.post(
            f"/api/v1/meetings/{meeting_id}/explain-now",
            headers=auth_headers,
            json={},
        )
        assert exp_now_resp.status_code == 202
        exp_now_body = exp_now_resp.json()
        seg_id = exp_now_body["segment_id"]
        assert exp_now_body["meeting_id"] == meeting_id
        assert exp_now_body["is_merged"] is False

        # Collect WS events until explain.done for seg_id
        ws_events_1 = _collect_ws_until_type(
            ws,
            "explain.done",
            predicate=lambda m: m["payload"].get("segment_id") == seg_id,
        )
        assert any(
            e["type"] == "segment.created" and e["payload"]["segment_id"] == seg_id
            for e in ws_events_1
        )
        assert any(
            e["type"] == "explain.delta" and e["payload"]["segment_id"] == seg_id
            for e in ws_events_1
        )

        # M17-BE-001 (CCR-015): every explain.delta / explain.done carries `attempt` (primary = 1).
        assert all(
            e["payload"].get("attempt") == 1
            for e in ws_events_1
            if e["type"] == "explain.delta" and e["payload"].get("segment_id") == seg_id
        )
        assert ws_events_1[-1]["payload"].get("attempt") == 1

        # 5. PATCH /api/v1/segments/{segment_id}/feedback -> 200
        fb_resp = client.patch(
            f"/api/v1/segments/{seg_id}/feedback",
            headers=auth_headers,
            json={"feedback": 1},
        )
        assert fb_resp.status_code == 200
        assert fb_resp.json() == {"segment_id": seg_id, "feedback": 1}

        # 6. POST /api/v1/segments/{segment_id}/regenerate with verbosity="concise" -> 202
        regen_resp = client.post(
            f"/api/v1/segments/{seg_id}/regenerate",
            headers=auth_headers,
            json={"verbosity": "concise"},
        )
        assert regen_resp.status_code == 202
        assert regen_resp.json() == {"segment_id": seg_id, "status": "streaming"}

        ws_events_regen = _collect_ws_until_type(
            ws,
            "explain.done",
            predicate=lambda m: m["payload"].get("segment_id") == seg_id,
        )
        regen_done = ws_events_regen[-1]["payload"]
        # M17-BE-001 (CCR-015): `regenerate` starts a fresh run, so attempt restarts at 1.
        assert regen_done.get("attempt") == 1
        assert regen_done["verbosity"] == "concise"
        assert regen_done["sections"]["logic"] == ""
        assert regen_done["sections"]["relation"] == ""
        assert regen_done["sections"]["talk"] != ""
        assert regen_done["sections"]["questions"] != ""

        # Verify feedback=1 was preserved across regeneration in GET /segments
        segs_after = client.get(
            f"/api/v1/meetings/{meeting_id}/segments",
            headers=auth_headers,
        ).json()["items"]
        assert len(segs_after) == 1
        assert segs_after[0]["explanation"]["verbosity"] == "concise"
        assert segs_after[0]["explanation"]["feedback"] == 1

        # 7. Test WS control(action="explain_now") with a second unsegmented utterance
        meeting_repo.create_utterance(
            utterance_id="utt_ws_manual",
            meeting_id=meeting_id,
            speaker_id="spk_other",
            channel="loopback",
            text="退货时积分怎么退",
            start_ms=1200,
            end_ms=1900,
        )
        ws.send_json({"type": "control", "payload": {"action": "explain_now"}})
        ws_events_ctrl = _collect_ws_until_type(
            ws,
            "explain.done",
            predicate=lambda m: m["payload"].get("segment_id") != seg_id,
        )
        assert ws_events_ctrl[0]["type"] == "status"
        seg2_id = ws_events_ctrl[-1]["payload"]["segment_id"]
        assert seg2_id != seg_id

        # 8. POST /api/v1/meetings/{meeting_id}/ask -> 202 + WS ask.delta -> ask.done + GET /qas
        bad_seg_ask = client.post(
            f"/api/v1/meetings/{meeting_id}/ask",
            headers=auth_headers,
            json={
                "question": "和老逻辑有什么区别？",
                "segment_id": "seg_nonexistent",
            },
        )
        assert bad_seg_ask.status_code == 404
        assert bad_seg_ask.json()["error"]["code"] == "SEGMENT_NOT_FOUND"

        ask_resp = client.post(
            f"/api/v1/meetings/{meeting_id}/ask",
            headers=auth_headers,
            json={
                "question": "和老逻辑有啥区别？对开发意味着什么？",
                "selected_text": "滚动制",
                "segment_id": seg_id,
            },
        )
        assert ask_resp.status_code == 202
        ask_accepted = ask_resp.json()
        ask_id = ask_accepted["ask_id"]
        assert ask_accepted["meeting_id"] == meeting_id
        assert ask_accepted["segment_id"] == seg_id
        assert ask_accepted["selected_text"] == "滚动制"
        assert ask_accepted["is_mock"] is True

        ws_events_ask = _collect_ws_until_type(
            ws,
            "ask.done",
            predicate=lambda m: m["payload"].get("ask_id") == ask_id,
        )
        ask_deltas = [
            e["payload"]
            for e in ws_events_ask
            if e["type"] == "ask.delta" and e["payload"].get("ask_id") == ask_id
        ]
        ask_done = ws_events_ask[-1]["payload"]
        assert len(ask_deltas) >= 1
        assert all(d["is_mock"] is True for d in ask_deltas)
        assert "".join(d["delta"] for d in ask_deltas) == ask_done["answer_md"]
        assert ask_done["is_mock"] is True
        assert ask_done["segment_id"] == seg_id
        assert ask_done["selected_text"] == "滚动制"

        qas_resp = client.get(f"/api/v1/meetings/{meeting_id}/qas", headers=auth_headers)
        assert qas_resp.status_code == 200
        qas_items = qas_resp.json()["items"]
        assert len(qas_items) == 1
        assert qas_items[0]["ask_id"] == ask_id
        assert qas_items[0]["status"] == "done"
        assert qas_items[0]["answer_md"] == ask_done["answer_md"]
        assert qas_items[0]["is_mock"] is True

        # Stop listening session cleanly
        ws.send_json({"type": "control", "payload": {"action": "stop"}})
        _collect_ws_until_type(
            ws,
            "status",
            predicate=lambda m: m["payload"].get("state") == "idle",
        )


def test_default_auto_explain_off_suppresses_auto_cards_and_manual_explain_is_incremental(
    client: TestClient,
    auth_token: str,
    auth_headers: dict[str, str],
) -> None:
    # Default setting must be auto_explain=False
    settings = client.get("/api/v1/settings", headers=auth_headers).json()
    assert settings["explain"]["auto_explain"] is False

    script = {
        "title": "默认暂停自动解释验证",
        "utterances": [
            {
                "channel": "loopback",
                "text": "第一句需求：这次积分过期改成滚动12个月，不再按自然年清零。",
                "start_ms": 0,
                "end_ms": 1500,
            },
            {
                "channel": "loopback",
                "text": "第二句补充：过期前30天通过站内信和短信提前通知用户。",
                "start_ms": 4500,
                "end_ms": 6200,
            },
        ],
    }

    with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
        assert ws.receive_json()["type"] == "status"
        resp = client.post(
            "/api/v1/meetings/replay",
            headers=auth_headers,
            files={
                "file": (
                    "manual_only_replay.json",
                    json.dumps(script, ensure_ascii=False).encode("utf-8"),
                    "application/json",
                )
            },
            data={"speed": "20.0"},
        )
        assert resp.status_code == 202
        meeting_id = resp.json()["meeting_id"]
        events = _collect_ws_until_idle(ws)

        # Zero auto segments, deltas, or done events when auto_explain=False
        assert [e for e in events if e["type"] == "segment.created"] == []
        assert [e for e in events if e["type"] == "explain.delta"] == []
        assert [e for e in events if e["type"] == "explain.done"] == []

        # Zero LLM usage recorded automatically
        usage = client.get("/api/v1/usage/summary", headers=auth_headers).json()
        assert usage["total"]["llm_input_tokens"] == 0
        assert usage["total"]["llm_output_tokens"] == 0

        # Manual REST explain-now covers ALL new utterances since meeting start
        exp_resp = client.post(
            f"/api/v1/meetings/{meeting_id}/explain-now",
            headers=auth_headers,
            json={},
        )
        assert exp_resp.status_code == 202
        seg_id = exp_resp.json()["segment_id"]
        done_events = _collect_ws_until_type(
            ws,
            "explain.done",
            predicate=lambda e: e["payload"].get("segment_id") == seg_id,
        )
        done_payload = done_events[-1]["payload"]
        assert NO_KB_CONTENT_EMPTY_MSG in done_payload["sections"]["relation"]
        assert done_payload["citations"] == []

        # Verify both utterances are included in the single manual segment
        segs = client.get(f"/api/v1/meetings/{meeting_id}/segments", headers=auth_headers).json()["items"]
        assert len(segs) == 1
        assert len(segs[0]["utterance_ids"]) == 2

        # Repeating explain-now with NO new utterances -> 400 NO_UTTERANCE_TO_EXPLAIN ("暂无新内容可解释")
        repeat_resp = client.post(
            f"/api/v1/meetings/{meeting_id}/explain-now",
            headers=auth_headers,
            json={},
        )
        assert repeat_resp.status_code == 400
        err_body = repeat_resp.json()["error"]
        assert err_body["code"] == "NO_UTTERANCE_TO_EXPLAIN"
        assert "暂无新内容" in err_body["message"]


# ---------------------------------------------------------------------------
# M16-BE-001 (CCR-009): True streaming explain over REST + WS — `explain.delta` is
# provisional and precedes `explain.done`; `explain.done.sections` is authoritative.
# ---------------------------------------------------------------------------


class _TokenStreamLLMProvider(LLMProvider):
    """Non-mock LLM double yielding predefined tokens with a fixed inter-token delay."""

    def __init__(self, tokens: Sequence[str], *, interval_s: float = 0.0) -> None:
        self._tokens = list(tokens)
        self._interval_s = interval_s
        self.finished = False

    @property
    def provider_name(self) -> str:
        return "token-stream"

    @property
    def model_name(self) -> str:
        return "token-stream-model"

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
        for token in self._tokens:
            if self._interval_s > 0:
                await asyncio.sleep(self._interval_s)
            yield token
        self.finished = True


def _tokenize(text: str, size: int) -> list[str]:
    return [text[idx : idx + size] for idx in range(0, len(text), size)]


def test_true_streaming_explain_delta_precedes_done_and_done_overrides_delta(
    client: TestClient,
    auth_token: str,
    auth_headers: dict[str, str],
) -> None:
    registry = client.app.state.provider_registry  # type: ignore[union-attr]
    marked = (
        "<<<TALK>>>积分有效期从自然年清零改为滚动十二个月。"
        "<<<LOGIC>>>- 每笔积分单独记录获得时间与过期时间"
        "<<<RELATION>>>V2 PRD §3.2 规定自然年清零 [#1]。"
        "<<<QUESTIONS>>>1. 存量积分如何迁移？"
    )
    provider = _TokenStreamLLMProvider(_tokenize(marked, 5), interval_s=0.02)
    original_resolve = registry.resolve_llm
    registry.resolve_llm = lambda settings, secrets, profile_id=None: provider  # type: ignore[method-assign]

    try:
        with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
            assert ws.receive_json()["type"] == "status"
            ws.send_json(
                {
                    "type": "control",
                    "payload": {"action": "start", "meeting_title": "M16 真流式评审"},
                }
            )
            started = ws.receive_json()
            assert started["type"] == "status"
            assert started["payload"]["state"] == "listening"
            meeting_id = started["payload"]["meeting_id"]
            assert meeting_id is not None

            meeting_repo = client.app.state.meeting_repo  # type: ignore[union-attr]
            meeting_repo.create_utterance(
                utterance_id="utt_stream",
                meeting_id=meeting_id,
                speaker_id="spk_other",
                channel="loopback",
                text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
                start_ms=0,
                end_ms=1500,
            )

            exp_resp = client.post(
                f"/api/v1/meetings/{meeting_id}/explain-now",
                headers=auth_headers,
                json={},
            )
            assert exp_resp.status_code == 202
            seg_id = exp_resp.json()["segment_id"]

            events = _collect_ws_until_type(
                ws,
                "explain.done",
                predicate=lambda m: m["payload"].get("segment_id") == seg_id,
            )
            assert provider.finished is True

            ws.send_json({"type": "control", "payload": {"action": "stop"}})
            _collect_ws_until_type(
                ws,
                "status",
                predicate=lambda m: m["payload"].get("state") == "idle",
            )
    finally:
        registry.resolve_llm = original_resolve

    deltas = [
        e
        for e in events
        if e["type"] == "explain.delta" and e["payload"].get("segment_id") == seg_id
    ]
    dones = [
        e
        for e in events
        if e["type"] == "explain.done" and e["payload"].get("segment_id") == seg_id
    ]
    assert len(dones) == 1
    assert len(deltas) >= 8
    assert deltas[0]["seq"] < dones[0]["seq"]
    assert deltas[0]["ts_ms"] <= dones[0]["ts_ms"]
    assert all(d["payload"]["is_mock"] is False for d in deltas)
    # M17-BE-001 (CCR-015): primary attempt = 1 on every delta.
    assert all(d["payload"]["attempt"] == 1 for d in deltas)

    order: list[str] = []
    for d in deltas:
        section = d["payload"]["section"]
        if section not in order:
            order.append(section)
    assert order == ["talk", "logic", "relation", "questions"]

    # Zero citations: the model's raw (fabricated) relation text is never streamed; the
    # authoritative no-hit message is emitted once, in place (anti-hallucination iron rule).
    streamed_relation = "".join(
        d["payload"]["delta"] for d in deltas if d["payload"]["section"] == "relation"
    )
    assert streamed_relation == NO_KB_CONTENT_EMPTY_MSG
    assert "V2 PRD §3.2" not in "".join(d["payload"]["delta"] for d in deltas)

    # `explain.done` is authoritative (empty KB -> mandatory no-hit message, citations == [])
    done_payload = dones[0]["payload"]
    assert done_payload["is_mock"] is False
    assert done_payload["attempt"] == 1
    assert done_payload["citations"] == []
    assert done_payload["sections"]["relation"] == NO_KB_CONTENT_EMPTY_MSG
    assert "V2 PRD §3.2" not in done_payload["sections"]["relation"]
    assert done_payload["sections"]["talk"] == "积分有效期从自然年清零改为滚动十二个月。"

    # Persisted explanation equals the authoritative `done` sections
    segs = client.get(
        f"/api/v1/meetings/{meeting_id}/segments",
        headers=auth_headers,
    ).json()["items"]
    assert len(segs) == 1
    assert segs[0]["explanation"]["sections"] == done_payload["sections"]


# ---------------------------------------------------------------------------
# M17-BE-001 (CCR-015): explain attempt id — primary = 1, fallback retry = 2,
# `regenerate` restarts at 1, and `error` (with segment_id) carries the last attempt.
# ---------------------------------------------------------------------------


def _incomplete_stream() -> AppError:
    # Wave 23-R1 only permits a classified incomplete generation to
    # trigger attempt 2. An arbitrary internal exception must stop.
    return AppError(code=ErrorCode.PROVIDER_UNREACHABLE, status_code=502,
                    message="simulated truncated stream", details={"reason": "incomplete_stream"})


class _FailOnceTokenStreamLLMProvider(_TokenStreamLLMProvider):
    """Primary double: the first `stream_chat` call yields `fail_tokens` then raises; later
    calls stream the full marked output (primary failure -> fallback -> regenerate success)."""

    def __init__(
        self,
        tokens: Sequence[str],
        *,
        fail_tokens: Sequence[str],
        interval_s: float = 0.0,
    ) -> None:
        super().__init__(tokens, interval_s=interval_s)
        self._fail_tokens = list(fail_tokens)
        self.calls = 0

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        self.calls += 1
        if self.calls == 1:
            for token in self._fail_tokens:
                yield token
            raise _incomplete_stream()
        async for token in super().stream_chat(
            messages, timeout_ms=timeout_ms, temperature=temperature
        ):
            yield token


class _AlwaysFailingTokenStreamLLMProvider(_TokenStreamLLMProvider):
    """LLM double that yields its tokens and then always raises (every attempt fails)."""

    def __init__(self, tokens: Sequence[str], *, interval_s: float = 0.0) -> None:
        super().__init__(tokens, interval_s=interval_s)
        self.calls = 0

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        self.calls += 1
        for token in self._tokens:
            yield token
        raise _incomplete_stream()


class _CountingTokenStreamLLMProvider(_TokenStreamLLMProvider):
    """Token-stream double that counts `stream_chat` invocations."""

    def __init__(self, tokens: Sequence[str], *, interval_s: float = 0.0) -> None:
        super().__init__(tokens, interval_s=interval_s)
        self.calls = 0

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        self.calls += 1
        async for token in super().stream_chat(
            messages, timeout_ms=timeout_ms, temperature=temperature
        ):
            yield token


def _configure_primary_and_fallback_profiles(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    """Persist two LLM profiles (primary + fallback) so `ExplainService` can retry once."""
    current = client.get("/api/v1/settings", headers=auth_headers).json()
    current["llm"] = {
        "primary_profile_id": "p_primary",
        "fallback_profile_id": "p_fallback",
        "profiles": [
            {
                "id": "p_primary",
                "name": "Primary",
                "provider": "openai",
                "base_url": "http://127.0.0.1:1/v1",
                "model": "primary-model",
            },
            {
                "id": "p_fallback",
                "name": "Fallback",
                "provider": "openai",
                "base_url": "http://127.0.0.1:1/v1",
                "model": "fallback-model",
            },
        ],
    }
    resp = client.put("/api/v1/settings", headers=auth_headers, json=current)
    assert resp.status_code == 200, resp.text


def _start_meeting_and_seed_utterance(
    client: TestClient,
    ws: Any,
    *,
    title: str,
    utterance_id: str,
) -> str:
    """Start a listening session over WS and seed one utterance; returns `meeting_id`."""
    ws.send_json({"type": "control", "payload": {"action": "start", "meeting_title": title}})
    started = ws.receive_json()
    assert started["type"] == "status"
    assert started["payload"]["state"] == "listening"
    meeting_id = started["payload"]["meeting_id"]
    assert meeting_id is not None

    meeting_repo = client.app.state.meeting_repo  # type: ignore[union-attr]
    meeting_repo.create_utterance(
        utterance_id=utterance_id,
        meeting_id=meeting_id,
        speaker_id="spk_other",
        channel="loopback",
        text="这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
        start_ms=0,
        end_ms=1500,
    )
    return meeting_id


def _segment_deltas(events: list[dict[str, Any]], segment_id: str) -> list[dict[str, Any]]:
    return [
        e["payload"]
        for e in events
        if e["type"] == "explain.delta" and e["payload"].get("segment_id") == segment_id
    ]


def _segment_dones(events: list[dict[str, Any]], segment_id: str) -> list[dict[str, Any]]:
    return [
        e["payload"]
        for e in events
        if e["type"] == "explain.done" and e["payload"].get("segment_id") == segment_id
    ]


def _is_attempt_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def test_explain_attempt_increments_on_fallback_and_resets_on_regenerate(
    client: TestClient,
    auth_token: str,
    auth_headers: dict[str, str],
) -> None:
    registry = client.app.state.provider_registry  # type: ignore[union-attr]
    marked = (
        "<<<TALK>>>积分有效期从自然年清零改为滚动十二个月。"
        "<<<LOGIC>>>- 每笔积分单独记录获得时间与过期时间"
        "<<<RELATION>>>知识库中未找到相关内容"
        "<<<QUESTIONS>>>1. 存量积分如何迁移？"
    )
    primary = _FailOnceTokenStreamLLMProvider(
        _tokenize(marked, 5),
        fail_tokens=["<<<TALK>>>", "积分有效期从自然年清零"],
    )
    fallback = _CountingTokenStreamLLMProvider(_tokenize(marked, 5))
    original_resolve = registry.resolve_llm

    def _resolve(settings: Any, secrets: Any, profile_id: str | None = None) -> LLMProvider:
        return primary if profile_id == "p_primary" else fallback

    registry.resolve_llm = _resolve  # type: ignore[method-assign]
    try:
        _configure_primary_and_fallback_profiles(client, auth_headers)
        with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
            assert ws.receive_json()["type"] == "status"
            meeting_id = _start_meeting_and_seed_utterance(
                client, ws, title="M17 attempt 递增", utterance_id="utt_attempt"
            )

            exp_resp = client.post(
                f"/api/v1/meetings/{meeting_id}/explain-now",
                headers=auth_headers,
                json={},
            )
            assert exp_resp.status_code == 202
            seg_id = exp_resp.json()["segment_id"]

            events = _collect_ws_until_type(
                ws,
                "explain.done",
                predicate=lambda m: m["payload"].get("segment_id") == seg_id,
            )

            regen_resp = client.post(
                f"/api/v1/segments/{seg_id}/regenerate",
                headers=auth_headers,
                json={},
            )
            assert regen_resp.status_code == 202
            regen_events = _collect_ws_until_type(
                ws,
                "explain.done",
                predicate=lambda m: m["payload"].get("segment_id") == seg_id,
            )

            ws.send_json({"type": "control", "payload": {"action": "stop"}})
            _collect_ws_until_type(
                ws,
                "status",
                predicate=lambda m: m["payload"].get("state") == "idle",
            )
    finally:
        registry.resolve_llm = original_resolve

    assert primary.calls == 2
    assert fallback.calls == 1

    # AC-1: primary fails after emitting -> attempt 1; fallback succeeds -> attempt 2.
    first_deltas = _segment_deltas(events, seg_id)
    first_dones = _segment_dones(events, seg_id)
    assert len(first_dones) == 1
    attempts = [d.get("attempt") for d in first_deltas]
    assert attempts and all(_is_attempt_int(a) for a in attempts), attempts
    assert attempts[0] == 1
    assert attempts[-1] == 2
    assert attempts == sorted(attempts), attempts
    assert first_dones[0].get("attempt") == 2
    assert first_dones[0].get("used_fallback") is True

    # AC-3: `regenerate` restarts attempt at 1 (primary now succeeds).
    regen_deltas = _segment_deltas(regen_events, seg_id)
    regen_dones = _segment_dones(regen_events, seg_id)
    assert len(regen_dones) == 1
    assert regen_deltas and all(d.get("attempt") == 1 for d in regen_deltas)
    assert regen_dones[0].get("attempt") == 1
    assert regen_dones[0].get("used_fallback") is False


def test_explain_error_event_carries_last_attempt_when_all_attempts_fail(
    client: TestClient,
    auth_token: str,
    auth_headers: dict[str, str],
) -> None:
    registry = client.app.state.provider_registry  # type: ignore[union-attr]
    primary = _AlwaysFailingTokenStreamLLMProvider(["<<<TALK>>>", "主模型部分输出"])
    fallback = _AlwaysFailingTokenStreamLLMProvider(["<<<TALK>>>", "备用模型部分输出"])
    original_resolve = registry.resolve_llm

    def _resolve(settings: Any, secrets: Any, profile_id: str | None = None) -> LLMProvider:
        return primary if profile_id == "p_primary" else fallback

    registry.resolve_llm = _resolve  # type: ignore[method-assign]
    try:
        _configure_primary_and_fallback_profiles(client, auth_headers)
        with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
            assert ws.receive_json()["type"] == "status"
            meeting_id = _start_meeting_and_seed_utterance(
                client, ws, title="M17 attempt 全部失败", utterance_id="utt_attempt_fail"
            )

            exp_resp = client.post(
                f"/api/v1/meetings/{meeting_id}/explain-now",
                headers=auth_headers,
                json={},
            )
            assert exp_resp.status_code == 202
            seg_id = exp_resp.json()["segment_id"]

            events = _collect_ws_until_type(
                ws,
                "error",
                predicate=lambda m: m["payload"].get("segment_id") == seg_id,
            )

            ws.send_json({"type": "control", "payload": {"action": "stop"}})
            _collect_ws_until_type(
                ws,
                "status",
                predicate=lambda m: m["payload"].get("state") == "idle",
            )
    finally:
        registry.resolve_llm = original_resolve

    assert primary.calls == 1
    assert fallback.calls == 1

    # AC-2: `error` (with segment_id) carries the last attempt (2); no `explain.done` is sent.
    error_events = [
        e["payload"]
        for e in events
        if e["type"] == "error" and e["payload"].get("segment_id") == seg_id
    ]
    assert len(error_events) == 1
    assert _is_attempt_int(error_events[0].get("attempt"))
    assert error_events[0]["attempt"] == 2
    assert _segment_dones(events, seg_id) == []
    assert [d.get("attempt") for d in _segment_deltas(events, seg_id)] == [1, 2]

    segs = client.get(
        f"/api/v1/meetings/{meeting_id}/segments",
        headers=auth_headers,
    ).json()["items"]
    assert len(segs) == 1
    assert segs[0]["status"] == "failed"
    # First-time failure keeps the current behaviour: empty explanation + `failed`.
    failed_sections = segs[0]["explanation"]["sections"]
    assert all(
        failed_sections.get(key, "") == ""
        for key in ("talk", "logic", "relation", "questions")
    ), failed_sections


class _SucceedOnceThenFailProvider(_TokenStreamLLMProvider):
    """First `stream_chat` call streams the full output; later calls yield one talk delta then raise."""

    def __init__(self, tokens: Sequence[str], *, interval_s: float = 0.0) -> None:
        super().__init__(tokens, interval_s=interval_s)
        self.calls = 0

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        self.calls += 1
        if self.calls == 1:
            async for token in super().stream_chat(
                messages, timeout_ms=timeout_ms, temperature=temperature
            ):
                yield token
            return
        yield "<<<TALK>>>"
        yield "重新生成的部分输出"
        raise _incomplete_stream()


def test_regenerate_failure_preserves_previous_explanation_and_restores_done(
    client: TestClient,
    auth_token: str,
    auth_headers: dict[str, str],
) -> None:
    """Reviewer H2: a failed `regenerate` must not wipe the persisted previous explanation."""
    registry = client.app.state.provider_registry  # type: ignore[union-attr]
    marked = (
        "<<<TALK>>>积分有效期从自然年清零改为滚动十二个月。"
        "<<<LOGIC>>>- 每笔积分单独记录获得时间与过期时间"
        "<<<RELATION>>>知识库中未找到相关内容"
        "<<<QUESTIONS>>>1. 存量积分如何迁移？"
    )
    primary = _SucceedOnceThenFailProvider(_tokenize(marked, 5))
    fallback = _AlwaysFailingTokenStreamLLMProvider(["<<<TALK>>>", "备用模型部分输出"])
    original_resolve = registry.resolve_llm

    def _resolve(settings: Any, secrets: Any, profile_id: str | None = None) -> LLMProvider:
        return primary if profile_id == "p_primary" else fallback

    registry.resolve_llm = _resolve  # type: ignore[method-assign]
    try:
        _configure_primary_and_fallback_profiles(client, auth_headers)
        with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
            assert ws.receive_json()["type"] == "status"
            meeting_id = _start_meeting_and_seed_utterance(
                client, ws, title="M17 regenerate 失败保留上一版", utterance_id="utt_regen_fail"
            )

            exp_resp = client.post(
                f"/api/v1/meetings/{meeting_id}/explain-now",
                headers=auth_headers,
                json={},
            )
            assert exp_resp.status_code == 202
            seg_id = exp_resp.json()["segment_id"]
            _collect_ws_until_type(
                ws,
                "explain.done",
                predicate=lambda m: m["payload"].get("segment_id") == seg_id,
            )

            fb_resp = client.patch(
                f"/api/v1/segments/{seg_id}/feedback",
                headers=auth_headers,
                json={"feedback": 1},
            )
            assert fb_resp.status_code == 200

            before = client.get(
                f"/api/v1/meetings/{meeting_id}/segments",
                headers=auth_headers,
            ).json()["items"][0]
            assert before["status"] == "done"
            before_exp = before["explanation"]
            assert before_exp["sections"]["talk"] != ""

            regen_resp = client.post(
                f"/api/v1/segments/{seg_id}/regenerate",
                headers=auth_headers,
                json={},
            )
            assert regen_resp.status_code == 202
            regen_events = _collect_ws_until_type(
                ws,
                "error",
                predicate=lambda m: m["payload"].get("segment_id") == seg_id,
            )

            ws.send_json({"type": "control", "payload": {"action": "stop"}})
            _collect_ws_until_type(
                ws,
                "status",
                predicate=lambda m: m["payload"].get("state") == "idle",
            )
    finally:
        registry.resolve_llm = original_resolve

    assert primary.calls == 2
    assert fallback.calls == 1

    # `error` still carries segment_id + attempt (last attempt = 2); no `explain.done`.
    error_events = [
        e["payload"]
        for e in regen_events
        if e["type"] == "error" and e["payload"].get("segment_id") == seg_id
    ]
    assert len(error_events) == 1
    assert error_events[0]["attempt"] == 2
    assert _segment_dones(regen_events, seg_id) == []
    assert [d.get("attempt") for d in _segment_deltas(regen_events, seg_id)] == [1, 2]

    # The persisted previous explanation is untouched and the segment is back to `done`.
    after = client.get(
        f"/api/v1/meetings/{meeting_id}/segments",
        headers=auth_headers,
    ).json()["items"][0]
    assert after["status"] == "done"
    after_exp = after["explanation"]
    for key in (
        "sections",
        "content_md",
        "citations",
        "model",
        "provider",
        "is_mock",
        "used_fallback",
        "latency_ms",
        "feedback",
        "verbosity",
        "error_message",
    ):
        assert after_exp.get(key) == before_exp.get(key), (
            key,
            after_exp.get(key),
            before_exp.get(key),
        )
    assert after_exp.get("feedback") == 1
