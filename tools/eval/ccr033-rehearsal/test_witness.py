import test_inventory
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from threading import Event, Thread

import budget
from clock import Interval
from wire import Rejected, encode, require, sha
from witness import Witness


class Replay:
    """E-only authority on storage independent from the caller's local anchor."""
    def __init__(self, handler=None):
        self.handler = handler
        self.domain = dict(batch="bat", run="run", epoch=1, startup=1, version=1, device_ref="dev")
        self.utc_ms = 1_800_000_000_000
        self.error_ms = 0
        self.lease_ms = 60_000
        self.tick = 1_000_000
        self.state = None
        self.calls = []
        self.count = 0
        self.occupation = []
        self.mutate = None

    def advance(self, ms):
        require(type(ms) is int and ms >= 0)
        self.tick += ms * 1_000_000
        self.utc_ms += ms

    def counter(self):
        return self.tick

    def stop(self):
        if not self.state["stop_seq"]:
            self.state.update(stop_seq=self.state["seq"] + 1, stopped_at=self.utc_ms - self.error_ms)

    def call(self, req):
        op, params = req["operation"], req["fields"]
        self.calls.append((op, deepcopy(params)))
        request = sha(encode(req))
        result = {}
        if op == "begin":
            require(self.state is None and req["expected"] is None)
            self.state = dict(domain=self.domain.copy(), seq=0, head="0"*64,
                              occupied="0"*64, cleanup="0"*64, stop_seq=0, stopped_at=None)
        if op == "stop":
            self.stop()
        elif op in ("inventory", "dispose"):
            require(self.state["stop_seq"])
        else:
            require(not self.state["stop_seq"])
        if op == "reserve":
            if not self.count:
                self.first_hold = deepcopy(req)
            self.count += 1
            result = {"reservation": f"held_{self.count}"}
            self.occupation.append(dict(request=request, **result))
        elif op == "recognize":
            self.state["seq"] += 1
            if self.state["seq"] == 20:
                self.stop()
            result = {"receipt": f"ok_{params['reservation']}"}
        elif op == "lookup":
            result = {"receipt": f"ok_{params['reservation']}"}
        elif self.handler and params.get("purpose") != "recheck":
            result = self.handler(op, **params)
        if op in ("reserve", "recognize", "dispose"):
            key = dict(reserve="occupied", recognize="head", dispose="cleanup")[op]
            self.state[key] = sha(encode({"prior": self.state[key], "request": request,
                                         "result": result}))
        self.tick += 1
        self.state["floor"] = self.utc_ms - self.error_ms
        stamp = self.tick if self.tick < 2**53 else dict(hi=self.tick >> 32, lo=self.tick & 0xffffffff)
        sample = dict(generation=1, tick=stamp, frequency=1_000_000_000, status="continuous",
                      lower=self.state["floor"], upper=self.utc_ms + self.error_ms, lease_ms=self.lease_ms)
        response = dict(schema="ccr032/1", witness="W1", request=request, authority="independent",
                        channel="stopped" if self.state["stop_seq"] else "live",
                        state=deepcopy(self.state), clock=sample, result=result)
        if self.mutate:
            self.mutate(op, response)
        return response


def session(link=None):
    link = link or Replay()
    witness = Witness(link, counter=link.counter)
    witness.call("begin", launch="fresh")
    return witness, link


def commit(witness, ticket="T1"):
    held = witness.call("reserve", object_ref="obj", kind="S", cleanup="sealed")
    answer = witness.call("recognize", **held, ticket_ref=ticket, parents=[])
    return held, answer


