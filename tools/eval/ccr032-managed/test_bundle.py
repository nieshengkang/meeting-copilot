import copy
from pathlib import Path
import subprocess
import sys
import unittest

from algorithms import call
from bundle import DISTRIBUTION, FROZEN, algorithms_source, verify_distribution, verify_inventory
from wire import Rejected, collect, decode, encode, envelope, frame, receive, sha, unframe


class BundleTests(unittest.TestCase):
    def test_frozen_sources_and_closed_distribution(self):
        files = algorithms_source()
        self.assertEqual(len(files), 11)
        for name in FROZEN:
            corrupt = dict(files)
            corrupt[name] = files[name][:-1] + b"x"
            self.assertRaises(Rejected, verify_inventory, corrupt, FROZEN, FROZEN)
        inventory = {name: name.encode() for name in DISTRIBUTION}
        record = dict(lane="synthetic", files={k: (len(d), sha(d)) for k, d in inventory.items()},
                      python="3.13.14", node="22.23.2", playwright="1.66.0-alpha-2026-11-18")
        verify_distribution(inventory, record)
        self.assertEqual(len(inventory), 43)
        for extra in ("test_bundle.py", "cli.py", "real.flag"):
            self.assertRaises(Rejected, verify_distribution, {**inventory, extra: b""}, record)
        for k in ("lane", "playwright", "node", "python"):
            self.assertRaises(Rejected, verify_distribution, inventory, dict(record, **{k: "holdout"}))

    def test_no_old_entrypoints(self):
        for name in ("header", "packet", "decode", "split_rows", "adapt", "compile_master",
                     "tracks", "freeze", "partition", "_observation", "reconcile", "Judge"):
            with self.assertRaisesRegex(Rejected, "DENIED"):
                call(name, {})
        self.assertEqual(call("strict_loads", b'{"i":9}'), {"i": 9})
        self.assertEqual(call("digest", {"b": 4, "a": 1}), sha(b'{"a":1,"b":4}'))

    def test_wire_canonical_limits(self):
        self.assertEqual(decode(encode({"s": "😃"})), {"s": "😃"})
        for bad in (b'\xef\xbb\xbf{}', b'{"n":1.0}', b'{"i":NaN}', b'{"n":1,"\\u006e":2}',
                    b'\xff', b'{"k":"\\udfff"}', b'{"n":9007199254740992}', b'[]', b'{}{}',
                    b'{"k":' * 17 + b'0' + b'}' * 17):
            self.assertRaises(Rejected, decode, bad)
        obj = {"s": "a" * (65536 - 8)}
        data = frame(obj)
        self.assertEqual(unframe(data), obj)
        for bad in (data[1:], data[:-1], data + b'X', b"\0\0\0\0"):
            self.assertRaises(Rejected, unframe, bad)
        obj["s"] += "b"
        self.assertRaises(Rejected, frame, obj)
        self.assertEqual(unframe(frame(obj, business=True), business=True), obj)
        sizes = []

        def bad_length(n):
            sizes.append(n)
            return (33554433).to_bytes(4, "big")

        self.assertRaises(Rejected, receive, bad_length, business=True)
        self.assertEqual(sizes, [4])

    def test_envelope_lane_and_index(self):
        opts = dict(batch="batch", run="run", kind="S", parents=[])
        packet = dict(schema="ccr031/1", lane="synthetic", revision=1, **opts, count=1)
        parts = [encode(dict(packet, records=[dict(id=i, payload={})])) for i in ("a", "b")]
        idx = dict(count=2, parts=[dict(index=i, count=1, offset=i, sha256=sha(d), length=len(d))
                                   for i, d in enumerate(parts)])
        frozen = encode(idx)
        rows = collect(frozen, sha(frozen), parts, **opts)
        self.assertEqual([r["id"] for r in rows], ["a", "b"])
        from tempfile import TemporaryDirectory
        from test_custody import Exercise, ticket
        with TemporaryDirectory() as directory:
            root = Path(directory)
            x = Exercise(root, batch="batch", run="run")
            entry = ticket(x.stages, "S")
            x.tickets[entry["ticket_ref"]] = entry
            def store(pieces):
                return x.stages.commit("S", frozen, parts=pieces, index_sha=sha(frozen),
                                       ticket_ref=entry["ticket_ref"], subject="D", grant="grant1")
            for bad in (parts[:-1], parts[::-1], parts + [parts[0]]):
                with self.assertRaises(Rejected):
                    store(bad)
                self.assertEqual(x.journal.inventory()["committed"], 0)
            receipt = store(parts)
            self.assertEqual(receipt["sha256"], sha(frozen))
            self.assertEqual(x.journal.read_index(receipt), rows)
            child = x.commit("A", dict(example="locked"))
            self.assertTrue(x.journal.read(child))
            (root / ("piece" + receipt["id"] + "_1")).write_bytes(parts[0])
            self.assertRaises(Rejected, x.journal.read_index, receipt)
            self.assertRaises(Rejected, x.journal.read, child)
        for mutation in (parts[:-1], parts[::-1], [parts[1]] * 2, [parts[0], parts[1] + b" "]):
            self.assertRaises(Rejected, collect, frozen, sha(frozen), mutation, **opts)
        changed = copy.deepcopy(idx)
        changed["parts"][0]["sha256"] = "a" * 64
        self.assertRaises(Rejected, collect, encode(changed), sha(frozen), parts, **opts)
        for key, val in (("lane", "holdout"), ("grant", True), ("revision", True), ("batch", "w")):
            changed = decode(parts[0])
            changed[key] = val
            self.assertRaises(Rejected, envelope, encode(changed), **opts)

    def test_legacy_denial_and_schedule_agree_in_separate_interpreter(self):
        # Only a test process imports CCR-031 fixtures. No test path enters the loader.
        legacy = Path(__file__).resolve().parents[1] / "ccr030-holdout"
        program = """
import json
from contracts import ContractError, header
from test_timing import vector
try:
    header(dict(schema='ccr031/1',lane='holdout',batch='b',run='r',kind='S',revision=1,
                parents=[],count=0,records=[]))
except ContractError as exc:
    assert exc.code == 'DENIED'
else:
    raise AssertionError('legacy accepted holdout')
m,p,c,_=vector()
print(json.dumps(dict(m=m,p=p,c=c)))
"""
        data = decode(subprocess.check_output([sys.executable, "-B", "-c", program], cwd=legacy))
        self.assertEqual(call("schedule", data["m"], data["c"]), data["p"])
