"""32-14 E1/E2. All management reads, copies, notifications and signatures synthetic."""
from copy import deepcopy
from datetime import timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import audience
import disposal
from custody import Custody
from journal import Journal
from stop import DAY_MS, StopLedger, Window
from wire import Rejected, encode, sha


class Clearance:
    """Test-only registry. No file operations, actual authority or user data."""
    def __init__(self, stops, inventory):
        self.stops, self.inventory = stops, inventory
        first, last = stops.events[0], stops.events[-1]
        # Protected first-stop proof comes from the independent control ledger.
        # In particular it does not use the caller's recovered inventory.
        original = stops.journal_state
        self.policy = dict(
            stage="A06", mode="E", batch=first["batch"], epoch=first["epoch"] - 1,
            run="run1" if original is None else original["run"],
            scope_ref="clearance", approved_at=stops.window.first_access,
            cleanup_until=stops.window.cleanup_until, owner="owner", chief="chief",
            custodian="personD", verifier="personV")
        if original is None:
            committed, pending, tip = [], [], None
        else:
            committed, pending, tip = disposal._journal(original, self.policy)
        known = set(committed + pending)
        self.allocated = dict(journal=committed, pending=pending,
                              derived=sorted(set(last["affected_refs"]) - known))
        for name in disposal.COPIES:
            self.allocated[name] = ["copy_" + name]
        self.manifest = dict(policy_ref=sha(encode(self.policy)),
                             first_stop_ref=disposal._stop(stops.events[:1]),
                             journal="not_created" if original is None else "created",
                             inventory_ref=disposal._snapshot(original),
                             allocated_ref=sha(encode(self.allocated)))
        self.ledger = dict(scope_ref="clearance", stop_ref=disposal._stop(stops.events), tip=tip,
                           allocated=self.allocated, cleared=deepcopy(self.allocated),
                           notice_ref="notice" if last["reason_code"] != "reviewed" else None)
        self.now = last["effective_at"] + 2
        self.signed = dict(D=self.now - 1, V=self.now)

    def receipt(self, role, issue):
        if role not in self.signed:
            return None
        return dict(actor="person" + role, issue_ref=issue, signed_at=self.signed[role],
                    previous=None if role == "D" else "signedD", receipt_ref="signed" + role)

    def verify(self):
        return disposal.closeout(self.stops, self.inventory, read_policy=lambda: self.policy,
                                 read_manifest=lambda: self.manifest,
                                 read_clearance=lambda: self.ledger, read_receipt=self.receipt,
                                 clock=lambda: self.now)


def closeout(stops, inventory=None):
    return Clearance(stops, inventory).verify()


def stop_record(*, reason="interrupted", until=None, notify=True, refs=()):
    window = Window(1000, 4000, timezone.utc, cleanup_until=until)
    stops = StopLedger("batch1", 1, window, run="run1", mask=lambda: True, terminate=lambda: True,
                       seal=lambda: True, notify=lambda _: notify)
    for ref in refs:
        stops.record(ref)
    if reason:
        stops.stop(reason, 2000)
    return stops


