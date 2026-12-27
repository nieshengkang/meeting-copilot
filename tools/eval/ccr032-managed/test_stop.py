"""32-04 synthetic engineering checks. No actual identities or machine policy."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import TestCase

from channel import Handoff
from controller import Controller
from registry import Registry
from stages import ORDER, POLICY
from stop import DAY_MS, StopLedger, Window
from test_custody import ticket
from test_registry import binding, connection, record
from watchdog import Lease
from wire import Rejected, frame, sha


def synthetic_item(kind, payload, permit):
    return bool(payload) and kind in POLICY and POLICY[kind] == (permit.stage, permit.action)


class Exercise:
    """Fixture only. One pinned Registry through all stages, no production adapter."""
    ROLE = dict(S="D", A="A", B="B", L="Q", C="C", G="Q", M="Q", P="V", F="V",
                start_quality="V", observations="V", tracks="Q", quality_lock="Q",
                start_timing="X", timing_collected="Y", answers="Q", timing="V",
                timing_lock="V", review_lock="V", verdict="V")

    def __init__(self, root, *, validate=synthetic_item, groups=('g1',)):
        self.now = 1000
        self.record = record()
        self.groups = tuple(groups)
        self.record["groups"] = {
            g: (dict(sources=list(groups[g]), copy_version="v1")
                if type(groups) is dict else record(group=g)["groups"][g])
            for g in self.groups}
        self.tickets = {}
        self.notified = []
        self.masked, self.terminated = Event(), Event()
        self.registry = Registry(lambda: self.record, lambda: self.now)
        self.controller = Controller(
            root, batch="batch1", run="run1", epoch=1, device_ref="device1",
            window=Window(1000, 100000, timezone.utc), registry=self.registry,
            resolve_ticket=self.tickets.__getitem__, clock=lambda: self.now,
            screen=lambda: self.masked.set() is None,
            terminate=lambda: self.terminated.set() is None,
            notify=lambda refs: self.notified.append(refs) is None, validate=validate)

    def __enter__(self):
        self.controller.__enter__()
        return self

    def __exit__(self, *args):
        self.controller.__exit__(*args)

    def issue(self, kind, payload, *, role=None, view=False):
        stage, action = POLICY[kind]
        role = role or self.ROLE[kind]
        grants = [dict(record(role, stage, action, group=g)["grants"][0],
                       source_set=self.record["groups"][g]["sources"].copy()) for g in self.groups]
        if kind == "start_timing":
            for row in grants:
                row["fields"] = ["rows", "snapshot", "prompt"]
            self.timing_grants = grants
        elif kind == "timing_collected":
            grants = [*self.timing_grants, *grants]
        self.record["grants"] = grants
        grant_group = self.groups if len(self.groups) > 1 else self.groups[0]
        request, handoff = token_hex(12), token_hex(12)
        h = Handoff(self.registry, binding(lambda: connection(role), role), role=role, stage=stage,
                    action=action, group=grant_group, fields=("rows",), kind=None if view else kind,
                    handoff=handoff, request=request)
        control = frame(dict(schema="ccr032/1", request=request, handoff=handoff,
                             seq=1, action=action))
        business = frame(dict(schema="ccr032/1", kind=kind, payload=payload), business=True)
        desc = frame(dict(request=request, kind=kind, length=len(business)-4,
                          sha256=sha(business[4:])))
        entry = ticket(self.controller.stages, kind, grant=h.scope_ref)
        ref = entry["ticket_ref"]
        self.tickets.setdefault(ref, entry)
        return (h, control, desc, business), ref

    def commit(self, kind, payload, *, role=None):
        args, ref = self.issue(kind, payload, role=role)
        return self.controller.submit(*args, ticket_ref=ref)


class ControlTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_batch_commit_needs_each_constituent_group(self):
        groups = ("a", "b", "c")
        seen = []
        def validate(kind, body, permit):
            seen.append(permit.group)
            return permit.group == groups

        with Exercise(self.root, groups=groups, validate=validate) as x:
            args, ref = x.issue("S", dict(rows=3))
            x.record["grants"].pop()
            with self.assertRaises(Rejected):
                x.controller.submit(*args, ticket_ref=ref)
            self.assertFalse(seen)
            self.assertEqual(x.commit("S", dict(rows=3))["seq"], 1)
            self.assertEqual(seen, [groups])

    def test_local_day_31_and_shorter_deadlines(self):
        zone = timezone(timedelta(hours=8))
        at = datetime(2024, 1, 31, 23, 59, 59, tzinfo=zone)
        start = int(at.timestamp()) * 1000
        end = int(datetime(2024, 3, 1, tzinfo=zone).timestamp()) * 1000
        window = Window(start, start + 40 * DAY_MS, zone)
        self.assertEqual(window.deadline, end)
        self.assertEqual(window.due(end), end + DAY_MS)
        short = Window(start, start + 2000, zone, start + 3000)
        self.assertEqual(short.deadline, start + 2000)
        self.assertEqual(short.due(start + 2000), start + 3000)
        with self.assertRaises(Rejected):
            Window(start, start, zone)

    def test_expiry_and_resigning_cannot_reopen(self):
        with Exercise(self.root) as x:
            c = x.controller
            x.now = 99999
            c.guard()
            x.now = 100000
            with self.assertRaises(Rejected):
                c.guard()
            x.record["root"]["expires"] += DAY_MS
            x.now -= 5
            with self.assertRaises(Rejected):
                c.guard()
            self.assertEqual(c.stops.events[0]["cleanup_until"], 100000 + DAY_MS)
            self.assertTrue(x.masked.is_set())
        with self.assertRaises(Rejected):
            with Exercise(self.root):
                self.fail("A new controller resumed an old root")

    def test_clock_rollback(self):
        with Exercise(self.root) as x:
            x.now = 2000
            x.controller.guard()
            x.now -= 1
            with self.assertRaises(Rejected):
                x.controller.guard()
            self.assertEqual(x.controller.stops.events[0]["reason_code"], "clock")

    def test_stop_bypasses_active_writer_and_rejects_queued_delivery(self):
        entered, release = Event(), Event()

        def blocked(*_):
            entered.set()
            return release.wait(3)

        with Exercise(self.root, validate=blocked) as x:
            c = x.controller
            committed, queued = x.issue("S", dict(item=1)), x.issue("S", dict(item=2))
            reply = []
            writer = Thread(target=lambda: reply.append(c.dispatch(
                *committed[0], ticket_ref=committed[1])))
            writer.start()
            try:
                self.assertTrue(entered.wait(2))
                c.stop("revoked")
                self.assertTrue(x.masked.is_set() and x.terminated.is_set())
                self.assertTrue(writer.is_alive())
                self.assertEqual(c.dispatch(*queued[0], ticket_ref=queued[1]),
                                 dict(status="REJECTED", code="DENIED"))
            finally:
                release.set()
                writer.join(3)
            self.assertEqual(reply, [dict(status="REJECTED", code="DENIED")])
            self.assertEqual(c.stages.stage_no, 0)

    def test_stop_mid_read_denies_result(self):
        with Exercise(self.root) as x:
            c = x.controller
            rec = x.commit("S", dict(item=1))
            volume = c.journal.volume
            read = volume.take

            def interrupted(*args, **kwargs):
                data = read(*args, **kwargs)
                c.stop("revoked")
                return data

            volume.take = interrupted
            with self.assertRaises(Rejected):
                c.journal.read(rec)
            self.assertEqual(x.notified, [(rec["id"],)])

    def test_closed_review_later_withdrawal_recalls_all_derivatives(self):
        with Exercise(self.root) as x:
            c = x.controller
            refs = tuple(x.commit(k, dict(item=k))["id"] for k in ORDER)
            self.assertEqual(c.stages.state, "reviewed")
            self.assertFalse(x.notified)
            c.stop("revoked")
            c.stop("revoked")
            self.assertEqual(x.notified, [refs])
            self.assertEqual([e["stop_seq"] for e in c.stops.events], [1, 2])
            self.assertFalse(c.stops.pending)
            with self.assertRaises(Rejected):
                c.journal.read(c.stages.receipt("verdict"))

    def test_status_projection_and_validation_failure(self):
        with Exercise(self.root) as x:
            c = x.controller
            args, ref = x.issue("S", {})
            self.assertEqual(c.dispatch(*args, ticket_ref=ref),
                             dict(status="REJECTED", code="DENIED"))
            args, ref = x.issue("S", dict(item=1))
            reply = c.dispatch(*args, ticket_ref=ref)
            self.assertEqual(set(reply), {"status", "receipt", "next"})
            self.assertEqual(reply["status"], "OK")
            self.assertEqual(c.dispatch(*args, ticket_ref=ref)["status"], "REJECTED")
            with self.assertRaises(Rejected):
                x.commit("A", dict(item=1), role="B")

    def test_lookup_requires_fresh_handoff_same_grant_and_exact_bytes(self):
        attempted = []

        def validate(kind, payload, permit):
            attempted.append(kind)
            return True

        with Exercise(self.root, validate=validate) as x:
            c = x.controller
            obj = dict(item=1, data=2)
            rec = x.commit("S", obj)
            args, ref = x.issue("S", obj)
            self.assertEqual(c.lookup(*args, ticket_ref=ref)["receipt"], rec["id"])
            with self.assertRaises(Rejected):
                c.lookup(*args, ticket_ref=ref)
            changed, ref = x.issue("S", dict(data=2, item=1))
            with self.assertRaises(Rejected):
                c.lookup(*changed, ticket_ref=ref)
            self.assertEqual(attempted, ["S"])
            self.assertEqual(c.stages.stage_no, 1)
            late, ref = x.issue("S", obj)
            c.stop("revoked")
            with self.assertRaises(Rejected):
                c.lookup(*late, ticket_ref=ref)

    def test_present_hides_on_single_grant_withdrawal_without_input(self):
        with Exercise(self.root) as x:
            args, ref = x.issue("S", {}, view=True)

            def idle(permit, guard):
                x.record["grants"][0]["status"] = "revoked"
                self.assertTrue(x.masked.wait(3))
                return True

            with self.assertRaises(Rejected):
                x.controller.present(*args[:2], kind="S", ticket_ref=ref, show=idle,
                                     clear=lambda: True)
            self.assertTrue(x.masked.is_set())
            self.assertEqual(x.controller.stages.stage_no, 0)

    def test_failed_clearance_is_retained(self):
        ledger = StopLedger("batch1", 5, Window(0, 600, timezone.utc),
                            mask=lambda: False, terminate=lambda: True,
                            seal=lambda: True, notify=lambda refs: True)
        ledger.stop("disconnected", 300)
        self.assertEqual(ledger.pending, {"mask"})
        with self.assertRaises(Rejected):
            ledger.record("new")

    def test_deadline_does_not_wait_for_another_poll(self):
        pulse = Lease(0)
        self.assertEqual(pulse.next_check(0), 250)
        self.assertEqual(pulse.next_check(250), 0)
        pulse.renew(250, 260)
        self.assertEqual(pulse.remaining(1249), 1)
        with self.assertRaises(Rejected):
            pulse.renew(1250, 1250)
        with self.assertRaises(Rejected):
            pulse.remaining(1250)
        with self.assertRaises(Rejected):
            pulse.renew(1251, 1251)

    def test_monitor_exit_without_input(self):
        with Exercise(self.root) as x:
            c = x.controller
            c._monitor._sender.close()
            self.assertTrue(x.masked.wait(3))
            with self.assertRaises(Rejected):
                c.guard()
        self.assertFalse(c._monitor._child.is_alive())

    def test_stalled_registry_stops_without_user_activity(self):
        release = Event()
        with Exercise(self.root) as x:
            c = x.controller
            x.registry._read = lambda: release.wait(4) and x.record
            try:
                self.assertTrue(x.masked.wait(3))
                self.assertEqual(c.stops.events[0]["reason_code"], "monitor")
            finally:
                release.set()

    def test_explicit_disconnect_immediate_even_with_live_lease(self):
        with Exercise(self.root) as x:
            c = x.controller
            c.stop("disconnected")
            self.assertTrue(x.masked.is_set())
            with self.assertRaises(Rejected):
                c.guard()

    def test_release_rechecks_ready_before_delivery_and_during_idle(self):
        for when in ("before_commit", "while_idle", "grant_expired"):
            with self.subTest(when=when), TemporaryDirectory() as directory:
                ready = [True]

                def check(kind, body, permit):
                    if kind == "start_quality":
                        c.watch_release(kind, lambda instant: ready[0], budget_ms=8000)
                    return True

                with Exercise(Path(directory), validate=check) as x:
                    c = x.controller
                    for k in ORDER[:ORDER.index("start_quality")]:
                        x.commit(k, dict(stage=k))
                    if when == "before_commit":
                        previous = c.journal.publish

                        def expire(step):
                            if step == "before_commit":
                                x.now = 92000

                        c.journal.publish = lambda *a, **kw: previous(*a, **kw, checkpoint=expire)
                        with self.assertRaises(Rejected):
                            x.commit("start_quality", dict(ready=True))
                        self.assertRaises(Rejected, c.stages.receipt, "start_quality")
                    else:
                        x.commit("start_quality", dict(ready=True))
                        if when == "grant_expired":
                            x.record["grants"][0]["status"] = "revoked"
                        else:
                            ready[0] = False
                        self.assertRaises(Rejected, c.recheck_release, "start_quality")
                    self.assertTrue(x.masked.wait(2))

    def test_completed_view_retires_the_same_subjects_handoff(self):
        with Exercise(self.root) as x:
            args, ref = x.issue("S", {}, view=True)
            seen = []
            x.controller.present(*args[:2], kind="S", ticket_ref=ref,
                                 show=lambda permit, guard: seen.append(permit) is None,
                                 clear=lambda: True)
            self.assertRaises(Rejected, args[0].recheck, seen[0])
            self.assertRaises(Rejected, args[0].dispatch, seen[0], "view1", "body1")
            x.controller.guard()
