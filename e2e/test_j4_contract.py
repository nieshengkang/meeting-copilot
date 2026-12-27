"""Offline CCR-029 contract matrix, independent of cloud adapters."""

import io
import json
import secrets
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.domain.decision_memory import Rejected, service
from app.domain.decision_memory.evidence import digest, matches, segment
from app.main import _pipe_capability
from app.storage import decision_memory_repo as repo
from fastapi.testclient import TestClient
from j4_server import CASES, RuntimeConfig, create_app, seed, stale

ROOT = "/api/v1/decision-memory/"
TOKEN = secrets.token_hex(32)
CAP = secrets.token_hex(32)
AUTH = {"X-MC-Token": TOKEN, "X-MC-J4-Capability": CAP}
TAGS = {"object_label": "退款", "metric": "上限", "scope": "新用户"}


@pytest.mark.parametrize("text", [
    "确认一下退款条件", "我先确认一下，确认后通知", "确定 一 下，确认额度为100元",
    "确认下退款期限", "确定下发货时间", "确认后发通知", "确认订单后发货",
    "确认下退款期限吧", "嗯，确认订单后发货", "确认退款上限是多少", "确认退款失败最多重试几次",
    "我们确认付款成功后，系统通知用户", "确定 下 发货 时间，确认后再发通知", "确认下退款期限，确认后发货",
])
def test_verification_request_is_not_a_decision(text):
    with pytest.raises(Rejected):
        segment(text, {"start_cp": 0, "end_cp": len(text)}, "confirm")


@pytest.mark.parametrize("text", [
    "确定下周五上线", "确认下单状态为已支付", "决定确认订单后发货", "确定退款审核周期为7天",
    "确认后台管理权限为只读", "确认下周发货时间为周五", "确定下周末停用",
])
def test_explicit_decision_remains_eligible(text):
    segment(text + "。", {"start_cp": 0, "end_cp": len(text)}, "confirm")


def select(keys):
    return {"meeting_ids": ["mtg_" + x for x in keys], "topic": "退款" if keys != "x" else ""}


def draft(db, keys="a", action="confirm", target=None, *, topic=None):
    selection = select(keys)
    if topic is not None:
        selection["topic"] = topic
    first = keys[0]
    with repo.snapshot(db) as c:
        material = [
            [
                m["id"],
                m["started_at"],
                m["ended_at"],
                [
                    [u[key] for key in ("id", "start_ms", "end_ms", "speaker_id", "channel", "text")]
                    for u in repo.utterances(c, m["id"])
                ],
            ]
            for m in repo.meetings(c, selection["meeting_ids"])
        ]
    source = {
        "meeting_id": "mtg_" + first,
        "utterance_id": "utt_" + first,
        "start_cp": 0,
        "end_cp": len(CASES[first]) - 1,
    }
    return dict(
        selection=selection,
        action=action,
        source=source,
        input_digest=digest([selection["topic"], material]),
        **({"target": target} if target else {"labels": TAGS}),
    )


def ticket(data):
    return {k: data[k] for k in ("operation_id", "preview_id")}


def target(result):
    return {
        "decision_id": result["decision_id"],
        "revision": result["revision"],
        "epoch": result["epoch"],
        "state": result["outcome"],
    }


def post(client, op, data, status=200):
    r = client.post(ROOT + op, json=data)
    assert r.headers["cache-control"] == "no-store"
    assert r.status_code == status, r.text
    return r.json()


def change(client, data):
    return post(client, "commit", ticket(post(client, "prepare", data)))


@pytest.fixture
def managed(tmp_path):
    db = seed(tmp_path)
    config = RuntimeConfig("127.0.0.1", 0, TOKEN, tmp_path / "j4-candidate")
    app = create_app(config, candidate=True, capability=CAP)
    with TestClient(app, headers=AUTH) as client:
        yield db, client, config


@pytest.fixture
def setup(managed, monkeypatch):
    """Only the isolated v9 contract fixture exercises source-based writes."""
    monkeypatch.setattr(service, "_allowed", lambda action: True)
    return managed


def store_state(db):
    with repo.snapshot(db) as c:
        return (
            repo.metadata(c),
            c.execute("SELECT COUNT(*) FROM dm_versions").fetchone()[0],
            c.execute("SELECT COUNT(*) FROM dm_receipts").fetchone()[0],
        )


def append_turn(db, text, *, speaker="spk_a", start=400, uid="utt_tail", meeting="mtg_a"):
    with db.write_transaction() as c:
        c.execute(
            """INSERT INTO utterances
               (id, meeting_id, speaker_id, channel, text, start_ms, end_ms,
                created_at, dm_instance, dm_revision)
               VALUES (?, ?, ?, 'loopback', ?, ?, ?,
                       '2025-01-01T12:00:00Z', lower(hex(randomblob(16))), 1)""",
            (uid, meeting, speaker, text, start, start + 100),
        )


