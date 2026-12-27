"""Synthetic E integration only. No W startup, accounts, provider, or real data."""
import test_inventory as inventory_test
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from first_score import ObservationRun, digest, worker
import findings
from release import Release
from stages import POLICY, ORDER
from test_authority import _peer
from test_commit import environment, issue, transmit
from test_freeze import (Registry, context, JUDGE, calibration_answer, materials,
                         work_peer, gate_value, collect_forms)
from test_quality import answer, evidence
from test_views import (sample, intake, grouping, _submitted, choices, browser_send)
from wire import decode, encode, require


def forms(c, office, samples):
    rows = [row for row, _ in samples]
    groups = grouping(intake(rows))
    runtime = c._records._managed
    for role, kind in (("D","S"), ("A","A"), ("B","B")):
        columns = ("source","proof","version") if role=="D" else ("source","events")
        action = POLICY[kind][1]
        with _peer(role, action=action) as peer:
            permit = issue(c, peer, kind, group=groups, columns=columns)
            office.allow.add((permit.scope,"obj_S"))
            desk = runtime.begin(peer, permit, selections=rows if role=="D" else None)
        for i in range(desk.count):
            with _peer(role, action=action) as peer:
                grant = issue(c,peer,kind,name="page"+str(i),group=desk.group(i),columns=columns)
                def exchange(card):
                    values = (_submitted(card["items"]) if role=="D"
                              else choices([samples[i]], card["items"]))
                    return (browser_send(card, values) if i==0 else
                            dict(view=card["view"],answer=values))
                require(runtime.page(peer,grant,exchange))
        with _peer(role, action=action) as peer:
            grant = issue(c,peer,kind,group=groups,columns=columns)
            value = runtime.lock(peer, grant)
        if kind=="S":
            s = value
        else:
            office.histories[role] = desk.history_refs
        transmit(c, office, kind, value, group=groups, columns=columns,
                 chunk=16000 if kind=="S" else None)
    return s


def work(c, office, kind, groups, items=None):
    role, action = "C" if kind == "C" else "Q", POLICY[kind][1]
    runtime = c._records._managed
    with _peer(role, action=action) as peer:
        permit = work_peer(c, office, peer, kind, groups, "open")
        task = runtime.begin(peer, permit, judge_ref=JUDGE)
    for i in range(task.count):
        with _peer(role, action=action) as peer:
            permit = work_peer(c, office, peer, kind, groups, "item"+str(i))
            def exchange(card):
                if kind == "P":
                    key = task._keys[i]
                    value = calibration_answer(task._desk, key, items[key])
                else:
                    require(kind == "L" and not card["items"]["differences"])
                    value = dict(decision="agree")
                if i == 0:
                    value, = collect_forms([dict(projection=card, answer=value)])
                return dict(view=card["view"], answer=value)
            require(runtime.page(peer, permit, exchange))
    with _peer(role, action=action) as peer:
        return runtime.lock(peer, work_peer(c, office, peer, kind, groups, "lock"))


def plan_from_desks(*, pilot=False):
    samples = [sample(n) for n in range(10)]
    samples[0][0]["input"]["topic"] = "项目0的合成方案0"
    office = Registry(intake([row for row, _ in samples]), {})
    program(office, pilot=pilot)
    c, _, _ = environment(office)
    runtime = attach_program(c, office, pilot=pilot)
    s = forms(c, office, samples)
    groups = grouping(s, primary=True)
    for key in "LC":
        transmit(c, office, key, work(c, office, key, groups), group=groups)
    with _peer("Q", action=POLICY["G"][1]) as peer:
        permit = work_peer(c, office, peer, "G", groups, "derive")
        g, m = runtime.derive(peer, permit)
    for key, value in zip("GM", (g, m)):
        transmit(c, office, key, value, group=groups)
    items, reasons, p = work(c, office, "P", groups, materials(s, g))
    transmit(c, office, "P", p, group=groups)
    office.ctx = encode(dict(context(None, items, p), reasons=reasons))
    gate = c._records.release
    from wire import Rejected, sha
    frozen = gate_value(gate, "F", groups)
    correct = office.ctx
    altered = decode(correct)
    altered["reasons"][next(iter(altered["reasons"]))] = "同一排班，替换理由"
    try:
        office.ctx = encode(altered)
        with unittest.TestCase().assertRaises(Rejected):
            runtime.verify("F", dict(frozen, context_sha256=sha(office.ctx)))
    finally:
        office.ctx = correct
    transmit(c, office, "F", frozen, group=groups)
    if pilot != "wrong_ticket":
        transmit(c, office, "start_quality", gate_value(gate, "start_quality", groups),
                 group=groups)
    return c, office, s


