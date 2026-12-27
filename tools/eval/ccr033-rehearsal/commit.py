"""Bind one pre-sealed action to an ordered transfer and one W1 recognition."""
from dataclasses import dataclass, field

from approvals import SUBMITTERS
from parts import Root, index
from records import Sealed, custody
from wire import envelope, fields, ident, integer, require, sha


def nomination(w, permit, previous, parents, connection):
    """The permission provider attests the ordered object, not the sender."""
    description = w.call("current", purpose="object", scope=permit.scope,
                         subject=permit.subject_ref, connection=connection,
                         object_ref=permit.object_ref, kind=permit.kind, after=previous)
    fields(description, "scope stage_no parents root limits")
    number = integer(description["stage_no"], 1)
    require(description["scope"] == permit.scope and number > previous
            and description["parents"] == parents, "CONFLICT")
    root = Root.registered(description["root"])
    require(root.kind == permit.kind and permit.role in SUBMITTERS[root.kind] and
            root.name == permit.object_ref, "DENIED")
    # Resource ceilings belong to the separately approved task. The indexed
    # physical total includes every part and the index itself.
    limits = fields(description["limits"], "max_parts max_rows max_bytes")
    require(max(1, root.parts) <= integer(limits["max_parts"], 1)
            and root.count <= integer(limits["max_rows"], 1)
            and root.total <= integer(limits["max_bytes"], 1), "DENIED")
    return root, number, tuple(limits[k] for k in ("max_parts", "max_rows", "max_bytes"))


@dataclass
class Transfer:
    root: Root
    scope: str
    number: int
    parents: list
    reservation: str
    limits: tuple
    refs: list = field(default_factory=list)
    entries: tuple = ()
    previous: object = None
    row_ids: set = field(default_factory=set)
    connections: set = field(default_factory=set)

    @classmethod
    def open(cls, records, permit, root, number, parents, limits):
        records.check_root(root)
        held = records.w.call("reserve", category="action", root=root.record(),
                              stage_no=number, scope=permit.scope, parents=parents,
                              subject=permit.subject_ref, limits=list(limits))
        return cls(root, permit.scope, number, parents, held["reservation"], limits)

    def take(self, records, peer, permit, raw):
        require(permit.scope == self.scope and permit.connection not in self.connections and
                peer.entry.kind == (None if hasattr(records, "_managed") else self.root.kind)
                and type(raw) is bytes, "DENIED")
        if self.previous is not None:
            require(self.previous.completed, "CONFLICT")
        i = len(self.refs)
        if i:
            require(i <= len(self.entries))
            part = self.entries[i - 1]
            require(len(raw) == part["length"] and sha(raw) == part["sha256"], "CONFLICT")
            content = envelope(raw, batch=permit.batch, run=permit.run, kind=self.root.kind,
                               parents=records.parents(self.root.kind))
            require(content["count"] == part["count"], "CONFLICT")
            names = {row["id"] for row in content["records"]}
            require(self.row_ids.isdisjoint(names), "CONFLICT")
            self.row_ids.update(names)
        else:
            self.entries = index(raw, self.root)
        self.connections.add(permit.connection)
        self.previous = peer
        category = "part" if i else ("index" if self.entries else "sealed")
        ref = records.journal.stage(raw, kind=self.root.kind, category=category)
        self.refs.append(ident(ref))
        require(len(self.refs) == len(set(self.refs)), "CONFLICT")
        return len(self.refs) == 1 + len(self.entries)

    def recognize(self, records, authority, guard, peer, permit):
        w = records.w
        root, kind, refs = self.root, self.root.kind, tuple(self.refs)
        previous = records.check_next(kind)
        require(self.number > previous and
                self.parents == records.parents(kind, ticket=True), "CONFLICT")
        approval = authority.confirm(peer, permit, kind, stage_no=self.number,
                                     parents=self.parents, content_ref=root.checksum)
        records.verify_cut(kind)
        payload = records.load(root, refs, pending=True)
        if hasattr(records, "_managed"):
            records._managed.verify(kind, payload)
        cost, end = 0, records.cutoff(approval.expires)
        if kind in ("F", "start_quality", "start_timing", "observations", "tracks", "quality_lock"):
            from release import Release
            require(type(records.release) is Release and records.release.c._records is records, "DENIED")
        if kind in ("F", "start_quality", "start_timing"):
            cost = records.release.validate(peer, permit, payload, approval=approval)
            end = min(end, payload["expires"])
        if kind in ("observations", "tracks", "quality_lock", "timing_collected",
                    "answers", "timing", "timing_lock", "review_lock", "verdict"):
            if kind == "timing_collected":
                from slots import validate_stage
            elif kind in ("answers", "timing", "timing_lock"):
                from papers import validate_stage
            elif kind in ("review_lock", "verdict"):
                from reconcile import validate_stage
            else:
                from first_score import validate_stage
            valid_until = validate_stage(records, kind, payload)
            if valid_until is not None:
                end = min(end, integer(valid_until))
        require(nomination(w, permit, previous, self.parents, permit.connection) ==
                (root, self.number, self.limits),
                "CONFLICT")
        authority.reconfirm(peer, permit, approval)
        if kind in ("review_lock", "verdict"):
            from reconcile import before_recognition
            end = min(end, integer(before_recognition(records, permit, approval)))
        ticket = approval.ticket
        guard.check()
        peer.verify()
        w.now().check(ticket["valid_from"], end, cost)
        # W1 serializes against stop and checks all of these again inside recognize.
        answer = w.call("recognize", reservation=self.reservation, ticket_ref=ticket["ticket_ref"],
                        request=approval.request, approval=approval.scope,
                        parent_receipts=[p.receipt for p in records.cut(kind)],
                        subject=permit.subject_ref, scope=permit.scope, connection=permit.connection,
                        expires=end,
                        budget_ms=cost, root=root.record(), custody=custody(refs))
        receipt = ident(answer["receipt"])
        chain = records.cut(kind)
        parents = tuple(p.receipt for p in chain)
        if kind == "verdict":
            # Final bytes were verified while pending. Never publish a readable
            # copy, reopen a business handle or ask for another live grant.
            guard.watch_final(receipt, parents)
            guard.stop("final")
        else:
            guard.watch(receipt, parents)
            guard.check()
            authority.reauthorize(peer, permit)
            w.now().check(ticket["valid_from"], end, cost)
            records.journal.publish(refs, self.reservation, receipt)
            guard.check()
        row = Sealed(root, refs, chain, self.scope, approval, self.reservation, receipt, w.seq, w.head, end)
        records.register(row)
        return row
