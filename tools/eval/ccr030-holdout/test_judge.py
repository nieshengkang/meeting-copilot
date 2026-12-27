import unittest

from judge import Judge
from test_timing import vector


def play(judge, event, *, action="submit", reply="yes", delay=None, exposed=False):
    slot, reader = event["slot"], event["reader"]
    key = judge.open(slot,reader)
    if exposed:
        judge.expose()
    return judge.event(reader, dict(session=key, seq=1, action=action, answer=reply,
                                   elapsed_ms=event["elapsed_ms"] if delay is None else delay))


class BlindTests(unittest.TestCase):
    def setUp(self):
        m,p,c,self.events = vector()
        self.j = Judge(m,p,c,{"R0":"yes"})

    def test_integrity(self):
        j=self.j
        first=self.events[0]
        x=first["reader"]
        y="X" if x=="Y" else "Y"
        for slot, reader in [(1,y),(2,x),(True,x)]:
            with self.assertRaises(ValueError):
                j.open(slot,reader)
        token=j.open(1,x)
        message=dict(session=token, seq=1, elapsed_ms=60, action="submit", answer="no")
        for reader, patch in [(y,{}),(x,{"session":"wrong"}),(x,{"slot":1}),(x,{"seq":2})]:
            with self.assertRaises(ValueError):
                j.event(reader,{**message,**patch})
        self.assertEqual(j.event(x,message),"continue")
        with self.assertRaises(ValueError):
            j.event(x,{**message,"seq":2,"elapsed_ms":59})
        final={**message,"seq":2,"elapsed_ms":100,"answer":"yes"}
        self.assertEqual(j.event(x,final),"complete")
        with self.assertRaises(ValueError):
            j.event(x,final)
        self.assertEqual(j.rejected,6)
        for e in self.events[1:]:
            play(j,e)
        with self.assertRaises(ValueError):
            j.reveal()
        papers=j.papers()
        self.assertEqual(len(papers),81)
        self.assertTrue(all(set(row)=={"id","target","answer"} for row in papers))
        with self.assertRaises(ValueError):
            j.lock({})
        j.lock({r["id"]: r["answer"]=="yes" for r in papers})
        self.assertEqual(j.reveal()[0],{**first,"elapsed_ms":100,"wrong_attempts":1})
        with self.assertRaises(ValueError):
            j.papers()

    def test_final_states(self):
        j=self.j
        play(j,self.events[0], delay=101)
        play(j,self.events[1], action="finish", reply=None)
        play(j,self.events[2], action="interrupt", reply=None)
        row=self.events[3]
        r=row["reader"]
        sid=j.open(4,r)
        j.event(r,dict(session=sid,seq=1,action="submit",answer="no",elapsed_ms=4))
        j.event(r,dict(session=sid,seq=2,action="finish",answer=None,elapsed_ms=9))
        with self.assertRaises(ValueError):
            j.papers()
        for e in self.events[4:]:
            play(j,e,exposed=e["slot"]==5)
        marks={r["id"]: r["answer"]=="yes" for r in j.papers()}
        j.lock(marks)
        rows=j.reveal()
        self.assertEqual([e["status"] for e in rows[:4]],["timeout","omitted","interrupted","incorrect"])
        self.assertFalse(rows[4]["blind_ok"])
        self.assertTrue(rows[5]["blind_ok"])

    def test_conflict_never_reopens(self):
        j=self.j
        for e in self.events:
            play(j,e)
        papers=j.papers()
        marks={r["id"]:True for r in papers}
        marks[papers[0]["id"]]=None
        marks[papers[1]["id"]]=False
        j.lock(marks)
        self.assertEqual(sum(not e["blind_ok"] for e in j.reveal()),2)
        with self.assertRaises(ValueError):
            j.open(1,"X")


class PrivatePipe(unittest.TestCase):
    def test_synthetic_browser_slot(self):
        import json
        import os
        import subprocess
        import threading
        from pathlib import Path
        from contracts import strict_loads
        from test_manifest import assembly, context
        from schedule import schedule
        from test_timing import observations

        if "QA_CHROMIUM" not in os.environ:
            self.skipTest("requires both pinned offline renderer builds and the offline browser")
        s, _, m = assembly()
        c = context(m)["calibration"]
        p = schedule(m,c)
        j = Judge(m,p,c,{v["rubric_ref"]:"ok" for v in c.values()})
        first = observations(p)[0]
        reader = first["reader"]
        token = j.open(1,reader)
        ref = p["pairs"][0]["snapshot_ref"]
        sample = next(x for x in s["selections"] if x["snapshot_ref"]==ref)
        hello = dict(session=token, cap_ms=first["cap_ms"], arm=first["arm"],
                     input=dict(snapshot_ref=ref, snapshot=sample["input"]))
        script = Path(__file__).with_name("session.cjs")
        with subprocess.Popen(["node",str(script)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as child:
            watchdog = threading.Timer(50,child.kill)
            watchdog.start()
            def put(value):
                child.stdin.write(json.dumps(value,ensure_ascii=False).encode()+b"\n")
                child.stdin.flush()
            try:
                put(hello)
                self.assertEqual(strict_loads(child.stdout.readline()),"ready")
                put(dict(action="submit",answer="no"))
                retry = strict_loads(child.stdout.readline())
                self.assertEqual(retry["seq"],1)
                put(dict(verdict=j.event(reader,retry)))
                self.assertEqual(strict_loads(child.stdout.readline()),"continue")
                put(dict(action="submit",answer="ok"))
                receipt = strict_loads(child.stdout.readline())
                self.assertEqual(receipt["seq"],2)
                self.assertGreaterEqual(receipt["elapsed_ms"],retry["elapsed_ms"])
                verdict = j.event(reader,receipt)
                self.assertEqual(verdict,"complete")
                put(dict(verdict=verdict))
                self.assertEqual(child.wait(10),0)
            finally:
                watchdog.cancel()
                if child.poll() is None:
                    child.kill()
