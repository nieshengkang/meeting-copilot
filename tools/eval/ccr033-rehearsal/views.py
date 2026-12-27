"""Single-handoff desk projections. Keep all real locators on the controller."""
from copy import deepcopy
from functools import wraps
from secrets import token_hex
from threading import Lock
from weakref import WeakSet

from admission import admit, validate_current
from algorithms import call
from calibration import spec
from controller import Controller
from discovery import Discovery, _mapped, _resolved_originals
from forms import CRITERIA, SEMANTIC, Sources, clause_exclusion
from gold import _business
from wire import ROWS, Rejected, encode, fields, ident, integer, require, sha

_TASKS = {
    "admit": ("D", ("S",), {"source", "proof", "version"}),
    "discover": ("AB", ("A", "B"), {"source", "events"}),
    "align": ("Q", ("L",), {"source", "events"}),
    "resolve": ("C", ("C",), {"source", "events"}),
    "calibrate": ("Q", ("P",), {"source", "events"}),
    "marks": ("Q", ("tracks",), {"source", "marks"}),
    "answer": ("XY", ("timing_collected",), {"prompt"}),
    "blind": ("Q", ("answers",), {"paper"}),
    "inspect": ("V", ("F",), {"count", "version"}),
}
_HANDOFFS, _LOCK = WeakSet(), Lock()


class Session:
    """Shared authorization and single-use return address for stage-specific builders.

    The management domain binds the approved projection to the operator, purpose,
    object and connection. Its return path never accepts a client-selected role.
    """
    def __init__(self, controller, peer, permit, *, kind, target):
        require(type(controller) is Controller and kind in _TASKS)
        roles, kinds, columns = _TASKS[kind]
        require(permit.role in roles and permit.kind in kinds and columns <= permit.fields and
                permit.object_ref == ident(target) and permit.audience == permit.role, "DENIED")
        self._c, self._permit, self._peer = controller, permit, peer
        self._kind = kind
        self._key = self._digest = None
        self._spent = False
        self._check(peer)
        with _LOCK:
            require(peer not in _HANDOFFS, "CONFLICT")
            _HANDOFFS.add(peer)

    def _check(self, peer):
        require(peer is self._peer, "DENIED")
        self._c.active()
        self._c.authority.reauthorize(peer, self._permit)
        self._c._records.check_next(self._permit.kind)

    def _approved(self):
        p = self._permit
        cut = dict(scope=p.scope, connection=p.connection, object_ref=p.object_ref,
                   kind=self._kind, digest=self._digest)
        live = self._c.w.call("current", purpose="desk", **cut)
        require(fields(live, cut.keys()) == cut, "DENIED")
        self._check(self._peer)

    def _seal(self, items):
        self._check(self._peer)
        data = dict(kind=self._kind, view=token_hex(16), items=deepcopy(items))
        digest = sha(encode(data))
        with _LOCK:
            require(not self._spent and self._key is None)
            self._key, self._digest = data["view"], digest
        self._approved()
        return data

    def open(self, items):
        """Only private processors may supply these already minimized items."""
        if self._kind in ("align", "resolve", "calibrate"):
            _anonymous(self._kind, items)
        elif self._kind == "answer":
            fields(items, "prompt field_spec")
            require(type(items["prompt"]) is str and items["prompt"].strip())
            require(items["field_spec"] == spec(items["field_spec"]["kind"]))
        elif self._kind == "inspect":
            require(type(items) is list and 0 < len(items) <= ROWS)
            for row in items:
                fields(row, "count version")
                integer(row["count"], 1)
                ident(row["version"])
            items = [dict(row, key=token_hex(16)) for row in items]
        else:
            raise Rejected("DENIED")
        return self._seal(items)

    def consume(self, peer, message):
        """The stage processor still validates and decodes the typed answer."""
        require(self._kind not in ("admit", "discover"), "DENIED")
        try:
            return self._take(peer, message)
        finally:
            self.close()

    def _take(self, peer, message):
        self._check(peer)
        with _LOCK:
            require(not self._spent and self._key is not None, "DENIED")
            self._spent = True
        answer = fields(deepcopy(message), "view answer")
        require(ident(answer["view"]) == self._key, "DENIED")
        encode(answer)
        self._approved()
        return answer["answer"]

    def close(self):
        self._spent = True
        self._key = self._digest = self._peer = None


