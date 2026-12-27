"""W1 client for the independent, organization-operated local witness.

Only the host may supply the bound Rpc. No local authority, persistence or
retry. The provider orders stop and recognition, validates all permissions
inside that transaction and binds each answer to the exact control request.
"""
from copy import deepcopy
from secrets import token_hex
from threading import Event, Lock
from time import monotonic_ns

import clock
from wire import Rejected, encode, fields, frame, ident, integer, require, sha, unframe

_EMPTY = "0" * 64
_CLEANUP = {"inventory", "dispose"}
_ACTIVE = {"current", "confirm", "reserve", "recognize", "lookup"}


def _state(value):
    fields(value, "domain seq head occupied cleanup stop_seq stopped_at floor")
    domain = fields(value["domain"], "batch run epoch startup version device_ref")
    for key in ("batch", "run", "device_ref"):
        ident(domain[key])
    for key in ("epoch", "startup", "version"):
        integer(domain[key], 1)
    for key in ("head", "occupied", "cleanup"):
        digest = value[key]
        require(type(digest) is str and len(digest) == 64 and
                all(ch in "0123456789abcdef" for ch in digest))
    seq, stop = integer(value["seq"]), integer(value["stop_seq"])
    require((seq == 0) == (value["head"] == _EMPTY))
    floor = integer(value["floor"])
    if stop:
        require(stop == seq + 1 and integer(value["stopped_at"]) <= floor)
    else:
        require(value["stopped_at"] is None and value["cleanup"] == _EMPTY)
    return value


def _validate_step(before, after, operation, request_id, result, terminal):
    """Verify the exact transition, including unchanged roots on reads."""
    if operation == "begin":
        require(after["seq"] == after["stop_seq"] == 0 and after["occupied"] == _EMPTY,
                "CONFLICT")
        return
    expected = before.copy()
    require(after["floor"] >= before["floor"], "CONFLICT")
    expected["floor"] = after["floor"]
    if operation in ("stop", "inventory") and not before["stop_seq"]:
        # Includes a fresh, external stop while the original process was gone.
        expected.update(stop_seq=before["seq"] + 1, stopped_at=after["stopped_at"])
    if operation in ("reserve", "recognize", "dispose"):
        key = {"reserve": "occupied", "recognize": "head", "dispose": "cleanup"}[operation]
        expected[key] = sha(encode({"prior": before[key], "request": request_id,
                                    "result": result}))
        if operation == "recognize":
            expected["seq"] += 1
            if terminal:
                # W1 seals the verdict in the same transaction as recognition.
                # There is no live interval in which the result can be opened.
                require(before["floor"] <= integer(after["stopped_at"]) <= after["floor"])
                expected.update(stop_seq=21, stopped_at=after["stopped_at"])
    require(after == expected, "CONFLICT")


