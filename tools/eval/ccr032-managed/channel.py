"""Single-use local handoff. Endpoint admission precedes all frame parsing."""
from threading import Lock

from registry import Registry, names
from win_identity import PeerBinding
from wire import BUSINESS, Rejected, fields as shape, frame, ident, integer, require, sha, unframe


class Handoff:
    """Constructed internally for one stage and slot, never from a request frame.

    The check_peer callback is bound to *this* private connection. Reopening a
    connection cannot resume it. Every outcome, including bad framing, spends it.
    """

    def __init__(self, registry, check_peer, *, role, stage, action, group, fields,
                 kind, handoff, request, audience=None):
        require(type(registry) is Registry and type(check_peer) is PeerBinding, "DENIED")
        self._registry, self._peer = registry, check_peer
        self._delivered = False
        self.kind = ident(kind) if kind is not None else None
        self.handoff, self.request = ident(handoff), ident(request)
        self._lock, self._spent, self._accepted = Lock(), False, False
        self._permit = registry.authorize(role, stage, action, group, names(fields),
                                          audience=audience)
        self._verify()
        registry.claim(request, handoff)

    @property
    def scope_ref(self):
        return self._permit.scope

    def bound_to(self, registry):
        return self._registry is registry

    def _verify(self):
        try:
            require(self._peer.device_ref == self._permit.device_ref)
            require(self._peer() == self._permit.subject_ref)
            self._registry.reauthorize(self._permit)
        except Exception:
            self._accepted = False
            raise Rejected("DENIED") from None

    def recheck(self, permit):
        require(self._accepted and permit is self._permit, "DENIED")
        self._verify()

    def consume(self, control_frame, descriptor_frame=None, business_frame=None):
        with self._lock:
            require(not self._spent, "DENIED")
            self._spent = True
        self._verify()
        control = shape(unframe(control_frame), "schema request action handoff seq")
        require(control["schema"] == "ccr032/1" and integer(control["seq"]) == 1)
        require(control["request"] == self.request and control["handoff"] == self.handoff
                and control["action"] == self._permit.action, "DENIED")
        payload = None
        if self.kind is None:
            require(descriptor_frame is None and business_frame is None)
        else:
            self._verify()
            desc = shape(unframe(descriptor_frame), "request kind length sha256")
            require(desc["request"] == self.request and desc["kind"] == self.kind, "DENIED")
            require(type(business_frame) is bytes and
                    integer(desc["length"], 1) == len(business_frame) - 4 <= BUSINESS)
            self._verify()
            require(sha(business_frame[4:]) == desc["sha256"], "CONFLICT")
            payload = unframe(business_frame, business=True)
            require(payload.get("kind") == self.kind, "CONFLICT")
            for key, value in (("lane", "synthetic"), ("batch", self._permit.batch),
                               ("run", self._permit.run), ("group", self._permit.group)):
                require(key not in payload or payload[key] == value, "DENIED")
            require(payload.get("schema", "ccr032/1") in ("ccr032/1", "ccr031/1"))
            # The controller resolves authoritative parents from its own chain.
            require(not payload.keys() & {"role", "subject_ref", "epoch", "grant_ref",
                                          "ticket_ref", "device_ref", "expires"}, "DENIED")
        self._verify()
        self._accepted = True
        return self._permit, payload

    def close(self):
        """Retire the lease even if the same subject is still signed in."""
        with self._lock:
            self._accepted = False
            self._spent = self._delivered = True

    def dispatch(self, permit, view_ref, payload_ref):
        """Only opaque references leave the controller; no journal sequence."""
        with self._lock:
            require(not self._delivered, "DENIED")
            self._delivered = True
        self.recheck(permit)
        return frame(dict(schema="ccr032/1", request=self.request, view_ref=ident(view_ref),
                          seq=1, payload_ref=ident(payload_ref)))