class Intake(Session):
    def __init__(self, controller, peer, permit, rows, *, links=()):
        super().__init__(controller, peer, permit, kind="admit", target=permit.object_ref)
        self._s = admit(controller, peer, permit, rows, links=links)
        self._keys = []

    def open(self):
        require(not self._spent and self._key is None)
        self._c._records.check_next("S")
        validate_current(self._c, self._peer, self._permit, self._s)
        items = []
        for row in self._s["selections"]:
            transfer = self._s["proof"]["sources"][row["snapshot_ref"]]
            key = token_hex(16)
            items.append(dict(key=key, topic=row["input"]["topic"],
                              timepoint=row["input"]["timepoint"], version=transfer["copy_version"],
                              reserve=row["partition"] == "reserve", sources=Sources(row).items))
            self._keys.append(key)
        return self._seal(items)

    def submit(self, peer, message):
        try:
            answers = self._take(peer, message)
            require(type(answers) is list and len(answers) == len(self._keys))
            for answer, key in zip(answers, self._keys):
                fields(answer, "key decision")
                require(answer["key"] == key and answer["decision"] == "verified")
            self._c._records.check_next("S")
            validate_current(self._c, peer, self._permit, self._s)
            return deepcopy(self._s)
        except Exception:
            self._c.close("intake")
            raise Rejected("DENIED") from None
        finally:
            self.close()

    def close(self):
        self._keys.clear()
        self._s = None
        super().close()


class Ballot(Session):
    """One full primary ballot. Durable lock is the subsequent S-parented recognition."""
    def __init__(self, controller, peer, permit):
        super().__init__(controller, peer, permit, kind="discover", target=permit.object_ref)
        controller._records.check_next(permit.kind)
        self._s = controller.original(peer, permit, "S")
        validate_current(controller, peer, permit, self._s)
        self._maps = []
        self.history_refs = []

    def open(self):
        require(not self._spent and self._key is None)
        validate_current(self._c, self._peer, self._permit, self._s)
        self._c._records.check_next(self._permit.kind)
        items = []
        for row in call("primary", self._s):
            key, locations = token_hex(16), Sources(row)
            self._maps.append((key, row["snapshot_ref"], locations))
            items.append(dict(key=key, topic=row["input"]["topic"],
                              timepoint=row["input"]["timepoint"], sources=locations.items))
        return self._seal(items)

    def _actor(self, role):
        require(role == self._permit.role == self._permit.kind)
        self._check(self._peer)
        return self._permit.subject_ref

    def submit(self, peer, message):
        try:
            answers = self._take(peer, message)
            require(type(answers) is list and len(answers) == len(self._maps), "INCOMPLETE")
            rows = []
            for answer, (key, ref, mapping), source in zip(
                    answers, self._maps, call("primary", self._s), strict=True):
                require(source["snapshot_ref"] == ref)
                row, audit = _decode(self._s, source, mapping, key, answer, self._permit)
                rows.append(row)
                self.history_refs.append(self._c._records.journal.stage(
                    audit, kind=self._permit.role, category="draft"))
            self._c._records.check_next(self._permit.kind)
            validate_current(self._c, peer, self._permit, self._s)
            sealed = Discovery(self._s, self._actor).lock(self._permit.role, rows)
            _bind_history(self._c, self._permit.role, sealed, self.history_refs)
            self._check(peer)
            return sealed
        except Exception:
            raise Rejected("DENIED") from None
        finally:
            self.close()

    def close(self):
        self._maps.clear()
        self._s = None
        super().close()


