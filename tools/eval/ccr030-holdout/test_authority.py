import os
from pathlib import Path
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from authority import ACTIONS, Grant, Identity, ROLES, Scope, SyntheticRegistry
from contracts import fields, packet
from lifecycle import Batch

START = 1767225600000
DAY = 86400000
SCOPE = Scope("g","v","review",frozenset({"item"}))


def who(role):
    return Identity("account"+role,"device")


def approval(tick=None, *, exclude=None, groups=("g",), batch="b", prefix="account", grant_end=START+60*DAY):
    roles = {r:prefix+r for r in ROLES}
    grants = [Grant(roles[role],stage,action,group,source,"v","review",SCOPE.columns,
                    START,grant_end,1)
              for action,(allowed,stages) in ACTIONS.items() for stage in stages
              for role in allowed for group in groups for source in ("m1","m2") if (role,source)!=exclude]
    return SyntheticRegistry(batch=batch,device="device",roles=roles,groups={k:["m1","m2"] for k in groups},
                             start=START,expires=START+60*DAY,epoch=1,
                             attestations=("rights","chair"),grants=grants,
                             clock=lambda: START if tick is None else tick[0])


def blob(kind="S", value=1, parents=()):
    return packet(kind,[dict(id="item", payload={"item":value})],batch="b",run="r",parents=parents)


def validate(obj):
    for row in obj["records"]:
        fields(row["payload"],"item")


def admit(b):
    rec=b.commit(who("D"),"admit",SCOPE,"src",blob(),"S",[],validate)
    b.advance(who("D"),"admit",SCOPE,rec)
    return rec


def cleanup(b):
    if b.stage=="closed":
        return
    b.stop(who("D"))
    b.dispose(who("D"))
    b.dispose(who("V"))


class RightsTests(unittest.TestCase):
    def new(self, **kw):
        b=Batch(approval(**kw),"r")
        self.addCleanup(cleanup,b)
        return b

    def test_intersection(self):
        b=self.new()
        self.assertEqual(b._guard(who("D"),"admit",SCOPE),"D")
        for claimant in (who("V"),who("A"),Identity("accountD","elsewhere"),
                         Identity("accountD","device",False)):
            with self.assertRaisesRegex(ValueError,"DENIED"):
                b._guard(claimant,"admit",SCOPE)
        for bad in [Scope("x","v","review",SCOPE.columns),Scope("g","v2","review",SCOPE.columns),
                    Scope("g","v","copy",SCOPE.columns),Scope("g","v","review",frozenset({"raw"}))]:
            with self.assertRaisesRegex(ValueError,"DENIED"):
                b._guard(who("D"),"admit",bad)
        with self.assertRaises(ValueError):
            self.new(exclude=("D","m2"))._guard(who("D"),"admit",SCOPE)
        admit(b)
        with self.assertRaises(ValueError):
            b._guard(who("D"),"admit",SCOPE)
        with self.assertRaises(ValueError):
            b.commit(who("A"),"lock",SCOPE,"lock",blob("B"),"B",[],validate)
        with self.assertRaises(ValueError):
            b.approve_synthetic(None)
        with self.assertRaises(ValueError):
            b.registry.verify(who("A"),"lock",SCOPE,"admitted",2)

    def test_fresh_copy_and_no_link(self):
        b=self.new()
        v=b.vault
        for path in ("../msg-x",r"\\server\share",r"C:\outside",":alternate"):
            with self.assertRaises(ValueError):
                b.pickup(who('D'),SCOPE,path)
        p=v.inbox/"msg-x"
        p.write_bytes(blob())
        try:
            alias=v.inbox/"msg-y"
            os.link(p,alias)
            try:
                with self.assertRaises(ValueError):
                    b.pickup(who('D'),SCOPE,"x")
            finally:
                alias.unlink()
            with p.open("r+b") as sender:
                b.commit(who("D"),"admit",SCOPE,"src",b.pickup(who('D'),SCOPE,"x"),"S",[],validate)
                sender.write(blob(value=2))
            self.assertEqual(b.read(who("D"),"admit",SCOPE,"S"),blob())
        finally:
            p.unlink()

    def test_race_replay(self):
        b=self.new()
        barrier=threading.Barrier(2)
        def write(i):
            barrier.wait()
            try:
                return b.commit(who("D"),"admit",SCOPE,"x",blob(value=i),"S",[],validate)
            except ValueError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            wins=list(pool.map(write,[1,2]))
        self.assertEqual(sum(bool(x) for x in wins),1)
        winner=next(i for i in range(2) if wins[i])
        repeat=b.commit(who("D"),"admit",SCOPE,"x",blob(value=winner+1),"S",[],validate)
        self.assertEqual(repeat,wins[winner])
        self.assertEqual(len(b.vault.inventory()),1)
        with self.assertRaises(ValueError):
            b.commit(who("D"),"admit",SCOPE,"y",blob(),"S",["x"],validate)
        with self.assertRaises(ValueError):
            b.commit(who("D"),"admit",SCOPE,"y",blob(),"S",["unknown"],validate)

    def test_swap_and_tamper(self):
        b=self.new()
        v=b.vault
        admit(b)
        (v.root/"obj-1").write_bytes(blob(value=9))
        with self.assertRaises(ValueError):
            v.inventory()
        with tempfile.TemporaryDirectory() as root:
            alternate=Path(root)
            prior=v.inbox
            v.inbox=alternate
            try:
                with self.assertRaises(ValueError):
                    b.pickup(who('D'),SCOPE,"x")
            finally:
                v.inbox=prior

    def test_shorter_window_and_duplicate_role(self):
        import stat
        from types import SimpleNamespace
        from store import _plain
        tick=[START]
        b=self.new(tick=tick,grant_end=START+5)
        tick[0]+=5
        with self.assertRaises(ValueError):
            admit(b)
        self.assertEqual(b.stage,"cleanup_only")
        with self.assertRaises(ValueError):
            SyntheticRegistry(batch="b", device="device", roles={r:"same" for r in ROLES},
                              groups={}, grants=[], start=START, expires=START+1, epoch=1,
                              attestations=("rights","chair"))
        self.assertFalse(_plain(SimpleNamespace(st_mode=stat.S_IFDIR,st_file_attributes=0x400)))
