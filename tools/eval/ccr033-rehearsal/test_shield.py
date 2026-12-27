import test_inventory
import unittest
from threading import Event, Thread

from cutover import assess
from shield import Shield
from stop import Channel
from test_witness import Replay
from wire import Rejected, require

MS = 1_000_000


def point(tick, error=0):
    return {"lower": tick - error, "upper": tick + error}


class Facility:
    """E-only desktop gate, observer and OS interlock behind three native channels."""
    def __init__(self):
        self.tick = 5000 * MS
        self.clock = lambda: self.tick
        self.calls, self.reasons = [], []
        self.front = None
        self.mutate = None
        self.isolated = Event()
        self.cut = Event()
        self.sequence = 0
        self.active_ref = self.committed = None
        self.prepared, self.proofs, self.visible = {}, {}, {}
        self.enforced = {}

    def bind(self, domain, job="job", desktop="desk", windows=("left", "right"),
             stop=None, counter=None):
        from test_guardian import rpc
        if counter:
            self.clock = counter
        self.domain, self.job = domain, job
        self.control = Channel(domain, rpc(self.control_reply))
        return Shield(domain, rpc(self.answer), rpc(self.answer), rpc(self.answer),
                      desktop=desktop, job=job, windows=windows,
                      stop=stop or self.reasons.append, counter=self.clock)

    def lease(self):
        self.sequence += 1
        return dict(domain=self.domain, seq=self.sequence, frequency=1000 * MS,
                    heartbeat=self.tick, expires=self.tick + 900 * MS)

    def control_reply(self, purpose, action, job, **params):
        require(purpose == "guard" and action == "activate" and job == self.job)
        return self.activate(**params)

    def activate(self, lease, approval, previous_deadline, proof, previous=None):
        self.calls.append(("guard", "activate"))
        require(not self.cut.is_set() and self.clock() < min(previous_deadline, lease["expires"]))
        if self.committed:
            require(previous is None and previous_deadline == self.committed["expires"] and
                    lease["seq"] == self.committed["seq"] + 1)
        else:
            require(lease["seq"] == (previous["lease"]["seq"] + 1 if previous else 1))
        require(proof == self.proofs and len(proof) == 3)
        for party in ("shield", "fallback"):
            require(self.prepared[party] == (lease, previous_deadline, approval, self.active_ref))
        self.committed = lease.copy()
        self.enforced = dict.fromkeys(("fallback", "shield", "observer"), lease["expires"])
        self.active_ref = "activated_" + str(lease["seq"])
        self.proofs.clear()
        self.prepared.clear()
        msg = dict(lease=lease, status="committed", receipt=self.active_ref)
        if self.mutate:
            self.mutate("guard", "activate", msg)
        return msg

    def renew(self, gate, lease=None):
        previous = self.committed["expires"] if self.committed else self.tick + 800*MS
        return gate.renew(lease or self.lease(), authority=self.control,
                          approval="permit", previous_deadline=previous)

    def answer(self, purpose, action, desktop, job, windows, **params):
        self.calls.append((purpose, action))
        msg = dict(receipt="R" + str(len(self.calls)), agent=purpose + "_agent",
                   desktop=desktop, job=job)
        lease = params.get("lease")
        if lease:
            require(params["active_ref"] == self.active_ref)
        if purpose == "observer":
            msg.update(frequency=lease["frequency"], sequence=lease["seq"], source="compositor",
                       routing="dispatch", coverage="entire_job")
            if action == "read":
                if params["phase"] == "prepare":
                    require(params["system_ref"] == self.proofs["system_ref"] and
                            params["shield_ref"] == self.proofs["shield_ref"])
                    self.proofs["observation_ref"] = msg["receipt"]
                else:
                    require(lease == self.committed)
                msg.update(phase=params["phase"], sampled=self.clock(), expires=lease["expires"], surfaces=[
                    dict(marker=w, owner=job, display="foreground" if w == self.front else "covered",
                         input="routed" if w == self.front else "blocked") for w in windows])
                if self.front:
                    self.visible[self.front] = msg["sampled"]
            else:
                require(action == "audit")
                h = lease["heartbeat"]
                t = self.clock()
                cut = point(t) if params["kind"] == "explicit" else None
                msg.update(heartbeat=point(h), explicit=cut, pending=0, tree_closed=point(t), sampled=t,
                           surfaces=[dict(marker=w, last_visible=point(self.visible.get(w, h)),
                                          display_off=point(min(t, h+940*MS)),
                                          input_off=point(min(t, h+930*MS)),
                                          later_display=0, later_input=0) for w in windows])
        elif action == "prepare":
            require(not self.cut.is_set())
            old = self.committed["expires"] if self.committed else params["previous_deadline"]
            self.prepared[purpose] = (lease, old, params["approval"], self.active_ref)
            self.proofs["shield_ref" if purpose == "shield" else "system_ref"] = msg["receipt"]
            msg.update(status="pending", enforced_until=old, expires=lease["expires"], margin_ns=50*MS,
                       interlock="desktop" if purpose == "shield" else "system",
                       watch="loss_deadline_new_windows")
        elif action == "show":
            require(not self.cut.is_set() and lease == self.committed and self.clock() < lease["expires"])
            self.front = params["marker"]
            msg.update(marker=self.front, expires=lease["expires"])
        elif action == "finish":
            require(self.isolated.is_set())
            msg.update(tree="retired")
        else:
            require(action in ("input", "shield", "isolate"))
            self.cut.set()
            if action == "isolate":
                self.isolated.set()
            self.front = None
            msg.update(action=action)
        if self.mutate:
            self.mutate(purpose, action, msg)
        return msg


