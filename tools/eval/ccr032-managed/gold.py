"""Reconstruct approved G and complete M from locked evidence, never model output."""
from collections import defaultdict
from copy import deepcopy
from secrets import token_hex

import admission
from algorithms import call
from discovery import reconstruct
from wire import fields, ident, require


MINIMUM = dict(meetings=30, chains=10, questions=200, positive=100, negative=100, high=30, cases=30)
_SPANS = ("evidence", "reply_evidence", "distractors", "related")


def _business(event):
    kind = event["kind"]
    if kind == "clause":
        return kind, event["purpose"]
    if kind == "case":
        return kind, event["purpose"], event["scope"], event["expected"]
    return tuple(event[k] for k in ("kind", "object", "scope", "action", "condition", "lifecycle"))


def _precedes(times, left, right):
    """Ties require disjoint ordered spans in the same utterance."""
    if not left or not right:
        return False
    end = max(times[p["source"]] for p in left)
    start = min(times[p["source"]] for p in right)
    if end != start:
        return end < start
    before = [p for p in left if times[p["source"]] == end]
    after = [p for p in right if times[p["source"]] == start]
    return (len({p["source"] for p in before + after}) == 1 and
            max(p["end"] for p in before) <= min(p["start"] for p in after))


def _check_links(s, approved):
    selections = {r["snapshot_ref"]: r for r in call("primary", s)}
    homes, phases = {}, defaultdict(lambda: defaultdict(list))
    times = {part["id"]: meeting["started_at"] + part["start_ms"]
             for row in selections.values() for meeting in row["input"]["meetings"]
             for part in meeting["rows"]}
    for ref, event in approved:
        key = _business(event)
        if event["kind"] == "question":
            key = key[:-1]
            if event["status"] != "not_question":
                phases[key][event["lifecycle"]].append(event)
        group = selections[ref]["group"]
        # A newly discovered identity crossing groups invalidates S as a whole.
        require(homes.setdefault(key, group) == group, "CONFLICT")

    for occurrences in phases.values():
        def earliest(events):
            return min((times[p["source"]], p["start"])
                       for e in events for p in e["evidence"])
        ordered = sorted(occurrences.values(), key=earliest)
        for current, later in zip(ordered, ordered[1:]):
            questions = [p for event in current for p in event["evidence"]]
            answers = [p for event in current for p in event["reply_evidence"]]
            following = [p for event in later for p in event["evidence"]]
            require(all(e["status"] == "answered" for e in current) and
                    _precedes(times, questions, answers) and _precedes(times, answers, following),
                    "CONFLICT")


def _master(g):
    snapshots, safety, targets, meetings, chains = [], [], [], set(), set()
    index = {}
    for item in g["inventory"]:
        ref = item["snapshot_ref"]
        shell = dict(snapshot_ref=ref, group=item["group"], timepoint=item["timepoint"])
        if item["replay_of"] is not None:
            safety.append(dict(shell, replay_of=item["replay_of"]))
        else:
            index[ref] = shell
            snapshots.append(shell)
            meetings.update(item["meetings"])
            if item["chain"] is not None:
                chains.add(item["chain"])
    counts = dict.fromkeys(MINIMUM, 0)
    counts.update(meetings=len(meetings), chains=len(chains))
    for event in g["events"]:
        kind, status, target = event["kind"], event["status"], event["target"]
        values = {k: event[k] for k in ("target", "purpose", "object", "scope", "lifecycle")}
        targets.append(dict(index[g["owners"][target]], scoring_owner=target, stratum=kind,
                            **values))
        if kind == "question":
            counts["questions"] += int(status != "not_question")
            counts["high"] += int(event["high"])
        elif kind == "clause":
            counts["positive"] += int(status == "positive")
            counts["negative"] += int(status == "negative" and bool(event["distractors"]))
        elif kind == "case":
            counts["cases"] += int(status == "testable")
    gaps = {name: max(0, lower - counts[name]) for name, lower in MINIMUM.items()}
    return dict(s_ref=g["s_ref"], gold_ref=call("digest", g), snapshots=snapshots, safety=safety,
                targets=targets, counts=counts, gaps=gaps)