def set_turn(db, monkeypatch, text, key="a"):
    monkeypatch.setitem(CASES, key, text)
    with db.write_transaction() as c:
        c.execute("UPDATE utterances SET text=? WHERE id=?", (text, "utt_" + key))


@pytest.mark.parametrize("action", ["confirm", "revise", "reconfirm", "withdraw"])
def test_managed_pause(managed, action):
    db, client, _ = managed
    before = store_state(db)
    t = {"decision_id": "0" * 32, "revision": 1, "epoch": "0",
         "state": "stale" if action == "reconfirm" else "current"}
    req = draft(db, "a", action, None if action == "confirm" else t)
    post(client, "prepare", dict(req, extra=True), 422)
    denied = post(client, "prepare", req, 409)
    assert set(denied) == {"error"}
    assert denied["error"]["code"] == "MEMORY_CONFLICT"
    assert denied["error"]["details"] == {"reason": "unavailable"}
    assert store_state(db) == before


def test_managed_switch_and_maintenance(managed, monkeypatch):
    db, client, config = managed
    with monkeypatch.context() as fixture:
        fixture.setattr(service, "_allowed", lambda action: True)
        result = change(client, draft(db))
        req = draft(db, "ba", "revise", target(result))
        old = ticket(post(client, "prepare", req))
    state = store_state(db)
    post(client, "commit", old, 410)
    post(client, "commit", old, 410)
    assert post(client, "result", {"selection": select("ba"), "operation_id": old["operation_id"]}) == {
        "status": "unknown"
    }
    assert post(client, "result", {"selection": select("a"), "operation_id": result["operation_id"]})[
        "status"
    ] == "committed"
    revoke = {"selection": select("a"), "action": "revoke", "target": target(result)}
    saved = ticket(post(client, "prepare", revoke))
    post(client, "prepare", draft(db), 409)
    post(client, "commit", saved, 410)
    post(client, "cancel", ticket(post(client, "prepare", revoke)))
    with TestClient(create_app(config, candidate=True, capability=secrets.token_hex(32)), headers=AUTH) as other:
        post(other, "commit", saved, 403)
    assert store_state(db) == state
    revoked = change(client, revoke)
    assert revoked["outcome"] == "revoked"
    forget = dict(revoke, action="forget", target=target(revoked))
    state = store_state(db)
    post(client, "cancel", ticket(post(client, "prepare", forget)))
    assert store_state(db) == state
    assert change(client, forget)["outcome"] == "forgotten"
    assert store_state(db)[1:] == (0, 0)


def test_managed_cleanup_only_forgets_one_chain(managed, monkeypatch):
    db, client, _ = managed
    with monkeypatch.context() as fixture:
        fixture.setattr(service, "_allowed", lambda action: True)
        change(client, draft(db))
        change(client, draft(db, "x"))
    selection = {"mode": "cleanup", "cleanup_id": secrets.token_hex(16)}
    page = post(client, "list", {"selection": selection, "view": "cleanup"})
    item = page["items"][0]
    assert set(item) == {"item_ref", "state", "labels", "confirmed_at", "state_at"}
    req = {"selection": selection, "action": "forget", "item_ref": item["item_ref"], "epoch": page["epoch"]}
    post(client, "prepare", dict(req, action="revoke"), 422)
    post(client, "detail", req, 422)
    post(client, "result", req, 422)
    state = store_state(db)
    post(client, "cancel", ticket(post(client, "prepare", req)))
    assert store_state(db) == state
    assert change(client, req)["outcome"] == "forgotten"
    assert store_state(db)[1:] == (1, 1)
    assert len(post(client, "list", {"selection": select("a"), "view": "history"})["items"]) == 1


@pytest.mark.parametrize("mutation", ["withdraw", "speaker", "instance", "epoch"])
def test_transaction_rechecks_material_and_identity(setup, mutation):
    db, client, _ = setup
    pair = ticket(post(client, "prepare", draft(db)))
    if mutation == "withdraw":
        append_turn(db, CASES["c"])
    else:
        with db.write_transaction() as c:
            if mutation == "speaker":
                c.execute("UPDATE utterances SET speaker_id='spk_x' WHERE id='utt_a'")
                repo.invalidate(c, ["utt_a"])
                c.execute("UPDATE utterances SET speaker_id='spk_a' WHERE id='utt_a'")
                repo.invalidate(c, ["utt_a"])
            elif mutation == "instance":
                c.execute("UPDATE utterances SET dm_instance=lower(hex(randomblob(16))) WHERE id='utt_a'")
            else:
                repo.display_changed(c)
    state = store_state(db)
    post(client, "commit", pair, 409)
    post(client, "commit", pair, 410)
    assert store_state(db) == state


