"""A22 reconciles stop metadata and independent external clearance receipts.

This module has no path, content, reader, deletion or signing API. Custodians
clear approved copies outside the journal and attest each opaque allocation.
Protected records remain available under the A06 cleanup authority alone.
"""
from wire import Rejected, decode, encode, fields, ident, integer, require, sha
from stop import StopLedger

# Entries name authorized *copies*. There is no category for user originals.
COPIES = ("custody_copies", "mapping_copies", "drafts", "answers", "handoffs",
          "sessions", "temporary", "cache")
CATEGORIES = ("journal", "pending", "derived", *COPIES)


def _ids(items):
    require(type(items) is list and len(items) == len(set(items)))
    return {ident(k) for k in items}


def _stop(events):
    # Withdrawal after a normal review has its own effective time and recall.
    return sha(encode(dict(events=[dict(row, affected_refs=list(row["affected_refs"]))
                                   for row in events])))


def _policy(stops, first, row):
    fields(row, "stage mode batch run epoch scope_ref approved_at cleanup_until "
           "owner chief custodian verifier")
    require(row["stage"] == "A06" and row["mode"] == "E" and row["batch"] == first["batch"])
    require(integer(row["epoch"], 1) + 1 == first["epoch"])
    ident(row["scope_ref"])
    ident(row["run"])
    require(len({ident(row[k]) for k in ("owner", "chief", "custodian", "verifier")}) == 4)
    require(integer(row["approved_at"]) <= stops.window.first_access <= first["effective_at"])
    require(row["cleanup_until"] is None or
            integer(row["cleanup_until"]) > row["approved_at"])
    require(row["cleanup_until"] == stops.window.cleanup_until)
    due = stops.window.due(first["effective_at"])
    require(due == first["cleanup_until"])
    return due


def _journal(inventory, policy):
    fields(inventory, "state batch run epoch committed tip claims pending")
    require(ident(inventory["batch"]) == policy["batch"] and
            ident(inventory["run"]) == policy["run"] and
            integer(inventory["epoch"], 1) == policy["epoch"])
    require(inventory["state"] == "cleanup_only")
    active = integer(inventory["committed"])
    pending = integer(inventory["pending"])
    claims = inventory["claims"]
    require(pending <= 1 and len(_ids(claims)) == active + pending)
    return claims[:active], claims[active:], ident(inventory["tip"])


def _snapshot(inventory):
    # Bind the exact recovered identities, sequence, tip and ordered claims.
    # Map order has no meaning whereas the order of claims is significant.
    if inventory is None:
        return None
    names = "state batch run epoch committed tip claims pending".split()
    fields(inventory, names)
    return sha(encode({key: inventory[key] for key in names}))


def _reconcile(policy, events, manifest, inventory, row):
    """Compare with the separately protected inventory, including uncommitted claims."""
    fields(row, "scope_ref stop_ref tip allocated cleared notice_ref")
    allocated = fields(row["allocated"], CATEGORIES)
    cleared = fields(row["cleared"], CATEGORIES)
    # The registered allocation manifest belongs to the original stop, not a
    # later recall. It is protected separately from D's clearance statements.
    fields(manifest, "policy_ref first_stop_ref journal inventory_ref allocated_ref")
    require(manifest["policy_ref"] == sha(encode(policy)) and
            manifest["first_stop_ref"] == _stop(events[:1]) and
            manifest["allocated_ref"] == sha(encode(allocated)) and
            manifest["inventory_ref"] == _snapshot(inventory))
    if manifest["journal"] == "not_created":
        require(inventory is None)
        committed, pending, tip = [], [], None
    else:
        require(manifest["journal"] == "created" and inventory is not None)
        committed, pending, tip = _journal(inventory, policy)
    require(row["scope_ref"] == policy["scope_ref"] and row["tip"] == tip)
    require(allocated["journal"] == committed and allocated["pending"] == pending)
    known = set(committed + pending)
    require(_ids(allocated["derived"]) == set(events[-1]["affected_refs"]) - known)
    seen, counts = set(), {}
    for key in CATEGORIES:
        items = _ids(allocated[key])
        done = _ids(cleared[key])
        require(not (items & seen) and done <= items)
        seen.update(items)
        counts[key] = (len(items), len(done), len(items - done))
    return [{k: count[index] for k, count in counts.items()} for index in range(3)]


