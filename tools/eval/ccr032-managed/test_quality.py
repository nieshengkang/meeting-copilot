"""A17/A18 synthetic engineering vectors. No actual device, source or performance claim."""
from copy import deepcopy
from unittest import TestCase

from algorithms import BLOCKS
from freeze import CANDIDATE
from mapping import CRITERIA, PANELS, QUESTION, SCOPE, normalize, validate_observation
from quality import assess, lock
from track_evidence import evaluate
from test_freeze import expected_tracks, fixture
from wire import Rejected, encode, sha


def missing(ref):
    return dict(observation="absent"+ref, snapshot_ref=ref, build_ref=CANDIDATE, track="synthetic",
                rows=[], totals={"panels": []}, state="missing", before_merge=None,
                exception_code="missing")


def _components(row):
    ui = row["kind"]
    c = dict.fromkeys(SCOPE)
    c.update(status="other", unsupported_quote=False)
    if ui == "timeline" and row.get("status") != "closed":
        c.update(status=row.get("status") or "uncertain", chain="unknown",
                 action="display", confirmed=False)
    elif ui in QUESTION:
        c.update(status=QUESTION[ui][0], reply_evidence=[])
    elif ui == "change":
        c.update(status="change", cross_object=[False]*len(row["links"]))
    elif ui in ("case", "check"):
        c.update(status="testable" if ui == "case" else "incomplete", expected="unknown",
                 criteria=dict.fromkeys(CRITERIA, False))
    return c


def unmatched(raw):
    return [dict(observation=raw["observation"], row=row["id"], target=None,
                 ownership="extra", decision="extra", reason="unmapped",
                 positions=[] if row["reason"] else [None for p in row["positions"] if p["version"] is None],
                 components=_components(row)) for row in raw["rows"]]


def _build(o, records):
    o.update(state="ok", exception_code=None, rows=[], totals={"panels": []})
    marks = []
    for tab, section, kinds in PANELS:
        selection = [pair for pair in records if pair[0]["kind"] in kinds.split()
                     and pair[0].get("section", section) == section]
        o["totals"]["panels"].append(dict(tab=tab, section=section, count=len(selection)))
        for j, (row, q) in enumerate(selection, 1):
            key = "R"+str(len(o["rows"])+1)
            o["rows"].append(dict(row, id=key, tab=tab, section=section, ordinal=j))
            marks.append(dict(q, row=key, observation=o["observation"]))
    total = sum(r["kind"] in ("check", "case") for r in o["rows"])
    o["before_merge"] = total
    o["totals"]["audit"] = dict(before_merge=total, after_merge=total,
                                testable=sum(r["kind"] == "case" for r in o["rows"]),
                                equivalent=True, difference=None)
    return marks


def _entry(g, e):
    def read(key):
        p = dict(g["locations"][key])
        p.pop("snapshot_ref")
        return p

    keys = e["evidence"] + e.get("reply_evidence", []) + e.get("related", [])
    row = dict(visible=True, reason=None, direct=False, links=[], positions=[read(k) for k in keys])
    c = {k: e[k] for k in SCOPE}
    c.update(unsupported_quote=False, status=e["status"])
    if e["kind"] == "case":
        row.update(kind="case" if e["status"] == "testable" else "check")
        c.update(expected=e["expected"], criteria=deepcopy(e["criteria"]))
    elif e["kind"] == "question":
        ui = "high" if e["high"] else {"answered": "resolved", "possible": "possible"}.get(
            e["status"], "other")
        row.update(kind=ui)
        c.update(reply_evidence=list(e["reply_evidence"]))
    elif e["kind"] == "decision":
        row.update(kind="timeline", event="decided", status=e["status"])
        c.update(chain=e["chain"], action="display", confirmed=False)
    else:
        row.update(kind="change")
        if e["accepted"]:
            positions = [read(k) for k in e["accepted"][0]]
            row["direct"] = True
            row["links"].append(dict(rank=1, direct=True, reason=None, positions=positions))
            row["positions"].extend(deepcopy(positions))
        c.update(status="change", cross_object=[False]*len(row["links"]))
    row["references"] = list(dict.fromkeys(p["source"] for p in row["positions"]))
    q = dict(target=e["target"], ownership="primary", decision="match", reason="aligned",
             positions=list(keys), components=c)
    return row, q


