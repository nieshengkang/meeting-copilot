"""W authority client. Neither a registration source nor an issuer.

The host first binds a one-shot management launch and verifies the distribution.
Only current() on that very witness supplies the installation's W registration.
All names below are opaque management references, never employee or path data.
"""
from functools import wraps
from threading import Event, Lock

from approvals import Approval, binding, verified
from budget import deadline
from handoff import Handoff
from permits import ROLES, Permit, intent, intersection, names
from stages import ORDER
from wire import Rejected, encode, fields, ident, integer, require, sha
from witness import Witness

_ROOT = ("batch run purpose device_ref tool_ref mode root_ref zone first_access "
         "expires retention epoch status approver_refs")
_PLAN = ("scope profile prefix approval_ref baseline_ref registration_ref startup version "
         "cleanup_ref cleanup_until not_before expires origin approvers qualification_ref review")


def _validate(data, domain, scope, tool_ref, now):
    fields(data, "root plan roles groups")
    root = fields(data["root"], _ROOT)
    plan = fields(data["plan"], _PLAN)
    require(root["mode"] == "W" and root["purpose"] == "rehearsal" and root["status"] == "active")
    require(ident(tool_ref) == root["tool_ref"] and ident(root["root_ref"]))
    require(integer(root["epoch"], 1) == domain["epoch"])
    require(all(root[k] == domain[k] for k in ("batch", "run", "device_ref")))
    require(all(integer(plan[k], 1) == domain[k] for k in ("startup", "version")))
    require(scope == plan["scope"] and scope in ("05.3", "05.5"))
    for key in ("approval_ref", "baseline_ref", "registration_ref", "cleanup_ref"):
        ident(plan[key])
    roles = fields(data["roles"], list(ROLES))
    approvers = fields(plan["approvers"], "rights chief manager reviewer")
    names([*roles.values(), *approvers.values()])
    require(names(root["approver_refs"]) == {approvers["rights"], approvers["chief"]})
    groups = data["groups"]
    require(type(groups) is dict and groups)
    for group, row in groups.items():
        ident(group)
        fields(row, "sources copy_version")
        names(row["sources"])
        ident(row["copy_version"])
    # The provider attests the actual copy chain in the protected W origin
    # ledger. A label on a business envelope cannot supply this binding.
    origin = fields(plan["origin"], "mode lane batch run delivery_ref manifest")
    require(origin["mode"] == "W" and origin["lane"] == "synthetic")
    require(all(origin[k] == domain[k] for k in ("batch", "run")))
    require(ident(origin["delivery_ref"]) and origin["manifest"] == sha(encode(groups)))
    prefix = plan["prefix"]
    require(type(prefix) is list and len(prefix) <= len(ORDER))
    swapped = (ORDER[0], ORDER[2], ORDER[1], *ORDER[3:])
    require(tuple(prefix) in (ORDER[:len(prefix)], swapped[:len(prefix)]))
    if scope == "05.5":
        review = fields(plan["review"], "scope reviewer_ref review_ref batch run decision")
        require(plan["profile"] == "full" and len(prefix) == len(ORDER))
        require(review["scope"] == "05.4" and review["decision"] == "accepted")
        require(review["reviewer_ref"] == approvers["reviewer"] and ident(review["review_ref"]))
        require(all(ident(review[k]) != domain[k] for k in ("batch", "run")))
    else:
        require(plan["review"] is None and len(prefix) < len(ORDER))
        require(plan["profile"] == "pilot" or (plan["profile"] == "qualification" and not prefix))
    if prefix:
        ident(plan["qualification_ref"])
    else:
        require(plan["qualification_ref"] is None)
    end = deadline(root["first_access"], root["zone"], root["expires"], root["retention"],
                   plan["expires"], plan["cleanup_until"])
    now.check(root["first_access"], end)
    now.check(plan["not_before"], end)
    return end


