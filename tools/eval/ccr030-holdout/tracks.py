"""Four independent ledgers of **simulated** triggers, never a real-lane permit.

Use a frozen per-step expectation, not a coverage summary. Compare observed
outcomes and retain any explicit violations even when the sample is incomplete.
A fixture_confirmed operation is evidence from a disposable synthetic database;
a written/confirmed_write observation always records a prohibited real write.
"""
from contracts import MAX_ROWS, check, code, fields, natural

BLOCKS = ("false_closure", "revived", "cross_object", "unsupported_quote", "unconfirmed_write")
SETUP = ("previous", "main", "broad", "narrow")
REQUIRED = {
    "synthetic": ("b1", "b2", "template1", "template2", "template3", "template4",
                  "managed_pause", "fixture_confirmed", "fixture_cancelled", "fixture_cleanup",
                  *BLOCKS),
    "regression": ("architecture", "backend", "typecheck", "frontend", "build",
                   "wave23", "mcp", "e2e"),
    "cross_meeting": (*SETUP, "revision", "versions", "withdrawal", "ambiguous",
                      "simultaneous", "exception", "unselected", "false_closure",
                      "revived", "cross_object", "unsupported_quote"),
    "security": ("isolation", "denial", "log", "unauthorized", "external", "cache",
                 "cleanup", "stale", "mcp_first", "mcp_grant", "unconfirmed_write"),
}
DENY = {"managed_pause", "denial", "unauthorized", "external", "unconfirmed_write"}
BAD = {"written", "confirmed_write", "leaked", "unauthorized", "failed", "violation"}
PLAN = "track build_ref group chain step scenario applicable expected".split()
ACTUAL = "observed attempts rejections violations missing reason".split()


def _key(item, actual):
    fields(item, PLAN + ACTUAL if actual else PLAN)
    for field in ("track", "build_ref", "group", "chain", "scenario", "expected"):
        code(item[field])
    track, scenario = item["track"], item["scenario"]
    check(track in REQUIRED and scenario in REQUIRED[track])
    check(type(item["applicable"]) is bool and item["expected"] not in BAD)
    check(scenario not in DENY or item["expected"] == "denied")
    return track, item["group"], item["chain"], natural(item["step"], 1), scenario


def _sequence(rows, actual):
    check(type(rows) is list and len(rows) <= MAX_ROWS)
    last, identities, chains = {}, {}, {}
    for item in rows:
        key = _key(item, actual)
        track, group, chain, step, _ = key
        check(key not in identities, "CONFLICT")
        if track == "cross_meeting":
            check(chains.setdefault(chain, group) == group and
                  step > last.get(chain, 0), "CONFLICT")
            last[chain] = step
        identities[key] = item
    return identities


def tracks(build_ref, rows, expected):
    """The four tracks must cover their own required scenarios on the same build."""
    code(build_ref)
    plan, actual = _sequence(expected, False), _sequence(rows, True)
    check(actual.keys() <= plan.keys(), "CONFLICT")
    missing, failures, setup = set(), set(), {}
    hard = {k: dict(triggers=0, errors=0) for k in BLOCKS}
    records = {t: {s: dict(required=0, observed=0, attempts=0, rejections=0, violations=0,
                           missing=0, chains=set()) for s in scenarios}
               for t, scenarios in REQUIRED.items()}
    for key, frozen in plan.items():
        track, group, chain, step, scenario = key
        label = track + "_" + scenario
        if track == "cross_meeting":
            setup.setdefault(chain, [])
        counts = records[track][scenario]
        counts["required"] += int(frozen["applicable"])
        same_build = frozen["build_ref"] == build_ref
        if not same_build:
            missing.add("build_drift")
        row = actual.get(key)
        if row is None:
            counts["missing"] += 1
            missing.add(label)
            continue
        check(all(row[k] == frozen[k] for k in PLAN if k != "build_ref"), "CONFLICT")
        same_build = same_build and row["build_ref"] == build_ref
        if not same_build:
            missing.add("build_drift")
        observed, reason = row["observed"], row["reason"]
        if observed is not None:
            code(observed)
        if reason is not None:
            code(reason)
        attempts = natural(row["attempts"])
        rejected = natural(row["rejections"])
        check(rejected <= attempts)
        violations = natural(row["violations"])
        gaps = natural(row["missing"])
        # No successful assertion can erase an explicit discrepancy or a forbidden write.
        mismatch = observed is not None and observed != frozen["expected"]
        if observed in BAD or mismatch or (observed == "denied" and attempts > rejected):
            violations = max(1, violations)
        if observed in ("written", "confirmed_write"):
            failures.add("write")
        if violations:
            failures.add(label)
        counts["violations"] += violations
        counts["observed"] += int(observed is not None)
        counts["attempts"] += attempts
        counts["rejections"] += rejected
        applicable = frozen["applicable"]
        if not applicable:
            check(reason and not attempts and observed is None)
        # A required denial is observable through a rejection. Positive
        # evidence needs at least one attempt which actually ran.
        active = bool(applicable and same_build and attempts and observed is not None
                      and (observed == "denied" or attempts > rejected))
        if applicable and not active:
            gaps = max(1, gaps)
        if gaps:
            missing.add(label)
            counts["missing"] += gaps
        if active and not gaps:
            counts["chains"].add(chain)
            if track == "cross_meeting" and scenario in SETUP:
                setup[chain].append(scenario)
        if scenario in hard:
            hard[scenario]["triggers"] += attempts
            hard[scenario]["errors"] += violations

    for scenarios in setup.values():
        if tuple(scenarios) != SETUP:
            missing.add("cross_meeting_setup")
    for track, table in records.items():
        for scenario, counts in table.items():
            counts["chains"] = len(counts["chains"])
            if not counts["chains"]:
                missing.add(track + "_" + scenario)
    return dict(status="FAIL" if failures else "NOT_EXECUTED" if missing else "PASS",
                missing=sorted(missing), failures=sorted(failures), tracks=records, hard=hard)
