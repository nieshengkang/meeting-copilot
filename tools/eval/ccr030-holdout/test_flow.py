"""Rehearsal built from generated inputs. No user data, accounts, profiles or endpoints."""
import json
import os
from pathlib import Path
import subprocess
import unittest

from authority import Identity, Scope
from contracts import check, digest, packet, strict_loads
from export import report
from forms import Forms
from judge import Judge
from lifecycle import Batch, PARENTS
from manifest import freeze, verify_freeze
from reconcile import reconcile
from schedule import schedule
from score import adapt, score
from test_authority import approval
from test_judge import play
from test_manifest import assembly, context
from test_score import observations
from test_timing import observations as planned_attempts
from test_tracks import vector
from timing import timing
from tracks import tracks


def rehearse(*, negative_checks=False, revoke=False):
    """No external parameters. All counters and results are fixtures, never a field verdict."""
    s,g,m,labels = assembly(ledger=True)
    ctx = context(m,labels)
    groups = sorted({r["group"] for r in m["snapshots"]})
    scopes = tuple(Scope(k,"v","review",frozenset({"item"})) for k in groups)
    registry = approval(groups=groups,batch=s["batch"],prefix="U")
    ctx.update(device=registry.device)
    subjects = {k:Identity(v,registry.device) for k,v in ctx["roles"].items()}
    b = Batch(registry,s["run"])
    sealed = {}

    def put(role,action,key,value,advance=False):
        kind = ("answers" if key in ("X","Y","blind-check") else "verdict"
                if key in ("score","reconcile","report") else key)
        parents = list(PARENTS[key])
        data = packet(kind,[dict(id=kind,payload=value)],batch=s["batch"],run=s["run"],
                      parents=[sealed[k].ref() for k in parents])
        def validator(obj):
            check(digest(obj["records"])==digest([dict(id=kind,payload=value)]))
        receipt=b.commit(subjects[role],action,scopes,key,data,kind,parents,validator)
        sealed[key]=receipt
        if advance:
            b.advance(subjects[role],action,scopes,receipt)
        return receipt.ref()

    def refused(fn):
        if negative_checks:
            try:
                fn()
            except ValueError:
                return
            raise AssertionError("unexpected transition")

    def authorize(action,requested):
        check(requested==set(groups))
        return b._guard(subjects[actor],action,scopes),subjects[actor].subject

    def publish(kind,payload):
        check(digest(labels[kind])==digest(payload))
        return put(actor,{"L":"align","C":"resolve"}.get(kind,"lock"),kind,payload)

    try:
        put("D","admit","S",s,True)
        forms=Forms(s,authorize,publish)
        for actor in "AB":
            forms.view("lock")
            forms.save(labels[actor]["rows"])
            forms.lock()
            if actor=="A":
                refused(lambda:b.advance(subjects["A"],"lock",scopes,sealed["A"]))
        b.advance(subjects["B"],"lock",scopes,sealed["B"])
        actor="Q"
        forms.align([v["id"] for v in forms.view("align")["groups"]])
        actor="C"
        forms.resolve([])
        b.advance(subjects["C"],"resolve",scopes,sealed["C"])
        refused(lambda:b.commit(subjects["V"],"freeze",scopes,"F",b"{}","F",[],lambda x:None))
        c=ctx["calibration"]
        p=schedule(m,c)
        for key,value in [("G",g),("M",m),("P",p)]:
            put("V","freeze",key,value)
        ctx["receipts"]={k:v.ref() for k,v in sealed.items()}
        f=freeze(s,g,m,p,ctx)
        put("V","freeze","F",f,True)
        verify_freeze(f,s,g,m,p,ctx)
        refused(lambda:b.approve_synthetic(sealed["P"]))
        b.approve_synthetic(sealed["F"])
        # Known-answer scale vector for arithmetic. The independent browser test
        # below checks the real observation wire without treating it as this vector.
        raw=observations(m,g)
        _,records,expected=vector()
        build=ctx["candidate"]
        for item in [*records,*expected]:
            item["build_ref"]=build
        put("Q","observe","observations",dict(rows=raw,build=build))
        refused(lambda:b.advance(subjects["Q"],"observe",scopes,sealed["observations"]))
        put("Q","observe","tracks",dict(rows=records,expected=expected),True)
        q=dict(source_ref=digest([m,g,raw,p,c,build,records,expected]),
               quality=score(m,g,raw),tracks=tracks(build,records,expected))
        put("Q","score","score",q,True)
        judge=Judge(m,p,c,{entry["rubric_ref"]:"yes" for entry in c.values()})
        for attempt in planned_attempts(p):
            with b.session(subjects[attempt["reader"]],"answer",scopes):
                check(play(judge,attempt)=="complete")
        put("X","answer","X",judge.locked("X"))
        refused(lambda:b.advance(subjects["X"],"answer",scopes,sealed["X"]))
        put("Y","answer","Y",judge.locked("Y"),True)
        refused(judge.reveal)
        with b.session(subjects["Q"],"blind-check",scopes):
            marks={r["id"]:r["answer"]=="yes" for r in judge.papers()}
            judge.lock(marks)
        put("Q","blind-check","blind-check",marks,True)
        with b.session(subjects["V"],"unblind",scopes):
            events=judge.reveal()
            durations=timing(m,p,c,events)
        put("V","unblind","timing",dict(events=events,events_ref=digest(events),result=durations),True)
        if revoke:
            b.stop(subjects["D"])
            check(b.invalidated and b.recover()==len(sealed))
            refused(lambda:b.read(subjects["V"],"reconcile",scopes,"timing"))
            refused(lambda:b.approve_synthetic(sealed["F"]))
            refused(lambda:Batch(registry,"replacement"))
            return dict(status="REVOKED",real_authorized=False,release=False)
        refused(lambda:b.commit(subjects["V"],"report",scopes,"report",b"{}","verdict",[],lambda x:None))
        def original(key):
            data=b.read(subjects["V"],"reconcile",scopes,key)
            return strict_loads(data)["records"][0]["payload"]
        signals=original("tracks")
        inputs=(original("M"),original("G"),original("observations")["rows"],original("P"),c,
                original("timing")["events"],build,signals["rows"],signals["expected"])
        locked=dict(original("score"),timing=original("timing")["result"],
                    events_ref=original("timing")["events_ref"])
        second=reconcile(*inputs,locked)
        put("V","reconcile","reconcile",second)
        safe=report(inputs,locked)
        put("V","report","report",safe,True)
        check(b.stage=="cleanup_only" and not b.invalidated)
    finally:
        if b.stage!="cleanup_only":
            b.stop(subjects["D"])
        b.dispose(subjects["V"])
        check(b.dispose(subjects["D"])=="closed" and not b.vault.root.exists())
    return dict(status="OK",lane="synthetic",fixture_status=safe["status"],targets=safe["targets"],
                pairs=durations["paired"],receipts=len(sealed),cleanup=b.stage,
                real_authorized=False,real_verdict=safe["real_verdict"],release=False)


