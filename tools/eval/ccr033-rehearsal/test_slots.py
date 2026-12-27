"""Synthetic organization, Job, clock and Win32 pipe replay. No device calls."""
import test_inventory

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import handoff
import judge
import slots
from pipe import DONE, READY
from test_authority import _peer
from test_browser import Supervisor
from test_commit import transmit
from test_freeze import through_timing
from test_peer import Replay, registration, request
from test_views import grouping
from wire import Rejected, decode, encode, frame, require, sha, unframe


def _registration(kind, role, pid, launch):
    old = registration(subject="person"+role, role=role, desktop=None if kind=="judge" else "desk",
                       kind=kind, action="answer")
    e = replace(old, client=replace(old.client, pid=pid), launch=launch, current=lambda:e,
                claim=lambda: (old.claim(), e)[1])
    return e


class _Pipe(Replay):
    """Capture actual controller writes, including the length-prefixed projection."""
    def __init__(self, system, entry, content):
        super().__init__(entry, content)
        self.system = system

    def GetOverlappedResult(self, h, ref, count, wait):
        value = super().GetOverlappedResult(h, ref, count, wait)
        # HELLO, the control header, the descriptor and earlier chunks cannot
        # establish the end of a submission. Only the final payload read can.
        if (self.e.kind == "attempt" and self.output == [READY] and
                not self.input and self.system.arrival is not None):
            link = self.system.link
            target = self.system.arrival
            require(link.tick <= target)
            origin = self.system.c.w._origin
            link.utc_ms = origin.utc.lower + (target-origin.tick)//1_000_000
            link.tick = target
            self.system.arrival = None
            self.system.after_read = target
        return value

    def WriteFile(self, h, data, n, count, ref):
        raw = data.raw
        if raw == READY or self.e.kind == "attempt":
            return super().WriteFile(h, data, n, count, ref)
        self.output.append(raw)
        self.count = n
        if raw != DONE and len(self.output) == 3:
            if self.e.kind == "judge":
                metadata = unframe(self.output[1])
                require(metadata["sha256"] == sha(raw[4:]))
                self.input = frame(self.system.judge(raw))
            else:
                meta = unframe(self.output[1])
                require(meta["seq"] == 1 and meta["payload_ref"] == sha(raw[4:]))
                ack = self.system.accept(self.e, meta, raw)
                self.input = frame(dict(status="OK", receipt=ack, next=None))
        return True


