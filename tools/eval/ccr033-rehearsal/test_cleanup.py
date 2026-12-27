"""E: the only disposals in this file are in a Python dictionary."""
import test_inventory
from copy import deepcopy
import unittest

from cleanup import arm, retire
from stages import ORDER
from test_authority import END, NOW, Management, _start
from test_custody import store, stage
from wire import Rejected, encode, require, sha
from witness import Witness


class OfficeExit:
    def __init__(self, link, reason="fault"):
        self.link = link
        self.reason = reason
        self.disposed = {}
        self.proofs = {}
        # Replay the management party's original request metadata. In particular
        # a lost reply does not lose the independent disposal chain.
        previous_call = link.call
        def capture(request):
            if request["operation"] == "dispose":
                self.request = deepcopy(request)
            return previous_call(request)
        link.call = capture
        self.first_hold = deepcopy(getattr(link, "first_hold", None))
        self.scope = deepcopy(next((p["scope"] for op, p in link.calls
                                    if op == "reserve" and p.get("purpose") == "exit_authority"), {}))
        self.deadline = self.scope.get("until")
        self.sign_at = link.utc_ms - link.error_ms
        self.quarantined = False
        self.fault = None
        self.previous, link.handler = link.handler, self
        self.rows = []
        for record, (_, p) in zip(link.occupation, (row for row in link.calls if row[0]=="reserve"),
                                  strict=True):
            file = p.get("purpose") == "custody"
            self.rows.append(dict(**record, category="custody" if file else "control",
                                  object_ref=p["object_ref"] if file else None))

    def __call__(self, op, **data):
        purpose, link = data.get("purpose"), self.link
        if op == "inventory":
            if purpose == "quarantine":
                self.quarantined = True
                return {}
            if purpose == "exit_grant":
                if not self.scope:
                    return {}
                grant = {k: v for k, v in self.scope.items() if k not in ("root", "registration", "limit")}
                grant.update(cut=data["cut"], issued=grant["first_access"], until=self.deadline,
                             reason=self.reason, isolation_ref="isolated", first_hold=self.first_hold,
                             stop_ref="stopped", revoked_ref="removed")
                return grant
            if purpose == "exit_register":
                rows = self.rows[:-1] if self.fault=="gap" else self.rows
                start = data["offset"]
                page = []
                for row in rows[start:start+64]:
                    ack = self.disposed.get(row["reservation"])
                    item = dict(row, state="disposed" if ack else "held", disposal=ack)
                    if ack and row["reservation"] in self.proofs:
                        item["proof"] = deepcopy(self.proofs[row["reservation"]])
                    page.append(item)
                return dict(cut=data["cut"], offset=start, rows=page, more=start+64<len(rows))
            if purpose == "exit_signatures":
                record = data["record"]
                rows = [dict(role=r, signer=self.scope[r], at=self.sign_at,
                             binding=sha(encode(record)), receipt="sign_"+r)
                        for r in ("D", "V", "manager")]
                if self.fault=="proxy":
                    rows[1]["signer"] = rows[0]["signer"]
                if self.fault=="stale":
                    rows[0]["binding"] = "0"*64
                if self.fault=="late":
                    rows[2]["at"] = self.deadline
                if self.fault=="unsigned":
                    rows.pop()
                return dict(record=record, signatures=rows, exit_ref="closed")
        if op == "dispose":
            binding = data["binding"]
            row = binding["item"]
            key = row["reservation"]
            require(key not in self.disposed and binding["expires"] > link.utc_ms)
            ack = self.disposed[key] = "done_"+key
            self.proofs[key] = {k:self.request[k] for k in ("nonce", "expected")}
            if self.fault == "delayed_disposal" and len(self.disposed) == len(self.rows):
                link.advance(10)
            at = link.utc_ms - link.error_ms
            self.proofs[key]["disposed_at"] = at
            if row["category"] == "custody":
                reg = link.custody
                ref = row["object_ref"]
                if self.fault!="residue":
                    reg.files.files.pop(ref+".obj", None)
                    reg.files.files.pop(ref+".tmp", None)
                reg.disposed[ref] = ack
            return dict(binding=binding, receipt=ack, disposed_at=at)
        return self.previous(op, **data)


def _begin(n, *, duration=90_000_000, error=0):
    office = Management()
    if n < 20:
        office.pilot(ORDER[:n])
    office.data["plan"]["cleanup_until"] = NOW + duration
    auth, link, _ = _start(office, scope=office.data["plan"]["scope"], error_ms=error)
    return auth, link


