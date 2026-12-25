"""M5 integration tests: Summary, History Search, Cascade Delete, Glossary/Hotwords & Usage REST API."""

from __future__ import annotations

import json
import time
import urllib.parse
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.domain.v1enh.summary import SUMMARY_SECTION_HEADINGS


def _replay_script_meeting(
    client: TestClient,
    auth_headers: dict[str, str],
    *,
    title: str = "会员积分V3评审",
    utterances: list[dict[str, Any]] | None = None,
) -> str:
    payload = {
        "title": title,
        "utterances": utterances
        or [
            {
                "channel": "loopback",
                "text": "我们决定把积分过期改成滚动12个月，每笔积分满一年失效。",
                "start_ms": 0,
                "end_ms": 2200,
            },
            {
                "channel": "mic",
                "text": "收到，那退款回滚时怎么处理已消耗积分？",
                "start_ms": 2600,
                "end_ms": 4800,
            },
        ],
    }
    resp = client.post(
        "/api/v1/meetings/replay",
        headers=auth_headers,
        files={
            "file": (
                "script.json",
                json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                "application/json",
            )
        },
        data={"meeting_title": title, "channel": "loopback", "speed": "20"},
    )
    assert resp.status_code == 202, resp.text
    meeting_id = resp.json()["meeting_id"]

    # Wait until replay finishes and meeting transitions to 'ended'
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        cur = client.get("/api/v1/meetings/current", headers=auth_headers)
        assert cur.status_code == 200
        mtg = cur.json()["meeting"]
        if mtg is not None and mtg["id"] == meeting_id and mtg["status"] == "ended":
            break
        time.sleep(0.05)
    return meeting_id


def test_v1enh_routes_require_auth_token(client: TestClient) -> None:
    endpoints = [
        ("GET", "/api/v1/meetings"),
        ("GET", "/api/v1/meetings/search?q=test"),
        ("DELETE", "/api/v1/meetings/mtg_1"),
        ("POST", "/api/v1/meetings/mtg_1/summary"),
        ("GET", "/api/v1/meetings/mtg_1/summary"),
        ("PUT", "/api/v1/meetings/mtg_1/summary"),
        ("GET", "/api/v1/meetings/mtg_1/summary/export"),
        ("GET", "/api/v1/meetings/mtg_1/transcript/export?format=srt"),
        ("GET", "/api/v1/kbs/default/terms"),
        ("POST", "/api/v1/kbs/default/terms"),
        ("POST", "/api/v1/kbs/default/terms/extract"),
        ("PATCH", "/api/v1/terms/trm_1"),
        ("DELETE", "/api/v1/terms/trm_1"),
        ("GET", "/api/v1/terms/active"),
        ("GET", "/api/v1/usage/summary"),
    ]
    for method, path in endpoints:
        resp = client.request(method, path)
        assert resp.status_code == 401, f"{method} {path} expected 401, got {resp.status_code}"
        assert resp.json()["error"]["code"] == "UNAUTHORIZED"


