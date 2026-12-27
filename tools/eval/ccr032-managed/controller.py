"""Private control entry for one isolated engineering batch.

Only the hosting process supplies the trusted readers, current OS-bound
handoff, stop callbacks and protected working root. No command line, request
or environment value can switch the registration or open a managed run.
"""
from secrets import token_hex
from threading import Lock

from channel import Handoff
from journal import Journal
from registry import Registry
from stages import POLICY, Stages, references
from stop import StopLedger, Window
from watchdog import Monitor
from wire import KINDS, Rejected, decode, encode, fields, ident, integer, require, sha


class Controller:
    def __init__(self, root, *, batch, run, epoch, device_ref, window, resolve_ticket,
                 registry, clock, screen, terminate, notify, validate):
        require(isinstance(window, Window) and callable(validate), "DENIED")
        self._validate = validate
        self.batch, self.run = ident(batch), ident(run)
        self.epoch, self.device_ref = integer(epoch, 1), ident(device_ref)
        self._root, self._resolve_ticket = root, resolve_ticket
        require(type(registry) is Registry)
        self._registry, self._clock = registry, clock
        self._last, self._clock_lock = window.first_access, Lock()
        self._writer, self._active = Lock(), None
        self._queries = {}
        self._release = self._pending = self._signatures = self._watched_slot = None
        self.journal = self.stages = None
        self.stops = StopLedger(batch, epoch, window, run=self.run, mask=screen, terminate=terminate,
                                seal=self._seal, notify=notify)
        self._monitor = Monitor(self._probe, self.stop)

    def __enter__(self):
        require(self.journal is None, "DENIED")
        try:
            self._probe()
            self._monitor.start()
            # Install the cleanup anchor before creation. Failure in the middle
            # must never be mistaken for an empty, unstarted journal.
            self.stops.bind_journal(lambda: self.journal.inventory())
            self.journal = Journal(self._root, batch=self.batch, run=self.run, epoch=self.epoch,
                                   guard=self.guard, clock=self.now)
            self.stages = Stages(self.journal, self._resolve_ticket)
            self.guard()
            return self
        except Exception:
            self.stop("interrupted")
            self._monitor.close()
            raise

    def __exit__(self, exc_type, exc, tb):
        self.stop("exit" if exc_type is None else "interrupted")
        self._monitor.close()

    def check_approver(self, subject):
        self.guard()
        self._registry.check_approver(subject)
        self.guard()
        return True

    def check_roster(self, roles, group_sources):
        self.guard()
        self._registry.check_roster(roles, group_sources)
        self.guard()

    def now(self):
        self.stops.guard()
        try:
            with self._clock_lock:
                observed = integer(self._clock())
                require(observed >= self._last, "DENIED")
                self._last = observed
        except Exception:
            self.stop("clock")
            raise Rejected("DENIED") from None
        if observed >= self.stops.window.deadline:
            self.stop("expired")
            raise Rejected("DENIED")
        self.stops.guard()
        return observed

    def _probe(self):
        self.now()
        try:
            identity = self._registry.current()
        except Exception:
            self.stop("registry")
            raise Rejected("DENIED") from None
        if identity != (self.batch, self.run, self.epoch, self.device_ref):
            self.stop("revoked")
            raise Rejected("DENIED")
        pending = self._pending
        if pending is not None:
            try:
                _, active_check, latest, budget, _ = pending
                now = self.now()
                require(now + budget < latest and active_check(now + budget), "INCOMPLETE")
            except Exception:
                self.stop("expired")
                raise Rejected("DENIED") from None
        lease = self._release
        if lease is not None:
            _, approved, current, _, check_slot, approved_role = lease
            try:
                self._ticket_current(approved)
                self._registry.reauthorize(approved_role)
                require(current(self.now()) is True, "DENIED")
                active_slot = self._watched_slot
                if active_slot is not None and check_slot is not None:
                    require(check_slot(active_slot) is True, "DENIED")
            except Exception:
                self.stop("revoked")
                raise Rejected("DENIED") from None
        active = self._active
        if active is not None:
            handoff, permit, approved = active
            signatures = self._signatures
            try:
                handoff.recheck(permit)
                if approved is not None:
                    self._ticket_current(approved)
                if signatures is not None:
                    require(signatures(self.now()) is True, "DENIED")
            except Exception:
                if self._active is active:
                    self.stop("disconnected")
                    raise Rejected("DENIED") from None
        self.stops.guard()

    def _alive(self):
        try:
            self._monitor.check()
        except Exception:
            self.stop("monitor")
            raise Rejected("DENIED") from None

    def guard(self):
        self.stops.guard()
        self._alive()
        self._probe()
        self._alive()

    def watch_signatures(self, kind, current, *, stage_no):
        """Pin the live V/chief authorization through the actual publication."""
        require(kind in ("review_lock", "verdict") and self._active is not None
                and callable(current) and self._signatures is None, "DENIED")
        handoff, permit, approved = self._active
        require(handoff.kind == kind and permit.stage == "A21"
                and integer(stage_no, 1) == decode(approved)["stage_no"], "CONFLICT")
        self._signatures = current
        self.guard()

    def watch_release(self, kind, current, *, budget_ms=0, check_slot=None):
        """Validator attaches the protected clearance lookup to this submission only."""
        require(kind in ("start_quality", "start_timing") and callable(current)
                and self._active and self._pending is None, "DENIED")
        handoff, permit, approved = self._active
        require(handoff.kind == kind and (check_slot is None or callable(check_slot)))
        latest = min(integer(decode(approved)["expires"]), permit.expires)
        start = self.now() + integer(budget_ms)
        require(start < latest and current(start) is True, "INCOMPLETE")
        self._pending = kind, current, latest, budget_ms, check_slot

    def recheck_release(self, kind, *, slot=None):
        self.guard()
        require(self._release is not None and self._release[0] == kind and self._release[3],
                "DENIED")
        if slot is not None:
            require(kind == "start_timing" and integer(slot, 1) <= 80, "DENIED")
            self._watched_slot = slot
            self.guard()
        return True

    def _seal(self):
        if self.journal is not None:
            self.journal.stop()
        return True

    def stop(self, reason):
        # Do not acquire _writer or _clock_lock. The clock reader itself may be stuck.
        self.stops.stop(reason, self._last)

    def _ticket_current(self, approved):
        original = decode(approved)
        current = self._resolve_ticket(original["ticket_ref"])
        for approver in original["approver_refs"]:
            self._registry.check_approver(approver)
        require(encode(current) == approved and
                original["valid_from"] <= self.now() < original["expires"], "DENIED")

    def _bind(self, handoff, permit, kind, ticket_ref):
        self._active = handoff, permit, None
        self.guard()
        ticket = self.stages.preview(kind, ticket_ref, permit.subject_ref, permit.scope)
        approved = encode(ticket)
        self._active = handoff, permit, approved
        self.guard()
        return approved

    def _seal_item(self, kind, payload, *, row_id=None):
        # The peer never supplies any prefix, sequence, lane, parents or authority.
        if kind in KINDS:
            return encode(dict(schema="ccr031/1", lane="synthetic", batch=self.batch,
                               run=self.run, kind=kind, revision=1, count=1,
                               parents=references(self.stages.parents(kind)),
                               records=[dict(id=row_id or token_hex(16), payload=payload)]))
        return encode(dict(schema="ccr032/1", batch=self.batch, run=self.run,
                           kind=kind, epoch=self.epoch, parents=self.stages.ticket_parents(kind),
                           payload=payload))

    def submit(self, handoff, control, descriptor, business, *, ticket_ref):
        """Return the *internal* receipt to the controller, never to a role UI."""
        self.guard()
        require(self._writer.acquire(blocking=False), "CONFLICT")
        try:
            require(type(handoff) is Handoff and handoff.bound_to(self._registry), "DENIED")
            permit, payload = handoff.consume(control, descriptor, business)
            require((permit.batch, permit.run, permit.epoch, permit.device_ref) ==
                    (self.batch, self.run, self.epoch, self.device_ref), "DENIED")
            fields(payload, "schema kind payload")
            require(payload["schema"] == "ccr032/1" and type(payload["payload"]) is dict, "DENIED")
            kind = ident(payload["kind"])
            require(POLICY.get(kind) == (permit.stage, permit.action), "DENIED")
            if kind in ("A", "B"):
                require(kind == permit.role, "DENIED")
            approved = self._bind(handoff, permit, kind, ticket_ref)
            body = payload["payload"]
            if kind == "S" and "selections" in body:
                from admission import verify, coverage
                verify(body)
                require((body["batch"], body["run"]) == (self.batch, self.run), "DENIED")
                self._registry.check_roster(None, coverage(body), permit=permit)
            require(self._validate(kind, decode(encode(body)), permit) is True, "DENIED")
            self.guard()
            sealed = self._seal_item(kind, body)
            receipt = self.stages.commit(kind, sealed, ticket_ref=ident(ticket_ref),
                                         subject=permit.subject_ref, grant=permit.scope)
            self.guard()
            self.stops.record(receipt["id"])
            self._queries[kind] = (permit, approved, len(business), sha(business))
            if kind in ("start_quality", "start_timing"):
                if self._pending:
                    require(self._pending[0] == kind, "DENIED")
                    current = self._pending[1]
                else:
                    # Protocol fixtures without a Freeze validator cannot open rated slots.
                    current = lambda now: now < permit.expires
                check_slot = self._pending[-1] if self._pending else None
                self._release = kind, approved, current, self._pending is not None, check_slot, permit
                self.guard()
            elif kind in ("observations", "timing_collected"):
                self._release = self._watched_slot = None
            if kind == "verdict":
                self.stop("reviewed")
            return receipt
        finally:
            self._signatures = self._active = self._pending = None
            self._writer.release()

    def lookup(self, handoff, control, descriptor, business, *, ticket_ref):
        """A new authenticated handoff may recover only the original short receipt.

        The peer resends the exact business frame. A lookup cannot execute a
        validator, consume a new ticket or rebuild a role projection.
        """
        self.guard()
        require(self._writer.acquire(blocking=False), "CONFLICT")
        try:
            require(type(handoff) is Handoff and handoff.bound_to(self._registry), "DENIED")
            permit, packet = handoff.consume(control, descriptor, business)
            fields(packet, "schema kind payload")
            kind = ident(packet["kind"])
            require(kind in self._queries, "DENIED")
            original, approved, size, digest = self._queries[kind]
            require(original == permit and decode(approved)["ticket_ref"] == ticket_ref,
                    "DENIED")
            self._active = handoff, permit, approved
            self.guard()
            require((len(business), sha(business)) == (size, digest), "CONFLICT")
            receipt = self.stages.receipt(kind)
            data = self.journal.read(receipt)
            row_id = decode(data)["records"][0]["id"] if kind in KINDS else None
            require(data == self._seal_item(kind, packet["payload"], row_id=row_id), "CONFLICT")
            self.guard()
            return dict(status="OK", receipt=receipt["id"], next=None)
        finally:
            self._active = None
            self._writer.release()

    def present(self, handoff, control, *, kind, ticket_ref, show, clear):
        """Run a trusted view on the current role's desk. Hold the lease until cleared.

        show(permit, guard) builds only the authorized projection, rechecking guard
        before each subsequent delivery. It must acknowledge normal completion.
        A display cannot supply an object, commit, switch accounts or resume itself.
        """
        self.guard()
        require(self._writer.acquire(blocking=False), "CONFLICT")
        try:
            require(type(handoff) is Handoff and handoff.bound_to(self._registry)
                    and handoff.kind is None, "DENIED")
            permit, _ = handoff.consume(control)
            require(POLICY.get(ident(kind)) == (permit.stage, permit.action), "DENIED")
            require(kind not in ("A", "B") or kind == permit.role, "DENIED")
            self._bind(handoff, permit, kind, ticket_ref)
            try:
                require(show(permit, self.guard) is True, "DENIED")
                self.guard()
                require(clear() is True, "INCOMPLETE")
            except Exception:
                self.stop("switched")
                raise Rejected("DENIED") from None
        finally:
            self._active = None
            if type(handoff) is Handoff:
                handoff.close()
            self._writer.release()

    def dispatch(self, *args, **kwargs):
        """The sole role-facing result. No internal sequencing or error strings."""
        try:
            ref = self.submit(*args, **kwargs)
            return dict(status="OK", receipt=ref["id"], next=None)
        except Rejected as exc:
            return dict(status="REJECTED", code=exc.code)
        except Exception:
            self.stop("interrupted")
            return dict(status="REJECTED", code="DENIED")


