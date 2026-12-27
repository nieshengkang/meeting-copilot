"""A19 control-side clock and single-use slot journal. No answer key or UI timer."""
from contextlib import contextmanager
from secrets import token_hex
from threading import Lock
from time import perf_counter_ns

from calibration import validate_response
from projections import Assignment
from registry import Permit
from rubrics import Book
from freeze import BASELINE, CANDIDATE
from wire import Rejected, decode, encode, ident, integer, require, sha, unframe


def _schedule(p):
    rows = []
    for pair in p["pairs"]:
        first = pair["first"]
        second = "baseline" if first == "candidate" else "candidate"
        require(first in ("baseline", "candidate"))
        for arm, slot in zip((first, second), pair["slots"], strict=True):
            require(integer(slot, 1) == len(rows) + 1)
            rows.append(dict(slot=slot, pair=pair["pair"], arm=arm, target=pair["target"],
                             reader=pair[arm+"_reader"], cap_ms=integer(pair["cap_ms"], 1)))
    require(len(rows) == 80 and len({row["target"] for row in rows}) == 40)
    return rows


class Slots:
    """Owned by one controlled host between start_timing and timing_collected.

    The host alone supplies the one-use assignment and permit lookup. Session IDs
    are local opaque capabilities. No role receives the plan or sealed time data.
    """
    def __init__(self, controller, p, judge, book, *, authorize, ticks=perf_counter_ns,
                 frequency=1_000_000_000):
        self._controller, self._authorize = controller, authorize
        self._clock, self._judge = ticks, judge
        self._frequency = integer(frequency, 1)
        require(type(book) is Book and book.plan_sha256 == sha(encode(p)), "CONFLICT")
        self._book, self._display = book, None
        self._origin, self._last = ticks(), 0
        require(type(self._origin) is int and self._origin >= 0)
        self._writer, self._sealed = Lock(), False
        self._ledger, self._receipts, self._hashes = [], [], []
        self._row = self._permit = self._assignment = None
        stages = controller.stages
        self._release = stages.receipt("start_timing")
        self._live()
        # Recheck the exact committed ancestry. A sealed plan alone is not a release.
        prior = [stages.receipt(k) for k in ("P", "F", "start_quality", "quality_lock")]
        raw = controller.journal.read_many([*prior, self._release, stages.receipt("S")])
        require(encode(decode(raw[0])["records"][0]["payload"]) == encode(p), "CONFLICT")
        ticket = decode(raw[-2])["payload"]
        frozen = decode(raw[1])["records"][0]["payload"]
        require(frozen["material_sha256"] == book.material and
                frozen["versions"] == book.versions and
                frozen["context_sha256"] == book.context_sha256 and
                (book.versions["baseline"], book.versions["candidate"]) == (BASELINE, CANDIDATE),
                "CONFLICT")
        selection = decode(raw[-1])["records"][0]["payload"]["selections"]
        self._snapshots = {r["snapshot_ref"]: (r["group"], sha(encode(r["input"])))
                           for r in selection if r["partition"] == "holdout" and not r["replay_of"]}
        self._refs = {r["pair"]: r["snapshot_ref"] for r in p["pairs"]}
        require(ticket.get("stage") == "A19" and ticket["batch"] == controller.batch and
                ticket["run"] == controller.run and ticket["epoch"] == controller.epoch and
                ticket["device_ref"] == controller.device_ref and ticket["parents"] ==
                [dict(id=r["id"], sha256=r["sha256"]) for r in prior[1:]], "DENIED")
        self._plan = _schedule(p)
        self._groups = {r["pair"]: r["group"] for r in p["pairs"]}

    def _live(self):
        c = self._controller
        require(c.recheck_release("start_timing") is True, "DENIED")
        require(not self._sealed and c.stages.stage_no == self._release["stage_no"]
                and c.stages.state == "product_quality_locked", "DENIED")

    def _check(self):
        self._live()
        if self._row is not None:
            permit = self._authorize(self._row["slot"])
            require(permit is self._permit, "DENIED")
            self._assignment.restore_attempt(permit, {})
        return True

    def _halt(self):
        self._sealed = True
        if self._assignment is not None:
            self._assignment.close()
        self._controller.stop("interrupted")

    @contextmanager
    def _exclusive(self):
        require(self._writer.acquire(False), "CONFLICT")
        try:
            self._live()
            yield
        finally:
            self._writer.release()

    def _tick(self):
        raw = self._clock()
        if type(raw) is not int or not self._last <= raw - self._origin < 2**53:
            self._halt()
            raise Rejected("DENIED")
        self._last = raw - self._origin
        return self._last

    def _append(self, event, payload):
        """Every event is a new physical object. The immutable release names the run.

        The journal also binds each acknowledgement to its predecessor. No
        replayable browser transaction and no restored in-flight slot exist.
        """
        row = self._row
        data = encode(dict(schema="ccr032/1", release=self._release["id"], event=event,
                           session=row["session"], slot=row["slot"], payload=payload))
        key = f"exposure{row['slot']}" if event == "consume" else f"timed{len(self._receipts)}"
        receipt = self._controller.journal.publish(
            event, data, stage_no=self._release["stage_no"], subject=self._permit.subject_ref,
            grant=self._permit.scope, slot=key, recheck=self._check)
        self._receipts.append(receipt)
        self._hashes.append(sha(data))
        self._controller.stops.record(receipt["id"])
        return receipt

    def open(self, slot, assignment):
        """Reserve before exposure. Host starts display/browser only after return."""
        with self._exclusive():
            require(self._row is None and integer(slot, 1) == len(self._ledger)+1 <= 80,
                    "CONFLICT")
            self._controller.recheck_release("start_timing", slot=slot)
            row = self._plan[slot-1]
            permit = self._authorize(slot)
            c = self._controller
            require(type(assignment) is Assignment and type(permit) is Permit, "DENIED")
            require((permit.batch, permit.run, permit.device_ref, permit.epoch,
                     permit.stage, permit.action, permit.role, permit.group) ==
                    (c.batch, c.run, c.device_ref, c.epoch, "A19", "answer",
                     row["reader"], self._groups[row["pair"]]), "DENIED")
            assignment.restore_attempt(permit, {})
            snapshot, item = self._book.task(slot)
            blank = self._book.blank(slot, permit.role)
            ref = self._refs[row["pair"]]
            require(permit.subject_ref == self._book.actor(permit.role) and
                    item["target"] == row["target"] and item["cap_ms"] == row["cap_ms"] and
                    self._snapshots.get(ref) == (permit.group, sha(encode(snapshot))) and
                    assignment.matches(snapshot, blank["prompt"]), "CONFLICT")
            arm = row["arm"]
            self._display = encode(dict(arm=arm, buildRef=self._book.versions[arm],
                                        input=dict(snapshot_ref=ref, snapshot=snapshot),
                                        view=assignment.view(), fieldSpec=blank["field_spec"]))
            self._permit, self._assignment = permit, assignment
            session = token_hex(16)
            self._row = dict(row, actor_ref=permit.subject_ref, session=session)
            self._invalid = 0
            try:
                rec = self._append("consume", self._row)
                self._judge.bind(session, slot)
                self._check()
                start = self._tick()
                self._row.update(consume_seq=rec["seq"], start_tick=start,
                                 frequency=self._frequency, attempts=[])
                self._append("start", dict(start_tick=start, frequency=self._frequency))
                self._check()
                return session
            except Exception:
                self._halt()
                raise Rejected("DENIED") from None

    def display(self, session):
        """Single-use host packet. Only its separate projections go to each page."""
        with self._exclusive():
            self.guard(session)
            require(self._display is not None, "CONFLICT")
            packet, self._display = self._display, None
            try:
                self._append("display", dict(packet_sha256=sha(packet)))
            except Exception:
                self._halt()
                raise Rejected("DENIED") from None
            return decode(packet)

    def poll(self, session):
        return self._end(session, "poll")

    def guard(self, session):
        try:
            require(self._row is not None and self._row["session"] == ident(session), "DENIED")
            return self._check()
        except Exception:
            self._halt()
            raise Rejected("DENIED") from None

    def _elapsed(self, instant):
        delta = (instant - self._row["start_tick"]) * 1000
        return (delta + self._frequency - 1) // self._frequency

    def _terminal(self, state, instant):
        row = self._row
        elapsed = self._elapsed(instant)
        if state in ("interrupted", "omitted"):
            elapsed = None
        elif state == "timeout":
            elapsed = row["cap_ms"]
        result = dict(end_state=state, end_tick=instant, elapsed_ms=elapsed,
                      wrong_attempts=sum(not a["correct"] for a in row["attempts"]))
        row.update(result)
        self._append("terminal", dict(result, row_sha256=sha(encode(row))))
        self._display = None
        self._ledger.append(row)
        self._assignment.close()
        self._assignment = self._permit = self._row = None
        return "locked"

    def submit(self, session, seq, answer):
        return self._receive(self._tick(), dict(session=session, seq=seq, answer=answer))

    def submit_frame(self, data):
        # Timestamp the completed frame, not a client-provided value or judge completion.
        arrival = self._tick()
        return self._receive(arrival, unframe(data, business=True))

    def _candidate(self, request, expected):
        if self._display is not None:
            return "premature", None
        if request.keys() != {"session", "seq", "answer"}:
            return "envelope", None
        if type(request["seq"]) is not int or request["seq"] != expected:
            return "sequence", None
        try:
            answer = self._assignment.restore_attempt(self._permit, request["answer"])
            snapshot, item = self._book.task(self._row["slot"])
            validate_response(snapshot, item["field_spec"], answer)
            return None, answer
        except Rejected:
            return "answer", None

    def _receive(self, instant, request):
        with self._exclusive():
            row = self._row
            # Undecodable or unbound frames have no authenticated slot to audit.
            require(row is not None and type(request) is dict and
                    ident(request.get("session")) == row["session"], "DENIED")
            try:
                self._check()
                seq = len(row["attempts"]) + 1
                invalid, answer = self._candidate(request, seq)
                if invalid:
                    # A malformed submission does not reach the judge or advance
                    # the attempt counter. Do not store any supplied content.
                    self._check()
                    self._invalid += 1
                    self._append("invalid", dict(reject_seq=self._invalid, received_tick=instant,
                                                 category=invalid))
                elif self._elapsed(instant) > row["cap_ms"]:
                    self._append("late", dict(received_tick=instant, seq=seq))
                    return self._terminal("timeout", instant)
                else:
                    record = dict(seq=seq, received_tick=instant, answer=answer)
                    self._append("attempt", record)
                    correct = self._judge.submit(row["session"], seq, answer)
                    require(type(correct) is bool)
                    self._append("judgment", dict(seq=seq, correct=correct))
                    row["attempts"].append(dict(record, correct=correct))
                    if correct:
                        return self._terminal("correct", instant)
                    return "continue"
            except Exception:
                self._halt()
                raise Rejected("DENIED") from None
            raise Rejected("INVALID")

    def finish(self, session):
        return self._end(session, "finish")

    def expire(self, session):
        return self._end(session, "expire")

    def interrupt(self, session):
        if self._writer.locked():
            self._controller.stop("disconnected")
            return
        return self._end(session, "interrupt")

    def _end(self, session, action):
        with self._exclusive():
            self.guard(session)
            at = self._tick()
            if action == "interrupt":
                try:
                    return self._terminal("interrupted", at)
                finally:
                    self._halt()
            if self._elapsed(at) > self._row["cap_ms"]:
                return self._terminal("timeout", at)
            if action == "poll":
                return "live"
            require(action == "finish" and self._display is None, "CONFLICT")
            return self._terminal("incorrect" if self._row["attempts"] else "omitted", at)

    def locked(self, session):
        """Recheck the last terminal receipt for closure, never the retired role lease."""
        with self._exclusive():
            require(self._row is None and self._ledger and self._receipts, "INCOMPLETE")
            row, receipt = self._ledger[-1], self._receipts[-1]
            require(row["session"] == ident(session) and receipt["kind"] == "terminal",
                    "DENIED")
            original = self._controller.journal.read(receipt)
            note = decode(original)
            require(sha(original) == self._hashes[-1] and note["event"] == "terminal"
                    and note["release"] == self._release["id"] and note["session"] == session
                    and note["slot"] == row["slot"]
                    and note["payload"]["row_sha256"] == sha(encode(row)), "CONFLICT")
            self._live()
            return True

    def seal(self):
        """Controller-only summary. The blind scorer sees no timing before A20."""
        with self._exclusive():
            require(self._row is None and self._ledger, "INCOMPLETE")
            raw = self._controller.journal.read_many(self._receipts)
            require([sha(data) for data in raw] == self._hashes, "CONFLICT")
            digests = [decode(data)["payload"]["row_sha256"] for r, data in
                       zip(self._receipts, raw, strict=True) if r["kind"] == "terminal"]
            require(digests == [sha(encode(r)) for r in self._ledger], "CONFLICT")
            self._sealed = True
            return decode(encode(dict(rows=self._ledger)))["rows"]