def test_summary_lifecycle_generate_edit_export_and_map_reduce(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        # Opt in to auto_explain so replay produces segment context exceeding map-reduce threshold
        cur_settings = client.get("/api/v1/settings", headers=auth_headers).json()
        cur_settings.setdefault("explain", {})["auto_explain"] = True
        assert client.put("/api/v1/settings", headers=auth_headers, json=cur_settings).status_code == 200
        meeting_id = _replay_script_meeting(client, auth_headers)

        # Before generation -> 404 SUMMARY_NOT_FOUND
        missing = client.get(f"/api/v1/meetings/{meeting_id}/summary", headers=auth_headers)
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "SUMMARY_NOT_FOUND"

        # Generate summary (POST)
        gen = client.post(
            f"/api/v1/meetings/{meeting_id}/summary",
            headers=auth_headers,
            json={"force_regenerate": False},
        )
        assert gen.status_code == 200, gen.text
        data = gen.json()
        assert data["meeting_id"] == meeting_id
        assert data["is_mock"] is True
        assert data["used_map_reduce"] is False
        for heading in SUMMARY_SECTION_HEADINGS:
            assert heading in data["content_md"]

        # GET returns saved summary
        fetched = client.get(f"/api/v1/meetings/{meeting_id}/summary", headers=auth_headers)
        assert fetched.status_code == 200
        assert fetched.json()["content_md"] == data["content_md"]

        # PUT edits summary (Wave 22 CAS requires expected_revision)
        edited_md = data["content_md"] + "\n- 人工补充：下周一评审终稿。\n"
        put_resp = client.put(
            f"/api/v1/meetings/{meeting_id}/summary",
            headers=auth_headers,
            json={"content_md": edited_md, "expected_revision": data["revision"]},
        )
        assert put_resp.status_code == 200
        assert "人工补充：下周一评审终稿" in put_resp.json()["content_md"]
        assert put_resp.json()["revision"] == data["revision"] + 1
        assert put_resp.json()["template_id"] == "prd_review"

        # Export returns text/markdown; charset=utf-8 + Content-Disposition attachment
        exp_resp = client.get(
            f"/api/v1/meetings/{meeting_id}/summary/export",
            headers=auth_headers,
        )
        assert exp_resp.status_code == 200
        assert exp_resp.headers["content-type"].startswith("text/markdown")
        assert "charset=utf-8" in exp_resp.headers["content-type"].lower()
        assert "attachment" in exp_resp.headers["content-disposition"].lower()
        assert "人工补充：下周一评审终稿" in exp_resp.text

        # Shrink threshold and force_regenerate -> triggers Map-Reduce (Wave 22 CAS)
        app.state.v1enh_service.set_map_reduce_threshold(100)
        regen = client.post(
            f"/api/v1/meetings/{meeting_id}/summary",
            headers=auth_headers,
            json={
                "force_regenerate": True,
                "expected_revision": put_resp.json()["revision"],
                "confirm_overwrite": True,
            },
        )
        assert regen.status_code == 200
        assert regen.json()["used_map_reduce"] is True
        assert regen.json()["is_mock"] is True


def test_history_list_cross_meeting_search_and_cascade_delete(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        mtg1 = _replay_script_meeting(
            client,
            auth_headers,
            title="会员积分V3评审",
            utterances=[
                {
                    "channel": "loopback",
                    "text": "积分过期改成滚动12个月，需要兼容老用户。",
                    "start_ms": 0,
                    "end_ms": 1500,
                },
                {
                    "channel": "mic",
                    "text": "好的，我会跟进滚动12个月的数据库字段。",
                    "start_ms": 1800,
                    "end_ms": 3200,
                },
            ],
        )
        # Generate summary for mtg1
        assert (
            client.post(f"/api/v1/meetings/{mtg1}/summary", headers=auth_headers).status_code
            == 200
        )

        # Trigger explain-now so explanations table also has searchable content
        exp_now = client.post(
            f"/api/v1/meetings/{mtg1}/explain-now",
            headers=auth_headers,
            json={"text": "滚动12个月过期规则与存量数据迁移"},
        )
        assert exp_now.status_code == 202
        # Poll until explanation is done
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            segs = client.get(f"/api/v1/meetings/{mtg1}/segments", headers=auth_headers).json()[
                "items"
            ]
            if any(s["status"] == "done" and s["explanation"] is not None for s in segs):
                break
            time.sleep(0.05)

        mtg2 = _replay_script_meeting(
            client,
            auth_headers,
            title="支付渠道风控评审",
            utterances=[
                {
                    "channel": "loopback",
                    "text": "支付风控阈值调整为单笔五万元触发人工复核。",
                    "start_ms": 0,
                    "end_ms": 1800,
                }
            ],
        )

        # GET /api/v1/meetings
        list_resp = client.get("/api/v1/meetings?limit=10&offset=0", headers=auth_headers)
        assert list_resp.status_code == 200
        body = list_resp.json()
        assert body["total"] == 2
        by_id = {item["id"]: item for item in body["items"]}
        assert by_id[mtg1]["speaker_count"] == 2
        assert by_id[mtg1]["utterance_count"] == 2
        assert by_id[mtg1]["segment_count"] >= 1
        assert by_id[mtg1]["has_summary"] is True
        assert by_id[mtg2]["has_summary"] is False

        # GET /api/v1/meetings/search must NOT be captured by /{meeting_id}
        search_resp = client.get(
            "/api/v1/meetings/search",
            params={"q": "滚动12个月", "limit": 30},
            headers=auth_headers,
        )
        assert search_resp.status_code == 200
        s_data = search_resp.json()
        assert s_data["query"] == "滚动12个月"
        hit_types = {h["hit_type"] for h in s_data["items"]}
        assert "utterance" in hit_types
        assert "explanation" in hit_types
        for h in s_data["items"]:
            assert h["meeting_id"] == mtg1
            assert "滚动12个月" in h["snippet"]
            if h["hit_type"] == "utterance":
                assert h["utterance_id"] is not None
                assert h["segment_id"] is None
            else:
                assert h["segment_id"] is not None
                assert h["utterance_id"] is None

        # Active meeting cannot be deleted -> 409 MEETING_ALREADY_ACTIVE
        active_mtg = app.state.meeting_repo.create_meeting(
            meeting_id="mtg_live_active",
            title="进行中的评审",
            status="active",
        )
        del_active = client.delete(
            f"/api/v1/meetings/{active_mtg.id}",
            headers=auth_headers,
        )
        assert del_active.status_code == 409
        assert del_active.json()["error"]["code"] == "MEETING_ALREADY_ACTIVE"

        # Delete ended meeting -> cascade cleans all related records
        del_resp = client.delete(f"/api/v1/meetings/{mtg1}", headers=auth_headers)
        assert del_resp.status_code == 200
        assert del_resp.json() == {"deleted": True, "meeting_id": mtg1}

        assert (
            client.get(f"/api/v1/meetings/{mtg1}/summary", headers=auth_headers).status_code == 404
        )
        assert (
            client.get(f"/api/v1/meetings/{mtg1}/utterances", headers=auth_headers).status_code
            == 404
        )
        after_search = client.get(
            "/api/v1/meetings/search",
            params={"q": "滚动12个月"},
            headers=auth_headers,
        ).json()
        assert after_search["items"] == []


def test_glossary_crud_extract_conflict_and_asr_hotword_injection(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        # Upload a PRD doc into default KB
        prd_md = (
            "# 会员积分 PRD v2\n\n"
            "## 1. 过期规则\n"
            "**滚动12个月**：每笔积分自获得起满12个月过期。\n"
            "积分冻结期（退款审核期间积分暂时不可用）。\n"
        )
        up = client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=auth_headers,
            files={"file": ("会员积分PRD-v2.md", prd_md.encode("utf-8"), "text/markdown")},
            data={"conflict_policy": "overwrite"},
        )
        assert up.status_code == 201, up.text
        doc_id = up.json()["id"]
        preview = client.get(f"/api/v1/documents/{doc_id}", headers=auth_headers).json()
        first_chunk_id = preview["chunks"][0]["id"]

        # Manual create term
        c1 = client.post(
            "/api/v1/kbs/default/terms",
            headers=auth_headers,
            json={
                "term": "滚动12个月",
                "definition": "每笔积分自获得起满12个月过期",
                "source_chunk_id": first_chunk_id,
            },
        )
        assert c1.status_code == 201, c1.text
        term_item = c1.json()
        assert term_item["source_doc_name"] == "会员积分PRD-v2.md"

        # Duplicate manual create (case-insensitive / whitespace) -> 409 TERM_CONFLICT
        dup = client.post(
            "/api/v1/kbs/default/terms",
            headers=auth_headers,
            json={"term": "  滚动12个月  ", "definition": "重复定义"},
        )
        assert dup.status_code == 409
        assert dup.json()["error"]["code"] == "TERM_CONFLICT"

        # Auto extract -> skips existing '滚动12个月', extracts new ones, is_mock=True
        ext = client.post("/api/v1/kbs/default/terms/extract", headers=auth_headers)
        assert ext.status_code == 200, ext.text
        ext_data = ext.json()
        assert ext_data["is_mock"] is True
        assert ext_data["extracted_count"] >= 1
        assert ext_data["skipped_count"] >= 1

        # Update & delete term
        patched = client.patch(
            f"/api/v1/terms/{term_item['id']}",
            headers=auth_headers,
            json={"definition": "更新后的释义"},
        )
        assert patched.status_code == 200
        assert patched.json()["definition"] == "更新后的释义"

        # Active terms endpoint
        active = client.get("/api/v1/terms/active", headers=auth_headers)
        assert active.status_code == 200
        active_data = active.json()
        assert "滚动12个月" in active_data["hotwords"]
        assert len(active_data["items"]) >= 2

        # Enable ASR hotwords in settings and start a WS listening session -> verify ASR session receives hotwords
        settings_data = client.get("/api/v1/settings", headers=auth_headers).json()
        settings_data["asr"]["hotwords_enabled"] = True
        put_cfg = client.put("/api/v1/settings", headers=auth_headers, json=settings_data)
        assert put_cfg.status_code == 200

        with client.websocket_connect(
            f"/ws/events?token={auth_headers['X-MC-Token']}"
        ) as ws:
            _ = ws.receive_json()  # initial status
            ws.send_json(
                {
                    "type": "control",
                    "payload": {
                        "action": "start",
                        "meeting_title": "热词注入验证",
                        "kb_ids": ["default"],
                    },
                }
            )
            _ = ws.receive_json()
            assert "滚动12个月" in app.state.realtime_service.active_hotwords
            loopback_session = app.state.realtime_service._asr_sessions["loopback"]
            assert "滚动12个月" in loopback_session.hotwords

            ws.send_json({"type": "control", "payload": {"action": "stop"}})
            _ = ws.receive_json()

        # Delete term and verify 404 on missing term
        del_t = client.delete(f"/api/v1/terms/{term_item['id']}", headers=auth_headers)
        assert del_t.status_code == 200
        assert del_t.json() == {"deleted": True, "term_id": term_item["id"]}

        not_found = client.delete(f"/api/v1/terms/{term_item['id']}", headers=auth_headers)
        assert not_found.status_code == 404
        assert not_found.json()["error"]["code"] == "TERM_NOT_FOUND"


def test_local_usage_summary_tracks_asr_llm_and_embedding(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        # 1. Upload doc -> embedding usage
        up = client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=auth_headers,
            files={"file": ("prd.md", "# 积分规则\n\n每年年底清零。".encode("utf-8"), "text/markdown")},
            data={"conflict_policy": "overwrite"},
        )
        assert up.status_code == 201

        # 2. Replay meeting -> ASR usage + Explain LLM usage
        meeting_id = _replay_script_meeting(client, auth_headers)

        # 3. Ask follow-up -> Ask LLM usage
        ask_resp = client.post(
            f"/api/v1/meetings/{meeting_id}/ask",
            headers=auth_headers,
            json={"question": "老用户怎么办？"},
        )
        assert ask_resp.status_code == 202
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            qas = client.get(f"/api/v1/meetings/{meeting_id}/qas", headers=auth_headers).json()[
                "items"
            ]
            if qas and qas[0]["status"] == "done":
                break
            time.sleep(0.05)

        # 4. Generate summary -> Summary LLM usage
        assert (
            client.post(f"/api/v1/meetings/{meeting_id}/summary", headers=auth_headers).status_code
            == 200
        )

        # Query usage summary with meeting_id
        usage = client.get(
            "/api/v1/usage/summary",
            params={"meeting_id": meeting_id},
            headers=auth_headers,
        )
        assert usage.status_code == 200, usage.text
        u_data = usage.json()
        assert u_data["meeting"]["meeting_id"] == meeting_id
        assert u_data["meeting"]["asr_duration_s"] > 0.0
        assert u_data["meeting"]["llm_input_tokens"] > 0
        assert u_data["meeting"]["llm_output_tokens"] > 0
        assert u_data["meeting"]["estimated_cost_cny"] == 0.0
        assert u_data["meeting"]["has_mock_usage"] is True

        assert u_data["total"]["meeting_count"] >= 1
        assert u_data["total"]["asr_duration_s"] > 0.0
        assert u_data["total"]["llm_input_tokens"] > 0
        assert u_data["total"]["embedding_tokens"] > 0
        assert u_data["total"]["estimated_cost_cny"] == 0.0
        assert u_data["total"]["has_mock_usage"] is True

        # Non-existent meeting_id -> 404 MEETING_NOT_FOUND
        bad = client.get(
            "/api/v1/usage/summary",
            params={"meeting_id": "mtg_does_not_exist"},
            headers=auth_headers,
        )
        assert bad.status_code == 404
        assert bad.json()["error"]["code"] == "MEETING_NOT_FOUND"


def _parse_srt_timestamp(value: str) -> int:
    hours, minutes, rest = value.split(":")
    seconds, millis = rest.split(",")
    return ((int(hours) * 3600 + int(minutes) * 60 + int(seconds)) * 1000) + int(millis)


def _parse_srt_cues(text: str) -> list[tuple[int, int, int, str]]:
    cues: list[tuple[int, int, int, str]] = []
    for block in text.strip().split("\n\n"):
        lines = block.splitlines()
        start_ts, end_ts = lines[1].split(" --> ")
        cues.append(
            (
                int(lines[0]),
                _parse_srt_timestamp(start_ts),
                _parse_srt_timestamp(end_ts),
                "\n".join(lines[2:]),
            )
        )
    return cues


def _utf8_filename_from_disposition(disposition: str) -> str:
    encoded = disposition.split("filename*=UTF-8''", 1)[1]
    return urllib.parse.unquote(encoded)


def test_transcript_and_summary_multi_format_export_and_errors(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        meeting_id = _replay_script_meeting(
            client,
            auth_headers,
            title="导出测试会议",
            utterances=[
                {
                    "channel": "loopback",
                    "text": "积分过期改成滚动12个月，需要兼容老用户。",
                    "start_ms": 0,
                    "end_ms": 2200,
                },
                {
                    "channel": "mic",
                    "text": "收到，那退款回滚时怎么处理已消耗积分？",
                    "start_ms": 2600,
                    "end_ms": 4800,
                },
                {
                    "channel": "loopback",
                    "text": "存量积分统一在切换日按原规则清零一次。",
                    "start_ms": 5000,
                    "end_ms": 7200,
                },
            ],
        )

        utts_resp = client.get(f"/api/v1/meetings/{meeting_id}/utterances", headers=auth_headers)
        assert utts_resp.status_code == 200, utts_resp.text
        items = sorted(utts_resp.json()["items"], key=lambda item: item["start_ms"])
        assert len(items) == 3
        loopback_items = [item for item in items if item["channel"] == "loopback"]
        mic_items = [item for item in items if item["channel"] == "mic"]
        assert len(loopback_items) == 2 and len(mic_items) == 1

        # --- Transcript exports (srt / vtt / txt / md) ---
        for fmt, expected_media in (
            ("srt", "text/plain"),
            ("vtt", "text/vtt"),
            ("txt", "text/plain"),
            ("md", "text/plain"),
        ):
            resp = client.get(
                f"/api/v1/meetings/{meeting_id}/transcript/export",
                params={"format": fmt},
                headers=auth_headers,
            )
            assert resp.status_code == 200, resp.text
            assert resp.headers["content-type"].startswith(expected_media)
            assert "charset=utf-8" in resp.headers["content-type"].lower()
            disposition = resp.headers["content-disposition"]
            assert disposition.startswith("attachment;")
            assert f'filename="{meeting_id}-transcript.{fmt}"' in disposition
            assert _utf8_filename_from_disposition(disposition) == f"导出测试会议-会议转写.{fmt}"

        srt_resp = client.get(
            f"/api/v1/meetings/{meeting_id}/transcript/export",
            params={"format": "srt"},
            headers=auth_headers,
        )
        cues = _parse_srt_cues(srt_resp.text)
        assert len(cues) == len(items)
        for expected_index, (cue, item) in enumerate(zip(cues, items), start=1):
            cue_index, cue_start, cue_end, cue_text = cue
            assert cue_index == expected_index
            assert cue_start == item["start_ms"]
            assert cue_end == max(item["end_ms"], item["start_ms"] + 1)
            assert cue_end > cue_start
            assert cue_text.startswith(f"{item['speaker_name']}：")
            assert item["text"] in cue_text

        vtt_resp = client.get(
            f"/api/v1/meetings/{meeting_id}/transcript/export",
            params={"format": "vtt"},
            headers=auth_headers,
        )
        assert vtt_resp.text.startswith("WEBVTT\n\n1\n00:00:00.000 --> 00:00:02.200\n")

        txt_resp = client.get(
            f"/api/v1/meetings/{meeting_id}/transcript/export",
            params={"format": "txt"},
            headers=auth_headers,
        )
        assert txt_resp.text.splitlines()[0].startswith("[00:00:00] ")

        md_resp = client.get(
            f"/api/v1/meetings/{meeting_id}/transcript/export",
            params={"format": "md"},
            headers=auth_headers,
        )
        assert md_resp.text.splitlines()[0] == "# 会议转写：导出测试会议"

        # --- channel filter ---
        loopback_resp = client.get(
            f"/api/v1/meetings/{meeting_id}/transcript/export",
            params={"format": "srt", "channel": "loopback"},
            headers=auth_headers,
        )
        assert loopback_resp.status_code == 200
        loopback_cues = _parse_srt_cues(loopback_resp.text)
        assert len(loopback_cues) == len(loopback_items)
        assert all("收到，那退款回滚时怎么处理已消耗积分？" not in cue[3] for cue in loopback_cues)

        mic_resp = client.get(
            f"/api/v1/meetings/{meeting_id}/transcript/export",
            params={"format": "srt", "channel": "mic"},
            headers=auth_headers,
        )
        assert mic_resp.status_code == 200
        mic_cues = _parse_srt_cues(mic_resp.text)
        assert len(mic_cues) == len(mic_items)
        assert "收到，那退款回滚时怎么处理已消耗积分？" in mic_cues[0][3]

        # --- transcript export errors ---
        bad_format = client.get(
            f"/api/v1/meetings/{meeting_id}/transcript/export",
            params={"format": "xml"},
            headers=auth_headers,
        )
        assert bad_format.status_code == 400
        assert bad_format.json()["error"]["code"] == "VALIDATION_ERROR"

        bad_channel = client.get(
            f"/api/v1/meetings/{meeting_id}/transcript/export",
            params={"format": "srt", "channel": "both"},
            headers=auth_headers,
        )
        assert bad_channel.status_code == 400
        assert bad_channel.json()["error"]["code"] == "VALIDATION_ERROR"

        missing_format = client.get(
            f"/api/v1/meetings/{meeting_id}/transcript/export",
            headers=auth_headers,
        )
        assert missing_format.status_code == 422
        assert missing_format.json()["error"]["code"] == "VALIDATION_ERROR"

        missing_meeting = client.get(
            "/api/v1/meetings/mtg_does_not_exist/transcript/export",
            params={"format": "srt"},
            headers=auth_headers,
        )
        assert missing_meeting.status_code == 404
        assert missing_meeting.json()["error"]["code"] == "MEETING_NOT_FOUND"

        empty_meeting = app.state.meeting_repo.create_meeting(
            meeting_id="mtg_empty_export",
            title="空会议",
            status="ended",
        )
        no_transcript = client.get(
            f"/api/v1/meetings/{empty_meeting.id}/transcript/export",
            params={"format": "srt"},
            headers=auth_headers,
        )
        assert no_transcript.status_code == 404
        assert no_transcript.json()["error"]["code"] == "TRANSCRIPT_NOT_FOUND"

        no_transcript_summary = client.get(
            f"/api/v1/meetings/{empty_meeting.id}/summary/export",
            headers=auth_headers,
        )
        assert no_transcript_summary.status_code == 404
        assert no_transcript_summary.json()["error"]["code"] == "SUMMARY_NOT_FOUND"

        # --- Summary exports (md default / docx / html) ---
        generated = client.post(
            f"/api/v1/meetings/{meeting_id}/summary",
            headers=auth_headers,
            json={"force_regenerate": False},
        )
        assert generated.status_code == 200, generated.text
        edited_md = generated.json()["content_md"] + "\n- 人工补充：<script>alert(1)</script>\n"
        put_resp = client.put(
            f"/api/v1/meetings/{meeting_id}/summary",
            headers=auth_headers,
            json={"content_md": edited_md, "expected_revision": generated.json()["revision"]},
        )
        assert put_resp.status_code == 200

        default_export = client.get(
            f"/api/v1/meetings/{meeting_id}/summary/export",
            headers=auth_headers,
        )
        assert default_export.status_code == 200
        assert default_export.headers["content-type"].startswith("text/markdown")
        assert default_export.text == edited_md
        assert f'filename="{meeting_id}-summary.md"' in default_export.headers["content-disposition"]

        explicit_md = client.get(
            f"/api/v1/meetings/{meeting_id}/summary/export",
            params={"format": "md"},
            headers=auth_headers,
        )
        assert explicit_md.status_code == 200
        assert explicit_md.text == default_export.text

        docx_export = client.get(
            f"/api/v1/meetings/{meeting_id}/summary/export",
            params={"format": "docx"},
            headers=auth_headers,
        )
        assert docx_export.status_code == 200
        assert docx_export.headers["content-type"] == (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        assert docx_export.content[:2] == b"PK"
        assert f'filename="{meeting_id}-summary.docx"' in docx_export.headers["content-disposition"]
        assert _utf8_filename_from_disposition(
            docx_export.headers["content-disposition"]
        ) == "导出测试会议-会议纪要.docx"

        html_export = client.get(
            f"/api/v1/meetings/{meeting_id}/summary/export",
            params={"format": "html"},
            headers=auth_headers,
        )
        assert html_export.status_code == 200
        assert html_export.headers["content-type"].startswith("text/html")
        assert "charset=utf-8" in html_export.headers["content-type"].lower()
        assert html_export.text.startswith("<!DOCTYPE html>")
        assert "<h2>1. 会议信息</h2>" in html_export.text
        assert "<script>alert(1)</script>" not in html_export.text
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_export.text
        for forbidden in ("http://", "https://", "<link", "<script", "@import", "url("):
            assert forbidden not in html_export.text

        bad_summary_format = client.get(
            f"/api/v1/meetings/{meeting_id}/summary/export",
            params={"format": "pdf"},
            headers=auth_headers,
        )
        assert bad_summary_format.status_code == 400
        assert bad_summary_format.json()["error"]["code"] == "VALIDATION_ERROR"
