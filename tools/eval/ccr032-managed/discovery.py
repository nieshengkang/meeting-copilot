"""Two independent unseeded ballots. Project only *after* the second lock.

The authenticated controller supplies the guard and actor. Inputs are anonymous
spans in a complete S. Never compare local codes across ballots or bind an
event just because a labeler clicked four boxes.
"""
from copy import deepcopy
from threading import Lock

import admission
from algorithms import call
from wire import ROWS, Rejected, fields, ident, require

SEMANTIC = "object action scope condition unit version purpose lifecycle".split()
CRITERIA = "precondition operation expected evidence".split()
_EXTRA = {"question": "explicit reply_evidence", "clause": "accepted distractors exclusion",
          "case": "criteria", "decision": "related"}


def _parts(locator, positions, required=True):
    require(type(positions) is list and int(required) <= len(positions) <= ROWS)
    text, seen = [], set()
    for p in positions:
        try:
            value = locator.read(p)
            recovered = locator.from_dom(locator.dom_range(p))
        except (ValueError, IndexError, KeyError, TypeError, OverflowError):
            raise Rejected() from None
        key = (p["source"], p["start"], p["end"])
        require(key not in seen and value.strip())
        require(recovered == p, "CONFLICT")
        seen.add(key)
        text.append(value)
    return text


def _overlap(p, q):
    fields(q, "source version start end")
    require(type(q["start"]) is int and type(q["end"]) is int)
    return p["source"] == q["source"] and p["start"] < q["end"] and q["start"] < p["end"]


def _mapped(s, source, event, locator, *, local=False):
    kind = ident(event.get("kind") if type(event) is dict else None)
    require(kind in _EXTRA)
    fields(event, "id kind status evidence semantic " + _EXTRA[kind])
    sem = fields(event["semantic"], SEMANTIC)

    def code(name, text):
        # Semantic keys stay inside the scoring process. Preserve exact spelling,
        # order and segment boundaries, including distinct empty optional fields.
        if local:
            return ident(event["id"])  # form validation only; no inter-ballot key
        return call("digest", (s["batch"], s["run"], name, text))

    _parts(locator, event["evidence"])
    projected = {k: v for k, v in event.items() if k != "semantic"}
    for name, positions in sem.items():
        text = _parts(locator, positions, name not in ("condition", "unit", "version"))
        projected[name] = code(name, text)
    if kind == "decision":
        projected["chain"] = source["chain"]
    elif kind == "case":
        parts = fields(event["criteria"], CRITERIA)
        values = {k: _parts(locator, spans, False) for k, spans in parts.items()}
        projected["expected"] = code("expected", values["expected"])
        projected["criteria"] = {k: bool(value) for k, value in values.items()}
        if values["evidence"]:
            require(type(event["evidence"]) is list and
                    any(_overlap(p, q) for p in parts["evidence"] for q in event["evidence"]),
                    "CONFLICT")
    elif kind == "clause" and event["status"] == "negative":
        require(event["distractors"], "INCOMPLETE")
    call("validate_event", projected, locator, source["chain"])
    return projected


def _project(s, rows, *, local=False):
    main = call("primary", s)
    require(type(rows) is list and len(rows) == len(main), "INCOMPLETE")
    projected, originals = [], {}
    for source, row in zip(main, rows, strict=True):
        fields(row, "snapshot_ref events")
        ref = source["snapshot_ref"]
        require(row["snapshot_ref"] == ref and type(row["events"]) is list)
        require(len(row["events"]) + len(originals) <= ROWS)
        locator = call("Locator", source["input"])
        events = []
        for event in row["events"]:
            events.append(_mapped(s, source, event, locator, local=local))
            require(event["id"] not in originals)
            originals[event["id"]] = event
        projected.append(dict(snapshot_ref=ref, events=events))
    return call("ballot", s, projected), originals


