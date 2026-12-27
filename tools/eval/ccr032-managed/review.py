"""Independent A21 sealing and comparison on the controlled host (E only)."""
from algorithms import call
from bundle import FROZEN
from decision import adjudicate, signature, verify_board
from admission import coverage
from stages import references
from wire import KINDS, Rejected, decode, encode, fields, ident, integer, require, sha

# Deliberately exclude both initial calculations and the derived timing rows.
_INPUTS = (*"SABLCGMPF", "observations", "tracks", "timing_collected", "answers")
_REVEAL = ("timing", "quality_lock", "timing_lock")
_ALGORITHM = sha(b"CCR-032/A21/1.0")
_TIME = FROZEN["timing.py"][1]


def digest(obj):
    return sha(encode(obj if type(obj) is dict else dict(rows=obj)))


def _time_packet(p, events, answers, result):
    return dict(unblind_ref=digest(dict(answers=answers, events=events)),
                answers_ref=digest(answers), timing_ref=digest(dict(events=events)),
                events_ref=digest(events), plan_ref=digest(p), algorithm_ref=_TIME,
                result_ref=digest(result), result=result)


def timing_lock(m, p, cal, events, answers):
    """A20 first computation. Only the isolated timing host runs this function."""
    return _time_packet(p, events, answers, call("timing", m, p, cal, events))


def _quality_packet(raw, marks, tracks_receipt, result):
    a, b = result["quality"], result["tracks"]
    return dict(observations_ref=digest(raw), marks_ref=digest(marks),
                counts_ref=digest([o["totals"].get("audit") for o in raw]),
                tracks_ref=digest(b), score_ref=digest(a),
                missing_ref=digest([a["missing"], b["missing"]]),
                q_receipt=tracks_receipt, result=result)


def _first(a, b, path):
    """Type-sensitive and order-sensitive for lists. Never emit a data value."""
    if type(a) is not type(b):
        return path
    if type(a) is dict:
        if a.keys() != b.keys():
            return path
        for index, name in enumerate(a):
            diff = _first(a[name], b[name], f"{path}/{index}")
            if diff:
                return diff
    elif type(a) is list:
        if len(a) != len(b):
            return path
        for index, (x, y) in enumerate(zip(a, b)):
            diff = _first(x, y, f"{path}/{index}")
            if diff:
                return diff
    elif a != b:
        return path
    return None


def differences(source, recomputed, initial, tracks_receipt):
    """The earned result is immutable. Record each first discrepancy separately."""
    diffs = []
    for name in ("quality", "tracks", "timing", "events"):
        try:
            observed = (initial["timing"]["events"] if name == "events" else
                        initial["timing_lock"]["result"] if name == "timing" else
                        initial["quality_lock"]["result"][name])
            diff = _first(recomputed[name], observed, name)
        except (KeyError, TypeError):
            diff = name
        if diff:
            diffs.append(diff)
    try:
        quality = initial["quality_lock"]
        result = fields(quality["result"], "quality tracks")
        expected = _quality_packet(source["observations"]["raw"], source["tracks"]["marks"],
                                   tracks_receipt, result)
        if _first(expected, quality, "quality_lock"):
            diffs.append("quality_lock")
    except (Rejected, TypeError, KeyError):
        diffs.append("quality_lock")
    try:
        timing = initial["timing_lock"]
        expected = _time_packet(source["P"], recomputed["events"], source["answers"], timing["result"])
        if _first(expected, timing, "timing_lock"):
            diffs.append("timing_lock")
    except (Rejected, TypeError, KeyError):
        diffs.append("timing_lock")
    return diffs