def stopped(n, *, cold=False, duration=90_000_000, error=0):
    auth, link = _begin(n, duration=duration, error=error)
    w = auth._w
    j = store(w)
    arm(w, auth._registration()[0])
    for i, node in enumerate(ORDER[:n]):
        body = j.stage(encode(dict(stage=node)), kind=node, category="sealed")
        action = w.call("reserve", purpose="stage", kind=node, number=i+1)
        terminal = (dict(request=dict(kind="verdict", stage_no=20), expires=END, budget_ms=0)
                    if i == 19 else {})
        w.call("recognize", **action, ticket_ref="ticket"+str(i), **terminal)
    if n < 20:
        stage(j, b"synthetic draft before recognition")
        w.call("reserve", purpose="unfinished")
    saved = w.anchor
    if n != 20:
        w.call("stop", reason="fault")
    office = OfficeExit(link, "final" if n==20 else "fault")
    if cold:
        w = Witness.recover(link, counter=link.counter, anchor=saved)
        j = store(w)
    return j, office


class Cleanup(unittest.TestCase):
    def test_signatures_cannot_predate_last_disposal_even_after_recovery(self):
        for cold in (False, True):
            for offset in (0, 10):
                journal, office = stopped(1, cold=cold)
                office.link.advance(10)
                office.sign_at += offset
                if offset:
                    report = retire(journal)
                    self.assertEqual(set(report["times"].values()), {office.link.utc_ms})
                else:
                    self.assertRaises(Rejected, retire, journal)
                    self.assertTrue(office.quarantined)
                    recovered = Witness.recover(office.link, anchor=journal.w.anchor,
                                                counter=office.link.counter)
                    self.assertRaises(Rejected, retire, store(recovered))

    def test_last_disposal_advances_inside_request_and_is_bound_on_recovery(self):
        for cold in (False, True):
            journal, office = stopped(1, cold=cold)
            office.fault = "delayed_disposal"
            self.assertRaises(Rejected, retire, journal)
            self.assertTrue(office.quarantined)
            self.assertEqual(len(office.rows), len(office.disposed))
            def recover():
                return store(Witness.recover(office.link, anchor=journal.w.anchor,
                                             counter=office.link.counter))
            self.assertRaises(Rejected, retire, recover())
            office.sign_at = office.link.utc_ms
            self.assertEqual(retire(recover())["times"]["manager"], office.sign_at)
            key = office.rows[-1]["reservation"]
            office.proofs[key]["disposed_at"] -= 10
            self.assertRaises(Rejected, retire, recover())

    def test_no_prior_disposal_when_independent_cleanup_root_is_empty(self):
        for cold in (False, True):
            auth, link = _begin(0)
            w = auth._w
            journal = store(w)
            key = arm(w, auth._registration()[0])
            w.call("stop", reason="fault")
            office = OfficeExit(link)
            if cold:
                journal = store(Witness.recover(link, anchor=w.anchor, counter=link.counter))
            office.disposed[key] = "claimed"
            self.assertEqual(journal.w.anchor["cleanup"], "0"*64)
            self.assertRaises(Rejected, retire, journal)
            self.assertTrue(office.quarantined)
            self.assertFalse(any(op == "dispose" for op, _ in link.calls))

    def test_recover_interrupted_dispositions_only_from_matching_chain(self):
        for corruption in (None, "receipt", "nonce", "root", "floor", "missing", "omit"):
            with self.subTest(corruption=corruption):
                journal, office = stopped(1)
                link = office.link
                def lose(op, reply):
                    if op == "dispose" and len(office.disposed) == 2:
                        raise OSError("lost reply")
                link.mutate = lose
                self.assertRaises(Rejected, retire, journal)
                self.assertEqual(len(office.disposed), 2)
                link.mutate = None
                office.quarantined = False
                key = next(iter(office.disposed))
                proof = office.proofs[key]
                if corruption == "receipt":
                    office.disposed[key] = "other"
                elif corruption == "nonce":
                    proof["nonce"] = "f"*32
                elif corruption == "root":
                    proof["expected"]["cleanup"] = "f"*64
                elif corruption == "floor":
                    proof["expected"]["floor"] += 1
                elif corruption == "missing":
                    del office.proofs[key]
                elif corruption == "omit":
                    del office.disposed[key]
                api = link.custody.files
                api.calls.clear()
                fresh = store(Witness.recover(link, anchor=link.state, counter=link.counter))
                if corruption:
                    self.assertRaises(Rejected, retire, fresh)
                    self.assertTrue(office.quarantined)
                    self.assertEqual(sum(op == "dispose" for op, _ in link.calls), 2)
                else:
                    report = retire(fresh)
                    self.assertEqual(report["record"]["disposed"], len(office.rows))
                    self.assertEqual(sum(op == "dispose" for op, _ in link.calls), len(office.rows))
                    self.assertEqual(report["record"]["root"], fresh.w.anchor["cleanup"])
                    self.assertEqual(retire(fresh), report)
                self.assertFalse(any(event[0]=="read" for event in api.calls))

    def test_e1_all_21_prefixes_and_cold_metadata_only(self):
        for i in range(21):
            with self.subTest(prefix=i):
                j, office = stopped(i, cold=i%2==0)
                api = office.link.custody.files
                api.calls.clear()
                report = retire(j)
                self.assertEqual(report["record"]["cut"]["seq"], i)
                self.assertEqual(report["record"]["expected"], len(office.rows))
                self.assertEqual(report["outcome"], "retired" if i==20 else "invalidated")
                self.assertEqual(set(report["times"]), {"D","V","manager"})
                self.assertFalse(api.files)
                self.assertFalse(any(evt[0]=="read" for evt in api.calls))
                self.assertRaises(Rejected, j.w.call, "current", purpose="recheck")
                self.assertRaises(Rejected, stage, j)

    def test_missing_extras_and_signatures_prevent_certification(self):
        for fault in ("gap","proxy","stale","late","unsigned","residue","foreign","unbound"):
            with self.subTest(fault=fault):
                j, office = stopped(1)
                office.fault = fault
                if fault == "foreign":
                    office.link.custody.files.create("unknown.tmp")
                if fault == "unbound":
                    office.rows[0]["request"] = "0"*64
                self.assertRaises(Rejected, retire, j)
                self.assertTrue(office.quarantined)
                if fault in ("gap","foreign","unbound"):
                    self.assertFalse(office.disposed)

    def test_shorter_limit_and_day_boundary(self):
        for n in (5,86_400_000):
            j, office = stopped(0, duration=5 if n == 5 else 90_000_000)
            anchor = j.w.anchor
            office.link.advance(n)
            cold = Witness.recover(office.link, counter=office.link.counter, anchor=anchor)
            self.assertRaises(Rejected, retire, store(cold))
            self.assertFalse(office.disposed)
            self.assertTrue(office.quarantined)

    def test_no_business_objects_before_first_admission(self):
        auth, link = _begin(0)
        w = auth._w
        j = store(w)
        data = auth._registration()[0]
        self.assertRaises(Rejected, arm, w, dict(data, roles=dict(data["roles"], D="substitute")))
        self.assertEqual(arm(w, data), "held_1")
        self.assertRaises(Rejected, arm, w, data)
        w.call("stop", reason="fault")
        OfficeExit(link)
        self.assertEqual(retire(j)["record"]["disposed"], 1)  # the original control hold only

    def test_a22_requires_the_first_reserve_before_all_other_occupancy(self):
        for pending in (False, True):
            auth, link = _begin(0)
            w = auth._w
            j = store(w)
            if pending:
                w.call("reserve", purpose="unfinished")
                self.assertRaises(Rejected, arm, w, auth._registration()[0])
            w.call("stop", reason="fault")
            office = OfficeExit(link)
            self.assertRaises(Rejected, retire, j)
            self.assertTrue(office.quarantined)
            self.assertFalse(office.disposed)

    def test_hot_and_cold_exit_grant_cannot_replace_the_signers_or_window(self):
        for cold in (False, True):
            for key in ("D", "V", "manager", "cleanup_ref", "first_access", "scope", "baseline",
                        "until", "first_hold", "nonce", "reanchored"):
                with self.subTest(cold=cold, change=key):
                    j, office = stopped(0, cold=cold, duration=7)
                    if key == "first_hold":
                        office.first_hold = None
                    elif key == "nonce":
                        office.first_hold["nonce"] = "a"*32
                    elif key == "reanchored":
                        # Replace even the pre-signed policy and first inventory hash.
                        # The independently stopped occupancy root must still disagree.
                        office.scope["manager"] = "replacement"
                        first = office.first_hold
                        first["fields"]["scope"] = office.scope
                        first["fields"]["digest"] = sha(encode(dict(
                            domain=office.link.domain, scope=office.scope)))
                        office.rows[0]["request"] = sha(encode(first))
                    elif key == "until":
                        office.deadline += 86_400_000
                        office.link.advance(8)
                    elif key == "first_access":
                        office.scope[key] = office.link.state["stopped_at"] - 1
                    else:
                        office.scope[key] = "05.5" if key == "scope" else "replacement"
                    self.assertRaises(Rejected, retire, j)
                    self.assertTrue(office.quarantined)
                    self.assertFalse(office.disposed)

    def test_signing_must_be_provably_in_the_past(self):
        for cold in (False, True):
            j, office = stopped(1, cold=cold, error=8)
            now = j.w.cleanup_now()
            self.assertLess(now.lower, now.upper)
            office.sign_at = now.lower + 1
            self.assertRaises(Rejected, retire, j)
            self.assertTrue(office.quarantined)
            j, office = stopped(1, cold=cold, error=8)
            at = j.w.cleanup_now().lower
            office.sign_at = at
            self.assertEqual(retire(j)["times"], dict(D=at, V=at, manager=at))
