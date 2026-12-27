import test_inventory
import unittest
from threading import Event, Thread
from time import monotonic_ns

from handoff import Rpc
from test_witness import Replay
from wire import MAX_INT, Rejected, encode, frame, require, sha, unframe
from witness import Witness


def rpc(handler, *, stopped=None):
    """Replace only the isolated transport boundary. Keep framing and W1 checks."""
    def absent(*_):
        raise Rejected("DENIED")
    client = Rpc(absent, absent)
    def exchange(data):
        req = unframe(data)
        require(req["operation"] == "current")
        result = handler(**req["fields"])
        return frame(dict(schema="ccr032/1", witness="W1", request=sha(encode(req)),
                          authority="independent",
                          channel="stopped" if stopped and stopped.is_set() else "live",
                          state=req["expected"], result=result))
    client.exchange = exchange
    return client


from stop import Channel, Stop


def protected(witness):
    seq, last = 0, None
    def handle(purpose, action, **params):
        nonlocal seq, last
        require(purpose == "guard")
        if action == "check":
            now = monotonic_ns()
            # This provider runs independently during long synthetic processing.
            seq += 1 if last is None else max(1, (now-last)//(250*MS))
            last = now
            lease = dict(domain=witness.domain, seq=seq, frequency=1_000_000_000,
                         heartbeat=now, expires=now+900_000_000)
            activation = dict(lease=lease, status="committed", receipt=f"active_{seq}")
            return dict(lease=lease, activation=activation, status="ready", guardian_ref="guardian",
                        fallback_ref="fallback", job="job", previous=None)
        return dict(receipt="proof_" + action)
    return Stop(witness, rpc(handle))


from contextlib import contextmanager
from unittest.mock import patch

import guardian
import jobs
from test_peer import Replay as PeerApi, registration
from test_shield import Facility

MS = 1_000_000


class JobReplay(PeerApi):
    """E-only, no native process, Job, token, or window is created."""
    def __init__(self):
        super().__init__(registration())
        self.job = "job"
        self.assigned = self.resumed = self.killed = False
        self.job_failed = self.late = self.extra_handle = False

    def CreateJobObjectW(self, attrs, name):
        require(attrs is None and name is None)
        return self.new("job")

    def SetInformationJobObject(self, job, code, ptr, size):
        self.flags = ptr._obj.flags
        return code == 9 and size == 144 and self.flags == 0x2000

    def GetHandleInformation(self, handle, flags):
        flags._obj.value = 0
        return True

    def QueryInformationJobObject(self, job, code, ptr, size, length):
        length._obj.value = size
        if code == 9:
            ptr._obj.flags = self.flags
        else:
            require(code == 1 and size == 48)
            ptr._obj.active = int(not self.killed)
        return True

    def GetProcessIdOfThread(self, thread):
        require(self.owned[thread] == "thread")
        return self.role.pid

    def AssignProcessToJobObject(self, job, process):
        self.assigned = True
        return True

    def IsProcessInJob(self, process, job, flag):
        flag._obj.value = int(self.assigned)
        return True

    def ResumeThread(self, thread):
        require(self.assigned and not self.killed)
        self.resumed = True
        return 1

    def TerminateProcess(self, process, code):
        self.owned[process] = "dead"
        return True

    def WaitForSingleObject(self, handle, wait):
        return 0 if self.owned[handle] == "dead" else super().WaitForSingleObject(handle, wait)

    def TerminateJobObject(self, job, code):
        self.killed = True
        return not self.job_failed

    def issue(self, launch):
        self.assigned = self.resumed = False
        child = jobs.Child(launch=launch, job=self.job, role=launch, process=self.new(self.role),
                           thread=self.new("thread"), identity=self.role, approved=(42,),
                           inherited=(42, 99) if self.extra_handle else (42,),
                           deadline_ns=0 if self.late else monotonic_ns()+5_000*MS,
                           current=lambda: child)
        return child


class GuardProvider:
    def __init__(self, job="job", previous=None):
        self.site = Facility()
        self.domain = Replay().domain
        self.job, self.previous = job, previous
        self.signal = dict(status="waiting")
        self.calls = []
        self.mutate = None
        self.remote_closed = Event()
        self.margin = 100*MS
        self.jobs = JobReplay()
        self.jobs.job = job

    def reply(self, purpose, action, job, **args):
        require(purpose == "guard" and job == self.job)
        self.calls.append(action)
        if action == "attach":
            result = dict(pid=args["pid"], writer_pid=args["pid"]+1, session=0,
                          guardian_ref="supervisor", fallback_ref="system", d_ref="keeper",
                          manager_ref="manager", deadline_ns=self.site.tick+800*MS,
                          frequency=1000*MS, margin_ns=self.margin, previous=self.previous)
        elif action == "heartbeat":
            require(args["previous"] == self.previous)
            result = dict(lease=args["lease"], authorization="current", receipt="permit")
        elif action == "activate":
            result = self.site.activate(**args)
        elif action == "interrupt":
            result = self.signal
        elif action == "clear":
            require(args["lease"] == self.site.committed and args["activation"] == self.site.active_ref)
            result = dict(receipt="clearRecorded" if job == "job" else "cleared_"+job)
            self.retired = dict(job=job, **result, lease=args["lease"], activation=args["activation"])
        else:
            result = dict(receipt=action+"Recorded")
        if self.mutate:
            self.mutate(action, result)
        return result

    @contextmanager
    def bind(self):
        with patch.object(jobs, "JobApi", return_value=self.jobs), patch.object(
                guardian, "monotonic_ns", side_effect=self.site.clock):
            job = jobs.Job(self.job, self.jobs.issue)
            shield = (self.site.bind(self.domain) if self.job == "job"
                      else self.site.bind(self.domain, job=self.job))
            guard = guardian.Guardian(self.domain, rpc(self.reply, stopped=self.remote_closed),
                                      shield, job)
            try:
                yield guard
            finally:
                if not guard.snapshot()["clear"]:
                    guard.stop("test")
                    guard.wait()
                assert not self.jobs.owned
                assert len(self.jobs.freed) == len(set(self.jobs.freed))


def _witness():
    link = Replay()
    w = Witness(link, counter=link.counter)
    w.call("begin", launch="launch")
    return w, link


def _terminal(w, stop):
    previous = ()
    for i in range(1, 21):
        held = w.call("reserve")
        params = (dict(request=dict(kind="verdict", stage_no=20),
                       expires=w.now().upper+500, budget_ms=0) if i == 20 else {})
        receipt = w.call("recognize", **held, ticket_ref="ticket"+str(i), **params)["receipt"]
        if i == 20:
            stop.watch_final(receipt, previous)
        else:
            stop.watch(receipt, previous)
        previous = (receipt,)
    return receipt


class GuardianTests(unittest.TestCase):
    def test_e3_one_writer_consumes_two_separately_retired_job_leases(self):
        w, _ = _witness()
        def status(purpose, action, **params):
            if action != "check":
                return dict(receipt=action)
            return dict(lease=site.committed, status="ready", job=provider.job,
                        previous=provider.previous, guardian_ref="supervisor", fallback_ref="system",
                        activation=dict(lease=site.committed, status="committed", receipt=site.active_ref))
        gate = Stop(w, rpc(status))
        previous = None
        for n in range(2):
            provider = GuardProvider("job"+str(n), previous)
            site = provider.site
            site.tick += n * 500*MS
            with provider.bind() as task, patch("stop.monotonic_ns", side_effect=site.clock):
                self.assertEqual(task.beat()["seq"], 2*n+1)
                self.assertTrue(gate.check())
                self.assertEqual(task.start("desktop", "desktop"), "desktop")
                task._shield.show("left")
                site.tick += 250*MS
                self.assertEqual(task.beat()["seq"], 2*n+2)
                self.assertTrue(gate.check())
                self.assertTrue(gate.check())
                clear = task.finish()
                self.assertEqual(clear["receipt"], provider.retired["receipt"])
                self.assertTrue(task.snapshot()["job"]["clean"])
                self.assertTrue(provider.jobs.killed)
                previous = provider.retired
        self.assertFalse(gate.closed)

    def test_e3_same_job_cannot_restart_at_expired_adjacent_beat(self):
        w, _ = _witness()
        def status(purpose, action, **params):
            if action != "check":
                return dict(receipt=action)
            current = dict(domain=w.domain, seq=1+tick//(900*MS), frequency=1_000_000_000,
                           heartbeat=tick, expires=tick+900*MS)
            return dict(lease=current, status="ready", job="job", previous=None,
                        guardian_ref="supervisor", fallback_ref="system",
                        activation=dict(lease=current, status="committed", receipt="a"+str(tick)))
        gate = Stop(w, rpc(status))
        tick = 0
        with patch("stop.monotonic_ns", side_effect=lambda: tick):
            self.assertTrue(gate.check())
            tick = 900*MS
            self.assertRaises(Rejected, gate.check)
        self.assertTrue(gate.closed and gate.wait())

    def test_e3_writer_rejects_handover_without_same_run_monotone_predecessor(self):
        for fault in ("missing", "other_job", "old_lease", "other_activation", "old_epoch",
                      "new_agent", "same_seq", "expired_swap", "missing_clear", "repeat_job", "repeat_clear"):
            with self.subTest(fault=fault):
                w, _ = _witness()
                def status(purpose, action, **params):
                    if action != "check":
                        return dict(receipt=action)
                    return dict(lease=site.committed, status="ready", job=job, previous=prior,
                                guardian_ref=agent, fallback_ref="system",
                                activation=dict(lease=site.committed, status="committed",
                                                receipt=site.active_ref))
                gate = Stop(w, rpc(status))
                prior, agent = None, "supervisor"
                for n in range(3):
                    job = "job"+str(n)
                    provider = GuardProvider(job, prior)
                    site = provider.site
                    site.tick += n*500*MS
                    with provider.bind() as task, patch("stop.monotonic_ns", side_effect=site.clock):
                        task.beat()
                        site.tick += 250*MS
                        task.beat()
                        if n < 2:
                            self.assertTrue(gate.check())
                            task.finish()
                            prior = provider.retired
                            continue
                        if fault == "missing":
                            prior = None
                        if fault == "other_job":
                            prior["job"] = "wrong"
                        if fault == "old_lease":
                            prior["lease"]["seq"] -= 1
                        if fault == "other_activation":
                            prior["activation"] = "other"
                        if fault == "old_epoch":
                            prior["lease"]["domain"]["epoch"] += 1
                        if fault == "new_agent":
                            agent = "other"
                        if fault == "same_seq":
                            site.committed["seq"] = prior["lease"]["seq"]
                        if fault == "expired_swap":
                            site.committed.update(seq=prior["lease"]["seq"]+1,
                                                  heartbeat=prior["lease"]["expires"])
                            site.tick = site.committed["heartbeat"]
                            site.committed["expires"] = site.tick + 500*MS
                        if fault == "missing_clear":
                            prior["receipt"] = None
                        if fault == "repeat_job":
                            job = "job0"
                        if fault == "repeat_clear":
                            prior["receipt"] = "cleared_job0"
                        self.assertRaises(Rejected, gate.check)
                        self.assertTrue(gate.closed and gate.wait())
                        self.assertRaises(Rejected, gate.check)

    def test_e1_every_child_is_suspended_before_containment_and_clearance(self):
        f = GuardProvider()
        with f.bind() as g:
            g.beat()
            roles = ("count", "judge", "answer", "surface", "browser", "renderer", "review")
            for role in roles:
                expected = None
                if role == "judge":
                    f.jobs.role = registration(desktop=None).client
                    expected = jobs.process_ref(f.jobs.role)
                self.assertEqual(g.start(role, role, expected=expected), role)
                self.assertTrue(f.jobs.resumed)
            self.assertEqual(g.finish(), {"receipt": "clearRecorded"})
            self.assertTrue(f.jobs.killed)
            snapshot = g.snapshot()
            self.assertTrue(snapshot["job"]["clean"])
            self.assertEqual(set(snapshot["job"]["attempts"]), set(roles))
            self.assertTrue(snapshot["job"]["closed"])

    def test_e1_shutdown_racing_clearance_cannot_release_next_operator(self):
        f = GuardProvider()
        entered, release, failed = Event(), Event(), Event()
        def hold(action, _):
            if action == "clear":
                entered.set()
                release.wait(3)
        f.mutate = hold
        with f.bind() as g:
            g.beat()
            def clear():
                try:
                    g.finish()
                except Rejected:
                    failed.set()
            worker = Thread(target=clear)
            worker.start()
            try:
                self.assertTrue(entered.wait(1))
                f.remote_closed.set()
            finally:
                release.set()
                worker.join(1)
            self.assertTrue(failed.is_set() and g.wait())
            self.assertIsNone(g.snapshot()["clear"])
            self.assertRaises(Rejected, g.check)

    def test_e1_late_launch_unapproved_handles_or_failed_tree_exit(self):
        for problem in ("late", "extra_handle", "job_failed"):
            f = GuardProvider()
            setattr(f.jobs, problem, True)
            with self.subTest(problem=problem), f.bind() as g:
                g.beat()
                if problem == "job_failed":
                    g.start("answer", "answer")
                    self.assertRaises(Rejected, g.finish)
                    self.assertFalse(g.wait())
                    self.assertIn("terminate", g.snapshot()["cut"]["failed"])
                else:
                    f.jobs.role = registration(desktop=None).client
                    self.assertRaises(Rejected, g.start, "judge", "judge",
                                      expected=jobs.process_ref(f.jobs.role))
                    self.assertFalse(f.jobs.resumed)
                    self.assertTrue(g.wait())
                self.assertRaises(Rejected, g.start, "browser", "browser")
                self.assertNotIn("clear", f.calls)

    def test_e1_issuer_returning_after_stop_never_resumes_or_clears(self):
        f = GuardProvider()
        blocked, release, denied = Event(), Event(), Event()
        issue = f.jobs.issue
        def late_issue(launch):
            blocked.set()
            release.wait(3)
            return issue(launch)
        f.jobs.issue = late_issue
        with f.bind() as g:
            g.beat()
            def work():
                try:
                    g.start("count", "count")
                except Rejected:
                    denied.set()
            worker = Thread(target=work)
            worker.start()
            try:
                self.assertTrue(blocked.wait(1))
                g.stop("disconnected")
                self.assertFalse(g.wait())
                self.assertTrue(f.jobs.killed)
                self.assertNotIn("clear", f.calls)
            finally:
                release.set()
                worker.join(1)
            self.assertTrue(denied.is_set())
            self.assertFalse(f.jobs.resumed)
            self.assertTrue(g.snapshot()["job"]["closed"])
            self.assertFalse(g.snapshot()["job"]["clean"])

    def test_e1_hung_heartbeat_cannot_delay_supervisor_expiry(self):
        f = GuardProvider()
        waiting, release = Event(), Event()
        def hang(action, _):
            if action == "heartbeat":
                waiting.set()
                release.wait(3)
        f.mutate = hang
        with f.bind() as g:
            done = Event()
            def work():
                try:
                    g.run()
                finally:
                    done.set()
            supervisor = Thread(target=work)
            supervisor.start()
            try:
                self.assertTrue(waiting.wait(1))
                f.site.tick += 800*MS
                self.assertTrue(done.wait(1))
                self.assertTrue(f.jobs.killed and f.site.isolated.is_set())
                self.assertEqual(g.snapshot()["reason"], "lease")
            finally:
                release.set()
                supervisor.join(2)

    def test_e2_independent_stoppers_and_protective_lock_are_distinct(self):
        for actor, ref, reason in [
            ("D", "keeper", "withdraw"), ("manager", "manager", "withdraw"),
            ("protect", None, "locked"), ("protect", None, "desktop"),
            ("protect", None, "disconnected"), ("protect", None, "revoked"),
        ]:
            f = GuardProvider()
            with self.subTest(actor=actor, reason=reason), f.bind() as g:
                g.beat()
                f.signal = dict(status="stop", origin=actor, actor_ref=ref,
                                signal_ref="signal", reason=reason)
                self.assertTrue(g.interrupt())
                self.assertRaises(Rejected, g.check)
                self.assertTrue(g.wait())
                self.assertEqual(g.snapshot()["signal"], f.signal)
                self.assertEqual(g.snapshot()["reason"], reason)
                self.assertTrue({"stop", "notify", "invalidate"} <= set(f.calls))
        f = GuardProvider()
        with f.bind() as g:
            f.signal = dict(status="stop", origin="D", actor_ref="personX",
                            signal_ref="signal", reason="withdraw")
            self.assertRaises(Rejected, g.interrupt)
            self.assertIsNone(g.snapshot()["signal"])
            self.assertEqual(g.snapshot()["reason"], "disconnected")

    def test_e2_stop_while_writer_hung_and_callback_stuck(self):
        w, link = _witness()
        held, entered, writer_done = Event(), Event(), Event()
        delayed, unblock, notified = Event(), Event(), Event()
        def hang(op, reply):
            if op == "current":
                entered.set()
                held.wait(3)
        def endpoint(purpose, action, **_):
            if action == "input":
                delayed.set()
                unblock.wait(3)
            if action == "notify":
                notified.set()
            return dict(receipt=action)
        link.mutate = hang
        stop = Stop(w, rpc(endpoint))
        stop.watch("a")
        stop.watch("b", ("a",))
        def blocked():
            try:
                w.call("current")
            except Rejected:
                writer_done.set()
        worker = Thread(target=blocked)
        worker.start()
        try:
            self.assertTrue(entered.wait(1))
            stop.stop("withdraw")
            self.assertTrue(stop.closed and w.closed)
            self.assertTrue(delayed.wait(1) and notified.wait(1))
            self.assertFalse(stop.wait(.01))
            self.assertRaises(Rejected, stop.watch, "late")
            self.assertRaises(Rejected, stop.check)
        finally:
            unblock.set()
            held.set()
            worker.join(1)
        self.assertTrue(writer_done.is_set())
        self.assertTrue(stop.wait())
        meta = stop.snapshot()
        self.assertTrue(meta["confirmed"])
        self.assertEqual(meta["anchor"]["stop_seq"], 1)
        self.assertEqual(meta["affected"], {"a": [], "b": ["a"]})
        self.assertEqual(len(meta["receipts"]), 7)
        self.assertRaises(Rejected, w.call, "reserve")

    def test_e2_recognized_prefix_and_final_seal_are_distinct(self):
        for reason in ("withdraw", "final"):
            w, _ = _witness()
            stop = protected(w)
            held = w.call("reserve")["reservation"]
            receipt = w.call("recognize", reservation=held, ticket_ref="ticket")["receipt"]
            self.assertRaises(Rejected, stop.watch_final, receipt, ())
            stop.watch(receipt)
            stop.stop(reason)
            self.assertTrue(stop.wait())
            state = stop.snapshot()
            self.assertEqual(state["anchor"]["seq"], 1)
            self.assertEqual(state["anchor"]["stop_seq"], 2)
            self.assertIn(receipt, state["affected"])
            self.assertIn("notify", state["receipts"])
            self.assertNotEqual(state["reason"], "final")
            self.assertRaises(Rejected, w.call, "recognize", reservation=held, ticket_ref="another")

    def test_e2_late_withdrawal_upgrades_terminal_seal_only_once(self):
        for problem in ("none", "notify"):
            w, link = _witness()
            calls = []
            def endpoint(purpose, action, **params):
                calls.append(action)
                if action == problem:
                    raise Rejected()
                return dict(receipt=action)
            stop = Stop(w, rpc(endpoint))
            receipt = _terminal(w, stop)
            self.assertRaises(Rejected, stop.watch_final, receipt, ())
            self.assertRaises(Rejected, stop.watch_final, "fabricated", ())
            original_cut = w.anchor
            link.advance(10)
            stop.stop("final")
            self.assertTrue(stop.wait())
            original = stop.snapshot()
            self.assertEqual(original["anchor"], original_cut)
            self.assertFalse(original["affected"])
            self.assertRaises(Rejected, stop.check)
            self.assertNotIn("notify", calls)
            workers = [Thread(target=stop.stop, args=("revoked",)) for _ in range(6)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(1)
            stop.stop("withdraw")
            self.assertEqual(stop.wait(), problem == "none")
            updated = stop.snapshot()
            self.assertEqual(updated["confirmed"], problem == "none")
            self.assertTrue(updated["escalated"])
            self.assertEqual(updated["anchor"], original["anchor"])
            self.assertEqual(len(updated["affected"]), 20)
            self.assertEqual(updated["affected"][receipt], ["ok_held_19"])
            self.assertEqual(sum(op == "stop" for op, _ in link.calls), 0)
            self.assertEqual(calls.count("notify"), 1)
            self.assertEqual(calls.count("invalidate"), 1)

    def test_e2_lost_stop_never_reopens_or_claims_confirmation(self):
        w, link = _witness()
        stop = protected(w)
        self.assertTrue(stop.check())
        link.mutate = lambda op, reply: reply.clear()
        stop.stop("loss")
        self.assertFalse(stop.wait())
        self.assertTrue(w.closed and stop.closed)
        self.assertFalse(stop.snapshot()["confirmed"])
        self.assertIsNone(stop.snapshot()["anchor"])
        self.assertIn("stop", stop.snapshot()["failed"])
        self.assertRaises(Rejected, stop.check)

    def test_e3_heartbeat_start_not_arrival_and_absolute_margin(self):
        f = GuardProvider()
        with f.bind() as g:
            first = g.beat()
            f.site.tick += 250*MS
            def delay(action, _):
                if action == "heartbeat":
                    f.site.tick += 160*MS
            f.mutate = delay
            second = g.beat()
            self.assertEqual(second["heartbeat"], first["heartbeat"] + 250*MS)
            self.assertEqual(second["expires"], second["heartbeat"] + 900*MS)
            f.site.tick = second["expires"] - 1
            self.assertTrue(g.check())
            f.site.tick += 1
            self.assertRaises(Rejected, g.check)
            self.assertRaises(Rejected, g.beat)

    def test_e3_hung_observer_does_not_extend_any_committed_deadline(self):
        f = GuardProvider()
        entered, release, rejected = Event(), Event(), Event()
        with f.bind() as g:
            first = g.beat()
            original = g.snapshot()["active_ref"]
            self.assertEqual(f.site.committed, first)
            w, _ = _witness()
            def control(purpose, action, **params):
                if action == "check":
                    activation = dict(lease=f.site.committed, status="committed",
                                      receipt=f.site.active_ref)
                    return dict(lease=f.site.committed, activation=activation, status="ready",
                                guardian_ref="supervisor", fallback_ref="system", job="job", previous=None)
                return dict(receipt=action)
            gate = Stop(w, rpc(control))
            f.site.tick += 250*MS
            def hang(purpose, action, msg):
                if action == "read":
                    entered.set()
                    release.wait(3)
            def pending():
                try:
                    g.beat()
                except Rejected:
                    rejected.set()
            f.site.mutate = hang
            worker = Thread(target=pending)
            worker.start()
            try:
                self.assertTrue(entered.wait(1))
                self.assertEqual(g.snapshot()["lease"], first)
                self.assertEqual(f.site.committed, first)
                self.assertEqual(f.site.active_ref, original)
                self.assertEqual(f.calls.count("activate"), 1)
                with patch("stop.monotonic_ns", side_effect=f.site.clock):
                    self.assertTrue(gate.check())
                    f.site.tick = first["expires"]
                    self.assertRaises(Rejected, gate.check)
                    self.assertTrue(gate.wait())
                self.assertRaises(Rejected, g.check)
            finally:
                release.set()
                worker.join(1)
            self.assertTrue(rejected.is_set())
            self.assertEqual(f.site.committed, first)
            self.assertEqual(f.calls.count("activate"), 1)

    def test_e3_controller_rejects_prepared_or_unrelated_activation(self):
        for fault in ("prepared", "unrelated"):
            w, _ = _witness()
            def contender(purpose, action, **_):
                if action != "check":
                    return dict(receipt=action)
                now = monotonic_ns()
                lease = dict(domain=w.domain, seq=2, frequency=1000*MS, heartbeat=now,
                             expires=now+900*MS)
                activation = dict(lease=lease, status="committed", receipt="active")
                if fault == "prepared":
                    activation["status"] = "prepared"
                else:
                    activation["lease"] = dict(lease, seq=1)
                return dict(lease=lease, activation=activation, status="ready",
                            guardian_ref="guardian", fallback_ref="fallback", job="job", previous=None)
            stop = Stop(w, rpc(contender))
            self.assertRaises(Rejected, stop.check)
            self.assertTrue(stop.closed and stop.wait())

    def test_e3_management_ticks_reserve_a_full_window_before_wire_limit(self):
        domain = Replay().domain
        now = MAX_INT - 1900*MS
        lease = dict(domain=domain, seq=1, frequency=1000*MS, heartbeat=now,
                     expires=now+900*MS)
        self.assertEqual(guardian.lease_check(lease, domain, now), lease)
        lease["expires"] += 1
        self.assertRaises(Rejected, guardian.lease_check, lease, domain, now)
        self.assertRaises(Rejected, Channel, domain, None)

    def test_e3_queued_stale_late_or_unknown_margin_never_renew(self):
        for fault in ("late", "generation", "sequence", "frequency", "rollback"):
            f = GuardProvider()
            with self.subTest(fault=fault), f.bind() as g:
                first = g.beat()
                f.site.tick += 250*MS
                def spoil(action, result):
                    if action != "heartbeat":
                        return
                    lease = result["lease"]
                    if fault == "late":
                        f.site.tick = first["expires"]
                    elif fault == "generation":
                        lease["domain"]["epoch"] += 1
                    elif fault == "sequence":
                        lease["seq"] -= 1
                    elif fault == "frequency":
                        lease["frequency"] = 1
                    else:
                        f.site.tick = first["heartbeat"] - 1
                f.mutate = spoil
                self.assertRaises(Rejected, g.beat)
                self.assertEqual(g.snapshot()["lease"], first)
                self.assertRaises(Rejected, g.check)


if __name__ == "__main__":
    unittest.main()
