"""A21. The isolated V calculation accepts only raw evidence, never either first result."""
import hashlib
import json

import audience
import findings
import signoff
from admission import coverage
from freeze import material
from rebuild import reconstruct
from wire import decode, encode, fields, ident, integer, require, sha


_INPUTS = (*"SABLCGMPF", "observations", "tracks", "timing_collected", "answers")
_ALGORITHM = sha(b"CCR-033/A21/rebuild/3006/10000")
_LOCKS = ("quality_lock", "timing_lock", "review_lock")


def _root(value):
    # Sealed logical projections may contain multiple physical frames.
    h = hashlib.sha256()
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    for part in encoder.iterencode(value):
        h.update(part.encode())
    return h.hexdigest()


def _rows(source, ctx):
    observations = fields(source["observations"], "raw seen baseline")
    raw = observations["raw"]
    marks = fields(source["tracks"], "marks findings")
    checked, pos = [], 0
    require(len(observations["baseline"]) == len(raw) == len(observations["seen"]))
    for record, seen in zip(raw, observations["seen"], strict=True):
        require(seen["raw_ref"] == sha(encode(record)) and
                seen["observation"] == record["observation"] and
                seen["root"] == _root({k:v for k,v in seen.items() if k != "root"}))
        require(len(seen["rows"]) == len(record["rows"]))
        for i, detail in enumerate(seen["rows"]):
            require(pos < len(marks["marks"]), "INCOMPLETE")
            row = fields(marks["marks"][pos], "seen_ref answer mark layout")
            require(detail["row"] == row["mark"]["row"] == record["rows"][i]["id"] and
                    integer(detail["order"]) == i+1 and
                    sha(encode(dict(root=seen["root"],detail=detail))) == row["seen_ref"])
            checked.append(row["mark"])
            pos += 1
    require(pos == len(marks["marks"]))
    proof = findings.verify(source["S"], raw, ctx["expectations"], marks["findings"])
    return dict(source, observations=dict(raw=raw), tracks=dict(marks=checked, findings=proof))


def worker(source, context, domain):
    """V process. Rebuild mappings, clocks, disjoint evidence and grouped intervals."""
    fields(source, _INPUTS)
    ctx, _ = material(context, source, domain)
    frozen = source["F"]
    require(frozen["context_sha256"] == sha(context) and frozen["bootstrap"] == 3006 and
            frozen["seed"] == 3005 and frozen["versions"] == ctx["versions"])
    return reconstruct(_rows(source, ctx), ctx)


def _audit(records):
    """Reread each physical parent, including all index children and the slot journal."""
    from slots import slot_proof
    from views import verify_history
    c = records.release.c
    c.active()
    values = {k: records.original(k) for k in _INPUTS}
    context, frozen = records.release._material(), values["F"]
    domain = records.w.domain
    require(frozen["parent_refs"] == records.parents("F", ticket=True) and
            frozen["context_sha256"] == sha(context) and
            all(domain[k] == frozen[k] for k in domain), "CONFLICT")
    ctx = decode(context)
    groups = coverage(values["S"], primary_only=True)
    c.authority.check_roster(ctx["roles"], groups)
    histories = []
    for role in "AB":
        ballot = values[role]
        side = c.w.call("current", purpose="ballot_history", actor=role, ballot=sha(encode(ballot)))
        histories.append(verify_history(c, role, ballot, fields(side, "refs")["refs"]))
    binding = dict(parents=frozen["parent_refs"], history=histories, context=sha(context),
                   batch=domain["batch"], run=domain["run"], epoch=domain["epoch"],
                   blind_ref=ctx["blind_ref"], review=ctx["review"], versions=ctx["versions"])
    seal = c.w.call("current", purpose="freeze_material", binding=binding)
    fields(seal, "binding originals expires")
    require(encode(seal["binding"]) == encode(binding) and seal["originals"] == frozen["side_refs"]
            and histories == frozen["history"] and integer(seal["expires"]) >= frozen["expires"])
    require(records.release._observations_root == _root(values["observations"]) and
            records.release._marks_root == _root(values["tracks"]["marks"]) and
            records.release._findings_root == findings.root(values["tracks"]["findings"]), "CONFLICT")
    events = slot_proof(records, values["timing_collected"])
    links = [dict(root=records.at(k).ref(), receipt=records.at(k).receipt) for k in _INPUTS]
    anchor = sha(encode(dict(domain=domain, inputs=links, context=sha(context), events=events)))
    c.active()
    return values, context, anchor