def ready(window="left"):
    facility = Facility()
    gate = facility.bind(Replay().domain)
    facility.renew(gate)
    if window:
        gate.show(window)
    return gate, facility


def seal(gate, code="lease"):
    gate.input(code)
    gate.shield(code)
    gate.fallback(code)


class Admission(unittest.TestCase):
    def test_first_renewal_cannot_reset_or_outlive_the_handover(self):
        for change in ("reset", "skipped", "deadline", "stale", "same_job", "other_domain"):
            with self.subTest(change=change):
                site = Facility()
                gate = site.bind(Replay().domain)
                old = site.lease()
                previous = dict(job="retired", receipt="cleared", activation="prior", lease=old)
                site.tick += 250*MS
                lease = site.lease()
                deadline = old["expires"]
                if change == "reset":
                    lease["seq"] = 1
                if change == "skipped":
                    lease["seq"] += 1
                if change == "deadline":
                    deadline += 1
                if change == "stale":
                    site.tick = deadline
                if change == "same_job":
                    previous["job"] = site.job
                if change == "other_domain":
                    old["domain"] = dict(old["domain"], run="different")
                with self.assertRaises(Rejected):
                    gate.renew(lease, authority=site.control, approval="permit",
                               previous_deadline=deadline, previous=previous)
                self.assertTrue(site.isolated.wait(1))
                self.assertIsNone(site.committed)
                self.assertNotIn(("guard", "activate"), site.calls)
                self.assertRaises(Rejected, gate.show, "left")

    def test_real_marker_checked_before_and_after_each_foreground_change(self):
        gate, env = ready(None)
        self.assertEqual(env.front, None)
        for marker in ("left", "right", "left"):
            self.assertEqual(gate.show(marker)["foreground"], marker)
            self.assertEqual(env.calls[-3:], [("observer", "read"), ("shield", "show"),
                                              ("observer", "read")])
            self.assertEqual(gate.check(marker)["foreground"], marker)
            env.tick += 250 * MS
            self.assertTrue(env.renew(gate))
        self.assertEqual(env.calls.count(("fallback", "prepare")), 4)

    def test_pending_observation_never_extends_independent_interlocks(self):
        gate, env = ready()
        old = env.committed
        env.tick += 250*MS
        waiting, release, denied = Event(), Event(), Event()
        def hang(purpose, action, msg):
            if action == "read":
                waiting.set()
                release.wait(2)
        env.mutate = hang
        def renew():
            try:
                env.renew(gate)
            except Rejected:
                denied.set()
        worker = Thread(target=renew)
        worker.start()
        try:
            self.assertTrue(waiting.wait(1))
            self.assertEqual(set(env.prepared), {"fallback", "shield"})
            for candidate, previous, approval, ref in env.prepared.values():
                self.assertEqual(candidate["expires"], old["heartbeat"] + 1150*MS)
                self.assertEqual(previous, old["heartbeat"] + 900*MS)
                self.assertEqual(ref, env.active_ref)
            # Simulate a stalled supervisor beyond the hard 1s bound. No
            # compensating cancellation can arrive in this interval.
            env.tick = old["heartbeat"] + 1001*MS
            self.assertFalse(env.cut.is_set())
            self.assertEqual(set(env.enforced), {"shield", "fallback", "observer"})
            self.assertTrue(all(expiry < env.tick for expiry in env.enforced.values()))
            self.assertEqual(env.calls.count(("guard", "activate")), 1)
        finally:
            release.set()
            worker.join(2)
        self.assertTrue(denied.is_set())
        self.assertTrue(env.isolated.wait(1))
        self.assertEqual(env.committed, old)
        self.assertEqual(env.calls.count(("guard", "activate")), 1)

    def test_pending_or_mismatched_activation_never_grants_a_projection(self):
        for phase, damage in [("prepare", dict(enforced_until=5900*MS)),
                              ("prepare", dict(status="committed")),
                              ("activate", dict(status="pending")),
                              ("activate", dict(lease={}))]:
            with self.subTest(phase=phase, damage=damage):
                env = Facility()
                gate = env.bind(Replay().domain)
                env.mutate = lambda p, a, msg: msg.update(damage) if a == phase else None
                with self.assertRaises(Rejected):
                    env.renew(gate)
                with self.assertRaises(Rejected):
                    gate.show("left")
                self.assertTrue(env.isolated.wait(1))
                if phase == "prepare":
                    self.assertFalse(env.enforced)
                    self.assertNotIn(("guard", "activate"), env.calls)

    def test_no_projection_if_any_precondition_missing(self):
        def damage(name, answer):
            if name == "observer_lost":
                raise OSError("sensitive")
            if name == "input":
                answer["surfaces"][1]["input"] = "routed"
            elif name == "unknown":
                answer["surfaces"][0]["marker"] = "new"
            elif name == "job":
                answer["surfaces"][0]["owner"] = "other"
            elif name == "not_ready":
                answer["surfaces"].pop()
            else:
                answer.update({name: "wrong"})
        for fault in ("observer_lost", "desktop", "source", "input", "unknown", "job",
                      "agent", "coverage", "routing", "frequency", "expires", "not_ready"):
            with self.subTest(fault=fault):
                gate, env = ready(None)
                env.mutate = lambda purpose, action, msg: (
                    damage(fault, msg) if action == "read" else None)
                with self.assertRaises(Rejected):
                    gate.show("left")
                self.assertNotIn(("shield", "show"), env.calls)
                self.assertTrue(env.isolated.wait(1))
                self.assertEqual(env.reasons, ["surface"])

    def test_missing_interlock_or_unproved_margin_never_opens(self):
        for endpoint, bad in (("shield", dict(interlock="pending")),
                              ("shield", dict(margin_ns=0)),
                              ("fallback", dict(margin_ns=101*MS)),
                              ("fallback", dict(watch="process_exit")),
                              ("fallback", dict(agent="shield_agent"))):
            with self.subTest(endpoint=endpoint, bad=bad):
                env = Facility()
                env.mutate = lambda p, a, msg: msg.update(bad) if p == endpoint and a == "prepare" else None
                gate = env.bind(Replay().domain)
                with self.assertRaises(Rejected):
                    env.renew(gate)
                self.assertNotIn(("shield", "show"), env.calls)
                self.assertIsNone(env.front)

    def test_post_open_evidence_must_be_live_and_complete(self):
        gate, env = ready(None)
        def fake_dom(purpose, action, msg):
            if action == "read" and env.front:
                msg.update(source="dom")
        env.mutate = fake_dom
        with self.assertRaises(Rejected):
            gate.show("left")
        self.assertTrue(env.isolated.wait(1))
        self.assertIsNone(env.front)
        with self.assertRaises(Rejected):
            gate.check("left")

    def test_expiry_queue_and_replayed_heartbeat_cannot_revive(self):
        for variant in ("expired", "late", "repeat", "rollback", "foreign"):
            with self.subTest(variant=variant):
                gate, env = ready()
                env.tick += {"expired": 900, "rollback": -1}.get(variant, 250)*MS
                new = env.lease()
                if variant == "repeat":
                    new["seq"] -= 1
                if variant == "foreign":
                    new["domain"] = new["domain"] | {"startup": 7}
                if variant == "late":
                    def delay(purpose, action, message):
                        if action == "prepare" and purpose == "shield":
                            env.tick += 700*MS
                    env.mutate = delay
                with self.assertRaises(Rejected):
                    env.renew(gate, new)
                self.assertTrue(env.isolated.wait(1))
                env.tick += 1
                with self.assertRaises(Rejected):
                    env.renew(gate)


