"""W1 metadata-only A22. No data-reader, file deletion or resume capability here."""
from authority import _validate as validate_registration
from budget import cleanup_deadline
from clock import Interval
from journal import Journal
from wire import Rejected, encode, fields, ident, integer, require, sha
from witness import Witness

_EMPTY = "0"*64
_SCOPE = "cleanup_ref first_access until scope baseline D V manager".split()


def _authority(domain, scope):
    return dict(purpose="exit_authority", scope=scope,
                digest=sha(encode(dict(domain=domain, scope=scope))))


def _initial(anchor):
    fields(anchor, "domain seq head occupied cleanup stop_seq stopped_at floor")
    require(integer(anchor["seq"]) == integer(anchor["stop_seq"]) == 0 and
            anchor["head"] == anchor["occupied"] == anchor["cleanup"] == _EMPTY and
            anchor["stopped_at"] is None, "CONFLICT")
    return integer(anchor["floor"])


def arm(w, data):
    """First reserve of this run. No grants, content or other operators in A22."""
    require(type(w) is Witness and not w.closed, "DENIED")
    _initial(w.anchor)
    live = w.call("current", purpose="registration")
    require(encode(live) == encode(data), "CONFLICT")
    root, plan, roles = live["root"], live["plan"], live["roles"]
    validate_registration(live, w.domain, plan["scope"], root["tool_ref"], w.now())
    scope = dict(cleanup_ref=plan["cleanup_ref"], first_access=root["first_access"],
                 until=plan["cleanup_until"], scope=plan["scope"], baseline=plan["baseline_ref"],
                 D=roles["D"], V=roles["V"], manager=plan["approvers"]["manager"],
                 registration=plan["registration_ref"], root=root["root_ref"],
                 limit=len(plan["prefix"]))
    _initial(w.anchor)
    return ident(w.call("reserve", **_authority(w.domain, scope))["reservation"])


def _original(cut, data):
    """Replay the provider's original W1 envelope, including the fresh nonce."""
    first = fields(data["first_hold"], "schema witness operation nonce expected fields")
    require(first["schema"] == "ccr032/1" and first["witness"] == "W1" and
            first["operation"] == "reserve" and len(ident(first["nonce"])) == 32)
    start = first["expected"]
    require(data["first_access"] <= _initial(start) <= cut["stopped_at"] and
            encode(start["domain"]) == encode(cut["domain"]), "CONFLICT")
    params = fields(first["fields"], "purpose scope digest")
    scope = fields(params["scope"], [*_SCOPE, "registration", "root", "limit"])
    require(ident(scope["registration"]) and ident(scope["root"]) and
            cut["seq"] <= integer(scope["limit"]) <= 20 and
            encode(params) == encode(_authority(cut["domain"], scope)) and
            encode({k: data[k] for k in _SCOPE}) == encode({k: scope[k] for k in _SCOPE}),
            "CONFLICT")
    return sha(encode(first))


def _cut(w):
    a = w.anchor
    require(w.closed and a["stop_seq"] == a["seq"]+1 and 0 <= a["seq"] <= 20, "DENIED")
    return {k:a[k] for k in ("domain", "seq", "head", "occupied", "stop_seq", "stopped_at")}


def _policy(w, cut):
    data = fields(w.call("inventory", purpose="exit_grant", cut=cut),
                  "cut cleanup_ref issued first_access until scope baseline D V manager "
                  "isolation_ref revoked_ref stop_ref reason first_hold")
    require(data["cut"] == cut and data["scope"] in ("05.3", "05.5")
            and integer(data["issued"]) <= integer(data["first_access"]) <= cut["stopped_at"])
    require(len({ident(data[k]) for k in ("D","V","manager")}) == 3)
    require(len({ident(data[k]) for k in ("isolation_ref","revoked_ref","stop_ref")}) == 3)
    ident(data["cleanup_ref"])
    ident(data["baseline"])
    ident(data["reason"])
    if data["reason"] == "final":
        require(cut["seq"] == 20 and data["scope"] == "05.5")
    at = cut["stopped_at"]
    limit = cleanup_deadline(Interval(at, at), integer(data["until"]))
    w.cleanup_now().check(at, limit)
    return data, limit


