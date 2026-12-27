"""A19: lock the full calibration bytes, then derive one neutral task at a time."""
from calibration import validate_calibration, validate_response
from gold import verify
from roster import verify_plan
from wire import decode, encode, ident, integer, require, sha


class Book:
    """Controller-only copy of the adjudicated source and A16 rules.

    'frozen' and 'raw' are trusted reads of F and the isolated calibration
    attachment. Never accept them from a desk or answer request.
    """
    def __init__(self, s, g, m, p, labels, *, raw, frozen):
        require(sha(raw) == frozen["context_sha256"], "CONFLICT")
        ctx = decode(raw)
        require((ctx["batch"], ctx["run"]) == (s["batch"], s["run"]), "CONFLICT")
        self.context_sha256 = sha(raw)
        self.plan_sha256 = sha(encode(p))
        self.versions = ctx["versions"]
        versions = ctx["versions"]
        self.material = sha(encode({k: ctx[k] for k in ("items", "versions", "expectations")}))
        require(versions == frozen["versions"] and self.material == frozen["material_sha256"],
                "CONFLICT")
        items = ctx["items"]
        cal = validate_calibration(s, g, items, judge_ref=versions["evaluator"],
                                   case_criteria=verify(s, g, m, labels))
        self._slots = verify_plan(m, p, cal)
        self._snapshots = {r["snapshot_ref"]: encode(r["input"]) for r in s["selections"]
                           if r["partition"] == "holdout" and r["replay_of"] is None}
        self._targets = {t: (g["owners"][t], encode(item)) for t, item in items.items()}
        self._actors = {r: ident(ctx["roles"][r]) for r in "XYQV"}

    def actor(self, role):
        require(role in self._actors, "DENIED")
        return self._actors[role]

    def task(self, slot):
        require(integer(slot, 1) <= len(self._slots))
        entry = self._slots[slot - 1]
        ref, material = self._targets[entry["target"]]
        return decode(self._snapshots[ref]), decode(material)

    def blank(self, slot, reader):
        _, item = self.task(slot)
        require(self._slots[slot-1]["reader"] == reader, "DENIED")
        return dict(prompt=item["prompt"], field_spec=item["field_spec"])

    def check(self, slot, answer):
        """Whole-alternative match. No per-field success or hint is emitted."""
        snapshot, item = self.task(slot)
        validate_response(snapshot, item["field_spec"], answer)
        return any(answer == variant for variant in item["alternatives"])