def capture(session, selection, arm):
    env = os.environ.copy()
    env["npm_config_offline"] = "true"
    shell = (Path(env["LOCALAPPDATA"])/"ms-playwright/chromium_headless_shell-1228"
             /"chrome-headless-shell-win64/chrome-headless-shell.exe")
    env.setdefault("QA_CHROMIUM", str(shell))
    if not env.get("NODE_PATH"):
        root = subprocess.check_output(["npm.cmd", "root", "-g"], text=True, env=env).strip()
        env["NODE_PATH"] = str(Path(root)/"@playwright/cli/node_modules")
    ref = selection["snapshot_ref"]
    packet = dict(domain=session.domain, arm=arm,
                  input=dict(snapshot_ref=ref, snapshot=selection["input"]))
    cmd = ["node", str(Path(__file__).with_name("test_flow.cjs")), "--synthetic"]
    with subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            def send(value):
                proc.stdin.write(json.dumps(value, ensure_ascii=False).encode()+b"\n")
                proc.stdin.flush()
            send(packet)
            task = None
            for op in ("prepare", "consume", "open", "seal", "save", "end"):
                item = json.loads(proc.stdout.readline())
                require(item["op"] == op)
                value = item["value"]
                if op == "save":
                    send(session.seal(value))
                elif op == "end":
                    require(value == task)
                else:
                    require(value == session.key(arm, ref))
                    if op == "consume":
                        task = session.consume(value)
                        send(task)
                    else:
                        send(session.recheck(value, "consume" if op == "prepare" else op))
            proc.stdin.close()
            require(proc.wait(timeout=20) == 0)
        finally:
            if proc.poll() is None:
                proc.kill()


def observe(c, office, s):
    group = grouping(s, primary=True)
    gate = c._records.release
    with _peer("V", action="observe") as peer:
        permit = issue(c, peer, "observations", group=group)
        office.allow.add((permit.scope, "obj_S"))
        session = c._records._managed.begin(peer, permit)
        for row in s["selections"]:
            for arm in ("baseline", "candidate"):
                capture(session, row, arm)
        obs = session.finish()
    # Keep every row intact and force several physical fragments in the
    # ordinary twenty-stage run as well as in the separate >32 MiB vectors.
    from parts import _rows
    chunk = max(len(encode(row)) for row in _rows("observations", obs)) + 4096
    transmit(c, office, "observations", obs, group=group, chunk=chunk)
    expected = decode(office.ctx)["expectations"]
    with _peer("Q", action="lock") as peer:
        permit = issue(c, peer, "tracks", group=group, columns=("source", "marks"))
        office.allow.update((permit.scope, "obj_"+k) for k in ("S", "A", "B", "L", "C", "G", "observations"))
        review = c._records._managed.begin(peer, permit)
        used = set()
        for i in range(review.count):
            with _peer("Q", action="lock") as single:
                grant = issue(c, single, "tracks", name=review.target(i), group=group,
                              columns=("source", "marks"))
                card = review.project(i, single, grant)
                value = answer(card["items"][0], used)
                review.submit(i, dict(view=card["view"], answer=value), single)
        marks = review.finish()
        office.evidence = evidence(s, obs["raw"], expected)
        tracks = dict(marks=marks, findings=findings.read(c, peer, permit, s, obs["raw"], expected))
    _, ack = transmit(c, office, "tracks", tracks, group=group)
    result = worker(dict(s=s, g=c._records.original("G"), m=c._records.original("M"),
                         observations=obs, tracks=tracks, expectations=expected,
                         domain=session.domain, q_receipt=ack["receipt"]))
    office.score_ref = digest(result)
    transmit(c, office, "quality_lock", result, group=group)
    k = "start_timing"
    transmit(c, office, k, gate_value(gate, k, group), group=group)
    return len(marks)


