"""A20. Only present() crosses into Q's desk. Ledger and mapping stay private."""
from secrets import SystemRandom, token_hex
from threading import Lock

from algorithms import call
from rubrics import Book
from wire import decode, encode, fields, ident, integer, require, sha


def _alias():
    return token_hex(16)


def _project(book, slot, answer):
    snapshot, item = book.task(slot)
    locator = call("Locator", snapshot)
    sources, points, context = {}, {}, {}

    def position(span):
        loc = tuple(span[k] for k in ("source", "version", "start", "end"))
        if loc not in points:
            key = points[loc] = _alias()
            source = sources.setdefault(loc[:2], _alias())
            context[key] = dict(source=source, text=locator.read(span),
                                start=loc[2], end=loc[3])
        return points[loc]

    def redact(response):
        return dict(status=response["status"], reason=response["reason"],
                    values={key: [position(s) for s in response[key]]
                            for key in item["field_spec"]["fields"]})

    # Q needs the adjudicated alternatives as well as the submitted positions,
    # but no stable source/version, ballot IDs, UI evidence or attempt index.
    return dict(paper_ref=_alias(), rubric_alias=_alias(), prompt=item["prompt"],
                kind=item["field_spec"]["kind"], response=redact(answer),
                criteria=[redact(a) for a in item["alternatives"]], evidence=context)


def _times(states):
    last_tick, last_seq, hz = 0, 0, None
    for state in states:
        rate = integer(state["frequency"], 1)
        start, end = integer(state["start_tick"]), integer(state["end_tick"])
        order = integer(state["consume_seq"], 1)
        require(last_seq < order and hz in (None, rate) and last_tick <= start <= end,
                "CONFLICT")
        limit, prev = integer(state["cap_ms"], 1) * rate, start
        for event in state["attempts"]:
            tick = integer(event["received_tick"])
            require(prev <= tick <= end and (tick-start)*1000 <= limit, "CONFLICT")
            prev = tick
        terminal = state["end_state"]
        delta = (end-start)*1000
        count = len(state["attempts"])
        if terminal == "correct":
            require(count and end == prev)
        elif terminal in ("incorrect", "omitted"):
            require((terminal == "incorrect") == bool(count))
        if terminal != "interrupted":
            require((terminal == "timeout") == (delta > limit))
        if terminal in ("omitted", "interrupted"):
            require(state["elapsed_ms"] is None)
        else:
            value = state["cap_ms"] if terminal == "timeout" else (delta+rate-1)//rate
            require(integer(state["elapsed_ms"]) == value, "CONFLICT")
        last_tick, last_seq, hz = end, order, rate