def _check(c, peer, permit, kind):
    c.authority.reauthorize(peer, permit)
    signoff.operator(c._records, permit, kind)
    s = c._records.original("S")
    c.authority.check_roster(None, coverage(s, primary_only=True), permit=permit)


def inputs(c, peer, permit):
    """Give a single protected processor the private raw input set in controlled memory."""
    _check(c, peer, permit, "review_lock")
    records = c._records
    source, context, anchor = _audit(records)
    require(not hasattr(records, "_review_input"), "CONFLICT")
    records._review_input = (anchor, permit.scope, permit.connection)
    records._review_after = c.w.now().lower
    _check(c, peer, permit, "review_lock")
    return source, context, c.w.domain


def _proposal(records, result):
    fields(result, "quality tracks timing events")
    return dict(input_root=records._review_input[0], algorithm_ref=_ALGORITHM,
                recomputed_ref=sha(encode(result)))


def prepare(c, peer, permit, result):
    """Only a management-attested independent computation can enter the V lock."""
    _check(c, peer, permit, "review_lock")
    records = c._records
    require(hasattr(records, "_review_input") and not hasattr(records, "_review"), "DENIED")
    _, _, root = _audit(records)
    require(records._review_input == (root, permit.scope, permit.connection), "CONFLICT")
    proposal = _proposal(records, result)
    proof = signoff.proof(records, proposal, permit.scope)
    packet = dict(proposal, v_receipt=proof["receipt"], proof_ref=sha(encode(proof)),
                  recomputed=result)
    _check(c, peer, permit, "review_lock")
    records._review = encode(packet)
    return decode(records._review)


def _verify(records):
    require(hasattr(records, "_review") and hasattr(records, "_review_input"), "DENIED")
    source, _, anchor = _audit(records)
    packet = decode(records._review)
    proposal = _proposal(records, packet["recomputed"])
    require(anchor == packet["input_root"] and all(packet[k] == v for k, v in proposal.items()))
    proof = signoff.proof(records, proposal, records._review_input[1])
    require(packet["proof_ref"] == sha(encode(proof)) and packet["v_receipt"] == proof["receipt"])
    if "review_lock" in records.sequence:
        require(encode(records.original("review_lock")) == records._review and
                records.at("review_lock").approval.ticket["stage_no"] == proof["stage_no"], "CONFLICT")
    return packet, proof, source


def _different(a, b):
    if type(a) is not type(b):
        return True
    if type(a) is dict:
        return a.keys() != b.keys() or any(_different(a[k], b[k]) for k in a)
    if type(a) is list:
        return len(a) != len(b) or any(_different(x, y) for x, y in zip(a, b))
    return a != b


def differences(independent, first):
    """Compare all integers, placements, evidence, exact decimal strings and row order."""
    fields(first, "quality tracks timing events")
    return [key for key in ("quality", "tracks", "timing", "events")
            if _different(independent[key], first[key])]


