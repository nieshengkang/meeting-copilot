"""Synthetic controller registration, storage boundaries, publication and recovery."""
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from custody import Custody
from journal import Journal
from stages import ORDER, POLICY, Stages, references
from wire import KINDS, Rejected, encode, sha


def ticket(stages, kind, grant="grant1"):
    sink = stages.journal
    return dict(ticket_ref="permit" + kind, stage_no=stages.stage_no + 1,
                batch=sink.batch, run=sink.run, action=POLICY[kind][1], scope_ref=grant,
                epoch=sink.epoch, parents=stages.ticket_parents(kind), valid_from=0,
                expires=100000, approver_refs=["chief"], use_limit=1)


class Exercise:
    """Only tests can issue synthetic approvals. No identity or system configuration."""
    def __init__(self, root, *, batch="batch1", run="run1", epoch=1):
        self.tickets = {}
        self.journal = Journal(root, batch=batch, run=run, epoch=epoch,
                               guard=lambda: None, clock=lambda: 1000)
        self.stages = Stages(self.journal, self.tickets.__getitem__)

    def packet(self, kind, payload):
        common = dict(batch=self.journal.batch, run=self.journal.run, kind=kind)
        if kind in KINDS:
            return encode(dict(common, schema="ccr031/1", revision=1, lane="synthetic", count=1,
                               parents=references(self.stages.parents(kind)),
                               records=[dict(id="row" + kind, payload=payload)]))
        return encode(dict(common, schema="ccr032/1", epoch=self.journal.epoch,
                           parents=self.stages.ticket_parents(kind), payload=payload))

    def commit(self, kind, payload, *, subject=None, grant="grant1", **overrides):
        t = ticket(self.stages, kind, grant)
        t.update(overrides)
        self.tickets[t["ticket_ref"]] = t
        return self.stages.commit(kind, self.packet(kind, payload), ticket_ref=t["ticket_ref"],
                                  subject=subject or "actor" + kind, grant=grant)


