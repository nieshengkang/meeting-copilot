"""A19 control process. No desk has a handle to the scheduler, clock or event ledger."""
from contextlib import contextmanager
from hashlib import sha256
from secrets import token_hex
from threading import Lock

import judge
from calibration import validate_response
from forms import Sources
from handoff import _request, _session
from jobs import process_ref
from pipe import DONE
from rebuild import slot_proof as check_events
from release import Release
from rubrics import Book
from wire import ROWS, Rejected, decode, encode, fields, frame, ident, integer, require, sha, unframe

_HZ = 1_000_000_000
_STAGE = "timing_collected"


def book(records):
    """Reopen the exact attachments and original roots, never a desk's copy."""
    gate = records.release
    require(type(gate) is Release and gate.c._records is records, "DENIED")
    gate.c.active()
    s, g, m, p, frozen = (records.original(k) for k in ("S", "G", "M", "P", "F"))
    labels = {k: records.original(k) for k in "ABLC"}
    raw = gate._material()
    result = Book(s, g, m, p, labels, raw=raw, frozen=frozen)
    require(frozen["parent_refs"] == records.parents("F", ticket=True)
            and gate._material() == raw, "CONFLICT")
    start, grants = gate._locked["start_timing"]
    require(encode(records.original("start_timing")) == start and len(grants) == 80)
    assignments = [decode(g) for g in grants]
    require(sha(encode(dict(grants=assignments))) == frozen["grants_sha256"], "CONFLICT")
    pairs = {pair["pair"]: pair for pair in p["pairs"]}
    for plan, grant in zip(result._slots, assignments, strict=True):
        pair = pairs[plan["pair"]]
        require(grant["slot"]["group"] == pair["group"] and
                result._targets[plan["target"]][0] == pair["snapshot_ref"], "CONFLICT")
    gate.c.active()
    return result


def _grant(records, rules, slot):
    raw, grants = records.release._locked["start_timing"]
    plan = rules._slots[slot-1]
    grant = decode(grants[slot-1])
    assignment = grant["slot"]
    require(assignment["slot"] == slot and assignment["reader_ref"] == rules.actor(plan["reader"])
            and all(assignment[k] == plan[k] for k in ("arm", "target"))
            and all(assignment[k] == v for k, v in records.w.domain.items())
            and decode(raw)["material"] == rules.context_sha256, "CONFLICT")
    return grant


def _task(rules, slot, *, aliases=None):
    """The authorized product input and neutral response form are distinct byte streams."""
    snapshot, item = rules.task(slot)
    plan = rules._slots[slot-1]
    require(plan["target"] == item["target"] and item["cap_ms"] == plan["cap_ms"])
    ref = rules._targets[plan["target"]][0]
    sources = Sources(dict(input=snapshot))
    rows, mapping = [], {}
    originals = sources.items
    if aliases is None:
        aliases = [v["key"] for v in originals]
    for k, original in zip(aliases, originals, strict=True):
        require(ident(k) not in mapping and len(k) == 32)
        source, version = sources._in[original["key"]]
        mapping[k] = source, version
        rows.append(dict(source=k, version="document" if version else None,
                         label=original["label"], text=original["text"]))
    return (encode(dict(snapshot_ref=ref, snapshot=snapshot)),
            encode(dict(**rules.blank(slot, plan["reader"]), sources=rows)), mapping)


def _restore(rules, slot, mapping, answer):
    snapshot, item = rules.task(slot)
    keys = item["field_spec"]["fields"]
    fields(answer, ["status", "reason", *keys])
    clean = dict(status=answer["status"], reason=answer["reason"])
    for k in keys:
        rows = answer[k]
        require(type(rows) is list and 0 < len(rows) <= ROWS)
        clean[k] = []
        for pos in rows:
            fields(pos, "source version start end")
            key = ident(pos["source"])
            require(key in mapping)
            source, version = mapping[key]
            require(pos["version"] == ("document" if version else None))
            clean[k].append(dict(source=source, version=version,
                                 start=integer(pos["start"]), end=integer(pos["end"])))
    return validate_response(snapshot, item["field_spec"], clean)


