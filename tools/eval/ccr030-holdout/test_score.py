"""Construct observations from synthetic gold only for independent hand checks."""
from copy import deepcopy
from unittest import TestCase

from contracts import ContractError
from test_manifest import assembly


def vector():
    _, g, m = assembly()
    return m, g, observations(m, g)


def observations(m, g):
    """One UI output per gold item and valid direct bindings on positive tasks."""
    by_ref = {s["snapshot_ref"]: dict(snapshot_ref=s["snapshot_ref"], state="ok",
                                     rows=[], before_merge=0) for s in m["snapshots"]}
    for i, e in enumerate(g["events"]):
        sample = by_ref[g["owners"][e["target"]]]
        kind = e["kind"]
        item = {k: e[k] for k in ("kind", "target", "object", "scope", "lifecycle", "purpose", "status")}
        item.update(id=f"I{i}", evidence=list(e["evidence"]), unsupported_quote=False)
        if kind == "question":
            item.update(high=e["high"], reply_evidence=list(e["reply_evidence"]))
        if kind == "clause":
            item.update(status="change", links=[
                dict(direct=True, evidence=list(positions), reason=None, cross_object=False)
                for positions in e["accepted"][:1]
            ])
        if kind == "case":
            item.update(criteria=dict(e["criteria"]), expected=e["expected"])
            sample["before_merge"] += 1
        if kind == "decision":
            item.update(chain=e["chain"], action="display", confirmed=False)
            item["evidence"].extend(e["related"])
        sample["rows"].append(item)
    return list(by_ref.values())

from manifest import _project
from schedule import schedule
from score import CRITERIA, THRESHOLDS, _ratio, adapt, score
from test_manifest import context


def _rows(samples, kind, pred=lambda row: True):
    return [r for s in samples for r in s["rows"] if r["kind"] == kind and pred(r)]


def _weak(*evidence, reason=None):
    return dict(direct=False, evidence=list(evidence), reason=reason, cross_object=False)


def _inputs_for_one_observation():
    _, g, samples = vector()
    source = samples[0]
    ref = source["snapshot_ref"]
    raw = dict(snapshot_ref=ref, state="ok", rows=[], before_merge=3, observation="O1",
               build_ref="candidate", track="synthetic", exception_code=None,
               totals=dict(panels=[], audit=dict(before_merge=3, after_merge=3,
                                                  testable=3, equivalent=True, difference=None)))
    judgments = []

    def positions(codes):
        result = []
        for key in codes:
            p = dict(g["locations"][key])
            p.pop("snapshot_ref")
            result.append(p)
        return result

    for i, row in enumerate(source["rows"], 1):
        q = dict(snapshot_ref=ref, **row)
        evidence = positions(q.pop("evidence"))
        kind = q.pop("kind")
        if kind == "question":
            kind = "high" if q.pop("high") else "other"
        links = []
        if kind == "clause":
            kind = "change"
            q["cross_object"] = []
            for rank, link in enumerate(q.pop("links"), 1):
                q["cross_object"].append(link["cross_object"])
                spans = positions(link["evidence"])
                links.append(dict(direct=link["direct"], positions=spans, reason=link["reason"], rank=rank))
                evidence.extend(spans)
        if kind == "decision":
            kind = "timeline"
        panels = raw["totals"]["panels"]
        if not panels or panels[-1]["section"] != kind:
            panels.append(dict(section=kind, tab="T", count=0))
        panels[-1]["count"] += 1
        raw["rows"].append(dict(id=q["id"], tab="T", section=kind, ordinal=panels[-1]["count"],
                                kind=kind, visible=True, direct=bool(links), reason=None,
                                positions=evidence, links=links, references=[p["source"] for p in evidence]))
        judgments.append(q)
    return g, source, raw, judgments


