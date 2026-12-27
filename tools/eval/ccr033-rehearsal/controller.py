"""One trusted writer. Never expose this object, a journal, or a ticket to a desk."""
from contextlib import contextmanager
from threading import RLock

from commit import Transfer, nomination
from records import Records
from stages import POLICY
from wire import Rejected, fields, ident, require


class Controller:
    def __init__(self, authority, journal, guard):
        require(authority._w is journal.w, "CONFLICT")
        self.authority, self.w, self.guard = authority, journal.w, guard
        self._records, self._writer = Records(journal), RLock()
        self._issued = set()
        self._pending = None
        self._disabled = False

    def active(self):
        require(not self._disabled and not self.w.closed, "DENIED")
        self.guard.check()
        self.authority.current()
        if self.sequence:
            self.w.now().check(0, self._records.at(self.sequence[-1]).expires)

    def close(self, reason):
        # Never wait for an outstanding business call to cancel access.
        self._disabled = True
        self.guard.stop(ident(reason))

    @property
    def sequence(self):
        return self._records.sequence

    @contextmanager
    def _action(self, peer, permit):
        with self._writer:
            try:
                self.active()
                self.authority.reauthorize(peer, permit)
                require(permit.connection not in self._issued, "DENIED")
                self._issued.add(permit.connection)
                yield
            except Exception:
                self.close("transfer")
                raise Rejected("DENIED") from None

    def parents(self, kind, *, ticket=False):
        self.active()
        require(kind in POLICY)
        return self._records.parents(kind, ticket=ticket)

    def submit(self, peer, permit):
        """Single step of the already authorized action. Only short acks leave here."""
        with self._action(peer, permit):
            kind, records = permit.kind, self._records
            previous = records.check_next(kind)
            parents = records.parents(kind, ticket=True)
            root, number, limits = nomination(self.w, permit, previous, parents, permit.connection)
            if self._pending is None:
                self._pending = Transfer.open(records, permit, root, number, parents, limits)
            action = self._pending
            require(limits == action.limits and root == action.root and parents == action.parents and
                    action.scope == permit.scope and number == action.number, "CONFLICT")
            managed = getattr(records, "_managed", None)
            if managed:
                require(peer.entry.kind is None, "DENIED")
            _, raw = peer.receive()
            if managed:
                raw = managed.take(root, len(action.refs))
            self.authority.reauthorize(peer, permit)
            complete = action.take(records, peer, permit, raw)
            if complete:
                row = action.recognize(records, self.authority, self.guard, peer, permit)
                self._pending = None
                answer = dict(status="OK", receipt=row.receipt, next=None)
            else:
                # A fragment acknowledgement is neither a reservation nor a ticket.
                answer = dict(status="OK", receipt=peer.entry.request, next="part")
            if kind == "verdict" and complete:
                self._disabled = True
                require(self.w.closed and self.guard.closed, "CONFLICT")
            else:
                self.active()
                self.authority.reauthorize(peer, permit)
            peer.reply(answer)
            return answer

    def lookup(self, peer, permit, root):
        with self._action(peer, permit):
            row = self._records.at(permit.kind)
            require(peer.entry.kind is None and self._pending is None and
                    row.permit_scope == permit.scope and row.root == root and
                    permit.object_ref == root.name, "DENIED")
            peer.receive()
            self.authority.reconfirm(peer, permit, row.approval)
            reply = self.w.call("lookup", reservation=row.reservation, scope=permit.scope,
                                request=row.approval.request, approval=row.approval.scope,
                                subject=permit.subject_ref, connection=permit.connection,
                                root=root.record(), ticket_ref=row.approval.ticket["ticket_ref"])
            self.active()
            self.authority.reauthorize(peer, permit)
            require(reply["receipt"] == row.receipt, "CONFLICT")
            ack = dict(status="OK", receipt=row.receipt, next=None)
            peer.reply(ack)
            return ack

    def _source(self, peer, permit, row):
        self.active()
        self.authority.reauthorize(peer, permit)
        request = dict(scope=permit.scope, connection=permit.connection,
                       stage=permit.stage, object_ref=permit.object_ref, action=permit.action,
                       kind=permit.kind, source=row.root.ref(), receipt=row.receipt)
        grant = self.w.call("current", purpose="source", **request)
        require(fields(grant, request.keys()) == request, "DENIED")

    def original(self, peer, permit, source):
        """Internal read for a sealed processor. No original is sent through peer."""
        with self._writer:
            try:
                if source in ("quality_lock", "timing_lock"):
                    require(self.sequence[-1:] == ("review_lock",) and permit.role == "V"
                            and permit.audience == "V" and permit.kind == "verdict"
                            and permit.fields == {"count", "proof"}, "DENIED")
                row = self._records.at(ident(source))
                self._source(peer, permit, row)
                obj = self._records.original(source)
                self._source(peer, permit, row)
                return obj
            except Exception:
                self.close("original")
                raise Rejected("DENIED") from None