class Complete(unittest.TestCase):
    def test_e2_twenty_stages(self):
        c, office, s = plan_from_desks()
        self.assertGreater(observe(c, office, s), 0)
        for kind in ("S", "observations"):
            self.assertGreater(c._records.at(kind).root.parts, 1)
        self.assertEqual(c.sequence, tuple(ORDER[:14]))
        observed = c._records.original("observations")
        self.assertEqual(len(observed["baseline"]), 10)
        self.assertTrue(all(x["state"]=="ok" for x in observed["raw"]))
        self.assertTrue(all(x["raw"]["state"]=="ok" for x in observed["baseline"]))
        self.assertTrue(any(not x["rows"] for x in observed["raw"]))
        from test_slots import collect
        collected = collect(c, office, s)
        transmit(c, office, "timing_collected", collected, group=grouping(s), role="V")
        from test_blind import review
        review(c, office, s)
        from test_reconcile import finish
        value = finish(c, office, s)
        self.assertEqual(c.sequence, tuple(ORDER))
        self.assertFalse(value["differences"])
        self.assertEqual(value["real_verdict"], "NOT_EXECUTED")
        self.assertFalse(value["release"])
        self.assertTrue(c.guard.wait(5) and c.guard.snapshot()["confirmed"])
        from test_cleanup import OfficeExit
        OfficeExit(c.w._transport, "final")
        report = c._records._managed.exit()
        self.assertEqual(report["record"]["cut"]["seq"], 20)
        self.assertEqual(report["outcome"], "retired")


class Large(unittest.TestCase):
    def test_e2_large_physical_s_and_observation_roots(self):
        from test_views import Office, verify
        from test_quality import product
        from test_freeze import through_plan
        from first_score import validate_observations
        from wire import BUSINESS
        samples = [sample(i)[0] for i in range(20)]
        for row in samples:
            row["input"]["documents"][0]["chunks"][0]["text"] = "条"*590000
        intake_large = intake(samples)
        c, office, link = environment(Office(samples))
        root, _ = transmit(c, office, "S", intake_large, group=grouping(intake_large),
                           chunk=6*1024**2)
        self.assertGreater(root.total, BUSINESS)
        self.assertGreater(root.parts, 1)
        original = c._records.original("S")
        verify(original)
        self.assertEqual(intake_large, original)
        c.close("preliminary")
        self.assertTrue(c.guard.wait(5))
        # Separate size vector. Only the synthetic renderer boundary is replayed.
        c, office, s = through_plan()
        gate = c._records.release
        group = grouping(s)
        for name in ("F","start_quality"):
            transmit(c, office, name, gate_value(gate,name,group), group=group)
        with _peer("V", action="observe") as peer:
            permit = issue(c, peer, "observations", group=group)
            office.allow.add((permit.scope, "obj_S"))
            run = ObservationRun(c, peer, permit, gate)
            for row in s["selections"]:
                for arm in ("baseline","candidate"):
                    key = run.key(arm, row["snapshot_ref"])
                    task = run.consume(key)
                    run.recheck(key, "open")
                    pair = product(row, arm, task, rows=arm=="candidate")
                    if arm == "candidate":
                        seen = pair["seen"]
                        for line in seen["rows"]:
                            line["content"]["paragraph"] = "合成可见文字"*50000
                        seen["root"] = digest({k:v for k,v in seen.items() if k!="root"})
                    run.seal(pair)
            observations = run.finish()
        root, _ = transmit(c, office, "observations", observations, group=group, chunk=6*1024**2)
        self.assertGreater(root.total, BUSINESS)
        self.assertGreater(root.parts, 1)
        self.assertIn(root.ref(), c.parents("tracks", ticket=True))
        actual = c._records.original("observations")
        self.assertEqual(actual, observations)
        validate_observations(s, actual, run.domain)
        c.close("preliminary")
        self.assertTrue(c.guard.wait(5))


