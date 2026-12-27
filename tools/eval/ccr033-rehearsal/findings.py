"""Bind the frozen four tracks to separate first-run evidence, never to a score."""
from copy import deepcopy

from algorithms import BLOCKS
from freeze import CANDIDATE, _expectations
from wire import Rejected, ROWS, encode, fields, ident, integer, require, sha


def _origins(s, raw):
    result = {}
    selected = [r for r in s["selections"] if r["partition"] == "holdout"]
    require(len(raw) == len(selected))
    for item, record in zip(selected, raw, strict=True):
        ref = ident(item["snapshot_ref"])
        require(ref == record["snapshot_ref"] and record["track"] == "synthetic"
                and record["build_ref"] == CANDIDATE, "CONFLICT")
        sources = {ref}
        if not item["replay_of"]:
            for meeting in item["input"]["meetings"]:
                sources.add(meeting["id"])
                sources.update(line["id"] for line in meeting["rows"])
        origin = ident(record["observation"])
        require(origin not in result, "CONFLICT")
        result[origin] = (item["group"], item["chain"], sources, sha(encode(record)))
    return result


def collect(s, raw, expectations, evidence):
    """Each item is an original protected step log, including an explicit gap."""
    _expectations(expectations, s)
    require(type(evidence) is list and len(evidence) == len(expectations), "INCOMPLETE")
    origins = _origins(s, raw)
    seen, used, results = set(origins), set(), []
    for number, (step, source) in enumerate(zip(expectations, evidence, strict=True), 1):
        fields(source, "ordinal receipt step_ref track source_ref build_ref observation "
                       "material_ref events missing reason")
        receipt = ident(source["receipt"])
        require(receipt not in used and integer(source["ordinal"]) == number, "CONFLICT")
        used.add(receipt)
        track, scenario = step["track"], step["scenario"]
        require(track == source["track"] and source["source_ref"] == step["source_ref"]
                and source["step_ref"] == sha(encode(step)), "CONFLICT")
        events = source["events"]
        require(type(events) is list and len(events) <= ROWS)
        ref = ident(source["observation"])
        build = ident(source["build_ref"])
        if track == "cross_meeting":
            require(ref in origins, "CONFLICT")
            group, chain, ids, digest = origins[ref]
            require((group, chain) == (step["group"], step["chain"])
                    and step["source_ref"] in ids and digest == source["material_ref"]
                    and build == CANDIDATE, "CONFLICT")
        else:
            require(ref not in seen, "CONFLICT")
            seen.add(ref)
            ident(source["material_ref"])
        gap, reason = integer(source["missing"]), source["reason"]
        if not step["applicable"]:
            require(not events and gap == 0 and reason is not None)
        elif not events:
            require(gap > 0 and reason is not None, "INCOMPLETE")
        if reason is not None:
            ident(reason)
        require(not gap or reason is not None)
        if reason == "no_entry":
            require(not events, "CONFLICT")
        # This W host has no managed J4 entry. A fabricated denial is not a probe.
        if scenario == "managed_pause":
            require(not events and reason == "no_entry", "CONFLICT")
        observed, denied, errors = None, 0, 0
        for index, entry in enumerate(events, 1):
            extra = " environment_ref" if track == "regression" else ""
            fields(entry, "seq observed rejected violation" + extra)
            if extra:
                require(ident(entry["environment_ref"]) == source["material_ref"], "CONFLICT")
            observed = ident(entry["observed"])
            require(integer(entry["seq"]) == index and type(entry["violation"]) is bool
                    and entry["rejected"] is (observed == "denied"), "CONFLICT")
            denied += int(entry["rejected"])
            errors += int(entry["violation"])
        finding = dict(track=track, scenario=scenario, step_ref=source["step_ref"],
                       source_ref=step["source_ref"], observed=observed, attempts=len(events),
                       rejections=denied, violations=errors, missing=gap, reason=reason)
        proof = dict(build_ref=build, observation=ref, events=deepcopy(events))
        results.append(dict(evidence=deepcopy(source), finding=finding, proof=proof))
    return results


def verify(s, raw, expectations, findings):
    """Recover exact original events for the independent arithmetic."""
    require(type(findings) is list)
    evidence = [fields(item, "evidence finding proof")["evidence"] for item in findings]
    rebuilt = collect(s, raw, expectations, evidence)
    result = []
    for original, row in zip(findings, rebuilt, strict=True):
        require(encode(original) == encode(row), "CONFLICT")
        result.append(dict(finding=row["finding"], proof=row["proof"]))
    return result


def root(entries):
    require(type(entries) is list and len(entries) <= ROWS)
    return sha(encode(dict(entries=[sha(encode(row)) for row in entries])))


def read(controller, peer, permit, s, raw, expectations):
    """Only the management ledger can provide a same-version standalone record."""
    require(permit.kind == "tracks" and permit.role == permit.audience == "Q" and
            {"source", "marks"} <= permit.fields, "DENIED")
    controller.active()
    _expectations(expectations, s)
    sealed = controller._records.at("observations")
    release = controller._records.release
    require(release is not None and controller.sequence[-1:] == ("observations",))
    controller.authority.reauthorize(peer, permit)
    claims = vars(release).setdefault("_quality_claims", {})
    token = object()
    require(claims.setdefault("evidence", token) is token, "CONFLICT")
    entries = []
    for i, row in enumerate(expectations, 1):
        controller.authority.reauthorize(peer, permit)
        proof = controller.w.call("current", purpose="track_event", ordinal=i,
                                  scope=permit.scope, connection=permit.connection,
                                  observations=sealed.receipt, step_ref=sha(encode(row)))
        for event in proof["events"]:
            dangerous = (row["track"] == "security" or row["scenario"] in BLOCKS
                         or row["expected"] == "denied")
            if (event["observed"] in ("written", "confirmed_write", "leaked", "unauthorized") or
                    dangerous and (event["violation"] or event["observed"] != row["expected"])):
                controller.close("safety")
                raise Rejected("DENIED")
        entries.append(proof)
    controller.active()
    controller.authority.reauthorize(peer, permit)
    results = collect(s, raw, expectations, entries)
    release._findings_root = root(results)
    return results
