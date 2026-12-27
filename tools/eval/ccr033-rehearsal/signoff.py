"""A21 detached V lock and chief ticket. No local signing capability."""
from approvals import digest
from wire import encode, fields, ident, integer, require, sha


COLUMNS = {"review_lock": {"source", "proof", "marks", "events", "paper", "version"},
           "verdict": {"count", "proof"}}


def operator(records, permit, kind):
    require(permit.kind == kind and permit.stage == "A21" and permit.role == permit.audience == "V"
            and COLUMNS[kind] == permit.fields, "DENIED")
    records.check_next(kind)
    c = records.release.c
    c.active()
    c.authority._renew(permit)
    data, _ = c.authority._registration()
    require(permit.subject_ref == data["roles"]["V"], "DENIED")
    return data


def risks(rows):
    require(type(rows) is list)
    seen, unresolved = set(), set()
    for row in rows:
        fields(row, "risk_ref level state")
        require(ident(row["risk_ref"]) not in seen and row["level"] in
                ("blocker", "high", "medium", "low") and row["state"] in ("open", "closed"))
        seen.add(row["risk_ref"])
        if row["state"] == "open" and row["level"] in ("blocker", "high"):
            unresolved.add("unresolved_" + row["level"])
    return unresolved


def proof(records, proposal, scope):
    """Ask for an existing V signature over this recomputation, never for a new one."""
    w = records.w
    data, end = records.release.c.authority._registration()
    first = records.at("timing_lock")
    binding = dict(domain=w.domain, stage="A21", action="reconcile", decision="sealed",
                   subject=data["roles"]["V"], scope=ident(scope), proposal=sha(encode(proposal)),
                   parents=records.parents("review_lock", ticket=True),
                   locks=[records.at(k).receipt for k in ("quality_lock", "timing_lock")],
                   after=first.seq, head=first.head)
    row = w.call("current", purpose="review_proof", binding=binding)
    fields(row, "binding processor_ref independence_ref receipt stage_no signed_at valid_until "
                "audience_ref risks")
    require(encode(row["binding"]) == encode(binding), "DENIED")
    require(integer(row["stage_no"]) > first.approval.ticket["stage_no"])
    actors = set(data["roles"].values()) | set(data["plan"]["approvers"].values())
    first_processors = (records.release._first_score[1], records.release._time_processor)
    require(ident(row["processor_ref"]) not in actors and
            row["processor_ref"] not in first_processors, "DENIED")
    require(len({ident(row[k]) for k in ("receipt","independence_ref","audience_ref")}) == 3)
    require(row["receipt"] not in binding["locks"])
    risks(row["risks"])
    issued = integer(row["signed_at"])
    require(max(x["approved_at"] for x in first.approval.receipts) <= issued
            and records._review_after <= issued, "DENIED")
    w.now().check(issued, min(end, integer(row["valid_until"])))
    return row


def ticket(records, permit, approval, proof_row, expected_scope):
    """Authority already verified detached signatures. Bind them to the actual order."""
    kind = permit.kind
    data = operator(records, permit, kind)
    request = approval.request
    ticket = approval.ticket
    require(request["scope_ref"] == permit.scope == expected_scope and
            request["subject_ref"] == permit.subject_ref and request["kind"] == kind and
            request["audience"] == "V" and request["action"] == permit.action and
            request["parents"] == records.parents(kind, ticket=True), "DENIED")
    digest(request["content_ref"])
    signed = proof_row["signed_at"]
    if kind == "review_lock":
        require(ticket["stage_no"] == proof_row["stage_no"] and
                ticket["valid_from"] <= signed, "DENIED")
    else:
        review = records.at("review_lock")
        require(ticket["stage_no"] > proof_row["stage_no"] == review.approval.ticket["stage_no"]
                and ticket["ticket_ref"] != review.approval.ticket["ticket_ref"], "DENIED")
        rows = approval.receipts
        require(len(rows) >= 2 and rows[0]["signer"] == "V" and rows[-1]["signer"] == "chief"
                and permit.subject_ref == rows[0]["subject_ref"] != rows[-1]["subject_ref"] ==
                data["plan"]["approvers"]["chief"], "DENIED")
        require(signed <= rows[0]["approved_at"] <= rows[-1]["approved_at"]
                and records._chief_after <= rows[-1]["approved_at"], "DENIED")
        old = {r["receipt_ref"] for r in review.approval.receipts} | {proof_row["receipt"]}
        require(old.isdisjoint(r["receipt_ref"] for r in rows), "CONFLICT")
    records.w.now().check(signed, min(approval.expires, proof_row["valid_until"]))


def outcome(rebuilt, discrepancies, proof):
    """Business findings from this simulation only. Neither a W check nor an A05 vote."""
    missing = risks(proof["risks"])
    failures = set()
    for kind in ("quality", "timing", "tracks"):
        missing.update(rebuilt[kind]["missing"])
        failures.update(rebuilt[kind]["failures"])
    if discrepancies:
        failures.add("discrepancy")
    coverage = {name: dict(required=sum(x["required"] for x in scenarios.values()),
                            missing=sum(x["missing"] for x in scenarios.values()),
                            attempts=sum(x["attempts"] for x in scenarios.values()))
                for name, scenarios in rebuilt["tracks"]["tracks"].items()}
    return dict(mode="W", real_verdict="NOT_EXECUTED", release=False,
                status="FAIL" if failures else "NOT_EXECUTED" if missing else "PASS",
                missing=sorted(missing), failures=sorted(failures), differences=discrepancies,
                risks=proof["risks"], coverage=coverage, invalidation="entire_run")