class Distribution(unittest.TestCase):
    def test_e3_actual_frozen_files_and_process_imports(self):
        import inventory
        with tempfile.TemporaryDirectory() as td:
            lib, policy = inventory_test.nominate(Path(td), complete=True)
            edges = inventory.inspect_tree(lib, policy)
            self.assertEqual(len(edges), 59+19)
            # No candidate application starts here. Check the complete import
            # graph in isolated interpreters with no user/site fallback.
            import sys
            env = {k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT","WINDIR")}
            script = """
import sys
from pathlib import Path
sys.path.append(sys.argv[1])
from inventory import check_interpreter, ALL
check_interpreter(sys.argv[1])
for name in sys.argv[2:]:
    __import__(name)
check_interpreter(sys.argv[1])
for name in ALL:
    if name.endswith('.py') and name[:-3] in sys.modules:
        print(name)
"""
            for entries in (["guardian"], ["shield"], ["observation"], ["judge"], ["first_score"], ["papers"], ["reconcile"],
                            ["launcher","rehearsal","blind_check","browser","slots","papers",
                             "reconcile","evidence","audience","signoff","cutover","jobs"]):
                proc = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", script,
                                       str(lib), *entries], capture_output=True, text=True, env=env)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                allowed = inventory.closure(edges, ["inventory.py", *(e+".py" for e in entries)])
                self.assertLessEqual(set(proc.stdout.split()), allowed)
            self.assertEqual(len(inventory_test.bundle.FROZEN), 11)
            self.assertTrue(all(not name.startswith("test_") for name in edges))
            self.assertIn("rehearsal.py", inventory.closure(edges, ["launcher.py"]))
            for job in ("guardian.py", "shield.py", "observation.py", "judge.py"):
                isolated = inventory.closure(edges, [job])
                self.assertFalse(isolated & {"rehearsal.py","controller.py","first_score.py",
                                            "ledger.py","reconcile.py","journal.py"})
            from wire import Rejected
            common = {"desk.js","desk.css","desk.html"}
            for kind, script in (("discover",None),("marks","marks.js"),("blind","blind.js"),
                                 ("align","calibrate.js")):
                self.assertEqual(inventory.desk_files(kind), common | ({script} if script else set()))
            self.assertRaises(Rejected, inventory.desk_files, "wrong")
            original = (lib/"desk.cjs").read_bytes()
            self.assertRaises(Rejected, inventory.imports, "desk.cjs",
                              original.replace(b"blind.js", b"marks.js"))
            self.assertEqual(edges["desk.cjs"],common | {"calibrate.js","marks.js","blind.js"})
            for js in ("desk.cjs", "timed.cjs", "answer.cjs", "blind.js"):
                self.assertFalse(inventory.closure(edges,[js]) &
                                 {"observe.cjs","capture.cjs","count.cjs"})


def program(office, *, pilot=False):
    """Protected preauthorizations are supplied by a separate synthetic registry."""
    from test_authority import NOW, END
    scenarios = [("foundation",None,0), ("foundation","stop",0),
                 ("foundation","stop",0), ("qualification",None,0),
                 ("fault","stop",1), ("fault","wrong_ticket",9), ("fault","early_compare",10),
                 ("fault","disconnect",14), ("fault","wrong_signature",19), ("full",None,20)]
    index = {False:9, True:4, "wrong_ticket":5, "early_compare":6, "disconnect":7,
             "wrong_signature":8, "qualification":3}[pilot]
    p = office.data["plan"]
    if pilot:
        office.pilot(ORDER[:scenarios[index][2]],
                     profile="qualification" if pilot=="qualification" else "pilot")
    else:
        p["review"].update(batch="b8",run="r8")
    p["qualification_ref"] = "qualification" if p["prefix"] else None
    history, runs = [], []
    plan = dict(build="tool", baseline="build", approved=NOW-1000, until=END,
                checklist=[f"32-{i:02d}-W" for i in range(1,15)], device_ref="dev",
                mode="W", plan_ref="team", runs=runs)
    for i, (phase, trigger, length) in enumerate(scenarios):
        row = dict(batch=f"b{i}",run=f"r{i}",scope="05.5" if phase=="full" else "05.3",
                   epoch=1,version=1,scenario_ref=f"case{i}",prefix=list(ORDER[:length]))
        if i<index:
            history.append(dict(**row, baseline="build", exit_ref=f"quit{i}",evidence_ref=f"check{i}",
                                started=NOW-800+i*5, finished=NOW-798+i*5,
                                qualification_ref="qualification" if phase=="qualification" else None,
                                outcome="qualified" if phase=="qualification" else "trigger_verified"))
        row.update(phase=phase, trigger=trigger, registration_ref=f"reg{i}",root_ref=f"dir{i}",
                   cleanup_ref=f"clean{i}",approval_ref=f"auth{i}")
        if i==index:
            row.update(batch="bat",run="run", registration_ref="reg", root_ref="work",
                       cleanup_ref="exit", approval_ref=p["approval_ref"])
        runs.append(row)
    approval = dict(id=p["approval_ref"], issued=NOW-530, scope=p["scope"], plan_ref="team",
                    reviewer_ref=None if pilot else "external", review_ref=None if pilot else "early",
                    reviewed=None if pilot else NOW-550)
    return dict(plan=plan, prior=history, approval=approval)