class Review:
    """Holds the V computation privately until its receipt can be re-read."""
    def __init__(self, controller, read_context, approval):
        self._c, self._read, self._approval = controller, read_context, approval
        self._proposal = self._own = self._attestation = None
        self._chief = self._compared = self._board = None

    def _objects(self, kinds):
        c = self._c
        c.guard()
        refs = [c.stages.receipt(k) for k in kinds]
        blobs = c.journal.read_many(refs)
        values = {}
        for kind, blob in zip(kinds, blobs, strict=True):
            doc = decode(blob)
            require(doc["kind"] == kind and (doc["batch"], doc["run"]) == (c.batch, c.run))
            if kind in KINDS:
                require(doc["lane"] == "synthetic" and len(doc["records"]) == 1, "DENIED")
                values[kind] = doc["records"][0]["payload"]
            else:
                require(doc["epoch"] == c.epoch, "DENIED")
                values[kind] = doc["payload"]
        return values, references(refs)

    def _base(self):
        c = self._c
        c.guard()
        require(c.stages.state == "timing_unblinded", "DENIED")
        c.stages.receipt("timing_lock")
        source, links = self._objects(_INPUTS)
        raw = self._read()
        ctx, frozen = decode(raw), source["F"]
        require(sha(raw) == frozen["context_sha256"] and
                frozen["versions"] == ctx["versions"], "CONFLICT")
        groups = coverage(source["S"], primary_only=True)
        c.check_roster(ctx["roles"], groups)
        self._groups, self._roles = tuple(sorted(groups)), ctx["roles"]
        board = decode(encode(self._approval("board")))
        verify_board(c, board, self._roles)
        # Always reread the underlying events, also after V seals and again at
        # final publication. A previous digest cannot prove continued custody.
        from rebuild import slot_proof
        event_ref = slot_proof(c.journal.slot_events(), source["timing_collected"]["exposures"])
        root = digest(dict(inputs=links, context=sha(raw), board=digest(board),
                           slot_events=event_ref))
        return source, ctx, board, root

    def propose(self):
        """Only source facts enter the V calculation. No access to either first score."""
        from rebuild import reconstruct
        source, ctx, board, root = self._base()
        if self._proposal is None:
            own = encode(reconstruct(source, ctx))
            self._c.guard()
            self._own = own
            self._board = encode(board)
            self._roster = encode(coverage(source["S"], primary_only=True))
            self._proposal = encode(dict(input_root=root, algorithm_ref=_ALGORITHM,
                                         recomputed_ref=sha(own)))
        proposal = decode(self._proposal)
        require(proposal["input_root"] == root, "CONFLICT")
        return proposal

    def _attest(self, ref, board):
        require(self._proposal is not None, "INCOMPLETE")
        approval = encode(self._approval(ident(ref)))
        when = signature(self._c, ref, decode(approval), board, role=self._roles["V"],
                         content=decode(self._proposal))
        if self._attestation is None:
            self._attestation = approval
        require(approval == self._attestation, "CONFLICT")
        return when

    def lock(self, v_ref):
        _, _, board, root = self._base()
        self._attest(v_ref, board)
        proposal = decode(self._proposal)
        require(root == proposal["input_root"] and sha(self._own) == proposal["recomputed_ref"])
        return dict(proposal, v_receipt=v_ref, recomputed=decode(self._own))

    def compare(self):
        c = self._c
        require(self._attestation is not None, "DENIED")
        sealed = self._objects(["review_lock"])[0]["review_lock"]
        source, ctx, board, root = self._base()
        self._attest(sealed["v_receipt"], board)
        require(decode(self._attestation)["stage_no"] ==
                c.stages.receipt("review_lock")["stage_no"], "DENIED")
        expected = dict(decode(self._proposal), v_receipt=sealed["v_receipt"],
                        recomputed=decode(self._own))
        require(encode(sealed) == encode(expected) and sealed["input_root"] == root and
                digest(sealed["recomputed"]) == sealed["recomputed_ref"], "CONFLICT")
        # The first direct read of initial calculation bodies occurs here.
        initial, links = self._objects(_REVEAL)
        v = sealed["recomputed"]
        diffs = differences(source, v, initial, c.stages.receipt("tracks")["id"])
        decision = adjudicate(ctx["versions"]["candidate"], board, v["quality"],
                              v["tracks"], v["timing"], diffs)
        decision.update(review_ref=c.stages.receipt("review_lock")["id"], initial_refs=links,
                        board_ref=digest(board), v_signoff=sha(self._attestation))
        c.guard()
        raw = encode(decision)
        if self._compared is None:
            self._compared = raw
        require(self._compared == raw, "CONFLICT")
        return decision

    def decide(self, chief_ref):
        require(self._compared is not None, "DENIED")
        result = self.compare()
        board = self._approval("board")
        require(digest(board) == result["board_ref"], "CONFLICT")
        approval = encode(self._approval(ident(chief_ref)))
        v = decode(self._attestation)
        require(chief_ref != v["signoff"]["receipt_ref"], "DENIED")
        signature(self._c, chief_ref, decode(approval), board, role=board["chief"],
                  content=result, v_time=v["signed_at"])
        if self._chief is None:
            self._chief = approval
        require(self._chief == approval, "CONFLICT")
        self._c.guard()
        return dict(result, chief_receipt=chief_ref, chief_signoff=sha(approval))

    def validate(self, kind, payload, permit):
        require(kind in ("review_lock", "verdict") and permit.stage == "A21"
                and permit.role == "V", "DENIED")
        expected = (self.lock(payload["v_receipt"]) if kind == "review_lock"
                    else self.decide(payload["chief_receipt"]))
        require(permit.subject_ref == self._roles["V"] and permit.group == self._groups, "DENIED")
        require(encode(expected) == encode(payload), "CONFLICT")

        self._watch(kind)
        return True

    def _watch(self, kind):
        # Keep this publication tied to the exact protected bytes used above.
        # The controller probes during the write, including the commit boundary.
        # No call to controller.guard() from this callback (it is itself a probe).
        board, members, groups = self._board, encode(self._roles), self._roster
        read, registry = self._approval, self._c._registry
        records = (self._attestation,) if kind == "review_lock" else (self._attestation, self._chief)

        def current(now):
            require(encode(read("board")) == board, "DENIED")
            registry.check_approver(decode(board)["chief"])
            registry.check_roster(decode(members), decode(groups))
            for raw in records:
                record = decode(raw)
                sign = record["signoff"]
                require(encode(read(sign["receipt_ref"])) == raw and
                        record["signed_at"] <= integer(now) < sign["valid_until"], "DENIED")
            return True

        self._c.watch_signatures(kind, current, stage_no=decode(records[-1])["stage_no"])
