"""Controller-only A20. A Q handoff sees one Blind.desk(), never the internal paper."""
from threading import Lock

from admission import coverage
from algorithms import call
from blind import Blind
from calibration import validate_calibration
from gold import verify as verify_gold
from rebuild import events
from release import Release
from views import Session
from wire import decode, encode, fields, ident, integer, require, sha

_REASONS = {"evidence", "scope", "conflict", "insufficient"}


def _digest(value):
    return sha(encode(value))


def _active(records, kind):
    records.check_next(kind)
    release = records.release
    require(type(release) is Release and release.c._records is records, "DENIED")
    release.c.active()
    records.w.now().check(0, records.at("timing_collected").expires)
    return release


def _aliases(answers):
    """Check injectivity across papers, even for repeated attempts on the same item."""
    seen = set()
    for row in answers["rows"]:
        item = row["paper"]
        aliases = [item["paper_ref"], item["rubric_alias"], *item["evidence"],
                   *{entry["source"] for entry in item["evidence"].values()}]
        for name in aliases:
            require(len(ident(name)) == 32 and all(c in "0123456789abcdef" for c in name)
                    and name not in seen, "CONFLICT")
            seen.add(name)
        require(row["mark"]["reason"] in _REASONS)


def _replay(records, answers):
    from slots import book, slot_proof
    state = records.original("timing_collected")
    proof = slot_proof(records, state)
    plan = book(records)
    _aliases(answers)
    ctx = decode(records.release._material())
    require(_digest(ctx) == plan.context_sha256, "CONFLICT")
    s, g = records.original("S"), records.original("G")
    snapshots = {r["snapshot_ref"]: r["input"] for r in s["selections"]
                 if r["partition"] == "holdout" and r["replay_of"] is None}
    result = events(plan._slots, state, answers, ctx["roles"], ctx["items"], snapshots, g["owners"])
    require(len(result) == 80)
    return dict(events=result), proof


def verify(records):
    """Controller-internal replay from sealed attempts. No disclosure to V here."""
    records.at("timing")
    expected, _ = _replay(records, records.original("answers"))
    require(encode(expected) == encode(records.original("timing")), "CONFLICT")
    return expected["events"]


def _unblind(records, binding):
    approval = records.w.call("current", purpose="unblind", binding=binding)
    fields(approval, "binding receipt expires")
    require(encode(approval["binding"]) == encode(binding) and
            ident(approval["receipt"]) != records.at("answers").receipt, "DENIED")
    records.w.now().check(0, integer(approval["expires"]))
    return approval


class Papers:
    """Only one active, non-restartable sequence per release."""
    def __init__(self, controller):
        from slots import book, slot_proof
        self._r = records = controller._records
        release = _active(records, "answers")
        require(release.c is controller and not hasattr(release, "_papers"), "CONFLICT")
        release._papers = self
        self._guard = Lock()
        self._c = controller
        self._session = self._peer = self._permit = None
        self._connections, self._used = set(), set()
        self._blocked = False
        self._answers = self._timing = None
        self._groups = coverage(records.original("S"), primary_only=True)
        state = records.original("timing_collected")
        self._proof = slot_proof(records, state)
        self._blind = Blind(book(records), **state, authorize=self._authorize,
                            read_lock=records.original)
        self._total = len(state["notes"])

    def _authorize(self, role):
        p = self._permit
        require(p is not None and p.role == p.audience == role, "DENIED")
        _active(self._r, p.kind)
        self._c.authority.reauthorize(self._peer, p)
        return p.subject_ref

    def _bind(self, peer, permit, kind):
        require(not self._blocked and not self._session and permit.kind == kind and
                permit.connection not in self._connections and ident(permit.object_ref), "DENIED")
        self._c.authority.check_roster(None, self._groups, permit=permit)
        self._peer, self._permit = peer, permit
        self._connections.add(permit.connection)
        return self._authorize("Q" if kind == "answers" else "V")

    def _forget(self):
        if self._session:
            self._session.close()
        self._session = self._peer = self._permit = None

    def open(self, peer, permit):
        with self._guard:
            self._bind(peer, permit, "answers")
            self._blocked = True
            self._session = Session(self._c, peer, permit, kind="blind", target=permit.object_ref)
            desk = self._blind.desk()
            names = [desk["items"][0]["id"], *(s["source"] for s in desk["sources"])]
            require(self._used.isdisjoint(names) and len(set(names)) == len(names), "CONFLICT")
            self._used.update(names)
            card = self._session._seal(desk)
            self._blocked = False
            return card

    def submit(self, peer, message):
        with self._guard:
            require(not self._blocked and self._session and peer is self._peer, "DENIED")
            self._blocked = True
            try:
                answer = self._session.consume(peer, message)
                rows = fields(answer, "reviewed")["reviewed"]
                require(type(rows) is list and len(rows) == 1 and type(rows[0]) is dict and
                        rows[0].get("reason") in _REASONS)
                self._blind.review(answer)
                self._authorize("Q")
                self._blocked = False
                return True
            finally:
                self._forget()

    def lock(self, peer, permit):
        """Private aggregate for the controller's Q lock, not a desk return value."""
        with self._guard:
            self._bind(peer, permit, "answers")
            try:
                require("paper" in permit.fields and self._answers is None, "DENIED")
                lock = self._blind.lock()
                self._blocked = True
                require(len(lock["rows"]) == self._total, "INCOMPLETE")
                _aliases(lock)
                self._authorize("Q")
                self._answers = _digest(lock)
                self._blocked = False
                return lock
            finally:
                self._forget()

    def unblind(self, peer, permit):
        with self._guard:
            self._bind(peer, permit, "timing")
            self._blocked = True
            try:
                require("proof" in permit.fields, "DENIED")
                answers = self._r.original("answers")
                require(self._answers == _digest(answers), "CONFLICT")
                expected, proof = _replay(self._r, answers)
                require(proof == self._proof, "CONFLICT")
                self._binding = dict(domain=self._r.w.domain, scope=permit.scope,
                                     subject=permit.subject_ref, connection=permit.connection,
                                     parents=self._r.parents("timing", ticket=True),
                                     receipt=self._r.at("answers").receipt, proof=proof)
                self._approval = _unblind(self._r, self._binding)
                result = dict(events=self._blind.unblind())
                require(encode(result) == encode(expected), "CONFLICT")
                self._authorize("V")
                self._timing = _digest(result)
                return result
            finally:
                self._forget()


