"""One-way batch stop. Only opaque references and control metadata are retained."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from threading import Lock

from wire import Rejected, ident, integer, require

DAY_MS = 86_400_000
UNIX = datetime(1970, 1, 1, tzinfo=timezone.utc)
REASONS = frozenset("revoked expired disconnected clock registry monitor switched "
                    "contaminated violation interrupted exit reviewed".split())


@dataclass(frozen=True)
class Window:
    """All timestamps are Unix milliseconds except for the local 30-day limit."""
    first_access: int
    expires: int
    zone: tzinfo
    cleanup_until: int | None = None
    deadline: int = field(init=False)

    def __post_init__(self):
        require(integer(self.first_access) < integer(self.expires), "DENIED")
        require(isinstance(self.zone, tzinfo), "DENIED")
        if self.cleanup_until is not None:
            require(integer(self.cleanup_until) > self.first_access, "DENIED")
        try:
            first = (UNIX + timedelta(milliseconds=self.first_access)).astimezone(self.zone)
            midnight = first.replace(hour=0, minute=0, second=0, microsecond=0, fold=0)
            day31 = midnight + timedelta(days=30)
            # Resolve a repeated midnight to the earlier instant. Reject an imaginary one.
            utc = day31.astimezone(timezone.utc)
            require(utc.astimezone(self.zone) == day31, "DENIED")
            limit = (utc - UNIX) // timedelta(milliseconds=1)
        except (OverflowError, ValueError, OSError):
            raise Rejected("DENIED") from None
        object.__setattr__(self, "deadline", min(self.expires, limit))
        if self.cleanup_until is not None:
            require(self.deadline <= self.cleanup_until, "DENIED")

    def due(self, stopped_at):
        limit = integer(stopped_at) + DAY_MS
        return min(limit, self.cleanup_until) if self.cleanup_until is not None else limit


class StopLedger:
    """Linearize cancellation independently from publication or notification I/O.

    A stop invalidates every live grant. Withdrawal/contamination also recalls issued
    decisions, including those retained under a distinct post-review permission.
    """
    def __init__(self, batch, epoch, window, *, mask, terminate, seal, notify, run=None):
        self._batch, self._epoch = ident(batch), integer(epoch, 1)
        self.window = window
        self._run = ident(run) if run is not None else None
        self._actions = dict(mask=mask, terminate=terminate, seal=seal, notify=notify)
        require(all(callable(fn) for fn in self._actions.values()))
        self._lock = Lock()
        self._refs = {}
        self._events = []
        self._inventory = None
        self._pending = set()
        self._recalled = False

    def bind_journal(self, inventory):
        """Pin a metadata-only source before accepting any business object."""
        with self._lock:
            require(not self._events and self._inventory is None and callable(inventory), "DENIED")
            self._inventory = inventory

    @property
    def journal_state(self):
        with self._lock:
            require(self._events, "DENIED")
            source = self._inventory
        if source is None:
            return None
        state = source()
        require(type(state) is dict and state["batch"] == self._batch
                and state["run"] == self._run and state["epoch"] == self.events[0]["epoch"] - 1, "CONFLICT")
        return state

    def guard(self):
        with self._lock:
            require(not self._events, "DENIED")

    def recipient(self, batch, run, epoch, *, ref=None):
        """Authorize and register delivery against this exact live recall ledger."""
        with self._lock:
            require(not self._events and (ident(batch), ident(run), integer(epoch, 1)) ==
                    (self._batch, self._run, self._epoch), "DENIED")
            if ref is not None:
                self._refs[ident(ref)] = None

    def record(self, ref):
        """Bind a derived object before handing it to any recipient."""
        with self._lock:
            require(not self._events, "DENIED")
            self._refs[ident(ref)] = None

    @property
    def events(self):
        with self._lock:
            return tuple(dict(event) for event in self._events)

    @property
    def pending(self):
        with self._lock:
            return frozenset(self._pending)

    def stop(self, reason, at):
        require(reason in REASONS)
        integer(at)
        with self._lock:
            recall = reason in {"revoked", "contaminated", "violation"} or (
                not self._events and reason != "reviewed")
            if self._events and (self._recalled or not recall):
                return
            first = not self._events
            self._recalled |= recall
            self._epoch += 1
            refs = tuple(self._refs)
            self._events.append(dict(
                batch=self._batch, epoch=self._epoch, stop_seq=len(self._events) + 1,
                effective_at=at, reason_code=reason, affected_refs=refs,
                cleanup_until=self.window.due(at) if first else self._events[0]["cleanup_until"]))
            work = ["mask", "terminate", "seal"] if first else []
            if recall and refs:
                work.append("notify")
            self._pending.update(work)

        # Never hold the cancellation lock while sealing, closing or notifying.
        # An unconfirmed action remains a cleanup gap, not a successful clearance.
        for name in work:
            try:
                ok = self._actions[name](refs) if name == "notify" else self._actions[name]()
            except Exception:
                continue
            if ok is True:
                with self._lock:
                    self._pending.discard(name)
