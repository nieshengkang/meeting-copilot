"""Join sealed A17 observations to subsequent A18 judgments. Never generate a run here."""
import json

from freeze import CANDIDATE
from wire import ROWS, fields, ident, integer, require, sha

# The order is fixed by the candidate artifact. Missing an entire panel, even an
# empty one, cannot turn an interrupted run into a complete empty observation.
PANELS = (
    ("需求对照", "需求变更", "change"),
    ("需求对照", "业务规则缺口", "gap"),
    ("需求对照", "风险与追问", "risk"),
    ("决策追踪", "未决问题", "high"),
    ("决策追踪", "疑似答复", "possible"),
    ("决策追踪", "其他问句", "other"),
    ("决策追踪", "决策时间线", "timeline"),
    ("决策追踪", "问题与答复", "resolved"),
    ("研发与测试", "规则缺口", "repeat"),
    ("研发与测试", "检查建议", "check impact"),
    ("研发与测试", "可判定用例", "case"),
    ("会前准备", "会前提纲", "brief"),
    ("会前准备", "需要带到下一次会议的问题", "repeat"),
    ("会前准备", "疑似答复", "repeat"),
    ("会前准备", "其他问句", "repeat"),
)
SCOPE = ("object", "scope", "purpose", "lifecycle")
QUESTION = dict(high=("pending", "possible"), possible=("possible",),
                other=("ordinary", "not_question"), resolved=("answered",),
                timeline=("answered",))
CRITERIA = ("precondition", "operation", "expected", "evidence")
REASONS = (None, "ambiguous", "stale", "missing", "mismatch")


def _list(xs, maximum=ROWS):
    require(type(xs) is list and len(xs) <= maximum)
    return xs


def _coord(p):
    return p["source"], p["version"], p["start"], p["end"]


def _sources(data):
    sources = {}
    for family, members in (("meetings", "rows"), ("documents", "chunks")):
        for item in data[family]:
            for part in item[members]:
                ref = ident(part["id"])
                require(ref not in sources, "CONFLICT")
                sources[ref] = item.get("version"), len(part["text"])
    return sources


def _read(p, sources, document=False):
    fields(p, "source version start end")
    key = ident(p["source"])
    require(key in sources, "CONFLICT")
    version, length = sources[key]
    require(version == p["version"] and (not document or version is not None), "CONFLICT")
    require(integer(p["start"]) < integer(p["end"]) <= length, "CONFLICT")
    return key


def _row(row, i, panel, ordinal, sources):
    fields(row, "id tab section ordinal kind visible direct reason positions links references",
           "event status")
    tab, section, kinds = panel
    require(row["id"] == "R" + str(i) and integer(row["ordinal"], 1) == ordinal
            and row["tab"] == tab and row["section"] == section
            and row["kind"] in kinds.split() and row["visible"] is True, "CONFLICT")
    require(("event" in row) == ("status" in row))
    if "event" in row:
        require(row["event"] in ("proposed", "decided", "changed", "withdrawn", "pending",
                                 "resolved", "question"))
        require(row["status"] in (None, "current", "superseded", "withdrawn", "uncertain", "closed"))
    refs = _list(row["references"])
    require(all(ident(k) in sources for k in refs))
    hits = [_read(p, sources) for p in _list(row["positions"])]
    require(row["reason"] in REASONS and all(k in refs for k in hits))
    if row["reason"] is None:
        require(refs and list(dict.fromkeys(hits)) == refs, "INCOMPLETE")
    require(type(row["direct"]) is bool)
    links = _list(row["links"], 3 + int(row["direct"]))
    require(not links or row["kind"] == "change")
    require(not row["direct"] or links, "INCOMPLETE")
    for j, link in enumerate(links, 1):
        fields(link, "rank direct reason positions")
        require(integer(link["rank"], 1) == j and link["direct"] is (j == 1 and row["direct"]))
        require(link["reason"] in REASONS)
        parts = _list(link["positions"])
        require(bool(parts) == (link["reason"] is None), "CONFLICT")
        doc_refs = [_read(p, sources, True) for p in parts]
        if link["direct"] and parts:
            require(list(dict.fromkeys(doc_refs)) == [k for k in refs if sources[k][0] is not None],
                    "CONFLICT")
            for part in parts:
                require(any(p["source"] == part["source"] and p["start"] <= part["start"]
                            and part["end"] <= p["end"] for p in row["positions"]), "CONFLICT")


