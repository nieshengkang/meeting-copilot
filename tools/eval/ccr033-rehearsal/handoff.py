"""Single-use managed endpoints. No credentials or entry discovery on the CLI."""
from contextlib import contextmanager
from threading import RLock

from pipe import DONE, connect
from win_api import Native
from win_peer import Entry
from wire import KINDS, Rejected, fields, frame, ident, integer, require, sha, unframe


@contextmanager
def _session(entry, stop, *, server):
    """Claim in the launch register *before* opening the private pipe."""
    try:
        require(type(entry) is Entry and callable(stop), "DENIED")
        entry.check(spend=True)
        with connect(Native(), entry, server=server) as io:
            yield io
    except BaseException as failure:
        try:
            stop("handoff")
        except Exception:
            raise Rejected("DENIED") from None
        if isinstance(failure, Rejected) or not isinstance(failure, Exception):
            raise
        raise Rejected("DENIED") from None


def _response(obj):
    if obj.get("status") == "OK":
        fields(obj, "status receipt next")
        ident(obj["receipt"])
        if obj["next"] is not None:
            ident(obj["next"])
    else:
        fields(obj, "status code")
        require(obj["status"] == "REJECTED" and obj["code"] in
                ("DENIED", "INVALID", "CONFLICT", "INCOMPLETE"))
    return obj


def _request(entry):
    return dict(schema="ccr032/1", request=entry.request, action=entry.action,
                handoff=entry.handoff, seq=1)


def _business(entry, framed):
    data = unframe(framed, business=True)
    if "parts" in data:
        require(entry.kind in KINDS, "DENIED")
        fields(data, "count parts")  # The index has no business envelope.
    else:
        require(data.get("kind") == entry.kind and data.get("batch") == entry.batch and
                data.get("run") == entry.run, "DENIED")
        if entry.kind in KINDS:
            fields(data, "schema lane batch run kind revision parents count records")
            require(data["schema"] == "ccr031/1" and data["lane"] == "synthetic"
                    and integer(data["revision"]) == 1, "DENIED")
        else:
            fields(data, "schema batch run kind epoch parents payload")
            require(data["schema"] == "ccr032/1" and integer(data["epoch"]) == entry.epoch,
                    "DENIED")
    return framed[4:]


class Handoff:
    """Server inside the controller. Hold the context through recognition."""

    def __init__(self):
        raise Rejected("DENIED")

    @classmethod
    @contextmanager
    def take(cls, entry, stop):
        with _session(entry, stop, server=True) as io:
            require(entry.role != "CONTROL", "DENIED")
            peer = object.__new__(cls)
            peer._entry, peer._io, peer._lock = entry, io, RLock()
            peer._state, peer._complete = "open", False
            try:
                yield peer
                require(peer._state == "replied", "INCOMPLETE")
            finally:
                peer._state = "closed"

        # Set only after both the reply acknowledgement and handle cleanup.
        peer._complete = True

    completed = property(lambda self: self._complete)
    entry = property(lambda self: self._entry)
    role = property(lambda self: self._entry.role)
    device_ref = property(lambda self: self._entry.device_ref)
    batch = property(lambda self: self._entry.batch)
    run = property(lambda self: self._entry.run)
    epoch = property(lambda self: self._entry.epoch)

    def verify(self):
        with self._lock:
            require(self._state in ("open", "reading", "accepted"), "DENIED")
            try:
                self._io.check()
                if self._state == "accepted":
                    self._io.empty()
                return self.entry.subject
            except Exception:
                self._state = "closed"
                raise Rejected("DENIED") from None

    def receive(self):
        """Authenticate one control and, if registered, the exact raw object bytes."""
        with self._lock:
            try:
                require(self._state == "open", "DENIED")
                self._state = "reading"
                self.verify()
                control = fields(unframe(self._io.read_frame()), "schema request action handoff seq")
                require(integer(control["seq"]) == 1 and control == _request(self.entry), "DENIED")
                body = None
                if self.entry.kind is not None:
                    self.verify()
                    desc = fields(unframe(self._io.read_frame()), "request kind length sha256")
                    require(desc["request"] == self.entry.request and
                            desc["kind"] == self.entry.kind, "DENIED")
                    self.verify()
                    framed = self._io.read_frame(business=True, expected=integer(desc["length"], 1))
                    require(sha(framed[4:]) == desc["sha256"], "CONFLICT")
                    body = _business(self.entry, framed)
                self._state = "accepted"
                self.verify()
                return control, body
            except BaseException:
                self._state = "closed"
                raise

    def reply(self, result):
        with self._lock:
            try:
                require(self._state == "accepted", "DENIED")
                reply = frame(_response(result))
                self.verify()
                self._io.write(reply)
                # Wait for receipt before closing the server handle. No retry on loss.
                require(self._io.read(4) == DONE, "INCOMPLETE")
                self._state = "replied"
            except BaseException:
                self._state = "closed"
                raise


def send(entry, stop, body=None):
    """One role action. The launcher supplies all authority, including the action."""
    with _session(entry, stop, server=False) as io:
        require(entry.role != "CONTROL" and (entry.kind is None) == (body is None), "DENIED")
        io.write(frame(_request(entry)))
        if body is not None:
            require(type(body) is bytes)
            framed = len(body).to_bytes(4, "big") + body
            _business(entry, framed)
            io.check()
            io.write(frame(dict(request=entry.request, kind=entry.kind,
                                length=len(body), sha256=sha(body))))
            io.check()
            io.write(framed)
        reply = _response(unframe(io.read_frame()))
        io.empty()
        io.check()
        io.write(DONE)
        return reply


class Rpc:
    """One fresh, noninteractive management pipe per W1 operation, including stop."""

    def __init__(self, issue, stop):
        require(callable(issue) and callable(stop), "DENIED")
        self._issue, self._stop = issue, stop

    def exchange(self, request_frame):
        request = fields(unframe(request_frame), "schema witness operation nonce expected fields")
        operation = ident(request["operation"])
        require(request["schema"] == "ccr032/1" and request["witness"] == "W1"
                and operation in ("begin", "current", "confirm", "reserve", "recognize",
                                  "lookup", "stop", "inventory", "dispose"), "DENIED")
        try:
            entry = self._issue(operation)
        except Exception:
            # No connection exists yet, so the regular session guard cannot stop it.
            try:
                self._stop("handoff")
            finally:
                raise Rejected("DENIED") from None
        with _session(entry, self._stop, server=False) as io:
            require(entry.role == "CONTROL" and entry.desktop is None and entry.kind is None
                    and entry.action == operation, "DENIED")
            # Stop/dispose refer to the stopped run's epoch. The independent
            # stop sequence is a separate monotonic field in the anchor.
            def bound(domain):
                integer(domain["epoch"], 1)
                require(all(domain[k] == getattr(entry, k) for k in
                            ("batch", "run", "epoch", "device_ref")), "DENIED")

            if request["expected"] is not None:
                bound(request["expected"]["domain"])
            else:
                require(operation in ("begin", "stop"), "DENIED")
            io.write(request_frame)
            reply = io.read_frame()
            packet = unframe(reply)
            if operation == "begin":
                bound(packet["state"]["domain"])
            io.empty()
            io.check()
            io.write(DONE)
            return reply

    def call(self, request):
        return unframe(self.exchange(frame(request)))
