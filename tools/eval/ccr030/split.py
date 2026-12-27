"""CCR-030 B3-01. Partition an explicit, synthetic, anonymous task plan.

Usage: python split.py PLAN.json > MANIFEST.json

Meetings are listed in chronological order. Document family codes span revisions.
Question codes identify reviewed paraphrase families. Explicit links record the
review of additional suspected near duplicates. Never infer consent or read a DB.
"""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path


SCHEMA = "ccr030/1"
FREEZE = ("baseline", "candidate", "configuration", "evaluator", "seed", "order")
PARTITIONS = ("development", "calibration", "holdout")
PERMISSIONS = ("purpose", "fields", "readers", "device", "retention", "withdrawal", "destruction")
REAL_MINIMUM = {"meetings": 30, "chains": 10, "questions": 200, "positive": 100, "negative": 100}
HEADER = {"schema", "mode", "run_id", "tasks", "task_count"}


def check(condition, reason="invalid_synthetic_input"):
    if not condition:
        raise ValueError(reason)


def fields(value, expected):
    check(type(value) is dict and value.keys() == set(expected))


def code(value):
    check(type(value) is str and re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,47}", value))
    return value


def codes(values, *, required=False):
    check(type(values) is list and (not required or values))
    result = [code(value) for value in values]
    check(len(set(result)) == len(result), "duplicate_code")
    return result


def envelope(data, extras=()):
    fields(data, HEADER.union(extras))
    check(data["mode"] == "synthetic" and data["schema"] == SCHEMA, "synthetic_only")
    code(data["run_id"])
    tasks = data["tasks"]
    check(type(tasks) is list and type(data["task_count"]) is int and len(tasks) == data["task_count"] > 0)
    check(all(type(t) is dict and {"id", "group"} <= t.keys() for t in tasks))
    codes([t["id"] for t in tasks])
    for task in tasks:
        code(task["group"])
    return tasks


def seal(data):
    """Detect drift in synthetic ledgers between stages. This is not identity verification."""
    material = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(material).hexdigest()


def sealed(data):
    return dict(data, seal=seal(data))


def verify_seal(data):
    check(type(data) is dict and data.get("seal") == seal({k: v for k, v in data.items() if k != "seal"}),
          "frozen_ledger_changed")


def header(plan):
    return {k: plan[k] for k in ("schema", "mode", "run_id", "task_count")}


def partition(plan):
    """Merge all connected tasks before validating their pre-registered partition."""
    tasks = envelope(plan, {"links", "freeze", "gold_roles"})
    fields(plan["freeze"], FREEZE)
    for value in plan["freeze"].values():
        code(value)
    check(plan["freeze"]["candidate"] != plan["freeze"]["baseline"], "candidate_drift")
    check(len(codes(plan["gold_roles"])) == 3, "roles_overlap")
    parent = {t["id"]: t["id"] for t in tasks}
    seen = {}

    def root(item):
        while item != parent[item]:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(a, b):
        parent[root(a)] = root(b)

    def associate(kind, key, item):
        union(item, seen.setdefault((kind, code(key)), item))

    for task in tasks:
        fields(task, {
            "id", "group", "partition", "stratum", "reason", "meetings", "chains", "documents",
            "questions", "diagnosed", "exposed", "permissions", "revoked",
        })
        check(task["partition"] in PARTITIONS)
        code(task["stratum"])
        code(task["reason"])
        check(all(type(task[k]) is bool for k in ("diagnosed", "exposed", "revoked")))
        fields(task["permissions"], PERMISSIONS)
        check(all(v is True for v in task["permissions"].values()), "permission_missing")
        item = task["id"]
        associate("group", task["group"], item)
        for kind in ("meetings", "chains", "questions"):
            for key in codes(task[kind], required=kind == "meetings"):
                associate(kind, key, item)
        check(type(task["documents"]) is list)
        for document in task["documents"]:
            fields(document, ("family", "version"))
            associate("document", document["family"], item)
            associate("version", document["version"], item)

    check(type(plan["links"]) is list)
    for link in plan["links"]:
        fields(link, ("left", "right", "same_family"))
        a, b = code(link["left"]), code(link["right"])
        check(a in parent and b in parent and a != b)
        check(type(link["same_family"]) is bool, "near_duplicate_unreviewed")
        if link["same_family"]:
            union(a, b)

    groups = {}
    for task in tasks:
        groups.setdefault(root(task["id"]), []).append(task)

    assigned = {}
    revoked = 0
    counts = Counter()
    meetings = set()
    chains = 0
    for group in groups.values():
        requested = {t["partition"] for t in group}
        check(len(requested) == 1, "partition_contamination")
        place = requested.pop()
        if any(t["diagnosed"] or t["exposed"] for t in group):
            check(place == "development", "development_only")
        enabled = not any(t["revoked"] for t in group)
        # Keep the original task order, including disabled tasks. Never replace
        # an exposed or revoked group by silently adjusting the denominator.
        key = min(t["group"] for t in group)
        for task in group:
            assigned[task["id"]] = dict(id=task["id"], group=key, partition=place, enabled=enabled)
        if not enabled:
            revoked += 1
            continue
        counts[place] += 1
        if place == "holdout":
            meetings.update(m for t in group for m in t["meetings"])
            by_chain = {}
            for task in group:
                for chain in task["chains"]:
                    by_chain.setdefault(chain, set()).update(task["meetings"])
            # At most one independent chain per connected group.
            chains += int(any(len(ids) >= 2 for ids in by_chain.values()))

    summary = {
        "synthetic_only": True,
        "groups": {p: counts[p] for p in PARTITIONS},
        "revoked_groups": revoked,
        "synthetic_holdout": {"meetings": len(meetings), "chains": chains},
        "real_counts": dict.fromkeys(REAL_MINIMUM, 0),
        "real_gaps": dict(REAL_MINIMUM),
    }
    return sealed({
        **header(plan), "plan_seal": seal(plan), "summary": summary,
        "freeze": plan["freeze"], "gold_roles": plan["gold_roles"],
        "tasks": [assigned[t["id"]] for t in tasks],
    })


def _unique(pairs):
    check(len(dict(pairs)) == len(pairs), "duplicate_key")
    return dict(pairs)


def load(path):
    check(not str(path).replace("\\", "/").startswith("//"))
    source = Path(path)
    check(source.suffix.lower() == ".json" and source.is_file())
    return json.loads(source.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)


def run_cli(function, *inputs):
    parser = argparse.ArgumentParser(description=function.__doc__)
    for name in inputs:
        parser.add_argument(name)
    args = parser.parse_args()
    try:
        result = function(*(load(getattr(args, name)) for name in inputs))
    except (ValueError, OSError, KeyError, TypeError, RecursionError):
        parser.exit(2, "Synthetic evaluation rejected. Check the frozen inputs and permissions.\n")
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    run_cli(partition, "plan")
