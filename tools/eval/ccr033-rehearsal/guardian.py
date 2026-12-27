"""Entry for the separately launched, noninteractive supervisor.

No user entry point. The organization binds this PID and independent watchdog
to the worker job before issuing the first heartbeat. Its control channel does
not use the writer's Witness, clock lock, queue, or desktop event loop.
"""
from copy import deepcopy
from os import getpid
from threading import Event, Lock, Thread
from time import monotonic_ns

from jobs import Job
from shield import Shield
from stop import Channel, Fanout, lease_check, previous_job
from wire import MAX_INT, Rejected, encode, fields, ident, integer, require

_FREQUENCY = 1_000_000_000
_PERIOD = 250_000_000
_PROTECT = {"locked", "desktop", "disconnected", "revoked", "clock", "lost"}


class Guardian:
    def __init__(self, domain, guard_rpc, shield, job):
        self._control = Channel(domain, guard_rpc)
        require(type(job) is Job and type(shield) is Shield and
                shield.job == job.ref and shield.domain == domain, "DENIED")
        self._job, self._shield = job, shield
        self._gate, self._pulse = Lock(), Lock()
        self._closed, self._failed = Event(), Event()
        self._cut, self._dispatch = Fanout(), Fanout()
        self._lease = self._reason = self._signal = self._clear = self._active_ref = None
        self._complete = Event()
        self._last = self._deadline = 0
        try:
            first = integer(monotonic_ns())
            require(first <= MAX_INT - 2*_FREQUENCY)
            info = fields(self._send("attach", pid=getpid()),
                          "pid writer_pid session guardian_ref fallback_ref d_ref manager_ref "
                          "deadline_ns frequency margin_ns previous")
            require(integer(info["pid"], 1) == getpid() != integer(info["writer_pid"], 1))
            require(integer(info["session"]) == 0 and integer(info["frequency"]) == _FREQUENCY)
            require(len({ident(info[k]) for k in ("d_ref", "manager_ref",
                                                 "guardian_ref", "fallback_ref")}) == 4)
            self._refs = {"D": info["d_ref"], "manager": info["manager_ref"]}
            self._margin = integer(info["margin_ns"], 1)
            self._deadline = integer(info["deadline_ns"])
            require(first <= monotonic_ns() < self._deadline <= first + _FREQUENCY - self._margin)
            # The protected attach binds this job to the last cleared one.
            # Sequence and time continue for the same controller and domain.
            self._previous = info["previous"]
            self._prior = previous_job(self._previous, domain, job.ref)
            if self._prior:
                require(self._prior["heartbeat"] < first < self._prior["expires"], "CONFLICT")
                self._deadline = min(self._deadline, self._prior["expires"])
            self._last = first
        except Exception:
            self.stop("startup")
            raise Rejected("DENIED") from None

    def _send(self, action, **params):
        return self._control.request("guard", action, job=self._job.ref, **params)

    def _now(self):
        # Called only under _gate. No external callbacks run under this lock.
        tick = integer(monotonic_ns())
        require(not self._closed.is_set() and not self._failed.is_set() and
                self._last <= tick < self._deadline)
        self._last = tick
        return tick

    def check(self):
        try:
            with self._gate:
                self._now()
                require(self._lease is not None)
            return True
        except Exception:
            self.stop("lease")
            raise Rejected("DENIED") from None

    def beat(self):
        try:
            # No queued work can become a fresh heartbeat on a later turn.
            require(self._pulse.acquire(blocking=False))
            try:
                with self._gate:
                    start = self._now()
                    prior = self._lease or self._prior
                    seq = 1 if prior is None else prior["seq"] + 1
                    require(not prior or start > prior["heartbeat"])
                lease = dict(domain=self._control.domain, seq=seq, frequency=_FREQUENCY,
                             heartbeat=start, expires=start + _FREQUENCY - self._margin)
                lease_check(lease, self._control.domain, start)
                approval = fields(self._send("heartbeat", lease=lease, previous=self._previous),
                                  "lease authorization receipt")
                require(approval["authorization"] == "current" and ident(approval["receipt"]))
                require(encode(approval["lease"]) == encode(lease))
                with self._gate:
                    lease_check(lease, self._control.domain, self._now())
                # The two OS agents only prepare a candidate. Their authority
                # atomically activates it with the observer's independent proof.
                active = self._shield.renew(lease, authority=self._control,
                                            approval=approval["receipt"],
                                            previous=self._previous if not self._lease else None,
                                            previous_deadline=self._deadline)
                with self._gate:
                    # Renewal including desktop and independent observation
                    # must finish inside BOTH the old and new limits.
                    lease_check(lease, self._control.domain, self._now())
                    require(ident(active) != self._active_ref)
                    self._active_ref = active
                    self._lease, self._deadline = lease, lease["expires"]
                return deepcopy(lease)
            finally:
                self._pulse.release()
        except Exception:
            if not self._closed.is_set():
                self.stop("heartbeat")
            raise Rejected("DENIED") from None

    def interrupt(self):
        """A signed D/manager stop is independent of the current operator."""
        try:
            response = self._send("interrupt")
            if response == {"status": "waiting"}:
                return False
            fields(response, "status origin actor_ref signal_ref reason")
            require(response["status"] == "stop" and ident(response["signal_ref"]))
            origin, reason = response["origin"], response["reason"]
            if origin == "protect":
                require(response["actor_ref"] is None and reason in _PROTECT)
            else:
                require(response["actor_ref"] == self._refs[origin] and reason == "withdraw")
            with self._gate:
                if self._signal is None:
                    self._signal = response
            self.stop(reason)
            return True
        except Exception:
            self.stop("disconnected")
            raise Rejected("DENIED") from None

    def start(self, launch, role, *, expected=None):
        try:
            return self._job.start(launch, role, self.check, expected=expected)
        except Exception:
            self.stop("startup")
            raise Rejected("DENIED") from None

    def _isolate(self, reason):
        with self._gate:
            if self._closed.is_set():
                return
            self._closed.set()
        self._cut.fire(dict(input=lambda: self._shield.input(reason),
                            shield=lambda: self._shield.shield(reason),
                            fallback=lambda: self._shield.fallback(reason),
                            terminate=lambda: self._job.terminate(reason)))

    def stop(self, reason):
        # A local callback is always protective. Only interrupt() supplies a
        # management-attested actor. Never wait on the renewal or issuer.
        try:
            code = ident(reason)
        except Exception:
            code = "protection"
        with self._gate:
            if self._failed.is_set():
                return
            self._failed.set()
            self._clear = None
            self._reason = code
        self._isolate(code)
        self._dispatch.fire({
            action: (lambda key=action: self._send(key, reason=code, signal=self._signal,
                                                   scope="entire_run"))
            for action in ("stop", "invalidate", "notify")
        })

    def wait(self, timeout=1.0):
        return self._cut.wait(timeout) and self._dispatch.wait(timeout)

    def finish(self):
        """No new operator until the tree, all windows and the job are cleared."""
        try:
            self.check()
            self._isolate("handover")
            require(not self._pulse.locked())
            require(self._cut.wait(1.0) and self._job.snapshot()["clean"])
            proof = self._shield.finish()
            require(not self._failed.is_set())
            clear = fields(self._send("clear", proof=proof, lease=self._lease,
                                      activation=self._active_ref), "receipt")
            with self._gate:
                require(ident(clear["receipt"]) != self._active_ref and not self._failed.is_set())
                self._clear = clear
                self._complete.set()
            return clear.copy()
        except Exception:
            self.stop("uncleared")
            raise Rejected("INCOMPLETE") from None

    def snapshot(self):
        with self._gate:
            return dict(lease=deepcopy(self._lease), active_ref=self._active_ref, reason=self._reason,
                        signal=deepcopy(self._signal), clear=deepcopy(self._clear),
                        job=self._job.snapshot(), cut=self._cut.snapshot(),
                        dispatch=self._dispatch.snapshot())

    def _watch(self, pulse):
        try:
            while not self._closed.is_set():
                if pulse:
                    lease = self.beat()
                    delay = (lease["heartbeat"] + _PERIOD - monotonic_ns()) / _FREQUENCY
                else:
                    if self.interrupt():
                        return
                    delay = .01
                self._closed.wait(max(0, delay))
        except Exception:
            if not self._closed.is_set():
                self.stop("lost")

    def run(self):
        """The deadline loop never calls the issuer, reader, or renderer."""
        try:
            for pulse in (False, True):
                Thread(target=self._watch, args=(pulse,), daemon=True).start()
            while not self._closed.is_set():
                with self._gate:
                    remaining = self._deadline - self._now()
                self._closed.wait(min(.005, remaining / _FREQUENCY))
        except Exception:
            if not self._closed.is_set():
                self.stop("lease")
        if not self._failed.is_set() and not self._complete.wait(1.0):
            self.stop("uncleared")
        if self._failed.is_set():
            require(self.wait(), "INCOMPLETE")
        return self.snapshot()
