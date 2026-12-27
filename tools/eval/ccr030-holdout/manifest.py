"""Sealed synthetic quality register and binding to the controller's receipts."""
from collections import defaultdict
from copy import deepcopy
from secrets import token_hex

from alignment import adjudicate
from ballots import POSITION_LISTS, SEMANTIC, EXTRA, STATUSES
from contracts import MAX_ROWS, check, code, digest, fields, natural, packet, sha256
from partition import verify_snapshot

MINIMUM = dict(meetings=30, chains=10, questions=200, positive=100, negative=100, high=30, cases=30)
PARENTS = dict(S="", A="S", B="S", L="SAB", C="L", G="SLC", M="SG", P="M", F="SABLCGMP")
GOLD_FIELDS = "s_ref label_refs inventory events locations aliases owners unresolved"


def _identity(e):
    if e["kind"] == "clause":
        return ("clause", e["purpose"])
    if e["kind"] == "case":
        return ("case", e["purpose"], e["scope"], e["expected"])
    return tuple(e[k] for k in ("kind", "object", "scope", "action", "condition", "lifecycle"))


def _inventory(s):
    return [dict(snapshot_ref=r["snapshot_ref"], group=r["group"], timepoint=r["input"]["timepoint"],
                 meetings=[x["id"] for x in r["input"]["meetings"]],
                 chain=r["chain"], replay_of=r["replay_of"])
            for r in s["selections"] if r["partition"] == "holdout"]


def _check_discoveries(s, approved):
    """New links discovered by A/B or C invalidate the proposed partition.

    Lifecycle labels alone cannot establish a reopening. Order the supporting
    spans on the sealed timeline, including repeated occurrences in other S.
    """
    groups = {r["snapshot_ref"]: r["group"] for r in s["selections"]}
    homes, questions = {}, defaultdict(lambda: defaultdict(list))
    for ref, event in approved:
        key = _identity(event)
        if event["kind"] == "question":
            key = key[:-1]
            if event["status"] != "not_question":
                questions[key][event["lifecycle"]].append(event)
        check(homes.setdefault(key, groups[ref]) == groups[ref], "CONFLICT")

    # verify_snapshot guarantees a row ID has one immutable parent meeting.
    times = {row["id"]: meeting["started_at"] + row["start_ms"]
             for r in s["selections"] for meeting in r["input"]["meetings"]
             for row in meeting["rows"]}

    def first(spans):
        return min((times[p["source"]], p["start"]) for p in spans)

    def precedes(left, right):
        end = max(times[p["source"]] for p in left)
        start = first(right)[0]
        if end != start:
            return end < start
        # Different simultaneous speakers give no reliable order. Offsets can
        # disambiguate non-overlapping spans of a single utterance.
        before = [p for p in left if times[p["source"]] == end]
        after = [p for p in right if times[p["source"]] == start]
        return (len({p["source"] for p in before + after}) == 1 and
                max(p["end"] for p in before) <= min(p["start"] for p in after))

    for lifecycles in questions.values():
        if len(lifecycles) < 2:
            continue
        phases = []
        for occurrences in lifecycles.values():
            asked = [p for e in occurrences for p in e["evidence"]]
            replied = [p for e in occurrences for p in e["reply_evidence"]]
            phases.append((asked, replied, all(e["status"] == "answered" for e in occurrences)))
        phases.sort(key=lambda phase: first(phase[0]))
        for (asked, replied, answered), following in zip(phases, phases[1:]):
            check(answered and precedes(asked, replied) and precedes(replied, following[0]),
                  "CONFLICT")