def _pair(s, a, b):
    for ballot in (a, b):
        fields(ballot, "s_ref signer rows")
        require(ballot["s_ref"] == call("digest", s), "CONFLICT")
    require(ident(a["signer"]) != ident(b["signer"]), "DENIED")
    left, x = _project(s, a["rows"])
    right, y = _project(s, b["rows"])
    comparison = call("compare", s, left, right)
    for group in comparison["groups"]:
        if len(group["left"]) == len(group["right"]) == 1:
            one, two = x[group["left"][0]], y[group["right"][0]]
            # Identical words in distinct places are not proof of equivalence.
            if (one["semantic"] != two["semantic"] or one.get("criteria") != two.get("criteria")):
                if not any(k in group["reasons"] for k in (*SEMANTIC, "evidence", "ambiguous")):
                    comparison["common"] -= 1
                    comparison["agreement"] -= int("status" not in group["reasons"])
                group["reasons"].append("segments")
    comparison["denominator"] = comparison["common"] or None
    return left, right, comparison


def _align(s, a, b, confirmed):
    left, right, comparison = _pair(s, a, b)
    require(type(confirmed) is list)
    eligible = {g["id"] for g in comparison["groups"] if not g["reasons"]}
    require(all(ident(x) in eligible for x in confirmed), "CONFLICT")
    aligned = call("alignment", s, left, right, confirmed)
    # Keep the original positional difference even when the compatibility
    # projection can only express 'challenged'.
    for raw, group in zip(comparison["groups"], aligned["groups"], strict=True):
        if not raw["reasons"]:
            raw["reasons"] = group["reasons"]
    comparison.update(disputes=aligned["disputes"], confirmed=deepcopy(confirmed),
                      a_ref=call("digest", a), b_ref=call("digest", b))
    return comparison, left, right, aligned


def _semantics(ballot, projection, decisions):
    """Compact, reconstructible side index. Raw ranges stay in the signed locks."""
    fingerprint = call("digest", ballot)
    for row, mapped in zip(ballot["rows"], projection["rows"], strict=True):
        for raw, outcome in zip(row["events"], mapped["events"], strict=True):
            labels = dict(raw["semantic"])
            labels.update({"criteria_" + k: v for k, v in raw.get("criteria", {}).items()})
            for key, spans in labels.items():
                yield dict(ballot_ref=fingerprint, event_ref=raw["id"], field=key,
                           segments=spans, unit=outcome["unit"], scope=outcome["scope"],
                           relation=outcome[key] if key in outcome else call("digest", spans),
                           decision_ref=decisions[raw["id"]])


def _resolve(s, a, b, match, rulings):
    require(type(match) is dict and type(rulings) is list and len(rulings) <= ROWS)
    verified, left, right, projected = _align(s, a, b, match.get("confirmed"))
    require(call("digest", match) == call("digest", verified), "CONFLICT")
    sources = {r["snapshot_ref"]: r for r in call("primary", s)}
    groups = {r["id"]: r for r in match["groups"] if r["reasons"]}
    mapped = []
    for ruling in rulings:
        fields(ruling, "id reason disposition events positions")
        group = groups.get(ident(ruling["id"]))
        require(group and type(ruling["events"]) is list and len(ruling["events"]) <= ROWS)
        source = sources[group["snapshot_ref"]]
        locator = call("Locator", source["input"])
        _parts(locator, ruling["positions"])
        origins = [e for side, ballot in (("left", left), ("right", right))
                   for row in ballot["rows"] for e in row["events"] if e["id"] in group[side]]
        require(any(_overlap(p, q) for e in origins for p in e["evidence"]
                    for q in ruling["positions"]), "CONFLICT")
        out = [_mapped(s, source, e, locator) for e in ruling["events"]]
        mapped.append(dict(id=group["id"], reason=ruling["reason"],
                           disposition=ruling["disposition"], events=out))
    decisions, approved = call("adjudicate", s, left, right, projected, mapped)
    ruling_refs = {row["id"]: call("digest", row) for row in rulings}
    indexes = []
    for side, ballot, projection in (("left", a, left), ("right", b, right)):
        decided = {event: ruling_refs.get(g["id"], call("digest", g))
                   for g in match["groups"] for event in g[side]}
        indexes.append(call("digest", list(_semantics(ballot, projection, decided))))
    return dict(l_ref=call("digest", match), rulings=deepcopy(rulings),
                semantic_ref=call("digest", indexes), unresolved=decisions["unresolved"]), approved


