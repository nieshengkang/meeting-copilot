"""Free discovery forms. A blank submission is explicit per snapshot."""
from copy import deepcopy

from contracts import MAX_ROWS, check, code, digest, fields
from partition import primary
from snapshot import Locator

STATUSES = {
    "question": ("pending", "ordinary", "possible", "answered", "not_question"),
    "clause": ("positive", "negative"),
    "decision": ("current", "withdrawn", "superseded", "conflict", "uncertain"),
    "case": ("testable", "incomplete"),
}
EXTRA = {
    "question": "explicit reply_evidence",
    "clause": "accepted distractors exclusion",
    "decision": "chain related",
    "case": "criteria expected",
}
SEMANTIC = "object action scope condition unit version purpose lifecycle".split()
POSITION_LISTS = ("evidence", "reply_evidence", "related", "distractors")


def _positions(items, locator, *, document=False, required=False):
    check(type(items) is list and int(required) <= len(items) <= MAX_ROWS)
    seen = set()
    for position in items:
        locator.read(position)
        check((position["version"] is not None) == document)
        key = (position["source"], position["start"], position["end"])
        check(key not in seen)
        seen.add(key)


def validate_event(event, locator, chain):
    check(type(event) is dict)
    kind = code(event.get("kind"))
    check(kind in STATUSES)
    fields(event, ["id", "kind", "status", "evidence", *SEMANTIC, *EXTRA[kind].split()])
    code(event["id"])
    for k in SEMANTIC:
        code(event[k])
    status = event["status"]
    check(status in STATUSES[kind])
    _positions(event["evidence"], locator, required=True)
    if kind == "question":
        explicit = event["explicit"]
        check(type(explicit) is bool)
        check(status == "possible" or explicit == (status == "pending"))
        replied = status in ("possible", "answered")
        _positions(event["reply_evidence"], locator, required=replied)
        check(replied or not event["reply_evidence"])
        check(not any(p in event["evidence"] for p in event["reply_evidence"]))
    elif kind == "clause":
        groups = event["accepted"]
        check(type(groups) is list and len(groups) <= MAX_ROWS)
        check(bool(groups) == (status == "positive"))
        seen = set()
        for group in groups:
            _positions(group, locator, document=True, required=True)
            key = frozenset(digest(p) for p in group)
            check(key not in seen)
            seen.add(key)
        # A negative with no distractor is auditable but contributes no support.
        _positions(event["distractors"], locator, document=True)
        if status == "negative":
            code(event["exclusion"])
        else:
            check(not event["distractors"] and event["exclusion"] is None)
    elif kind == "case":
        criteria = fields(event["criteria"], "precondition operation expected evidence")
        check(all(type(v) is bool for v in criteria.values()))
        check(all(criteria.values()) == (status == "testable"))
        code(event["expected"])
    else:
        check(code(event["chain"]) == chain)
        _positions(event["related"], locator,
                   required=status in ("withdrawn", "superseded", "conflict"))
        check(not any(p in event["evidence"] for p in event["related"]))
    return event


def ballot(s, rows):
    check(type(rows) is list and len(rows) == len(primary(s)) > 0)
    ids = set()
    for selection, row in zip(primary(s), rows, strict=True):
        fields(row, "snapshot_ref events")
        check(row["snapshot_ref"] == selection["snapshot_ref"])
        locator = Locator(selection["input"])
        check(type(row["events"]) is list and len(ids) + len(row["events"]) <= MAX_ROWS)
        for event in row["events"]:
            validate_event(event, locator, selection["chain"])
            check(event["id"] not in ids)
            ids.add(event["id"])
    return {"s_ref": digest(s), "rows": deepcopy(rows)}