def approved_ranges(s, g, labels):
    """Recover the first approved owner's spans, never a same-ID or same-text guess.

    G retains only private semantic codes. Replay its original adjudication order
    and business grouping against the sealed parent locks, including split rulings.
    """
    fields(labels, "A B L C")
    require(g["s_ref"] == call("digest", s) and
            g["label_refs"] == {k: call("digest", labels[k]) for k in "ABLC"}, "CONFLICT")
    sources = {r["snapshot_ref"]: r for r in call("primary", s)}
    events = {_business(e): e for e in g["events"]}
    require(len(events) == len(g["events"]), "CONFLICT")
    readers, approved = {}, {}
    for ref, raw in _resolved_originals(labels):
        require(ref in sources, "CONFLICT")
        if ref not in readers:
            readers[ref] = call("Locator", sources[ref]["input"])
        mapped = _mapped(s, sources[ref], raw, readers[ref])
        event = events.get(_business(mapped))
        require(event is not None, "CONFLICT")
        target = event["target"]
        if target in approved:
            continue  # Later aliases never replace the owner's fields.
        require(g["owners"][target] == ref and mapped["status"] == event["status"] and
                all(mapped[k] == event[k] for k in SEMANTIC) and
                mapped.get("expected") == event.get("expected"), "CONFLICT")
        approved[target] = dict(semantic=deepcopy(raw["semantic"]),
                                expected=deepcopy(raw.get("criteria", {}).get("expected", [])))
    require(len(approved) == len(events), "INCOMPLETE")
    return approved