def _project(g):
    snapshots, safety, targets = [], [], []
    index, meetings, chains = {}, set(), set()
    for r in g["inventory"]:
        fields(r, "snapshot_ref group timepoint meetings chain replay_of")
        ref = code(r["snapshot_ref"])
        snap = dict(snapshot_ref=ref, group=code(r["group"]), timepoint=natural(r["timepoint"]))
        check(ref not in index)
        index[ref] = snap
        if r["replay_of"] is not None:
            safety.append(dict(snap, replay_of=code(r["replay_of"])))
            continue
        snapshots.append(snap)
        check(type(r["meetings"]) is list and r["meetings"])
        meetings.update(code(x) for x in r["meetings"])
        if r["chain"] is not None:
            check(len(set(r["meetings"])) >= 2)
            chains.add(code(r["chain"]))
    quality = {r["snapshot_ref"] for r in snapshots}
    check(quality and all(r["replay_of"] in quality for r in safety))
    counts = dict.fromkeys(MINIMUM, 0)
    counts.update(meetings=len(meetings), chains=len(chains))
    identities, seen = set(), set()
    for e in g["events"]:
        check(type(e) is dict)
        kind = code(e.get("kind"))
        check(kind in STATUSES)
        fields(e, ["target", "kind", "status", "evidence", *SEMANTIC, *EXTRA[kind].split(),
                   *(["high"] if kind == "question" else [])])
        for k in SEMANTIC:
            code(e[k])
        t = code(e["target"])
        ref = g["owners"].get(t)
        check(ref in quality and t not in seen and e["status"] in STATUSES[kind])
        aliases = g["aliases"].get(t)
        check(type(aliases) is list)
        for alias in aliases:
            fields(alias, "snapshot_ref evidence")
            other = code(alias["snapshot_ref"])
            check(other in quality and index[other]["group"] == index[ref]["group"], "CONFLICT")
            check(type(alias["evidence"]) is list and alias["evidence"])
            for pos in alias["evidence"]:
                check(code(pos) in g["locations"] and g["locations"][pos]["snapshot_ref"] == other)
        seen.add(t)
        key = _identity(e)
        check(key not in identities)
        identities.add(key)
        targets.append(dict(index[ref], target=t, purpose=e["purpose"], object=e["object"],
                            scope=e["scope"], lifecycle=e["lifecycle"], scoring_owner=t, stratum=kind))
        if kind == "question":
            counts["questions"] += int(e["status"] != "not_question")
            check(type(e["explicit"]) is bool and e["high"] is
                  (e["explicit"] and e["status"] in ("pending", "possible")))
            counts["high"] += int(e["high"])
        elif kind == "clause":
            counts["positive"] += int(e["status"] == "positive")
            counts["negative"] += int(e["status"] == "negative" and bool(e["distractors"]))
        elif kind == "case":
            counts["cases"] += int(e["status"] == "testable")
    check(seen == set(g["owners"]) == set(g["aliases"]))
    gaps = {k: max(0, n - counts[k]) for k, n in MINIMUM.items()}
    return dict(s_ref=g["s_ref"], gold_ref=digest(g), snapshots=snapshots, safety=safety,
                targets=targets, counts=counts, gaps=gaps)


def compile_master(s, ledger, *, allocate=None):
    """Rebuild from both locks, Q mapping and C decisions, never a prefilled gold."""
    verify_snapshot(s)
    fields(ledger, "A B L C")
    c = fields(ledger["C"], "l_ref rulings unresolved")
    result, approved = adjudicate(s, ledger["A"], ledger["B"], ledger["L"], c["rulings"])
    check(digest(c) == digest(result) and len(approved) <= MAX_ROWS, "CONFLICT")
    _check_discoveries(s, approved)
    refs = {k: digest(ledger[k]) for k in "ABLC"}
    g = dict(s_ref=digest(s), label_refs=refs, inventory=_inventory(s), events=[],
             locations={}, aliases={}, owners={}, unresolved=deepcopy(c["unresolved"]))
    issued = set()

    def fresh(kind):
        name = code(allocate(kind) if allocate else token_hex(16))
        check(name not in issued)
        issued.add(name)
        return name

    positions, targets = {}, {}

    def locate(ref, p):
        key = ref, p["source"], p["version"], p["start"], p["end"]
        if key not in positions:
            positions[key] = fresh("location")
            g["locations"][positions[key]] = dict(p, snapshot_ref=ref)
        return positions[key]

    for ref, raw in approved:
        e = {k: v for k, v in raw.items() if k != "id"}
        for name in POSITION_LISTS:
            if name in e:
                e[name] = [locate(ref, p) for p in raw[name]]
        if e["kind"] == "clause":
            e["accepted"] = [[locate(ref, p) for p in group] for group in e["accepted"]]
        if e["kind"] == "question":
            e["high"] = e["explicit"] and e["status"] in ("pending", "possible")
        identity = _identity(e)
        if identity in targets:
            old = targets[identity]
            check(old["status"] == e["status"] and old.get("high") == e.get("high"), "CONFLICT")
            target = old["target"]
            g["aliases"][target].append(dict(snapshot_ref=ref, evidence=e["evidence"]))
            if ref == g["owners"][target]:
                for name in (*POSITION_LISTS, "accepted"):
                    if name in e:
                        for value in e[name]:
                            if value not in old[name]:
                                old[name].append(value)
            continue
        t = fresh("target")
        e["target"] = t
        g["owners"][t] = ref
        g["aliases"][t] = []
        targets[identity] = e
        g["events"].append(e)
    return g, _project(g)