def _elapsed(row, tick, status):
    if status in ("omitted", "interrupted"):
        return None
    if status == "timeout":
        return row["cap_ms"]
    return ((tick-row["start_tick"])*1000 + _HZ-1)//_HZ


def _late(row, tick):
    require(integer(tick) >= row["start_tick"], "CONFLICT")
    return (tick-row["start_tick"])*1000 > row["cap_ms"]*_HZ


def _index(records, head, size, digest):
    binding = dict(release=records.at("start_timing").receipt,
                   count=size, head=head, collected=digest)
    proof = records.w.call("current", purpose="slot_index", binding=binding)
    require(encode(fields(proof, binding.keys())) == encode(binding), "CONFLICT")


def _tip(row):
    return sha(encode(row))


def _display_digest(report, product, form):
    # Bind the actual two length-prefixed payloads in first-presentation
    # order as well as the sealed assignment and observer evidence.
    digest = sha256()
    for raw in (encode(report), product, form):
        digest.update(len(raw).to_bytes(4, "big"))
        digest.update(raw)
    return digest.hexdigest()


def _show(records, binding):
    result = records.w.call("current", purpose="slot_display", session=binding["session"])
    fields(result, "binding first receipt")
    require(encode(result["binding"]) == encode(binding) and ident(result["receipt"]), "CONFLICT")
    first = result["first"]
    require(type(first) is list and len(first) == 2)
    for window, seen in zip(binding["windows"], first, strict=True):
        fields(seen, "launch observation tick sha256")
        require(seen["launch"] == window["launch"] and seen["sha256"] == window["sha256"]
                and ident(seen["observation"]) and
                integer(seen["tick"]) >= binding["start_tick"], "CONFLICT")
    require(first[0]["observation"] != first[1]["observation"]
            and first[0]["tick"] <= first[1]["tick"])
    return result


def _header(entry, io):
    request = unframe(io.read_frame())
    require(request == _request(entry) and integer(request["seq"]) == 1, "DENIED")