class EvidenceGate:
    """Bind one internal producer result to one role delivery, never to client input.

    Construct this inside the isolated controller. An internal producer registers
    the bytes it actually validated (e.g. the judge ledger, not a browser echo).
    A desk has no way to call expect(). F / releases and V / chief additionally
    need independent revalidation against protected approvals when committed.
    """
    def __init__(self, groups, roles):
        self.groups = tuple(sorted(groups))
        require(self.groups and len(set(self.groups)) == len(self.groups))
        self.roles = decode(encode(roles))
        self._lock, self._pending = Lock(), None
        self._freeze = self._review = None

    def attach(self, freeze, review):
        from freeze import Freeze
        from review import Review
        require(self._freeze is None and type(freeze) is Freeze and type(review) is Review)
        self._freeze, self._review = freeze, review

    def expect(self, kind, checked_result):
        """One digest, prior to issue. No slot or approval can be inferred from it."""
        digest = sha(encode(checked_result))
        with self._lock:
            require(self._pending is None and ident(kind) in POLICY, "CONFLICT")
            self._pending = (kind, digest)

    def __call__(self, kind, body, permit):
        with self._lock:
            pending, self._pending = self._pending, None
        require(self._freeze is not None and pending == (kind, sha(encode(body))), "CONFLICT")
        groups = permit.group if type(permit.group) is tuple else (permit.group,)
        require(self.roles.get(permit.role) == permit.subject_ref
                and (permit.stage, permit.action) == POLICY[kind], "DENIED")
        if kind == "S":
            from admission import coverage
            require("selections" in body and body["selections"], "INCOMPLETE")
            require(groups == tuple(coverage(body)) and
                    self.groups == tuple(coverage(body, primary_only=True)), "DENIED")
        else:
            require(groups == self.groups, "DENIED")
        if kind in ("F", "start_quality", "start_timing"):
            return self._freeze.validate(kind, body, permit)
        if kind in ("review_lock", "verdict"):
            return self._review.validate(kind, body, permit)
        return True


if __name__ == "__main__":
    # No managed distribution has been approved. No fallback to fixture credentials.
    print('{"status":"REJECTED","code":"DENIED"}')
    raise SystemExit(1)
