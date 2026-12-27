"""32-10 E witnesses. No worker UI, real person or W access."""
from copy import deepcopy
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from channel import Handoff
from freeze import group_sources, references
from projections import Assignment, _sources
from rubrics import Book
from slots import Slots
from stages import ORDER
from test_freeze import context, fixture
from test_registry import binding, connection, record
from test_stop import Exercise
from wire import Rejected, decode, encode, frame, sha
from rebuild import slot_proof


class Driver:
    """Exercise the real registry, peer binding, source aliases and receipt writes."""
    def __init__(self, exercise, p, items, s, judge, book):
        self.x, self.p, self.items = exercise, p, items
        self.snapshots = {r["snapshot_ref"]: r["input"] for r in s["selections"]}
        self.now, self.permit = 100, None
        self.slots = Slots(exercise.controller, p, judge, book,
                           authorize=lambda slot: self.permit,
                           ticks=lambda: self.now, frequency=10000)

    def prepare(self, slot, *, role=None, prompt=None):
        pair = self.p["pairs"][(slot-1)//2]
        role = role or self.slots._plan[slot-1]["reader"]
        group, keys = pair["group"], ("snapshot", "prompt")
        x = self.x
        sources = x.record["groups"][group]["sources"]
        sample = record(role, "A19", "answer", keys, group)["grants"][0]
        reading = [] if role == "X" else [dict(sample, source_set=[source]) for source in sources]
        x.record["grants"] = [*x.timing_grants, *reading]
        request, ref = token_hex(12), token_hex(12)
        h = Handoff(x.registry, binding(lambda: connection(role), role), role=role, stage="A19",
                    action="answer", group=group, fields=keys, kind=None, handoff=ref, request=request)
        self.permit, _ = h.consume(frame(dict(schema="ccr032/1", request=request, handoff=ref,
                                             action="answer", seq=1)))
        snapshot, item = self.snapshots[pair["snapshot_ref"]], self.items[pair["target"]]
        a = Assignment(self.permit, dict(group=group, copy_version=self.permit.copy_version,
                       source_set=list(self.permit.sources), snapshot=snapshot,
                       prompt=prompt or item["prompt"]), recheck=h.recheck)
        aliases = {original["source"]: alias["source"] for original, alias in
                   zip(_sources(snapshot), a.view()["sources"], strict=True)}
        answer = deepcopy(item["alternatives"][0])
        for key in item["field_spec"]["fields"]:
            for span in answer[key]:
                span["source"] = aliases[span["source"]]
        return a, answer

    def open(self, slot):
        assignment, answer = self.prepare(slot)
        session = self.slots.open(slot, assignment)
        packet = self.slots.display(session)
        assert packet["arm"] == self.slots._plan[slot-1]["arm"]
        assert packet["view"] == assignment.view()
        return session, answer


def complete(exercise, p, items, s, judge, book):
    run = Driver(exercise, p, items, s, judge, book)
    for slot in range(1, 81):
        session, answer = run.open(slot)
        run.now += 2000 if run.slots._plan[slot-1]["arm"] == "baseline" else 1300
        result = run.slots.submit_frame(frame(dict(session=session, seq=1, answer=answer),
                                             business=True))
        if result != "locked":
            raise AssertionError("E slot not locked")
    return run.slots.seal()


class JudgeProbe:
    crash = False
    delay = 0
    correct = True

    def bind(self, session, slot):
        if self.crash:
            raise OSError()
        self.calls = []

    def submit(self, session, seq, answer):
        self.calls.append((session, seq, answer))
        self.driver.now += self.delay
        return self.correct


class TimingTests(TestCase):
    @classmethod
    def setUpClass(cls):
        s, g, m, labels, items, _, p = fixture()
        cls.s, cls.items, cls.p = s, items, p
        c = SimpleNamespace(batch="batch1", run="run1", device_ref="device1", epoch=1)
        ctx = context(c, items, p)
        raw = encode(ctx)
        cls.f = dict(context_sha256=sha(raw), versions=ctx["versions"],
                     material_sha256=ctx["review"]["material_digest"])
        cls.book = Book(s, g, m, p, labels, raw=raw, frozen=cls.f)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        def clearance(k, payload, permit):
            if k in ("start_quality", "start_timing"):
                self.x.controller.watch_release(k, lambda now: now < 100000)
            return True

        groups = group_sources(self.s)
        self.x = self.enterContext(Exercise(Path(directory.name), groups=groups, validate=clearance))
        c = self.x.controller
        for k in ORDER:
            if k == "start_timing":
                prior = [c.stages.receipt(t) for t in ("F", "start_quality", "quality_lock")]
                self.x.commit(k, dict(stage="A19", batch=c.batch, run=c.run, epoch=c.epoch,
                                      device_ref=c.device_ref, parents=references(prior)))
                break
            self.x.commit(k, dict(P=self.p, F=self.f, S=self.s).get(k, {"witness": True}))
        self.judge = JudgeProbe()
        self.run = self.judge.driver = Driver(self.x, self.p, self.items, self.s, self.judge, self.book)
        self.slots = self.run.slots

    def test_e1_clock_includes_load_corrections_exact_cap_and_delayed_judge(self):
        session, answer = self.run.open(1)
        self.run.now += 1801
        self.assertEqual(self.slots.poll(session), "live")
        self.assertRaises(Rejected, self.slots.locked, session)
        count = len(self.slots._receipts)
        self.assertRaises(Rejected, self.slots.submit, "unbound", 1, dict(untrusted="ignored"))
        self.assertRaises(Rejected, self.slots.submit_frame, b"invalid")
        self.assertEqual(len(self.slots._receipts), count)
        self.assertRaises(Rejected, self.slots.submit, session, 1, dict(untrusted="ignored"))
        self.judge.correct = False
        with self.assertRaises(Rejected):
            self.slots.submit_frame(frame(dict(session=session, seq=1, answer=answer, tick=0),
                                          business=True))
        self.assertEqual(self.slots.submit(session, 1, answer), "continue")
        with self.assertRaises(Rejected):
            self.slots.submit(session, 1, answer)
        self.run.now += 3199
        self.judge.correct, self.judge.delay = True, 10000
        self.assertEqual(self.slots.submit(session, 2, answer), "locked")
        with self.assertRaises(Rejected):
            self.slots.submit(session, 3, answer)
        self.assertTrue(self.slots.locked(session))
        self.assertRaises(Rejected, self.slots.locked, "other")
        row, = self.slots.seal()
        self.assertEqual((row["start_tick"], row["end_tick"], row["elapsed_ms"]), (0, 5000, 500))
        self.assertEqual((row["wrong_attempts"], row["end_state"]), (1, "correct"))
        self.assertEqual([a["received_tick"] for a in row["attempts"]], [1801, 5000])
        receipts = self.slots._receipts
        raw = self.x.controller.journal.read_many(receipts)
        proof = [(r, decode(blob)) for r, blob in zip(receipts, raw, strict=True)]
        invalid = [(r, packet) for r, packet in proof if r["kind"] == "invalid"]
        self.assertEqual(len(self.judge.calls), 2)
        self.assertEqual([packet["payload"] for r, packet in invalid],
                         [dict(reject_seq=i, received_tick=1801, category=name) for i, name in
                          enumerate(("answer", "envelope", "sequence"), 1)])
        self.assertTrue(all(packet["session"] == session for r, packet in invalid))
        self.assertTrue(slot_proof(proof, [row]))
        rec, event = invalid[-1]
        event["payload"]["reject_seq"] = 1
        rec["sha256"] = sha(encode(event))
        self.assertRaises(Rejected, slot_proof, proof, [row])

    def test_e3_timeout_omitted_incorrect_and_missing_never_padded(self):
        session, answer = self.run.open(1)
        self.run.now += 5010
        self.assertEqual(self.slots.submit(session, 1, answer), "locked")
        self.assertFalse(self.judge.calls)
        session, _ = self.run.open(2)
        self.run.now += 17
        self.slots.finish(session)
        session, answer = self.run.open(3)
        self.judge.correct = False
        self.run.now += 123
        self.slots.submit(session, 1, answer)
        self.run.now += 1
        self.slots.finish(session)
        session, _ = self.run.open(4)
        self.run.now += 5001
        self.assertEqual(self.slots.poll(session), "locked")
        rows = self.slots.seal()
        self.assertEqual([(r["end_state"], r["elapsed_ms"], r["wrong_attempts"]) for r in rows],
                         [("timeout", 500, 0), ("omitted", None, 0),
                          ("incorrect", 13, 1), ("timeout", 500, 0)])
        self.assertEqual(rows[0]["end_tick"], 5010)

    def test_e2_no_swap_same_group_or_retry_after_a_disconnect(self):
        self.assertRaises(Rejected, self.slots.open, 2, None)
        role = "X" if self.slots._plan[0]["reader"] == "Y" else "Y"
        with self.assertRaises(Rejected):
            self.slots.open(1, self.run.prepare(1, role=role)[0])
        with self.assertRaises(Rejected):
            self.slots.open(1, self.run.prepare(1, prompt="another task")[0])
        self.assertFalse(self.slots._receipts)
        session, _ = self.run.open(1)
        with self.assertRaises(Rejected):
            self.slots.display(session)
        with self.assertRaises(Rejected):
            self.slots.open(2, None)
        self.slots.interrupt(session)
        row, = self.slots._ledger
        self.assertEqual((row["end_state"], row["elapsed_ms"]), ("interrupted", None))
        self.assertTrue(self.x.masked.wait(2))
        self.assertRaises(Rejected, self.slots.open, 1, None)
        self.assertRaises(Rejected, self.slots.seal)

    def test_e2_crash_after_consume_before_browser(self):
        self.judge.crash = True
        with self.assertRaises(Rejected):
            self.slots.open(1, self.run.prepare(1)[0])
        self.assertEqual([r["kind"] for r in self.slots._receipts], ["consume"])
        self.assertFalse(self.slots._ledger)
        self.assertRaises(Rejected, self.slots.open, 1, None)

    def test_e2_immutable_originals_reordered_read_and_report_tamper(self):
        session, answer = self.run.open(1)
        self.run.now += 10
        self.slots.submit(session, 1, answer)
        receipts = self.slots._receipts[::-1]
        j = self.x.controller.journal
        originals = j.read_many(receipts)
        self.assertEqual([sha(blob) for blob in originals], [r["sha256"] for r in receipts])
        self.assertRaises(Rejected, j.read_many, [receipts[0], dict(receipts[1], stage_no=99)])
        self.assertTrue(self.slots.locked(session))
        self.slots._ledger[0]["elapsed_ms"] = 0
        self.assertRaises(Rejected, self.slots.locked, session)
        self.assertRaises(Rejected, self.slots.seal)

    def test_e2_mismatched_source_and_release(self):
        wrong = deepcopy(self.p)
        wrong["pairs"][0]["first"] = "invalid"
        self.assertRaises(Rejected, Driver, self.x, wrong, self.items, self.s, self.judge, self.book)
        session, _ = self.run.open(1)
        self.x.record["grants"][0]["status"] = "revoked"
        self.assertRaises(Rejected, self.slots.poll, session)
        self.assertTrue(self.x.masked.wait(2))