def _receipt(row, actor, digest, previous, lower, now):
    if row is None:
        return None
    fields(row, "actor receipt_ref issue_ref previous signed_at")
    require(row["actor"] == actor and row["previous"] == previous and
            row["issue_ref"] == digest and ident(row["receipt_ref"]) != previous and
            lower <= integer(row["signed_at"]) <= now)
    return dict(receipt_ref=row["receipt_ref"], signed_at=row["signed_at"])


def closeout(stops, inventory, *, read_policy, read_manifest, read_clearance, read_receipt, clock):
    """Read A06, current protected clearance metadata, and D then V attestations.

    read_manifest is an independent protected first-stop record of the original
    A06 policy, journal state and allocation register. It must not be assembled
    from the recovered inventory or from D's statements during clearance.
    """
    try:
        require(type(stops) is StopLedger and stops.events)
        events = stops.events
        first, last = events[0], events[-1]
        pinned = encode(read_policy())
        policy = decode(pinned)
        due = _policy(stops, first, policy)
        scope, stamp = policy["scope_ref"], _stop(events)
        original = encode(read_manifest())
        manifest = decode(original)
        established = encode(read_clearance())
        raw = decode(established)
        recovered = decode(encode(dict(inventory=inventory)))["inventory"]
        require(raw["stop_ref"] == stamp and _snapshot(stops.journal_state) == _snapshot(recovered))
        expected, cleared, residual = _reconcile(policy, events, manifest, recovered, raw)
        now = integer(clock())
        require(first["effective_at"] <= last["effective_at"] <= now)
        recall = last["reason_code"] != "reviewed" and bool(last["affected_refs"])
        notice = raw["notice_ref"]
        if notice is not None:
            ident(notice)
        pending = stops.pending
        outstanding = sorted(pending)
        if recall and not notice and "notify" not in outstanding:
            outstanding.append("notify")
        # Signatures cover exact objects and evidence, not merely equal counts.
        issue = sha(encode(dict(policy=sha(pinned), manifest=sha(original),
                                clearance=sha(established), due_at=due, outstanding=outstanding)))
        d = _receipt(read_receipt("D", issue), policy["custodian"], issue, None,
                     last["effective_at"], now)
        v = None
        if d is not None:
            v = _receipt(read_receipt("V", issue), policy["verifier"], issue,
                         d["receipt_ref"], d["signed_at"], now)
        require(pinned == encode(read_policy()) and established == encode(read_clearance()))
        require(original == encode(read_manifest()) and
                _snapshot(stops.journal_state) == _snapshot(inventory) == manifest["inventory_ref"])
        require(stops.events == events and stops.pending == pending)
        signed_clean = bool(v) and not outstanding and not any(residual.values())
        # Preserve a historical timely closure. A late second signature never
        # repairs a missed deadline, even if all objects have since cleared.
        late = (v["signed_at"] if signed_clean else now) > due
        status = "cleanup_overdue" if late else "closed" if signed_clean else "cleanup_only"
        return dict(stop_ref=stamp, scope_ref=scope, status=status, due_at=due,
                    expected=expected, cleared=cleared, residual=residual,
                    notice_ref=notice, pending=outstanding, d_receipt=d, v_receipt=v,
                    action="none" if signed_clean and not late else "isolate_and_report",
                    stopped_at=first["effective_at"], recalled=bool(recall))
    except Exception:
        raise Rejected("DENIED") from None