class Slots:
    """A single instance lives only between this run's A19 release and collection.

    issue returns a fresh private launch Entry. The independent monitor owns
    the Browser and Job and processes the no-content timed_window commands.
    """
    def __init__(self, controller, issue):
        self.c, self.r, self._issue = controller, controller._records, issue
        self._mutex = Lock()
        self._current = self._previous = self._interrupt = None
        self._closed = False
        self._consumed = 0
        self._entries, self._rows, self._spent = [], [], set()
        with controller._writer, self._action():
            require(not hasattr(self.r, "_timed") and controller._pending is None
                    and callable(issue), "CONFLICT")
            self.r._timed = self
            self.rules = book(self.r)
            self._release = self.r.at("start_timing")
            start = self.r.original("start_timing")
            require(start["parents"] == self.r.parents("start_timing", ticket=True)
                    and start["stage"] == "A19", "DENIED")
            self._remaining = integer(start["budget_ms"], 1)
            self.expires = self._release.expires

    def _halt(self, reason):
        self._closed = True
        row = self._current
        if row and self._consumed == row["slot"] and "end_state" not in row:
            # Keep only the stop classification locally once authority is lost.
            # A reserved slot lacking a terminal record can never be reopened.
            self._interrupt = dict(slot=row["slot"], end_state="interrupted", elapsed_ms=None,
                                   wrong_attempts=sum(not a["correct"] for a in row.get("attempts", [])))
        self.c.close(reason)

    @contextmanager
    def _action(self):
        if not self._mutex.acquire(False):
            self._halt("contended")
            raise Rejected("CONFLICT")
        try:
            require(not self._closed, "DENIED")
            self.c.active()
            self.r.check_next(_STAGE)
            yield
        except BaseException as err:
            self._halt("interrupted")
            if not isinstance(err, Exception):
                raise
            raise Rejected("DENIED") from None
        finally:
            self._mutex.release()

    def _now(self):
        # Sample immediately on receipt, before parsing or any remote check.
        w = self.c.w
        with w._gate:
            require(not w.closed and w._origin is not None)
            stamp = w._tick()
            w._clock.read(stamp)
            return integer(stamp - w._origin.tick)

    def _once(self, key):
        require(ident(key) not in self._spent, "CONFLICT")
        self._spent.add(key)

    def _check(self, *, dispatch=False):
        self.c.active()
        require(not self._closed and self._current is not None and self.r._timed is self)
        self.r.check_next(_STAGE)
        n = self._current["slot"]
        if dispatch:
            actual = self.r.release.check("A19", remaining_ms=self._remaining, slot=n)
            require(actual == self._release.receipt, "CONFLICT")
        else:
            live = self.c.w.call("current", purpose="timing_scope", slot=self._grant["slot"])
            require(encode(live) == encode(self._grant), "DENIED")
        self.c.authority.reauthorize(self._peer, self._permit)
        self.c.w.now().check(0, self.expires, self._remaining if dispatch else 0)

    def _append(self, kind, payload, *, original=False):
        row, number = self._current, len(self._entries)+1
        raw = payload if original else encode(dict(schema="ccr032/1", release=self._release.receipt,
                    event=kind, session=row["session"], slot=row["slot"], payload=payload))
        ref = self.r.journal.stage(raw, kind=_STAGE, category=kind)
        event = dict(id=ref, seq=number, kind=kind, length=len(raw), sha256=sha(raw),
                     session=row["session"], slot=row["slot"], release=self._release.receipt,
                     hold=self._hold, previous=_tip(self._entries[-1]) if self._entries else None)
        self.c.w.call("reserve", purpose="slot_event", event=event)
        self._entries.append(event)
        return number

    def _window(self, command, **params):
        request = dict(hold=self._hold, session=self._current["session"],
                       connection=self._permit.connection, command=command, **params)
        result = self.c.w.call("current", purpose="timed_window", request=request)
        fields(result, "request result")
        require(encode(result["request"]) == encode(request))
        return result["result"]

    def _entry(self, kind):
        e = self._issue(kind, self._hold)
        self._once(e.instance)
        require(all(getattr(e, k) == self.c.w.domain[k] for k in ("batch", "run", "epoch", "device_ref"))
                and e.action == "answer" and e.kind == kind, "DENIED")
        if kind == "judge":
            require(e.desktop is None and e.role == "CONTROL" and e.client.pid not in self._pids)
        else:
            key = "answer" if kind == "attempt" else kind
            window = self._windows[key]
            require(e.role == self._permit.role and e.subject == self._permit.subject_ref
                    and e.desktop == self._peer.entry.desktop and e.client.pid == window["owner"]
                    and e.launch == window["launch"], "DENIED")
        return e

    def _deliver(self, kind, raw):
        entry = self._entry(kind)
        window = self._windows[kind]
        ready = self._window("focus", marker=window["marker"])
        activation = ident(fields(ready, "activation")["activation"])
        with _session(entry, self._halt, server=True) as io:
            _header(entry, io)
            io.empty()
            self._check(dispatch=True)
            io.check()
            digest = sha(raw)
            io.write(frame(dict(schema="ccr032/1", request=entry.request,
                                view_ref=self._view if kind=="answer" else token_hex(16), seq=1, payload_ref=digest)))
            io.write(len(raw).to_bytes(4, "big") + raw)
            reply = fields(unframe(io.read_frame()), "status receipt next")
            require(reply["status"] == "OK" and reply["next"] is None)
            io.empty()
            io.check()
            io.write(DONE)
        return dict(**window, activation=activation, receipt=ident(reply["receipt"]), sha256=digest)

    def open(self, peer):
        with self._action():
            require(self._current is None and len(self._rows) < 80 and
                    (self._previous is None or self._previous.completed), "CONFLICT")
            slot = len(self._rows)+1
            plan = self.rules._slots[slot-1]
            grant = self._grant = _grant(self.r, self.rules, slot)
            require(peer.role == plan["reader"] and peer.entry.kind is None)
            permit = self.c.authority.authorize(peer, "A19", "answer", grant["slot"]["group"],
                         ["prompt", "source"], kind=_STAGE, object_ref=grant["scope"])
            require(permit.connection not in self.c._issued and permit.subject_ref ==
                    grant["slot"]["reader_ref"] and permit.group == grant["slot"]["group"])
            self.c._issued.add(permit.connection)
            peer.receive()
            self._peer, self._permit = peer, permit
            self.expires = min(self.expires, permit.expires, integer(grant["expires"]))
            self._current = row = dict(plan, actor_ref=permit.subject_ref, session=token_hex(16))
            self._rejects, self._view = 0, token_hex(16)
            self._once(row["session"])
            self._once(self._view)
            self._check(dispatch=True)
            self._hold = self.c.w.call("reserve", purpose="timed_slot", slot=slot,
                    release=self._release.receipt, assignment=grant["scope"], session=row["session"],
                    connection=permit.connection, scope=permit.scope, previous=self._clear if slot>1 else None
                    )["reservation"]
            self._consumed = slot
            seq = self._append("consume", row)
            self._check(dispatch=True)
            start = dict(start_tick=self._now(), frequency=_HZ)
            row.update(consume_seq=seq, **start, attempts=[])
            self._append("start", start)
            product, form, self._mapping = _task(self.rules, slot)
            self._append("renderer", product, original=True)
            self._append("answer", form, original=True)
            self._check(dispatch=True)
            result = self._window("start", assignment=grant["scope"], reader=permit.subject_ref,
                                  arm=row["arm"], desktop=peer.entry.desktop)
            fields(result, "assignment windows")
            self._windows, self._pids = {}, set()
            for kind, window in zip(("renderer", "answer"), result["windows"], strict=True):
                fields(window, "kind launch marker tempRef owner pid")
                require(window["kind"] == kind)
                for k in ("launch", "tempRef"):
                    self._once(window[k])
                self._pids.update(integer(window[k], 1) for k in ("owner", "pid"))
                self._windows[kind] = window
            require(len(self._pids) == 4)
            windows = [self._deliver("renderer", product), self._deliver("answer", form)]
            binding = dict(session=row["session"], start_tick=start["start_tick"], slot=slot,
                           hold=self._hold, release=self._release.receipt, assignment=result["assignment"],
                           grant=grant["scope"], view=self._view, build=self.rules.versions[row["arm"]],
                           windows=windows)
            self._check()
            report = _show(self.r, binding)
            require(report["first"][1]["tick"] <= self._now())
            self._append("presentation", report)
            self._append("display", dict(packet_sha256=_display_digest(report, product, form)))
            self._check()

    def _terminal(self, tick, status):
        row = self._current
        terminal = dict(end_state=status, end_tick=tick, elapsed_ms=_elapsed(row, tick, status),
                        wrong_attempts=sum(not a["correct"] for a in row["attempts"]))
        row.update(terminal)
        self._append("terminal", dict(**terminal, row_sha256=_tip(row)))
        return "locked"

    def _clear_slot(self):
        self._check()
        clear = self._window("finish")
        self._clear = ident(fields(clear, "receipt")["receipt"])
        self._once(self._clear)
        self._append("clear", clear)
        self._check()
        self._peer.reply(dict(status="OK", receipt=token_hex(16), next=None))
        self._previous = self._peer
        self._rows.append(self._current)
        self._remaining -= self._current["cap_ms"]
        self._current = self._permit = self._peer = self._mapping = None

    def _judge(self, answer):
        _, item = self.rules.task(self._current["slot"])
        entry = self._entry("judge")
        self._once(entry.launch)
        entry.check()
        expected = process_ref(entry.client)
        self.c.w.call("reserve", purpose="judge", launch=entry.launch, hold=self._hold, identity=expected,
                      instance=entry.instance, version=item["judge_ref"])
        result = self._window("judge", launch=entry.launch, identity=expected)
        require(fields(result, "launch")["launch"] == entry.launch)
        return judge.evaluate(entry, self._halt, self._check, answer, item["alternatives"])

    def _response(self, raw, tick):
        row = self._current
        n = len(row["attempts"])+1
        if _late(row, tick):
            self._append("late", dict(seq=n, received_tick=tick))
            return self._terminal(tick, "timeout")
        category = "envelope"
        try:
            packet = fields(decode(raw), "view seq answer")
            category = "sequence"
            require(packet["view"] == self._view and integer(packet["seq"]) == n)
            category = "answer"
            answer = packet["answer"]
            if answer is not None:
                answer = _restore(self.rules, row["slot"], self._mapping, answer)
        except Rejected:
            self._rejects += 1
            self._append("invalid", dict(reject_seq=self._rejects,
                                        received_tick=tick, category=category))
            return "invalid"
        if answer is None:
            return self._terminal(tick, "incorrect" if row["attempts"] else "omitted")
        require(n <= ROWS, "INCOMPLETE")
        attempt = dict(seq=n, received_tick=tick, answer=answer)
        self._append("submission", raw, original=True)
        self._append("attempt", attempt)
        correct = self._judge(answer)
        self._check()
        self._append("judgment", dict(seq=n, correct=correct))
        row["attempts"].append(dict(**attempt, correct=correct))
        if correct:
            return self._terminal(tick, "correct")
        after = self._now()
        return self._terminal(after, "timeout") if _late(row, after) else "continue"

    def receive(self):
        """The authenticated answer worker uses a fresh pipe on every attempt."""
        with self._action():
            self._check()
            entry = self._entry("attempt")
            with _session(entry, self._halt, server=True) as io:
                _header(entry, io)
                meta = fields(unframe(io.read_frame()), "request kind length sha256")
                require(meta["request"] == entry.request and meta["kind"] == "attempt")
                raw, tick = io.read_timed_frame(expected=integer(meta["length"], 1),
                                                clock=self._now)
                io.empty()
                io.check()
                self._check()
                require(meta["sha256"] == sha(raw[4:]))
                outcome = self._response(raw[4:], tick)
                self._check()
                io.check()
                reply = (dict(status="REJECTED", code="INVALID") if outcome == "invalid"
                         else dict(status="OK", receipt=token_hex(16), next=outcome))
                io.write(frame(reply))
                require(io.read(4) == DONE)
                io.empty()
            if outcome == "locked":
                self._clear_slot()
            return outcome

    def poll(self):
        """The host dispatches once an attempt is waiting, or checks for idle timeout."""
        with self._action():
            self._check()
            tick = self._now()
            if _late(self._current, tick):
                self._terminal(tick, "timeout")
                self._clear_slot()
                return True
            return False

    def disconnect(self):
        self._halt("disconnected")

    def missing(self):
        """No event or elapsed time is fabricated for the unissued suffix."""
        return dict(interrupted=self._interrupt, unopened=list(range(
            self._consumed+1, 81)))

    def collect(self):
        with self._action():
            require(len(self._rows) == 80 and self._current is None and
                    self._previous.completed, "INCOMPLETE")
            data = dict(exposures=self._rows, notes=_notes(self._rows))
            raw = encode(data)
            self._closed = True
            self.c.w.call("reserve", purpose="slot_index", release=self._release.receipt,
                          count=len(self._entries), head=_tip(self._entries[-1]), collected=sha(raw))
            return decode(raw)