class ObservedCut(unittest.TestCase):
    def test_per_cut_classification(self):
        gate, env = ready()
        h = env.tick
        env.tick += 1700*MS
        seal(gate)
        for delta, expected in ((998, "PASS"), (1003, "FAIL"),
                                (1000, "NOT_EXECUTED"), (None, "NOT_EXECUTED")):
            def measure(p, a, msg):
                if a == "audit":
                    msg["heartbeat"] = point(h, MS)
                    msg["surfaces"][1]["input_off"] = (
                        None if delta is None else point(h+delta*MS, MS))
            env.mutate = measure
            report = gate.audit()
            self.assertEqual(report["timing"], expected)
            if expected == "PASS":
                self.assertEqual(report["worst_ticks"], 1000*MS)
            elif expected == "FAIL":
                self.assertEqual(report["best_ticks"], 1001*MS)
            self.assertEqual(report["tree_closed"], point(env.tick))
        # Violation beats an unrelated missing endpoint. No averaging.
        self.assertEqual(assess(point(15), [point(116)], [None], frequency=100)["timing"], "FAIL")
        self.assertEqual(assess(point(15), [point(17)], [point(16)], frequency=100,
                                explicit=point(16))["timing"], "FAIL")

    def test_cannot_reuse_observer_lost_or_late_window_task(self):
        for variant in ("unknown_visible", "reappeared", "input", "dirty", "tree", "missing"):
            with self.subTest(variant=variant):
                gate, env = ready()
                seal(gate)
                def late(p, a, msg):
                    if a == "audit":
                        row = msg["surfaces"][0]
                        if variant == "unknown_visible":
                            msg["surfaces"].append(row | dict(marker="late"))
                        elif variant == "reappeared":
                            row["later_display"] += 1
                        elif variant == "input":
                            row["later_input"] += 1
                        elif variant == "dirty":
                            msg["pending"] = 1
                        elif variant == "tree":
                            msg["tree_closed"] = None
                        else:
                            msg["surfaces"].pop()
                env.mutate = late
                with self.assertRaises(Rejected):
                    gate.finish()
                self.assertNotIn(("fallback", "finish"), env.calls)
                env.mutate = None
                with self.assertRaises(Rejected):
                    gate.finish()
                with self.assertRaises(Rejected):
                    gate.show("right")

    def test_observer_loss_uses_other_lane_while_shield_is_hung(self):
        gate, env = ready()
        waiting, release = Event(), Event()
        def hang(purpose, action, msg):
            if action == "read":
                raise OSError("observer")
            if action == "shield":
                waiting.set()
                release.wait(2)
        env.mutate = hang
        try:
            with self.assertRaises(Rejected):
                gate.check("left")
            self.assertTrue(waiting.wait(1) and env.isolated.wait(1))
            self.assertEqual(env.reasons, ["surface"])
            with self.assertRaises(Rejected):
                gate.finish()
        finally:
            release.set()

    def test_hung_desktop_agent_cannot_delay_isolation_or_reopen(self):
        gate, env = ready()
        waiting, release, refused = Event(), Event(), Event()
        def pause(p, a, msg):
            if a == "show":
                waiting.set()
                release.wait(2)
        env.mutate = pause
        def work():
            try:
                gate.show("right")
            except Rejected:
                refused.set()
        worker = Thread(target=work)
        worker.start()
        try:
            self.assertTrue(waiting.wait(1))
            seal(gate)
            self.assertTrue(worker.is_alive() and env.isolated.is_set())
            with self.assertRaises(Rejected):
                gate.finish()
            self.assertNotIn(("fallback", "finish"), env.calls)
        finally:
            release.set()
            worker.join(2)
        self.assertTrue(refused.is_set())
        self.assertIsNone(env.front)
        with self.assertRaises(Rejected):
            env.renew(gate)

    def test_revocation_does_not_receive_a_silence_grace_period(self):
        gate, env = ready()
        trigger = env.tick
        env.tick += 1
        seal(gate, "withdraw")
        env.mutate = lambda p, a, msg: msg.update(explicit=point(trigger)) if a == "audit" else None
        report = gate.audit()
        self.assertEqual(report["timing"], "FAIL")
        self.assertEqual(report["best_ticks"], 1)
        env.mutate = lambda p, a, msg: msg.update(explicit=None) if a == "audit" else None
        with self.assertRaises(Rejected):
            gate.audit()

    def test_observed_foreground_must_survive_into_the_final_evidence(self):
        for fault in ("missing", "superseded", "early_tree", "early_input"):
            with self.subTest(fault=fault):
                gate, env = ready()
                env.tick += 10*MS
                gate.check("left")
                seen = env.tick
                env.tick += 10*MS
                gate.show("right")
                env.tick += 10*MS
                seal(gate, "handover")
                def stale(purpose, action, msg):
                    if action == "audit":
                        if fault == "early_tree":
                            msg["tree_closed"] = point(seen)
                        elif fault == "early_input":
                            msg["surfaces"][0]["input_off"] = point(seen-1)
                        else:
                            msg["surfaces"][0]["last_visible"] = (
                                None if fault == "missing" else point(seen-1))
                env.mutate = stale
                report = gate.audit()
                self.assertFalse(report["complete"])
                self.assertEqual(report["timing"], "NOT_EXECUTED")
                with self.assertRaises(Rejected):
                    gate.finish()
                self.assertNotIn(("shield", "finish"), env.calls)

    def test_no_release_without_clean_proof_and_no_late_resurrection(self):
        gate, env = ready()
        gate.input("handover")
        with self.assertRaises(Rejected):
            gate.finish()
        seal(gate, "handover")
        self.assertEqual(set(gate.finish()), {"receipt", "observation_ref", "system_ref"})
        self.assertEqual(env.calls[-1], ("fallback", "finish"))
        with self.assertRaises(Rejected):
            gate.finish()
        with self.assertRaises(Rejected):
            gate.show("left")
