"""Verify detached management receipts. Nothing here can issue or consume a ticket."""
from dataclasses import dataclass
import re

from permits import names
from stages import PARENTS, _CONTROL
from wire import decode, encode, fields, ident, integer, require, sha

_TICKET = ("ticket_ref stage_no batch run action scope_ref epoch parents valid_from "
           "expires approver_refs use_limit")
_RECEIPT = ("receipt_ref signer subject_ref ordinal decision request_hash ticket_hash "
            "approved_at expires")
# The V handoff for timing_collected permits the controller to submit the
# aggregate, never an answer. It requires both sealed sets of individual events.
SUBMITTERS = {
    "S": "D", "A": "A", "B": "B", "L": "Q", "C": "C",
    "G": "Q", "M": "Q", "P": "QV", "F": "V", "start_quality": "V",
    "observations": "V", "tracks": "Q", "quality_lock": "Q",
    "start_timing": "V", "timing_collected": "V",
    "answers": "Q", "timing": "V", "timing_lock": "V",
    "review_lock": "V", "verdict": "V",
}
PARTIES = {"F": ("D", "Q", "V"), "start_quality": ("D", "Q", "V"),
           "start_timing": ("D", "V"), "timing_collected": ("X", "Y"),
           "verdict": ("V",)}
CHIEF = {"F", "start_quality", "start_timing", "verdict"}


@dataclass(frozen=True, slots=True)
class Approval:
    """Only immutable canonical bytes survive the management handoff."""
    _request: bytes
    _reply: bytes
    expires: int

    @property
    def ticket(self):
        return decode(self._reply)["ticket"]

    @property
    def receipts(self):
        return decode(self._reply)["receipts"]

    @property
    def request(self):
        return decode(self._request)

    @property
    def scope(self):
        return sha(self._reply)


def digest(value):
    require(type(value) is str and re.fullmatch("[0-9a-f]{64}", value))
    return value


def binding(domain, permit, kind, stage_no, parents, content_ref, audience):
    require(permit.kind == ident(kind) and permit.role in SUBMITTERS[kind])
    require(type(parents) is list and len(parents) == len(PARENTS[kind]) + len(_CONTROL[kind]))
    seen = set()
    for row in parents:
        fields(row, "id sha256")
        require(ident(row["id"]) not in seen)
        seen.add(row["id"])
        digest(row["sha256"])
    require(audience is None or ident(audience) == permit.audience)
    return dict(**domain, stage_no=integer(stage_no, 1), scope_ref=permit.scope,
                action=permit.action, stage=permit.stage, kind=kind, parents=parents,
                audience=permit.audience, subject_ref=permit.subject_ref,
                content_ref=digest(content_ref))


def verified(data, request, ticket_ref, payload, now, end):
    fields(payload, "ticket receipts")
    ticket = fields(payload["ticket"], _TICKET)
    ref = ident(ticket["ticket_ref"])
    require(ticket_ref is None or ident(ticket_ref) == ref)
    require(integer(ticket["stage_no"], 1) and integer(ticket["epoch"], 1))
    require(all(ticket[k] == request[k] for k in
                ("batch", "run", "action", "stage_no", "scope_ref", "epoch", "parents")))
    require(integer(ticket["use_limit"], 1) == 1)
    require(integer(ticket["valid_from"]) >= data["root"]["first_access"])
    now.check(ticket["valid_from"], ticket["expires"])
    end = min(end, ticket["expires"])
    kind = request["kind"]
    approvers = data["plan"]["approvers"]
    external = names(ticket["approver_refs"])
    require(external <= names(data["root"]["approver_refs"]))
    if kind in CHIEF:
        require(approvers["chief"] in external)
    # External approval comes last. No operator can provide it. Neither an
    # earlier receipt for this batch nor a changed object under the same ID fits.
    parties = list(PARTIES.get(kind, ()))
    parties += [name for name in ("rights", "chief") if approvers[name] in external]
    receipts = payload["receipts"]
    require(type(receipts) is list and len(receipts) == len(parties))
    subjects = data["roles"] | approvers
    request_bytes = encode(request)
    ticket_hash = sha(encode(ticket))
    last, seen = data["root"]["first_access"], set()
    for i, (party, row) in enumerate(zip(parties, receipts), 1):
        fields(row, _RECEIPT)
        require(ident(row["receipt_ref"]) not in seen)
        seen.add(row["receipt_ref"])
        require(integer(row["ordinal"], 1) == i and row["decision"] == "approved")
        require(row["signer"] == party and row["subject_ref"] == subjects[party])
        require(row["request_hash"] == sha(request_bytes) and row["ticket_hash"] == ticket_hash)
        require(integer(row["approved_at"]) >= last)
        now.check(row["approved_at"], row["expires"])
        last = row["approved_at"]
        end = min(end, row["expires"])
    now.check(ticket["valid_from"], end)
    return Approval(request_bytes, encode(payload), end)
