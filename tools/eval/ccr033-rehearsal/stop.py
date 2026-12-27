"""Independent W protection endpoints. Only the control plane can request a stop."""
from copy import deepcopy
from secrets import token_hex
from threading import Event, Lock, Thread
from time import monotonic, monotonic_ns

from handoff import Rpc
from wire import MAX_INT, Rejected, encode, fields, ident, integer, require, sha
from witness import Witness


_OPS = {
    "guard": {"attach", "check", "heartbeat", "activate", "interrupt", "input", "shield",
              "fallback", "terminate", "invalidate", "notify", "stop", "clear"},
    "shield": {"prepare", "show", "input", "shield", "finish"},
    "observer": {"read", "audit"},
    "fallback": {"prepare", "isolate", "finish"},
}
_AFTER = {"input", "shield", "fallback", "terminate", "invalidate", "notify",
          "stop", "audit", "finish", "isolate"}
_REVOKE = {"withdraw", "withdrawal", "revoked", "authority", "pollution", "contamination"}


class Channel:
    """One authenticated, isolated local pipe per action.

    These are dedicated control endpoints, separate from the writer. The
    current operation binds the *current* OS identity and management domain.
    No access to the business witness head, artifacts or registration grants.
    """
    def __init__(self, domain, rpc):
        fields(domain, "batch run epoch startup version device_ref")
        for key in ("batch", "run", "device_ref"):
            ident(domain[key])
        for key in ("epoch", "startup", "version"):
            integer(domain[key], 1)
        require(type(rpc) is Rpc, "DENIED")
        self._domain, self._rpc = domain.copy(), rpc

    @property
    def domain(self):
        return self._domain.copy()

    def request(self, purpose, action, **params):
        try:
            require(purpose in _OPS and action in _OPS[purpose])
            req = dict(schema="ccr032/1", witness="W1", operation="current",
                       nonce=token_hex(16), expected=dict(domain=self.domain),
                       fields=dict(purpose=purpose, action=action, **params))
            digest = sha(encode(req))
            packet = fields(self._rpc.call(req),
                            "schema witness request authority channel state result")
            require(packet["schema"] == req["schema"] and packet["witness"] == "W1"
                    and packet["request"] == digest and packet["authority"] == "independent")
            require(packet["channel"] == "live" or
                    (packet["channel"] == "stopped" and (action in _AFTER or
                     (action == "interrupt" and packet["result"]["status"] == "stop"))))
            require(encode(packet["state"]) == encode(req["expected"]))
            require(type(packet["result"]) is dict)
            return packet["result"]
        except Exception:
            raise Rejected("DENIED") from None


def lease_check(lease, domain, now):
    fields(lease, "domain seq frequency heartbeat expires")
    require(encode(lease["domain"]) == encode(domain))
    integer(lease["seq"], 1)
    require(integer(lease["frequency"]) == 1_000_000_000)
    # The management channel uses exact 53-bit nanosecond ticks. Refuse
    # a lease before the final full window, including its observation budget.
    require(integer(lease["expires"]) <= MAX_INT - 1_000_000_000)
    require(integer(lease["heartbeat"]) <= integer(now) < lease["expires"]
            < lease["heartbeat"] + 1_000_000_000, "DENIED")
    return lease


class Fanout:
    """One independent execution path per cut. A hung lane never owns the gate."""
    def __init__(self):
        self._lock = Lock()
        self._pending, self._proofs, self._failed = set(), {}, set()
        self._done = Event()

    def _invoke(self, name, fn):
        try:
            result = fn()
            ref = ident(fields(result, "receipt")["receipt"])
            with self._lock:
                self._proofs[name] = ref
        except BaseException:
            with self._lock:
                self._failed.add(name)
        finally:
            with self._lock:
                self._pending.discard(name)
                if not self._pending:
                    self._done.set()

    def fire(self, lanes):
        with self._lock:
            require(lanes and not (self._pending or self._proofs or self._failed))
            self._pending.update(lanes)
        for name, fn in lanes.items():
            try:
                Thread(target=self._invoke, args=(name, fn), daemon=True).start()
            except Exception:
                with self._lock:
                    self._failed.add(name)
                    self._pending.discard(name)
                    if not self._pending:
                        self._done.set()

    def wait(self, timeout=1.0):
        if not self._done.wait(timeout):
            return False
        with self._lock:
            return not self._failed

    def snapshot(self):
        with self._lock:
            return dict(pending=sorted(self._pending), failed=sorted(self._failed),
                        receipts=self._proofs.copy())


