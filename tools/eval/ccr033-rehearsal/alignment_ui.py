"""Single-item Q/C projections. No author, plan, product output or real identifier leaves here."""
from copy import deepcopy
from secrets import token_hex, SystemRandom

from algorithms import call
from calibration import spec, validate_calibration
from forms import Sources
from gold import verify
from roster import plan, verify_support
from views import approved_ranges
from wire import ROWS, fields, ident, integer, require


def _anonymous(value, sources):
    if type(value) is list:
        return [_anonymous(v, sources) for v in value]
    if type(value) is dict:
        if "source" in value:
            return sources.encode(value)
        return {k:_anonymous(v, sources) for k,v in value.items() if k != "id"}
    return value


class Alignment:
    """Private authoring process. A separate controlled handoff is required for each item."""
    def __init__(self, s, ballots, discovery):
        self._d = discovery
        self._groups = discovery.compare()["groups"]
        # Never pair a projected ballot with a different sealed original.
        original, left, right = discovery._both()
        require(original == s and left == ballots["A"] and right == ballots["B"], "CONFLICT")
        self._initialize(s,ballots,self._groups,"align")

    @classmethod
    def _sealed(cls, s, ballots, groups, kind):
        instance = cls.__new__(cls)
        instance._initialize(s,ballots,groups,kind)
        return instance

    def _initialize(self,s,ballots,groups,kind):
        self._groups = groups
        self._sources = {row["snapshot_ref"]:row for row in call("primary", s)}
        self._events = {r: {e["id"]:deepcopy(e) for row in ballots[r]["rows"] for e in row["events"]}
                        for r in "AB"}
        self._round = kind
        self._views, self._replies = {}, {}

    def open(self, i):
        require(self._round in ("align", "resolve") and integer(i) < len(self._groups))
        require(i not in self._replies and i not in self._views)
        group = self._groups[i]
        codes = Sources(self._sources[group["snapshot_ref"]])
        sides = [[_anonymous(self._events[r][key], codes) for key in group[side]]
                 for r,side in (("A","left"), ("B","right"))]
        SystemRandom().shuffle(sides)
        self._views[i] = codes
        return dict(sources=codes.items, proposals=sides, differences=group["reasons"].copy())

    def record(self, i, answer):
        require(integer(i) in self._views)
        codes = self._views.pop(i)
        group = self._groups[i]
        if self._round == "align":
            fields(answer, "decision")
            require(answer["decision"] == "challenge" or
                    (answer["decision"] == "agree" and not group["reasons"]))
            self._replies[i] = answer["decision"]
        else:
            fields(answer, "reason disposition events positions")
            require(answer["reason"] in ("evidence","scope","conflict","duplicate","unclear"))
            require(answer["disposition"] in ("resolved", "unresolved", "excluded"))
            rows = answer["events"]
            require(type(rows) is list and len(rows) <= ROWS and
                    bool(rows) == (answer["disposition"] == "resolved"))
            positions = answer["positions"]
            require(type(positions) is list and 0 < len(positions) <= ROWS)
            self._replies[i] = dict(id=group["id"], reason=answer["reason"],
                                    disposition=answer["disposition"],
                                    positions=[codes.span(p) for p in positions],
                                    events=[codes.decode(e, token_hex(16)) for e in rows])

    @property
    def count(self):
        return len(self._groups)

    def _original_lock(self, inputs, match):
        from discovery import _align, _resolve
        require(not self._views and len(self._replies) == self.count)
        if self._round == "align":
            confirmed = [g["id"] for i,g in enumerate(self._groups) if self._replies[i] == "agree"]
            return _align(*inputs, confirmed)[0]
        return _resolve(*inputs, match, [self._replies[i] for i in range(self.count)])[0]

    def lock(self):
        require(not self._views and len(self._replies) == self.count, "INCOMPLETE")
        if self._round == "align":
            result = self._d.align([g["id"] for i,g in enumerate(self._groups)
                                    if self._replies[i] == "agree"])
            self._round = "resolve"
            self._groups = [g for g in deepcopy(result["groups"]) if g["reasons"]]
            self._replies.clear()
            return result
        require(self._round == "resolve")
        self._round = "sealed"
        return self._d.resolve([self._replies[i] for i in range(self.count)])