def _report(records, packet, proof, source):
    from papers import processor
    records.check_next("verdict")
    quality = records.original("quality_lock")
    timing = records.original("timing_lock")
    binding = dict(domain={k:records.w.domain[k] for k in ("batch", "run", "epoch")},
                   parents=records.parents("quality_lock", ticket=True),
                   tracks_receipt=records.at("tracks").receipt,
                   context_ref=source["F"]["context_sha256"], result_ref=_root(quality))
    binding["domain"]["freeze"] = records.at("F").root.name
    original = records.w.call("current", purpose="first_score", binding=binding)
    fields(original, "binding processor_ref receipt expires")
    require(encode(original["binding"]) == encode(binding) and ident(original["receipt"])
            and sha(encode(original)) == records.release._first_score[0], "DENIED")
    require(proof["processor_ref"] not in (ident(original["processor_ref"]), ident(processor(records))),
            "DENIED")
    records.w.now().check(0, integer(original["expires"]))
    first = dict(**fields(quality["result"], "quality tracks"), timing=timing["timing"],
                 events=records.original("timing")["events"])
    delta = differences(packet["recomputed"], first)
    outcome = signoff.outcome(packet["recomputed"], delta, proof)
    return dict(outcome, domain=records.w.domain, version=source["F"]["versions"],
                locks={k:records.at(k).receipt for k in _LOCKS}, v_receipt=proof["receipt"],
                audience_ref=proof["audience_ref"], input_root=packet["input_root"])


def compare(c, peer, permit):
    """Only after recognition of V's lock can the two first results be compared."""
    _check(c, peer, permit, "verdict")
    records = c._records
    require(not hasattr(records, "_report"), "CONFLICT")
    packet, proof, source = _verify(records)
    value = _report(records, packet, proof, source)
    _check(c, peer, permit, "verdict")
    records._report = (encode(value), permit.scope, permit.connection)
    return decode(records._report[0])


def present(c, peer, permit, *, role, recipient, action="view"):
    """Only the bound managed destination may consume this one display projection."""
    _check(c, peer, permit, "verdict")
    records = c._records
    require(hasattr(records, "_report") and action == "view", "DENIED")
    saved, scope, connection = records._report
    require((scope, connection) == (permit.scope, permit.connection), "DENIED")
    packet, proof, source = _verify(records)
    value = _report(records, packet, proof, source)
    require(encode(value) == saved)
    request = dict(subject=permit.subject_ref, recipient=ident(recipient), role=role,
                   scope=scope, source=sha(saved), proof=proof)
    view, grant = audience.show(records, request, value, packet["recomputed"])
    _check(c, peer, permit, "verdict")
    if role == "chief":
        records._chief = (request, grant, sha(encode(view)))
        records._chief_after = c.w.now().lower
    return view


def verdict(c, peer, permit):
    _check(c, peer, permit, "verdict")
    records = c._records
    require(hasattr(records, "_chief") and records._report[2] == permit.connection, "DENIED")
    request, grant, view = records._chief
    audience.recheck(records, request, grant)
    return dict(decode(records._report[0]), summary_ref=view, grant_ref=sha(grant))


def validate_stage(records, kind, payload):
    records.check_next(kind)
    require(kind in ("review_lock", "verdict") and records.release.c._records is records)
    packet, proof, source = _verify(records)
    end = proof["valid_until"]
    if kind == "review_lock":
        require(records._review == encode(payload), "CONFLICT")
    else:
        require(hasattr(records, "_report") and hasattr(records, "_chief"), "DENIED")
        request, grant, view = records._chief
        report = _report(records, packet, proof, source)
        require(encode(report) == records._report[0] and
                encode(payload) == encode(dict(report, summary_ref=view, grant_ref=sha(grant))),
                "CONFLICT")
        end = min(end, audience.recheck(records, request, grant))
    return end


def before_recognition(records, permit, approval):
    """Repeat after confirmation. A removed event or withdrawn receipt stops publication."""
    packet, proof, source = _verify(records)
    end = proof["valid_until"]
    scope = records._review_input[1]
    if permit.kind == "verdict":
        require(encode(_report(records, packet, proof, source)) == records._report[0], "CONFLICT")
        request, grant, _ = records._chief
        end = min(end, audience.recheck(records, request, grant))
        scope = records._report[1]
    signoff.ticket(records, permit, approval, proof, scope)
    return end