@pytest.mark.parametrize("tail", [
    "新用户首单退款上限从99元改为200元。", "决定新用户首单退款上限为200元。", "撤回新用户首单退款上限为99元。",
])
def test_wrong_or_unproven_predecessor(setup, monkeypatch, tail):
    db, client, _ = setup
    previous = target(change(client, draft(db)))
    set_turn(db, monkeypatch, tail, key="b")
    action = "withdraw" if tail.startswith("撤回") else "revise"
    post(client, "prepare", draft(db, "ba", action, previous), 409)
    assert store_state(db)[1:] == (1, 1)


@pytest.mark.parametrize("issue", ["legacy", "mixed", "replay", "no_instance", "not_ended"])
def test_unsigned_or_ineligible_selection(setup, issue):
    db, client, _ = setup
    with db.write_transaction() as c:
        if issue == "no_instance":
            c.execute("UPDATE utterances SET dm_instance=NULL,dm_revision=0 WHERE id='utt_a'")
        elif issue == "replay":
            c.execute("UPDATE meetings SET source_mode='replay' WHERE id='mtg_a'")
        elif issue == "not_ended":
            c.execute("UPDATE meetings SET status='recording' WHERE id='mtg_a'")
        else:
            c.execute("UPDATE meetings SET dm_completed=0 WHERE id='mtg_a'")
    post(client, "prepare", draft(db, "ba" if issue == "mixed" else "a"), 409)
    assert store_state(db)[1:] == (0, 0)


@pytest.mark.parametrize("tail", [
    "撤回退款上限。", "退款上限改为200元。", "决定退款上限为200元。",
    "仅限会员。", "刚才说错了。", "撤回那个。", "决定发票期限为2天。",
])
@pytest.mark.parametrize("topic", ["退款", "退款 100元"])
def test_full_selection_before_topic(setup, monkeypatch, topic, tail):
    db, client, _ = setup
    set_turn(db, monkeypatch, "决定退款上限为100元。")
    append_turn(db, tail, speaker="spk_x")
    req = draft(db, topic=topic)
    req["labels"] = dict(TAGS, metric="上限 100元")
    if tail == "决定发票期限为2天。":
        preview = post(client, "prepare", req)
        assert preview["preview"]["source"]["end_cp"] == len("决定退款上限为100元")
        post(client, "cancel", ticket(preview))
    else:
        post(client, "prepare", req, 409)
    assert store_state(db)[1:] == (0, 0)


@pytest.mark.parametrize("text,expected", [
    ("确认退款上限为100元对吧", 409), ("确认退款上限为100元对吧。", 409),
    ("确认退款上限为100元对吧？", 409), ("确认订单后发货。", 409),
    ("反对允许退款。", 409), ("确认反对允许退款。", 409), ("确认订单不允许调整规则。", 409),
    ("确认订单不允许退款。", 200), ("决定会员退款上限为100元。", 200),
])
def test_question_or_rule(setup, monkeypatch, text, expected):
    db, client, _ = setup
    set_turn(db, monkeypatch, text)
    req = draft(db, topic="")
    req["source"]["end_cp"] = len(text.rstrip("。？"))
    post(client, "prepare", req, expected)


@pytest.mark.parametrize("tail", [
    "撤回刚才的答复。", "上述结论作废。", "老客除外。", "新客专享。", "这个决定未通过。",
    "撤回上面的答复。", "这条答复作废。", "刚才回答错了。", "针对老客。", "老客适用。", "审批没有通过。", "只是还需要审批。",
    "决定会员提交101元退款时显示成功。",
    "决定会员提交101元退款时不显示超限。",
])
def test_invalidated_result_is_not_eligible(setup, monkeypatch, tail):
    db, client, _ = setup
    set_turn(db, monkeypatch, "决定会员提交101元退款时显示超限。")
    append_turn(db, tail, speaker="spk_x")
    post(client, "prepare", draft(db), 409)


def test_unicode_interval_and_independent_sentences(setup, monkeypatch):
    db, client, _ = setup
    prefix = "决定🚀e\u0301为首选；"
    text = prefix + "决定退款上限为100元。"
    set_turn(db, monkeypatch, text)
    req = draft(db)
    req["source"]["start_cp"] = len(prefix)
    preview = post(client, "prepare", req)
    assert preview["preview"]["source"]["start_cp"] == len(prefix.encode("utf-16-le")) // 2 - 1
    req["source"]["start_cp"] += 1
    post(client, "prepare", req, 422)
    for bad, end, status in [
        (CASES["a"] + "文" * 601, len(text) - 1, 422),
        ("决定退款" + "文" * 237 + "。", 241, 422),
        ("决定退款上限为100元。" * 2, len("决定退款上限为100元"), 409),
    ]:
        set_turn(db, monkeypatch, bad)
        req = draft(db)
        req["source"]["end_cp"] = end
        post(client, "prepare", req, status)