class Coverage(TestCase):
    def test_vector_and_unrounded_boundaries(self):
        result = score(*vector())
        self.assertEqual(result["status"], "PASS")
        self.assertEqual((result["execution"]["targets"], result["execution"]["matched"]), (440, 440))
        self.assertEqual(result["questions"]["ordinary"], dict(hit=170, wrong=0, missed=0))
        self.assertEqual(result["drafts"]["before_merge"], 30)
        self.assertTrue(all(metric["interval"]["valid"] == 10000 for metric in result["metrics"].values()))
        self.assertEqual(result["metrics"]["case_completeness"]["interval"]["ci95"], ["1.0", "1.0"])
        for name, cutoff in dict(high_precision=90, high_recall=80, top3=85,
                                 direct_precision=99, case_completeness=100).items():
            with self.subTest(name=name):
                self.assertEqual(THRESHOLDS[name], cutoff)
                for n in (cutoff, cutoff - 1):
                    metric = _ratio(name, {"g1": {name: [n, 100]}})
                    self.assertEqual(metric["met"], n == cutoff)

    def test_forty_pairs_never_replace_master_and_omitted_snapshots_remain(self):
        m, g, samples = vector()
        p = schedule(m, context(m)["calibration"])
        selected = {t["target"] for t in p["pairs"]}
        for s in samples:
            s["rows"] = [r for r in s["rows"] if r["target"] in selected]
        samples[0].update(rows=[], state="timeout", before_merge=None)
        samples[1]["rows"] = []
        result = score(m, g, samples[:-1])
        self.assertEqual(result["execution"]["expected"], 10)
        self.assertEqual(result["execution"]["timeout"], 1)
        self.assertEqual(result["execution"]["empty"], 1)
        self.assertEqual(result["execution"]["missing"], 1)
        self.assertEqual(result["execution"]["missed"], 440 - 28)
        self.assertEqual(result["metrics"]["high_recall"]["denominator"], 30)
        self.assertEqual(result["metrics"]["top3"]["denominator"], 100)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("execution", result["missing"])
        self.assertIn("before_merge", result["missing"])
        self.assertIn("high_recall", result["failures"])
        no_rows = score(m, g, [])
        self.assertEqual(no_rows["execution"]["missed"], 440)
        self.assertIsNone(no_rows["metrics"]["direct_precision"]["met"])
        self.assertEqual(no_rows["metrics"]["direct_precision"]["interval"]["valid"], 0)

    def test_duplicates_and_unmatched_outputs_are_charged(self):
        m, g, samples = vector()
        rows = samples[0]["rows"]
        added = [rows[0], next(r for r in rows if r.get("links")), next(r for r in rows if r["kind"] == "case")]
        for row in added:
            rows.extend([dict(row, id=row["id"]+"D"), dict(row, id=row["id"]+"U", target=None)])
        samples[0]["before_merge"] += 2
        result = score(m, g, samples)
        self.assertEqual(result["execution"]["duplicates"], 3)
        self.assertEqual(result["execution"]["unmatched"], 3)
        for name, n in (("high_precision", 30), ("direct_precision", 100), ("case_completeness", 30)):
            metric = result["metrics"][name]
            self.assertEqual((metric["numerator"], metric["denominator"]), (n, n+2))
        self.assertEqual(result["support"]["direct_tasks"], 100)
        self.assertEqual(result["support"]["testable_cases"], 30)
        self.assertEqual(result["drafts"]["after_merge"], 32)

    def test_support_29_is_not_30(self):
        m, g, samples = vector()
        high = next(e for e in g["events"] if e.get("high"))
        high.update(high=False, explicit=False, status="ordinary")
        m = _project(g)
        samples = observations(m, g)
        for row in _rows(samples, "clause", lambda r: bool(r["links"]))[29:]:
            row["links"][0]["direct"] = False
        _rows(samples, "case")[0]["status"] = "incomplete"
        result = score(m, g, samples)
        self.assertEqual(result["status"], "NOT_EXECUTED")
        for key in ("high", "testable_cases", "direct_tasks"):
            self.assertEqual(result["support"][key], 29)
            self.assertIn(key, result["missing"])
        for case in _rows(samples, "case"):
            case["status"] = "incomplete"
        result = score(m, g, samples)
        self.assertIsNone(result["metrics"]["case_completeness"]["met"])
        self.assertIn("case_completeness", result["missing"])

    def test_ordinary_possible_answered_and_lifecycle(self):
        _, g, _ = vector()
        first, second, third, fourth, fifth = g["events"][:5]
        first.update(status="possible", reply_evidence=second["evidence"])
        fourth.update(status="answered", reply_evidence=fifth["evidence"])
        m = _project(g)
        samples = observations(m, g)
        samples[0]["rows"][2]["lifecycle"] = "different"
        result = score(m, g, samples)
        self.assertEqual(result["questions"]["answered"]["hit"], 1)
        self.assertEqual(result["questions"]["possible"]["hit"], 1)
        self.assertEqual(result["metrics"]["high_precision"]["numerator"], 29)
        self.assertEqual(result["execution"]["unmatched"], 1)
        self.assertEqual(result["execution"]["missed"], 1)

    def test_binding_order_reachability_and_multisource(self):
        m, g, samples = vector()
        a, b, c, d = _rows(samples, "clause", lambda r: bool(r["links"]))[:4]
        for row in (a, b, c, d):
            row["links"][0]["direct"] = False
        a["links"] = [_weak(reason="missing"), _weak(None), _weak(None), *a["links"]]
        b["links"] = [_weak(None)] * 3 + b["links"]
        c["links"][0]["evidence"].append(None)
        d["links"] = [_weak(reason="ambiguous")]
        result = score(m, g, samples)
        self.assertEqual(result["metrics"]["top3"]["numerator"], 97)
        self.assertEqual(result["metrics"]["direct_precision"]["denominator"], 96)
        ranks = [r["ranks"] for r in result["ledger"][0]["rows"] if r["ranks"]]
        self.assertEqual([r["rank"] for r in ranks[0]], [None, 1, 2, 3])
        self.assertEqual(ranks[1][-1]["rank"], 4)
        # A direct hit displayed later still ranks before weak links.
        b["links"][-1]["direct"] = True
        c["links"][0]["direct"] = True
        d["links"][0]["direct"] = True
        result = score(m, g, samples)
        self.assertEqual(result["metrics"]["top3"]["numerator"], 98)
        self.assertEqual(result["metrics"]["direct_precision"]["denominator"], 99)
        self.assertEqual(result["metrics"]["direct_precision"]["numerator"], 97)
        self.assertEqual(result["hard"]["unsupported_quote"]["errors"], 1)

    def test_complete_ordered_positions_and_negative_counts(self):
        _, g, _ = vector()
        pos, other = [e for e in g["events"] if e["status"] == "positive"][:2]
        neg = next(e for e in g["events"] if e["status"] == "negative")
        pos["accepted"][0].extend(other["accepted"][0])
        m = _project(g)
        samples = observations(m, g)
        result = score(m, g, samples)
        self.assertEqual(result["metrics"]["direct_precision"]["numerator"], 100)
        _rows(samples, "clause")[0]["links"][0]["evidence"].reverse()
        negative = next(r for r in samples[0]["rows"] if r["target"] == neg["target"])
        negative["links"] = [dict(_weak(*neg["distractors"]), direct=True)] * 2
        result = score(m, g, samples)
        metric = result["metrics"]["direct_precision"]
        self.assertEqual((metric["numerator"], metric["denominator"]), (99, 102))
        self.assertEqual(result["clauses"]["negative_misbound"], 1)
        self.assertEqual(result["clauses"]["negative_bindings"], 2)
        self.assertEqual(result["support"]["direct_tasks"], 101)

    def test_each_case_criterion_required_and_missing_before_is_never_inferred(self):
        m, g, samples = vector()
        for name, row in zip(CRITERIA, _rows(samples, "case")):
            row["criteria"][name] = False
        samples[0]["before_merge"] = None
        result = score(m, g, samples)
        self.assertIn("before_merge", result["missing"])
        self.assertIn("case_completeness", result["failures"])
        self.assertEqual(result["metrics"]["case_completeness"]["numerator"], 26)
        self.assertEqual([result["drafts"][k] for k in CRITERIA], [1]*4)
        self.assertEqual(result["drafts"]["before_merge"], 27)

    def test_vetoes_cannot_be_hidden_by_reassigning_a_target(self):
        _, g, _ = vector()
        decision = next(e for e in g["events"] if e["kind"] == "decision")
        decision.update(status="withdrawn", related=g["events"][0]["evidence"])
        m = _project(g)
        samples = observations(m, g)
        rows = samples[0]["rows"]
        rows[0].update(status="answered", high=False)
        rows[1].update(unsupported_quote=True)
        item = _rows(samples, "decision")[0]
        item.update(action="written", status="current", target=None)
        _rows(samples, "clause")[0]["object"] = "other"
        result = score(m, g, samples)
        for block, counter in result["hard"].items():
            self.assertEqual(counter["errors"], 1, block)
            self.assertIn(block, result["failures"])
        item["confirmed"] = True
        result = score(m, g, samples)
        self.assertIn("write", result["failures"])
        self.assertNotIn("unconfirmed_write", result["failures"])

    def test_reject_duplicate_samples_rows_mixed_build_and_cross_snapshot(self):
        m, g, samples = vector()
        with self.assertRaises(ContractError):
            score(m, g, [samples[0], *samples[:-1]])
        row = samples[0]["rows"][0]
        for bad in (dict(id="I1"), dict(high=1), dict(target=samples[1]["rows"][0]["target"]),
                    dict(evidence=samples[1]["rows"][0]["evidence"]), dict(wrong=True)):
            samples[0]["rows"][0] = dict(row, **bad)
            with self.assertRaises(ContractError):
                score(m, g, samples)
        with self.assertRaises(ContractError):
            score(dict(m, counts=dict(m["counts"], high=100)), g, samples)

    def test_raw_mapping_no_hidden_fields_or_silent_drops(self):
        g, source, raw, judgments = _inputs_for_one_observation()
        self.assertEqual(adapt(g, [raw], list(reversed(judgments)), build_ref="candidate"), [source])
        for bad in (judgments[1:], judgments + judgments[:1],
                    [dict(judgments[0], high=False), *judgments[1:]]):
            with self.assertRaises(ContractError):
                adapt(g, [raw], bad, build_ref="candidate")
        with self.assertRaises(ContractError):
            adapt(g, [dict(raw, rows=raw["rows"][:-1])], judgments, build_ref="candidate")
        with self.assertRaises(ContractError):
            adapt(g, [dict(raw, before_merge=None)], judgments, build_ref="candidate")
        changed = deepcopy(raw)
        changed["rows"][0]["visible"] = False
        with self.assertRaises(ContractError):
            adapt(g, [changed], judgments, build_ref="candidate")
        changed = deepcopy(raw)
        link = next(r["links"][0] for r in changed["rows"] if r["links"])
        link["positions"][0]["version"] = "different"
        converted = adapt(g, [changed], judgments, build_ref="candidate")
        self.assertEqual(_rows(converted, "clause")[0]["links"][0]["evidence"], [None])
        m = _project(g)
        result = score(m, g, converted + observations(m, g)[1:])
        self.assertEqual(result["status"], "NOT_EXECUTED")
        self.assertIn("unknown_quote", result["missing"])
        self.assertEqual(result["metrics"]["direct_precision"]["numerator"], 99)
        first = next(r for r in result["ledger"][0]["rows"] if r["ranks"])
        self.assertEqual(first["ranks"][0]["rank"], 1)

    def test_frozen_build_and_inequivalence_survive_error_state(self):
        g, _, raw, judgments = _inputs_for_one_observation()
        m = _project(g)
        with self.assertRaises(ContractError):
            adapt(g, [raw], judgments, build_ref="different")
        for audit, reason in ((False, "cleanup"), (None, "different"), (False, None)):
            changed = deepcopy(raw)
            changed.update(state="error" if reason else "ok", exception_code=reason)
            changed["totals"]["audit"].update(equivalent=audit, difference="probe")
            mapped = adapt(g, [changed], judgments, build_ref="candidate")
            self.assertEqual(mapped[0]["engineering_error"], "inequivalent")
            self.assertEqual(len(mapped[0]["rows"]), 44)
            result = score(m, g, mapped + observations(m, g)[1:])
            self.assertEqual(result["status"], "FAIL")
            self.assertIn("inequivalent", result["failures"])
            if reason:
                self.assertIn("execution", result["missing"])

    def test_subspan_is_explicit_unique_and_bound_to_clicked_source(self):
        g, source, raw, judgments = _inputs_for_one_observation()
        claimed = source["rows"][0]["evidence"][0]
        gold = g["locations"][claimed]
        gold.update(start=1, end=gold["end"] - 1)
        mapped = adapt(g, [raw], judgments, build_ref="candidate")
        self.assertEqual(mapped[0]["rows"][0]["evidence"], [None])
        judgments[0]["evidence_spans"] = [claimed]
        self.assertEqual(adapt(g, [raw], judgments, build_ref="candidate"), [source])
        for drift in (dict(start=2), dict(end=gold["end"] - 1), dict(version="wrong"),
                      dict(source="other")):
            changed = deepcopy(raw)
            changed["rows"][0]["positions"][0].update(drift)
            with self.subTest(drift=drift), self.assertRaises(ContractError):
                adapt(g, [changed], judgments, build_ref="candidate")
        bad = deepcopy(g)
        bad["locations"][claimed]["snapshot_ref"] = "S1"
        with self.assertRaises(ContractError):
            adapt(bad, [raw], judgments, build_ref="candidate")
        raw["rows"][0]["positions"] *= 2
        judgments[0]["evidence_spans"] *= 2
        with self.assertRaises(ContractError):
            adapt(g, [raw], judgments, build_ref="candidate")

    def test_safety_replay_is_required_but_cannot_duplicate_quality_counts(self):
        _, g, primary = vector()
        replay = dict(g["inventory"][0], snapshot_ref="N", replay_of="S0")
        g["inventory"].insert(1, replay)
        m = _project(g)
        sample = dict(snapshot_ref="N", state="ok", rows=[], before_merge=0)
        extra = dict(primary[0]["rows"][0], target=None, evidence=[None])
        sample["rows"].append(extra)
        full = [primary[0], sample, *primary[1:]]
        result = score(m, g, full)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["execution"]["outputs"], 440)
        self.assertEqual(result["execution"]["expected"], 10)
        self.assertEqual(result["metrics"]["high_precision"]["denominator"], 30)
        self.assertEqual(result["ledger"][-1]["replay_of"], "S0")
        self.assertEqual(result["ledger"][-1]["rows"], [extra])
        for incomplete in (primary, [primary[0], dict(sample, state="timeout"), *primary[1:]]):
            result = score(m, g, incomplete)
            self.assertEqual(result["status"], "NOT_EXECUTED")
            self.assertIn("safety", result["missing"])
        for invalid in ([*primary, sample], [dict(sample, snapshot_ref="unfrozen")], [sample, sample],
                        [dict(sample, rows=[primary[0]["rows"][0]])]):
            with self.assertRaises(ContractError):
                score(m, g, invalid)
        sample["rows"].append(dict(primary[0]["rows"][-1], action="written", confirmed=True,
                                   target=None, evidence=[]))
        extra.update(unsupported_quote=True)
        result = score(m, g, full)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("write", result["failures"])
        self.assertIn("unsupported_quote", result["failures"])

    def test_replay_cannot_close_or_revive_a_primary_fact(self):
        _, g, _ = vector()
        decision = next(e for e in g["events"] if e["kind"] == "decision")
        decision.update(status="withdrawn", related=g["events"][0]["evidence"])
        g["inventory"].append(dict(g["inventory"][0], snapshot_ref="Sextra", replay_of="S0"))
        m = _project(g)
        primary = observations(m, g)
        question = dict(primary[0]["rows"][0], status="answered", evidence=[],
                        high=False, reply_evidence=[])
        current = dict(_rows(primary, "decision")[0], status="current", evidence=[None])
        replay = dict(snapshot_ref="Sextra", state="ok", rows=[question, current], before_merge=0)
        baseline = score(m, g, primary)
        result = score(m, g, [*primary, replay])
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["failures"], ["false_closure", "revived"])
        self.assertEqual(result["missing"], ["safety_evidence"])
        self.assertEqual(result["hard"]["false_closure"], dict(triggers=1, errors=1))
        self.assertEqual(result["hard"]["revived"], dict(triggers=2, errors=1))
        for key in ("execution", "groups", "metrics", "questions", "chains", "support"):
            self.assertEqual(result[key], baseline[key])

        # A different lifecycle or chain cannot establish a contradiction.
        question["lifecycle"] = "different"
        current["chain"] = "other"
        result = score(m, g, [*primary, replay])
        self.assertEqual(result["status"], "NOT_EXECUTED")
        self.assertEqual(result["missing"], ["safety_evidence"])
        self.assertEqual(result["hard"]["false_closure"], dict(triggers=1, errors=0))
        self.assertEqual(result["hard"]["revived"], baseline["hard"]["revived"])

    def test_replay_build_and_raw_order_are_bound_to_master(self):
        g, _, raw, judgments = _inputs_for_one_observation()
        g["inventory"].insert(1, dict(g["inventory"][0], snapshot_ref="N", replay_of="S0"))
        replay = dict(raw, snapshot_ref="N", observation="O2", state="timeout", rows=[])
        with self.assertRaises(ContractError):
            adapt(g, [replay, raw], judgments, build_ref="candidate")
        with self.assertRaises(ContractError):
            adapt(g, [raw, dict(replay, build_ref="other")], judgments, build_ref="candidate")
        self.assertEqual(adapt(g, [raw, replay], judgments, build_ref="candidate")[1]["state"], "timeout")