def _anonymous(kind, item):
    """Allow only reversible opaque spans, never signer or scoring metadata."""
    if kind == "calibrate":
        fields(item, "sources form positions semantic status exclusion accepted distractors criteria")
        require(item["form"] == spec(item["form"]["kind"]))
    else:
        fields(item, "sources proposals differences")
        require(type(item["proposals"]) is list and len(item["proposals"]) == 2)
        require(type(item["differences"]) is list)
        known = set(SEMANTIC) | set(("single ambiguous challenged segments kind status evidence "
                                     "explicit reply_evidence accepted distractors exclusion "
                                     "chain related criteria expected").split())
        require(all(ident(v) in known for v in item["differences"]))
    require(type(item["sources"]) is list and 0 < len(item["sources"]) <= ROWS)
    keys = {}
    for part in item["sources"]:
        fields(part, "key label text document")
        require(ident(part["key"]) not in keys and type(part["label"]) is str and
                type(part["text"]) is str and type(part["document"]) is bool)
        keys[part["key"]] = part["text"].encode("utf-16-le")

    def ranges(values):
        require(type(values) is list and len(values) <= ROWS)
        for p in values:
            fields(p, "key start end")
            require(ident(p["key"]) in keys)
            text = keys[p["key"]]
            require(integer(p["start"]) < integer(p["end"]) <= len(text)//2)
            try:
                require(text[2*p["start"]:2*p["end"]].decode("utf-16-le").strip())
            except UnicodeError:
                raise Rejected() from None

    def clauses(value):
        require(type(value["accepted"]) is list and len(value["accepted"]) <= ROWS)
        for group in value["accepted"]:
            ranges(group)
        ranges(value["distractors"])
        clause_exclusion(value["status"], value["exclusion"])

    def semantics(value):
        for name, positions in fields(value, SEMANTIC).items():
            ranges(positions)
            require(positions or name in ("condition", "unit", "version"))

    def criteria(value):
        for positions in fields(value, CRITERIA).values():
            ranges(positions)

    if kind == "calibrate":
        require(item["status"] in item["form"]["statuses"])
        ranges(item["positions"])
        semantics(item["semantic"])
        if item["form"]["kind"] == "clause":
            clauses(item)
        else:
            require(item["exclusion"] is None and item["accepted"] == item["distractors"] == [])
        require(type(item["criteria"]) is list)
        for row in item["criteria"]:
            criteria(row)
        return
    extra = {"question":"explicit reply_evidence", "clause":"accepted distractors exclusion",
             "decision":"related", "case":"criteria"}
    for side in item["proposals"]:
        require(type(side) is list and len(side) <= ROWS)
        for event in side:
            require(type(event) is dict and event.get("kind") in extra)
            category = event["kind"]
            fields(event, "kind status semantic evidence " + extra[category])
            require(event["status"] in spec(category)["statuses"])
            ranges(event["evidence"])
            semantics(event["semantic"])
            if category == "question":
                require(type(event["explicit"]) is bool)
                ranges(event["reply_evidence"])
            elif category == "clause":
                clauses(event)
            elif category == "case":
                criteria(event["criteria"])
            else:
                ranges(event["related"])


def _history(controller, role, ballot, refs):
    from wire import decode
    require(role in ("A","B") and type(refs) in (list,tuple) and 0 < len(refs) <= ROWS)
    require(len(set(refs)) == len(refs) == len(ballot["rows"]))
    parts, seen = [], set()
    for ref, expected in zip(refs, ballot["rows"], strict=True):
        raw = controller._records.journal.audit(ident(ref))
        item = fields(decode(raw), "actor signer snapshot_ref empty changes")
        require(item["actor"] == role and item["signer"] == ballot["signer"])
        require(item["snapshot_ref"] == expected["snapshot_ref"])
        require(type(item["changes"]) is list and len(item["changes"]) <= ROWS)
        active, versions = {}, {}
        for change in item["changes"]:
            fields(change, "draft_ref revision parent event")
            key = ident(change["draft_ref"])
            prev = versions.get(key, 0)
            require(integer(change["parent"]) == prev and integer(change["revision"]) == prev+1)
            if prev == 0:
                require(key not in seen)
                seen.add(key)
            else:
                require(key in active)
            if change["event"] is None:
                require(key in active)
                del active[key]
            else:
                require(change["event"]["id"] == key)
                active[key] = change["event"]
            versions[key] = prev+1
        require(item["empty"] is (not active))
        require(encode(dict(events=list(active.values()))) == encode(dict(events=expected["events"])))
        parts.append(dict(ref=ref, sha256=sha(raw)))
    return dict(actor=role, signer=ident(ballot["signer"]), ballot=sha(encode(ballot)), parts=parts)


def verify_history(controller, role, ballot, refs):
    """Reopen every pending side object before F and compare with the signed ballot."""
    controller.active()
    summary = _history(controller, role, ballot, refs)
    controller.active()
    return dict(id="history_"+role, sha256=sha(encode(summary)), signer=summary["signer"])


def _bind_history(controller, role, ballot, refs):
    verify_history(controller, role, ballot, refs)
    controller.w.call("reserve", purpose="ballot_history", actor=role,
                      refs=list(refs), ballot=sha(encode(ballot)))
    controller.active()


def _decode(s, source, mapping, key, answer, permit):
    fields(answer, "key events empty history")
    events, history = answer["events"], answer["history"]
    require(answer["key"] == key and type(events) is list and len(events) <= ROWS)
    require(answer["empty"] is (not events) and type(history) is list and len(history) <= ROWS)
    current, versions, identities, changes = {}, {}, {}, []
    locator = call("Locator", source["input"])
    for part in history:
        fields(part, "draft revision parent event")
        draft = ident(part["draft"])
        old = versions.get(draft, 0)
        require(integer(part["parent"]) == old and integer(part["revision"]) == old+1)
        require(not old or draft in current, "CONFLICT")
        if not old:
            identities[draft] = token_hex(16)
        ref = identities[draft]
        if part["event"] is None:
            require(draft in current)
            del current[draft]
            event = None
        else:
            event = mapping.decode(part["event"], ref)
            _mapped(s, source, event, locator, local=True)
            current[draft] = event
        versions[draft] = old+1
        changes.append(dict(draft_ref=ref, revision=old+1, parent=old, event=event))
    require(len(events) == len(current), "INCOMPLETE")
    for raw, expected in zip(events, current.values(), strict=True):
        require(encode(mapping.decode(raw, expected["id"])) == encode(expected), "CONFLICT")
    row = dict(snapshot_ref=source["snapshot_ref"], events=list(current.values()))
    audit = encode(dict(actor=permit.role, signer=permit.subject_ref,
                        snapshot_ref=row["snapshot_ref"], empty=not current, changes=changes))
    return row, audit


def _single_page(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        require(self._serial.acquire(blocking=False), "CONFLICT")
        try:
            return method(self, *args, **kwargs)
        finally:
            self._serial.release()
    return guarded


class _Batch:
    """Controller-local staging for a multi-page S, A or B.

    No cross-page handles cross the desktop boundary. Full-coverage checks
    happen at initialization and lock, with page-specific cuts in between.
    """
    def _initialize(self, c, permit, s):
        self._serial = Lock()
        self._c, self._s, self._role = c, s, permit.role
        self._actor, self._kind = permit.subject_ref, permit.kind
        self._task = "admit" if self._kind == "S" else "discover"
        self._pages = s["selections"] if self._kind == "S" else call("primary", s)
        self._next, self._pending, self._closed = 0, None, False
        self._rows, self.history_refs = [], []

    @property
    def count(self):
        return len(self._pages)

    def group(self, index):
        require(integer(index) < self.count)
        return self._pages[index]["group"]

    def _check(self, peer, permit, page=None):
        require(not self._closed and permit.role == self._role and permit.kind == self._kind and
                permit.subject_ref == self._actor and permit.fields >= _TASKS[self._task][2])
        self._c._records.check_next(self._kind)
        validate_current(self._c, peer, permit, self._s, page=page)

    @_single_page
    def open(self, peer, permit):
        require(self._pending is None and self._next < self.count)
        page = self._pages[self._next]
        self._check(peer, permit, page)
        session = Session(self._c, peer, permit, kind=self._task, target=permit.object_ref)
        key, mapping = token_hex(16), Sources(page)
        item = dict(key=key, topic=page["input"]["topic"],
                    timepoint=page["input"]["timepoint"], sources=mapping.items)
        if self._kind == "S":
            transfer = self._s["proof"]["sources"][page["snapshot_ref"]]
            item.update(reserve=page["partition"] == "reserve", version=transfer["copy_version"])
        card = session._seal([item])
        self._pending = session, permit, mapping, key
        return card

    @_single_page
    def submit(self, peer, message):
        require(self._pending is not None, "DENIED")
        session, permit, mapping, key = self._pending
        page = self._pages[self._next]
        try:
            self._check(peer, permit, page)
            answer = session._take(peer, message)
            require(type(answer) is list and len(answer) == 1)
            if self._kind == "S":
                fields(answer[0], "key decision")
                require(answer[0]["key"] == key and answer[0]["decision"] == "verified")
            else:
                row, audit = _decode(self._s, page, mapping, key, answer[0], permit)
                self.history_refs.append(self._c._records.journal.stage(
                    audit, kind=self._role, category="draft"))
                self._rows.append(row)
            self._check(peer, permit, page)
            self._next += 1
        except Exception:
            self._closed = True
            self._c.close("draft")
            raise Rejected("DENIED") from None
        finally:
            self._pending = None
            session.close()

    @_single_page
    def lock(self, peer, permit):
        require(self._pending is None and self._next == self.count and not self._closed, "INCOMPLETE")
        try:
            self._check(peer, permit)
            if self._kind == "S":
                result = deepcopy(self._s)
            else:
                def actor(role):
                    require(role == self._role)
                    self._c.authority.reauthorize(peer, permit)
                    return self._actor
                result = Discovery(self._s, actor).lock(self._role, self._rows)
                _bind_history(self._c, self._role, result, self.history_refs)
            self._check(peer, permit)
            return result
        except Exception:
            self._c.close("draft")
            raise Rejected("DENIED") from None
        finally:
            self._closed = True
            self._s, self._rows, self._pages = None, [], []


class IntakeBatch(_Batch):
    def __init__(self, controller, peer, permit, rows, *, links=()):
        require(type(controller) is Controller and permit.fields >= _TASKS["admit"][2])
        self._initialize(controller, permit, admit(controller, peer, permit, rows, links=links))


class BallotBatch(_Batch):
    def __init__(self, controller, peer, permit):
        require(type(controller) is Controller and permit.kind in ("A","B")
                and permit.role == permit.kind and permit.fields >= _TASKS["discover"][2])
        controller._records.check_next(permit.kind)
        s = controller.original(peer, permit, "S")
        validate_current(controller, peer, permit, s)
        self._initialize(controller, permit, s)