@pytest.mark.parametrize("uid", ["utt_0", "utt_z"])
def test_simultaneous_qualification_ignores_id_order(setup, uid):
    db, client, _ = setup
    append_turn(db, "仅限会员。", speaker="spk_x", start=20, uid=uid)
    post(client, "prepare", draft(db), 409)
    assert store_state(db)[1:] == (0, 0)


def test_scope_and_same_time(setup, monkeypatch):
    db, client, _ = setup
    set_turn(db, monkeypatch, "决定老客退款上限为100元。")
    append_turn(db, "决定新客退款上限为100元。", start=20, uid="utt_new")
    append_turn(db, "撤回新客退款上限。")
    post(client, "prepare", draft(db))
    append_turn(db, "老客退款上限改为200元。", start=20, uid="utt_tie")
    post(client, "prepare", draft(db), 409)


@pytest.mark.parametrize("first,tail", [
    ("决定退款上限 100 元。", "撤回退款上限。"),
    ("决定退款上限100元。", "退款上限改为200元。"),
    ("决定退款上限100元。", "决定退款上限为200元。"),
    ("决定退款上限为100元。", "撤回退款上限100元。"),
    ("决定退款期限7天。", "撤回退款期限。"),
    ("决定退款费用1,200元。", "退款费用改为200元。"),
    ("决定退款时长3小时。", "决定退款时长为4小时。"),
    *[("决定退款上限为100元。", text) for text in (
        "撤回上述决定。", "适用于会员。", "更正一下，仅限会员。", "补充一下，仅限会员。",
        "但是，仅限会员。", "刚才的决定撤回。",
    )],
])
def test_elliptical_value_and_indirect_qualification(setup, monkeypatch, first, tail):
    db, client, _ = setup
    set_turn(db, monkeypatch, first)
    post(client, "cancel", ticket(post(client, "prepare", draft(db))))
    append_turn(db, tail)
    post(client, "prepare", draft(db), 409)
    assert store_state(db)[1:] == (0, 0)


@pytest.mark.parametrize("withdrawal", [
    "订单不允许退款的决定已撤回。", "撤回确认订单不允许退款的决定。",
])
def test_withdrawn_negative_rule(setup, monkeypatch, withdrawal):
    db, client, _ = setup
    set_turn(db, monkeypatch, "确认订单不允许退款。")
    previous = target(change(client, draft(db)))
    append_turn(db, withdrawal)
    # The original position becomes ineligible even before considering
    # duplicate storage. Check that predicate before repo.validate runs.
    from app.domain.decision_memory.evidence import verify_input
    with repo.snapshot(db) as c:
        selected = {m["id"]: m for m in repo.meetings(c, ["mtg_a"])}
        with pytest.raises(Rejected):
            verify_input(c, selected, draft(db))
    req = draft(db, "a", "withdraw", previous)
    req["source"].update(utterance_id="utt_tail", end_cp=len(withdrawal) - 1)
    assert change(client, req)["outcome"] == "withdrawn"


def test_cross_meeting_order_uses_offset_not_catalogue(setup, monkeypatch):
    db, client, _ = setup
    set_turn(db, monkeypatch, "决定退款上限为100元。", key="b")
    set_turn(db, monkeypatch, "撤回退款上限。")
    with db.write_transaction() as c:
        c.execute("""UPDATE meetings SET started_at='2025-01-02T11:59:59Z',
                     ended_at='2025-01-02T13:00:00Z' WHERE id='mtg_a'""")
        c.execute("UPDATE utterances SET start_ms=1500, end_ms=1800 WHERE id='utt_a'")
    for topic in ("退款", "退款 100元"):
        req = draft(db, "ba", topic=topic)
        req["labels"] = dict(TAGS, metric="上限 100元")
        post(client, "prepare", req, 409)
    # Detached qualifications cannot jump between selected meetings.
    set_turn(db, monkeypatch, "仅限会员。")
    post(client, "prepare", draft(db, "ba"))


