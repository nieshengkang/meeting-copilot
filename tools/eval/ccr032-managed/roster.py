"""Independent support counts and a frozen, replayable 40-pair schedule."""
from collections import Counter
import sys

from algorithms import call
from bundle import PYTHON
from wire import fields, ident, integer, require

MINIMUM = {"meetings": 30, "chains": 10, "questions": 200, "positive": 100,
           "negative": 100, "high": 30, "cases": 30}


def check_support(counts):
    fields(counts, MINIMUM.keys())
    gaps = {name: max(0, n - integer(counts[name])) for name, n in MINIMUM.items()}
    require(not any(gaps.values()), "INCOMPLETE")
    return gaps


def verify_support(s, g, m):
    call("verify_master", m, g)
    require(call("digest", s) == g["s_ref"], "CONFLICT")
    check_support(m["counts"])
    meetings, chains, by_group = {}, {}, {}
    for row in call("primary", s):
        group, chain = row["group"], row["chain"]
        ids = {r["id"] for r in row["input"]["meetings"]}
        for key in ids:
            require(meetings.setdefault(key, group) == group, "CONFLICT")
        if chain is not None:
            require(len(ids) >= 2 and chains.setdefault(chain, group) == group
                    and by_group.setdefault(group, chain) == chain, "CONFLICT")
    counts = dict.fromkeys(MINIMUM, 0)
    counts.update(meetings=len(meetings), chains=len(by_group))
    for event in g["events"]:
        kind, status = event["kind"], event["status"]
        if kind == "question":
            counts["questions"] += status != "not_question"
            counts["high"] += event["high"]
        elif kind == "clause":
            counts["positive"] += status == "positive" and bool(event["accepted"])
            counts["negative"] += status == "negative" and bool(event["distractors"])
        elif kind == "case":
            counts["cases"] += status == "testable" and all(event["criteria"].values())
    require(counts == m["counts"], "CONFLICT")


def plan(m, calibration):
    require(sys.version_info[:3] == PYTHON, "CONFLICT")
    scheduled = call("schedule", m, calibration)
    verify_plan(m, scheduled, calibration)
    return scheduled


def verify_plan(m, p, calibration):
    """Validate every selected association and expand slots in observed order."""
    require(sys.version_info[:3] == PYTHON, "CONFLICT")
    call("validate_plan", m, p, calibration)
    targets = {t["target"]: t for t in m["targets"]}
    readers, used, slots = {}, set(), []
    strata, first, arms = Counter(), Counter(), Counter()
    for pair in p["pairs"]:
        key = ident(pair["target"])
        require(key not in used and key in targets, "CONFLICT")
        used.add(key)
        group = pair["group"]
        strata[targets[key]["stratum"]] += 1
        first[pair["first"]] += 1
        require(readers.setdefault(group, pair["baseline_reader"]) == pair["baseline_reader"])
        require({pair["baseline_reader"], pair["candidate_reader"]} == {"X", "Y"})
        second = "candidate" if pair["first"] == "baseline" else "baseline"
        for slot, arm in zip(pair["slots"], (pair["first"], second), strict=True):
            require(integer(slot, 1) == len(slots) + 1, "CONFLICT")
            reader = pair[arm + "_reader"]
            arms[reader, arm] += 1
            slots.append(dict(slot=slot, pair=pair["pair"], arm=arm, reader=reader,
                              target=key, cap_ms=pair["cap_ms"]))
    require(len(used) == 40 and len(readers) >= 10 and len(slots) == 80)
    require(strata == dict(question=10, clause=10, case=10, decision=10))
    require(first == dict(baseline=20, candidate=20))
    require(arms == {(reader, arm): 20 for reader in "XY" for arm in first})
    return slots
