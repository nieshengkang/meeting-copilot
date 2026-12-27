"""Evidence is read from one storage snapshot, never from renderer text."""

import hashlib
import json
import re
import unicodedata
from datetime import UTC, datetime

from app.storage import decision_memory_repo as repo

from . import require


def labels(row):
    return {k: row[k] for k in ("object_label", "metric", "scope")}


def matches(tags, topic):
    norm = lambda s: unicodedata.normalize("NFKC", s).casefold()
    haystack = norm(" ".join(tags.values()))
    for term in norm(topic).split():
        left = r"(?<![a-z0-9_])" if re.match("[a-z0-9_]", term) else ""
        right = r"(?![a-z0-9_])" if re.search("[a-z0-9_]$", term) else ""
        if not re.search(left + re.escape(term) + right, haystack):
            return False
    return True


def selected(c, selection, strict=False):
    ids = selection["meeting_ids"]
    meetings = repo.meetings(c, ids)
    require([m["id"] for m in meetings] == ids, status=404)
    primary = None
    for i, m in enumerate(meetings):
        require(m["source_mode"] == "live" and m["status"] == "ended")
        try:
            start, end = (datetime.strptime(m[k], "%Y-%m-%dT%H:%M:%SZ") for k in ("started_at", "ended_at"))
            require(
                start <= end <= datetime.now(UTC).replace(tzinfo=None)
                and (primary is None or start < primary)
            )
            if not i:
                primary = start
        except (ValueError, TypeError):
            require(False)
        if strict:
            require(repo.eligible_meeting(m))
    return {m["id"]: m for m in meetings}


def visible(c, selection, decision_id):
    versions = repo.chain(c, decision_id)
    require(
        versions
        and all(v["meeting_id"] in selection["meeting_ids"] for v in versions)
        and matches(labels(versions[-1]), selection["topic"]),
        status=404,
    )
    require(
        1 <= len(versions) <= 32
        and all(
            v["revision"] == i
            and labels(v) == labels(versions[-1])
            and (i == len(versions) or v["state"] == "superseded")
            for i, v in enumerate(versions, 1)
        ),
        "unavailable",
    )
    if versions[-1]["state"] == "current":
        require(repo.valid_head(c, versions), "stale_source")
    return versions


def summary(row, *, archive=False):
    result = {k: row[k] for k in ("decision_id", "revision", "action", "state", "confirmed_at", "state_at")}
    if archive and row["state"] == "superseded":
        result["state"] = "archived"
    return dict(result, labels=labels(row), state_seq=str(row["state_seq"]))


def evidence(c, meetings, source, *, preview=False):
    pos = {k: source[k] for k in ("meeting_id", "utterance_id", "start_cp", "end_cp")}
    m = meetings[pos["meeting_id"]]
    u = repo.evidence(c, m["id"], pos["utterance_id"])
    require(u, "stale_source")
    valid = "revision" not in source or repo.valid_evidence(c, source)
    result = dict(pos, start_ms=u["start_ms"], valid=valid, text=u["text"] if valid else None)
    if preview:
        result.update(
            title=m["title"] if valid else None,
            started_at=m["started_at"] if valid else None,
            speaker_name=u["speaker_name"] if valid else None,
        )
    return result


def verification_only(text):
    """Mirror decisionPhrases.ts for requests and confirmation workflow steps."""
    for clause in re.split(r"[。;!?]", "".join(unicodedata.normalize("NFKC", text).split())):
        context = clause.rstrip(".,")
        if (
            re.search(r"(?:确认|确定)一下", context)
            or re.search(
                r"(?:多少(?:元|人|次|天|个|小时|分钟|秒|条|笔|件|页|%)?|几(?:次|天|点|号|人|个|小时|分钟|秒|条|笔|件|页))"
                r"[啊呀呢吧哈]?(?=,|$)", context,
            )
            or re.search(
                r"(?:确认|确定)下(?!周|月|年|季|午|旬|半年|星期|礼拜|次|一|个|单|载|架|线|限|游|拉|调)"
                r"(?:[^,。;!?]{0,32}(?:时间|日期|期限|时限|周期|范围|条件|规则|额度|金额|上限|下限|要求|"
                r"方案|流程|状态|数量|次数|价格|费用|参数|配置|版本|负责人|进度))?[吧哈呀啊]?(?=,|$)",
                context,
            )
            or re.match(
                r"[嗯呃哦啊,]*(?:我们|大家|团队|项目组)?确认(?:订单|收货|支付|付款|到账|退款|发货|签收|提交)?"
                r"(?:成功|完成)?(?:之|以)?后,?(?:再|才|就|自动|立即|系统|发|通知|推送|生成|执行|触发|"
                r"处理|更新|创建|提交|扣款|退款|结算|跳转)",
                context,
            )
        ):
            return True
    return False