def _retirement(cut, grant, item):
    limit = cleanup_deadline(Interval(cut["stopped_at"], cut["stopped_at"]), grant["until"])
    return dict(cut=cut, cleanup_ref=grant["cleanup_ref"], item=item, expires=limit)


def _disposed(cut, grant, item, proof, previous, floor, anchor):
    """Rebuild a disposed row's W1 request and answer without any original content."""
    fields(proof, "nonce expected disposed_at")
    nonce = ident(proof["nonce"])
    require(len(nonce) == 32 and all(c in "0123456789abcdef" for c in nonce))
    expected = proof["expected"]
    stamp = integer(expected["floor"])
    require(floor <= stamp <= anchor["floor"] and
            expected == dict(anchor, cleanup=previous, floor=stamp), "CONFLICT")
    # Preserve the witnessed key order, including the original held item.
    held = dict(item, state="held", disposal=None)
    binding = _retirement(cut, grant, held)
    disposed_at = integer(proof["disposed_at"])
    require(stamp <= disposed_at <= anchor["floor"] and disposed_at < binding["expires"])
    request = dict(schema="ccr032/1", witness="W1", operation="dispose", nonce=nonce,
                   expected=expected, fields=dict(purpose="retire", binding=binding))
    result = dict(binding=binding, receipt=item["disposal"], disposed_at=disposed_at)
    return sha(encode(dict(prior=previous, request=sha(encode(request)), result=result))), disposed_at


def _inventory(journal, cut, grant):
    """Rebuild both independent roots, including non-file holds and partial exits."""
    w = journal.w
    anchor = w.anchor
    physical = {r["reservation"]:r for r in journal.metadata()}
    first = _original(cut, grant)
    prior, manifest, entries, known = _EMPTY, _EMPTY, {}, set()
    cleanup, floor = _EMPTY, cut["stopped_at"]
    while True:
        page = fields(w.call("inventory", purpose="exit_register", offset=len(entries),
                             cleanup_ref=grant["cleanup_ref"], cut=cut),
                      "cut offset rows more")
        require(page["cut"] == cut and integer(page["offset"]) == len(entries)
                and type(page["rows"]) is list and type(page["more"]) is bool
                and (page["rows"] or not page["more"]))
        for raw in page["rows"]:
            item = fields(raw, "request reservation category object_ref state disposal", "proof").copy()
            proof = item.pop("proof", None)
            key = ident(item["reservation"])
            request = item["request"]
            require(key not in entries and type(request) is str and len(request) == 64
                    and all(ch in "0123456789abcdef" for ch in request))
            if not entries:
                require(request == first and item["category"] == "control", "CONFLICT")
            prior = sha(encode(dict(prior=prior, request=request, result=dict(reservation=key))))
            require(item["category"] in ("custody","workspace","worker","judgment","draft",
                                         "audience","slot","control","observation","trigger"))
            state = item["state"]
            done = state == "disposed"
            require((done and ident(item["disposal"])) or
                    (state == "held" and item["disposal"] is None))
            if done:
                # The writer retires in reservation order. Never accept a gap
                # or a reported disposition detached from the independent root.
                require(len(known) == len(entries) and item["disposal"] not in known)
                cleanup, floor = _disposed(cut, grant, item, proof, cleanup, floor, anchor)
                known.add(item["disposal"])
            else:
                require("proof" not in raw)
            disk = physical.pop(key, None)
            if item["category"] == "custody":
                require(disk and disk["object_ref"] == item["object_ref"] and
                        disk["status"] == state and disk["disposal"] == item["disposal"])
                require(disk["physical"] in ("missing","temp","final"))
                if done or disk["binding"] is None:
                    require(disk["physical"] == "missing")
                else:
                    require(disk["physical"] in ("temp","final"), "INCOMPLETE")
            else:
                require(disk is None and item["object_ref"] is None)
            entries[key] = item
            manifest = sha(encode(dict(prior=manifest, item=item, physical=disk)))
        if not page["more"]:
            break
    require(entries and not physical and prior == cut["occupied"] and _cut(w) == cut and
            cleanup == anchor["cleanup"] == w.anchor["cleanup"], "INCOMPLETE")
    return entries, manifest, floor