class Continuity(unittest.TestCase):
    def test_verdict_is_an_atomic_seal_even_with_late_or_lost_ack(self):
        for fault in ("live", "absent", "moved", "late", "lost", None):
            w, link = session()
            for i in range(19):
                commit(w, "T"+str(i))
            pending = w.call("reserve", kind="verdict")
            when = link.utc_ms
            def change(op, reply):
                if op != "recognize":
                    return
                if fault == "live":
                    reply.update(channel="live")
                elif fault == "absent":
                    reply["state"].update(stop_seq=0, stopped_at=None)
                elif fault == "moved":
                    reply["state"].update(stopped_at=when+1)
                elif fault == "late":
                    link.advance(10)
                elif fault == "lost":
                    raise OSError()
            link.mutate = change
            def finalize():
                return w.call("recognize", **pending, ticket_ref="final", budget_ms=0,
                              expires=when+10, request=dict(kind="verdict", stage_no=170))
            if fault:
                self.assertRaises(Rejected, finalize)
            else:
                self.assertIn("receipt", finalize())
                self.assertEqual((w.seq, w.anchor["stop_seq"], w.anchor["stopped_at"]),
                                 (20, 21, when))
            self.assertEqual(link.calls[-1][0], "recognize")
            self.assertTrue(w.closed)
            self.assertRaises(Rejected, w.call, "current", purpose="registration")
            self.assertRaises(Rejected, finalize)
            if fault in ("late", "lost"):
                # A second emergency cut sees the newer independent head. A
                # stale caller cannot claim it or extend the original deadline.
                link.advance(10)
                self.assertRaises(Rejected, w.call, "stop", reason="transfer")
                self.assertEqual((link.state["seq"], link.state["stop_seq"],
                                  link.state["stopped_at"]), (20, 21, when))
                self.assertEqual((w.seq, w.anchor["stop_seq"]), (19, 0))

    def test_order_receipt_lookup_and_ticket_once(self):
        w, link = session()
        initial = w.anchor
        held, answer = commit(w)
        self.assertEqual(("current", {"purpose": "recheck", **answer}), link.calls[-1])
        self.assertNotEqual(initial["occupied"], w.anchor["occupied"])
        self.assertNotEqual(initial["head"], w.head)
        first = w.anchor
        self.assertEqual(answer, w.call("lookup", **held, handoff="new"))
        self.assertEqual(first, w.anchor)
        with self.assertRaises(Rejected):
            w.call("recognize", **held, ticket_ref="T2")
        new = w.call("reserve", object_ref="next")
        with self.assertRaises(Rejected):
            w.call("recognize", **new, ticket_ref="T1")
        self.assertEqual(1, w.seq)
        w.call("stop", reason="revoked")
        self.assertEqual(2, w.anchor["stop_seq"])
        self.assertEqual(w.head, first["head"])
        self.assertEqual(link.utc_ms, w.anchor["stopped_at"])
        for op in ("begin", "current", "confirm", "lookup", "reserve", "recognize"):
            with self.assertRaises(Rejected):
                w.call(op, **held)

    def test_external_stop_after_process_exit_cold_cleanup_only(self):
        w, link = session()
        old = w.anchor
        commit(w)
        saved = w.anchor
        with self.assertRaises(Rejected):
            Witness.recover(link, anchor=saved, counter=link.counter)
        link.advance(5)
        link.stop()
        with self.assertRaises(Rejected):
            Witness.recover(link, anchor=old, counter=link.counter)
        cold = Witness.recover(link, anchor=saved, counter=link.counter)
        self.assertTrue(cold.closed)
        self.assertEqual(cold.cleanup_now(), Interval(link.utc_ms, link.utc_ms))
        with self.assertRaises(Rejected):
            cold.now()
        self.assertEqual(link.utc_ms, cold.anchor["stopped_at"])
        with self.assertRaises(Rejected):
            cold.call("current")
        stopped = cold.anchor
        cold.call("dispose", object_ref="obj", receipt="ticket")
        self.assertNotEqual(stopped["cleanup"], cold.anchor["cleanup"])
        with self.assertRaises(Rejected):
            Witness.recover(link, anchor=stopped, counter=link.counter)
        again = Witness.recover(link, anchor=cold.anchor, counter=link.counter)
        self.assertEqual(cold.anchor, again.anchor)

    def test_divergent_state_and_unbound_channel_burn_run(self):
        for path, value in [
            ("authority", "local"), ("request", "old"), ("witness", "W0"),
            ("channel", "unknown"), ("state.domain.device_ref", "other"),
            ("state.domain.epoch", 2), ("state.domain.startup", 2),
            ("state.domain.version", 2), ("state.domain.run", "wrong"),
            ("state.head", "f"*64), ("state.seq", 2), ("state.stop_seq", 2),
            ("state.occupied", "a"*64), ("state.cleanup", "a"*64),
            ("state.floor", 1), ("state.domain.epoch", True),
        ]:
            with self.subTest(path=path):
                def fork(op, msg):
                    parts = path.split(".")
                    for key in parts[:-1]:
                        msg = msg[key]
                    msg[parts[-1]] = value
                w, link = session()
                commit(w)
                link.mutate = fork
                with self.assertRaises(Rejected):
                    w.call("current")
                self.assertTrue(w.closed)
                link.mutate = None
                with self.assertRaises(Rejected):
                    w.call("current")

    def test_lost_ack_and_unreadable_recheck_are_never_retried(self):
        for fail in ("recognize", "current", "stop"):
            with self.subTest(fail=fail):
                def lose(operation, response):
                    if operation == fail:
                        raise OSError("private-failure")
                w, link = session()
                link.mutate = lose
                with self.assertRaises(Rejected) as caught:
                    if fail == "stop":
                        w.call("stop", reason="emergency")
                    else:
                        commit(w)
                self.assertEqual("INCOMPLETE", str(caught.exception))
                self.assertTrue(w.closed)
                link.mutate = None
                seen = len(link.calls)
                for operation in ("current", "recognize", "lookup", "reserve"):
                    with self.assertRaises(Rejected):
                        w.call(operation, reservation="held_1", ticket_ref="T1")
                self.assertEqual(seen, len(link.calls))

    def test_stop_overtakes_inflight_ack_no_publication(self):
        w, link = session()
        barrier, release, outcomes = Event(), Event(), []
        def pause(op, response):
            if op == "recognize":
                barrier.set()
                release.wait(2)
        def work():
            try:
                commit(w)
                outcomes.append("published")
            except Rejected:
                outcomes.append("invalid")
        link.mutate = pause
        worker = Thread(target=work)
        worker.start()
        try:
            self.assertTrue(barrier.wait(1))
            with self.assertRaises(Rejected):
                w.call("stop", reason="withdrawn")  # Unknown head requires quarantine.
            self.assertTrue(worker.is_alive() and w.closed)
            self.assertEqual(link.state["stop_seq"], 2)
        finally:
            release.set()
            worker.join(2)
        self.assertEqual(outcomes, ["invalid"])
        self.assertEqual(w.seq, 0)