def segment(text, source, action):
    a, b = source["start_cp"], source["end_cp"]
    require(b <= len(text) <= 600 and text[a:b].strip(), status=422)
    require(not re.search(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", text), status=422)
    # In addition to Intl.Segmenter on desktop, only complete clauses may cross this boundary.
    delimiters = "。；;！!？?"
    require(
        (not text[:a].strip() or text[:a].rstrip()[-1] in delimiters)
        and (not text[b:].strip() or text[b:].lstrip()[0] in delimiters or text[b - 1] in delimiters)
        and not unicodedata.category(text[a]).startswith("M"),
        status=422,
    )
    part = text[a:b].strip().rstrip(delimiters)
    for rest in re.split(r"[。；;！!？?]", text[:a] + "。" + text[b:]):
        rest = rest.strip()
        if rest:
            require(not re.match("但|不过|其实|然而|只|仅|除|限|前提|另需|上述|此|该|这|那", rest))
            require(_DECISION.match(rest) or _CHANGE.search(rest))
            require(not re.search("驳回|作废|撤回|取消|不生效|无效|未获|没获|口误|说错", rest))
    require(text.count(part) == 1 and not any(x in part for x in delimiters))
    # A request to verify a statement is not a confirmation, even if a
    # subsequent clause in the same utterance starts with a decision marker.
    require(not verification_only(text))
    require(
        not re.search(
            r"建议|提议|待定|未批|未获批|未通过|不通过|假如|如果|是否|可能|待确认|暂定|尚未|否决|例如|[?？]",
            text,
        )
    )
    require(not re.search(r"[待等需须][^。；;]*?(?:批准|同意|签字|审核|审批|核准|拍板|通过)", text))
    withdrawal = re.search(r"撤回|撤销|取消|收回|废止|废除|作废", part)
    if action == "withdraw":
        require(
            withdrawal
            and not re.fullmatch(r"(?:正式)?(?:撤回|撤销|取消)(?:这个|上次|之前的)?(?:决定|方案)?", part)
        )
    else:
        require(
            not withdrawal
            and re.search(
                r"决定|决议|拍板|确定|确认|结论|敲定|定案|定稿|达成一致|定了|改为|改成|调整为|变更为|批准|通过|定为",
                part,
            )
        )


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def verify_input(c, meetings, request):
    source = request["source"]
    count = units = 0
    material, instances = [], []
    found = False
    for m in meetings.values():
        rows = []
        for u in repo.utterances(c, m["id"]):
            count += 1
            units += len(u["text"].encode("utf-16-le")) // 2
            require(count <= 6000 and units <= 240000, "limit_reached")
            require(repo.eligible_utterance(m, u))
            if (m["id"], u["id"]) == (source["meeting_id"], source["utterance_id"]):
                segment(u["text"], source, request["action"])
                found = True
            rows.append([u[k] for k in ("id", "start_ms", "end_ms", "speaker_id", "channel", "text")])
            instances.append([u["dm_instance"], u["dm_revision"], u["speaker_name"]])
        material.append([m["id"], m["started_at"], m["ended_at"], rows])
    require(
        found and digest([request["selection"]["topic"], material]) == request["input_digest"], "stale_source"
    )
    return digest(instances)


_DECISION = re.compile(
    r"^(?:我们|大家|会议|团队|项目组|本次会议|本次|现在|今天|这次|本次评审|经讨论|经过讨论)?"
    r"(?:最终|一致|正式|已经|已|明确){0,3}(?:决定了?|决议|拍板|确定|确认|结论|敲定|定案|定稿|达成一致|定了|批准|通过)[:,]*"
)
_CHANGE = re.compile(
    r"更改为|调整为|变更为|修改为|改为|改成|改用|改到|调整到|修订为|变为|更新为|缩短至|延长至"
)
_WITHDRAW = r"(?:撤回|撤销|取消|收回|废止|废除|作废)"


def subject(item):
    text = item["text"][item["start_cp"] : item["end_cp"]]
    part = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).casefold().rstrip("。!;")
    part = _DECISION.sub("", part)
    part = re.sub(r"^(?:我们|我|现在|正式|已经|已|刚刚|刚才)*" + _WITHDRAW + r"了?[:,]*", "", part)
    part = re.sub(r"(?:已经|已|正式)?被?" + _WITHDRAW + r"了?$", "", part)
    part = re.sub(r"^(?:将|把)", "", part)
    first = _CHANGE.split(part, maxsplit=1)[0]
    if first != part:
        first = re.split("从|由", first, maxsplit=1)[0]
    return re.split(
        "确定为|决定为|约定为|设定为|设置为|统一为|定为|设为|定在|选用|采用|使用|就用|就按|为|是|:",
        first,
        maxsplit=1,
    )[0]


def require_same_subject(before, after, tags):
    new = subject(after)
    require(new, "unavailable")
    if not before["valid"] and all(
        before[k] == after[k] for k in ("meeting_id", "utterance_id", "start_cp", "end_cp")
    ):
        # validate() separately checks the immutable instance and temporal order.
        return
    if before["valid"]:
        require(new == subject(before), "unavailable")
    else:
        # A different position cannot depend on previously invalidated text.
        require(all(matches({"subject": new}, term) for term in tags.values()), "unavailable")
