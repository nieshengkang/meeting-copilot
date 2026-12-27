import test_inventory
import unittest
from copy import deepcopy

from approvals import SUBMITTERS
from controller import Controller
from parts import Root, index, pack, require_atomic, unpack
from stages import ORDER, POLICY
from test_authority import Management, _start, _peer
from wire import (BUSINESS, CONTROL, ROWS, Rejected, decode, encode, envelope,
                  frame, require, sha, unframe)


class Office(Management):
    """All approvals and read selections are issued outside the candidate."""
    def __init__(self):
        super().__init__()
        self.catalogue = {}
        self.history = {}
        self.allow = set()
        self.limits = dict(max_parts=500, max_rows=100000, max_bytes=128*1024**2)

    def __call__(self, operation, **kw):
        if operation == "current" and kw["purpose"] == "object":
            return deepcopy(self.catalogue[kw["object_ref"]])
        if operation == "current" and kw["purpose"] == "source":
            kw.pop("purpose")
            require((kw["scope"], kw["source"]["id"]) in self.allow)
            return kw
        if operation == "confirm":
            return deepcopy(self.history[kw["request"]["stage_no"]])
        return super().__call__(operation, **kw)

    def approve(self, grant, number, parents, root):
        self.issue(grant, number, parents, root.checksum)
        self.history[number] = dict(ticket=self.ticket, receipts=self.receipts)
        self.catalogue[root.name] = dict(scope=grant.scope, stage_no=number,
                                        parents=parents, root=root.record(), limits=self.limits.copy())


def domain(**kw):
    return dict(batch="bat", run="run", epoch=1, parents=[], **kw)


def describe(kind, files):
    return Root("obj_" + kind, kind, sha(files[0]), sum(map(len, files)),
                decode(files[0])["count"] if len(files) > 1 else 1, len(files) - 1)


def environment(office=None):
    from test_custody import store
    from test_guardian import protected
    office = office or Office()
    auth, link, _ = _start(office, scope=office.data["plan"]["scope"])
    journal = store(auth._w)
    guard = protected(auth._w)
    return Controller(auth, journal, guard), office, link


def issue(control, peer, kind, name=None, group="g1", columns=("proof",)):
    return control.authority.authorize(peer, *POLICY[kind], group, columns, kind=kind,
                                       object_ref=name or "obj_" + kind)


def transmit(control, office, kind, obj, *, chunk=None, mutate=None, role=None, group="g1",
             columns=("proof",), limit=None, prepare=None, stage_no=None):
    parents = control.parents(kind)
    chain = control.parents(kind, ticket=True)
    files = pack(kind, obj, batch="bat", run="run", epoch=1, parents=parents, chunk=chunk)
    root = describe(kind, files)
    runtime = getattr(control._records, "_managed", None)
    if runtime:
        descriptors = runtime.stage(kind, obj, chunk=chunk)
        require(descriptors == tuple((len(x),sha(x)) for x in files))
    number = len(control.sequence) + 1 if stage_no is None else stage_no
    for i, body in enumerate(files):
        if i == limit:
            break
        if mutate:
            body = mutate(i, body)
        with _peer(role or SUBMITTERS[kind][0], action=POLICY[kind][1],
                   kind=None if runtime else kind, body=None if runtime else body) as peer:
            permit = issue(control, peer, kind, group=group, columns=columns)
            if i == 0:
                if prepare:
                    prepare(control, peer, permit)
                office.approve(permit, number, chain, root)
            answer = control.submit(peer, permit)
            if i + 1 < len(files):
                require(answer["next"] == "part" and control.w.seq == number - 1)
    return root, answer


def read(control, office, kind, source, group="g1"):
    with _peer(SUBMITTERS[kind][0], action=POLICY[kind][1]) as peer:
        permit = issue(control, peer, kind, group=group)
        office.allow.add((permit.scope, "obj_" + source))
        return control.original(peer, permit, source)


def payload(kind):
    if kind == "S":
        return dict(selections=[dict(snapshot_ref="s1"), dict(snapshot_ref="s2")], links=[])
    if kind == "observations":
        return dict(raw=[dict(snapshot="s1"), dict(snapshot="s2")])
    return dict(step=kind)


def large(kind):
    key = "selections" if kind == "S" else "raw"
    return {key: [dict(snapshot_ref="s" + str(i), content="x" * (7 * 1024**2))
                  for i in range(5)]}


