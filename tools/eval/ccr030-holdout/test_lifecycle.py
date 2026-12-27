import threading
import unittest

from lifecycle import Batch
from test_authority import START, DAY, approval, who, blob, validate, SCOPE, admit, cleanup


class Shutdown(unittest.TestCase):
    def setUp(self):
        self.clock=[START]
        self.b=Batch(approval(self.clock),"r")
        self.addCleanup(cleanup,self.b)

    def test_idle_stop_and_inflight(self):
        b=self.b
        inactive=threading.Event()
        with self.assertRaises(ValueError):
            with b.session(who("D"),"admit",SCOPE,inactive.set,.02):
                with self.assertRaises(ValueError):
                    b.stop(who("Y"))
                threading.Thread(target=b.stop,args=(who("D"),)).start()
                self.assertTrue(inactive.wait(1))
        self.assertTrue(b.invalidated)
        self.assertEqual(b.stage,"cleanup_only")
        with self.assertRaises(ValueError):
            admit(b)

    def test_loss_before_receipt(self):
        b=self.b
        save=b.vault._write_new
        def abort(name, data, guard):
            if name=="commit-1":
                b.stop(who("D"))
            save(name,data,guard)
        b.vault._write_new=abort
        with self.assertRaises(ValueError):
            admit(b)
        self.assertEqual(b.recover(),0)
        self.assertTrue(b.interrupted)
        self.assertFalse((b.vault.root/"commit-1").exists())

    def test_revoke_after_publish(self):
        b=self.b
        admit(b)
        b.stop(who("D"))
        with self.assertRaises(ValueError):
            b.vault.read("src",lambda:True)
        self.assertEqual(b.recover(),1)
        self.assertTrue(b.invalidated)
        with self.assertRaises(ValueError):
            b.commit(who("A"),"lock",SCOPE,"a",blob("A"),"A",[],validate)

    def test_lease_boundary_and_rollback(self):
        b=self.b
        self.clock[0]=START+30*DAY-1
        b._guard(who("D"),"admit",SCOPE)
        self.clock[0]+=1
        with self.assertRaises(ValueError):
            b._guard(who("D"),"admit",SCOPE)
        self.clock[0]=START
        with self.assertRaises(ValueError):
            b._guard(who("D"),"admit",SCOPE)
        self.clock[0]=START+30*DAY
        self.assertTrue(b.registry.interrupt.is_set())

    def test_unfinished_purge_is_not_clean(self):
        b=self.b
        admit(b)
        p=b.vault.inbox/"msg-leftover"
        p.write_bytes(b"unowned")
        b.stop(who("D"))
        with self.assertRaises(ValueError):
            b.dispose(who("X"))
        with self.assertRaises(ValueError):
            b.vault.purge()
        self.assertEqual(b.dispose(who("V")),"cleanup_only")
        with self.assertRaises(ValueError):
            b.dispose(who("D"))
        self.assertTrue(p.exists())
        p.unlink()
        self.clock[0]+=DAY
        self.assertEqual(b.dispose(who("D")),"closed")
        self.assertFalse(b.vault.root.exists())

    def test_late_disposal_stays_overdue(self):
        b=self.b
        admit(b)
        b.stop(who("D"))
        self.clock[0]+=DAY+1
        self.assertEqual(b.dispose(who("D")),"cleanup_overdue")
        self.assertEqual(b.dispose(who("V")),"cleanup_overdue")
        self.assertFalse(b.vault.root.exists())

    def test_parent_chain_visibility_and_writer(self):
        b = self.b
        with self.assertRaises(ValueError):
            Batch(b.registry,"r")
        rec=b.commit(who("D"),"admit",SCOPE,"src",blob(),"S",[],validate)
        with self.assertRaises(ValueError):
            b.commit(who("D"),"admit",(SCOPE,),"src",blob(),"S",[],validate)
        b.advance(who("D"),"admit",SCOPE,rec)
        a=b.commit(who("A"),"lock",SCOPE,"a",blob("A",parents=[rec.ref()]),"A",["src"],validate)
        with self.assertRaises(ValueError):
            b.advance(who("A"),"lock",SCOPE,a)
        with self.assertRaises(ValueError):
            b.commit(who("B"),"lock",SCOPE,"b",blob("B"),"B",[],validate)
        # The Forms controller projects S, raw packets may contain sampling metadata.
        for key in ("A","absent","S"):
            with self.assertRaisesRegex(ValueError,"DENIED"):
                b.read(who("B"),"lock",SCOPE,key)
        with self.assertRaises(ValueError):
            b.vault.read("a", lambda: True)

    def test_journal_identity(self):
        b=self.b
        admit(b)
        path=b.vault.root/"commit-1"
        raw=path.read_bytes()
        for changed in (raw+b" ",raw.replace(b'"seq": 1',b'"seq": true')):
            path.write_bytes(changed)
            with self.assertRaises(ValueError):
                b.vault.inventory()
        path.write_bytes(raw)
        (b.vault.root/"obj-1").write_bytes(b"broken")
        b.vault._chain.clear()  # simulate loss of the writer's volatile index
        self.assertEqual(b.recover(),1)
        self.assertTrue(b.vault.retired)
        with self.assertRaises(ValueError):
            b.read(who("D"),"admit",SCOPE,"S")

    def test_expiry_at_entry(self):
        self.clock[0]+=30*DAY
        with self.assertRaises(ValueError):
            admit(self.b)
        self.assertEqual(self.b.stage,"cleanup_only")
        self.assertTrue(self.b.invalidated)

    def test_watchdog_terminates_blocked_process_on_loss(self):
        import subprocess
        import sys
        proc=subprocess.Popen([sys.executable,"-I","-B","-c","import time; time.sleep(30)"],
                              stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            with self.assertRaises(ValueError):
                with self.b.session(who("D"),"admit",SCOPE,proc.kill,period=.05):
                    self.clock[0]=START-1
                    self.assertNotEqual(proc.wait(timeout=2),0)
            self.assertTrue(self.b.invalidated)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            self.clock[0]=START
