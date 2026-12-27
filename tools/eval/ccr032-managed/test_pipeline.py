"""32-14. Private synthetic integration tests. No external directory or identity input."""
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from adjudicator import Judge
from blind import Blind
from bundle import DISTRIBUTION, verify_distribution
from controller import EvidenceGate
from freeze import group_sources
from journal import Journal
from registry import Registry
from rubrics import Book
from stages import ORDER
from test_blind import mark
from test_freeze import context, fixture, environment, expected_tracks
from test_registry import record
from test_slots import complete
from test_stop import Exercise
from wire import Rejected, decode, encode, require, sha


def session(exercise, kind, execute):
    """One synthetic view lease. Never send a whole batch or a ticket to a desk."""
    args, ref = exercise.issue(kind, {}, view=True)

    def show(permit, guard):
        execute(permit, guard)
        return True

    exercise.controller.present(*args[:2], kind=kind, ticket_ref=ref, show=show,
                                clear=lambda: True)


def check_blind(x, gate, book, exposures, notes, commit):
    # Wire through Controller.present so the grant, ticket, epoch, role and
    # subject are rechecked on every paper, even when the desk has no input.
    active = []

    def identity(role):
        permit, guard = active[0]
        guard()
        require(permit.role == role, "DENIED")
        return permit.subject_ref

    def sealed(kind):
        require(kind in ("timing_collected", "answers"), "DENIED")
        return gate._original(kind)[0]

    blind = Blind(book, exposures, notes, identity, read_lock=sealed)
    result = {}

    def q(permit, guard):
        active.append((permit, guard))
        try:
            for _ in notes:
                mark(blind, blind.present())
            result["answers"] = blind.lock()
        finally:
            active.clear()

    def v(permit, guard):
        active.append((permit, guard))
        try:
            result["timing"] = dict(events=blind.unblind())
        finally:
            active.clear()

    session(x, "answers", q)
    commit("answers", result["answers"])
    session(x, "timing", v)
    commit("timing", result["timing"])
    return result["answers"], result["timing"]["events"]