def test_history(setup):
    db, client, config = setup
    a = change(client, draft(db))
    b = change(client, draft(db, "ba", "revise", target(a)))
    for keys in ["a", "b"]:
        sel = select(keys)
        assert not post(client, "list", {"selection": sel, "view": "history"})["items"]
        post(client, "detail", {"selection": sel, "decision_id": a["decision_id"], "epoch": "2"}, 404)
        assert post(client, "result", {"selection": sel, "operation_id": a["operation_id"]}) == {
            "status": "unknown"
        }
        post(client, "prepare", {"selection": sel, "action": "forget", "target": target(b)}, 404)
    stale(db)
    sel = select("ba")
    page = post(client, "list", {"selection": sel, "view": "history"})
    assert page["items"][0]["state"] == "stale"
    current = change(
        client, draft(db, "ba", "reconfirm", dict(target(b), state="stale", epoch=page["epoch"]))
    )
    detail = post(
        client, "detail", {"selection": sel, "decision_id": a["decision_id"], "epoch": current["epoch"]}
    )
    assert [r["evidence"]["text"] for r in detail["versions"]] == [None, CASES["b"], CASES["b"]]
    withdrawn = change(client, draft(db, "cab", "withdraw", target(current)))
    assert withdrawn["outcome"] == "withdrawn"
    assert not post(client, "list", {"selection": select("cab"), "view": "current"})["items"]
    query = {"selection": select("cab"), "operation_id": a["operation_id"]}
    with TestClient(create_app(config, candidate=True, capability=CAP), headers=AUTH) as other:
        assert post(other, "result", query)["status"] == "committed"
    revoked = change(client, {"selection": select("cab"), "action": "revoke", "target": target(withdrawn)})
    assert revoked["outcome"] == "revoked"
    cleanup = {"mode": "cleanup", "cleanup_id": secrets.token_hex(16)}
    page = post(client, "list", {"selection": cleanup, "view": "cleanup"})
    (row,) = page["items"]
    assert set(row) == {"item_ref", "state", "labels", "confirmed_at", "state_at"}
    req = {"selection": cleanup, "item_ref": row["item_ref"], "epoch": page["epoch"], "action": "forget"}
    assert change(client, req)["outcome"] == "forgotten"
    assert post(client, "result", query) == {"status": "unknown"}


def test_auth_and_limits(setup):
    db, client, config = setup
    with TestClient(create_app(config, candidate=True, capability=CAP)) as public:
        for op in ["prepare", "list", "detail", "result", "cancel", "commit"]:
            for h, status in [
                ({}, 401),
                ({"X-MC-Token": "bad"}, 401),
                ({"X-MC-Token": TOKEN}, 403),
                ({**AUTH, "X-MC-J4-Capability": "bad"}, 403),
                ({**AUTH, "Origin": "null"}, 403),
            ]:
                r = public.post(ROOT + op, headers=h, content=b"malformed")
                assert r.status_code == status and r.headers["cache-control"] == "no-store"
    assert client.get(ROOT + "list").headers["allow"] == "POST"
    assert client.post(ROOT + "list", content="{}").status_code == 415
    for body, status in [(b'{"view":1,"view":2}', 422), (b"x" * 16385, 413), (b"bad", 422)]:
        assert (
            client.post(ROOT + "list", content=body, headers={"Content-Type": "application/json"}).status_code
            == status
        )
    for limit in [0, 51, False, "1", 2.0]:
        post(client, "list", {"selection": select("a"), "view": "current", "limit": limit}, 422)
    for bad_type in ("applica tion/j son", "application/json;charset=gbk"):
        assert client.post(ROOT + "list", headers={"Content-Type": bad_type}, json={}).status_code == 415
    sentinel = "J4_UNKNOWN_KEY"
    assert sentinel not in json.dumps(post(client, "prepare", {sentinel: "bad"}, 422))
    for value in [
        dict(draft(db), input_digest="0" * 64),
        dict(draft(db), labels=dict(TAGS, object_label="订单")),
    ]:
        post(client, "prepare", value, 409)
    partial = draft(db)
    partial["source"]["start_cp"] = 2
    post(client, "prepare", partial, 422)
    with TestClient(create_app(config, candidate=True), headers=AUTH) as off:
        assert off.post(ROOT + "list", json={}).status_code == 404


def test_single_use(setup):
    db, client, _ = setup
    req = draft(db)
    old = ticket(post(client, "prepare", req))
    new = ticket(post(client, "prepare", req))
    post(client, "commit", old, 410)
    post(client, "commit", dict(new, operation_id=old["operation_id"]), 410)
    post(client, "cancel", new)
    post(client, "commit", new, 410)
    ids = ticket(post(client, "prepare", req))
    with db.write_transaction() as c:
        c.execute("UPDATE meetings SET title='Renamed'")
    post(client, "commit", ids, 409)
    for race in [("cancel", "commit"), ("commit", "commit")]:
        ids = ticket(post(client, "prepare", req))
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda op, ids=ids: client.post(ROOT + op, json=ids), race))
        assert sorted(r.status_code for r in responses) == [200, 410]
        if responses[0].json().get("cancelled") is not True:
            break
    assert len(post(client, "list", {"selection": select("a"), "view": "current"})["items"]) == 1