def _audit(o):
    proof = o["totals"].get("audit")
    before = o["before_merge"]
    if proof is None:
        require(before is None and "audit" not in o["totals"], "CONFLICT")
        return
    fields(proof, "before_merge after_merge testable equivalent difference")
    eq = proof["equivalent"]
    require(eq is None or type(eq) is bool)
    if eq is not True:
        require(before is None and all(proof[k] is None for k in ("before_merge", "after_merge", "testable")))
        require(proof["difference"] in (("report", "display") if eq is False
                                        else ("incomplete", "worker", "probe")))
        return
    counts = [integer(proof[k]) for k in ("before_merge", "after_merge", "testable")]
    drafts = sum(r["kind"] in ("check", "case") for r in o["rows"])
    require(proof["difference"] is None and integer(before) == counts[0] >= drafts == counts[1]
            and counts[2] == sum(r["kind"] == "case" for r in o["rows"]), "CONFLICT")


def validate_observation(snapshot, raw):
    """Validate one O before revealing G. Snapshot may be S selection or renderer packet."""
    fields(raw, "observation snapshot_ref build_ref track state rows totals before_merge exception_code")
    ident(raw["observation"])
    require(raw["snapshot_ref"] == ident(snapshot["snapshot_ref"]) and raw["build_ref"] == CANDIDATE
            and raw["track"] == "synthetic", "CONFLICT")
    sources = _sources(snapshot["input"] if "input" in snapshot else snapshot["snapshot"])
    require(raw["state"] in ("ok", "missing", "timeout", "error", "no_evidence", "undetermined"))
    complete = raw["state"] == "ok"
    require(not complete or raw["exception_code"] is None)
    if raw["exception_code"] is not None:
        ident(raw["exception_code"])
    totals = fields(raw["totals"], "panels", "audit")
    panels = _list(totals["panels"], len(PANELS))
    require(not complete or len(panels) == len(PANELS), "INCOMPLETE")
    rows = _list(raw["rows"])
    require(not rows or raw["state"] != "missing", "CONFLICT")
    offset = 0
    for n, panel in enumerate(panels):
        fields(panel, "tab section count")
        require((panel["tab"], panel["section"]) == PANELS[n][:2], "CONFLICT")
        count = integer(panel["count"])
        require(count <= ROWS)
        if complete or n + 1 < len(panels):
            require(offset + count <= len(rows), "INCOMPLETE")
        for j, row in enumerate(rows[offset:offset+count], 1):
            _row(row, offset+j, PANELS[n], j, sources)
        offset += count
    require(len(rows) <= offset, "CONFLICT")
    _audit(raw)


def _claims(row, claims, ref, positions, index):
    # Refine one actually opened speech only. Neither a failed opening nor
    # an unclicked document may be filled by the reviewer.
    opened = [] if row["reason"] else [p for p in row["positions"] if p["version"] is None]
    require(len(_list(claims)) == len(opened), "CONFLICT")
    result = []
    for i, (key, read) in enumerate(zip(claims, opened)):
        if key is None:
            result.append(index.get((ref, *_coord(read))))
            continue
        point = positions.get(ident(key))
        require(point and point["snapshot_ref"] == ref and point["version"] is None, "CONFLICT")
        containing = [j for j, p in enumerate(opened) if p["source"] == point["source"]
                      and p["start"] <= point["start"] and point["end"] <= p["end"]]
        require(containing == [i], "CONFLICT")
        result.append(key)
    return result


