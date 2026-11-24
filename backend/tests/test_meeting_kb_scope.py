"""M7-BE-001 tests: PUT /api/v1/meetings/{meeting_id}/kb-scope, repo update, and RAG scope switching.

All tests run against Mock LLM/Embedding providers (no real cloud API calls).
"""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi.testclient import TestClient


def _create_kb(
    client: TestClient,
    auth_headers: dict[str, str],
    name: str,
    description: str = "",
) -> str:
    resp = client.post(
        "/api/v1/kbs",
        headers=auth_headers,
        json={"name": name, "description": description},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


def _upload_doc(
    client: TestClient,
    auth_headers: dict[str, str],
    kb_id: str,
    filename: str,
    content: str,
) -> dict[str, Any]:
    resp = client.post(
        f"/api/v1/kbs/{kb_id}/documents/upload",
        headers=auth_headers,
        files={"file": (filename, content.encode("utf-8"), "text/markdown")},
        data={"conflict_policy": "overwrite"},
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


def _wait_for_segment_done(
    client: TestClient,
    auth_headers: dict[str, str],
    meeting_id: str,
    segment_id: str,
    *,
    timeout_s: float = 5.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/meetings/{meeting_id}/segments", headers=auth_headers)
        assert resp.status_code == 200
        for item in resp.json()["items"]:
            if item["segment_id"] == segment_id and item["status"] in ("done", "failed"):
                return item
        time.sleep(0.05)
    raise AssertionError(f"Segment {segment_id} did not finish within {timeout_s}s")


def _wait_for_qa_done(
    client: TestClient,
    auth_headers: dict[str, str],
    meeting_id: str,
    ask_id: str,
    *,
    timeout_s: float = 5.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/meetings/{meeting_id}/qas", headers=auth_headers)
        assert resp.status_code == 200
        for item in resp.json()["items"]:
            if item["ask_id"] == ask_id and item["status"] in ("done", "failed"):
                return item
        time.sleep(0.05)
    raise AssertionError(f"QA {ask_id} did not finish within {timeout_s}s")


def test_repo_update_meeting_kb_ids_and_missing_meeting(client: TestClient) -> None:
    repo = client.app.state.meeting_repo
    assert repo.update_meeting_kb_ids("mtg_missing", ["default"]) is None

    created = repo.create_meeting(
        meeting_id="mtg_repo_scope",
        title="Repo Scope Test",
        kb_ids=["default"],
        source_mode="mock",
    )
    assert created.kb_ids == ["default"]

    updated = repo.update_meeting_kb_ids("mtg_repo_scope", ["default", "kb_extra"])
    assert updated is not None
    assert updated.kb_ids == ["default", "kb_extra"]
    assert updated.title == "Repo Scope Test"
    assert updated.status == "active"

    cleared = repo.update_meeting_kb_ids("mtg_repo_scope", [])
    assert cleared is not None
    assert cleared.kb_ids == []


def test_put_kb_scope_requires_auth_and_validates_rules(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    kb_a = _create_kb(client, auth_headers, "项目A知识库")
    kb_b = _create_kb(client, auth_headers, "项目B知识库")
    kb_disabled_1 = _create_kb(client, auth_headers, "停用库1")
    kb_disabled_2 = _create_kb(client, auth_headers, "停用库2")

    # Disable kb_disabled_1 and kb_disabled_2 (also verifies default/custom KB disabling works)
    for kb_id in (kb_disabled_1, kb_disabled_2):
        patch_resp = client.patch(
            f"/api/v1/kbs/{kb_id}",
            headers=auth_headers,
            json={"enabled": False},
        )
        assert patch_resp.status_code == 200

    meeting = client.app.state.meeting_repo.create_meeting(
        meeting_id="mtg_validate_scope",
        title="校验测试会议",
        kb_ids=[kb_a],
        source_mode="mock",
    )

    # Unauthorized without X-MC-Token
    unauth = client.put(
        f"/api/v1/meetings/{meeting.id}/kb-scope",
        json={"kb_ids": [kb_a]},
    )
    assert unauth.status_code == 401

    # Unknown meeting -> 404 MEETING_NOT_FOUND
    missing_mtg = client.put(
        "/api/v1/meetings/mtg_does_not_exist/kb-scope",
        headers=auth_headers,
        json={"kb_ids": [kb_a]},
    )
    assert missing_mtg.status_code == 404
    assert missing_mtg.json()["error"]["code"] == "MEETING_NOT_FOUND"

    # Unknown KB -> 404 KB_NOT_FOUND with details.kb_id
    missing_kb = client.put(
        f"/api/v1/meetings/{meeting.id}/kb-scope",
        headers=auth_headers,
        json={"kb_ids": [kb_a, "kb_nonexistent"]},
    )
    assert missing_kb.status_code == 404
    assert missing_kb.json()["error"]["code"] == "KB_NOT_FOUND"
    assert missing_kb.json()["error"]["details"]["kb_id"] == "kb_nonexistent"

    # Disabled KBs -> 422 VALIDATION_ERROR with complete details.disabled_kb_ids
    disabled_resp = client.put(
        f"/api/v1/meetings/{meeting.id}/kb-scope",
        headers=auth_headers,
        json={"kb_ids": [kb_a, kb_disabled_1, kb_disabled_2]},
    )
    assert disabled_resp.status_code == 422
    assert disabled_resp.json()["error"]["code"] == "VALIDATION_ERROR"
    assert disabled_resp.json()["error"]["details"]["disabled_kb_ids"] == [
        kb_disabled_1,
        kb_disabled_2,
    ]

    # Blank KB ID -> 422 VALIDATION_ERROR
    blank_resp = client.put(
        f"/api/v1/meetings/{meeting.id}/kb-scope",
        headers=auth_headers,
        json={"kb_ids": ["   "]},
    )
    assert blank_resp.status_code == 422
    assert blank_resp.json()["error"]["code"] == "VALIDATION_ERROR"

    # Deduplicate preserving first-seen order
    dedup_resp = client.put(
        f"/api/v1/meetings/{meeting.id}/kb-scope",
        headers=auth_headers,
        json={"kb_ids": [kb_b, kb_a, kb_b, "default", kb_a]},
    )
    assert dedup_resp.status_code == 200
    assert dedup_resp.json() == {
        "meeting_id": meeting.id,
        "kb_ids": [kb_b, kb_a, "default"],
    }

    # Empty array is valid (means all enabled KBs), never KB_SCOPE_REQUIRED
    empty_resp = client.put(
        f"/api/v1/meetings/{meeting.id}/kb-scope",
        headers=auth_headers,
        json={"kb_ids": []},
    )
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"meeting_id": meeting.id, "kb_ids": []}


def test_mid_meeting_kb_scope_switch_affects_subsequent_explain_and_ask_mock(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    """Mock LLM/Embedding: switching scope mid-meeting changes subsequent explain & ask retrieval."""
    kb_a = _create_kb(client, auth_headers, "订单域知识库")
    kb_b = _create_kb(client, auth_headers, "风控域知识库")

    _upload_doc(
        client,
        auth_headers,
        kb_a,
        "order-prd.md",
        "# 订单超时取消\n\n未支付订单超过 30 分钟自动关闭并释放库存。\n",
    )
    _upload_doc(
        client,
        auth_headers,
        kb_b,
        "risk-prd.md",
        "# 蓝鲸反欺诈风控规则\n\n蓝鲸反欺诈引擎在单日异常退款超过 5 次时触发人工审核冻结。\n",
    )

    meeting = client.app.state.meeting_repo.create_meeting(
        meeting_id="mtg_switch_scope",
        title="风控与订单联动评审",
        kb_ids=[kb_a],
        source_mode="mock",
    )

    # 1. Explain while scoped ONLY to kb_a: should NOT cite kb_b
    exp1 = client.post(
        f"/api/v1/meetings/{meeting.id}/explain-now",
        headers=auth_headers,
        json={"text": "蓝鲸反欺诈引擎在单日异常退款超过 5 次时触发人工审核冻结。"},
    )
    assert exp1.status_code == 202, exp1.text
    seg1_id = exp1.json()["segment_id"]
    seg1 = _wait_for_segment_done(client, auth_headers, meeting.id, seg1_id)
    assert seg1["status"] == "done"
    seg1_kb_ids = {c["kb_id"] for c in seg1["explanation"]["citations"]}
    assert kb_b not in seg1_kb_ids
    seg1_original_content = seg1["explanation"]["content_md"]

    # 2. Mid-meeting scope update: add kb_b
    upd = client.put(
        f"/api/v1/meetings/{meeting.id}/kb-scope",
        headers=auth_headers,
        json={"kb_ids": [kb_a, kb_b]},
    )
    assert upd.status_code == 200
    assert upd.json()["kb_ids"] == [kb_a, kb_b]

    # 3. Subsequent explain now cites kb_b
    exp2 = client.post(
        f"/api/v1/meetings/{meeting.id}/explain-now",
        headers=auth_headers,
        json={"text": "蓝鲸反欺诈引擎在单日异常退款超过 5 次时触发人工审核冻结。"},
    )
    assert exp2.status_code == 202, exp2.text
    seg2_id = exp2.json()["segment_id"]
    seg2 = _wait_for_segment_done(client, auth_headers, meeting.id, seg2_id)
    assert seg2["status"] == "done"
    seg2_kb_ids = {c["kb_id"] for c in seg2["explanation"]["citations"]}
    assert kb_b in seg2_kb_ids

    # 4. Already-completed seg1 was NOT retroactively rewritten
    segs_after = client.get(f"/api/v1/meetings/{meeting.id}/segments", headers=auth_headers).json()["items"]
    seg1_reloaded = next(s for s in segs_after if s["segment_id"] == seg1_id)
    assert seg1_reloaded["explanation"]["content_md"] == seg1_original_content
    assert kb_b not in {c["kb_id"] for c in seg1_reloaded["explanation"]["citations"]}

    # 5. Follow-up ask reads the updated scope (kb_a + kb_b)
    ask_resp = client.post(
        f"/api/v1/meetings/{meeting.id}/ask",
        headers=auth_headers,
        json={"question": "蓝鲸反欺诈引擎触发人工审核冻结的条件是什么？", "segment_id": seg2_id},
    )
    assert ask_resp.status_code == 202, ask_resp.text
    qa = _wait_for_qa_done(client, auth_headers, meeting.id, ask_resp.json()["ask_id"])
    assert qa["status"] == "done"
    assert kb_b in {c["kb_id"] for c in qa["citations"]}

    # 6. Clearing scope to [] searches ALL enabled KBs (still finds kb_b)
    clear_resp = client.put(
        f"/api/v1/meetings/{meeting.id}/kb-scope",
        headers=auth_headers,
        json={"kb_ids": []},
    )
    assert clear_resp.status_code == 200
    ask_all = client.post(
        f"/api/v1/meetings/{meeting.id}/ask",
        headers=auth_headers,
        json={"question": "蓝鲸反欺诈引擎异常退款规则"},
    )
    assert ask_all.status_code == 202
    qa_all = _wait_for_qa_done(client, auth_headers, meeting.id, ask_all.json()["ask_id"])
    assert qa_all["status"] == "done"
    assert kb_b in {c["kb_id"] for c in qa_all["citations"]}


def test_default_kb_can_be_disabled_and_replay_not_blocked_mock(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    """Explicit non-goals: disabling default KB is allowed; replay does not require kb_ids."""
    disable_default = client.patch(
        "/api/v1/kbs/default",
        headers=auth_headers,
        json={"enabled": False},
    )
    assert disable_default.status_code == 200
    assert disable_default.json()["enabled"] is False

    script = json.dumps(
        [
            {"channel": "loopback", "text": "这是一段不依赖知识库的模拟回放测试内容用于验证不拦截。", "duration_ms": 200}
        ],
        ensure_ascii=False,
    ).encode("utf-8")
    replay_resp = client.post(
        "/api/v1/meetings/replay",
        headers=auth_headers,
        files={"file": ("demo.json", script, "application/json")},
        data={"speed": "20.0"},
    )
    assert replay_resp.status_code == 202, replay_resp.text
