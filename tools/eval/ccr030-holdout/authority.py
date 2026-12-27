"""Offline synthetic controller. No account discovery or real trust root in this build."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import Event, RLock
from types import MappingProxyType

from contracts import check, code, natural

ROLES = frozenset("DABCXYQV")
STAGES = ("registered", "admitted", "labels_locked", "gold_locked", "frozen",
          "approved_run", "observed", "product_quality_locked", "timing_collected",
          "answers_locked", "timing_unblinded", "reviewed")
# The controller, never the browser, binds the subject and operation.
ACTIONS = MappingProxyType({
    "preflight": ("D", ("registered",)), "admit": ("D", ("registered",)),
    "lock": ("AB", ("admitted",)), "align": ("Q", ("labels_locked",)),
    "resolve": ("C", ("labels_locked",)), "freeze": ("V", ("gold_locked",)),
    "observe": ("Q", ("approved_run",)), "score": ("Q", ("observed",)),
    "answer": ("XY", ("product_quality_locked",)),
    "blind-check": ("Q", ("timing_collected",)),
    "unblind": ("V", ("answers_locked",)),
    "reconcile": ("V", ("timing_unblinded",)), "report": ("V", ("timing_unblinded",)),
})


@dataclass(frozen=True)
class Identity:
    subject: str
    device: str
    trusted: bool = True


@dataclass(frozen=True)
class Grant:
    subject: str
    stage: str
    action: str
    group: str
    source: str
    version: str
    purpose: str
    columns: frozenset
    start: int
    end: int
    epoch: int


@dataclass(frozen=True)
class Scope:
    group: str
    version: str
    purpose: str
    columns: frozenset


def utc_ms():
    return int(datetime.now(timezone.utc).timestamp()*1000)


def stop_date(start_ms, zone):
    start = datetime.fromtimestamp(start_ms/1000, zone)
    day = start.date()+timedelta(days=30)
    return int(datetime.combine(day, datetime.min.time(), tzinfo=zone).timestamp()*1000)


class SyntheticRegistry:
    """Synthetic administration boundary. No enrollment from command, document or env."""
    lane = "synthetic"

    def __init__(self, *, batch, device, roles, groups, grants, start, expires, epoch,
                 attestations, clock=utc_ms, zone=timezone.utc):
        self.batch, self.device = code(batch), code(device)
        check(set(roles) == ROLES and len(set(roles.values())) == len(ROLES))
        self.roles = MappingProxyType({code(sid): role for role, sid in roles.items()})
        self.epoch = natural(epoch, 1)
        self.start = natural(start)
        self.expires = min(stop_date(start, zone), natural(expires))
        check(start < self.expires)
        check(len(set(attestations)) >= 2 and all(code(x) for x in attestations), "DENIED")
        self.attestations = tuple(attestations)
        self.groups = MappingProxyType({code(g): frozenset(code(x) for x in names)
                                        for g,names in groups.items()})
        check(self.groups and all(self.groups.values()))
        records = {}
        for g in grants:
            key = (g.subject, g.stage, g.action, g.group, g.source)
            check(key not in records and g.subject in self.roles and g.epoch == self.epoch)
            check(g.stage in STAGES and g.action in ACTIONS and
                  g.source in self.groups.get(g.group, ()) and type(g.columns) is frozenset)
            check(g.columns and all(code(c) for c in g.columns))
            check(code(g.version) and code(g.purpose) and natural(g.start) < natural(g.end))
            records[key] = g
        self._grants = MappingProxyType(records)
        self._clock, self._last = clock, start
        self._lock = RLock()
        self.interrupt = Event()
        self._lost = False
        self._issued = False

    def claim(self):
        with self._lock:
            check(not self._issued and not self.interrupt.is_set(), "DENIED")
            self._issued = True

    def time(self):
        with self._lock:
            try:
                now = natural(self._clock())
                check(now >= self._last, "DENIED")
            except Exception:
                self._lost = True
                self.interrupt.set()
                raise ValueError("DENIED") from None
            self._last = now
            if now >= self.expires:
                self.interrupt.set()
            return now

    def role(self, identity):
        check(isinstance(identity, Identity) and identity.trusted is True and
              identity.device == self.device and identity.subject in self.roles, "DENIED")
        return self.roles[identity.subject]

    def verify(self, identity, action, scope, stage, epoch):
        now = self.time()
        role = self.role(identity)
        check(self.lane == "synthetic" and not self.interrupt.is_set() and not self._lost
              and epoch == self.epoch and action in ACTIONS and self.start <= now < self.expires,
              "DENIED")
        allowed, stages = ACTIONS[action]
        check(role in allowed and stage in stages and isinstance(scope, Scope) and
              scope.group in self.groups and type(scope.columns) is frozenset and scope.columns, "DENIED")
        for source in self.groups[scope.group]:
            grant = self._grants.get((identity.subject, stage, action, scope.group, source))
            if grant and now >= grant.end:
                self.interrupt.set()
                check(False,"DENIED")
            check(grant and grant.epoch == epoch and grant.start <= now < grant.end and
                  grant.version == scope.version and grant.purpose == scope.purpose and
                  scope.columns <= grant.columns, "DENIED")
        return role

    def stop(self, identity):
        check(self.role(identity) == "D", "DENIED")
        # Interrupt first so an in-progress transfer cannot delay a stop.
        self.interrupt.set()
        with self._lock:
            self.epoch += 1
