"""A private one-way liveness channel. The child never receives business frames."""
from multiprocessing import get_context
from threading import Event, Lock, Thread
from time import monotonic_ns

from wire import Rejected, integer, require

PERIOD_MS = 250
LIMIT_MS = 1_000


def ticks():
    return monotonic_ns() // 1_000_000


class Lease:
    """Reject late or replayed stamps, including a read that started before expiry."""
    def __init__(self, stamp):
        self.last = integer(stamp)

    def remaining(self, now):
        require(self.last <= integer(now) < self.last + LIMIT_MS, "DENIED")
        return self.last + LIMIT_MS - now

    def next_check(self, now):
        self.remaining(now)
        return max(0, self.last + PERIOD_MS - now)

    def renew(self, stamp, now):
        self.remaining(now)
        require(self.last < integer(stamp) <= now, "DENIED")
        self.last = stamp


def _watch(connection, cut, ready):
    """The deadline remains armed even if the controller's permission reader hangs."""
    try:
        lease = Lease(ticks())
        ready.set()
        while not cut.is_set():
            wait = lease.remaining(ticks())
            if connection.poll(wait / 1000):
                data = connection.recv_bytes(8)
                require(len(data) == 8)
                lease.renew(int.from_bytes(data, "big"), ticks())
    except (OSError, EOFError, Rejected):
        pass
    finally:
        cut.set()
        connection.close()


class Monitor:
    """A bounded batch lifetime. No listeners, daemon service or role-controlled options."""
    def __init__(self, authorize, stop):
        self._authorize = authorize
        self._stop = stop
        ctx = get_context("spawn")
        self._cut, self._ready = ctx.Event(), ctx.Event()
        self._closing, self._stamp_lock = Event(), Lock()
        self._receiver, self._sender = ctx.Pipe(duplex=False)
        self._child = ctx.Process(target=_watch, args=(self._receiver, self._cut, self._ready),
                                  daemon=True)
        self._threads = (Thread(target=self._listen, daemon=True),
                         Thread(target=self._pump, daemon=True))

    def start(self):
        require(not self._cut.is_set() and self._child.pid is None, "DENIED")
        self._child.start()
        self._receiver.close()
        require(self._ready.wait(5), "DENIED")
        self._lease = Lease(ticks())
        for thread in self._threads:
            thread.start()

    def check(self):
        require(not self._cut.is_set() and self._child.is_alive(), "DENIED")
        with self._stamp_lock:
            self._lease.remaining(ticks())

    def _pump(self):
        try:
            while not self._cut.wait(self._lease.next_check(ticks()) / 1000):
                stamp = ticks()
                self._authorize()
                with self._stamp_lock:
                    self._lease.renew(stamp, ticks())
                self._sender.send_bytes(stamp.to_bytes(8, "big"))
        except Exception:
            self._cut.set()

    def _listen(self):
        while not self._cut.wait(PERIOD_MS / 1000):
            if not self._child.is_alive():
                self._cut.set()
        if not self._closing.is_set():
            self._stop("monitor")

    def close(self):
        self._closing.set()
        self._cut.set()
        self._sender.close()
        self._receiver.close()
        for thread in self._threads:
            if thread.ident is not None:
                thread.join(2)
        if self._child.pid is not None:
            self._child.join(2)
            require(not self._child.is_alive(), "INCOMPLETE")
        require(not any(t.is_alive() for t in self._threads), "INCOMPLETE")
