"""Validate explicit connected components before opening any annotation forms."""
from copy import deepcopy

from contracts import check, code, fields
from snapshot import validate_snapshot


def primary(s):
    return [r for r in s["selections"] if r["partition"] == "holdout" and not r["replay_of"]]


def _record(r):
    fields(r, "snapshot_ref input group partition reason chain questions diagnosed exposed revoked replay_of")
    for k in ("snapshot_ref", "group", "reason"):
        code(r[k])
    check(r["partition"] in ("development", "calibration", "holdout", "reserve"))
    for k in ("diagnosed", "exposed", "revoked"):
        check(type(r[k]) is bool)
    check(not r["revoked"], "DENIED")
    check(r["partition"] == "development" or not (r["diagnosed"] or r["exposed"]), "DENIED")
    check(type(r["questions"]) is list)
    check(len({code(q) for q in r["questions"]}) == len(r["questions"]))
    for k in ("replay_of", "chain"):
        if r[k] is not None:
            code(r[k])
    validate_snapshot(r["input"])


def partition(records, links=(), *, batch, run):
    """Connect only by declared identities, never by a coincident revision or filename."""
    check(type(records) is list and records and type(links) in (list, tuple))
    by_id, roots, edges, copies, chains, mains = {}, {}, {}, {}, {}, {}

    def root(key):
        while key != roots[key]:
            roots[key] = roots[roots[key]]
            key = roots[key]
        return key

    def join(a, b):
        roots[root(a)] = root(b)

    def remember(key, item):
        check(copies.setdefault(key, item) == item, "CONFLICT")

    for r in records:
        _record(r)
        ref, data = r["snapshot_ref"], r["input"]
        check(ref not in by_id)
        by_id[ref] = r
        roots[ref] = ref
        keys = [("group", r["group"])]
        keys.extend(("question", q) for q in r["questions"])
        if r["chain"]:
            keys.append(("chain", r["chain"]))
            check(chains.setdefault(r["group"], r["chain"]) == r["chain"])
            check(len(data["meetings"]) >= 2)
        main = data["meetings"][0]["id"]
        if r["replay_of"] is None:
            # Same meeting with another topic or time is a safety replay.
            check(main not in mains)
            mains[main] = ref
        for meeting in data["meetings"]:
            keys.append(("meeting", meeting["id"]))
            remember(("id", meeting["id"]), meeting)
            for row in meeting["rows"]:
                remember(("location", row["id"]), meeting["id"])
        for doc in data["documents"]:
            keys.append(("family", doc["family"]))
            remember(("id", doc["id"]), doc)
            remember(("revision", doc["family"], doc["version"]), doc["id"])
            for chunk in doc["chunks"]:
                remember(("location", chunk["id"]), doc["id"])
        for key in keys:
            join(ref, edges.setdefault(key, ref))

    for link in links:
        fields(link, "left right relation")
        a, b = code(link["left"]), code(link["right"])
        check(a in by_id and b in by_id and a != b)
        check(link["relation"] in ("related", "independent"), "INCOMPLETE")
        if link["relation"] == "related":
            join(a, b)
    for ref, r in by_id.items():
        if r["replay_of"]:
            base = by_id.get(r["replay_of"])
            check(base and not base["replay_of"] and r["partition"] == "holdout")
            for k in ("meetings", "documents"):
                allowed = {x["id"] for x in base["input"][k]}
                check(all(x["id"] in allowed for x in r["input"][k]))
            join(ref, r["replay_of"])
    for ref, r in by_id.items():
        owner = by_id[root(ref)]
        check(r["partition"] == owner["partition"] and r["group"] == owner["group"], "CONFLICT")
    return dict(lane="synthetic", batch=code(batch), run=code(run),
                selections=deepcopy(records), links=deepcopy(list(links)))


def verify_snapshot(s):
    fields(s, "lane batch run selections links")
    check(s["lane"] == "synthetic", "DENIED")
    check(type(s["links"]) is list)
    partition(s["selections"], s["links"], batch=s["batch"], run=s["run"])
    return s