class Blind:
    def __init__(self, book, exposures, notes, authorize, *, read_lock):
        require(type(book) is Book and callable(authorize))
        self._read = read_lock
        self._collected = sha(encode(dict(exposures=exposures, notes=notes)))
        require(sha(encode(self._read("timing_collected"))) == self._collected, "CONFLICT")
        self._book, self._authorize = book, authorize
        self._mutex, self._locked, self._unsealed = Lock(), False, False
        self._states = decode(encode(dict(rows=exposures)))["rows"]
        self._papers, self._marks, self._keys = [], [], {}
        sessions, matched = set(), []
        require(type(self._states) is list and len(self._states) == 80, "INCOMPLETE")
        _times(self._states)
        for plan, state in zip(book._slots, self._states, strict=True):
            slot, session = plan["slot"], ident(state["session"])
            require(session not in sessions and state["actor_ref"] == book.actor(plan["reader"]))
            sessions.add(session)
            require(encode(plan) == encode({k: state[k] for k in plan}), "CONFLICT")
            ok, wrong = False, 0
            for seq, entry in enumerate(state["attempts"], 1):
                require(not ok and integer(entry["seq"], 1) == seq)
                answer = entry["answer"]
                ok = book.check(slot, answer)
                require(ok is entry["correct"], "CONFLICT")
                wrong += not ok
                matched.append(dict(slot=slot, session=session, seq=seq, answer=answer, correct=ok))
                paper = _project(book, slot, answer)
                ref = paper["paper_ref"]
                require(ref not in self._keys)
                self._keys[ref] = dict(slot=slot, seq=seq, session=session, correct=ok)
                self._papers.append(encode(paper))
            require(wrong == integer(state["wrong_attempts"]) and
                    state["end_state"] in ("correct", "incorrect", "omitted", "timeout", "interrupted")
                    and (state["end_state"] == "correct") == ok, "CONFLICT")
        require(encode(dict(notes=matched)) == encode(dict(notes=notes)), "CONFLICT")
        SystemRandom().shuffle(self._papers)
        self._conflicts = set()

    def _allowed(self, role):
        require(self._authorize(role) == self._book.actor(role), "DENIED")

    def _next(self):
        require(not self._locked and len(self._marks) < len(self._papers), "DENIED")
        return decode(self._papers[len(self._marks)])

    def present(self):
        with self._mutex:
            self._allowed("Q")
            return self._next()

    def desk(self):
        """Give the static desk a single blinded set of proof selections."""
        paper = self.present()
        labels = {key: f"选段 {i}" for i, key in enumerate(paper["evidence"], 1)}
        sources = [dict(source=k, version=None, label=labels[k], text=span["text"])
                   for k, span in paper["evidence"].items()]

        def describe(answer):
            return " · ".join([answer["status"], answer["reason"],
                              *(f'{field} ' + "、".join(labels[k] for k in refs)
                                for field, refs in answer["values"].items())])

        detail = "\n".join([paper["prompt"], "答卷 " + describe(paper["response"]),
                            *("判据 " + describe(rule) for rule in paper["criteria"])])
        return dict(mode="blind", notes=[], sources=sources, snapshot_ref=None,
                    items=[dict(id=paper["paper_ref"], label="独立复核", detail=detail)])

    def review(self, submission):
        paper = self.present()
        rows = fields(submission, "reviewed")["reviewed"]
        require(type(rows) is list and len(rows) == 1)
        row = fields(rows[0], "id decision reason positions")
        require(type(row["positions"]) is list)
        proof = []
        for span in row["positions"]:
            fields(span, "source version start end")
            source = ident(span["source"])
            require(span["version"] is None and source in paper["evidence"] and
                    integer(span["start"]) < integer(span["end"]) <= len(paper["evidence"][source]["text"]))
            proof.append(source)
        self.mark(row["id"], row["decision"], row["reason"], proof)

    def mark(self, paper_ref, judgment, reason, proof_refs):
        with self._mutex:
            self._allowed("Q")
            paper = self._next()
            require(paper_ref == paper["paper_ref"] and
                    judgment in ("correct", "incorrect", "conflict"), "CONFLICT")
            require(type(proof_refs) is list and proof_refs and
                    all(ident(x) in paper["evidence"] for x in proof_refs)
                    and len(set(proof_refs)) == len(proof_refs))
            mark = dict(paper_ref=paper_ref, rubric_alias=paper["rubric_alias"],
                        judgment=judgment, reason=ident(reason), proof_refs=list(proof_refs))
            mark["q_receipt"] = sha(encode(dict(actor=self._book.actor("Q"), paper=paper, mark=mark)))
            self._marks.append(mark)

    def lock(self):
        """Seal in the protected store. No individual result is returned to Q."""
        with self._mutex:
            self._allowed("Q")
            require(not self._locked and len(self._marks) == len(self._papers), "INCOMPLETE")
            self._locked = True
            rows = []
            for raw, mark in zip(self._papers, self._marks, strict=True):
                key = self._keys[mark["paper_ref"]]
                if mark["judgment"] != ("correct" if key["correct"] else "incorrect"):
                    self._conflicts.add(key["slot"])
                rows.append(dict(key=key, paper=decode(raw), mark=mark))
            missing = [s["slot"] for s in self._states if not s["attempts"]]
            data = encode(dict(rows=rows, missing=missing, conflicts=sorted(self._conflicts)))
            self._answers = sha(data)
            return decode(data)

    def unblind(self):
        with self._mutex:
            require(self._locked and not self._unsealed, "DENIED")
            self._allowed("V")
            require(sha(encode(self._read("timing_collected"))) == self._collected and
                    sha(encode(self._read("answers"))) == self._answers, "CONFLICT")
            self._allowed("V")
            self._unsealed = True
            return [dict(plan, status=row["end_state"], elapsed_ms=row["elapsed_ms"],
                         wrong_attempts=row["wrong_attempts"], blind_ok=plan["slot"] not in self._conflicts)
                    for plan, row in zip(self._book._slots, self._states, strict=True)]