class TimeBounds(unittest.TestCase):
    def test_local_64bit_counter_over_104_days_with_strict_wire_limbs(self):
        link = Replay()
        link.tick = (1 << 53) - 2
        w, _ = session(link)
        link.advance(10)
        w.call("current")
        self.assertEqual(w.now().lower, link.utc_ms)
        for bad in (dict(hi=1, lo=0), dict(hi=2**31, lo=0),
                    dict(hi=True, lo=1), dict(hi=2**23, lo=2**32)):
            w, link = session()
            link.mutate = lambda op, packet: packet["clock"].update(tick=bad)
            with self.assertRaises(Rejected):
                w.call("current")

    def test_cross_month_and_first_local_midnight_with_shorter_cutoffs(self):
        def ms(month, day, hour):
            return int(datetime(2024, month, day, hour, tzinfo=timezone.utc).timestamp()) * 1000
        first = ms(1, 31, 15)  # Shanghai Jan 31 at 23:00. Leap February.
        local = ms(2, 29, 16)
        self.assertEqual(local, budget.deadline(first, "Asia/Shanghai"))
        self.assertEqual(ms(3, 1, 0), budget.deadline(first, "UTC"))
        self.assertEqual(local, budget.deadline(first, "Asia/Shanghai", local+1, local+2))
        self.assertEqual(local-5, budget.deadline(first, "Asia/Shanghai", local-5, local-2))
        Interval(first, local-1).check(first, local)
        for window in (Interval(first-1, first), Interval(local-1, local), Interval(local, local)):
            with self.assertRaises(Rejected):
                window.check(first, local)
        self.assertEqual(86_400_100, budget.cleanup_deadline(Interval(100, 107)))
        self.assertEqual(101, budget.cleanup_deadline(Interval(100, 107), 101))

    def test_error_bounds_and_counter_advancement(self):
        link = Replay()
        link.error_ms = 2
        w, _ = session(link)
        start = link.utc_ms
        self.assertEqual(Interval(start-2, start+2), w.now())
        link.tick += 1_000_001
        self.assertEqual(Interval(start-1, start+4), w.now())
        link.tick -= 1
        with self.assertRaises(Rejected):
            w.now()
        self.assertTrue(w.closed)

    def test_clock_faults_latch_closed(self):
        for change in (dict(generation=2), dict(frequency=0), dict(status="sleep"),
                       dict(status="frozen"), dict(tick=1_000_001)):
            with self.subTest(change=change):
                w, link = session()
                link.mutate = lambda op, response: response["clock"].update(change)
                with self.assertRaises(Rejected):
                    w.call("current")
                self.assertTrue(w.closed)
        for shift in (-2, -1, 100):
            w, link = session()
            link.advance(1)
            link.utc_ms += shift
            with self.assertRaises(Rejected):
                w.call("current")
            self.assertTrue(w.closed)
        w, link = session()
        link.advance(60_000)
        with self.assertRaises(Rejected):
            w.now()
        self.assertTrue(w.closed)

    def test_stale_lease_cannot_be_refreshed_or_used_to_publish(self):
        w, link = session()
        link.advance(link.lease_ms)
        with self.assertRaises(Rejected):
            w.call("reserve", object_ref="late")
        self.assertTrue(w.closed)
        self.assertEqual(len(link.calls), 1)
        w.call("stop", reason="expired")
        self.assertTrue(w.closed and w.anchor["stop_seq"])

        w, link = session()
        link.mutate = lambda op, response: link.advance(link.lease_ms)
        with self.assertRaises(Rejected):
            w.call("current")
        self.assertTrue(w.closed)

    def test_repeated_sub_ms_stalls_and_ambiguous_recheck(self):
        w, link = session()
        link.tick += 500_000
        w.call("current")
        link.tick += 500_000
        with self.assertRaises(Rejected):
            w.call("current")
        self.assertTrue(w.closed)

        w, link = session()
        def deny_recheck(op, response):
            if op == "current":
                response["result"] = {"stopped": True}
        link.mutate = deny_recheck
        with self.assertRaises(Rejected):
            commit(w)
        self.assertTrue(w.closed)

    def test_strict_release_boundaries_and_wait_at_both_gates(self):
        for stage, overhead in (("A17", 501), ("A19", 220)):
            with self.subTest(stage=stage):
                link = Replay()
                link.error_ms = 3
                w, _ = session(link)
                caps = list(range(1, 81))
                total = sum(caps) + overhead
                params = dict(not_before=link.utc_ms-3, caps_ms=caps, overhead_ms=overhead)
                needed = link.utc_ms + 3 + total
                for difference in (-1, 0):
                    with self.assertRaises(Rejected):
                        budget.check_release(stage, w.now(), deadlines=[needed+99, needed+difference],
                                             **params)
                ends = [needed+10, needed+1]
                self.assertEqual(total, budget.check_release(stage, w.now(), deadlines=ends, **params))
                link.advance(1)
                with self.assertRaises(Rejected):
                    budget.check_release(stage, w.now(), deadlines=ends, **params)
                for invalid in (caps[:-1], caps + [3], caps[:79] + [True], caps[:79] + [0]):
                    with self.assertRaises(Rejected):
                        budget.check_release(stage, w.now(), deadlines=[needed+9],
                                             **(params | {"caps_ms": invalid}))