class Witness:
    def __init__(self, transport, *, counter=None):
        self._transport = transport
        self._counter = monotonic_ns if counter is None else counter
        self._serial = Lock()
        self._gate = Lock()
        self._closed = Event()
        self._state = self._clock = self._origin = None
        self._last = 0
        self._pending, self._tickets, self._receipts = set(), set(), {}

    @classmethod
    def recover(cls, transport, *, anchor, counter=None, **params):
        """Cold start can only compare metadata with an independently stopped run."""
        obj = cls(transport, counter=counter)
        obj._closed.set()
        obj._state = _state(deepcopy(anchor))
        obj.call("inventory", **params)
        return obj

    def seal(self):
        """Local interlock, including while the independent stop RPC is pending."""
        self._closed.set()

    @property
    def closed(self):
        return self._closed.is_set()

    @property
    def anchor(self):
        require(self._state is not None, "INCOMPLETE")
        return deepcopy(self._state)

    @property
    def domain(self):
        return self.anchor["domain"]

    @property
    def seq(self):
        return self.anchor["seq"]

    @property
    def head(self):
        return self.anchor["head"]

    def _tick(self):
        tick = clock.counter_ns(self._counter())
        require(tick >= self._last, "CONFLICT")
        self._last = tick
        return tick

    def now(self):
        return self._read(False)

    def cleanup_now(self):
        """Valid only after inventory or stop confirmed the independent cut."""
        return self._read(True)

    def _read(self, cleanup):
        with self._gate:
            require(self._clock is not None and self.closed == cleanup and
                    bool(self._state["stop_seq"]) == cleanup, "DENIED")
            try:
                return self._clock.read(self._tick())
            except Exception:
                self._closed.set()
                raise Rejected("INCOMPLETE") from None

    def _check(self, operation, params):
        if operation == "begin":
            require(self._state is None and not self.closed, "DENIED")
            ident(fields(params, "launch")["launch"])
        elif operation == "stop":
            ident(fields(params, "reason")["reason"])
        elif operation in _CLEANUP:
            require(self.closed and self._state is not None and
                    (operation == "inventory" or self._state["stop_seq"]), "DENIED")
        else:
            require(operation in _ACTIVE and self._state is not None and not self.closed, "DENIED")
            if operation == "recognize":
                require(ident(params.get("reservation")) in self._pending and
                        ident(params.get("ticket_ref")) not in self._tickets, "CONFLICT")
            if operation == "lookup":
                require(ident(params.get("reservation")) in self._receipts, "CONFLICT")

    def _accept(self, operation, params, result):
        if operation == "reserve":
            reservation = ident(fields(result, "reservation")["reservation"])
            require(reservation not in self._pending and reservation not in self._receipts,
                    "CONFLICT")
            self._pending.add(reservation)
        elif operation in ("recognize", "lookup"):
            receipt = ident(fields(result, "receipt")["receipt"])
            reservation = params["reservation"]
            if operation == "lookup":
                require(self._receipts[reservation] == receipt, "CONFLICT")
            else:
                require(receipt not in self._receipts.values(), "CONFLICT")
                self._pending.remove(reservation)
                self._tickets.add(params["ticket_ref"])
                self._receipts[reservation] = receipt

    def _exchange(self, operation, params):
        cleanup = operation in _CLEANUP or operation == "stop"
        with self._gate:
            self._check(operation, params)
            before = self._state
        try:
            terminal = operation == "recognize" and before["seq"] == 19
            if operation == "recognize":
                binding = params.get("request", {})
                require((binding.get("kind") == "verdict") == terminal, "CONFLICT")
                if terminal:
                    integer(binding["stage_no"], 1)
                    require(integer(params["budget_ms"]) == 0)
            request = unframe(frame({"schema": "ccr032/1", "witness": "W1",
                                     "operation": operation, "nonce": token_hex(16),
                                     "expected": before, "fields": params}))
            digest = sha(encode(request))
            # Never send a mutation after a missed clock lease. Stop still goes
            # out even if the local counter is unusable.
            start = 0
            if operation != "stop":
                with self._gate:
                    start = self._tick()
                    if not cleanup and self._clock:
                        self._clock.read(start)
                    require(self.closed == cleanup, "DENIED")
            reply = unframe(frame(self._transport.call(request)))
            fields(reply, "schema witness request authority channel state clock result")
            require(reply["schema"] == "ccr032/1" and reply["witness"] == "W1" and
                    reply["request"] == digest and reply["authority"] == "independent" and
                    reply["channel"] == ("stopped" if cleanup or terminal else "live"), "DENIED")
            result = reply["result"]
            require(type(result) is dict)
            if operation == "current" and params.get("purpose") == "recheck":
                fields(result, "")
            state = _state(reply["state"])
            _validate_step(before, state, operation, digest, result, terminal)
            with self._gate:
                require(self._state is before and self.closed == cleanup, "CONFLICT")
                end = self._tick()
                if not cleanup and self._clock:
                    self._clock.read(end)
                sample = clock.refresh(reply["clock"], start, end, self._clock)
                if self._origin:
                    clock.check_progress(self._origin, sample)
                else:
                    self._origin = sample
                require(state["floor"] == sample.utc.lower, "CONFLICT")
                if terminal:
                    sample.read(end).check(0, params["expires"])
                self._accept(operation, params, result)
                if terminal:
                    self._closed.set()
                self._state, self._clock = state, sample
            return result
        except Exception:
            self._closed.set()
            raise Rejected("INCOMPLETE") from None

    def call(self, operation, **params):
        require(type(operation) is str, "DENIED")
        if operation == "stop":
            # Do not wait on the business lane or on its in-flight RPC.
            self._closed.set()
            return self._exchange(operation, params)
        with self._serial:
            answer = self._exchange(operation, params)
            if operation == "recognize":
                if self.seq == 20:
                    require(self.closed and self.anchor["stop_seq"] == 21, "CONFLICT")
                    return answer
                self._exchange("current", {"purpose": "recheck", "receipt": answer["receipt"]})
            require(operation in _CLEANUP or not self.closed, "DENIED")
            return answer