def verify_master(m, g):
    """Check the tally and each primary target before the scoring stage."""
    fields(g, GOLD_FIELDS)
    check(type(g["inventory"]) is list and type(g["events"]) is list
          and all(type(g[k]) is dict for k in ("locations", "owners", "aliases")))
    check(digest(m) == digest(_project(g)), "CONFLICT")
    check(g["unresolved"] == [], "INCOMPLETE")
    for e in g["events"]:
        owner = g["owners"][e["target"]]
        check(e["evidence"])
        for k in POSITION_LISTS:
            for p in e.get(k, []):
                check(code(p) in g["locations"] and g["locations"][p]["snapshot_ref"] == owner)
        for group in e.get("accepted", []):
            check(group and all(code(p) in g["locations"] and
                                g["locations"][p]["snapshot_ref"] == owner for p in group))


def wire(kind, payload, s, receipts):
    """One atomic payload per packet in the synthetic controller."""
    check(kind in PARENTS)
    dependencies = PARENTS[kind]
    check(all(name in receipts for name in dependencies), "INCOMPLETE")
    return packet(kind, [dict(id=kind, payload=payload)], batch=s["batch"], run=s["run"],
                  parents=[receipts[k] for k in dependencies])


def _binding(s, g, m, p, context):
    fields(context, "batch run epoch roles grants device host config baseline candidate evaluator "
                    "rules sampling seed bootstrap calibration receipts ledger")
    check(code(context["batch"]) == s["batch"] and code(context["run"]) == s["run"], "CONFLICT")
    natural(context["epoch"], 1)
    roles = fields(context["roles"], list("DABCXYQV"))
    check(len({code(v) for v in roles.values()}) == len(roles))
    for k in "grants device host config baseline candidate evaluator rules sampling".split():
        code(context[k])
    check(context["baseline"] != context["candidate"])
    check(natural(context["seed"]) == 3005 and natural(context["bootstrap"]) == 3006)
    refs = fields(context["receipts"], list(PARENTS["F"]))
    artifacts = dict(context["ledger"], S=s, G=g, M=m, P=p)
    names = set()
    for kind in PARENTS["F"]:
        receipt = fields(refs[kind], "id sha256")
        check(code(receipt["id"]) not in names)
        names.add(receipt["id"])
        data = wire(kind, artifacts[kind], s, refs)
        check(sha256(data) == receipt["sha256"], "CONFLICT")
    return deepcopy({k: v for k, v in context.items() if k not in ("ledger", "calibration")})


def eligible(g):
    """The complete pre-output roster. Calibration cannot cherry-pick tasks."""
    return {e["target"] for e in g["events"] if (
        e["kind"] == "decision"
        or e["kind"] == "question" and e["high"]
        or e["kind"] == "case" and e["status"] == "testable"
        or e["kind"] == "clause" and (e["accepted"] or e["distractors"])
    )}


def freeze(s, g, m, p, context):
    from schedule import validate_plan
    verify_snapshot(s)
    verify_master(m, g)
    check(not any(m["gaps"].values()), "INCOMPLETE")
    check(type(context) is dict and "calibration" in context and "ledger" in context)
    check(type(context["calibration"]) is dict and
          context["calibration"].keys() == eligible(g), "INCOMPLETE")
    validate_plan(m, p, context["calibration"])
    # Assign exactly the sealed random codes while rebuilding every semantic field.
    names = {"target": iter(e["target"] for e in g["events"]), "location": iter(g["locations"])}
    rebuilt, master = compile_master(s, context["ledger"], allocate=lambda k: next(names[k], None))
    check(digest(rebuilt) == digest(g) and digest(master) == digest(m), "CONFLICT")
    binding = _binding(s, g, m, p, context)
    return dict(lane="synthetic", binding=binding, master_ref=digest(m), plan_ref=digest(p))


def verify_freeze(f, s, g, m, p, context):
    check(digest(f) == digest(freeze(s, g, m, p, context)), "CONFLICT")