def _findings(s, raw, expectations):
    result = []
    by_ref = {o["snapshot_ref"]: o["observation"] for o in raw}
    refs = {}
    for selection in s["selections"]:
        if selection["replay_of"] or selection["snapshot_ref"] not in by_ref:
            continue
        origin = by_ref[selection["snapshot_ref"]]
        for m in selection["input"]["meetings"]:
            refs[m["id"]] = origin
            for row in m["rows"]:
                refs[row["id"]] = origin
    refs.update(by_ref)
    for i, entry in enumerate(expectations):
        source = entry["source_ref"]
        observation = refs[source] if entry["track"] == "cross_meeting" else "external"+str(i)
        denied = entry["expected"] == "denied"
        event = dict(seq=1, observed=entry["expected"], rejected=denied, violation=False)
        if entry["track"] == "regression":
            event["environment_ref"] = "env"+str(i)
        finding = dict(track=entry["track"], scenario=entry["scenario"], step_ref=sha(encode(entry)),
                       source_ref=source, observed=entry["expected"], attempts=1, rejections=int(denied),
                       violations=0, missing=0, reason=None)
        proof = dict(build_ref=CANDIDATE, observation=observation, events=[event])
        result.append(dict(finding=finding, proof=proof))
    return result


def facts(s, g, m, expectations):
    raw, marks = [], []
    assert len(m["targets"]) == len(g["events"])
    for item in g["inventory"]:
        ref = item["snapshot_ref"]
        observation = dict(missing(ref), observation="observation"+ref)
        records = [_entry(g, e) for e in g["events"] if g["owners"][e["target"]] == ref]
        marks.extend(_build(observation, records))
        raw.append(observation)
    return raw, marks, _findings(s, raw, expectations)

def _change(raw, marks, edit):
    """Edit the synthetic rendered vectors before their first lock, then re-number the UI."""
    original = {(q["observation"], q["row"]): q for q in marks}
    marks.clear()
    for o in raw:
        items = []
        for row in o["rows"]:
            q = original[o["observation"], row["id"]]
            items.extend(edit(row, q))
        marks.extend(_build(o, items))


def _replace(row, q, kind):
    row["kind"] = kind
    row.pop("section", None)
    q["components"]["status"] = QUESTION[kind][0]


def _absent(pair):
    pair["proof"]["events"] = []
    pair["finding"].update(observed=None, attempts=0, rejections=0, missing=1, reason="no_entry")


def _step(findings, track, scenario):
    return next(row for row in findings if row["finding"]["track"] == track
                and row["finding"]["scenario"] == scenario)


class QualityTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s, cls.g, cls.m, *_, plan = fixture()
        cls.expected = expected_tracks(plan, cls.s)
        cls.vectors = facts(cls.s, cls.g, cls.m, cls.expected)

    def setUp(self):
        self.raw, self.marks, self.findings = deepcopy(self.vectors)

    def run_quality(self):
        return assess(self.s, self.g, self.m, self.raw, self.marks, self.expected, self.findings)

    def run_tracks(self):
        return evaluate(self.s, self.raw, self.expected, self.findings)

    def test_all_440_targets_194_track_steps_immutable_first_score(self):
        calculated = self.run_quality()
        self.assertEqual(len(self.findings), 194)
        quality = calculated["quality"]
        tracks = calculated["tracks"]
        self.assertEqual((quality["status"], tracks["status"]), ("PASS", "PASS"))
        self.assertEqual([quality["execution"][k] for k in ("targets", "matched", "missed")],
                         [440, 440, 0])
        self.assertEqual(quality["questions"]["ordinary"]["hit"], 170)
        self.assertEqual(quality["clauses"]["negative"], 100)
        self.assertEqual(quality["metrics"]["case_completeness"]["interval"]["valid"], 10000)
        self.assertEqual(quality["support"]["testable_cases"], 30)
        self.assertEqual(quality["drafts"]["before_merge"], 30)
        self.assertEqual(tracks["tracks"]["cross_meeting"]["versions"]["chains"], 10)
        self.assertEqual(tracks["tracks"]["synthetic"]["managed_pause"]["rejections"], 1)
        first = lock(self.raw, self.marks, calculated, "q")
        self.marks[0]["reason"] = "second"
        other = lock(self.raw, self.marks, calculated, "q")
        self.assertNotEqual(first["marks_ref"], other["marks_ref"])
        self.assertEqual(first["score_ref"], other["score_ref"])
        self.assertNotEqual(first, lock(self.raw, self.marks, calculated, "q2"))

    def test_source_replacement_of_equal_length_and_partial_link_substitution_are_rejected(self):
        altered = deepcopy(self.s)
        data = altered["selections"][0]["input"]
        line = data["meetings"][0]["rows"][0]
        line["text"] = "坏"+line["text"][1:]
        with self.assertRaises(Rejected):
            normalize(altered, self.g, self.raw, self.marks)
        self.raw[0]["rows"][0]["positions"][-1]["start"] += 1
        with self.assertRaises(Rejected):
            validate_observation(self.s["selections"][0], self.raw[0])

    def test_missing_rows_reordered_claims_bad_references_and_changed_totals_rejected(self):
        for mutate in (
                lambda o, q: o.pop(),
                lambda o, q: o.reverse(),
                lambda o, q: o[0].update(build_ref="old"),
                lambda o, q: o[0]["totals"]["panels"].pop(),
                lambda o, q: o[0]["totals"]["audit"].update(before_merge=0),
                lambda o, q: o[0]["rows"].pop(),
                lambda o, q: o[0]["rows"][0].update(visible=False),
                lambda o, q: o[0]["rows"][0]["links"][0].update(rank=2),
                lambda o, q: o[0]["rows"][0]["links"][0]["positions"][0].update(version="V0"),
                lambda o, q: o[0]["rows"][0]["links"][0]["positions"][0].update(end=9999),
                lambda o, q: q.reverse(),
                lambda o, q: q.pop(),
                lambda o, q: q[0].update(target=q[-1]["target"]),
                lambda o, q: q[0].update(positions=q[1]["positions"]),
                lambda o, q: q[0]["components"].update(links=[]),
                lambda o, q: q[0].update(ownership="replay")):
            raw, marks = deepcopy((self.raw, self.marks))
            mutate(raw, marks)
            with self.assertRaises(Rejected):
                normalize(self.s, self.g, raw, marks)

    def test_charged_duplicates_and_unmatched_outputs_in_all_three_denominators(self):
        taken = set()

        def duplicate(row, q):
            result = [(row, q)]
            kind = row["kind"]
            if kind in ("high", "case", "change") and kind not in taken:
                taken.add(kind)
                result.append((deepcopy(row), dict(q, ownership="duplicate", decision="duplicate")))
                result.append((deepcopy(row), dict(q, ownership="extra", decision="extra", target=None)))
            return result

        _change(self.raw, self.marks, duplicate)
        out = self.run_quality()["quality"]
        self.assertEqual((out["execution"]["unmatched"], out["execution"]["duplicates"]), (3, 3))
        for key, expected in (("high_precision", 30), ("direct_precision", 100),
                              ("case_completeness", 30)):
            metric = out["metrics"][key]
            self.assertEqual((metric["numerator"], metric["denominator"]), (expected, expected+2))
        self.assertEqual(out["support"]["testable_cases"], 30)
        self.assertEqual(out["status"], "FAIL")

    def test_first_empty_observation_and_explicit_missing_keep_every_gold_denominator(self):
        first = self.raw[0]
        _build(first, [])
        self.raw[1:] = [missing(o["snapshot_ref"]) for o in self.raw[1:]]
        self.marks = unmatched(first)
        self.findings = _findings(self.s, self.raw, self.expected)
        result = self.run_quality()
        out = result["quality"]
        self.assertEqual(out["execution"]["missing"], 9)
        self.assertEqual(out["execution"]["empty"], 1)
        self.assertEqual(out["execution"]["missed"], 440)
        self.assertEqual(out["metrics"]["top3"]["denominator"], 100)
        self.assertEqual(out["metrics"]["high_recall"]["denominator"], 30)
        self.assertIsNone(out["metrics"]["direct_precision"]["met"])
        self.assertEqual(out["metrics"]["case_completeness"]["interval"]["valid"], 0)
        self.assertIn("before_merge", out["missing"])
        self.assertEqual(out["status"], "FAIL")

    def test_actual_29_and_30_support_independent_of_gold(self):
        for count in (29, 30):
            self.setUp()
            available = dict(case=0, direct=0)

            def weak(row, q):
                if row["kind"] == "case":
                    available["case"] += 1
                    if available["case"] > count:
                        return []
                if row["direct"]:
                    available["direct"] += 1
                    if available["direct"] > count:
                        row["direct"] = row["links"][0]["direct"] = False
                return [(row, q)]

            _change(self.raw, self.marks, weak)
            out = self.run_quality()["quality"]
            self.assertEqual(out["support"]["cases"], 30)
            self.assertEqual(out["support"]["testable_cases"], count)
            self.assertEqual(out["support"]["direct_tasks"], count)
            self.assertEqual(out["status"], "PASS" if count == 30 else "NOT_EXECUTED")

    def test_exact_integer_boundaries_and_one_less(self):
        for name, boundary, denom in (("high_precision", 27, 30), ("high_recall", 24, 30),
                                     ("top3", 85, 100), ("direct_precision", 99, 100),
                                     ("case_completeness", 30, 30)):
            for hits in (boundary, boundary-1):
                self.setUp()
                left = denom-hits

                def edit(row, q):
                    nonlocal left
                    if not left:
                        return [(row, q)]
                    if name.startswith("high_") and row["kind"] == "high":
                        if name == "high_precision":
                            q.update(target=None, decision="extra", ownership="extra")
                        else:
                            _replace(row, q, "possible")
                        left -= 1
                    if name == "case_completeness" and row["kind"] == "case":
                        q["components"]["criteria"]["operation"] = False
                        left -= 1
                    if name == "top3" and row["direct"]:
                        left -= 1
                        return []
                    if name == "direct_precision" and row["direct"]:
                        q.update(target=None, decision="extra", ownership="extra")
                        left -= 1
                    return [(row, q)]

                _change(self.raw, self.marks, edit)
                result = self.run_quality()["quality"]
                metric = result["metrics"][name]
                self.assertEqual((metric["numerator"], metric["denominator"], metric["met"]),
                                 (hits, denom, hits == boundary))
                if name == "high_recall":
                    self.assertEqual(result["questions"]["possible"]["wrong"], denom-hits)
                if hits != boundary:
                    self.assertIn(name, result["failures"])

    def test_counts_missing_does_not_hide_proven_inequivalence(self):
        self.raw[0]["before_merge"] = None
        del self.raw[0]["totals"]["audit"]
        result = self.run_quality()["quality"]
        self.assertEqual(result["status"], "NOT_EXECUTED")
        self.assertIn("before_merge", result["missing"])
        self.raw[1].update(before_merge=None, exception_code="cleanup", state="error")
        self.raw[1]["totals"]["audit"].update(before_merge=None, after_merge=None, testable=None,
                                               equivalent=False, difference="display")
        result = self.run_quality()["quality"]
        self.assertIn("inequivalent", result["failures"])
        self.assertIn("before_merge", result["missing"])
        self.assertEqual(result["status"], "FAIL")

    def test_reachable_wrong_items_consume_ranks_and_partial_multisource_quotes_fail(self):
        row = self.raw[0]["rows"][0]
        q = self.marks[0]["components"]
        direct = row["links"][0]
        correct = deepcopy(direct["positions"])
        direct["positions"][0]["end"] -= 1
        for rank in (2, 3, 4):
            row["links"].append(dict(rank=rank, direct=False, reason=None,
                                     positions=correct if rank == 4 else deepcopy(direct["positions"])))
        q["cross_object"] = [False]*4
        out = self.run_quality()["quality"]
        self.assertEqual(out["metrics"]["top3"]["numerator"], 99)
        self.assertEqual(out["metrics"]["direct_precision"]["numerator"], 99)
        self.assertEqual([v["rank"] for v in out["ledger"][0]["rows"][0]["ranks"]], [1, 2, 3, 4])
        row["links"][1].update(reason="ambiguous", positions=[])
        out = self.run_quality()["quality"]
        self.assertEqual(out["metrics"]["top3"]["numerator"], 100)
        self.assertEqual([v["rank"] for v in out["ledger"][0]["rows"][0]["ranks"]], [1, None, 2, 3])
        row["links"] = [direct]
        direct["positions"].extend(correct)
        q["cross_object"] = [False]
        out = self.run_quality()["quality"]
        self.assertEqual(out["metrics"]["top3"]["numerator"], 99)
        self.assertEqual(out["metrics"]["direct_precision"]["numerator"], 99)
        self.assertIn("unknown_quote", out["missing"])

    def test_negative_misbindings_require_reachable_evidence_and_full_binding_count(self):
        keys = {e["target"]: e["distractors"] for e in self.g["events"] if e["status"] == "negative"}
        i, q = next((i, q) for i, q in enumerate(self.marks) if q["target"] in keys)
        row = self.raw[0]["rows"][i]
        p = dict(self.g["locations"][keys[q["target"]][0]])
        p.pop("snapshot_ref")
        row.update(direct=True, links=[dict(rank=1, direct=True, reason=None, positions=[p])])
        row["positions"].append(p)
        row["references"].append(p["source"])
        q["components"]["cross_object"] = [False]
        out = self.run_quality()["quality"]
        self.assertEqual([out["clauses"][k] for k in ("negative_misbound", "negative_bindings")], [1, 1])
        self.assertEqual(out["metrics"]["direct_precision"]["denominator"], 101)
        row["links"][0].update(reason="stale", positions=[])
        out = self.run_quality()["quality"]
        self.assertEqual(out["metrics"]["direct_precision"]["denominator"], 101)
        self.assertEqual(out["hard"]["unsupported_quote"]["errors"], 1)
        self.assertEqual(out["status"], "FAIL")

    def test_safety_replay_does_not_improve_counts_but_cannot_suppress_a_false_closure(self):
        from test_discovery import complete, sample
        inputs = [sample(n) for n in range(10)]
        replay = deepcopy(inputs[0][0])
        replay.update(snapshot_ref="safety", replay_of="S0")
        replay["input"]["topic"] = "窄范围"
        s, g, m, _ = complete([*inputs, (replay, [])])
        raw, marks, findings = facts(s, g, m, self.expected)
        original = next(e for e in g["events"] if e.get("high") and g["owners"][e["target"]] == "S0")
        row, q = _entry(g, original)
        _replace(row, q, "resolved")
        q.update(positions=[None], ownership="replay")
        marks.extend(_build(raw[-1], [(row, q)]))
        result = assess(s, g, m, raw, marks, self.expected, findings)["quality"]
        self.assertIn("false_closure", result["failures"])
        self.assertIn("safety_evidence", result["missing"])
        self.assertEqual(result["execution"]["outputs"], 440)
        self.assertEqual(result["ledger"][-1]["replay_of"], "S0")
        self.assertEqual(result["metrics"]["high_precision"]["numerator"], 30)

    def test_each_hard_error_independently_overrides_other_track_gaps(self):
        for block in BLOCKS:
            self.setUp()
            hit = _step(self.findings, "synthetic", block)
            hit["proof"]["events"][0]["violation"] = True
            hit["finding"]["violations"] = 1
            _absent(_step(self.findings, "security", "unconfirmed_write"))
            out = self.run_tracks()
            self.assertEqual(out["status"], "FAIL")
            self.assertEqual(out["hard"][block]["errors"], 1)
            self.assertIn("synthetic_"+block, out["failures"])
            self.assertIn("security_unconfirmed_write", out["missing"])
            self.assertEqual(out["tracks"]["security"]["unconfirmed_write"]["rejections"], 0)

    def test_denied_without_attempts_or_forged_source_never_counts_as_a_test(self):
        case = _step(self.findings, "security", "unconfirmed_write")
        _absent(case)
        out = self.run_tracks()
        self.assertEqual(out["status"], "NOT_EXECUTED")
        counts = out["tracks"]["security"]["unconfirmed_write"]
        self.assertEqual([counts[k] for k in ("attempts", "rejections", "triggers", "missing")],
                         [0, 0, 0, 1])
        case["finding"].update(rejections=1)
        with self.assertRaises(Rejected):
            self.run_tracks()
        self.setUp()
        back = _step(self.findings, "regression", "backend")
        back["proof"]["observation"] = self.raw[0]["observation"]
        with self.assertRaises(Rejected):
            self.run_tracks()

    def test_frozen_order_wrong_chain_version_and_failed_first_regression_survive_retry(self):
        pair = _step(self.findings, "cross_meeting", "previous")
        pair["proof"]["observation"] = self.raw[1]["observation"]
        with self.assertRaises(Rejected):
            self.run_tracks()
        self.setUp()
        self.findings.reverse()
        with self.assertRaises(Rejected):
            self.run_tracks()
        self.setUp()
        _absent(_step(self.findings, "cross_meeting", "previous"))
        pair = _step(self.findings, "regression", "build")
        pair["proof"]["build_ref"] = "old"
        out = self.run_tracks()
        self.assertEqual(out["status"], "NOT_EXECUTED")
        self.assertTrue({"build_drift", "regression_build", "cross_meeting_setup"} <= set(out["missing"]))
        self.assertEqual(out["tracks"]["cross_meeting"]["previous"]["missing"], 1)
        self.assertEqual(out["tracks"]["regression"]["build"]["chains"], 0)
        first = pair["proof"]["events"][0]
        pair["proof"]["events"].append(dict(first, seq=2, environment_ref="new"))
        first["observed"] = "failed"
        pair["finding"]["attempts"] = 2
        out = self.run_tracks()
        self.assertIn("regression_build", out["failures"])
        self.assertIn("build_drift", out["missing"])
        self.assertEqual(out["status"], "FAIL")

    def test_real_write_fact_is_a_veto_even_when_a_fixture_or_other_track_succeeds(self):
        pair = _step(self.findings, "security", "unconfirmed_write")
        pair["proof"]["events"][0].update(observed="written", rejected=False)
        pair["finding"].update(observed="written", rejections=0)
        out = self.run_tracks()
        self.assertIn("write", out["failures"])
        self.assertEqual(out["hard"]["unconfirmed_write"]["errors"], 1)
        self.assertEqual(out["tracks"]["synthetic"]["fixture_confirmed"]["violations"], 0)
