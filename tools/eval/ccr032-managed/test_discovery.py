"""Synthetic intake and authoring only. No product output or external directory."""
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from random import Random
import json
import subprocess
import sys
import unittest

from admission import admit, allocation
from algorithms import call
from calibration import spec, validate_calibration
from discovery import Discovery
from gold import MINIMUM, build, verify
from wire import Rejected, encode, sha


@lru_cache(maxsize=1)
def _samples():
    # Generate only the previously published synthetic vectors. Do not import
    # the legacy synthetic controller or its mocks into any managed process.
    folder = Path(__file__).resolve().parent.parent / "ccr030-holdout"
    source = ("from test_manifest import sample; import json; "
              "print(json.dumps([sample(i) for i in range(12)], ensure_ascii=True))")
    output = subprocess.check_output([sys.executable, "-B", "-E", "-s", "-c", source],
                                     cwd=folder)
    return json.loads(output)


def sample(n):
    row, events = deepcopy(_samples()[n])
    for event in events:
        for key in ("object", "action", "scope", "condition", "unit", "version", "purpose",
                    "lifecycle", "chain", "expected"):
            event.pop(key, None)
        proof = event["evidence"]
        event["semantic"] = dict(object=proof, action=proof, scope=proof, purpose=proof,
                                 lifecycle=proof, condition=[], unit=[], version=[])
        if event["kind"] == "case":
            text = row["input"]["meetings"][0]["rows"][int(event["id"].split("_")[-1])]["text"]
            sep, then = text.index("，"), text.index("应")
            event["criteria"] = dict(precondition=[dict(proof[0], end=sep)],
                                     operation=[dict(proof[0], start=sep+1, end=then)],
                                     expected=[dict(proof[0], start=then)], evidence=proof)
    return row, events


def proof(rows, links=()):
    sources = {}
    for row in rows:
        data = row["input"]
        ids = [v["id"] for v in data["meetings"] + data["documents"]]
        sources[row["snapshot_ref"]] = dict(source_refs=ids, digest=sha(encode(data)), copy_version="v1")
    return dict(mode="engineering", batch="batch1", run="run1", domain="simulation",
                start=0, end=1200000, custody_ref="D1", fidelity_ref="V1", exclusions_ref="E1",
                excluded=["known56", "zero_match"], sources=sources, allocation=allocation(rows, links),
                reserves=[r["group"] for r in rows if r["partition"] == "reserve"], losses=[])


def intake(rows, *, attestation=None, links=()):
    registration = proof(rows, links) if attestation is None else attestation
    return admit(rows, batch="batch1", run="run1", read_proof=lambda: registration, links=links)


def paired(samples):
    s = intake([row for row, _ in samples])
    discovery = Discovery(s, lambda role: "person" + role)
    for side in "AB":
        rows = [dict(snapshot_ref=r["snapshot_ref"], events=[dict(e, id=side+e["id"]) for e in group])
                for r, group in samples if r["partition"] == "holdout" and not r["replay_of"]]
        discovery.lock(side, rows)
    return s, discovery


def complete(samples):
    s, d = paired(samples)
    groups = d.compare()["groups"]
    d.align([item["id"] for item in groups if not item["reasons"]])
    d.resolve([])
    labels = d.labels()
    rng = Random(312)
    g, m = build(s, labels, allocate=lambda _: rng.randbytes(16).hex())
    return s, g, m, labels


@lru_cache(maxsize=1)
def _fixture():
    return complete([sample(i) for i in range(10)])


def assembly():
    return deepcopy(_fixture())