class Cases(unittest.TestCase):
    def fresh(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        return root, Exercise(root)

    def setUp(self):
        self.root, self.x = self.fresh()
        self.j = self.x.journal
        self.spec = dict(stage_no=1, subject="D", slot="first", grant="approved")
        self.data = encode(dict(example=7))

    def test_original_detached_and_query_bound(self):
        with TemporaryDirectory() as source:
            incoming = Custody(Path(source))
            identity = incoming.create("input", self.data)
            with (Path(source) / "input").open("r+b", buffering=0) as fp:
                detached = incoming.take("input", length=len(self.data), digest=sha(self.data),
                                         identity=identity)
                receipt = self.j.publish("S", detached, **self.spec)
                fp.write(b"x")
                self.assertEqual(self.j.read(receipt), self.data)
            self.assertEqual(receipt, self.j.lookup("S", self.data, **self.spec))
            for bad in (dict(subject="B"), dict(grant="new"), dict(slot="other"), dict(stage_no=2)):
                with self.assertRaises(Rejected):
                    self.j.lookup("S", self.data, **(self.spec | bad))
            with self.assertRaises(Rejected):
                self.j.lookup("S", self.data + b" ", **self.spec)
            with self.assertRaises(Rejected):
                self.j.publish("S", self.data, **self.spec)
            receipt["seq"] = 2
            with self.assertRaises(Rejected):
                self.j.read(receipt)

    def test_reread_original_attempt_at_downstream_publication(self):
        def store(name, parents=(), check=None):
            return self.j.publish(name, self.data, stage_no=1, subject="V",
                                  slot=name, grant="stage", parents=parents, checkpoint=check)

        release = store("start_timing")
        attempt = store("attempt")
        collection = store("timing_collected", [release])
        sealed = store("review_lock", [collection])

        def swap(phase):
            if phase == "before_commit":
                path = self.root / ("body" + attempt["id"])
                path.write_bytes(b"x" * len(self.data))

        with self.assertRaises(Rejected):
            store("verdict", [sealed], swap)
        recovered = Journal.recover(self.root)
        self.assertEqual((recovered["committed"], recovered["pending"]), (4, 1))

    def test_substitution_and_retained_identity(self):
        rec = self.j.publish("S", self.data, **self.spec)
        path = self.root / ("body" + rec["id"])
        for bad in ("../escape", "input:secret", "/root", "x/y"):
            with self.assertRaises(Rejected):
                self.j.volume.take(bad, length=1, digest=sha(b"x"))
        path.rename(self.root / "retained")
        path.write_bytes(self.data)
        with self.assertRaises(Rejected):
            self.j.read(rec)

    def test_multiple_links_denied(self):
        rec = self.j.publish("S", self.data, **self.spec)
        os.link(self.root / ("body" + rec["id"]), self.root / "extra")
        with self.assertRaises(Rejected):
            self.j.read(rec)

    def test_concurrent_claims_single_winner(self):
        def issue(i):
            try:
                return self.j.publish("S", encode(dict(n=i)), **self.spec)
            except Rejected:
                return None
        with ThreadPoolExecutor(max_workers=4) as pool:
            receipts = list(pool.map(issue, range(8)))
        self.assertEqual(sum(r is not None for r in receipts), 1)
        self.assertEqual(Journal.recover(self.root)["committed"], 1)

    def test_crash_and_stop_at_every_boundary(self):
        class Crash(Exception):
            pass

        for when in ("reserved", "staged", "flushed", "published", "before_commit", "committed"):
            for crash in (True, False):
                with self.subTest(when=when, crash=crash):
                    root, x = self.fresh()
                    first = x.commit("S", {"example": 1})

                    def inject(point):
                        if point == when:
                            if crash:
                                raise Crash()
                            x.journal.stop()
                    with self.assertRaises(Crash if crash else Rejected):
                        x.journal.publish("A", self.data, **self.spec, checkpoint=inject)
                    with self.assertRaises(Rejected):
                        x.journal.read(first)
                    with self.assertRaises(Rejected):
                        Exercise(root)
                    with patch.object(Custody, "take", side_effect=AssertionError("reopened")):
                        recovered = Journal.recover(root)
                    committed = 1 + int(when == "committed")
                    self.assertEqual(recovered["committed"], committed)
                    self.assertEqual(recovered["state"], "cleanup_only")
                    self.assertEqual(recovered["pending"], 2 - committed)
                    self.assertEqual(len(recovered["claims"]), 2)

    def test_stop_never_takes_writer_lock(self):
        entered, release = threading.Event(), threading.Event()

        def block(point):
            if point == "before_commit":
                entered.set()
                self.assertTrue(release.wait(5))
        with ThreadPoolExecutor(max_workers=2) as pool:
            writer = pool.submit(self.j.publish, "S", self.data, **self.spec, checkpoint=block)
            try:
                self.assertTrue(entered.wait(3))
                pool.submit(self.j.stop).result(2)
            finally:
                release.set()
            with self.assertRaises(Rejected):
                writer.result(3)
        self.assertEqual(Journal.recover(self.root)["committed"], 0)

    def test_post_commit_role_cannot_collect_or_read(self):
        receipt = self.j.publish("S", self.data, **self.spec)
        self.j.stop()
        with self.assertRaises(Rejected):
            self.j.read(receipt)
        with self.assertRaises(Rejected):
            self.j.lookup("S", self.data, **self.spec)

    def test_ticket_order_epoch_scope_and_role_replays(self):
        x = self.x
        x.commit("S", {"n": 1}, subject="D")
        for change in (dict(epoch=2), dict(stage_no=1), dict(ticket_ref="permitS"),
                       dict(use_limit=2), dict(action="observe"), dict(expires=1000),
                       dict(batch="second"), dict(run="other"), dict(scope_ref="other")):
            with self.subTest(change=change), self.assertRaises(Rejected):
                x.commit("B", {"n": 2}, **change)
        x.commit("B", {"n": 2}, subject="labeler")
        with self.assertRaises(Rejected):
            x.commit("A", {"n": 3}, subject="labeler")
        x.commit("A", {"n": 3}, subject="separate")
        self.assertEqual(x.stages.state, "labels_locked")
        with self.assertRaises(Rejected):
            x.commit("L", {"n": 4}, parents=x.stages.ticket_parents("L")[::-1])
        x.commit("L", {"n": 4})
        with self.assertRaises(Rejected):
            x.commit("L", {"n": 4}, ticket_ref="resign")

    def test_preview_does_not_spend_ticket_or_accept_drift(self):
        x = self.x
        x.tickets["permitS"] = ticket(x.stages, "S")
        result = x.stages.preview("S", "permitS", "D", "grant1")
        self.assertEqual(result["stage_no"], 1)
        self.assertEqual(x.stages.stage_no, 0)
        x.tickets["permitS"]["expires"] = 1000
        with self.assertRaises(Rejected):
            x.stages.commit("S", x.packet("S", {"n": 1}), ticket_ref="permitS",
                            subject="D", grant="grant1")
        self.assertEqual(Journal.recover(self.root)["committed"], 0)

    def test_original_replaced_before_commit(self):
        def replace(point):
            if point == "before_commit":
                original, = self.root.glob("body*")
                original.rename(self.root / "detached")
                original.write_bytes(self.data)
        with self.assertRaises(Rejected):
            self.j.publish("S", self.data, checkpoint=replace, **self.spec)
        self.assertEqual(Journal.recover(self.root)["committed"], 0)

    def test_ticket_rechecked_on_recognition(self):
        current = ticket(self.x.stages, "S")
        with patch.object(self.x.stages, "_resolver", side_effect=[current, current | {"epoch": 2}]):
            with self.assertRaises(Rejected):
                self.x.commit("S", {"example": 2})
        self.assertEqual(Journal.recover(self.root)["committed"], 0)

    def test_legal_chain_rejects_forged_freeze_and_wrong_phase(self):
        for index, kind in enumerate(ORDER):
            if kind == "start_quality":
                with self.assertRaises(Rejected):
                    self.x.commit(kind, {"n": index}, parents=[{"id": "wrong", "sha256": "0"*64}])
                with self.assertRaises(Rejected):
                    self.x.commit("start_timing", {"n": index})
            if kind == "start_timing":
                with self.assertRaises(Rejected):
                    self.x.commit(kind, {"n": index}, ticket_ref="permitstart_quality")
                with self.assertRaises(Rejected):
                    self.x.commit(kind, {"n": index},
                                  parents=self.x.stages.ticket_parents(kind)[:2])
            self.x.commit(kind, {"n": index})
        self.assertEqual(self.x.stages.state, "reviewed")
        self.assertEqual(Journal.recover(self.root)["committed"], len(ORDER))
        with self.assertRaises(Rejected):
            self.j.read(self.x.stages.receipt("verdict"))

    def test_recovery_rejects_gaps_and_disputed_anchor(self):
        self.x.commit("S", {"n": 1})
        self.x.commit("A", {"n": 2})
        self.j.stop()
        with self.assertRaises(Rejected):
            Journal.recover(self.root, expected_tip="0"*64)
        (self.root / "entry000000001").rename(self.root / "missing")
        with self.assertRaises(Rejected):
            Journal.recover(self.root)

    def test_parent_change_after_publish(self):
        rec = self.x.commit("S", {"n": 1})
        child = self.x.commit("A", {"n": 2})
        (self.root / ("body"+rec["id"])).write_bytes(b"{}")
        with self.assertRaises(Rejected):
            self.j.read(child)


if __name__ == "__main__":
    unittest.main()