def test_frame_and_terms():
    frame = b"J4/1 " + CAP.encode() + b"\n"
    for v in (b"", frame[:-1], frame + b"x", frame.upper()):
        assert _pipe_capability(io.BytesIO(v)) is None
    assert _pipe_capability(io.BytesIO(frame)) == CAP
    assert matches({"metric": "ＡＰＩ 超时"}, "api 超时")
    assert not matches({"metric": "OpenAPI"}, "api")


def test_mcp_and_diagnostics_boundary(setup, monkeypatch):
    from app import review_mcp
    from app.mcp.tools import McpToolbox

    db, client, config = setup
    sentinel = "LOCAL_ONLY_J4_TEST"
    box = McpToolbox(config.db_path, enable_action_items=True, action_items_build_enabled=True)
    with db.write_transaction() as c:
        c.execute("""INSERT INTO summaries(meeting_id,content_md,provider,is_mock,created_at,updated_at)
            SELECT id,'退款','synthetic',0,started_at,ended_at FROM meetings WHERE id='mtg_a'""")
    usage = box.get_usage()
    change(client, dict(draft(db), labels=dict(TAGS, metric=sentinel)))
    assert len(box.active_tool_names()) == 8
    assert usage == box.get_usage()
    results = [
        box.get_meeting(meeting_id="mtg_a"),
        box.get_transcript(meeting_id="mtg_a"),
        box.get_summary(meeting_id="mtg_a"),
        box.list_meetings(),
        box.search_meetings(q="退款"),
        box.search_kb(query="退款"),
        box.list_terms(),
        box.get_usage(),
    ]
    server = review_mcp.ReviewMcpServer(config.db_path, enable_review=True)
    monkeypatch.setattr(review_mcp, "_local_preview", lambda *_: True)
    for name in ("prepare_meeting", "trace_requirement"):
        args = {"keyword": "退款", "meeting_ids": "mtg_a"}
        for i in (1, 2):
            reply = server.handle(
                {
                    "jsonrpc": "2.0",
                    "id": i,
                    "method": "prompts/get",
                    "params": {"name": name, "arguments": args},
                }
            )
            results.append(reply)
            body = json.loads(reply["result"]["messages"][0]["content"]["text"].split("\n")[1])
            if i == 1:
                args["preview_id"] = body["preview_id"]
    for endpoint, formats in (
        ("meetings/mtg_a/summary/export", ("md", "docx", "html")),
        ("meetings/mtg_a/transcript/export", ("md", "srt", "vtt", "txt")),
        ("action-items/export", ("md", "csv")),
        ("diagnostics/export", (None,)),
    ):
        for fmt in formats:
            res = client.get("/api/v1/" + endpoint, params={"format": fmt} if fmt else {})
            assert res.status_code == 200, (endpoint, fmt, res.status_code)
            data = io.BytesIO(res.content)
            if zipfile.is_zipfile(data):
                with zipfile.ZipFile(data) as archive:
                    for name in archive.namelist():
                        assert sentinel.encode() not in archive.read(name)
            else:
                assert sentinel.encode() not in res.content
    results.append(client.app.state.error_buffer.snapshot())
    assert sentinel not in str(results)


def test_deadlines_cursor_and_cleanup(setup):
    from app.domain.decision_memory import Rejected
    from app.domain.decision_memory.service import Memory

    db, client, _ = setup
    now = 0
    svc = Memory(db, lambda: now)
    v = ticket(svc.execute("prepare", draft(db)))
    now = 120
    with pytest.raises(Rejected) as failure:
        svc.execute("commit", v)
    assert failure.value.status == 410
    v = ticket(svc.execute("prepare", draft(db)))
    now = 239
    svc.execute("commit", v)
    change(client, draft(db, "x"))
    s = {"mode": "cleanup", "cleanup_id": secrets.token_hex(16)}
    params = {"selection": s, "view": "cleanup", "limit": 1}
    page = svc.execute("list", params)
    more = dict(params, cursor=page["next_cursor"])
    last = svc.execute("list", more)
    assert last["items"][0]["labels"] != page["items"][0]["labels"] or (
        last["items"][0]["item_ref"] != page["items"][0]["item_ref"]
    )
    assert last["next_cursor"] is None
    with pytest.raises(Rejected):
        svc.execute("list", more)
    req = {
        "selection": s,
        "item_ref": page["items"][0]["item_ref"],
        "epoch": page["epoch"],
        "action": "forget",
    }
    now += 120
    with pytest.raises(Rejected):
        svc.execute("prepare", req)
    with pytest.raises(Rejected):
        svc.execute("prepare", dict(req, selection={"mode": "cleanup", "cleanup_id": secrets.token_hex(16)}))