class PipelineTests(TestCase):
    def test_engineering_entry_cannot_select_an_external_domain(self):
        folder = Path(__file__).resolve().parent
        for args in [[], ["--lane", "holdout"], ["--lane", "managed"]]:
            trial = subprocess.run([sys.executable, "-B", "-E", "-s", "controller.py", *args],
                                   cwd=folder, capture_output=True, check=False)
            self.assertEqual(trial.returncode, 1)
            self.assertEqual(decode(trial.stdout), dict(status="REJECTED", code="DENIED"))
            self.assertFalse(trial.stderr)
        for mode in ("holdout", "managed", "replay"):
            data = record()
            data["root"]["mode"] = mode
            with self.assertRaises(Rejected):
                Registry(lambda: data, lambda: 1000)

    def test_shipped_module_closure_and_no_downgrade(self):
        folder = Path(__file__).resolve().parent
        files = {name: (folder / name).read_bytes() for name in DISTRIBUTION}
        expected = dict(lane="synthetic", files={name: (len(b), sha(b)) for name, b in files.items()},
                        python="3.13.14", node="22.23.2", playwright="1.66.0-alpha-2026-11-18")
        self.assertEqual(len(files), 43)
        self.assertFalse(any(k.startswith("test_") for k in files))
        verify_distribution(files, expected)
        for patch in [dict(files, **{"controller.py": b"older"}),
                      dict(files, **{"cli.py": b"replay"}),
                      dict(files, **{"test_pipeline.py": b"fixture"})]:
            self.assertRaises(Rejected, verify_distribution, patch, expected)
        for field in ("python", "node", "playwright"):
            self.assertRaises(Rejected, verify_distribution, files, dict(expected, **{field:"older"}))

    def test_before_admission_unapproved_misbound_and_different_registry(self):
        with TemporaryDirectory() as op, TemporaryDirectory() as other, Exercise(
                Path(op)) as x, Exercise(Path(other)) as y:
            c = x.controller
            self.assertTrue(c.check_approver("chief"))
            self.assertRaises(Rejected, c.check_approver, "personV")
            for attr in ("missing", "epoch", "batch", "action", "parents", "tool", "approver_refs"):
                args, ref = x.issue("S", dict(test="gate"))
                valid = x.tickets.pop(ref)
                if attr != "missing":
                    x.tickets[ref] = dict(valid, **{attr:["personV"] if attr == "approver_refs" else "wrong"})
                with self.assertRaises(Rejected):
                    c.submit(*args, ticket_ref=ref)
                self.assertEqual(c.stages.stage_no, 0)
                x.tickets.clear()
            with self.assertRaises(Rejected):
                x.commit("P", dict(skipped="S"))
            args, ref = y.issue("S", dict(test="gate"))
            with self.assertRaises(Rejected):
                c.submit(*args, ticket_ref=ref)
            self.assertEqual(c.stages.stage_no, 0)
            c.stop("contaminated")
            self.assertRaises(Rejected, c.guard)
            self.assertEqual(Journal.recover(Path(op))["committed"], 0)

    def test_after_intake_revocation_denies_evidence_and_replay(self):
        s, *_ = fixture()
        with TemporaryDirectory() as root, Exercise(Path(root), groups=group_sources(s)) as x:
            c = x.controller
            original = x.commit("S", s)
            self.assertEqual(c.stages.state, "admitted")
            x.record["root"]["status"] = "revoked"
            self.assertRaises(Rejected, c.guard)
            self.assertTrue(x.masked.is_set() and x.terminated.is_set())
            x.record["root"]["status"] = "active"
            self.assertRaises(Rejected, c.journal.read, original)
            self.assertRaises(Rejected, c.guard)
            meta = Journal.recover(Path(root))
            self.assertEqual((meta["state"], meta["committed"]), ("cleanup_only", 1))
            self.assertEqual(x.notified, [(original["id"],)])

    def test_end_to_end_20_stages_include_every_original_and_close_by_metadata(self):
        from quality import assess, lock
        from review import Review, timing_lock
        from test_quality import facts
        from test_review import Approvals

        s, g, m, labels, items, cal, p = fixture()
        groups = group_sources(s)
        evidence = EvidenceGate(groups, record()["roles"])
        with TemporaryDirectory() as root, Exercise(
                Path(root), groups=groups, validate=evidence) as x:
            c = x.controller
            expectations = expected_tracks(p, s)
            ctx = context(c, items, p, expectations)
            gate = environment(c, items, p, expectations=expectations)
            board = Approvals(c)
            review = Review(c, lambda: encode(ctx), board)
            evidence.attach(gate, review)
            path = []

            def publish(kind, checked):
                evidence.expect(kind, checked)
                receipt = x.commit(kind, checked)
                path.append(kind)
                self.assertEqual(receipt["stage_no"], len(path))
                return receipt

            # A correct permit cannot turn a substituted item into an authorized delivery.
            evidence.expect("S", s)
            with self.assertRaises(Rejected):
                x.commit("S", dict(asserted=True))
            self.assertEqual(c.stages.stage_no, 0)
            for kind, payload in dict(S=s, **{k:labels[k] for k in "ABLC"}, G=g, M=m, P=p).items():
                publish(kind, payload)
            frozen = gate.assemble()
            publish("F", frozen)
            publish("start_quality", gate.release("A17"))
            self.assertTrue(c.recheck_release("start_quality"))
            # The perfect-score vector exercises 440 independent adjudications.
            # An unmodified renderer producing no rows is tested separately in JS.
            raw, marks, findings = facts(s, g, m, expectations)
            self.assertEqual((len(raw), len(marks), len(findings)), (10, 440, len(expectations)))
            publish("observations", dict(raw=raw))
            q_receipt = publish("tracks", dict(marks=marks, findings=findings))
            observed = gate._original("observations")[0]["raw"]
            checked = gate._original("tracks")[0]
            result = assess(s, g, m, observed, checked["marks"], expectations, checked["findings"])
            self.assertEqual(result["quality"]["status"], "PASS")
            self.assertEqual(result["tracks"]["status"], "PASS")
            quality = lock(observed, checked["marks"], result, q_receipt["id"])
            publish("quality_lock", dict(quality, result=result))
            publish("start_timing", gate.release("A19"))

            book = Book(s, g, m, p, labels, raw=encode(ctx), frozen=frozen)
            with Judge(book, lambda: c.recheck_release("start_timing")) as judge:
                exposures = complete(x, p, items, s, judge, book)
                notes = judge.seal()
            self.assertEqual((len(exposures), len(notes)), (80, 80))
            publish("timing_collected", dict(exposures=exposures, notes=notes))
            answers, events = check_blind(x, gate, book, exposures, notes, publish)
            self.assertFalse(answers["conflicts"] or answers["missing"])
            initial = timing_lock(m, p, cal, events, answers)
            self.assertEqual(initial["result"]["paired"], 40)
            publish("timing_lock", initial)
            with self.assertRaises(Rejected):
                review.compare()
            check = review.propose()
            board.attest(check)
            publish("review_lock", review.lock("attestV"))
            proposal = review.compare()
            self.assertEqual((proposal["mode"], proposal["status"], proposal["recommendation"]),
                             ("E", "PASS", "exercise_only"))
            self.assertEqual(len(proposal["rows"]), 52)
            self.assertEqual(proposal["passed"], {"G1": 19, "G2": 17, "B3": 16})
            self.assertFalse(proposal["differences"])
            from test_disposal import closeout, preview
            view = preview(c.stops, proposal, result, initial["result"])
            self.assertEqual(view["real_verdict"], "NOT_EXECUTED")
            self.assertIs(view["release"], False)
            board.sign(proposal)
            final = publish("verdict", review.decide("attestChief"))
            self.assertEqual(tuple(path), ORDER)
            self.assertEqual(c.stops.events[0]["reason_code"], "reviewed")
            self.assertTrue(x.masked.is_set() and x.terminated.is_set())
            self.assertRaises(Rejected, c.journal.read, final)
            inventory = Journal.recover(Path(root))
            self.assertGreaterEqual(inventory["committed"], len(ORDER) + 80*5)
            cleanup = closeout(c.stops, inventory)
            self.assertEqual(cleanup["status"], "closed")
            self.assertEqual(cleanup["expected"], cleanup["cleared"])
            self.assertFalse(any(cleanup["residual"].values()))

    def test_reserve_is_admission_only_and_new_cross_partition_link_stops_locked_batch(self):
        from admission import coverage
        from review import Review
        from test_discovery import complete as ballots, sample
        from test_review import Approvals

        reserve = sample(10)[0]
        reserve["partition"] = "reserve"
        s, g, m, labels = ballots([sample(i) for i in range(10)] + [(reserve, [])])
        groups = group_sources(s)
        roster = {k: v["sources"] for k, v in coverage(s).items()}
        self.assertEqual((len(roster), len(groups)), (11, 10))
        for contaminate in (True, False):
            evidence = EvidenceGate(groups, record()["roles"])
            with TemporaryDirectory() as root, Exercise(
                    Path(root), groups=roster, validate=evidence) as x:
                c = x.controller
                from roster import plan
                _, _, _, _, items, cal, _ = fixture()
                p = plan(m, cal)
                gate = environment(c, items, p, expectations=expected_tracks(p, s))
                evidence.attach(gate, Review(c, lambda: b"", Approvals(c)))
                def put(k, data):
                    evidence.expect(k, data)
                    return x.commit(k, data)["id"]

                ids = [put("S", s)]
                x.groups = tuple(groups)
                ids.extend(put(k, labels[k]) for k in "AB")
                self.assertEqual(c.stages.state, "labels_locked")
                if contaminate:
                    x.record["groups"][next(iter(groups))]["sources"].extend(roster[reserve["group"]])
                    with self.assertRaises(Rejected):
                        put("L", labels["L"])
                    self.assertRaises(Rejected, c.guard)
                    self.assertEqual(c.stages.stage_no, 3)
                    self.assertEqual(c.stops.events[0]["affected_refs"], tuple(ids))
                    self.assertEqual(x.notified, [tuple(ids)])
                else:
                    for k, value in dict(L=labels["L"], C=labels["C"], G=g, M=m, P=p).items():
                        put(k, value)
                    put("F", gate.assemble())
                    self.assertEqual(c.stages.state, "frozen")
                    self.assertFalse(any(reserve["group"] in row["group_set"]
                                         for row in x.record["grants"]))