def _notes(rows):
    return [dict(slot=r["slot"], session=r["session"], seq=a["seq"], answer=a["answer"],
                 correct=a["correct"]) for r in rows for a in r["attempts"]]


def _originals(records, entries):
    release = records.at("start_timing").receipt
    journal, side, prior, ids = [], {}, None, set()
    for n, receipt in enumerate(entries, 1):
        fields(receipt, "id seq kind length sha256 session slot release hold previous")
        ref, kind = ident(receipt["id"]), receipt["kind"]
        require(ref not in ids and receipt["previous"] == prior and integer(receipt["seq"]) == n
                and receipt["release"] == release, "CONFLICT")
        ids.add(ref)
        prior = _tip(receipt)
        raw = records.journal.audit(ref)
        require(sha(raw) == receipt["sha256"] and len(raw) == integer(receipt["length"], 1))
        slot = integer(receipt["slot"], 1)
        if kind in ("renderer", "answer", "submission"):
            side.setdefault(slot, []).append((kind, raw, receipt))
            continue
        packet = fields(decode(raw), "schema release event session slot payload")
        require(packet["schema"] == "ccr032/1" and packet["release"] == release
                and packet["event"] == kind and integer(packet["slot"], 1) == slot
                and packet["session"] == receipt["session"])
        if kind in ("presentation", "clear"):
            side.setdefault(slot, []).append((kind, packet["payload"], receipt))
        else:
            journal.append((receipt, packet))
    return journal, side, prior