class SimulatedOffice:
    def __init__(self, c):
        self.c, self.link = c, c.w._transport
        self.parent, self.link.handler = self.link.handler, self
        self.displays, self.clients = {}, []
        self.change = self.child = self.arrival = None
        self.aliases = {}
        self.index = None

    def __call__(self, op, **kw):
        purpose = kw.get("purpose")
        if op == "current" and purpose == "timed_window":
            request = kw["request"]
            command = request["command"]
            if command == "start":
                self.monitor = slots.TimedWindow(self.browser, **{
                    k:request[k] for k in ("hold", "connection", "session")})
                self.launched = self.link.tick
                self.outputs, self.times = [], []
                self.bench.plan["task"] = request["hold"]
            out = self.monitor.handle(request)
            if command == "start":
                self.windows = out["result"]
            if command == "focus":
                self.focused = out["result"]["activation"]
            if command == "finish":
                out["result"]["receipt"] += str(self.slot)
            return out
        if op == "current" and purpose == "slot_display":
            key = kw["session"]
            if key not in self.displays:
                items = self.link.custody.files.files
                start = next(p["event"]["id"] for action,p in reversed(self.link.calls)
                             if p.get("purpose")=="slot_event" and p["event"]["kind"]=="start")
                held = next(p for action,p in reversed(self.link.calls) if p.get("purpose")=="timed_slot")
                tick = decode(items[start+".obj"]["data"])["payload"]["start_tick"]
                require(tick < self.launched-self.c.w._origin.tick <= self.times[0]["tick"])
                binding = dict(session=key, start_tick=tick, slot=self.slot,
                               hold=self.monitor.bound["hold"], release=held["release"],
                               assignment=self.windows["assignment"], grant=held["assignment"],
                               view=self.view, build=self.bench.plan["trees"][self.arm], windows=self.outputs)
                self.displays[key] = dict(binding=binding, first=self.times, receipt="shown"+str(self.slot))
            return self.displays[key]
        if op == "current" and purpose == "slot_index":
            if self.index is None:
                self.index = next({k:v for k,v in p.items() if k!="purpose"}
                    for action,p in reversed(self.link.calls) if action=="reserve" and p.get("purpose")=="slot_index")
                events = [p["event"] for action,p in self.link.calls if p.get("purpose")=="slot_event"]
                require([r["seq"] for r in events] == list(range(1,self.index["count"]+1)))
                require(self.index["head"] == sha(encode(events[-1])))
            return self.index
        return self.parent(op, **kw)

    def accept(self, entry, meta, framed):
        raw = framed[4:]
        data = unframe(framed, business=True)
        if entry.kind == "renderer":
            self.view = meta["view_ref"]
        else:
            require(meta["view_ref"] != self.view and set(data)=={"sources","prompt","field_spec"})
            self.view = meta["view_ref"]
            self.form = data
        self.trace.append(entry.kind)
        if self.change:
            raw = self.change(entry.kind, raw)
        digest = sha(raw)
        window = self.windows["windows"][len(self.outputs)]
        ack = "observed"+entry.launch
        self.outputs.append(dict(**window, activation=self.focused, receipt=ack, sha256=digest))
        self.times.append(dict(launch=entry.launch, observation="first"+entry.launch,
                               tick=self.link.tick-self.c.w._origin.tick, sha256=digest))
        return ack

    def judge(self, raw):
        self.trace.append("judge")
        if self.child is not None:
            return self.child(raw)
        return judge.decide(raw)

    def issue(self, kind, hold):
        require(self.monitor.bound["hold"] == hold)
        if kind == "judge":
            e = _registration(kind, "CONTROL", 999, kind+str(len(self.clients)))
            self.bench.env.jobs.role = e.client
        else:
            window = self.windows["windows"][0 if kind == "renderer" else 1]
            e = _registration(kind, self.role, window["owner"], window["launch"])
        delayed = kind == "attempt" and self.arrival is not None
        if delayed:
            self.after_read = self.checked_at = None

            def current():
                if self.after_read is not None:
                    require(self.link.tick == self.after_read)
                    self.link.advance(1)  # The mandatory post-read check takes 1 ms.
                    self.checked_at = self.link.tick
                    self.after_read = None
                return e
            e = replace(e, current=current)
        api = _Pipe(self, e, request(e, self.body if kind=="attempt" else None))
        if delayed:
            api.chunk = 31
        self.clients.append(api)
        self.active = api
        return e

    @contextmanager
    def _slot_peer(self):
        runtime = getattr(self.c._records, "_managed", None)
        if runtime is None:
            with _peer(self.role, action="answer", desktop="desk") as peer:
                yield peer
            return
        e = registration(role=self.role, subject="person"+self.role, action="answer", desktop="desk")
        api = Replay(e, request(e))
        with patch.object(handoff, "Native", return_value=api), runtime.slot(e) as peer:
            yield peer
        require(not api.owned)

    @contextmanager
    def run(self, runner, slot, *, mutate=None, role=None):
        row = runner.rules._slots[slot-1]
        self.role, self.arm = role or row["reader"], row["arm"]
        self.trace, self.slot = [], slot
        bench = self.bench = Supervisor()
        bench.plan.update(slot=slots._grant(self.c._records,runner.rules,slot)["scope"],
                          owner="person"+self.role)
        prefix = f"_{slot}"
        for window in bench.plan["windows"]:
            window["launch"] += prefix
            window["tempRef"] += prefix
        bench.plan["windows"][0]["arm"] = self.arm
        original = bench.env.jobs.issue
        def issue(launch):
            role = "judge" if launch.startswith("judge") else launch.split("_")[0]
            child = replace(original(launch), role=role, current=lambda:child)
            return child
        bench.env.jobs.issue = issue
        if mutate:
            mutate(bench)
        with bench.run() as self.browser, self._slot_peer() as peer:
            with patch.object(handoff, "Native", side_effect=lambda:self.active):
                runner.open(peer)
                require(self.trace == ["renderer","answer"])
                answer = deepcopy(runner.rules.task(slot)[1]["alternatives"][0])
                self.aliases = {v:k for k,v in runner._mapping.items()}
                for positions in answer.values():
                    if type(positions) is list:
                        for pos in positions:
                            pos["source"] = self.aliases[pos["source"],pos["version"]]
                            if pos["version"] is not None:
                                pos["version"] = "document"
                yield answer

    def submit(self, runner, answer, *, seq=None, view=None, raw=None, delay=5):
        self.link.advance(delay)
        self.body = raw or encode(dict(view=view or self.view,
            seq=seq if seq is not None else len(runner._current["attempts"])+1, answer=answer))
        return runner.receive()