class Flow(unittest.TestCase):
    def test_rehearsal(self):
        out=rehearse(negative_checks=True)
        self.assertEqual(out,dict(status="OK",lane="synthetic",fixture_status="PASS",targets=440,
                                   pairs=40,receipts=18,cleanup="closed",real_authorized=False,
                                   real_verdict="NOT_EXECUTED",release=False))

    def test_withdrawal_invalidates_derived_results(self):
        self.assertEqual(rehearse(negative_checks=True,revoke=True),
                         dict(status="REVOKED",real_authorized=False,release=False))

    def test_rendered_observation_to_score(self):
        # An unmatched answer must survive the JS -> Python boundary.
        if "QA_CHROMIUM" not in os.environ:
            self.skipTest("requires pinned synthetic browser environment")
        from test_snapshot import record
        from test_manifest import build
        sample=record(meetings=1)
        sample["input"]["topic"]=""
        sample["input"]["meetings"][0]["rows"][0]["text"]="决定退款期限改为7天。"
        sample["input"]["documents"][0]["chunks"][0].update(heading="退款",text="退款期限为3天。")
        _,g,m=build([sample],{"S0":[]})
        envelope=dict(snapshot_ref="S0",snapshot=sample["input"])
        raw=subprocess.run(["node",str(Path(__file__).with_name("observe.cjs")),"candidate"],
                           input=json.dumps(envelope,ensure_ascii=False).encode(),timeout=90,
                           capture_output=True,check=True)
        actual=strict_loads(raw.stdout)
        self.assertEqual(actual["state"],"ok")
        self.assertTrue(any(r["kind"]=="change" for r in actual["rows"]),[r["kind"] for r in actual["rows"]])
        judgments=[]
        for row in actual["rows"]:
            kind=row["kind"]
            q=dict(id=row["id"],snapshot_ref="S0",target=None,object=None,scope=None,
                   lifecycle=None,purpose=None,unsupported_quote=False,status="other")
            if kind=="change":
                q.update(status="change",cross_object=[False]*len(row["links"]))
            elif kind in ("case","check"):
                q.update(status="testable" if kind=="case" else "incomplete",expected="none",
                         criteria=dict(precondition=False,operation=False,expected=False,evidence=False))
            elif kind=="timeline":
                q.update(status=row["status"],chain="test",action="display",confirmed=False)
            judgments.append(q)
        mapped=adapt(g,[actual],judgments,
                     build_ref="f61cf24d60b069c228637caf85d42b25344b7e968f2104624766267bed742c1c")
        result=score(m,g,mapped)
        self.assertEqual(result["execution"]["unmatched"],len(actual["rows"]))
        self.assertEqual(result["metrics"]["direct_precision"]["numerator"],0)
        self.assertNotEqual(result["status"],"PASS")
