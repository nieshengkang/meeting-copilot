"""Blind two-sided alignment. IDs are retained for provenance only."""
from collections import defaultdict
from copy import deepcopy

from ballots import SEMANTIC, ballot, validate_event
from contracts import check, code, digest, fields
from partition import primary
from snapshot import Locator


def _components(left, right):
    """Components of shared business keys or intersecting source intervals."""
    events = left + right
    roots = list(range(len(events)))

    def find(k):
        while roots[k] != k:
            roots[k] = roots[roots[k]]
            k = roots[k]
        return k

    def join(a, b):
        roots[find(a)] = find(b)

    identities, positions = {}, defaultdict(list)
    for i, e in enumerate(events):
        key = tuple(e[k] for k in ("kind", "object", "action", "lifecycle"))
        join(i, identities.setdefault(key, i))
        for span in e["evidence"]:
            positions[e["kind"], span["source"]].append((span["start"], span["end"], i))
    for intervals in positions.values():
        edge, prev = -1, None
        for start, end, i in sorted(intervals):
            if start < edge:
                join(i, prev)
            if end > edge:
                edge, prev = end, i
    groups = defaultdict(lambda: ([], []))
    for i, event in enumerate(events):
        groups[find(i)][int(i >= len(left))].append(event)
    return groups.values()


def _diff(a, b):
    if not a or not b:
        return ["single"]
    if len(a) != 1 or len(b) != 1:
        return ["ambiguous"]
    keys = [k for k in a[0] if k != "id" and a[0][k] != b[0][k]]
    return sorted(keys)


def compare(s, a, b):
    for source in (a, b):
        fields(source, "s_ref rows")
        check(ballot(s, source["rows"]) == source, "CONFLICT")
    groups = []
    common = agreement = left_only = right_only = 0
    for left, right in zip(a["rows"], b["rows"], strict=True):
        for aa, bb in _components(left["events"], right["events"]):
            reasons = _diff(aa, bb)
            if not aa:
                right_only += len(bb)
            elif not bb:
                left_only += len(aa)
            elif not any(k in reasons for k in (*SEMANTIC, "evidence", "ambiguous")):
                common += 1
                agreement += int("status" not in reasons)
            groups.append(dict(id=f"L{len(groups)}", snapshot_ref=left["snapshot_ref"],
                               left=[e["id"] for e in aa], right=[e["id"] for e in bb],
                               reasons=reasons))
    return dict(s_ref=digest(s), a_ref=digest(a), b_ref=digest(b), groups=groups,
                common=common, left_only=left_only, right_only=right_only,
                agreement=agreement, denominator=common or None)


def alignment(s, a, b, confirmed):
    result = compare(s, a, b)
    check(type(confirmed) is list)
    accepted = {code(key) for key in confirmed}
    groups = result["groups"]
    check(len(accepted) == len(confirmed) and
          accepted <= {r["id"] for r in groups if not r["reasons"]})
    for r in groups:
        if r["id"] not in accepted and not r["reasons"]:
            r["reasons"] = ["challenged"]
    result["disputes"] = sum(bool(r["reasons"]) for r in groups)
    return result


def adjudicate(s, a, b, matched, rulings):
    """Return C and approved events, recomputing L from the sealed ballots."""
    check(type(matched) is dict and type(matched.get("groups")) is list)
    confirmed = []
    for g in matched["groups"]:
        fields(g, "id snapshot_ref left right reasons")
        if not g["reasons"]:
            confirmed.append(g["id"])
    check(digest(alignment(s, a, b, confirmed)) == digest(matched), "CONFLICT")
    check(type(rulings) is list and len(rulings) == matched["disputes"])
    by_id = {}
    for r in rulings:
        fields(r, "id reason disposition events")
        check(code(r["id"]) not in by_id and code(r["reason"]))
        check(r["disposition"] in ("resolved", "unresolved", "excluded"))
        check(type(r["events"]) is list and bool(r["events"]) == (r["disposition"] == "resolved"))
        by_id[r["id"]] = r
    sources = {r["snapshot_ref"]: (Locator(r["input"]), r["chain"]) for r in primary(s)}
    left = {e["id"]: e for row in a["rows"] for e in row["events"]}
    right = {e["id"]: e for row in b["rows"] for e in row["events"]}
    unresolved, approved = [], []
    for group in matched["groups"]:
        ref, key = group["snapshot_ref"], group["id"]
        if not group["reasons"]:
            approved.append((ref, left[group["left"][0]]))
            continue
        check(key in by_id)
        ruling = by_id[key]
        if ruling["disposition"] == "unresolved":
            unresolved.append(key)
        original = [left[k] for k in group["left"]] + [right[k] for k in group["right"]]
        seen = set()
        for e in ruling["events"]:
            validate_event(e, *sources[ref])
            check(e["id"] not in seen)
            seen.add(e["id"])
            # Do not allow C to insert an unrelated new event via an existing dispute.
            check(any(x["source"] == y["source"] and x["start"] < y["end"]
                      and y["start"] < x["end"] for x in e["evidence"]
                      for old in original for y in old["evidence"]))
            approved.append((ref, e))
    result = dict(l_ref=digest(matched), rulings=deepcopy(rulings), unresolved=unresolved)
    return result, deepcopy(approved)