class Stop:
    """Controller-side gate. Guardian.run lives in a different OS process."""
    def __init__(self, witness, guard_rpc):
        require(type(witness) is Witness, "DENIED")
        self._w = witness
        self._channel = Channel(witness.domain, guard_rpc)
        self._gate, self._closed, self._dispatch = Lock(), Event(), Fanout()
        self._reason = self._anchor = self._lease = self._agents = None
        self._affected = {}
        self._upgrade, self._escalated = Fanout(), False
        self._active_ref = None

    @property
    def closed(self):
        return self._closed.is_set() or self._w.closed

    def check(self):
        require(not self.closed, "DENIED")
        try:
            result = self._channel.request("guard", "check")
            fields(result, "lease activation status guardian_ref fallback_ref")
            active = fields(result["activation"], "lease status receipt")
            require(active["status"] == "committed" and ident(active["receipt"]))
            require(encode(active["lease"]) == encode(result["lease"]))
            require(result["status"] == "ready")
            require(ident(result["guardian_ref"]) != ident(result["fallback_ref"]))
            with self._gate:
                agents = result["guardian_ref"], result["fallback_ref"]
                require(self._agents in (None, agents))
                self._agents = agents
                lease = lease_check(result["lease"], self._channel.domain, monotonic_ns())
                if self._lease is not None:
                    require((lease == self._lease and active["receipt"] == self._active_ref) or
                            (lease["seq"] > self._lease["seq"] and
                             lease["heartbeat"] > self._lease["heartbeat"] and
                             active["receipt"] != self._active_ref))
                require(not self.closed)
                self._lease, self._active_ref = lease, active["receipt"]
            return True
        except Exception:
            self.stop("monitor")
            raise Rejected("DENIED") from None

    def watch(self, receipt, parents=()):
        """The independent authority also tracks in-flight and lost replies."""
        require(type(parents) is tuple and len(set(parents)) == len(parents))
        links = [ident(parent) for parent in parents]
        with self._gate:
            require(not self.closed and ident(receipt) not in self._affected
                    and receipt not in links, "DENIED")
            self._affected[receipt] = links

    def _ordered(self, code):
        self._w.call("stop", reason=code)
        anchor = self._w.anchor
        require(anchor["stop_seq"] == anchor["seq"] + 1)
        with self._gate:
            self._anchor = anchor
        # The stop sequence is the authority's own durable receipt.
        return {"receipt": "stop_" + str(anchor["stop_seq"])}

    def stop(self, reason):
        try:
            code = ident(reason)
        except Exception:
            code = "protection"
        with self._gate:
            upgrade = self._closed.is_set()
            if upgrade:
                # A later rights withdrawal or contamination supersedes normal
                # retention. Never move the original stop/cleanup anchor.
                if self._reason != "final" or code not in _REVOKE:
                    return
                self._escalated = True
            else:
                self._closed.set()
                self._w.seal()
            self._reason = code
        # Invalidate/notify by the entire domain, not the last known receipt.
        # A normal terminal seal blocks reads but retains the approved verdict.
        actions = [] if upgrade else ["input", "shield", "fallback", "terminate"]
        if code != "final":
            actions.extend(("invalidate", "notify"))
        lanes = {a: (lambda key=a: self._channel.request(
            "guard", key, reason=code, scope="entire_run")) for a in actions}
        if upgrade:
            self._upgrade.fire(lanes)
        else:
            lanes["stop"] = lambda: self._ordered(code)
            self._dispatch.fire(lanes)

    def wait(self, timeout=1.0):
        """Only confirmed, independently completed cuts permit cleanup review."""
        end = monotonic() + timeout
        if not self._dispatch.wait(timeout):
            return False
        with self._gate:
            upgraded = self._escalated
        return not upgraded or self._upgrade.wait(max(0, end - monotonic()))

    def snapshot(self):
        with self._gate:
            status = self._dispatch.snapshot()
            if self._escalated:
                extra = self._upgrade.snapshot()
                status["receipts"].update(extra["receipts"])
                for key in ("pending", "failed"):
                    status[key].extend(extra[key])
            expected = 5 if self._reason == "final" else 7
            confirmed = (self._anchor is not None and len(status["receipts"]) == expected
                         and not status["pending"] and not status["failed"])
            return dict(domain=self._channel.domain, reason=self._reason, escalated=self._escalated,
                        closed=self._closed.is_set(), anchor=deepcopy(self._anchor),
                        affected={} if self._reason == "final" else deepcopy(self._affected),
                        confirmed=confirmed, **status)