def _projection(records, rules, row, side, shown, used):
    n, session = row["slot"], row["session"]
    attempts = row["attempts"]
    require([k for k, _, _ in side] ==
            ["renderer", "answer", "presentation", *(["submission"]*len(attempts)), "clear"])
    product, form, report, *submitted, clear = [payload for _, payload, _ in side]
    grant = _grant(records, rules, n)
    binding = fields(report["binding"], "session start_tick slot hold release assignment grant "
                                        "view build windows")
    for _, _, receipt in side:
        require(receipt["session"] == session and receipt["hold"] == binding["hold"])
    require(binding["session"] == session and integer(binding["slot"]) == n
            and binding["release"] == records.at("start_timing").receipt
            and binding["grant"] == grant["scope"] and binding["build"] == rules.versions[row["arm"]]
            and integer(binding["start_tick"]) == row["start_tick"])
    names = [session, binding["view"], binding["hold"], fields(clear, "receipt")["receipt"]]
    aliases = [s["source"] for s in decode(form)["sources"]]
    exact_product, exact_form, mapping = _task(rules, n, aliases=aliases)
    require(product == exact_product and form == exact_form, "CONFLICT")
    for kind, raw, window in zip(("renderer", "answer"), (product, form), binding["windows"], strict=True):
        fields(window, "kind launch marker tempRef owner pid activation receipt sha256")
        require(window["kind"] == kind and window["sha256"] == sha(raw))
        names.extend((window["launch"], window["tempRef"]))
    for name in [*names, *aliases]:
        require(ident(name) not in used, "CONFLICT")
        used.add(name)
    require(_display_digest(report, product, form) == shown and
            encode(_show(records, binding)) == encode(report), "CONFLICT")
    tick, ok = report["first"][1]["tick"], False
    for seq, (raw, attempt) in enumerate(zip(submitted, attempts, strict=True), 1):
        packet = fields(decode(raw), "view seq answer")
        require(packet["view"] == binding["view"] and integer(packet["seq"]) == seq)
        answer = _restore(rules, n, mapping, packet["answer"])
        require(encode(answer) == encode(attempt["answer"]) and not ok and
                tick <= integer(attempt["received_tick"]) <= row["end_tick"], "CONFLICT")
        tick = attempt["received_tick"]
        require(not _late(row, tick))
        ok = rules.check(n, answer)
        require(ok is attempt["correct"])
    end = integer(row["end_tick"])
    state = ("correct" if ok else "timeout" if _late(row, end) else
             "incorrect" if attempts else "omitted")
    require(end >= tick and (not ok or tick == end) and state == row["end_state"]
            and encode(dict(elapsed=row["elapsed_ms"])) == encode(dict(elapsed=_elapsed(row, end, state)))
            and integer(row["wrong_attempts"]) == len(attempts)-int(ok), "CONFLICT")


