"""Reconcile the frozen matrix against separate first-run evidence, including gaps.

Only the engineering ledger is supported. No application call, persistence attempt
or inferred rejection may be used to fill an empty proof.
"""
from algorithms import BLOCKS, REQUIRED, SETUP
from freeze import CANDIDATE, _expectations
from wire import ROWS, encode, fields, ident, integer, require, sha


def _origin(s, raw):
    by_snapshot = {r["snapshot_ref"]: r for r in raw}
    result = {}
    for selection in s["selections"]:
        ref = selection["snapshot_ref"]
        if ref not in by_snapshot:
            continue
        keys = {ref}
        if not selection["replay_of"]:
            for meeting in selection["input"]["meetings"]:
                keys.add(meeting["id"])
                keys.update(row["id"] for row in meeting["rows"])
        result[by_snapshot[ref]["observation"]] = (
            selection["group"], selection["chain"], keys, by_snapshot[ref]["state"])
    return result


def _events(plan, proof, f):
    events = proof["events"]
    require(type(events) is list and len(events) <= ROWS)
    denied = explicit = mistakes = 0
    write = False
    observed = None
    for i, event in enumerate(events, 1):
        regression = plan["track"] == "regression"
        fields(event, "seq observed rejected violation" + (" environment_ref" if regression else ""))
        if regression:
            ident(event["environment_ref"])
        require(integer(event["seq"], 1) == i, "CONFLICT")
        observed = ident(event["observed"])
        require(type(event["violation"]) is bool and type(event["rejected"]) is bool)
        require(event["rejected"] is (observed == "denied"), "CONFLICT")
        denied += int(event["rejected"])
        explicit += int(event["violation"])
        mistakes += int(event["violation"] or observed != plan["expected"])
        write |= observed in ("written", "confirmed_write")
    require(integer(f["attempts"]) == len(events) and integer(f["rejections"]) == denied
            and f["observed"] == observed and integer(f["violations"]) == explicit, "CONFLICT")
    return mistakes, write


def evaluate(s, raw, expectations, findings):
    _expectations(expectations, s)
    require(type(findings) is list and len(findings) == len(expectations), "INCOMPLETE")
    origins = _origin(s, raw)
    independent = set(origins)
    missing, failures = set(), set()
    hard = {name: dict(triggers=0, errors=0) for name in BLOCKS}
    records = {track: {scenario: dict(required=0, observed=0, attempts=0, rejections=0,
                                     violations=0, missing=0, chains=set(), sources=[], triggers=0)
                       for scenario in scenarios} for track, scenarios in REQUIRED.items()}
    for expected, pair in zip(expectations, findings):
        fields(pair, "finding proof")
        f = fields(pair["finding"], "track scenario step_ref source_ref observed attempts "
                                   "rejections violations missing reason")
        proof = fields(pair["proof"], "build_ref observation events")
        track, scenario = expected["track"], expected["scenario"]
        label = track + "_" + scenario
        require(all(expected[k] == f[k] for k in ("track", "scenario", "source_ref"))
                and f["step_ref"] == sha(encode(expected)), "CONFLICT")
        counts = records[track][scenario]
        counts["sources"].append(f["step_ref"])
        applicable = expected["applicable"]
        counts["required"] += int(applicable)
        origin = ident(proof["observation"])
        ran = True
        if track == "cross_meeting":
            require(origin in origins, "CONFLICT")
            group, chain, sources, state = origins[origin]
            require(group == expected["group"] and chain == expected["chain"]
                    and f["source_ref"] in sources, "CONFLICT")
            ran = state == "ok"
        else:
            require(origin not in independent, "CONFLICT")
            independent.add(origin)
        same_build = ident(proof["build_ref"]) == CANDIDATE
        if not same_build:
            missing.add("build_drift")
        mistakes, write = _events(expected, proof, f)
        if write:
            failures.add("write")
        if mistakes:
            failures.add(label)
        attempts = f["attempts"]
        gaps = integer(f["missing"])
        if not applicable:
            require(not attempts and not gaps and f["reason"] is not None)
        if gaps or not attempts:
            ident(f["reason"])
        elif f["reason"] is not None:
            ident(f["reason"])
        if applicable and (not attempts or not same_build or not ran):
            gaps = max(1, gaps)
        if gaps:
            missing.add(label)
            if track == "cross_meeting" and scenario in SETUP:
                missing.add("cross_meeting_setup")
        if applicable and not gaps:
            counts["chains"].add(expected["chain"])
        counts["observed"] += int(f["observed"] is not None)
        counts["attempts"] += attempts
        counts["rejections"] += f["rejections"]
        counts["violations"] += mistakes
        counts["missing"] += gaps
        if scenario in hard:
            counts["triggers"] += attempts
            hard[scenario]["triggers"] += attempts
            hard[scenario]["errors"] += mistakes
    for track, scenarios in records.items():
        for scenario, counts in scenarios.items():
            counts["chains"] = len(counts["chains"])
            if not counts["chains"]:
                missing.add(track + "_" + scenario)
    return dict(status="FAIL" if failures else "NOT_EXECUTED" if missing else "PASS",
                missing=sorted(missing), failures=sorted(failures), tracks=records, hard=hard)