class DiscoveryTests(unittest.TestCase):
    def test_full_440(self):
        s, g, m, labels = assembly()
        self.assertEqual(m["counts"], MINIMUM)
        self.assertEqual(len(m["targets"]), 440)
        self.assertEqual(labels["L"]["common"], 440)
        self.assertEqual(labels["L"]["agreement"], 440)
        verify(s, g, m, labels)

    def test_selection_exact_limits_and_one_over(self):
        for field, limit in (("meetings", 8), ("topic", 60), ("utterances", 6000),
                             ("speech", 240000), ("documents", 3), ("chunks", 400),
                             ("total", 600000)):
            for n in (limit, limit + 1):
                with self.subTest(field=field, n=n):
                    row, _ = sample(0)
                    data = row["input"]
                    first = data["meetings"][0]
                    first["rows"] = [dict(first["rows"][0], text="Q")]
                    doc = data["documents"][0]
                    if field == "meetings":
                        data["meetings"] = [dict(first, id=f"test{i}",
                                                started_at=first["started_at"] - 55000*i,
                                                ended_at=first["ended_at"] - 55000*i,
                                                rows=[dict(first["rows"][0], id=f"speech{i}")])
                                            for i in range(n)]
                    if field == "topic":
                        data["topic"] = "👋" * (n//2) + "x" * (n%2)
                    if field == "utterances":
                        first["rows"] = [dict(first["rows"][0], id=f"R{i}") for i in range(n-2)]
                    if field == "speech":
                        first["rows"][0]["text"] = "x" * (n-4)
                    if field == "documents":
                        data["documents"] = [sample(i)[0]["input"]["documents"][0] for i in range(n)]
                    if field == "chunks":
                        doc["chunks"] = [dict(doc["chunks"][0], chunk_index=i, id=f"p{i}")
                                         for i in range(n)]
                    if field == "total":
                        doc["chunks"] = [dict(doc["chunks"][0], text="x"*(n-5))]
                    if n == limit:
                        self.assertEqual(intake([row])["selections"], [row])
                    else:
                        with self.assertRaises(Rejected):
                            intake([row])

    def test_fidelity_bound_to_external_receipts(self):
        row, _ = sample(0)
        signed = proof([row])
        for transform in (lambda r: r["input"].update(topic="changed"),
                          lambda r: r["input"]["meetings"][0]["rows"][0].update(text="changed"),
                          lambda r: r["input"]["documents"][0].update(filename="altered"),
                          lambda r: r.update(reason="different")):
            transformed = deepcopy(row)
            transform(transformed)
            with self.assertRaises(Rejected):
                intake([transformed], attestation=signed)
        with self.assertRaises(Rejected):
            intake([row], attestation=True)
        with self.assertRaises(Rejected):
            intake([row], attestation=dict(signed, mode="holdout"))
        with self.assertRaises(Rejected):
            intake([row], attestation=dict(signed, start=900000))
        stream = iter((signed, dict(signed, fidelity_ref="replaced")))
        with self.assertRaises(Rejected):
            admit([row], batch="batch1", run="run1", read_proof=lambda: next(stream))

    def test_versions_deadlines_order_and_roundtrip(self):
        row, _ = sample(0)
        src = row["input"]
        first = src["documents"][0]
        second = sample(1)[0]["input"]["documents"][0]
        second.update(family=first["family"], version="V2")
        src["documents"].append(second)
        self.assertEqual(intake([row])["selections"], [row])
        second["updated_at"] = src["timepoint"] + 1
        with self.assertRaises(Rejected):
            intake([row])
        second["updated_at"] = src["timepoint"]
        first["chunks"].reverse()
        with self.assertRaises(Rejected):
            intake([row])
        first["chunks"].reverse()
        src["meetings"][1].update(started_at=1000000, ended_at=1050000)
        with self.assertRaises(Rejected):
            intake([row])

    def test_transitive_closure_and_exclusions(self):
        a, b, c = [sample(i)[0] for i in range(3)]
        b["group"] = a["group"]
        b["chain"] = a["chain"]
        a["questions"] = b["questions"] = ["continuation"]
        c["input"]["documents"][0].update(family="F1", version="V2")
        c.update(partition="reserve")
        with self.assertRaises(Rejected):
            intake([a, b, c])
        with self.assertRaises(Rejected):
            intake([a, sample(4)[0]], links=[dict(left="S0", right="S4", relation="pending")])
        for change in (dict(diagnosed=True), dict(exposed=True), dict(revoked=True),
                       dict(questions=["known56"]), dict(group="zero_match")):
            with self.assertRaises(Rejected):
                intake([dict(a, **change)])
        c.update(partition="holdout", group=a["group"], chain=a["chain"])
        self.assertEqual(len(intake([a, b, c])["selections"]), 3)

    def test_replay_and_ordered_reserves(self):
        base, reserve = sample(0)[0], sample(1)[0]
        duplicate = deepcopy(base)
        duplicate.update(snapshot_ref="safe", replay_of="S0")
        duplicate["input"]["topic"] = "窄范围"
        reserve["partition"] = "reserve"
        rows = [base, duplicate, reserve]
        s, g, m, _ = complete([(r, []) for r in rows])
        self.assertEqual((len(m["snapshots"]), len(m["safety"]), m["counts"]["meetings"]),
                         (1, 1, 3))
        self.assertEqual(g["events"], [])
        self.assertEqual(s["selections"], rows)
        registered = proof(rows)
        registered.update(losses=["lost"], reserves=["G0", "G1"])
        intake(rows, attestation=registered)
        registered["reserves"].reverse()
        with self.assertRaises(Rejected):
            intake(rows, attestation=registered)

    def test_locks_coverage_empty_and_separation(self):
        row, events = sample(0)
        s = intake([row])
        d = Discovery(s, lambda role: role)
        empty = dict(snapshot_ref="S0", events=[])
        with self.assertRaises(Rejected):
            d.lock("A", [])
        locked = d.lock("A", [empty])
        locked["rows"][0]["events"].append(events[0])
        with self.assertRaises(Rejected):
            d.compare()
        with self.assertRaises(Rejected):
            d.lock("A", [empty])
        d.lock("B", [empty])
        d.align([])
        d.resolve([])
        self.assertIsNone(d.labels()["L"]["denominator"])
        self.assertEqual(d.labels()["L"]["disputes"], 0)
        same = Discovery(s, lambda _: "same")
        same.lock("A", [empty])
        with self.assertRaises(Rejected):
            same.lock("B", [empty])

    def test_equal_id_different_segments_and_disposition(self):
        row, events = sample(0)
        raw = events[0]
        pos = raw["evidence"][0]
        raw["semantic"]["condition"] = [dict(pos, end=1), dict(pos, start=1, end=2)]
        changed = deepcopy(raw)
        changed["semantic"]["condition"].reverse()
        d = Discovery(intake([row]), lambda role: role)
        for role, values in (("A", [raw, events[1]]), ("B", [changed])):
            d.lock(role, [dict(snapshot_ref="S0", events=values)])
        summary = d.compare()
        self.assertIn("segments", summary["groups"][0]["reasons"])
        self.assertEqual(summary["left_only"], 1)
        self.assertEqual(summary["common"], 0)
        with self.assertRaises(Rejected):
            d.align(["L0"])
        d.align([])
        rule = dict(id="L0", disposition="resolved", events=[raw], positions=[pos], reason="proof")
        other = dict(id="L1", disposition="excluded", events=[], positions=events[1]["evidence"],
                     reason="out")
        for bad in ([rule], [rule, dict(other, reason="")], [rule, dict(other, positions=[pos])],
                    [dict(rule, events=[events[5]]), other]):
            with self.assertRaises(Rejected):
                d.resolve(bad)
        d.resolve([rule, other])
        labels = d.labels()
        g, _ = build(intake([row]), labels)
        self.assertEqual(len(g["events"]), 1)
        labels["C"]["semantic_ref"] = "0"*64
        with self.assertRaises(Rejected):
            build(intake([row]), labels)

    def test_unresolved_is_never_a_gold_fact(self):
        row, events = sample(0)
        s, d = paired([(row, [events[0]])])
        d.align([])
        d.resolve([dict(id="L0", reason="unclear", disposition="unresolved",
                        positions=events[0]["evidence"], events=[])])
        with self.assertRaisesRegex(Rejected, "INCOMPLETE"):
            build(s, d.labels())

    def test_new_cross_group_link_invalidates_frozen_partition(self):
        a, left = sample(0)
        b, right = sample(1)
        b["input"]["meetings"][0]["rows"][0]["text"] = a["input"]["meetings"][0]["rows"][0]["text"]
        with self.assertRaisesRegex(Rejected, "CONFLICT"):
            complete([(a, [left[0]]), (b, [right[0]])])

    def test_reopened_only_after_proven_answer(self):
        row, events = sample(0)
        original, later = events[0], events[2]
        later.update(semantic=dict(original["semantic"], lifecycle=later["evidence"]))
        for status in ("pending", "possible"):
            original.update(status=status, reply_evidence=events[1]["evidence"]
                            if status == "possible" else [])
            with self.assertRaisesRegex(Rejected, "CONFLICT"):
                complete([(row, [original, later])])
        original.update(status="answered", explicit=False)
        _, _, m, _ = complete([(row, [later, original])])
        self.assertEqual(m["counts"]["questions"], 2)
        row["input"]["meetings"][0]["rows"][1]["start_ms"] = 2000
        with self.assertRaisesRegex(Rejected, "CONFLICT"):
            complete([(row, [original, later])])

    def test_case_checkbox_and_wrong_version_are_not_evidence(self):
        row, events = sample(0)
        wrong_version = deepcopy(events[20])
        wrong_version["accepted"][0][0]["version"] = "V2"
        for event in (wrong_version, dict(events[40], criteria=dict.fromkeys(events[40]["criteria"], True)),
                      dict(events[30], distractors=[]), dict(events[43], status="withdrawn"),
                      dict(events[0], object="trusted"), dict(events[40], criteria={})):
            with self.assertRaises(Rejected):
                paired([(row, [event])])

    def test_bad_semantic_ranges_rejected_before_lock(self):
        row, events = sample(0)
        event = events[0]
        for bad in (dict(start=1, end=1), dict(source="unknown"), dict(version="wrong"),
                    dict(start=0, end=9999), dict(start=False)):
            event["semantic"]["unit"] = [dict(event["evidence"][0], **bad)]
            with self.subTest(bad=bad), self.assertRaises(Rejected):
                paired([(row, [event])])

    def test_calibration_requires_exact_case_roles_and_expected_semantics(self):
        row, events = sample(0)
        case = events[40]
        s, g, m, labels = complete([(row, [case])])
        verified = verify(s, g, m, labels)
        event = g["events"][0]
        target = event["target"]
        answer = dict(case["criteria"], status="testable", reason="none")

        def calibrate(candidate, criteria=verified):
            item = dict(target=target, prompt_ref="question1", rubric_ref="rule1", cap_ms=3000,
                        prompt="核验适用条件和操作结果。", field_spec=spec("case"),
                        alternatives=[candidate], judge_ref="checker1")
            return validate_calibration(s, g, {target: item}, judge_ref="checker1",
                                        case_criteria=criteria)

        self.assertEqual(set(calibrate(answer)), {target})
        with self.assertRaisesRegex(Rejected, "INCOMPLETE"):
            calibrate(answer, {})
        for first, second in (("operation", "expected"), ("operation", "precondition"),
                              ("expected", "precondition"), ("evidence", "operation")):
            changed = dict(answer)
            changed[first], changed[second] = changed[second], changed[first]
            with self.subTest(swap=(first, second)), self.assertRaisesRegex(Rejected, "CONFLICT"):
                calibrate(changed)
        # All ranges still lie inside the allowed sentence and are nonempty.
        for name in ("precondition", "operation", "expected", "evidence"):
            part = answer[name][0]
            changed = dict(answer, **{name: [dict(part, end=part["end"]-1)]})
            with self.subTest(field=name), self.assertRaisesRegex(Rejected, "CONFLICT"):
                calibrate(changed)
        event["expected"] = "different"
        with self.assertRaisesRegex(Rejected, "CONFLICT"):
            calibrate(answer)

    def test_case_uses_arbitrated_ranges_instead_of_original_ballot(self):
        row, events = sample(0)
        original = events[40]
        s, d = paired([(row, [original])])
        d.align([])
        corrected = deepcopy(original)
        corrected["criteria"]["precondition"][0]["end"] -= 1
        d.resolve([dict(id="L0", disposition="resolved", positions=original["evidence"],
                        reason="range", events=[corrected])])
        labels = d.labels()
        g, m = build(s, labels)
        cases = verify(s, g, m, labels)
        self.assertEqual(cases[g["events"][0]["target"]], [corrected["criteria"]])
        self.assertNotEqual(corrected["criteria"], original["criteria"])

    def test_gold_reconstruction_detects_edited_semantics(self):
        s, g, m, labels = complete([sample(0)])
        g["events"][0]["unit"] = "different"
        m["gold_ref"] = call("digest", g)
        with self.assertRaises(Rejected):
            verify(s, g, m, labels)


if __name__ == "__main__":
    unittest.main()