def attach_program(c, office, *, pilot=False):
    from ledger import admit
    from rehearsal import Run
    proof = program(office, pilot=pilot)
    link = c.w._transport
    previous = link.handler
    def management(op, **params):
        if op=="current" and params["purpose"]=="scenario_plan":
            return proof
        return previous(op, **params)
    link.handler = management
    Release(c, lambda: office.ctx)
    return Run(c, admit(c.authority))


class Pilot(unittest.TestCase):
    def test_scenario_expiry_caps_permissions_and_gate_budget(self):
        from budget import check_release
        from ledger import admit
        from test_authority import NOW
        from wire import Rejected
        for delta in (100, 101):
            office = Registry(intake([sample(0)[0]]), {})
            proof = program(office)
            proof["plan"]["until"] = NOW + 100
            c, _, link = environment(office)
            previous = link.handler
            def provider(op, **kw):
                return proof if kw.get("purpose") == "scenario_plan" else previous(op, **kw)
            link.handler = provider
            admit(c.authority)
            with _peer("D", action="admit") as peer:
                grant = issue(c, peer, "S", group="G0")
                self.assertEqual(grant.expires, NOW + 100)
                for stage in ("A17", "A19"):
                    self.assertRaises(Rejected, check_release, stage, c.w.now(), not_before=0,
                                      deadlines=[grant.expires], caps_ms=[1]*80, overhead_ms=20)
                link.advance(delta)
                self.assertRaises(Rejected, c.active)
                self.assertRaises(Rejected, c.authority.reauthorize, peer, grant)
            self.assertFalse(c.sequence)

    def test_e3_independent_prefix_proposal_and_final_authority(self):
        from test_commit import describe
        from test_peer import registration, Replay, request
        from unittest.mock import patch
        from parts import pack
        from wire import Rejected
        import handoff
        for pilot in (True, False):
            rows = [sample(0)[0]]
            office = Registry(intake(rows), {})
            program(office, pilot=pilot)
            c, _, link = environment(office)
            runtime = attach_program(c, office, pilot=pilot)
            cols = ("source","proof","version")
            def entry(body=None):
                e = registration(action="admit", kind=None if body is None else "S")
                io = Replay(e, request(e, body))
                return e, patch.object(handoff,"Native",return_value=io)
            def action(e, name):
                return runtime.action(e, "S", group="G0", columns=cols, target=name)
            e, replay = entry()
            with replay, action(e, "open") as (peer, permission):
                runtime.begin(peer,permission,selections=rows)
            e, replay = entry()
            with replay, action(e, "first") as (peer, permission):
                def exchange(card):
                    return dict(view=card["view"], answer=_submitted(card["items"]))
                self.assertIs(runtime.page(peer,permission,exchange),True)
            e, replay = entry()
            with replay, action(e, "lock") as (peer, permission):
                s = runtime.lock(peer,permission)
            self.assertRaises(Rejected,runtime.verify,"S",dict(s,links=[{}]))
            files = pack("S",s,batch="bat",run="run",epoch=1,parents=[])
            runtime.stage('S', s)
            e, replay = entry()
            with _peer("D",action="admit") as peer:
                permission = issue(c,peer,"S",group="G0",columns=cols)
                office.approve(permission,1,[],describe("S",files))
            with replay:
                runtime.submit(e,group="G0",columns=cols,target="obj_S")
            self.assertEqual(c.sequence, ("S",))
            if pilot:
                borrowed = office.history[1]
                with _peer("A",action="lock") as peer:
                    self.assertRaises(Rejected, issue, c, peer,"A",group="G0")
            else:
                self.assertNotEqual(borrowed["ticket"]["scope_ref"],
                                    office.history[1]["ticket"]["scope_ref"])
            runtime.stop("fault")
            self.assertTrue(c.guard.wait(5))
            self.assertRaises(Rejected, c.active)

    def test_e3_wrong_qualification_or_review_order_cannot_start(self):
        from ledger import admit
        from wire import Rejected
        for fault in ("before", "missing", "version", "stolen", "reuse", "swapped",
                      "missing_basic", "missing_late", "missing_disconnect"):
            office = Registry(intake([sample(0)[0]]), {})
            proof = program(office)
            if fault=="before":
                proof["approval"]["reviewed"] = proof["plan"]["approved"]
            if fault=="missing":
                proof["prior"].pop()
            if fault=="version":
                proof["prior"][1]["version"] += 1
            if fault=="stolen":
                proof["prior"][3]["qualification_ref"] = "someoneElse"
            if fault=="reuse":
                proof["plan"]["runs"][0]["run"] = "run"
            if fault=="swapped":
                proof["plan"]["runs"][0:2] = reversed(proof["plan"]["runs"][0:2])
            if fault.startswith("missing_"):
                i = {"missing_basic":1,"missing_late":4,"missing_disconnect":7}[fault]
                proof["plan"]["runs"].pop(i)
                proof["prior"].pop(i)
            c, _, link = environment(office)
            previous = link.handler
            def responder(op, **kw):
                return proof if kw.get("purpose")=="scenario_plan" else previous(op,**kw)
            link.handler = responder
            self.assertRaises(Rejected, admit, c.authority)
            self.assertFalse(c.sequence)