def slot_proof(records, collected):
    """V, blind and commit paths all reopen physical bytes before accepting any projection."""
    records.release.c.active()
    runner = getattr(records, "_timed", None)
    require(type(runner) is Slots and runner.r is records and runner._closed
            and runner._current is None and runner._interrupt is None, "INCOMPLETE")
    rows = fields(collected, "exposures notes")["exposures"]
    require(type(rows) is list and len(rows) == 80)
    rules = book(records)
    journal, side, head = _originals(records, runner._entries)
    _index(records, head, len(runner._entries), _tip(collected))
    digest = check_events(journal, rows)
    seen = {packet["slot"]: packet["payload"]["packet_sha256"]
            for rec, packet in journal if rec["kind"] == "display"}
    require(side.keys() == seen.keys() == set(range(1, 81)))
    used, previous = set(), 0
    for plan, row in zip(rules._slots, rows, strict=True):
        fields(row, [*plan, *"actor_ref session consume_seq start_tick frequency attempts "
                     "end_state end_tick elapsed_ms wrong_attempts".split()])
        require(encode(plan) == encode({k: row[k] for k in plan})
                and row["actor_ref"] == rules.actor(plan["reader"]) and type(row["attempts"]) is list
                and integer(row["frequency"]) == _HZ and previous <= integer(row["start_tick"]))
        n = plan["slot"]
        _projection(records, rules, row, side[n], seen[n], used)
        previous = row["end_tick"]
    require(encode(dict(notes=collected["notes"])) == encode(dict(notes=_notes(rows))))
    records.release.c.active()
    return digest