def _project(o, row, q, g, index, answers, owner, seen):
    fields(q, "observation row target ownership decision reason positions components")
    ref, target, ui = o["snapshot_ref"], q["target"], row["kind"]
    require(q["observation"] == o["observation"] and q["row"] == row["id"], "CONFLICT")
    ident(q["reason"])
    replay = owner != ref
    if target is None:
        require(q["decision"] in ("extra", "undetermined"))
    else:
        require(g["owners"].get(ident(target)) == owner, "CONFLICT")
        require(q["decision"] == ("duplicate" if target in seen else "match"), "CONFLICT")
        seen.add(target)
    ownership = "replay" if replay else ("primary" if q["decision"] == "match" else q["decision"])
    require(q["ownership"] == ownership, "CONFLICT")
    draft = ui in ("case", "check")
    decision = ui == "timeline" and row.get("status") != "closed"
    kind = ("case" if draft else "decision" if decision else "question" if ui in QUESTION
            else "clause" if ui == "change" else "other")
    extras = dict(case="criteria expected", question="reply_evidence", clause="cross_object",
                  decision="chain action confirmed", other="")
    comp = dict(fields(q["components"], " ".join(SCOPE)+" status unsupported_quote "+extras[kind]))
    require(type(comp["unsupported_quote"]) is bool)
    if target is not None:
        require(answers[target]["kind"] == kind, "CONFLICT")
    for k in SCOPE:
        if target is not None or comp[k] is not None:
            ident(comp[k])
    evidence = _claims(row, q["positions"], ref, g["locations"], index)
    if kind == "question":
        require(comp["status"] in QUESTION[ui])
        reply = _list(comp["reply_evidence"])
        require(all(ident(k) in evidence for k in reply) and len(set(reply)) == len(reply))
        evidence = [k for k in evidence if k not in reply]
        comp["high"] = ui == "high"
    elif kind == "clause":
        flags = _list(comp.pop("cross_object"))
        require(len(flags) == len(row["links"]) and all(type(x) is bool for x in flags))
        comp["links"] = [dict(direct=link["direct"], reason=link["reason"], cross_object=flag,
                              evidence=[index.get((ref, *_coord(p))) for p in link["positions"]])
                         for link, flag in zip(row["links"], flags)]
    elif kind == "case":
        require(comp["status"] == ("testable" if ui == "case" else "incomplete"))
        require(all(type(v) is bool for v in fields(comp["criteria"], CRITERIA).values()))
    elif kind == "decision" and row.get("status") is not None:
        require(comp["status"] == row["status"], "CONFLICT")
    return dict(id=row["id"], kind=kind, target=target, evidence=evidence, **comp)


def normalize(s, g, raw, marks):
    # G uses the frozen logical snapshot digest. Wire receipts independently
    # bind original byte order. A source with equal positions is not sufficient.
    logical = json.dumps(s, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    require(g["s_ref"] == sha(logical.encode()), "CONFLICT")
    selected = [r for r in s["selections"] if r["partition"] == "holdout"]
    expected = [i["snapshot_ref"] for i in g["inventory"]]
    require([r["snapshot_ref"] for r in selected] == expected and
            len(_list(raw)) == len(expected), "INCOMPLETE")
    index = {(p["snapshot_ref"], *_coord(p)): key for key, p in g["locations"].items()}
    require(len(index) == len(g["locations"]), "CONFLICT")
    answers = {e["target"]: e for e in g["events"]}
    require(type(marks) is list)
    offset, result, receipts = 0, [], set()
    for snapshot, inventory, o in zip(selected, g["inventory"], raw):
        validate_observation(snapshot, o)
        require(o["observation"] not in receipts and inventory["replay_of"] == snapshot["replay_of"],
                "CONFLICT")
        receipts.add(o["observation"])
        ref = o["snapshot_ref"]
        rows, seen = [], set()
        for row in o["rows"]:
            require(offset < len(marks), "INCOMPLETE")
            rows.append(_project(o, row, marks[offset], g, index, answers,
                                 inventory["replay_of"] or ref, seen))
            offset += 1
        item = dict(snapshot_ref=ref, state=o["state"], rows=rows, before_merge=o["before_merge"])
        if o["totals"].get("audit", {}).get("equivalent") is False or o["exception_code"] == "different":
            item["engineering_error"] = "inequivalent"
        result.append(item)
    require(offset == len(marks), "CONFLICT")
    return result
