"""One authenticated transfer to one contained, noninteractive judge process."""
import ctypes as c
import re
from time import perf_counter_ns, sleep

from handoff import _request, _session
from win_api import BOOL, DWORD, PWSTR
from win_peer import Entry
from pipe import DONE
from wire import ROWS, encode, fields, frame, ident, integer, require, sha, unframe


def _check_entry(entry):
    require(entry.role == "CONTROL" and entry.desktop is None and
            (entry.action, entry.kind) == ("answer", "judge"), "DENIED")


def decide(raw):
    """Inputs have been located against S before transfer. No snapshot or schedule here."""
    packet = fields(unframe(raw, business=True), "answer alternatives")
    choices = packet["alternatives"]
    require(type(choices) is list and 0 < len(choices) <= ROWS)
    # Equality includes every span, its version and order, and all fields in
    # ONE alternative. Never return the index, matched fields or failure type.
    answer = fields(packet["answer"], choices[0].keys())
    for row in [answer, *choices]:
        fields(row, answer.keys())
        ident(row["status"])
        ident(row["reason"])
        for key in row.keys() - {"status", "reason"}:
            require(type(row[key]) is list and 0 < len(row[key]) <= ROWS)
            for pos in row[key]:
                fields(pos, "source version start end")
                ident(pos["source"])
                if pos["version"] is not None:
                    ident(pos["version"])
                require(integer(pos["start"]) < integer(pos["end"]))
    matches = [answer == choice for choice in choices]
    return dict(payload_ref=sha(raw[4:]), correct=any(matches))


def _wait_function():
    fn = c.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800).WaitNamedPipeW
    fn.argtypes, fn.restype = (PWSTR, DWORD), BOOL
    return fn


def _ready(entry):
    # A fast suspended child can run before the controller has returned
    # from the supervisor. Poll only for this one local instance, before
    # spending the client's handoff. Never reconnect after a failed open.
    require(type(entry) is Entry and re.fullmatch("[a-f0-9]{32}", entry.instance))
    _check_entry(entry)
    wait = _wait_function()
    name = "\\\\.\\pipe\\ccr033-" + entry.instance
    while True:
        entry.check()
        left = (entry.deadline_ns - perf_counter_ns()) // 1_000_000
        require(left > 0, "INCOMPLETE")
        if wait(name, min(20, left)):
            entry.check()
            return
        error = c.get_last_error()
        require(error in (2, 121), "DENIED")
        if error == 2:
            # No instance yet. WaitNamedPipeW returns immediately in this case.
            sleep(min(.005, left/1000))


def serve(entry, stop):
    """Managed child entry. No stdio, discovery, test launch or reusable task queue."""
    try:
        _ready(entry)
    except Exception:
        stop("judge_wait")
        raise
    with _session(entry, stop, server=False) as io:
        _check_entry(entry)
        io.write(frame(_request(entry)))
        meta = fields(unframe(io.read_frame()), "request kind length sha256")
        require(meta["request"] == entry.request and meta["kind"] == "judge")
        raw = io.read_frame(business=True, expected=integer(meta["length"], 1))
        io.empty()
        require(meta["sha256"] == sha(raw[4:]), "CONFLICT")
        result = decide(raw)
        io.check()
        io.write(frame(result))
        require(io.read(4) == DONE)
        io.empty()


def evaluate(entry, stop, authorize, answer, alternatives):
    """The controller never decides the live result by calling decide locally."""
    raw = frame(dict(answer=answer, alternatives=alternatives), business=True)
    digest = sha(raw[4:])
    with _session(entry, stop, server=True) as io:
        _check_entry(entry)
        require(encode(unframe(io.read_frame())) == encode(_request(entry)))
        io.empty()
        authorize()
        io.check()
        io.write(frame(dict(request=entry.request, kind="judge",
                            length=len(raw)-4, sha256=digest)))
        io.write(raw)
        result = fields(unframe(io.read_frame()), "payload_ref correct")
        require(result["payload_ref"] == digest and type(result["correct"]) is bool)
        io.empty()
        io.check()
        io.write(DONE)
    return result["correct"]