def validate_stage(records, kind, payload):
    require(kind == _STAGE)
    records.check_next(kind)
    slot_proof(records, payload)
    return records._timed.expires


class TimedWindow:
    """No-content command handler in the independent Browser supervisor.

    The management dispatcher routes one registered hold to one supervisor.
    Controller requests never contain product bytes or judgment material.
    """
    def __init__(self, browser, *, hold, connection, session):
        from browser import Browser
        require(type(browser) is Browser)
        self.browser, self.bound = browser, dict(hold=ident(hold), connection=ident(connection),
                                                  session=ident(session))
        self.started = self.closed = False

    def handle(self, request):
        try:
            return dict(request=request, result=self._handle(request))
        except Exception:
            self.closed = True
            self.browser._guardian.stop("timed_window")
            raise Rejected("DENIED") from None

    def _handle(self, request):
        b, command = self.browser, request["command"]
        require(not self.closed and all(request[k] == v for k, v in self.bound.items()))
        base = [*self.bound, "command"]
        if command == "start":
            fields(request, [*base, "assignment", "reader", "arm", "desktop"])
            require(not self.started)
            self.started = True
            marks = b.start()
            plan = b._plan
            require(plan["mode"] == "timed" and plan["windows"][0]["arm"] == request["arm"]
                    and plan["slot"] == request["assignment"] and plan["owner"] == request["reader"]
                    and plan["desktop"] == request["desktop"] and plan["task"] == self.bound["hold"])
            windows = []
            for marker in marks:
                instance = b._instances[marker]
                window = {k: instance["window"][k] for k in ("kind", "launch", "marker", "tempRef")}
                windows.append(dict(**window, pid=instance["pid"], owner=instance["owner"]))
            return dict(assignment=b._pin, windows=windows)
        require(self.started)
        if command == "focus":
            fields(request, [*base, "marker"])
            return dict(activation=b.focus(request["marker"]))
        if command == "judge":
            fields(request, [*base, "launch", "identity"])
            require(b._seen == b._instances.keys() and ident(request["identity"]))
            return dict(launch=b._guardian.start(request["launch"], "judge",
                                                  expected=request["identity"]))
        fields(request, base)
        require(command == "finish")
        self.closed = True
        return dict(receipt=b.finish())
