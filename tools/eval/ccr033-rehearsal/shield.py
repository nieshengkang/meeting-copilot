"""Bound W desktop, system interlock and independent observer clients.

The organization must enforce deadlines and newly created window containment
outside the controller, even when it, the desktop agent or the observer hangs.
An acknowledgement of a command is never proof of the final presentation.
"""
from copy import deepcopy
from functools import wraps
from threading import Event, Lock
from time import monotonic_ns

from observation import Observer
from stop import Channel, Fanout, lease_check, previous_job
from wire import Rejected, encode, fields, ident, integer, require


def _active(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        with self._live_lock:
            require(not self._cut.is_set(), "DENIED")
            try:
                value = method(self, *args, **kwargs)
                self._live()
                return value
            except Exception:
                self._abort()
                raise Rejected("DENIED") from None
    return guarded


class Shield:
    def __init__(self, domain, shield_rpc, observer_rpc, fallback_rpc, *,
                 desktop, job, windows, stop, counter=monotonic_ns):
        require(len({id(shield_rpc), id(observer_rpc), id(fallback_rpc)}) == 3)
        require(type(windows) in (list, tuple) and 1 <= len(windows) <= 2 and
                len({ident(v) for v in windows}) == len(windows))
        require(callable(stop) and callable(counter))
        self._context = dict(desktop=ident(desktop), job=ident(job), windows=list(windows))
        self._remote = {"shield": Channel(domain, shield_rpc),
                        "fallback": Channel(domain, fallback_rpc)}
        self._observer = Observer(Channel(domain, observer_rpc), self._context)
        self._stop, self._counter = stop, counter
        self._last = 0
        self._live_lock, self._cut = Lock(), Event()
        self._cuts, self._locks = {}, {key: Lock() for key in ("input", "shield", "isolate")}
        self._leases, self._agents = {}, {}
        self._front = self._lease = self._active_ref = None
        self._finished = False
        self._causes = set()
        self._dispatch = Fanout()

    @property
    def job(self):
        return self._context["job"]

    @property
    def domain(self):
        return self._remote["shield"].domain

    def _abort(self):
        if self._cut.is_set():
            return
        self._cut.set()

        # The independent system watch is already armed. No callback waits
        # on a hung RPC, and the guardian can invoke these same cuts safely.
        self._dispatch.fire({key: lambda fn=fn: fn("surface") for key, fn in (
            ("fallback", self.fallback), ("input", self.input), ("shield", self.shield))})
        try:
            self._stop("surface")
        except Exception:
            raise Rejected("INCOMPLETE") from None

    def _live(self):
        now = integer(self._counter())
        require(not self._cut.is_set() and now >= self._last and
                (self._lease is None or now < self._lease["expires"]), "DENIED")
        self._last = now
        return now

    def _send(self, purpose, action, **params):
        answer = self._remote[purpose].request(purpose, action, **self._context, **params)
        require(answer.get("job") == self.job and
                answer.get("desktop") == self._context["desktop"], "DENIED")
        ident(answer.get("receipt"))
        agent = ident(answer.get("agent"))
        require(agent == self._agents.setdefault(purpose, agent), "CONFLICT")
        return answer

    def _prepare(self, purpose, lease, previous_deadline, approval):
        require(self._live() < min(lease["expires"], previous_deadline), "DENIED")
        answer = self._send(purpose, "prepare", lease=lease, approval=approval,
                            previous_deadline=previous_deadline, active_ref=self._active_ref)
        fields(answer, "receipt job desktop agent expires margin_ns interlock watch "
                       "status enforced_until")
        require(answer["status"] == "pending" and
                integer(answer["enforced_until"]) == previous_deadline, "CONFLICT")
        require(integer(answer["expires"]) == lease["expires"] and
                lease["expires"] + integer(answer["margin_ns"], 1)
                <= lease["heartbeat"] + lease["frequency"], "INCOMPLETE")
        interlock = "system" if purpose == "fallback" else "desktop"
        require(answer["interlock"] == interlock and
                answer["watch"] == "loss_deadline_new_windows", "INCOMPLETE")
        return answer["receipt"]

    def _observe(self, front, *, ready=True, lease=None, sealed=None):
        phase = "prepare" if lease is not None else "active"
        lease, sealed = lease or self._lease, sealed or self._leases
        require(lease is not None, "DENIED")
        result = self._observer.read(lease, self._live(), self._live, front, ready=ready,
                                     shield_ref=sealed["shield"], system_ref=sealed["fallback"],
                                     phase=phase, active_ref=self._active_ref)
        require(len({*self._agents.values(), self._observer.agent}) == 3, "DENIED")
        return result

    @_active
    def renew(self, lease, *, authority, approval, previous_deadline, previous=None):
        """Only guard.activate can advance the three independent deadlines.

        prepare is inert. Management must atomically verify the pending receipts,
        the still-current approval, the last commit and both deadlines before
        publishing the new lease to the endpoints and guard.check.
        """
        require(type(authority) is Channel and authority.domain == self.domain)
        lease = lease_check(deepcopy(lease), self.domain, self._live())
        ident(approval)
        integer(previous_deadline)
        if self._lease:
            require(previous is None and previous_deadline == self._lease["expires"] and
                    lease["seq"] == self._lease["seq"] + 1 and
                    lease["heartbeat"] > self._lease["heartbeat"], "CONFLICT")
        else:
            prior = previous_job(previous, self.domain, self.job)
            if prior is None:
                require(lease["seq"] == 1, "CONFLICT")
            else:
                require(lease["seq"] == prior["seq"] + 1 and
                        prior["heartbeat"] < lease["heartbeat"] < previous_deadline
                        <= prior["expires"], "CONFLICT")
        sealed = {role: self._prepare(role, lease, previous_deadline, approval)
                  for role in ("fallback", "shield")}
        seen = self._observe(self._front, ready=self._front is not None, lease=lease, sealed=sealed)
        proof = dict(shield_ref=sealed["shield"], system_ref=sealed["fallback"],
                     observation_ref=seen["receipt"])
        require(len(set(proof.values())) == 3, "CONFLICT")
        cutoff = min(previous_deadline, lease["expires"])
        require(self._live() < cutoff, "DENIED")
        ack = authority.request("guard", "activate", job=self.job, lease=lease, proof=proof,
                                approval=approval, previous_deadline=previous_deadline,
                                previous=previous)
        fields(ack, "lease status receipt")
        require(self._live() < cutoff and ack["status"] == "committed" and
                encode(ack["lease"]) == encode(lease) and
                ident(ack["receipt"]) != self._active_ref and
                (previous is None or ack["receipt"] != previous["activation"]), "CONFLICT")
        self._lease, self._leases, self._active_ref = lease, sealed, ack["receipt"]
        return self._active_ref

    @_active
    def show(self, window):
        require(ident(window) in self._context["windows"])
        before = self._observe(self._front)
        self._live()
        result = self._send("shield", "show", lease=self._lease, marker=window,
                            observation_ref=before["receipt"], system_ref=self._leases["fallback"],
                            active_ref=self._active_ref)
        fields(result, "receipt job desktop agent marker expires")
        require(result["marker"] == window and integer(result["expires"]) == self._lease["expires"])
        after = self._observe(window)
        self._front = window
        return after

    @_active
    def check(self, window):
        require(ident(window) == self._front, "DENIED")
        return self._observe(window)

    def _disable(self, purpose, action, reason):
        self._cut.set()
        self._causes.add(ident(reason))
        with self._locks[action]:
            if action not in self._cuts:
                answer = self._send(purpose, action, reason=ident(reason))
                fields(answer, "receipt job desktop agent action")
                require(answer["action"] == action)
                self._cuts[action] = answer["receipt"]
            return {"receipt": self._cuts[action]}

    def input(self, reason):
        return self._disable("shield", "input", reason)

    def shield(self, reason):
        return self._disable("shield", "shield", reason)

    def fallback(self, reason):
        return self._disable("fallback", "isolate", reason)

    def audit(self):
        require(self._cut.is_set() and self._lease is not None)
        kind = "silence" if self._causes == {"lease"} else (
            "handover" if self._causes == {"handover"} else "explicit")
        return self._observer.audit(self._lease, self._cuts.copy(), self._counter, kind,
                                    self._active_ref)

    def finish(self):
        """Retire only this permanently sealed job. No release for a live tree."""
        require(self._live_lock.acquire(blocking=False), "INCOMPLETE")
        try:
            return self._retire()
        finally:
            self._live_lock.release()

    def _retire(self):
        require(not self._finished and self._cuts.keys() == self._locks.keys(), "INCOMPLETE")
        # A missing or contradictory closing receipt cannot be replaced by
        # rerunning retirement against a later, cleaner view.
        self._finished = True
        report = self.audit()
        require(report["complete"] and report["pending"] == 0 and
                report["tree_closed"] is not None and report["timing"] == "PASS", "INCOMPLETE")
        receipts = {}
        for endpoint in ("shield", "fallback"):
            response = self._send(endpoint, "finish", cuts=self._cuts.copy(),
                                  observation_ref=report["receipt"])
            fields(response, "receipt job desktop agent tree")
            require(response["tree"] == "retired", "INCOMPLETE")
            receipts[endpoint] = response["receipt"]
        return dict(receipt=receipts["shield"], system_ref=receipts["fallback"],
                    observation_ref=report["receipt"])