class Calibration:
    """Q supplies all fields and combinations before any schedule is drawn."""
    def __init__(self, s, g, m, labels, judge_ref):
        self._s, self._g, self._m = s, g, m
        self._criteria = verify(s, g, m, labels)
        verify_support(s, g, m)
        self._approved = approved_ranges(s, g, labels)
        self._judge = ident(judge_ref)
        eligible = call("eligible", g)
        self.targets = tuple(e["target"] for e in g["events"] if e["target"] in eligible)
        self._events = {e["target"]:e for e in g["events"]}
        self._inputs = {r["snapshot_ref"]:r for r in call("primary",s)}
        self._codes, self._items, self._reasons = {}, {}, {}
        self._locked = False

    def open(self, key):
        require(not self._locked and key in self.targets and
                key not in self._codes and key not in self._items)
        e = self._events[key]
        loc = Sources(self._inputs[self._g["owners"][key]])
        self._codes[key] = loc
        def view(k):
            return loc.encode({n:v for n,v in self._g["locations"][k].items()
                               if n != "snapshot_ref"})
        keys = e["evidence"] + e.get("reply_evidence", []) + e.get("related", [])
        return dict(sources=loc.items, form=spec(e["kind"]), positions=[view(k) for k in keys],
                    semantic=_anonymous(self._approved[key]["semantic"], loc),
                    status=e["status"], exclusion=e.get("exclusion"),
                    accepted=[[view(k) for k in group] for group in e.get("accepted", [])],
                    distractors=[view(k) for k in e.get("distractors", [])],
                    criteria=_anonymous(self._criteria.get(key, []), loc))

    def record(self, key, answer):
        require(not self._locked and key in self._codes)
        loc = self._codes.pop(key)
        fields(answer, "prompt cap_ms alternatives rationale")
        for text in (answer["prompt"], answer["rationale"]):
            require(type(text) is str and text.strip() and text.isprintable())
        form = spec(self._events[key]["kind"])
        combinations = answer["alternatives"]
        require(type(combinations) is list and 0 < len(combinations) <= ROWS)
        mapped = []
        for row in combinations:
            fields(row, ["status", "reason", *form["fields"]])
            converted = dict(status=ident(row["status"]), reason=ident(row["reason"]))
            event = self._events[key]
            require(converted["status"] == event["status"] and
                    converted["reason"] == (event.get("exclusion") or "none"), "CONFLICT")
            for field in form["fields"]:
                require(type(row[field]) is list and 0 < len(row[field]) <= ROWS)
                converted[field] = [loc.span(p) for p in row[field]]
            mapped.append(converted)
        self._items[key] = dict(target=key, prompt_ref=token_hex(16), rubric_ref=token_hex(16),
                                cap_ms=integer(answer["cap_ms"],1), prompt=answer["prompt"],
                                field_spec=form, alternatives=mapped, judge_ref=self._judge)
        self._reasons[key] = answer["rationale"]

    def lock(self):
        require(not self._locked and not self._codes)
        calibration = validate_calibration(self._s, self._g, self._items, judge_ref=self._judge,
                                           case_criteria=self._criteria)
        p = plan(self._m, calibration)
        self._locked = True
        return deepcopy(self._items), self._reasons.copy(), p

class Work:
    """Reopen only the sealed cut at Q/C. A new peer must be authorized per item."""
    def __init__(self, controller, peer, permit, *, judge_ref=None):
        from admission import validate_current
        from discovery import _pair, _align
        require(permit.kind in ("L","C","P"), "DENIED")
        self.c = controller
        self._stage = permit.kind
        self._actor = permit.subject_ref
        self._groups = permit.groups
        self._check(peer, permit)
        source = lambda k: controller.original(peer,permit,k)
        s, a, b = source("S"), source("A"), source("B")
        validate_current(controller,peer,permit,s)
        self._inputs = (s,a,b)
        self._match = None
        if permit.kind == "P":
            labels = dict(A=a,B=b,L=source("L"),C=source("C"))
            self._desk = Calibration(s,source("G"),source("M"),labels,judge_ref)
            self._keys = self._desk.targets
            self.kind = "calibrate"
        else:
            if permit.kind == "C":
                locked = source("L")
                self._match = _align(s,a,b,locked["confirmed"])[0]
                require(self._match == locked, "CONFLICT")
                groups = [g for g in locked["groups"] if g["reasons"]]
                self.kind = "resolve"
            else:
                groups = _pair(s,a,b)[2]["groups"]
                self.kind = "align"
            self._desk = Alignment._sealed(s,dict(A=a,B=b),groups,self.kind)
            self._keys = tuple(range(len(groups)))
        # Shuffle each role/stage independently. All replies return to their
        # original keys, so neither ordering nor the drawing process is changed.
        order = list(self._keys)
        SystemRandom().shuffle(order)
        self._keys = tuple(order)
        self._next, self._pending, self._sealed = 0, None, False
        self._check(peer, permit)

    def _check(self, peer, permit):
        self.c.active()
        self.c._records.check_next(self._stage)
        self.c.authority.reauthorize(peer, permit)
        require(permit.kind == self._stage and permit.groups == self._groups and
                permit.subject_ref == self._actor and permit.fields >= {"source","events"})

    @property
    def count(self):
        return len(self._keys)

    def open(self, peer, permit):
        from views import Session
        self._check(peer,permit)
        require(not self._sealed and self._pending is None and self._next < self.count)
        session = Session(self.c,peer,permit,kind=self.kind,target=permit.object_ref)
        key = self._keys[self._next]
        result = session.open(self._desk.open(key))
        self._pending = session, key, permit
        return result

    def submit(self, peer, message):
        require(not self._sealed and self._pending is not None)
        session,key,permit = self._pending
        self._check(peer,permit)
        self._desk.record(key,session.consume(peer,message))
        self._check(peer,permit)
        self._pending = None
        self._next += 1

    def lock(self, peer, permit):
        self._check(peer,permit)
        require(not self._sealed and not self._pending and self._next == self.count)
        self._sealed = True
        if self.kind == "calibrate":
            result = self._desk.lock()
        else:
            result = self._desk._original_lock(self._inputs,self._match)
        self._check(peer,permit)
        return result
