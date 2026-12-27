"""32-13 engineering checks. All identities and approvals are simulated."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from types import SimpleNamespace

from decision import ALL, UPSTREAM, adjudicate
from freeze import CANDIDATE, group_sources
from review import Review, differences, digest, timing_lock
from wire import Rejected, encode
from algorithms import call
from rebuild import events, interval, reconstruct, slot_proof, times
from test_blind import desk, mark, series
from test_freeze import context, expected_tracks, fixture
from test_quality import facts
from test_stop import Exercise, synthetic_item
from stages import ORDER
from journal import Journal
from rubrics import Book
import quality


class Approvals:
    """No real registration, identities or permission changes."""
    def __init__(self, controller):
        self.c = controller
        self.data = dict(board=dict(batch=controller.batch, run=controller.run, epoch=controller.epoch,
                                    chief="chief", audience_ref="internal", risks=[],
                                    withdrawal_ref="exerciseWithdrawal",
                                    independence=dict(v_ref="personV", q_ref="personQ",
                                                      proof_ref="exerciseIndependence"),
                                    upstream=[dict(case=k, build_ref=CANDIDATE,
                                                   evidence_ref="proof-"+k, status="PASS",
                                                   first_status="PASS") for k in UPSTREAM]))

    def __call__(self, ref):
        return deepcopy(self.data[ref])

    def _test_only(self, ref, content, actor, kind, action, decision):
        c, board = self.c, self.data["board"]
        signoff = dict(scope_ref=digest(content), parents=c.stages.ticket_parents(kind),
                       decision=decision, risk_refs=[r["risk_ref"] for r in board["risks"]],
                       audience_ref=board["audience_ref"], valid_until=100000, receipt_ref=ref)
        self.data[ref] = dict(batch=c.batch, run=c.run, epoch=c.epoch, stage_no=c.stages.stage_no+1,
                              actor=actor, action=action, signed_at=c.now(), signoff=signoff)

    def attest(self, proposal):
        self._test_only("attestV", proposal, "personV", "review_lock", "reconcile", "sealed")

    def sign(self, decision):
        self._test_only("attestChief", decision, "chief", "verdict", "report", decision["status"])


def sample():
    s, g, m, labels, items, cal, p = fixture()
    c = SimpleNamespace(batch="batch1", run="run1", device_ref="device1", epoch=1)
    ctx = context(c, items, p, expected_tracks(p, s))
    frozen = dict(context_sha256=digest(ctx), versions=ctx["versions"],
                  material_sha256=ctx["review"]["material_digest"])
    book = Book(s, g, m, p, labels, raw=encode(ctx), frozen=frozen)
    exposures, notes = series(book)
    for row in exposures:
        duration = 10 if row["arm"] == "baseline" else 7
        row["elapsed_ms"] = duration
        row["end_tick"] = row["attempts"][-1]["received_tick"] = row["start_tick"]+duration
    q = desk(book, exposures, notes, book.actor)
    for _ in notes:
        mark(q, q.present())
    answers = q.test_store["answers"] = q.lock()
    observed = q.unblind()
    raw, marks, findings = facts(s, g, m, ctx["expectations"])
    result = quality.assess(s, g, m, raw, marks, ctx["expectations"], findings)
    source = dict(**labels, S=s, G=g, M=m, P=p, F=frozen, observations=dict(raw=raw),
                  tracks=dict(marks=marks, findings=findings), answers=answers,
                  timing_collected=q.test_store["timing_collected"])
    initial = dict(timing=dict(events=observed),
                   quality_lock=dict(quality.lock(raw, marks, result, "q"), result=result),
                   timing_lock=timing_lock(m, p, cal, observed, answers))
    return source, initial, ctx, book, cal


def commit_events(c, exposures):
    """A19 synthesis in a private real Journal. test_pipeline runs Slots + Judge."""
    release = c.stages.receipt("start_timing")
    number = 0

    def store(kind, data):
        nonlocal number
        number += 1
        blob = encode(dict(schema="ccr032/1", release=release["id"], event=kind,
                           session=row["session"], slot=row["slot"], payload=data))
        return c.journal.publish(kind, blob, stage_no=release["stage_no"],
                                 subject=row["actor_ref"], grant="exercise", slot=f"example{number}")

    for row in exposures:
        result = store("consume", {k: row[k] for k in
                                   "slot pair arm reader target cap_ms actor_ref session".split()})
        row["consume_seq"] = result["seq"]
        store("start", dict(start_tick=row["start_tick"], frequency=row["frequency"]))
        store("display", dict(packet_sha256=digest(dict(sample=row["session"]))))
        for a in row["attempts"]:
            store("attempt", dict(seq=a["seq"], received_tick=a["received_tick"], answer=a["answer"]))
            store("judgment", dict(seq=a["seq"], correct=a["correct"]))
        store("terminal", dict(end_state=row["end_state"], elapsed_ms=row["elapsed_ms"],
                               end_tick=row["end_tick"], wrong_attempts=row["wrong_attempts"],
                               row_sha256=digest(row)))


class ReviewTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source, cls.initial, cls.ctx, cls.book, cls.cal = sample()
        cls.v = reconstruct(cls.source, cls.ctx)

    def disposition(self, board, diffs=()):
        return adjudicate(CANDIDATE, board, self.v["quality"], self.v["tracks"],
                          self.v["timing"], list(diffs))

    def test_e1_both_seals_intervals_attribution_and_order(self):
        source, v = self.source, self.v
        self.assertEqual(differences(source, v, self.initial, "q"), [])
        for name in ("owner", "count", "order", "slot", "interval", "receipt", "clock"):
            with self.subTest(name=name):
                initial = deepcopy(self.initial)
                q = initial["quality_lock"]["result"]["quality"]
                ledger = q["ledger"][0]["rows"]
                if name == "owner":
                    ledger[0]["target"] = ledger[1]["target"]
                if name == "count":
                    q["execution"]["matched"] += 1
                if name == "order":
                    ledger.reverse()
                if name == "slot":
                    initial["timing"]["events"][0]["slot"] = 80
                if name == "interval":
                    q["metrics"]["top3"]["interval"]["ci95"][0] = "0.999999"
                if name == "receipt":
                    initial["timing_lock"]["unblind_ref"] = "fake"
                if name == "clock":
                    initial["timing_lock"]["result"]["arms"]["baseline"]["quartiles_ms"][1] = "4"
                diffs = differences(source, v, initial, "q")
                self.assertTrue(diffs)
                self.assertEqual(self.disposition(dict(upstream=[], risks=[]), diffs)["status"], "FAIL")

    def test_e1_actual_exposure_and_blind_paper(self):
        source, ctx = self.source, self.ctx
        snapshots = {r["snapshot_ref"]: r["input"] for r in source["S"]["selections"]}
        for key in ("slot", "arrival", "actor", "paper", "mark", "receipt", "verdict"):
            collected, answers = deepcopy(source["timing_collected"]), deepcopy(source["answers"])
            row = collected["exposures"][0]
            ballot = answers["rows"][0]
            if key == "slot":
                row["slot"] = 2
            if key == "arrival":
                row["attempts"][-1]["received_tick"] -= 1
            if key == "actor":
                row["actor_ref"] = "swapped"
            if key == "paper":
                ballot["paper"]["prompt"] = "changed"
            if key == "mark":
                ballot["mark"]["judgment"] = "conflict"
            if key == "receipt":
                ballot["mark"]["q_receipt"] = "new"
            if key == "verdict":
                row["attempts"][0]["correct"] = True
            with self.subTest(key=key), self.assertRaises(Rejected):
                events(self.book._slots, collected, answers, ctx["roles"], ctx["items"],
                       snapshots, source["G"]["owners"])

    def test_e2_exact_ratio_one_ms_short_zero_baseline_and_39_pairs(self):
        m, p = self.source["M"], self.source["P"]
        rows = self.v["events"]
        for name, expected in (("exact", "PASS"), ("one", "FAIL"), ("zero", "NOT_EXECUTED"),
                               ("unpaired", "NOT_EXECUTED")):
            data = deepcopy(rows)
            if name == "zero":
                for event in data:
                    if event["arm"] == "baseline":
                        event["elapsed_ms"] = 0
            if name == "one":
                for event in [r for r in data if r["arm"] == "candidate"][20:]:
                    event["elapsed_ms"] += 1
            if name == "unpaired":
                data = data[:-2]
            with self.subTest(name=name):
                result = times(p, data)
                self.assertEqual(result, call("timing", m, p, self.cal, data))
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["paired"], 39 if name == "unpaired" else 40)
                if name == "exact":
                    self.assertEqual(result["gain"], "0.3")
                    self.assertEqual(result["arms"]["baseline"]["quartiles_ms"], ["10.0"]*3)
                    self.assertEqual(result["interval"]["valid"], 10000)
                    self.assertTrue(result["interval"]["uncertain"])
        empty = interval({"only": []})
        self.assertEqual(empty["valid"], 0)
        self.assertIsNone(empty["ci95"])
        mixed = interval({"empty": [], "normal": [[10, 7]]})
        self.assertEqual(mixed["ci95"], ["0.3", "0.3"])
        self.assertTrue(0 < mixed["valid"] < 10000)

    def test_e3_review_case_dispositions_priorities_and_versions(self):
        c = SimpleNamespace(batch="batch1", run="run1", epoch=1)
        board = Approvals(c)("board")
        good = self.disposition(board)
        self.assertEqual(good["status"], "PASS")
        self.assertEqual(good["recommendation"], "exercise_only")
        self.assertEqual(set(good["rows"]), set(ALL))
        self.assertEqual(good["passed"], dict(G1=19, G2=17, B3=16))
        for field in ("withdrawal_ref", "independence"):
            partial = deepcopy(board)
            if field == "withdrawal_ref":
                partial[field] = None
            else:
                partial[field]["proof_ref"] = None
            self.assertEqual(self.disposition(partial)["status"], "NOT_EXECUTED")
        wrong = deepcopy(self.v["quality"])
        wrong["missing"].append("before_merge")
        wrong["failures"].append("inequivalent")
        verdict = adjudicate(CANDIDATE, board, wrong, self.v["tracks"], self.v["timing"], [])
        self.assertEqual(verdict["rows"]["B3-03-D"], "FAIL")
        self.assertIn("before_merge", verdict["missing"])
        board["upstream"][0]["build_ref"] = "other"
        self.assertEqual(self.disposition(board)["status"], "NOT_EXECUTED")
        board["upstream"].pop(0)
        self.assertEqual(self.disposition(board)["status"], "NOT_EXECUTED")
        board = Approvals(c)("board")
        board["risks"].append(dict(level="high", state="open", risk_ref="highRisk"))
        self.assertEqual(self.disposition(board)["status"], "NOT_EXECUTED")
        board["upstream"][0]["first_status"] = "FAIL"
        self.assertEqual(self.disposition(board)["status"], "FAIL")
        board["upstream"].append(deepcopy(board["upstream"][0]))
        self.assertRaises(Rejected, self.disposition, board)

    def test_e3_commit_v_before_comparison_and_independent_approval(self):
        def validate(kind, payload, permit):
            if kind in ("review_lock", "verdict"):
                return review.validate(kind, payload, permit)
            return synthetic_item(kind, payload, permit)

        groups = group_sources(self.source["S"])
        with TemporaryDirectory() as directory, Exercise(Path(directory), groups=groups,
                                                        validate=validate) as x:
            c = x.controller
            data = deepcopy({**self.source, **self.initial})
            for k in ORDER:
                if k == "review_lock":
                    break
                if k == "timing_collected":
                    commit_events(c, data[k]["exposures"])
                if k == "quality_lock":
                    data[k]["q_receipt"] = c.stages.receipt("tracks")["id"]
                x.commit(k, data.get(k, {"fixture": "E"}))
            history = c.journal.slot_events()
            rows = data["timing_collected"]["exposures"]
            self.assertRaises(Rejected, slot_proof, [], rows)
            moved = deepcopy(rows)
            for row in moved:
                row["start_tick"] += 20
                row["end_tick"] += 20
                for entry in row["attempts"]:
                    entry["received_tick"] += 20
            self.assertRaises(Rejected, slot_proof, history, moved)
            self.assertRaises(Rejected, slot_proof, history,
                              [dict(rows[0], consume_seq=1), *rows[1:]])
            self.assertRaises(Rejected, slot_proof, history[:-1], rows)
            approval = Approvals(c)
            review = Review(c, lambda: encode(self.ctx), approval)
            accessed = []
            original = c.journal.read_many

            def observe(receipts):
                accessed.extend(r["kind"] for r in receipts)
                return original(receipts)

            c.journal.read_many = observe
            approval.data["board"]["independence"]["v_ref"] = "personQ"
            self.assertRaises(Rejected, review.propose)
            approval.data["board"]["independence"]["v_ref"] = "personV"
            proposal = review.propose()
            self.assertFalse({"quality_lock", "timing_lock", "timing"}.intersection(accessed))
            approval.attest(proposal)
            approval.data["attestV"]["actor"] = "personQ"
            self.assertRaises(Rejected, review.lock, "attestV")
            approval.attest(proposal)
            v = review.lock("attestV")
            self.assertRaises(Rejected, review.compare)
            self.assertFalse({"quality_lock", "timing_lock", "timing"}.intersection(accessed))
            x.commit("review_lock", v)
            result = review.compare()
            self.assertEqual(result["status"], "PASS", result["differences"])
            self.assertTrue({"quality_lock", "timing_lock"}.issubset(accessed))
            approval.sign(result)
            original_events = c.journal.slot_events
            try:
                c.journal.slot_events = lambda: history[:-1]
                self.assertRaises(Rejected, review.compare)
                self.assertRaises(Rejected, review.decide, "attestChief")
            finally:
                c.journal.slot_events = original_events
            approval.data["attestChief"]["actor"] = "personV"
            self.assertRaises(Rejected, review.decide, "attestChief")
            approval.sign(result)
            verdict = review.decide("attestChief")
            approval.data["attestChief"]["signoff"]["valid_until"] -= 1
            self.assertRaises(Rejected, review.decide, "attestChief")
            approval.sign(result)
            x.commit("verdict", verdict)
            self.assertRaises(Rejected, review.compare)


class SignatureCommitTests(TestCase):
    """Exercise only the last publication fence on lightweight E stage fixtures."""
    def check_boundary(self, target, scenario):
        def validate(kind, payload, permit):
            if kind in ("review_lock", "verdict"):
                review._watch(kind)
            return synthetic_item(kind, payload, permit)

        with TemporaryDirectory() as directory, Exercise(Path(directory), validate=validate) as x:
            c = x.controller
            board = Approvals(c)
            review = Review(c, lambda: b"", board)
            review._board = encode(board("board"))
            review._roles, review._roster = x.record["roles"], encode(x.record["groups"])
            payload = dict(status="PASS")
            for k in ORDER:
                if k == "review_lock":
                    board.attest(payload)
                    board.data["attestV"]["signoff"]["valid_until"] = 1001
                    review._attestation = encode(board("attestV"))
                if k == "verdict":
                    board.sign(payload)
                    review._chief = encode(board("attestChief"))
                if k == target:
                    break
                x.commit(k, payload)
            original = c.journal.publish
            before = c.stages.stage_no
            probes = []

            def change(phase):
                if phase != "before_commit":
                    return
                probes.append(phase)
                if scenario == "expires":
                    x.now = 1001
                elif scenario == "replace":
                    board.data["attestChief"]["signoff"]["scope_ref"] = "changed"
                elif scenario == "withdraw":
                    del board.data["attestV"]
                elif scenario == "board":
                    board.data["board"]["audience_ref"] = "changed"

            def interposed(*args, **kwargs):
                return original(*args, **kwargs, checkpoint=change)

            c.journal.publish = interposed
            args, ref = x.issue(target, payload)
            if scenario == "wrong_sequence":
                x.tickets[ref]["stage_no"] += 2
            self.assertRaises(Rejected, c.submit, *args, ticket_ref=ref)
            self.assertEqual(probes, [] if scenario == "wrong_sequence" else ["before_commit"])
            self.assertEqual(c.stages.stage_no, before)
            self.assertRaises(Rejected, c.stages.receipt, target)
            self.assertEqual(Journal.recover(Path(directory))["committed"], before)

    def test_e3_precommit_swap_expiry_withdrawal_board_and_stage_binding(self):
        for target, scenarios in (("review_lock", ("expires", "withdraw", "wrong_sequence")),
                                  ("verdict", ("expires", "replace", "board", "wrong_sequence"))):
            for scenario in scenarios:
                with self.subTest(target=target, scenario=scenario):
                    self.check_boundary(target, scenario)
