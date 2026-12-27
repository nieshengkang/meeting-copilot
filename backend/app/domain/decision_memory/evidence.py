"""Evidence is read from one storage snapshot, never from renderer text."""

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import groupby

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
            re.search(r"(?:确认|确定)一下|(?:对吧|是吧|对吗|行吗|对不对|是不是|好不好|行不行|[吗呢么])(?=,|$)", context)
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
    require(0 <= a < b <= len(text) <= 600 and b - a <= 240 and text[a:b].strip(), status=422)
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
    require(_claim(part) is not None)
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


def verify_input(c, meetings, request, previous=None):
    source = request["source"]
    require(source["meeting_id"] == request["selection"]["meeting_ids"][0])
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
    _verify_timeline(material, request, previous)
    return digest(instances)


_DECISION = re.compile(
    r"^(?:我们|大家|会议|团队|项目组|本次会议|本次|现在|今天|这次|本次评审|经讨论|经过讨论)?"
    r"(?:最终|一致|正式|已经|已|明确){0,3}(?:决定了?|决议|拍板|确定|确认|结论|敲定|定案|定稿|达成一致|定了|批准|通过)[:,]*"
)
_CHANGE = re.compile(
    r"更改为|调整为|变更为|修改为|改为|改成|改用|改到|调整到|修订为|变为|更新为|缩短至|延长至"
)
_WITHDRAW = r"(?:撤回|撤销|取消|收回|废止|废除|作废)"
_RETRACT = re.compile(
    r"^(?:我们|我|现在|正式|已经|已|刚刚|刚才){0,3}" + _WITHDRAW + r"了?[:,]*(.+)$"
    r"|^(.+?)(?:已经|已|正式)?被?" + _WITHDRAW + r"了?$"
)
_ASSIGN = re.compile(
    r"^(.+?)(?:确定为|决定为|约定为|设定为|设置为|统一为|定为|设为|定在|选用|采用|使用|就用|就按|为|是|:)(.+)$"
)
_AMOUNT = re.compile(
    r"^(.+?(?:上限|下限|期限|阈值|时限|费用|额度|金额|次数|数量|价格|时长|超时))"
    r"((?:[+-]?\d+(?:,\d{3})*(?:\.\d+)?|[零一二两三四五六七八九十百千万]+)"
    r"(?:(?:个)?(?:工作日|自然日|小时|分钟|毫秒|天|秒|周|年|月)|日|万元|元|%|折|次|条|份|张|件|笔|人|个|页|字|kb|mb|gb|ms|s))$"
)
_POINTER = r"(?:这个|那个|这条|那条|这项|该|此|上述|以上|上面的|上次|之前的|刚才的|刚刚的|前面的)?(?:决定|方案|说法|答复|回答|结论)?"
_DETACHED = re.compile(
    r"^(?:(?:但是?|不过|其实|然而|另外|我|更正一下|补充一下),?){0,3}"
    r"(?:仅|只(?:限|对|面向|适用)|限于|限在|适用于|不适用|除了|除外|不包括|不含|前提是|另需|"
    r"(?:刚才|刚刚|前面)?我?(?:口误|说错)|对吧|是吧|对吗|对不对|"
    r"适用|针对|面向|只是还需|还需(?:要)?审批|.{1,24}(?:除外|专享|例外|适用)$|"
    r"(?:审批|申请|审核|方案)(?:没有|没|尚未|未)(?:通过|获批|批准)$|"
    r"(?:刚才|刚刚|之前)?我?(?:回答|答复|说|答)错了?$|"
    + _POINTER + r"(?:未通过|未生效|不生效|不执行|待确认|失效)$|"
    + _POINTER + r"(?:已|被)?" + _WITHDRAW + _POINTER + r"了?(?:,|$))"
)
_OBJECTION = re.compile(
    r"还没|未能|没有人|未经|并非|并不|并没有|不同意|不赞成|不代表|否认|反对|禁止|不能|不要|不允许|没打算|不应该|请勿"
)
_NEGATIVE_RULE = re.compile(r"不允许(?=退款|退货|导出|下载|上传|转出|转入|撤单|修改|提交|支付|删除)")
_DISPUTED = re.compile(
    r"[?？]|建议|提议|待定|未批|尚未|没获|未获|未通过|不通过|假如|如果|是否|可能|待确认|暂定|否决|例如|"
    r"请确认|想确认|反对|不同意|口误|说错|不生效|不执行|不算数|无效|未定|(?:不|未|没|别)(?:决定|确认|撤|改|调整)"
)
_SCOPE = re.compile(
    r"(?:\(([^()]+)\)|,?((?:仅限|只限|仅适用|只适用|仅对|只对|仅面向|只面向|限于|适用于).+))$"
)


@dataclass(frozen=True)
class _Claim:
    subject: str
    kind: str
    value: str | None = None
    old: str | None = None
    targets_change: bool = False


def _normalize(text):
    return "".join(unicodedata.normalize("NFKC", text).split()).casefold()