class Fragments(unittest.TestCase):
    def test_e1_lengths_depth_counts_and_duplicate_fields(self):
        for cap, business in ((CONTROL, False), (BUSINESS, True)):
            obj = dict(a="x" * (cap - 8))
            raw = frame(obj, business=business)
            self.assertEqual(len(raw), cap + 4)
            self.assertEqual(unframe(raw, business=business), obj)
            self.assertRaises(Rejected, frame, dict(a=obj["a"]+"x"), business=business)
            self.assertRaises(Rejected, unframe, raw+b"x", business=business)
        for body in (b'{"a":1,"a":2}', b'{"a":2.0}', b'{"a":9007199254740992}',
                     b'\xef\xbb\xbf{}', b'{}{}', b'{"a":"\xff"}'):
            self.assertRaises(Rejected, decode, body)
        value = {}
        for _ in range(15):
            value = {"v": value}
        self.assertEqual(decode(encode(value)), value)
        self.assertRaises(Rejected, encode, {"v": value})
        sample = decode(pack("A", {}, **domain())[0])
        sample.update(count=ROWS, records=[dict(id=f"r{i}", payload={}) for i in range(ROWS)])
        def parse():
            return envelope(encode(sample), kind="A", batch="bat", run="run", parents=[])
        self.assertEqual(parse()["count"], ROWS)
        sample["records"].append(dict(id="more", payload={}))
        sample["count"] += 1
        self.assertRaises(Rejected, parse)

    def test_e1_atomic_mapping_invalid_indices_and_parent_change(self):
        for kind in ("S", "observations", "tracks"):
            obj = payload(kind) if kind != "tracks" else dict(marks=[{"k": str(i)} for i in range(70)])
            obj["tag"] = "fixed"
            for chunk in (None, 350):
                files = pack(kind, obj, **domain(), chunk=chunk)
                self.assertEqual(unpack(describe(kind, files), files, **domain()), obj)
        self.assertGreater(len(files), 3)
        idx = decode(files[0])
        for key, value in (("index", True), ("offset", 1), ("count", 0),
                           ("length", BUSINESS+1), ("sha256", "a"*64)):
            changed = deepcopy(idx)
            changed["parts"][0][key] = value
            other = (encode(changed), *files[1:])
            self.assertRaises(Rejected, unpack, describe(kind, other), other, **domain())
        self.assertRaises(Rejected, unpack, describe(kind, files), files[:-1], **domain())
        self.assertRaises(Rejected, unpack, describe(kind, files), (files[0], *files[:0:-1]), **domain())
        self.assertRaises(Rejected, unpack, describe(kind, files), files, **(domain() | dict(parents=[{}])))
        self.assertRaises(Rejected, index, encode(idx | dict(id="bad")), describe(kind, files))
        self.assertRaises(Rejected, pack, "timing_collected", {}, **domain(), chunk=300)

    def test_e1_control_epoch_and_duplicate_or_reordered_rows(self):
        control = pack("start_quality", {"ref": "first"}, **domain())
        for prop in (dict(epoch=True), dict(epoch=2), dict(batch="other"),
                     dict(lane="synthetic"), dict(parents=[{}]), dict(payload=[])):
            other = (encode(decode(control[0]) | prop),)
            self.assertRaises(Rejected, unpack, describe("start_quality", other), other, **domain())
        files = pack("S", payload("S"), chunk=2000, **domain())
        for change in ("duplicate", "reordered", "missing", "smuggle"):
            row = decode(files[1])
            records = row["records"]
            if change == "duplicate":
                records[-1]["id"] = records[1]["id"]
            elif change == "reordered":
                records[1], records[2] = records[2], records[1]
            elif change == "missing":
                records[0]["payload"]["sizes"]["selections"] -= 1
            else:
                records[0]["payload"]["fixed"]["selections"] = []
            raw = encode(row)
            idx = decode(files[0])
            idx["parts"][0].update(sha256=sha(raw), length=len(raw))
            other = (encode(idx), raw)
            self.assertRaises(Rejected, unpack, describe("S", other), other, **domain())

    def test_e2_overlarge_single_and_combined_context(self):
        self.assertRaises(Rejected, pack, "S", dict(selections=[{"id":"x"*BUSINESS}]),
                          chunk=BUSINESS, **domain())
        self.assertRaises(Rejected, require_atomic, items="x"*(BUSINESS//2),
                          versions="y"*(BUSINESS//2), expectations={})

class Commits(unittest.TestCase):
    def test_e2_sealed_selection_and_observation_multi_read(self):
        control, office, link = environment()
        for kind in ("S",):
            obj = large(kind)
            root, result = transmit(control, office, kind, obj, chunk=9*1024**2)
            self.assertGreater(root.total, BUSINESS)
            self.assertEqual(root.parts, 5)
            next_kind = "A" if kind == "S" else "tracks"
            chain = control.parents(next_kind)
            self.assertIn(root.ref(), chain)
            self.assertTrue(read(control, office, next_kind, kind) == obj)
            recognized = [p for op, p in link.calls if op == "recognize" and
                          p["request"]["kind"] == kind]
            self.assertEqual(len(recognized), 1)
            self.assertEqual(recognized[0]["request"]["content_ref"], root.checksum)
            self.assertEqual(recognized[0]["root"], root.record())
        # The full A17 gate now requires observed material. Check the large
        # observation codec independently, and run the actual gate in test_flow.
        obj = large("observations")
        files = pack("observations",obj,chunk=9*1024**2,**domain())
        root = describe("observations", files)
        self.assertGreater(root.total,BUSINESS)
        self.assertTrue(unpack(root,files,**domain()) == obj)
        control.close("withdrawal")
        self.assertTrue(control.guard.wait())
        self.assertEqual(len(control.guard.snapshot()["affected"]), 1)
        self.assertRaises(Rejected, read, control, office, "tracks", "observations")

    def test_e2_substitution_after_recognition_denies_read(self):
        control, office, link = environment()
        transmit(control, office, "S", payload("S"), chunk=2048)
        ref = control._records.at("S").refs[1]
        slot = link.custody.files.files[ref + ".obj"]
        slot["data"] = slot["data"].replace(b"s1", b"s2")
        self.assertRaises(Rejected, read, control, office, "A", "S")
        self.assertTrue(control.guard.closed)

    def test_e1_missing_replaced_repeated_and_cross_group_fragments(self):
        obj = dict(selections=[dict(s=str(i)*250) for i in range(4)])
        for failure in ("skip", "wrong", "group", "duplicate", "different_root"):
            control, office, link = environment()
            raw = pack("S", obj, chunk=512, **domain())
            root, reply = transmit(control, office, "S", obj, chunk=512, limit=1)
            self.assertEqual(reply["next"], "part")
            self.assertEqual((control.w.seq, control.sequence), (0, ()))
            body = {"skip": raw[2], "duplicate": raw[0], "wrong": raw[1] + b" "}.get(failure, raw[1])
            if failure == "different_root":
                office.catalogue[root.name]["root"]["id"] = "next"
            with self.assertRaises(Rejected), _peer(action="admit", kind="S", body=body) as peer:
                grant = issue(control, peer, "S", group="g2" if failure == "group" else "g1")
                control.submit(peer, grant)
            self.assertTrue(control.guard.wait())
            self.assertTrue(control.w.closed)
            self.assertRaises(Rejected, transmit, control, office, "S", obj)
            self.assertFalse(any(op == "recognize" for op, _ in link.calls))
            held = [p for op,p in link.calls if op == "reserve" and p.get("category") == "action"]
            self.assertEqual(len(held), 1)

    def test_e2_excess_resource_request_denied_before_reservation(self):
        for key in ("max_bytes", "max_parts", "max_rows"):
            control, office, link = environment()
            office.limits[key] = 1
            obj = dict(selections=[dict(s=str(i)*250) for i in range(4)])
            self.assertRaises(Rejected, transmit, control, office, "S", obj, chunk=512)
            self.assertTrue(control.guard.wait())
            self.assertIn("obj_S", office.catalogue)
            self.assertTrue(any(p.get("purpose") == "object" for _,p in link.calls))
            self.assertFalse([p for op,p in link.calls if op == "reserve"])

    def test_e1_presealed_wrong_first_part_gets_no_interim_receipt(self):
        for fault in ("parent", "count", "repeat"):
            control, office, link = environment()
            obj = dict(selections=[dict(s=str(i)*250) for i in range(4)])
            files = list(pack("S", obj, chunk=512, **domain()))
            n = 2 if fault == "repeat" else 1
            wrong = decode(files[n])
            if fault == "parent":
                wrong["parents"] = [{"id":"origin", "sha256":"1"*64}]
            elif fault == "count":
                wrong["records"].append(dict(id="extra", payload={}))
                wrong["count"] += 1
            else:
                wrong["records"][0]["id"] = "metadata"
            files[n] = encode(wrong)
            idx = decode(files[0])
            idx["parts"][n-1].update(length=len(files[n]),sha256=sha(files[n]))
            files[0] = encode(idx)
            root = describe("S", files)
            for i in range(n):
                with _peer(action="admit", kind="S",body=files[i]) as peer:
                    p = issue(control, peer, "S")
                    if not i:
                        office.approve(p, 10, [], root)
                    self.assertEqual(control.submit(peer,p)["next"], "part")
            with self.assertRaises(Rejected), _peer(action="admit",kind="S",body=files[n]) as peer:
                control.submit(peer, issue(control, peer, "S"))
            self.assertTrue(control.guard.wait())
            self.assertEqual(control.w.seq, 0)
            self.assertEqual(len(control._pending.refs), n)

    def test_e3_stage_ticket_sequence_is_distinct_from_recognition_order(self):
        for final in (10, 19, 20):
            control, office, _ = environment()
            transmit(control, office, "S", payload("S"), stage_no=10)
            transmit(control, office, "A", payload("A"), stage_no=20)
            self.assertEqual(control.w.seq, 2)
            self.assertRaises(Rejected, transmit, control, office, "B", payload("B"), stage_no=final)
            self.assertTrue(control.guard.wait())
            self.assertEqual(control.w.seq, 2)

    def test_e3_both_lock_orders_without_freeze_authority_stop_at_p(self):
        for order in (ORDER, ("S", "B", "A", *ORDER[3:])):
            control, office, link = environment()
            for n, kind in enumerate(order[:8], 1):
                root, answer = transmit(control, office, kind, payload(kind))
                self.assertEqual(control.sequence, order[:n])
                self.assertEqual(control.w.seq, n)
                self.assertIsNone(answer["next"])
                self.assertEqual(office.history[n]["ticket"]["use_limit"], 1)
                if kind == "S":
                    with _peer(action="admit") as peer:
                        again = control.lookup(peer, issue(control, peer, kind), root)
                    self.assertEqual(again, answer)
                    self.assertEqual(control.w.seq, n)
            self.assertRaises(Rejected,transmit,control,office,"F",payload("F"))
            self.assertTrue(control.guard.wait())
            self.assertTrue(control.w.closed)
            self.assertEqual(len(control.guard.snapshot()["affected"]), 8)
            self.assertRaises(Rejected, control.active)
            self.assertEqual(len([1 for op,p in link.calls if op == "recognize"]), 8)

    def test_e3_wrong_replay_and_invalid_transition(self):
        for issue_type in ("replay", "skip", "wrong", "expired", "old"):
            control, office, link = environment()
            root, _ = transmit(control, office, "S", payload("S"))
            if issue_type == "replay":
                self.assertRaises(Rejected, transmit, control, office, "S", payload("S"))
            elif issue_type == "skip":
                # A valid authorization for a later stage is not an upstream receipt.
                with self.assertRaises(Rejected), _peer("Q", action="align", kind="L", body=b"{}") as peer:
                    control.submit(peer, issue(control, peer, "L"))
            else:
                if issue_type == "wrong":
                    root = Root(root.name, "S", "a"*64, root.total, 1, 0)
                elif issue_type == "expired":
                    office.history[1]["ticket"]["expires"] = link.utc_ms
                else:
                    office.history[1]["ticket"]["ticket_ref"] = "old"
                with self.assertRaises(Rejected), _peer(action="admit") as peer:
                    control.lookup(peer, issue(control, peer, "S"), root)
            self.assertTrue(control.guard.wait())
            self.assertTrue(control.guard.closed)
            self.assertEqual(len(control.guard.snapshot()["affected"]), 1)
            self.assertEqual(len([1 for op,p in link.calls if op == "recognize"]), 1)

    def test_e3_lost_receipt_revocation_before_and_after_recognition(self):
        for phase in ("before", "lost", "racing", "after"):
            control, office, link = environment()
            def interrupt(op, reply):
                if op == "recognize" and phase == "lost":
                    raise IOError("lost")
                if op == "recognize" and phase == "racing":
                    link.stop()
                if op == "confirm" and phase == "before":
                    office.blocked.add("S")
            link.mutate = interrupt
            if phase == "after":
                transmit(control, office, "S", payload("S"))
                control.close("withdrawal")
            else:
                self.assertRaises(Rejected, transmit, control, office, "S", payload("S"))
                self.assertFalse(control.sequence)
            self.assertEqual(control.guard.wait(), phase != "lost", phase)
            status = control.guard.snapshot()
            if phase == "lost":
                # The remote head is ahead. No stop confirmation or clean exit
                # can be inferred from the stale local anchor.
                self.assertEqual(status["failed"], ["stop"])
                self.assertIsNone(status["anchor"])
                self.assertIn("notify", status["receipts"])
            self.assertTrue(control.guard.closed)
            self.assertRaises(Rejected, transmit, control, office, "S", payload("S"))
            self.assertEqual(len([1 for op,p in link.calls if op == "recognize"]),
                             int(phase != "before"))