def wrong(answer):
    response = deepcopy(answer)
    response["evidence"][0]["end"] -= 1
    return response


def _browser(simulation, answer):
    import json
    import os
    env = os.environ.copy()
    shell = Path(env["LOCALAPPDATA"])/"ms-playwright/chromium_headless_shell-1228/chrome-headless-shell-win64/chrome-headless-shell.exe"
    env.setdefault("QA_CHROMIUM", str(shell))
    if not env.get("NODE_PATH"):
        root = subprocess.check_output(["npm.cmd","root","-g"],text=True,env=env).strip()
        env["NODE_PATH"] = str(Path(root)/"@playwright/cli/node_modules")
    task = dict(data=simulation.form, answers=[wrong(answer), answer], view=simulation.view)
    completed = subprocess.run(["node","test_timed.cjs","--synthetic"], env=env,
         cwd=Path(__file__).parent, input=json.dumps([task],ensure_ascii=False).encode(),
         timeout=120,capture_output=True,check=True)
    [messages] = json.loads(completed.stdout)
    require(len(messages)==2)
    return messages


def collect(c, office, s, *, action=None):
    simulation = SimulatedOffice(c)
    runtime = getattr(c._records, "_managed", None)
    runner = runtime.timed(simulation.issue) if runtime is not None else slots.Slots(c, simulation.issue)
    for slot in range(1,81):
        with simulation.run(runner, slot) as answer:
            if action:
                action(slot, simulation, runner, answer)
            else:
                if slot == 1:
                    first, second = _browser(simulation, answer)
                    require(simulation.submit(runner, None, raw=encode(first)) == "continue")
                    require(simulation.submit(runner, None, raw=encode(second)) == "locked")
                else:
                    require(simulation.submit(runner, answer, delay=10 if simulation.arm=="baseline" else 5)
                            == "locked")
        require(not any(client.owned for client in simulation.clients))
    return runner.collect()


def through_slots():
    c, office, s = through_timing()
    transmit(c, office, "timing_collected", collect(c,office,s), group=grouping(s), role="V")
    return c, office, s


def _child(raw):
    # Real isolated interpreter. No OS management account, Windows session,
    # registration, inherited handles or installed package is exercised here.
    import shutil
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        for module in ("judge", "handoff", "pipe", "win_api", "win_peer", "wire"):
            src = (test_inventory.PREV if module=="wire" else test_inventory.HERE)/(module+".py")
            shutil.copyfile(src, Path(d)/src.name)
        code = ("import sys;sys.path.append(sys.argv[1]);from judge import decide;"
                "from wire import encode;sys.stdout.buffer.write(encode(decide(sys.stdin.buffer.read())))")
        result = subprocess.run([sys.executable,"-I","-B","-S","-c",code,d], input=raw,
                                capture_output=True, check=True, timeout=10)
        return decode(result.stdout)