def test_private_errors(setup, monkeypatch):
    _db, client, _ = setup
    sentinel = "J4_PRIVATE_FAILURE"

    def fail(*args):
        raise RuntimeError(sentinel)

    monkeypatch.setattr(repo, "heads", fail)
    reply = post(client, "list", {"selection": select("a"), "view": "history"}, 500)
    assert sentinel not in str((reply, client.app.state.error_buffer.snapshot()))


@pytest.mark.parametrize(
    "tail", ["此决定作废。", "仅限北京。", "但最终没获准。", "已驳回。", "只对北京有效。"]
)
def test_trailing_qualification(setup, tail):
    db, client, _ = setup
    with db.write_transaction() as c:
        c.execute("UPDATE utterances SET text=text||? WHERE id='utt_a'", (tail,))
    post(client, "prepare", draft(db), 409)


def test_reject_subject_change(setup, monkeypatch):
    db, client, _ = setup
    a = change(client, draft(db))
    for text in ("决定订单超时为60秒。", "决定老用户首单退款上限为300元。"):
        monkeypatch.setitem(CASES, "x", text)
        with db.write_transaction() as c:
            c.execute("UPDATE utterances SET text=? WHERE id='utt_x'", (text,))
        post(client, "prepare", draft(db, "xa", "revise", target(a)), 409)


def test_change_scope_and_cleanup_replay(setup):
    db, client, _ = setup
    pair = ticket(post(client, "prepare", draft(db)))
    post(client, "list", {"selection": select("x"), "view": "current"})
    post(client, "commit", pair, 410)
    cleanup = {"mode": "cleanup", "cleanup_id": secrets.token_hex(16)}
    post(client, "list", {"selection": cleanup, "view": "cleanup"})
    post(client, "cancel", {"selection": cleanup})
    post(client, "list", {"selection": cleanup, "view": "cleanup"}, 410)


def test_clock_restart_and_bad_lineage(setup, monkeypatch):
    db, client, _config = setup
    monkeypatch.setattr(repo, "utc_now_iso", lambda: "2026-01-01T00:00:00Z")
    a = change(client, draft(db))
    query = {"selection": select("a"), "operation_id": a["operation_id"]}
    monkeypatch.setattr(repo, "utc_now_iso", lambda: "2026-01-03T00:00:00Z")
    assert post(client, "result", query) == {"status": "unknown"}
    monkeypatch.setattr(repo, "_seen_time", {})
    monkeypatch.setattr(repo, "utc_now_iso", lambda: "2026-01-01T01:00:00Z")
    db.initialize()
    assert post(client, "result", query) == {"status": "unknown"}
    with db.write_transaction() as c:
        c.execute("UPDATE dm_versions SET lineage_digest=?", ("0" * 64,))
    with pytest.raises(RuntimeError):
        db.initialize()


def test_reconfirm_same_position_with_personal_labels(setup):
    db, client, _ = setup
    tags = {"object_label": "商城退款", "metric": "首单上限", "scope": "新用户"}
    current = change(client, dict(draft(db), labels=tags))
    stale(db)
    page = post(client, "list", {"selection": select("a"), "view": "history"})
    t = dict(target(current), state="stale", epoch=page["epoch"])
    assert change(client, draft(db, "a", "reconfirm", t))["revision"] == 2


@pytest.mark.parametrize("tail", ["等待老板签字。", "待领导同意。"])
def test_pending_approval(setup, monkeypatch, tail):
    db, client, _ = setup
    text = CASES["a"][:-1] + "，" + tail
    monkeypatch.setitem(CASES, "a", text)
    with db.write_transaction() as c:
        c.execute("UPDATE utterances SET text=? WHERE id='utt_a'", (text,))
    post(client, "prepare", draft(db), 409)


def test_fifty_rows_and_last_key(setup):
    db, client, _ = setup
    # Same-second updates must not collapse on a timestamp.
    with db.write_transaction() as c:
        for i in range(51):
            u = "utt_row" + str(i)
            c.execute(
                """INSERT INTO utterances
                (id,meeting_id,speaker_id,channel,text,start_ms,end_ms,created_at,dm_instance,dm_revision)
                VALUES(?,'mtg_a','spk_a','loopback',?,20,200,'2025-01-01T12:00:00Z',lower(hex(randomblob(16))),1)""",
                (u, CASES["a"]),
            )
            dataset, epoch = repo.metadata(c)
            repo.commit(
                c,
                operation_id=secrets.token_hex(16),
                dataset_id=dataset,
                epoch=epoch,
                action="confirm",
                target=None,
                labels=TAGS,
                source={"meeting_id": "mtg_a", "utterance_id": u, "start_cp": 0, "end_cp": 16},
            )
    data = {"selection": select("a"), "view": "current", "limit": 50}
    page = post(client, "list", data)
    assert len(page["items"]) == 50
    last = post(client, "list", dict(data, cursor=page["next_cursor"]))
    rows = page["items"] + last["items"]
    assert [int(r["state_seq"]) for r in rows] == list(range(51, 0, -1))
    assert len({r["decision_id"] for r in rows}) == 51
    page = post(client, "list", data)
    stale(db)
    post(client, "list", dict(data, cursor=page["next_cursor"]), 409)


