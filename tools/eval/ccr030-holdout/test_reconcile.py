from copy import deepcopy
import json
import unittest

from contracts import digest
from export import report
from reconcile import reconcile, _interval
from schedule import schedule
from score import score
from test_manifest import context
from test_score import vector
from test_timing import observations
from test_tracks import vector as track_vector
from timing import timing
from tracks import tracks


def primary(inputs):
    m,g,raw,p,c,events,build,rows,expected=inputs
    return dict(source_ref=digest([m,g,raw,p,c,build,rows,expected]),events_ref=digest(events),
                quality=score(m,g,raw),timing=timing(m,p,c,events),tracks=tracks(build,rows,expected))


def fixture():
    m,g,raw=vector()
    c=context(m)["calibration"]
    p=schedule(m,c)
    return m,g,raw,p,c,observations(p),*track_vector()


class Reconciliation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs=fixture()
        cls.locked=primary(cls.inputs)

    def test_recompute(self):
        result=reconcile(*self.inputs,self.locked)
        for k,v in self.locked.items():
            self.assertEqual(result[k],v,k)
        self.assertEqual(result["status"],"PASS")
        self.assertEqual(_interval({"g":{"key":[0,0]}},"key")["valid"],0)

    def test_nonuniform_groups_missing_and_failures(self):
        inputs=deepcopy(self.inputs)
        raw,events,rows=inputs[2],inputs[5],inputs[7]
        raw.pop()
        raw[0]["rows"].append(dict(raw[0]["rows"][0], id="duplicate"))
        raw[1]["rows"][0].update(target=None)
        c=next(e for e in raw[1]["rows"] if e["kind"]=="case")
        c["criteria"]["operation"]=False
        events[3]["elapsed_ms"]=80
        events[4]["elapsed_ms"]=81
        rows[-1]["observed"]="leaked"
        rows.pop(0)
        result=reconcile(*inputs,primary(inputs))
        self.assertNotIn("discrepancy",result["failures"])
        self.assertIn("execution",result["missing"])
        self.assertIn("case_completeness",result["failures"])
        self.assertEqual(result["status"],"FAIL")
        self.assertGreater(result["quality"]["metrics"]["high_recall"]["interval"]["valid"],0)

    def test_mismatch_denominator_interval_and_hidden_labels(self):
        changed=deepcopy(self.locked)
        changed["quality"]["metrics"]["top3"]["denominator"]+=1
        changed["quality"]["metrics"]["top3"]["interval"]["ci95"][0]="0.999999999999"
        changed["tracks"]["secret"]="private"
        result=report(self.inputs,changed)
        self.assertEqual(result["status"],"FAIL")
        self.assertEqual(result["failures"],["discrepancy"])
        self.assertNotIn("private",json.dumps(result))
        changed=deepcopy(self.locked)
        changed["timing"]["interval"]["valid"]-=1
        self.assertIn("discrepancy",reconcile(*self.inputs,changed)["failures"])

    def test_audience_and_precedence(self):
        report_q=report(self.inputs,self.locked,blockers=["high_risk"])
        self.assertEqual(report_q["status"],"NOT_EXECUTED")
        self.assertEqual(report_q["real_verdict"],"NOT_EXECUTED")
        for forbidden in ("groups_id","snapshot_ref","ledger","chain_id","rubric","reader","device"):
            self.assertNotIn(forbidden,json.dumps(report_q))
        report_d=report(self.inputs,self.locked,audience="development",blockers=["cleanup"],
                        engineering_errors=["regression"])
        self.assertEqual(report_d["status"],"FAIL")
        self.assertNotIn("timing",report_d)
        self.assertFalse(report_d["release"])
        for kw in ({"audience":"external"},{"blockers":["username"]}):
            with self.assertRaises(ValueError):
                report(self.inputs,self.locked,**kw)

    def test_changed_ledgers_rejected_before_comparing_totals(self):
        for mutate in (lambda r:r[7].reverse(),lambda r:r[5][0].update(rogue="private"),
                       lambda r:r[2][0]["rows"][0]["evidence"].extend(r[2][0]["rows"][0]["evidence"]),
                       lambda r:r[3].update(seed=3004)):
            inputs=deepcopy(self.inputs)
            mutate(inputs)
            with self.assertRaisesRegex(ValueError,"CONFLICT"):
                report(inputs,self.locked)

    def test_extra_replay_non_equality_and_zero_coverage(self):
        from manifest import _project
        _,g,raw,_,c,_,build,rows,expected=deepcopy(self.inputs)
        g["inventory"].append(dict(g["inventory"][0],snapshot_ref="Sextra",replay_of="S0"))
        m=_project(g)
        p=schedule(m,c)
        inputs=m,g,raw,p,c,observations(p),build,rows,expected
        pos=next(x for x in rows if x["scenario"]=="architecture")
        pos["rejections"]=1
        result=reconcile(*inputs,primary(inputs))
        self.assertNotIn("discrepancy",result["failures"])
        self.assertTrue({"safety","regression_architecture"}<=set(result["missing"]))
        self.assertEqual(result["status"],"NOT_EXECUTED")
        raw.append(dict(snapshot_ref="Sextra",rows=[],state="error",before_merge=None,
                        engineering_error="inequivalent"))
        result=reconcile(*inputs,primary(inputs))
        self.assertEqual(result["failures"],["inequivalent"])
        self.assertEqual(result["quality"]["execution"]["targets"],440)

    def test_replay_cannot_erase_false_resolution(self):
        from manifest import _project
        _,g,raw,_,c,_,build,rows,expected=deepcopy(self.inputs)
        g["inventory"].append(dict(g["inventory"][0],snapshot_ref="Sextra",replay_of="S0"))
        m=_project(g)
        p=schedule(m,c)
        q=dict(raw[0]["rows"][0],status="answered",evidence=[],high=False,reply_evidence=[])
        raw.append(dict(snapshot_ref="Sextra",rows=[q],state="ok",before_merge=0))
        inputs=m,g,raw,p,c,observations(p),build,rows,expected
        result=reconcile(*inputs,primary(inputs))
        self.assertEqual(result["failures"],["false_closure"])
        self.assertIn("safety_evidence",result["missing"])
        self.assertEqual(result["quality"]["metrics"]["high_recall"]["denominator"],30)

    def test_primary_withdrawal_survives_missing_source(self):
        from manifest import _project
        from test_score import observations as rendering
        _,g,_,_,c,_,build,rows,expected=deepcopy(self.inputs)
        withdrawn=next(e for e in g["events"] if e["kind"]=="decision")
        withdrawn.update(status="withdrawn",related=g["events"][0]["evidence"])
        m=_project(g)
        p=schedule(m,c)
        raw=rendering(m,g)
        decision=next(e for e in raw[0]["rows"] if e["kind"]=="decision")
        decision.update(status="current",evidence=[])
        inputs=m,g,raw,p,c,observations(p),build,rows,expected
        result=report(inputs,primary(inputs))
        self.assertEqual(result["status"],"FAIL")
        self.assertEqual(result["failures"],["revived"])
        self.assertIn("safety_evidence",result["missing"])
        decision.update(target=None)
        result=report(inputs,primary(inputs))
        self.assertEqual(result["status"],"NOT_EXECUTED")
        self.assertIn("safety_evidence",result["missing"])
