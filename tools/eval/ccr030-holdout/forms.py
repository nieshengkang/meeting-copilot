"""Synthetic controller-side forms. Only view(), save(), lock(), align() and
resolve() are role actions. The controller supplies both authority and storage.
"""
from copy import deepcopy
from threading import RLock

from alignment import adjudicate, alignment, compare
from ballots import ballot
from contracts import check, code, digest, fields
from partition import primary, verify_snapshot


class Forms:
    def __init__(self, s, authorize, publish):
        self._s = deepcopy(verify_snapshot(s))
        self._groups = frozenset(row["group"] for row in primary(s))
        check(self._groups)
        self._authorize, self._publish = authorize, publish
        self._actors, self._drafts, self._records, self._receipts = {}, {}, {}, {}
        self._mutex = RLock()

    def _actor(self, action):
        allowed = {"lock": ("A", "B"), "align": ("Q",), "resolve": ("C",)}
        check(action in allowed, "DENIED")
        role, subject = self._authorize(action, self._groups)
        check(role in allowed[action], "DENIED")
        code(subject)
        check(self._actors.get(role, subject) == subject and
              all(key == role or value != subject for key, value in self._actors.items()), "DENIED")
        self._actors[role] = subject
        return role

    def _post(self, action, role, kind, payload):
        check(self._actor(action) == role, "DENIED")
        if kind in self._records:
            check(digest(self._records[kind]) == digest(payload), "CONFLICT")
            return deepcopy(self._receipts[kind])
        ref = self._publish(kind, deepcopy(payload))
        fields(ref, "id sha256")
        check(code(ref["id"]) and all(r["id"] != ref["id"] for r in self._receipts.values()))
        check(type(ref["sha256"]) is str and len(ref["sha256"]) == 64
              and all(c in "0123456789abcdef" for c in ref["sha256"]))
        self._records[kind] = deepcopy(payload)
        self._receipts[kind] = deepcopy(ref)
        return deepcopy(ref)

    def _both(self):
        check("A" in self._records and "B" in self._records, "INCOMPLETE")
        return self._records["A"], self._records["B"]

    def view(self, action):
        with self._mutex:
            role = self._actor(action)
            snapshots = [{"snapshot_ref": r["snapshot_ref"], "input": r["input"]}
                         for r in primary(self._s)]
            if action == "lock":
                return deepcopy(dict(snapshots=snapshots, draft=self._drafts.get(role),
                                     locked=role in self._records))
            a, b = self._both()
            if action == "align":
                groups = compare(self._s, a, b)["groups"]
            else:
                check("L" in self._records, "INCOMPLETE")
                groups = self._records["L"]["groups"]
            return deepcopy(dict(snapshots=snapshots, left=a["rows"], right=b["rows"],
                                 groups=groups))

    def save(self, rows):
        with self._mutex:
            role = self._actor("lock")
            check(role not in self._records, "CONFLICT")
            self._drafts[role] = ballot(self._s, rows)["rows"]

    def lock(self):
        with self._mutex:
            role = self._actor("lock")
            check(role in self._drafts, "INCOMPLETE")
            return self._post("lock", role, role, ballot(self._s, self._drafts[role]))

    def align(self, confirmed):
        with self._mutex:
            role = self._actor("align")
            result = alignment(self._s, *self._both(), confirmed)
            return self._post("align", role, "L", result)

    def resolve(self, rulings):
        with self._mutex:
            role = self._actor("resolve")
            check("L" in self._records, "INCOMPLETE")
            result, _ = adjudicate(self._s, *self._both(), self._records["L"], rulings)
            return self._post("resolve", role, "C", result)