def _resolved_originals(labels):
    """Replay adjudication order, keeping the actual ranges behind each projection.

    A resolved dispute may split one event or reuse an ID local to another
    ruling. Do not join by ID alone. Clean pairs already agree on every range.
    """
    originals = {event["id"]: event for row in labels["A"]["rows"] for event in row["events"]}
    rulings = {r["id"]: r["events"] for r in labels["C"]["rulings"]}
    for group in labels["L"]["groups"]:
        selected = (rulings[group["id"]] if group["reasons"] else
                    [originals[group["left"][0]]])
        for event in selected:
            yield group["snapshot_ref"], event


def reconstruct(s, labels):
    fields(labels, "A B L C")
    decision = fields(labels["C"], "l_ref rulings semantic_ref unresolved")
    actual, events = _resolve(s, labels["A"], labels["B"], labels["L"], decision["rulings"])
    require(call("digest", decision) == call("digest", actual), "CONFLICT")
    require(not actual["unresolved"], "INCOMPLETE")
    require(len(events) <= ROWS)
    for (ref, projected), (source, raw) in zip(events, _resolved_originals(labels), strict=True):
        require(ref == source and all(projected[k] == raw[k]
                                     for k in ("id", "kind", "status", "evidence")), "CONFLICT")
        if raw["kind"] == "case":
            # Private intermediate only. G retains CCR-031's four booleans.
            projected["criteria_ranges"] = deepcopy(raw["criteria"])
    return events


class Discovery:
    """Internal workbench. guard(role) revalidates and returns the opaque actor."""
    def __init__(self, s, guard):
        admission.verify(s)
        self._s, self._guard = deepcopy(s), guard
        self._sealed, self._actors, self._mutex = {}, {}, Lock()

    def _actor(self, role):
        try:
            who = ident(self._guard(role))
        except Exception:
            raise Rejected("DENIED") from None
        require(self._actors.get(role, who) == who and
                all(who != value or role == other for other, value in self._actors.items()),
                "DENIED")
        return who

    def _submit(self, role, key, build):
        with self._mutex:
            actor = self._actor(role)
            require(key not in self._sealed, "CONFLICT")
            draft = build(actor)
            require(actor == self._actor(role), "DENIED")
            self._actors[role], self._sealed[key] = actor, draft
            return deepcopy(draft)

    def lock(self, role, rows):
        require(role in ("A", "B"), "DENIED")

        def ballot(actor):
            draft = deepcopy(rows)
            _project(self._s, draft, local=True)  # local validation; no peer ballot is available here
            return dict(s_ref=call("digest", self._s), signer=actor, rows=draft)
        return self._submit(role, role, ballot)

    def _both(self):
        require(self._sealed.keys() >= {"A", "B"}, "INCOMPLETE")
        return self._s, self._sealed["A"], self._sealed["B"]

    def compare(self):
        with self._mutex:
            actor = self._actor("Q")
            require("L" not in self._sealed, "CONFLICT")
            result = _pair(*self._both())[2]
            require(actor == self._actor("Q"), "DENIED")
            self._actors["Q"] = actor
            return result

    def align(self, confirmed):
        return self._submit("Q", "L", lambda _: _align(*self._both(), confirmed)[0])

    def resolve(self, rulings):
        def build(_):
            require("L" in self._sealed, "INCOMPLETE")
            return _resolve(*self._both(), self._sealed["L"], rulings)[0]
        return self._submit("C", "C", build)

    def labels(self):
        with self._mutex:
            actor = self._actor("V")
            require("C" in self._sealed, "INCOMPLETE")
            result = deepcopy(self._sealed)
            require(actor == self._actor("V"), "DENIED")
            self._actors["V"] = actor
            return result