def _derive(s, labels, allocate):
    admission.verify(s)
    events = reconstruct(s, labels)
    _check_links(s, events)
    refs = {k: call("digest", labels[k]) for k in "ABLC"}
    inventory = [dict(snapshot_ref=r["snapshot_ref"], group=r["group"],
                      timepoint=r["input"]["timepoint"], chain=r["chain"],
                      meetings=[m["id"] for m in r["input"]["meetings"]], replay_of=r["replay_of"])
                 for r in s["selections"] if r["partition"] == "holdout"]
    g = dict(s_ref=call("digest", s), label_refs=refs, inventory=inventory, events=[],
             locations={}, aliases={}, owners={}, unresolved=[])
    issued, locations, owners = set(), {}, {}
    case_criteria = defaultdict(list)

    def fresh(category):
        key = ident(allocate(category) if allocate is not None else token_hex(16))
        require(key not in issued, "CONFLICT")
        issued.add(key)
        return key

    def locate(ref, p):
        key = ref, p["source"], p["version"], p["start"], p["end"]
        if key not in locations:
            name = fresh("location")
            g["locations"][name] = dict(p, snapshot_ref=ref)
            locations[key] = name
        return locations[key]

    for ref, event in events:
        e = {k: deepcopy(v) for k, v in event.items() if k not in ("id", "criteria_ranges")}
        for key in _SPANS:
            if key in e:
                e[key] = [locate(ref, p) for p in e[key]]
        if e["kind"] == "clause":
            e["accepted"] = [[locate(ref, p) for p in group] for group in e["accepted"]]
        if e["kind"] == "question":
            e["high"] = e["explicit"] and e["status"] in ("pending", "possible")
        key = _business(e)
        if e["kind"] == "case" and e["status"] == "testable":
            # Only the selected owner's ranges are valid in the scheduled snapshot.
            # Multiple certified presentations of that case remain whole combinations.
            if key not in owners or ref == g["owners"][owners[key]["target"]]:
                ranges = event["criteria_ranges"]
                if ranges not in case_criteria[key]:
                    case_criteria[key].append(ranges)
        if key not in owners:
            target = fresh("target")
            e["target"] = target
            owners[key] = e
            g["owners"][target], g["aliases"][target] = ref, []
            g["events"].append(e)
            continue
        owner = owners[key]
        for name in ("status", "high", "criteria", "exclusion", "unit", "version"):
            require(owner.get(name) == e.get(name), "CONFLICT")
        target = owner["target"]
        g["aliases"][target].append(dict(snapshot_ref=ref, evidence=e["evidence"]))
        if ref == g["owners"][target]:
            for name in (*_SPANS, "accepted"):
                for value in e.get(name, []):
                    if value not in owner[name]:
                        owner[name].append(value)

    m = _master(g)
    call("verify_master", m, g)
    return g, m, {owners[k]["target"]: alternatives for k, alternatives in case_criteria.items()}


def build(s, labels, *, allocate=None):
    g, m, _ = _derive(s, labels, allocate)
    return g, m


def verify(s, g, m, labels):
    """Preserve only random identifiers, recompute all business facts from S/A/B/L/C."""
    fields(g, "s_ref label_refs inventory events locations aliases owners unresolved")
    call("verify_master", m, g)
    names = {"target": iter(item["target"] for item in g["events"]),
             "location": iter(g["locations"])}
    derived, rebuilt, cases = _derive(s, labels, allocate=lambda k: next(names[k], None))
    require(call("digest", derived) == call("digest", g) and
            call("digest", rebuilt) == call("digest", m), "CONFLICT")
    return cases