class TimingTests(unittest.TestCase):
    def test_e1_e2_e3_eighty_slots_real_collection_boundaries_and_reopen(self):
        observed = set()

        def exercise(n, office, runner, answer):
            observed.add(office.form["field_spec"]["kind"])
            submit = office.submit
            if n == 1:
                self.assertFalse(runner.poll())
                self.assertEqual(submit(runner, answer, raw=b'{"view":1,"view":2}'), "invalid")
                self.assertEqual(submit(runner, answer, view="old"), "invalid")
                self.assertEqual(submit(runner, answer, seq=2), "invalid")
                self.assertEqual(submit(runner, dict(answer, extra=[])), "invalid")
                self.assertEqual(submit(runner, dict(answer, evidence=[])), "invalid")
                self.assertEqual(office.trace, ["renderer","answer"])
                office.child = _child
                first, second = _browser(office, answer)
                self.assertEqual(submit(runner, None, raw=encode(first)), "continue")
                self.assertEqual(office.trace[-1], "judge")
                self.assertEqual(submit(runner, None, raw=encode(second)), "locked")
                office.child = None
            elif n in (2,3):
                # Move the independent counter at the final byte. Controller
                # work and judgment complete after the limit in both cases.
                row = runner._current
                for _ in range(4):
                    office.link.advance(44_999)
                    runner.c.active()
                office.arrival = (runner.c.w._origin.tick + row["start_tick"] +
                                  row["cap_ms"]*1_000_000 + (n-2))
                target = office.arrival
                self.assertEqual(submit(runner, answer, delay=0), "locked")
                self.assertEqual(office.checked_at, target + 1_000_000)
                self.assertEqual(row["end_tick"], target - runner.c.w._origin.tick)
                self.assertEqual("judge" in office.trace, n==2)
            elif n==4:
                self.assertEqual(submit(runner, None), "locked")
            elif n==5:
                self.assertEqual(submit(runner, wrong(answer)), "continue")
                self.assertEqual(submit(runner, None), "locked")
            elif n==6:
                for _ in range(4):
                    office.link.advance(45_001)
                    if runner.poll():
                        break
                self.assertIsNone(runner._current)
            else:
                self.assertEqual(submit(runner, answer), "locked")
            self.assertTrue(office.bench.env.jobs.killed)
            self.assertEqual(office.bench.commands[-2:], ["drain","cleared"])

        c, office, s = through_timing()
        data = collect(c, office, s, action=exercise)
        self.assertEqual(observed, {"clause","case","question","decision"})
        rows = data["exposures"]
        self.assertEqual([r["end_state"] for r in rows[:6]],
                         ["correct","correct","timeout","omitted","incorrect","timeout"])
        self.assertEqual(len(rows),80)
        self.assertEqual(len(data["notes"]),78)
        self.assertEqual([r["wrong_attempts"] for r in rows[:6]],[1,0,0,0,1,0])
        self.assertIsNone(rows[3]["elapsed_ms"])
        for i in (1,2):
            self.assertEqual(rows[i]["elapsed_ms"],rows[i]["cap_ms"])
            self.assertEqual(rows[i]["end_tick"]-rows[i]["start_tick"],180_000_000_000+i-1)
        stages = c._records._timed
        events = stages._entries
        self.assertEqual(sum(r["kind"]=="invalid" for r in events),5)
        self.assertEqual(sum(r["kind"]=="late" for r in events),1)
        self.assertEqual(len({r["hold"] for r in events}),80)
        self.assertEqual(len({r["connection"] for op,r in c.w._transport.calls
                              if op=="reserve" and r.get("purpose")=="timed_slot"}),80)
        transmit(c,office,"timing_collected",data,group=grouping(s),role="V")
        self.assertEqual(c._records.original("timing_collected"),data)
        # Substitution after recognition. Use the exact raw sealed reads and
        # replace one member in the independently recomputed projection.
        originals = [r for r in events if r["slot"]==1]
        journal, sides, head = slots._originals(c._records,originals)
        displayed = next(p["payload"]["packet_sha256"] for r,p in journal if r["kind"]=="display")
        projection = sides[1]
        slots._projection(c._records, stages.rules, rows[0], projection, displayed, set())
        for index in (0,1,2,None):
            changed = deepcopy(projection)
            ref = displayed
            if index is None:
                ref = "a"*64
            elif index == 2:
                changed[2][1]["binding"]["build"] = "a"*64
                ref = slots._tip(changed[2][1])
            else:
                k, raw, receipt = changed[index]
                bad = decode(raw)
                bad["snapshot_ref" if index==0 else "prompt"] = "substitution"
                changed[index] = k, encode(bad), receipt
            with self.assertRaises(Rejected):
                slots._projection(c._records, stages.rules, rows[0], changed, ref, set())

    def test_e1_e3_revoke_and_disconnected_cannot_consume_again(self):
        c, office, s = through_timing()
        sim = SimulatedOffice(c)
        run = slots.Slots(c, sim.issue)
        with sim.run(run,1) as answer:
            self.assertEqual(sim.submit(run, wrong(answer)), "continue")
            office.disabled_slot = 1
            with self.assertRaises(Rejected):
                sim.submit(run, answer)
            self.assertTrue(c.w.closed)
            self.assertEqual(sim.trace.count("judge"),1)
        self.assertEqual(run.missing(),dict(interrupted=dict(slot=1,end_state="interrupted",
            elapsed_ms=None, wrong_attempts=1), unopened=list(range(2,81))))
        self.assertRaises(Rejected,run.collect)
        self.assertRaises(Rejected,slots.Slots,c,sim.issue)
        self.assertFalse(any(r["kind"]=="terminal" for r in run._entries))


    def test_e1_no_second_claim_wrong_arm_stale_binding_cached_window_or_incomplete_drain(self):
        def command(kind, **args):
            return dict(hold="task",connection="handoff",session="session",command=kind,**args)
        initial = command("start", assignment="slot", reader="holder", arm="baseline",desktop="desk")
        for mode in ("second","arm","actor","binding","cached","lost","late","pending"):
            with self.subTest(mode=mode):
                bench = Supervisor()
                with bench.run() as b:
                    host = slots.TimedWindow(b,hold="task",connection="handoff",session="session")
                    if mode=="arm":
                        bench.plan["windows"][0]["arm"]="candidate"
                    elif mode=="actor":
                        bench.plan["owner"]="another"
                    elif mode=="binding":
                        bench.plan["slot"]="old"
                    elif mode=="cached":
                        bench.change=lambda step,data: (data["actual"].update(emptyTemp=False)
                                                       if step=="foreground" else None)
                    elif mode in ("late","pending"):
                        bench.change=lambda step,data: (data.update({mode:1})
                                                       if step=="cleared" else None)
                    with self.assertRaises(Rejected):
                        host.handle(initial)
                        if mode=="second":
                            host.handle(initial)
                        elif mode=="lost":
                            host.handle(dict(command("focus",marker="left"),connection="old"))
                        else:
                            for marker in ("left","right"):
                                host.handle(command("focus",marker=marker))
                            host.handle(command("finish"))
                    self.assertRaises(Rejected, host.handle, initial)
                    if mode in ("arm","actor","binding","cached","second","lost"):
                        self.assertNotIn("release",bench.commands)

    def test_e2_judge_preserves_complete_combinations_and_private_pipe(self):
        def span(n):
            return [dict(source="n",version=None,start=n,end=n+1)]
        a = dict(status="testable",reason="none",precondition=span(0),
                 operation=span(1),expected=span(2),evidence=span(3))
        b = dict(a,operation=span(4),expected=span(5))
        def encode_test(answer):
            return frame(dict(answer=answer,alternatives=[a,b]),business=True)
        for answer, correct in ((a,True),(b,True),(dict(a,expected=span(5)),False),
                                (dict(a,evidence=span(3)+span(4)),False)):
            result = judge.decide(encode_test(answer))
            self.assertEqual(result,dict(payload_ref=sha(encode_test(answer)[4:]),correct=correct))
        self.assertRaises(Rejected, judge.decide, encode_test(dict(a,extra="x")))
        self.assertRaises(Rejected, judge.decide, encode_test(dict(a,operation=[])))
        self.assertRaises(Rejected, judge.decide, encode_test({k:v for k,v in a.items() if k!="expected"}))
        self.assertRaises(Rejected, judge.decide, encode_test(dict(a,expected=[
            dict(source="n",version=None,start=True,end=3)])))

        entry = _registration("judge","CONTROL",987,"judging")
        raw = encode_test(a)
        class Client(Replay):
            def WriteFile(self, h, data, n, count, ref):
                result = super().WriteFile(h,data,n,count,ref)
                if len(self.output)==2:
                    self.input = frame(dict(request=entry.request,kind="judge",
                                length=len(raw)-4,sha256=sha(raw[4:]))) + raw
                if len(self.output)==3:
                    self.input = DONE
                return result
        api = Client(entry, server=False)
        probes = []
        def wait(name, millis):
            self.assertEqual(name, "\\\\.\\pipe\\ccr033-"+entry.instance)
            self.assertTrue(0 < millis <= 20)
            probes.append(name)
            judge.c.set_last_error(2)
            return len(probes)==3
        with patch.object(handoff, "Native", return_value=api), patch.object(
                judge, "_wait_function", return_value=wait):
            judge.serve(entry, self.fail)
        self.assertEqual(len(probes), 3)
        self.assertEqual(unframe(api.output[-1]),judge.decide(raw))
        self.assertFalse(api.owned)


    def test_e2_judge_identity_drift_never_resumes_or_transmits(self):
        actual = _registration("judge","CONTROL",999,"judge").client
        wrong = [replace(actual, pid=321), replace(actual, created=actual.created+1),
                 replace(actual, image=r"Z:\Managed\Other.exe")]
        token = actual.token
        for change in (dict(token_id=token.token_id+1),dict(auth_id=token.auth_id+1),
                       dict(sid=token.sid+"-1"),dict(logon_sid=token.logon_sid+"-1"),
                       dict(session=1)):
            wrong.append(replace(actual, token=replace(token,**change)))
        for child in wrong:
            bench = Supervisor()
            with bench.run() as b:
                monitor = slots.TimedWindow(b,hold="task",connection="conn",session="one")
                binding = dict(hold="task",connection="conn",session="one")
                monitor.handle(dict(binding, command="start",assignment="slot",reader="holder",
                                    arm="baseline",desktop="desk"))
                for marker in ("left","right"):
                    monitor.handle(dict(binding,command="focus",marker=marker))
                bench.env.jobs.role = child
                with self.assertRaises(Rejected):
                    monitor.handle(dict(binding, command="judge", launch="judge",
                                        identity=slots.process_ref(actual)))
                self.assertFalse(bench.env.jobs.resumed)
                self.assertNotIn("judge", b._guardian.snapshot()["job"]["started"])

    def test_e2_last_byte_sample_does_not_bypass_revocation(self):
        samples, stopped = [], []
        original = registration(role="X", subject="personX", kind="attempt", action="answer")

        def current():
            require(not samples, "DENIED")  # revoked just after the last byte
            return entry

        entry = replace(original, current=current)
        data = frame(dict(view="sample", seq=1, answer=None), business=True)
        api = Replay(entry, data)
        api.chunk = 3  # split both the prefix and the body

        def sample():
            samples.append(len(api.input))
            return 100

        with patch.object(handoff, "Native", return_value=api), self.assertRaises(Rejected):
            with handoff._session(entry, stopped.append, server=True) as io:
                io.read_timed_frame(expected=len(data)-4, clock=sample)
        self.assertEqual(samples, [0])
        self.assertEqual(stopped, ["handoff"])
        self.assertFalse(api.owned)

    def test_e2_wait_denied_or_expired_does_not_open_or_retry(self):
        entry = _registration("judge","CONTROL",999,"judge")
        for expired in (False, True):
            stops = []
            def refuse(name, millis):
                judge.c.set_last_error(5)
                return False
            with patch.object(judge, "_wait_function", return_value=refuse), patch.object(
                    judge, "perf_counter_ns", return_value=entry.deadline_ns-(0 if expired else 10**8)), patch.object(
                    handoff,"Native") as native:
                self.assertRaises(Rejected, judge.serve, entry, stops.append)
                native.assert_not_called()
            self.assertEqual(stops, ["judge_wait"])
