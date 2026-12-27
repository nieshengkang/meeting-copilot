"""Independent 05.3 exercise. No call to the full-batch scorer or stage writer."""
from secrets import SystemRandom, token_hex
from threading import Lock

from controller import Controller
from wire import decode, encode, fields, ident, integer, require, sha


def _validate(samples):
    fields(samples, "quality controls")
    records = samples["controls"]
    require(type(records) is list and type(samples["quality"]) is list and samples["quality"])
    for item in samples["quality"]:
        fields(item, "section content")
        require(all(type(v) is str and v.strip() for v in item.values()))
    kinds = {"baseline": set(), "candidate": set()}
    seen = set()
    for row in records:
        fields(row, "ref arm control detail text")
        require(ident(row["ref"]) not in seen and row["arm"] in kinds)
        seen.add(row["ref"])
        kinds[row["arm"]].add(ident(row["control"]))
        require(all(type(val) is str and val.strip() for val in (row["detail"], row["text"])))
    require(all(k == {"positive", "neutral", "repeat"} for k in kinds.values()))
    for arm in kinds:
        content = [(r["detail"], r["text"]) for r in records
                   if r["arm"] == arm and r["control"] == "repeat"]
        require(len(set(content)) < len(content), "INCOMPLETE")


def _rounds(records):
    first = list(records)
    SystemRandom().shuffle(first)
    second = list(first)
    SystemRandom().shuffle(second)
    if first == second:
        second.reverse()
    return first + second


def _evaluate(entries):
    by_item, missed, detected = {}, set(), set()
    for item, response in entries:
        fields(response, "guess basis")
        guess = response["guess"]
        require(guess in ("baseline", "candidate", "unknown"))
        require(type(response["basis"]) is str and response["basis"].strip())
        correct = guess == item["arm"]
        key = item["ref"]
        by_item.setdefault(key, []).append(correct)
        if item["control"] == "positive" and not correct:
            missed.add(key)
        if item["control"] != "positive" and by_item[key] == [True, True]:
            detected.add(key)
    require(by_item and all(len(history) == 2 for history in by_item.values()), "INCOMPLETE")
    return dict(missed=sorted(missed), reproduced=sorted(detected),
                blocked=bool(missed or detected))


class Qualification:
    """Private V controls with a fresh Q connection and externally proved clearance per sheet."""
    def __init__(self, controller, peer, permit, truth):
        require(type(controller) is Controller and not hasattr(controller, "_qualification"))
        self._lock = Lock()
        self._c = controller
        controller._qualification = self
        self._connections, self._proofs = set(), set()
        self._truth = sha(encode(truth))
        material = decode(encode(truth))
        _validate(material)
        self._warmup = material["quality"]
        self._order = _rounds(material["controls"])
        self._entries = []
        self._pending = None
        self._done = False
        self._log = sha(encode(controller.w.domain))
        self._groups = permit.groups
        self._check(peer, permit, "qualify_truth", fresh=True)
        self._evidence(peer, permit, "register", self._truth)

    def _check(self, peer, p, kind, *, fresh=False):
        c = self._c
        c.active()
        plan = c.authority._registration()[0]["plan"]
        require(not c.sequence and c.w.seq == 0 and plan["scope"] == "05.3"
                and plan["profile"] == "qualification" and not plan["prefix"], "DENIED")
        c.authority.reauthorize(peer, p)
        field = {"qualify_quality": "marks", "qualify_blind": "paper", "qualify_truth": "truth"}[kind]
        require(p.kind == kind and p.role == p.audience and p.groups == self._groups and
                ident(p.object_ref) and {"proof", field} <= p.fields, "DENIED")
        if fresh:
            require(p.connection not in self._connections, "CONFLICT")
            self._connections.add(p.connection)

    def _evidence(self, peer, p, stage, digest):
        # Truth, basis and the two orderings never go to the proof provider.
        binding = dict(domain=self._c.w.domain, stage=stage, scope=p.scope, subject=p.subject_ref,
                       connection=p.connection, truth=self._truth, previous=self._log, digest=digest)
        proof = self._c.w.call("current", purpose="qualification", binding=binding)
        fields(proof, "binding isolation_ref clearance_ref receipt expires")
        require(encode(proof["binding"]) == encode(binding), "DENIED")
        for key in ("isolation_ref", "clearance_ref", "receipt"):
            require(ident(proof[key]) not in self._proofs, "DENIED")
            self._proofs.add(proof[key])
        self._c.w.now().check(0, integer(proof["expires"]))
        self._check(peer, p, p.kind)
        self._log = sha(encode(proof))

    def open(self, peer, permit):
        with self._lock:
            require(not self._done and self._pending is None, "DENIED")
            self._done = True
            if self._warmup:
                self._check(peer, permit, "qualify_quality", fresh=True)
                data = dict(mode="practice", rows=self._warmup)
            else:
                self._check(peer, permit, "qualify_blind", fresh=True)
                require(len(self._entries) < len(self._order), "DENIED")
                item = self._order[len(self._entries)]
                data = dict(mode="qualification", id=token_hex(16), source=token_hex(16),
                            detail=item["detail"], text=item["text"])
            view = dict(kind="blind", items=data, view=token_hex(16))
            self._evidence(peer, permit, "project", sha(encode(view)))
            self._pending = peer, permit, view["view"], data.get("id"), data.get("source")
            self._done = False
            return decode(encode(view))

    def submit(self, peer, message):
        with self._lock:
            require(not self._done and self._pending, "DENIED")
            self._done = True
            owner, p, view, paper, source = self._pending
            self._pending = None
            require(owner is peer and fields(message, "view answer")["view"] == view)
            self._check(peer, p, p.kind)
            answer = decode(encode(message["answer"]))
            if self._warmup:
                require(fields(answer, "reviewed")["reviewed"] is True)
                self._warmup = None
            else:
                fields(answer, "id source guess basis")
                require(answer["id"] == paper and answer["source"] == source and
                        answer["guess"] in ("baseline", "candidate", "unknown") and
                        type(answer["basis"]) is str and answer["basis"].strip(), "INCOMPLETE")
                self._entries.append((self._order[len(self._entries)],
                                      dict(guess=answer["guess"], basis=answer["basis"])))
            self._evidence(peer, p, "response", sha(encode(message)))
            self._done = False
            return True

    def conclude(self, peer, permit):
        """V-only findings for separate review, never a qualification receipt or a freeze."""
        with self._lock:
            require(not self._done and not self._pending and not self._warmup and
                    len(self._entries) == len(self._order), "INCOMPLETE")
            self._done = True
            self._check(peer, permit, "qualify_truth", fresh=True)
            findings = _evaluate(self._entries)
            findings["evidence"] = [dict(ref=item["ref"], **answer) for item, answer in self._entries]
            self._evidence(peer, permit, "review", sha(encode(findings)))
            return findings