def _verify_receipts(w, grant, record, limit, acknowledgments, last_floor):
    response = fields(w.call("inventory", purpose="exit_signatures", record=record),
                      "record signatures exit_ref")
    require(response["record"] == record and type(response["signatures"]) is list)
    now = w.cleanup_now()
    lower = max(record["cut"]["stopped_at"], last_floor)
    ids = set(acknowledgments)
    times = {}
    for role, row in zip(("D", "V", "manager"), response["signatures"], strict=True):
        fields(row, "role signer binding receipt at")
        require(row["role"] == role and row["signer"] == grant[role]
                and row["binding"] == sha(encode(record)) and ident(row["receipt"]) not in ids
                and lower <= integer(row["at"]) <= now.lower and row["at"] < limit)
        ids.add(row["receipt"])
        times[role] = row["at"]
    require(times["manager"] >= max(times["D"], times["V"]))
    ref = ident(response["exit_ref"])
    require(ref not in ids and response == w.call("inventory", purpose="exit_signatures",
                                                   record=record), "CONFLICT")
    return ref, times


def _reconcile(journal):
    w = journal.w
    cut = _cut(w)
    grant, limit = _policy(w, cut)
    before, _, _ = _inventory(journal, cut, grant)
    require(_policy(w, cut) == (grant, limit))
    receipts = {r["disposal"] for r in before.values() if r["state"] == "disposed"}
    for key, item in before.items():
        if item["state"] == "disposed":
            continue
        w.cleanup_now().check(cut["stopped_at"], limit)
        # The management actor must recheck both identity and the approved
        # scope at disposal. Never ask it to interpret a path or remove a tree.
        binding = _retirement(cut, grant, item)
        floor = w.anchor["floor"]
        ack = fields(w.call("dispose", purpose="retire", binding=binding), "binding receipt disposed_at")
        at = integer(ack["disposed_at"])
        require(floor <= at <= w.anchor["floor"] and at < limit and
                encode(ack) == encode(dict(binding=binding, receipt=ack["receipt"], disposed_at=at)) and
                ident(ack["receipt"]) not in receipts)
        receipts.add(ack["receipt"])
        before[key] = dict(item, state="disposed", disposal=ack["receipt"])
    after, final, last_floor = _inventory(journal, cut, grant)
    require(after == before and len(after) == len(receipts))
    record = dict(cut=cut, root=w.anchor["cleanup"], grant=sha(encode(grant)),
                  expected=len(before), disposed=len(after), residual=0, inventory=final,
                  revoked_ref=grant["revoked_ref"], isolation_ref=grant["isolation_ref"])
    ref, times = _verify_receipts(w, grant, record, limit, receipts, last_floor)
    require(_inventory(journal, cut, grant) == (after, final, last_floor) and
            _policy(w, cut) == (grant, limit) and record["root"] == w.anchor["cleanup"])
    domain = cut["domain"]
    batch = {k:domain[k] for k in ("batch", "run", "epoch", "version")}
    return dict(receipt=dict(**batch, scope=grant["scope"], baseline=grant["baseline"],
                             exit_ref=ref), record=record, times=times,
                outcome="retired" if grant["reason"] == "final" else "invalidated")


def retire(journal):
    require(type(journal) is Journal and journal.w.closed, "DENIED")
    try:
        return _reconcile(journal)
    except Exception:
        try:
            journal.w.call("inventory", purpose="quarantine", cut=_cut(journal.w))
        except Exception:
            pass  # Locally remains closed even when reporting is impossible.
        raise Rejected("INCOMPLETE") from None