def inputs(records):
    """The private controller prepares an isolated processor's minimal request."""
    _active(records, "timing_lock")
    original = {key: records.original(key) for key in "SGMPABLC"}
    s, g, m, p = (original[k] for k in "SGMP")
    labels = {k: original[k] for k in "ABLC"}
    raw = records.release._material()
    require(sha(raw) == records.original("F")["context_sha256"], "CONFLICT")
    context = decode(raw)
    cal = validate_calibration(s, g, context["items"], judge_ref=context["versions"]["evaluator"],
                               case_criteria=verify_gold(s, g, m, labels))
    return dict(m=m, p=p, calibration=cal, events=verify(records))


def worker(request):
    """First timing processor gets no controller, V result or credentials."""
    fields(request, "m p calibration events")
    return dict(timing=call("timing", request["m"], request["p"], request["calibration"],
                            request["events"]))


def first_binding(records, result):
    fields(result, "timing")
    return dict(domain=records.w.domain, parents=records.parents("timing_lock", ticket=True),
                collected=_digest(records.original("timing_collected")),
                answers=_digest(records.original("answers")),
                timing=_digest(records.original("timing")), result=_digest(result))


def _first(records, result):
    binding = first_binding(records, result)
    confirmation = records.w.call("current", purpose="first_time", binding=binding)
    fields(confirmation, "binding processor_ref receipt expires")
    require(encode(confirmation["binding"]) == encode(binding) and
            ident(confirmation["processor_ref"]) not in
            decode(records.release._material())["roles"].values() and
            ident(confirmation["receipt"]) not in
            {r.receipt for r in records.cut("timing_lock")}, "DENIED")
    records.w.now().check(0, integer(confirmation["expires"]))
    return confirmation


def processor(records):
    """The isolated reconstructor can check separation without reading a first score."""
    result = records.original("timing_lock")
    receipt = _first(records, result)
    require(getattr(records.release, "_first_time", None) == _digest(receipt), "CONFLICT")
    return receipt["processor_ref"]


def validate_stage(records, kind, payload):
    release = _active(records, kind)
    papers = getattr(release, "_papers", None)
    require(type(papers) is Papers and papers._r is records, "DENIED")
    end = records.at("timing_collected").expires
    if kind == "answers":
        require(papers._answers == _digest(payload), "CONFLICT")
        _, proof = _replay(records, payload)
        require(papers._proof == proof, "CONFLICT")
    elif kind == "timing":
        require(papers._timing == _digest(payload), "CONFLICT")
        expected, proof = _replay(records, records.original("answers"))
        require(encode(expected) == encode(payload) and papers._proof == proof, "CONFLICT")
        live = _unblind(records, papers._binding)
        require(encode(live) == encode(papers._approval), "DENIED")
        end = min(end, live["expires"])
    else:
        require(kind == "timing_lock", "DENIED")
        verify(records)
        receipt = _first(records, payload)
        release._first_time = _digest(receipt)
        release._time_processor = receipt["processor_ref"]
        end = min(end, receipt["expires"])
    records.w.now().check(0, end)
    return end
