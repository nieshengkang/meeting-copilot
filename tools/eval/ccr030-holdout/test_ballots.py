"""A/B separation, dispute resolution and blind role projections."""
from copy import deepcopy
import unittest

from contracts import ContractError, digest
from forms import Forms
from manifest import compile_master, verify_master
from test_snapshot import admitted, record


def event(name="q", *, start=0, end=2, **changes):
    item = dict(id=name, kind="question", status="ordinary", object="O", action="A",
                scope="S", condition="C", unit="U", version="V", purpose="P",
                lifecycle="T", explicit=False, reply_evidence=[],
                evidence=[dict(source="U0_0", version=None, start=start, end=end)])
    return dict(item, **changes)


def rows(events):
    return [dict(snapshot_ref="S0", events=events)]


class Ballots(unittest.TestCase):
    def setUp(self):
        selection = record()
        selection["input"]["meetings"][0]["rows"][0]["text"] = "是否签字？是否移交？"
        self.s = admitted([selection, dict(record(1), partition="reserve")])
        self.ledger = {}
        self.actor = "A"
        self.subject = None
        self.authorized = True

        def auth(action, groups):
            self.assertEqual(groups, {"G0"})
            if not self.authorized:
                raise ContractError("DENIED")
            return self.actor, self.subject or "U" + self.actor

        def publish(kind, payload):
            self.assertNotIn(kind, self.ledger)
            self.ledger[kind] = payload
            return {"id": kind, "sha256": digest(payload)}

        self.form = Forms(self.s, auth, publish)

    def discover(self, a, b):
        for role, events in [("A", a), ("B", b)]:
            self.actor = role
            self.form.save(rows(events))
            self.form.lock()
        self.actor = "Q"
        return self.form.view("align")["groups"]

    def test_projection_lock_and_identity(self):
        view = self.form.view("lock")
        self.assertEqual(set(view["snapshots"][0]), {"snapshot_ref", "input"})
        self.assertEqual(len(view["snapshots"]), 1)
        with self.assertRaises(ContractError):
            self.form.lock()
        for invalid in ([], rows([event(gold=True)]), rows([event(end=200)]),
                        rows([event(), event()]), rows([event(status="pending")]),
                        rows([event(status="possible")]), rows([event(candidate="a")])):
            with self.assertRaises(ContractError):
                self.form.save(invalid)
        self.form.save(rows([]))
        draft = rows([event()])
        self.form.save(draft)
        draft[0]["events"][0]["object"] = "tamper"
        receipt = self.form.lock()
        self.assertEqual(receipt, self.form.lock())
        self.assertEqual(self.ledger["A"]["rows"], rows([event()]))
        with self.assertRaises(ContractError):
            self.form.save(rows([]))
        self.actor = "Q"
        with self.assertRaises(ContractError):
            self.form.align([])
        self.actor = "B"
        self.subject = "UA"
        with self.assertRaises(ContractError):
            self.form.view("lock")
        self.subject = None
        self.assertIsNone(self.form.view("lock")["draft"])
        with self.assertRaises(ContractError):
            self.form.view("align")
        self.form.save(rows([]))
        self.form.lock()
        self.actor = "C"
        with self.assertRaises(ContractError):
            self.form.view("resolve")
        self.authorized = False
        self.actor = "Q"
        with self.assertRaises(ContractError):
            self.form.view("align")

    def test_unique_pair_different_ids_and_two_questions(self):
        a = event("A", start=0, end=5)
        b = event("B", start=5, end=10, action="B", purpose="B")
        groups = self.discover([a, b], [dict(b, id="A"), dict(a, id="X")])
        self.assertEqual([(g["left"], g["right"]) for g in groups],
                         [(["A"], ["X"]), (["B"], ["A"])])
        self.form.align([g["id"] for g in groups])
        self.assertEqual(self.ledger["L"]["common"], 2)
        self.assertEqual(self.ledger["L"]["agreement"], 2)
        self.actor = "C"
        self.form.resolve([])
        g, m = compile_master(self.s, self.ledger)
        self.assertEqual(len(g["events"]), 2)
        self.assertEqual(m["counts"]["questions"], 2)

    def test_same_id_distinct_events_and_singletons(self):
        groups = self.discover([event()], [event(start=5, end=8, object="Q")])
        self.assertEqual(len(groups), 2)
        with self.assertRaises(ContractError):
            self.form.align([groups[0]["id"]])
        self.form.align([])
        review = self.ledger["L"]
        self.assertIsNone(review["denominator"])
        self.assertEqual((review["left_only"], review["right_only"]), (1, 1))
        self.actor = "C"
        rulings = [dict(id=g["id"], reason="R", disposition="unresolved", events=[])
                   for g in groups]
        self.form.resolve(rulings)
        g, m = compile_master(self.s, self.ledger)
        self.assertEqual(len(g["unresolved"]), 2)
        self.assertEqual(m["counts"]["questions"], 0)
        with self.assertRaises(ContractError):
            verify_master(m, g)

    def test_split_and_shift(self):
        groups = self.discover([event(end=7)], [event(end=3), event("R", start=3, end=7)])
        self.assertEqual(groups[0]["reasons"], ["ambiguous"])
        self.form.align([])
        self.actor = "C"
        chosen = [event(end=3), event("R", start=3, end=7, action="J")]
        self.form.resolve([dict(id="L0", reason="split", disposition="resolved", events=chosen)])
        self.assertEqual(compile_master(self.s, self.ledger)[1]["counts"]["questions"], 2)

    def test_all_disputes_require_individual_rulings(self):
        left = [event(), event("b", start=3, end=5, action="B"),
                event("c", start=6, end=9, action="C")]
        right = [dict(left[0], status="pending", explicit=True), dict(left[1], scope="Z"),
                 event("c", start=6, end=10, action="C")]
        groups = self.discover(left, right)
        self.assertEqual([g["reasons"] for g in groups],
                         [["explicit", "status"], ["scope"], ["evidence"]])
        self.form.align([])
        self.assertEqual(self.ledger["L"]["denominator"], 1)
        self.assertEqual(self.ledger["L"]["agreement"], 0)
        self.actor = "C"
        self.assertEqual(set(self.form.view("resolve")), {"groups", "left", "right", "snapshots"})
        rulings = [dict(id=g["id"], reason="rule", disposition="resolved", events=[e])
                   for g, e in zip(groups, left)]
        for bad in (rulings[:-1], rulings + [rulings[0]], [rulings[1]] + rulings[1:],
                    [dict(rulings[0], reason="")] + rulings[1:],
                    [dict(rulings[0], events=[left[-1]])] + rulings[1:]):
            with self.assertRaises(ContractError):
                self.form.resolve(bad)
        self.form.resolve(rulings)
        tampered = deepcopy(self.ledger)
        tampered["A"]["rows"][0]["events"][0]["scope"] = "T"
        with self.assertRaises(ContractError):
            compile_master(self.s, tampered)

    def test_empty_is_not_missing(self):
        self.assertEqual(self.discover([], []), [])
        self.form.align([])
        self.actor = "C"
        self.form.resolve([])
        g, m = compile_master(self.s, self.ledger)
        self.assertEqual(g["events"], [])
        self.assertEqual((len(m["snapshots"]), len(m["targets"])), (1, 0))