def test_revision_ceiling_keeps_revoke_and_forget_available(setup):
    """A19. Drive every version through prepare/commit, including the last allowed one."""
    db, client, _ = setup
    current = change(client, draft(db))
    selection = select("a")
    for revision in range(2, 34):
        uid = f"utt_revision_{revision}"
        # A fresh conflicting decision alone can no longer supersede its predecessor.
        text = f"新用户首单退款上限改为{100 + revision}元。"
        with db.write_transaction() as conn:
            conn.execute(
                """INSERT INTO utterances
                   (id, meeting_id, speaker_id, channel, text, start_ms, end_ms,
                    created_at, dm_instance, dm_revision)
                   VALUES (?, 'mtg_a', 'spk_a', 'loopback', ?, ?, ?,
                           '2025-01-01T12:00:00Z', lower(hex(randomblob(16))), 1)""",
                (uid, text, revision * 1000, revision * 1000 + 100),
            )
        request = draft(db, "a", "revise", target(current))
        request["source"].update(utterance_id=uid, end_cp=len(text) - 1)
        if revision == 33:
            error = post(client, "prepare", request, 409)["error"]
            assert error["details"] == {"reason": "limit_reached"}
        else:
            current = change(client, request)
            assert current["revision"] == revision
    detail = post(
        client,
        "detail",
        {"selection": selection, "decision_id": current["decision_id"], "epoch": current["epoch"]},
    )
    assert [v["revision"] for v in detail["versions"]] == list(range(1, 33))
    assert [v["state"] for v in detail["versions"]] == ["superseded"] * 31 + ["current"]
    revoked = change(client, {"selection": selection, "action": "revoke", "target": target(current)})
    assert revoked["outcome"] == "revoked" and revoked["revision"] == 32
    deleted = change(client, {"selection": selection, "action": "forget", "target": target(revoked)})
    assert deleted["outcome"] == "forgotten"
    assert post(client, "list", {"selection": selection, "view": "history"})["items"] == []
    with repo.snapshot(db) as conn:
        assert not repo.chain(conn, current["decision_id"])
        assert not repo.receipt(conn, revoked["operation_id"])
        assert len(repo.utterances(conn, "mtg_a")) == 33


@pytest.fixture
def statement_counts(setup, monkeypatch):
    """Observe the server's own connections, excluding fixture setup and the competing writer."""
    _, client, _ = setup
    database = client.app.state.database
    connect = database._connect
    counts = {"connections": 0, "writes": 0}

    def trace(statement):
        if statement.strip().upper().startswith("BEGIN IMMEDIATE"):
            counts["writes"] += 1

    def observed_connect(*, explicit=False):
        counts["connections"] += 1
        conn = connect(explicit=explicit)
        conn.set_trace_callback(trace)
        return conn

    monkeypatch.setattr(database, "_connect", observed_connect)
    return counts


def test_busy_writer_consumes_ticket_without_automatic_retry(setup, statement_counts):
    """A21/22. A second real SQLite connection holds the lock through the entire timeout."""
    db, client, _ = setup
    pair = ticket(post(client, "prepare", draft(db)))
    with db.write_transaction() as conn:
        before = repo.metadata(conn)
        failure = post(client, "commit", pair, 503)
        assert failure["error"]["code"] == "MEMORY_UNAVAILABLE"
    assert statement_counts["writes"] == 1
    post(client, "commit", pair, 410)
    assert statement_counts["writes"] == 1
    with repo.snapshot(db) as conn:
        assert repo.metadata(conn) == before
        assert not repo.receipt(conn, pair["operation_id"])
        assert not list(repo.heads(conn, ["mtg_a"]))
    assert change(client, draft(db))["revision"] == 1


def test_selection_ceiling_rejects_ninth_before_lookup(setup, statement_counts):
    from j4_server import insert

    db, client, _ = setup
    with db.write_transaction() as conn:
        for day, key in enumerate("defgh", 5):
            insert(conn, key, day, CASES["a"])
    selection = select("habcdefg")
    page = post(client, "list", {"selection": selection, "view": "current", "limit": 1})
    assert page["items"] == []
    opened = statement_counts["connections"]
    assert opened > 0
    post(client, "list", {"selection": select("habcdefgx"), "view": "current", "limit": 1}, 422)
    assert statement_counts["connections"] == opened
