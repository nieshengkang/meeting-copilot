"""Synthetic-only exact limits, position round-trips, and connected components."""
from copy import deepcopy
import unittest

from contracts import ContractError
from partition import partition, verify_snapshot
from snapshot import Locator, validate_snapshot


def record(n=0, meetings=3):
    def meeting(i):
        start = (10 - i) * 100000
        return dict(id=f"M{n}_{i}", started_at=start, ended_at=start + 50000,
                    status="ended", source_mode="live",
                    rows=[dict(id=f"U{n}_{i}", speaker="S", start_ms=0, text="示例")])

    doc = dict(id=f"D{n}", kb_id="K", family=f"F{n}", version="V1", filename="N",
               updated_at=100, enabled=True, status="ready",
               chunks=[dict(id=f"B{n}", chunk_index=0, heading="示例", text="条款")])
    source = dict(topic="示例", timepoint=1100000,
                  meetings=[meeting(i) for i in range(meetings)], documents=[doc])
    return dict(snapshot_ref=f"S{n}", input=source, group=f"G{n}", partition="holdout",
                reason="R", chain=f"C{n}" if meetings > 1 else None, questions=[],
                diagnosed=False, exposed=False, revoked=False, replay_of=None)


def admitted(rows, links=()):
    return partition(rows, links, batch="B31", run="R31")


class SnapshotLimits(unittest.TestCase):
    def test_dimension_limits(self):
        for field, limit in [("meetings", 8), ("documents", 3), ("rows", 6000),
                             ("speech", 240000), ("chunks", 400), ("total", 600000),
                             ("topic", 60)]:
            for n in (limit, limit + 1):
                with self.subTest(boundary=field, size=n):
                    s = record(meetings=1)["input"]
                    m, d = s["meetings"][0], s["documents"][0]
                    if field == "meetings":
                        s = record(meetings=n)["input"]
                    if field == "documents":
                        s["documents"] = [record(i)["input"]["documents"][0] for i in range(n)]
                    if field == "rows":
                        m["rows"] = [dict(m["rows"][0], id=f"X{i}") for i in range(n)]
                    if field == "chunks":
                        d["chunks"] = [dict(d["chunks"][0], id=f"X{i}", chunk_index=i)
                                       for i in range(n)]
                    if field == "speech":
                        m["rows"][0]["text"] = "👋" * (n // 2) + "a" * (n % 2)
                    if field == "total":
                        d["chunks"][0]["text"] = "b" * (n - 2)
                    if field == "topic":
                        s["topic"] = "👋" * (n // 2) + "a" * (n % 2)
                    if n == limit:
                        self.assertIs(s, validate_snapshot(s))
                    else:
                        with self.assertRaises(ContractError):
                            validate_snapshot(s)

    def test_eligibility_versions_and_order(self):
        original = record()["input"]
        docs = original["documents"]
        docs += [record(i)["input"]["documents"][0] for i in (1, 2)]
        docs[2].update(family=docs[0]["family"], version="V2")
        blocks = docs[0]["chunks"]
        blocks.insert(0, dict(blocks[0], id="Z", chunk_index=1))
        main = original["meetings"][0]
        main["rows"].append(dict(main["rows"][0], id="other", speaker="S2"))
        unchanged = deepcopy(original)
        validate_snapshot(original)
        self.assertEqual(original, unchanged)
        for change in (
            lambda s: s.update(topic=" \t"),
            lambda s: s.update(timepoint=1000),
            lambda s: s.update(timepoint=True),
            lambda s: s.update(timepoint=9_000_000_000_000_000),
            lambda s: s.update(answer="no"),
            lambda s: s["meetings"][1].update(started_at=1000000, ended_at=1000500),
            lambda s: s["meetings"][0].update(source_mode="replay"),
            lambda s: s["meetings"][0].update(status="active"),
            lambda s: s["meetings"][0]["rows"][0].update(start_ms=51000),
            lambda s: s["meetings"][0]["rows"][0].update(text="\ud800"),
            lambda s: s["documents"][1].update(kb_id="other"),
            lambda s: s["documents"][1].update(updated_at=1100001),
            lambda s: s["documents"][2].update(version="V1"),
            lambda s: s["documents"][0]["chunks"][0].update(chunk_index=2),
            lambda s: s["documents"][0]["chunks"][0].update(chunk_index=0),
            lambda s: s["documents"][0]["chunks"][0].update(id="other"),
            lambda s: s["documents"][0].update(enabled=1),
            lambda s: s["documents"][0].update(filename="原文.txt"),
        ):
            with self.subTest(change=change), self.assertRaises(ContractError):
                data = deepcopy(original)
                change(data)
                validate_snapshot(data)

    def test_unicode_boundaries(self):
        data = record()["input"]
        data["documents"][0]["chunks"][0]["text"] = "a😁e\u0301aa"
        loc = Locator(data)
        pos = loc.find_unique("B0", "😁e\u0301")
        self.assertEqual((pos["start"], pos["end"]), (1, 4))
        dom = loc.dom_range(pos)
        self.assertEqual(dom["end"], 5)
        self.assertEqual(loc.from_dom(dom), pos)
        self.assertEqual(loc.read(dict(pos, start=5, end=6)), "a")
        for f in (
            lambda: loc.find_unique("B0", "a"),
            lambda: loc.find_unique("B0", "é"),
            lambda: loc.from_dom(dict(dom, start=2)),
            lambda: loc.read(dict(pos, version="V2")),
            lambda: loc.read(dict(pos, start=4)),
            lambda: loc.read(dict(pos, end=7)),
            lambda: loc.read(dict(pos, start=False)),
        ):
            with self.assertRaises(ContractError):
                f()


class PartitionTests(unittest.TestCase):
    def test_transitive_and_late_links(self):
        a, b, c = [record(i, meetings=1) for i in range(3)]
        a["questions"] = b["questions"] = ["Q"]
        b["group"] = a["group"]
        c["partition"] = "reserve"
        original = admitted([a, b, c])
        verify_snapshot(original)
        linked = deepcopy(original)
        linked["links"].append(dict(left="S1", right="S2", relation="related"))
        with self.assertRaises(ContractError):
            verify_snapshot(linked)
        linked["links"][0]["relation"] = "unknown"
        with self.assertRaises(ContractError):
            verify_snapshot(linked)
        c["input"]["documents"][0].update(family="F1", version="V2")
        with self.assertRaises(ContractError):
            admitted([a, b, c])
        self.assertEqual(original["selections"][2]["input"]["documents"][0]["family"], "F2")

    def test_crossing_and_pollution(self):
        for change in (
            lambda b: b.update(chain="C0"),
            lambda b: b.update(questions=["Q"]),
            lambda b: b.update(group="G0"),
            lambda b: b["input"]["meetings"].append(record()["input"]["meetings"][-1]),
            lambda b: b["input"]["documents"][0].update(id="D0", version="V2"),
            lambda b: b.update(diagnosed=True),
            lambda b: b.update(exposed=True),
            lambda b: b.update(revoked=True),
        ):
            a, b = record(), record(1)
            a["questions"] = ["Q"]
            b["partition"] = "reserve"
            change(b)
            with self.assertRaises(ContractError):
                admitted([a, b])
        with self.assertRaises(ContractError):
            admitted([dict(record(meetings=1), chain="C")])
        with self.assertRaises(ContractError):
            admitted([record(), dict(record(1), group="G0")])