def _denied(method):
    @wraps(method)
    def wrapped(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except Exception:
            raise Rejected("DENIED") from None
    return wrapped


class Authority:
    @_denied
    def __init__(self, witness, *, scope, tool_ref, stop):
        require(type(witness) is Witness and callable(stop))
        self._w, self._stop = witness, stop
        self._scope, self._tool_ref = scope, tool_ref
        self._pin, self._lost, self._lock = None, Event(), Lock()
        self._bindings = {}
        self._pilot_drill = self._scenario_until = None
        self._confirmed, self._tickets = {}, {}
        self._registration()

    def _fail(self):
        with self._lock:
            if self._lost.is_set():
                return
            self._lost.set()
        self._stop("authority")

    def _call(self, operation, **params):
        require(not self._lost.is_set())
        try:
            reply = self._w.call(operation, **params)
            require(not self._lost.is_set())
            return reply
        except Exception:
            self._fail()
            raise

    def _registration(self):
        try:
            data = self._call("current", purpose="registration")
            end = _validate(data, self._w.domain, self._scope, self._tool_ref, self._w.now())
            pin = sha(encode(data))
            with self._lock:
                require(self._pin in (None, pin) and not self._lost.is_set())
                self._pin = pin
                limit = self._scenario_until
            if limit is not None:
                end = min(end, limit)
                self._w.now().check(data["root"]["first_access"], end)
            return data, end
        except Exception:
            self._fail()
            raise

    @_denied
    def current(self):
        root = self._registration()[0]["root"]
        return root["batch"], root["run"], root["epoch"], root["device_ref"]

    @_denied
    def check_roster(self, roles, group_sources, *, permit=None):
        data = self._registration()[0]
        require(type(group_sources) is dict and group_sources)
        if permit is not None:
            self._renew(permit)
            require(group_sources.keys() == set(permit.groups))
        if permit is None or roles is not None:
            require(roles == data["roles"])
        for group, row in group_sources.items():
            registered = data["groups"][ident(group)]
            require(names(row["sources"]) == names(registered["sources"]))
            require(row["copy_version"] == registered["copy_version"])
        return True

    def _peer(self, peer, data):
        require(type(peer) is Handoff)
        require(peer.verify() == data["roles"][peer.role] and peer.entry.desktop is not None)
        for key in ("batch", "run", "epoch", "device_ref"):
            require(getattr(peer, key) == data["root"][key])
        return peer.role

    def _permit(self, data, end, query, connection):
        # Page large grant tables without splitting an intersection across
        # principals or versions. The provider binds pages to this exact cut.
        grants, manifest = [], None
        for _ in range(1024):
            page = self._call("current", purpose="permission", pin=self._pin,
                              request=query, connection=connection, offset=len(grants))
            fields(page, "pin offset grants more manifest")
            if manifest is None:
                manifest = page["manifest"]
            require(type(manifest) is str and page["manifest"] == manifest)
            require(page["pin"] == self._pin and integer(page["offset"]) == len(grants))
            require(type(page["grants"]) is list and page["grants"] and type(page["more"]) is bool)
            grants.extend(page["grants"])
            if not page["more"]:
                require(sha(encode(dict(grants=grants))) == manifest)
                return intersection(data, query, grants, self._w.now(), end, self._pin,
                                    connection)
        raise Rejected("INCOMPLETE")

    @staticmethod
    def _connection(peer):
        require(type(peer) is Handoff)
        entry = peer.entry
        return sha(encode(dict(launch=entry.launch, handoff=entry.handoff,
                               request=entry.request, instance=entry.instance)))

    @_denied
    def authorize(self, peer, stage, action, group, fields, *, audience=None,
                  kind=None, object_ref=None):
        data, end = self._registration()
        role = self._peer(peer, data)
        require(peer.entry.action == action)
        connection = self._connection(peer)
        drill = None
        if self._pilot_drill is not None:
            trigger, count, _ = self._pilot_drill
            if self._w.seq == count and peer.entry.kind is None:
                drill = trigger
        query = intent(data, role, stage, action, group, fields, audience, kind, object_ref,
                       drill=drill)
        require(peer.entry.kind is None or peer.entry.kind == query["kind"])
        with self._lock:
            previous = self._bindings.get(connection)
            # A different task needs a fresh handoff. An initial denial does
            # not establish a grant and is not evidence of revocation.
            require(previous is None or previous[1] == query)
        try:
            permit = self._permit(data, end, query, connection)
            require(self._peer(peer, data) == permit.role)
            with self._lock:
                require(not self._lost.is_set())
                bound = self._bindings.setdefault(connection, (permit, query))
                require(bound == (permit, query))
            return permit
        except Exception:
            if previous is not None:
                self._fail()
            raise

    def _renew(self, permit, peer=None):
        require(type(permit) is Permit)
        with self._lock:
            original, query = self._bindings[permit.connection]
            require(permit == original)
        try:
            data, end = self._registration()
            if peer is not None:
                require(self._peer(peer, data) == permit.role)
            fresh = self._permit(data, end, query, permit.connection)
            if peer is not None:
                require(self._peer(peer, data) == permit.role)
            require(fresh == original and not self._lost.is_set())
            return fresh
        except Exception:
            # Losing a previously verified right closes the whole run, not just
            # this connection. No later restoration of bytes may revive it.
            self._fail()
            raise

    @_denied
    def reauthorize(self, peer, permit):
        require(type(permit) is Permit and self._connection(peer) == permit.connection)
        return self._renew(permit, peer)

    @_denied
    def confirm(self, peer, permit, kind, ticket_ref=None, *, stage_no, parents,
                content_ref, audience=None):
        self.reauthorize(peer, permit)
        require(kind in self._registration()[0]["plan"]["prefix"], "DENIED")
        request = binding(self._w.domain, permit, kind, stage_no, parents, content_ref, audience)
        if ticket_ref is not None:
            ident(ticket_ref)
        requested = sha(encode(request))
        with self._lock:
            previous = self._confirmed.get(permit.connection)
            if previous is not None:
                require(ticket_ref in (None, previous) and self._tickets[previous][0] == requested)
        try:
            payload = self._call("confirm", request=request, ticket_ref=ticket_ref)
            data = self._registration()[0]
            self.reauthorize(peer, permit)
            fresh = verified(data, request, ticket_ref, payload, self._w.now(), permit.expires)
            ref = fresh.ticket["ticket_ref"]
            with self._lock:
                require(not self._lost.is_set())
                require(self._confirmed.setdefault(permit.connection, ref) == ref)
                proof = (requested, fresh.scope)
                require(self._tickets.setdefault(ref, proof) == proof)
            return fresh
        except Exception:
            if previous is not None:
                self._fail()
            raise

    @_denied
    def reconfirm(self, peer, permit, approval):
        require(type(permit) is Permit and type(approval) is Approval)
        ref = ident(approval.ticket["ticket_ref"])
        req = approval.request
        with self._lock:
            require(self._tickets.get(ref) == (sha(encode(req)), approval.scope))
        try:
            fresh = self.confirm(peer, permit, req["kind"], ref, stage_no=req["stage_no"],
                                 parents=req["parents"], content_ref=req["content_ref"],
                                 audience=req["audience"])
            require(fresh == approval)
            return fresh
        except Exception:
            # The external stop callback can fail. _fail closes local access
            # first so neither this approval nor its handoff can be reused.
            self._fail()
            raise

    @_denied
    def rejected_drill(self, peer, permit, *, stage_no, parents, content_ref, ticket_ref):
        """Verify the nominated negative, without issuing an Approval or caching a ticket."""
        self.reauthorize(peer, permit)
        data, end = self._registration()
        trigger, length, manifest = self._pilot_drill
        kind = permit.kind
        require(data["plan"]["scope"] == "05.3" and self._w.seq == length
                and (trigger, length, kind) in {
                    ("wrong_ticket", 9, "start_quality"), ("wrong_ticket", 13, "start_timing"),
                    ("wrong_signature", 19, "verdict")} and peer.entry.kind is None)
        request = binding(self._w.domain, permit, kind, stage_no, parents, content_ref, None)
        payload = self._call("confirm", request=request, ticket_ref=ident(ticket_ref))
        self.reauthorize(peer, permit)
        # A provider gap, failed RPC, or unrelated negative is not this exercise.
        actual = ident(payload["ticket"]["ticket_ref"])
        if trigger == "wrong_ticket":
            require(actual != ticket_ref)
            verified(data, request, actual, payload, self._w.now(), min(end, permit.expires))
        else:
            signer = fields(payload, "ticket receipts")["receipts"][-1]
            require(payload["ticket"]["ticket_ref"] == ticket_ref and signer["signer"]=="chief"
                    and ident(signer["subject_ref"]) != data["plan"]["approvers"]["chief"])
            # Local validation negative control only. It is never retained or
            # used to produce a grant. Reject unrelated defects in the sample.
            from copy import deepcopy
            control = deepcopy(payload)
            control["receipts"][-1]["subject_ref"] = data["plan"]["approvers"]["chief"]
            verified(data, request, ticket_ref, control, self._w.now(), min(end, permit.expires))
        try:
            verified(data, request, ticket_ref, payload, self._w.now(), min(end, permit.expires))
        except Rejected:
            self.reauthorize(peer, permit)
            receipt = self._call("reserve", purpose="drill_rejection", scenario=manifest,
                                 trigger=trigger, request=sha(encode(request)),
                                 challenge=sha(encode(payload)), after=self._w.head)
            return ident(receipt["reservation"])
        raise Rejected("CONFLICT")
