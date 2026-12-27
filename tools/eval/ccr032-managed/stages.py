"""Ordered obligations. A protected registry issues tickets, never a client.

Business envelopes bind only their contract parents. Stage tickets and the
append-only journal additionally bind required side records by original bytes.
"""
from copy import deepcopy
from threading import RLock

from wire import KINDS, Rejected, decode, encode, envelope, fields, ident, integer, require


# kind, authority node, action, business parents, additional control parents
_RULES = (
    ("S", "A13", "admit", "", ""),
    ("A", "A14", "lock", "S", ""),
    ("B", "A14", "lock", "S", ""),
    ("L", "A15", "align", "S A B", ""),
    ("C", "A15", "resolve", "L", ""),
    ("G", "A16", "freeze", "S L C", ""),
    ("M", "A16", "freeze", "S G", ""),
    ("P", "A16", "freeze", "M", ""),
    ("F", "A16", "freeze", "S A B L C G M P", ""),
    ("start_quality", "A17", "observe", "F", ""),
    ("observations", "A17", "observe", "F", "start_quality"),
    ("tracks", "A18", "lock", "F observations", ""),
    ("quality_lock", "A18", "lock", "M G observations tracks", ""),
    ("start_timing", "A19", "answer", "F P", "quality_lock"),
    ("timing_collected", "A19", "answer", "F P", "start_timing"),
    ("answers", "A20", "blind-check", "F P", "timing_collected"),
    ("timing", "A20", "reconcile", "F P answers", ""),
    ("timing_lock", "A20", "reconcile", "F P answers timing", "timing_collected"),
    ("review_lock", "A21", "reconcile", "F observations tracks answers timing",
     "quality_lock timing_lock"),
    ("verdict", "A21", "report", "F observations tracks answers timing",
     "quality_lock timing_lock review_lock"),
)
ORDER = tuple(row[0] for row in _RULES)
POLICY = {k: (stage, action) for k, stage, action, *_ in _RULES}
PARENTS = {k: names.split() for k, _, _, names, _ in _RULES}
_CONTROL = {k: refs.split() for k, _, _, _, refs in _RULES}
_STATES = {"S": "admitted", "M": "gold_locked", "F": "frozen",
           "start_quality": "approved_run", "observations": "observed",
           "quality_lock": "product_quality_locked", "timing_collected": "timing_collected",
           "answers": "answers_locked", "timing": "timing_unblinded", "verdict": "reviewed"}
_TICKET = ("ticket_ref stage_no batch run action scope_ref epoch parents valid_from "
           "expires approver_refs use_limit")


def references(parents):
    return [dict(id=p["id"], sha256=p["sha256"]) for p in parents]


class Stages:
    def __init__(self, journal, resolve_ticket):
        self.journal, self._resolver = journal, resolve_ticket
        self.stage_no, self.state = 0, "registered"
        self._records, self._spent, self._subjects = {}, set(), {}
        self._lock = RLock()

    def receipt(self, kind):
        require(ident(kind) in self._records, "INCOMPLETE")
        return deepcopy(self._records[kind])

    def parents(self, kind):
        require(ident(kind) in POLICY)
        return [self.receipt(k) for k in PARENTS[kind]]

    def _chain(self, kind):
        return self.parents(kind) + [self.receipt(k) for k in _CONTROL[kind]]

    def ticket_parents(self, kind):
        return references(self._chain(kind))

    def _permit(self, ref, kind, grant):
        try:
            permit = fields(deepcopy(self._resolver(ident(ref))), _TICKET)
        except Exception:
            raise Rejected("DENIED") from None
        j = self.journal
        require(permit["ticket_ref"] == ref and ref not in self._spent, "CONFLICT")
        require(permit["scope_ref"] == ident(grant) and permit["action"] == POLICY[kind][1]
                and permit["batch"] == j.batch and permit["run"] == j.run
                and integer(permit["epoch"], 1) == j.epoch, "DENIED")
        require(integer(permit["stage_no"], 1) > self.stage_no and
                permit["parents"] == self.ticket_parents(kind), "CONFLICT")
        require(integer(permit["valid_from"]) <= integer(j.clock()) < integer(permit["expires"]),
                "DENIED")
        approvers = permit["approver_refs"]
        require(type(approvers) is list and approvers and
                len({ident(a) for a in approvers}) == len(approvers), "DENIED")
        # Each operation in this chain is singular, even for an ordinary multi-use grant.
        require(integer(permit["use_limit"], 1) == 1, "DENIED")
        return permit

    def preview(self, kind, ticket_ref, subject, grant):
        """Refuse an invalid order or permit before semantic validation. Does not consume."""
        with self._lock:
            self.journal.check_active()
            ident(subject)
            require(ident(kind) in POLICY and kind not in self._records, "CONFLICT")
            require(kind == ORDER[len(self._records)] or
                    kind in ("A", "B") and len(self._records) in (1, 2), "CONFLICT")
            if kind in ("A", "B"):
                require(subject not in self._subjects.values(), "DENIED")
            return self._permit(ticket_ref, kind, grant)

    def commit(self, kind, data, *, ticket_ref, subject, grant, parts=None, index_sha=None):
        """All arguments except submitted data originate in the controller."""
        with self._lock:
            ticket = self.preview(kind, ticket_ref, subject, grant)
            j = self.journal
            require((parts is None) == (index_sha is None), "DENIED")
            if parts is not None:
                # Only the internal producer may supply a pre-registered index.
                require(kind in KINDS and index_sha is not None, "DENIED")
            elif kind in KINDS:
                envelope(data, batch=j.batch, run=j.run, kind=kind,
                         parents=references(self.parents(kind)))
            else:
                side = fields(decode(data), "schema batch run kind epoch parents payload")
                require(side["schema"] == "ccr032/1" and side["batch"] == j.batch and
                        side["run"] == j.run and side["kind"] == kind and
                        integer(side["epoch"], 1) == j.epoch and
                        side["parents"] == ticket["parents"] and
                        type(side["payload"]) is dict and side["payload"], "DENIED")

            def recheck():
                current = self._permit(ticket_ref, kind, grant)
                require(encode(current) == encode(ticket), "CONFLICT")

            rec = j.publish(kind, data, stage_no=ticket["stage_no"], subject=subject, grant=grant,
                            slot=kind, parents=self._chain(kind), recheck=recheck,
                            **({} if parts is None else dict(parts=parts, index_sha=index_sha,
                                                          business_count=len(PARENTS[kind]))))
            self._spent.add(ticket_ref)
            self.stage_no = ticket["stage_no"]
            self._records[kind], self._subjects[kind] = deepcopy(rec), subject
            if kind in ("A", "B") and "A" in self._records and "B" in self._records:
                self.state = "labels_locked"
            else:
                self.state = _STATES.get(kind, self.state)
            if self.state == "reviewed":
                j.stop()
            return rec