def drill(code):
    from test_freeze import quality_prefix
    c, office, s = plan_from_desks(pilot=code)
    group = grouping(s)
    gate = c._records.release
    quality_prefix(c, office, gate, s, c._records.original("G"), c._records.original("M"),
                   decode(office.ctx)["expectations"])
    k = "start_timing"
    transmit(c, office, k, gate_value(gate, k, group), group=group)
    return c, office, s


class TerminalDrills(unittest.TestCase):
    def test_qualification_actions_use_control_only_handoffs(self):
        from test_authority import Management
        from test_peer import registration, Replay, request
        from unittest.mock import patch
        import handoff
        office = Management()
        program(office, pilot="qualification")
        for grant in office.grants:
            grant["fields"].extend(["marks","paper","truth"])
        c, _, link = environment(office)
        run = attach_program(c, office, pilot="qualification")
        for role, kind, action, field in (("V","qualify_truth","reconcile","truth"),
                                         ("Q","qualify_quality","lock","marks"),
                                         ("Q","qualify_blind","blind-check","paper")):
            e = registration(action=action,role=role,subject="person"+role)
            api = Replay(e,request(e))
            with patch.object(handoff,"Native",return_value=api):
                with run.action(e,kind,group="g1",columns=("proof",field),target="exercise") as pair:
                    self.assertEqual(pair[1].kind,kind)
            self.assertFalse(api.owned)
        run.stop("pilot")
        self.assertTrue(c.guard.wait(5))
        self.assertFalse(c.sequence)

    def test_wrong_ticket_detached_check_precedes_denial(self):
        from test_commit import describe
        from parts import pack
        from wire import Rejected
        c, office, s = plan_from_desks(pilot="wrong_ticket")
        name = "start_quality"
        groups = grouping(s)
        obj = gate_value(c._records.release, name, groups)
        root = describe(name, pack(name, obj, batch="bat", run="run", epoch=1,
                                   parents=c.parents(name)))
        parents = c.parents(name, ticket=True)
        with _peer("V", action="observe") as v:
            grant = issue(c,v,name,group=groups)
            office.approve(grant,10,parents,root)
            challenge = dict(stage_no=10,parents=parents,content_ref=root.checksum)
            self.assertRaises(Rejected,c.authority.rejected_drill,v,grant,
                              ticket_ref=office.ticket["ticket_ref"],**challenge)
            held = c.authority.rejected_drill(v,grant,ticket_ref="other",**challenge)
            self.assertIn(held, c.w._pending)
            self.assertRaises(Rejected,c.authority.confirm,v,grant,name,**challenge)
        c.close("pilot")
        self.assertTrue(c.guard.wait(5))
        self.assertEqual(c.sequence, tuple(ORDER[:9]))

    def test_early_compare_after_ten_cannot_open_marks_or_publish(self):
        from wire import Rejected
        c, office, s = plan_from_desks(pilot="early_compare")
        with _peer("Q", action="lock") as q:
            self.assertRaises(Rejected, issue, c, q, "tracks", group=grouping(s, primary=True),
                              columns=("source", "marks"))
        self.assertEqual(c.sequence, tuple(ORDER[:10]))
        c.close("pilot")
        self.assertTrue(c.guard.wait(5))
        self.assertRaises(Rejected, c.active)

    def test_disconnect_after_fourteen_cannot_publish_fifteenth(self):
        from test_slots import SimulatedOffice
        from wire import Rejected
        c, office, s = drill("disconnect")
        simulation = SimulatedOffice(c)
        runner = c._records._managed.timed(simulation.issue)
        with self.assertRaises(Rejected), simulation.run(runner, 1):
            runner.disconnect()
        self.assertTrue(c.guard.wait(5))
        self.assertEqual(runner.missing()["interrupted"]["slot"], 1)
        self.assertEqual(len(runner.missing()["unopened"]), 79)
        self.assertEqual(c.sequence, tuple(ORDER[:14]))
        self.assertRaises(Rejected, c.active)

    def test_wrong_signature_after_nineteen_has_no_recognition(self):
        from test_slots import collect
        from test_blind import review
        from test_reconcile import _grant, _run, _commit, _summary
        from test_commit import describe
        from parts import pack
        from wire import Rejected
        c, office, s = drill("wrong_signature")
        group = grouping(s)
        transmit(c, office, "timing_collected", collect(c, office, s), group=group, role="V")
        review(c, office, s)
        _commit(c, office, s, "review_lock", _run(c, office, s))
        value = _summary(c, office, s)
        with _peer("V",action="report") as v:
            grant = _grant(c, v, "verdict", group)
            files = pack("verdict", value, batch="bat",run="run",epoch=1,parents=c.parents("verdict"))
            root = describe("verdict", files)
            parents = c.parents("verdict",ticket=True)
            office.approve(grant,20,parents,root)
            self.assertRaises(Rejected,c.authority.rejected_drill,v, grant, stage_no=20,
                              parents=parents, content_ref=root.checksum,
                              ticket_ref=office.ticket["ticket_ref"])
            office.receipts[-1]["subject_ref"] = "personV"
            expired = office.receipts[-1].pop("expires")
            self.assertRaises(Rejected,c.authority.rejected_drill,v,grant,stage_no=20,
                              parents=parents,content_ref=root.checksum,
                              ticket_ref=office.ticket["ticket_ref"])
            office.receipts[-1]["expires"] = expired
            result = c.authority.rejected_drill(v, grant, stage_no=20,parents=parents,
                                                content_ref=root.checksum,
                                                ticket_ref=office.ticket["ticket_ref"])
            self.assertIn(result, c.w._pending)
            self.assertEqual([r["trigger"] for op,r in c.w._transport.calls if
                              op=="reserve" and r.get("purpose")=="drill_rejection"],["wrong_signature"])
            self.assertRaises(Rejected,c.authority.confirm,v,grant,"verdict",stage_no=20,
                              parents=parents,content_ref=root.checksum)
            self.assertEqual(c.sequence, tuple(ORDER[:19]))
        c.close("pilot")
        self.assertTrue(c.guard.wait(5))
        self.assertRaises(Rejected,c.active)