def _claim(text):
    """Parse one explicit assertion. Keep the audience and metric in its key."""
    text = _normalize(text)
    if not text or _DISPUTED.search(text) or verification_only(text):
        return None
    body = _DECISION.sub("", text)
    scope = ""
    suffix = _SCOPE.search(body)
    if suffix and suffix.start():
        body = body[:suffix.start()]
        scope = "(" + (suffix[1] or suffix[2]) + ")"
    # A compound statement is not one independently attributable quote.
    if re.search(r",(?!\d{3}(?!\d))", body):
        return None
    withdrawal = _RETRACT.fullmatch(body)
    # A withdrawal may quote the negative rule it ends. Preserve its polarity
    # for matching while excluding objections to the decision itself.
    is_rule = (withdrawal or _DECISION.match(text)) and not _CHANGE.search(text)
    checked = _NEGATIVE_RULE.sub("", text) if is_rule else text
    if _OBJECTION.search(checked) or _DETACHED.match(text):
        return None
    if withdrawal:
        body = withdrawal[1] or withdrawal[2]
        body = re.sub(r"^(?:上次|之前|原来|刚才|刚刚)?(?:关于|的)?", "", body)
        body = _DECISION.sub("", re.sub(r"的(?:决定|决议|结论)$", "", body))
    body = re.sub(r"^(?:将|把)", "", body)
    change = _CHANGE.search(body)
    kind = "withdrawn" if withdrawal else "changed" if change else "decided"
    if change:
        head = re.sub(r"(?:已|已经|正式|统一|现在|最终)$", "", body[:change.start()])
        old = re.fullmatch("(.+?)(?:从|由)(.+)", head)
        value = body[change.end():]
        if head and value:
            return _Claim(
                (old[1] if old else head) + scope, kind, value, old[2] if old else None, bool(withdrawal)
            )
        return None
    explicit = re.fullmatch(r"(.+?)(?:已经|已|正式|最终|一致)?(?:确定|决定|确认|拍板|敲定)(?:为|是|使用|采用|选用|用|:)(.+)", body)
    if not (withdrawal or _DECISION.match(text) or explicit or re.search("定为|定在|就用|就按|统一为", body)):
        return None
    result = re.fullmatch(r"(.+?(?:时|后)),?(不再|不|未)?(显示|提示|返回|弹出)(.+)", body)
    if result and not explicit:
        return _Claim(result[1] + result[3] + scope, kind, (result[2] or "") + result[4])
    polar = re.fullmatch(r"(.+?)(不?)(包含|包括|允许|支持|展示|显示|计入|接入)(.+)", body)
    if polar and not explicit:
        return _Claim(polar[1] + "是否" + polar[3] + polar[4] + scope, kind, "否" if polar[2] else "是")
    parts = explicit or _ASSIGN.fullmatch(body) or _AMOUNT.fullmatch(body)
    return _Claim(parts[1] + scope, kind, parts[2]) if parts else _Claim(body + scope, kind)


def _position(row):
    return tuple(row[k] for k in ("meeting_id", "utterance_id", "start_cp", "end_cp"))


def _events(material):
    """Use original code points for identity, absolute times for order, never page order."""
    for mid, started, _, rows in material:
        start = datetime.strptime(started, "%Y-%m-%dT%H:%M:%SZ")
        # Adjacent qualifications are local to one meeting. A tied turn
        # cannot be ordered by ID, even if the digest orders turns that way.
        next_restricted = False
        for ms, tied in groupby(reversed(rows), key=lambda row: row[1]):
            turns = []
            for uid, _, _, _, _, text in tied:
                parts = []
                for match in re.finditer(r"[^。；;！!？?\r\n]+[?？]?", text):
                    quote = match[0].strip()
                    if quote:
                        a = match.start() + len(match[0]) - len(match[0].lstrip())
                        parts.append(((mid, uid, a, a + len(quote)), quote))
                if parts:
                    turns.append(parts)
            if not turns:
                continue
            caveat = any(_DETACHED.match(_normalize(turn[0][1]).rstrip("?")) for turn in turns)
            for turn in turns:
                restricted = next_restricted
                for pos, quote in reversed(turn):
                    yield start + timedelta(milliseconds=ms), pos, quote, restricted or (len(turns) > 1 and caveat)
                    restricted = bool(_DETACHED.match(_normalize(quote).rstrip("?")))
            next_restricted = caveat


def _verify_timeline(material, request, previous):
    """Resolve the requested subject against *all* selected turns before applying topic."""
    source = _position(request["source"])
    prior = _position(previous) if previous else None
    events = sorted(_events(material), key=lambda event: (event[0], event[1]))
    selected = [quote for _, pos, quote, _ in events if pos == source]
    require(len(selected) == 1)
    claim = _claim(selected[0])
    require(claim and claim.subject and (claim.kind == "withdrawn") == (request["action"] == "withdraw"))
    active = {}
    last = last_turn = predecessor = None
    for when, pos, quote, restricted in events:
        item = _claim(quote)
        if not item:
            # Never ignore a compound change/withdrawal involving this subject.
            text = _normalize(quote)
            if claim.subject in text and not _DISPUTED.search(text) and not verification_only(text):
                require(not (_CHANGE.search(text) or re.search(_WITHDRAW, text) or _DECISION.match(text)))
            continue
        if item.subject != claim.subject:
            continue
        # Different turns tied at the same moment have no reliable predecessor.
        require(not last or last != when or last_turn == pos[:2])
        last, last_turn = when, pos[:2]
        require(not restricted)
        old = None
        if item.kind != "decided":
            old = item.value if item.kind == "withdrawn" else item.old
            if old is None:
                require(len(active) == 1)
                old = next(iter(active))
            require(old in active and len(active[old]) == 1)
            before, prior_kind, prior_value = active.pop(old)[0]
            if item.targets_change:
                require(prior_kind == "changed" and (item.old is None or item.old == prior_value))
            if pos == source:
                predecessor = before
            if item.kind == "withdrawn":
                continue
            require(old != item.value)
        active.setdefault(item.value, []).append((pos, item.kind, old))
    if claim.kind == "withdrawn":
        require(prior and predecessor == prior)
    else:
        require(len(active) == 1 and any(p == source for p, _, _ in active.get(claim.value, ())))
        if prior and source != prior:
            require(predecessor == prior)
    require(matches({"quote": selected[0]}, request["selection"]["topic"]))


def subject(item):
    text = item["text"][item["start_cp"] : item["end_cp"]]
    claim = _claim(text)
    return claim.subject if claim else None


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