class DisposalTests(TestCase):
    def test_early_before_journal_and_missing_authority(self):
        stops = stop_record()
        approved = closeout(stops)
        self.assertEqual(approved["status"], "closed")
        self.assertEqual(approved["due_at"], DAY_MS + 2000)
        self.assertEqual(approved["expected"], approved["cleared"])
        for change in (dict(stage="A21"), dict(mode="holdout"), dict(epoch=2), dict(batch="b"),
                       dict(custodian="personV"), dict(approved_at=1001)):
            proof = Clearance(stops, None)
            proof.policy.update(change)
            with self.subTest(change=change), self.assertRaises(Rejected):
                proof.verify()

    def test_stage_and_unfinished_write_without_reopening_body(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            stops = stop_record(reason=None)
            journal = Journal(root, batch="batch1", run="run1", epoch=1,
                              guard=stops.guard, clock=lambda: 1000)
            stops.bind_journal(journal.inventory)
            committed = journal.publish("S", encode(dict(opaque=7)), stage_no=1,
                                        subject="D", grant="g", slot="first")
            stops.record(committed["id"])
            stops.record("active_slot")

            def cut(step):
                if step == "published":
                    stops.stop("revoked", 2000)

            with self.assertRaises(Rejected):
                journal.publish("A", encode(dict(opaque=1)), stage_no=2, subject="A",
                                grant="x", slot="second", checkpoint=cut)
            with patch.object(Custody, "take", side_effect=AssertionError("unexpected body read")):
                inventory = Journal.recover(root)
                result = closeout(stops, inventory)
                self.assertEqual(result["status"], "closed")
                self.assertRaises(Rejected, closeout, stops, None)
                self.assertEqual(stops.journal_state, inventory)
                for changes in (dict(batch="other"), dict(run="other"), dict(epoch=2),
                                dict(committed=2, pending=0), dict(claims=inventory["claims"][::-1]),
                                dict(tip="0" * 64), dict(pending=0, claims=inventory["claims"][:1])):
                    with self.subTest(changes=changes), self.assertRaises(Rejected):
                        closeout(stops, inventory | changes)
                self.assertEqual([result["expected"][k] for k in
                                  ("journal", "pending", "derived")], [1, 1, 1])
                self.assertNotIn(committed["id"], repr(result))
                with self.assertRaises(Rejected):
                    journal.read(committed)
                for k in ("pending", "journal", "derived"):
                    proof = Clearance(stops, inventory)
                    proof.allocated[k].clear()
                    with self.assertRaises(Rejected):
                        proof.verify()

    def test_first_stop_manifest_is_mandatory_even_before_creation(self):
        stops = stop_record()
        for change in (None, dict(policy_ref="other"), dict(first_stop_ref="other"),
                       dict(journal="created"), dict(inventory_ref="invented"),
                       dict(allocated_ref="other"), dict(journal="unknown")):
            proof = Clearance(stops, None)
            proof.manifest = None if change is None else proof.manifest | change
            with self.subTest(change=change), self.assertRaises(Rejected):
                proof.verify()
        proof = Clearance(stops, None)
        proof.policy["custodian"] = "differentD"
        self.assertRaises(Rejected, proof.verify)
        proof = Clearance(stops, None)
        proof.ledger["cleared"]["cache"] = proof.allocated["cache"] = []
        self.assertRaises(Rejected, proof.verify)

    def test_bound_but_unavailable_cannot_use_an_unopened_manifest(self):
        proof = Clearance(stop_record(), None)
        for unavailable in (lambda: None, lambda: {}):
            stops = stop_record(reason=None)
            stops.bind_journal(unavailable)
            stops.stop("interrupted", 2000)
            proof.stops = stops
            with self.assertRaisesRegex(Rejected, "^DENIED$"):
                proof.verify()

    def test_created_empty_committed_or_first_claim_never_fall_back_to_derived(self):
        for step in ("empty", "committed", "reserved"):
            with self.subTest(step=step), TemporaryDirectory() as folder:
                root = Path(folder)
                stops = stop_record(reason=None)
                journal = Journal(root, batch="batch1", run="run1", epoch=1,
                                  guard=stops.guard, clock=lambda: 1000)
                stops.bind_journal(journal.inventory)
                args = dict(stage_no=1, subject="D", grant="g", slot="first")
                if step == "committed":
                    receipt = journal.publish("S", encode(dict(opaque=7)), **args)
                    stops.record(receipt["id"])
                elif step == "reserved":
                    def cut(point):
                        if point == "reserved":
                            stops.stop("interrupted", 2000)
                            with self.assertRaises(Rejected):
                                _ = stops.journal_state

                    with self.assertRaises(Rejected):
                        journal.publish("S", encode(dict(opaque=7)), checkpoint=cut, **args)
                stops.stop("interrupted", 2000)
                inventory = Journal.recover(root)
                self.assertRaises(Rejected, closeout, stops, None)
                self.assertRaises(Rejected, closeout, stop_record(), inventory)
                self.assertEqual(closeout(stops, inventory)["status"], "closed")
                spoof = Clearance(stops, None)
                spoof.manifest.update(journal="not_created", inventory_ref=None)
                spoof.ledger["tip"] = None
                spoof.allocated.update(journal=[], pending=[],
                                       derived=list(stops.events[-1]["affected_refs"]))
                spoof.manifest["allocated_ref"] = sha(encode(spoof.allocated))
                spoof.ledger["cleared"] = deepcopy(spoof.allocated)
                self.assertRaises(Rejected, spoof.verify)

    def test_created_recall_preserves_manifest_and_rechecks_after_signing(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            stops = stop_record(reason=None)
            journal = Journal(root, batch="batch1", run="run1", epoch=1,
                              guard=stops.guard, clock=lambda: 1000)
            stops.bind_journal(journal.inventory)
            receipt = journal.publish("S", encode(dict(opaque=7)), stage_no=1,
                                      subject="D", grant="g", slot="first")
            stops.record(receipt["id"])
            stops.record("issued")
            stops.stop("reviewed", 2000)
            proof = Clearance(stops, Journal.recover(root))
            self.assertEqual(proof.verify()["status"], "closed")
            stops.stop("revoked", 3000)
            self.assertRaises(Rejected, proof.verify)
            recalled = Clearance(stops, Journal.recover(root))
            self.assertEqual(proof.manifest, recalled.manifest)
            self.assertTrue(recalled.verify()["recalled"])
            self.assertRaises(Rejected, closeout, stops, None)
            for key in ("manifest", "inventory"):
                x = Clearance(stops, Journal.recover(root))
                receipt_fn = x.receipt

                def replace(role, issue):
                    if role == "V":
                        getattr(x, key).clear()
                    return receipt_fn(role, issue)

                x.receipt = replace
                with self.subTest(key=key), self.assertRaises(Rejected):
                    x.verify()

    def test_two_receipts_only_and_sanitized_residuals(self):
        stops = stop_record()
        x = Clearance(stops, None)
        x.ledger["cleared"]["cache"] = []
        result = x.verify()
        self.assertEqual(result["status"], "cleanup_only")
        self.assertEqual(result["residual"]["cache"], 1)
        self.assertEqual(result["action"], "isolate_and_report")
        for who in "DV":
            x = Clearance(stops, None)
            del x.signed[who]
            self.assertEqual(x.verify()["status"], "cleanup_only")
        for change in (dict(actor="personD"), dict(previous="wrong"), dict(issue_ref="wrong"),
                       dict(receipt_ref="signedD"), dict(signed_at=2000)):
            x = Clearance(stops, None)
            original = x.receipt
            x.receipt = lambda role, ref: (original(role, ref) | change if role == "V"
                                           else original(role, ref))
            with self.assertRaises(Rejected):
                x.verify()

    def test_scope_cannot_include_original_or_outside_ids(self):
        for name, ids in (("originals", ["private"]), ("cache", ["../src"]),
                          ("cache", ["outside"]), ("cache", ["copy_drafts"])):
            x = Clearance(stop_record(), None)
            x.ledger["cleared"][name] = ids
            with self.assertRaises(Rejected):
                x.verify()

    def test_overdue_stays_overdue_even_after_clearance(self):
        for early in (None, 4000):
            x = Clearance(stop_record(until=early), None)
            end = early or DAY_MS + 2000
            x.now = x.signed["V"] = end
            self.assertEqual(x.verify()["status"], "closed")
            x.now = x.signed["V"] = end + 1
            self.assertEqual(x.verify()["status"], "cleanup_overdue")
            del x.signed["V"]
            self.assertEqual(x.verify()["status"], "cleanup_overdue")

    def test_reviewed_later_recalled_and_notify_failure(self):
        for notify in (False, True):
            stops = stop_record(reason="reviewed", refs=("issued",), notify=notify)
            proof = Clearance(stops, None)
            self.assertFalse(proof.verify()["recalled"])
            stops.stop("revoked", 3000)
            with self.assertRaises(Rejected):
                proof.verify()
            result = closeout(stops)
            self.assertTrue(result["recalled"])
            self.assertEqual(result["due_at"], DAY_MS + 2000)
            self.assertEqual(result["status"], "closed" if notify else "cleanup_only")
            proof = Clearance(stops, None)
            proof.ledger["notice_ref"] = None
            self.assertIn("notify", proof.verify()["pending"])


def _grant(source, audience_name="review"):
    return dict(mode="E", stage="A21", batch="batch1", run="run1", epoch=1,
                subject="authorized", audience=audience_name, audience_ref="preview_" + audience_name,
                approval_ref="A21view", scope_ref=sha(encode(source)), not_before=1000,
                expires=5000, sections=sorted(audience.SECTIONS[audience_name]), restricted=False)


def _show(stops, data, grant, **extra):
    options = dict(current=lambda: ("batch1", "run1", 1, "authorized"),
                   read_grant=lambda: grant, clock=lambda: 1000)
    return audience.show(stops, data, **(options | extra))


def preview(stops, proposal, result, timing):
    source = dict(verdict=proposal, quality=result["quality"], tracks=result["tracks"], timing=timing)
    return _show(stops, source, _grant(source))


def _source():
    interval = dict(valid=10000, uncertain=False, ci95=["0.3", "0.8"])
    quality = dict(status="FAIL", ledger=[{"path": "PRIVATE"}], groups={str(k): {} for k in range(10)},
                   support={k: 100 for k in audience.SUPPORT}, execution={k: 1 for k in
                   ("expected", "ran", "empty", "unmatched", "duplicates", "missed")})
    quality["metrics"] = {k: dict(numerator=50, denominator=100, value="0.5",
                                   interval=deepcopy(interval), text="PRIVATE") for k in audience.RATES}
    quality["hard"] = {k: dict(triggers=40, errors=0) for k in audience.BLOCKS}
    tracks = dict(hard=deepcopy(quality["hard"]), status="PASS", notes="PRIVATE")
    arms = {name: dict({k: 0 for k in audience.OUTCOMES},
                       assigned=40, observed=40, correct=40, completion="1.0",
                       quartiles_ms=["4.0", "5.0", "7.0"], private="PRIVATE")
            for name in ("baseline", "candidate")}
    timing = dict(arms=arms, groups={"PRIVATE"+str(i): [[10, 5]]*4 for i in range(10)},
                  status="PASS", paired=40, interval=interval, gain="0.5")
    verdict = dict(mode="E", status="FAIL", build_ref=audience.CANDIDATE, differences=[],
                   missing=[], failures=["PRIVATE"], review_ref="PRIVATE", signer="PRIVATE")
    return dict(verdict=verdict, quality=quality, timing=timing, tracks=tracks)


class AudienceTests(TestCase):
    def test_live_grant_cannot_register_against_an_unrelated_stop_ledger(self):
        data = _source()
        grant = _grant(data)
        for batch, run, epoch in (("other", "run1", 1), ("batch1", "other", 1),
                                  ("batch1", "run1", 2)):
            other = StopLedger(batch, epoch, Window(1000, 4000, timezone.utc), run=run,
                               mask=lambda: True, terminate=lambda: True, seal=lambda: True,
                               notify=lambda _: True)
            with self.assertRaises(Rejected):
                _show(other, data, grant)
            other.stop("revoked", 1000)
            self.assertFalse(other.events[0]["affected_refs"])

    def test_sections_keep_only_known_fields_and_developers_only_see_categories(self):
        stops = stop_record(reason=None)
        data = _source()
        before = encode(data)
        review = _show(stops, data, _grant(data))
        self.assertEqual(review["metrics"]["top3"]["denominator"], 100)
        self.assertEqual(review["timing"]["arms"]["candidate"]["median_ms"], "5.0")
        self.assertNotIn("PRIVATE", repr(review))
        owner = dict(_grant(data, "owner"), sections=["state"])
        self.assertEqual(set(_show(stops, data, owner)),
                         {"mode", "real_verdict", "release", "status", "approval",
                          "scope", "candidate", "contract"})
        development = _show(stops, data, _grant(data, "development"))
        self.assertEqual(development, dict(mode="E", release=False, real_verdict="NOT_EXECUTED",
                                           categories=["quality", "failure"]))
        self.assertEqual(before, encode(data))
        stops.stop("reviewed", 1600)
        with self.assertRaises(Rejected):
            _show(stops, data, owner)
        stops.stop("contaminated", 1700)
        self.assertEqual(set(stops.events[-1]["affected_refs"]),
                         {"preview_" + k for k in audience.SECTIONS})

    def test_small_groups_hidden_without_rewriting_any_denominator(self):
        stops = stop_record(reason=None)
        for key in ("small", "metric", "timing", "restricted"):
            data = _source()
            if key == "small":
                data["quality"]["support"]["chains"] = 9
            if key == "metric":
                data["quality"]["metrics"]["top3"]["denominator"] = 29
            if key == "timing":
                data["timing"]["groups"].pop("PRIVATE1")
            before = deepcopy(data)
            out = _show(stops, data, dict(_grant(data), restricted=key == "restricted"))
            if key != "timing":
                self.assertFalse({"support", "metrics", "risks"} & out.keys())
            if key != "metric":
                self.assertNotIn("timing", out)
            self.assertEqual(data, before)

    def test_view_only_no_text_injection_or_grant_replay(self):
        stops = stop_record(reason=None)
        data = _source()
        grant = _grant(data)
        for change in (dict(approval_ref=None), dict(subject="other"), dict(stage="A18"),
                       dict(mode="holdout"), dict(expires=1000), dict(scope_ref="unrelated"),
                       dict(audience="development"), dict(sections=["dump"]), dict(epoch=2)):
            with self.subTest(change=change), self.assertRaisesRegex(Rejected, "^DENIED$"):
                _show(stops, data, grant | change)
        for action in ("export", "send", "save"):
            with self.assertRaises(Rejected):
                _show(stops, data, grant, action=action)
        data["quality"]["metrics"]["high_precision"]["value"] = "PRIVATE"
        with self.assertRaisesRegex(Rejected, "^DENIED$"):
            _show(stops, data, _grant(data))

    def test_withdrawal_during_projection_does_not_publish(self):
        data = _source()
        stops = stop_record(reason=None)
        grant = _grant(data)
        reads = iter((grant, dict(grant, restricted=True)))
        with self.assertRaises(Rejected):
            _show(stops, data, grant, read_grant=lambda: next(reads))
        stops.stop("revoked", 1001)
        self.assertFalse(stops.events[-1]["affected_refs"])
