import test_inventory
from copy import deepcopy
from dataclasses import replace
import unittest

import audience
import evidence
import ledger
import reconcile
import signoff
from parts import pack
from stages import ORDER
from test_witness import session
from test_authority import NOW, END, _peer
from test_commit import issue, transmit, describe
from test_freeze import grouping
from wire import Rejected, decode, encode, require, sha


def reply(office, *, purpose, binding):
    """Synthetic detached management proof and recipient policy, never a local signer."""
    if purpose == "review_proof":
        require(binding["proposal"] == office.v_proposal and binding["subject"] == "personV")
        return dict(binding=binding, processor_ref=getattr(office,"processor","rebuildProcess"), independence_ref="independent",
                    receipt=getattr(office, "receipt", "sealedByV"), stage_no=19, signed_at=office.v_signed_at, valid_until=END,
                    audience_ref="summaryOnly", risks=[])
    require(purpose == "review_audience" and binding["source"] == office.outcome_ref)
    names = ["categories"] if binding["audience"] == "development" else sorted(audience._SECTIONS)
    if getattr(office, "crossed", False):
        binding["domain"]["run"] = "wrong"
    return dict(binding=binding, approval_ref=getattr(office,"audience","inRoom"), sections=names,
                restricted=False, not_before=NOW-100, expires=END)


def _grant(c, peer, kind, group):
    return issue(c, peer, kind, group=group, columns=sorted(signoff.COLUMNS[kind]))


def _run(c, office, s):
    group = grouping(s, primary=True)
    with _peer("V", action="reconcile") as peer:
        permit = _grant(c, peer, "review_lock", group)
        source = reconcile.inputs(c, peer, permit)
        result = reconcile.worker(*source)
        office.v_signed_at = office.a21_at = c.w.now().lower
        office.v_proposal = sha(encode(reconcile._proposal(c._records, result)))
        return reconcile.prepare(c, peer, permit, result)


def _commit(c, office, s, kind, payload):
    return transmit(c, office, kind, payload, group=grouping(s,primary=True),
                    columns=sorted(signoff.COLUMNS[kind]))


def _summary(c, office, s):
    with _peer("V", action="report") as peer:
        permit = _grant(c, peer, "verdict", grouping(s,primary=True))
        value = reconcile.compare(c, peer, permit)
        office.outcome_ref = sha(encode(value))
        reconcile.present(c, peer, permit, role="chief", recipient="chief")
        value = reconcile.verdict(c, peer, permit)
        office.a21_at = c.w.now().lower
        return value


def finish(c, office, s):
    _commit(c, office, s, "review_lock", _run(c, office, s))
    value = _summary(c, office, s)
    _commit(c, office, s, "verdict", value)
    return value


class Review(unittest.TestCase):
    def test_from_accepted_timing_lock(self):
        from test_blind import through_timing_lock
        c, office, s = through_timing_lock()
        from slots import slot_proof
        r = c._records
        group = grouping(s, primary=True)
        with _peer("V", action="report") as peer:
            permit = _grant(c, peer, "verdict", group)
            self.assertRaises(Rejected, reconcile.compare, c, peer, permit)
        altered = r.original("timing_collected")
        for event in altered["exposures"]:
            event["start_tick"] += 1
            event["end_tick"] += 1
            for attempt in event["attempts"]:
                attempt["received_tick"] += 1
        self.assertRaises(Rejected, slot_proof, r, altered)
        origins = {k:r.original(k) for k in reconcile._INPUTS}
        self.assertRaises(Rejected, reconcile.worker, dict(origins, quality_lock={}),
                          office.ctx, c.w.domain)
        damaged = deepcopy(origins)
        damaged["observations"]["seen"][0]["rows"][0]["content"]["title"] = "替代稿"
        self.assertRaises(Rejected, reconcile._rows, damaged, decode(office.ctx))
        # A first-pass total cannot be substituted for a single source judgment.
        damaged = deepcopy(origins)
        removed = next(m for m in damaged["tracks"]["marks"] if
                       m["mark"]["components"]["status"] == "pending")
        damaged["tracks"]["marks"].remove(removed)
        self.assertRaises(Rejected, reconcile._rows, damaged, decode(office.ctx))
        packet = _run(c, office, s)
        for processor in ("isolated", "timeProcessor"):
            office.processor = processor
            self.assertRaises(Rejected, signoff.proof, r, reconcile._proposal(r,packet["recomputed"]), r._review_input[1])
        del office.processor
        rebuilt = packet["recomputed"]
        self.assertEqual(rebuilt["quality"]["execution"]["targets"], 440)
        self.assertEqual(rebuilt["quality"]["execution"]["missed"], 436)
        self.assertEqual(len(rebuilt["events"]), 80)
        self.assertEqual(rebuilt["timing"]["paired"], 40)
        for ci in [rebuilt["timing"]["interval"],
                   *(m["interval"] for m in rebuilt["quality"]["metrics"].values())]:
            self.assertEqual((ci["seed"], ci["repeats"], ci["groups"]), (3006,10000,10))
        altered = deepcopy(rebuilt)
        altered["quality"]["metrics"]["high_recall"]["numerator"] += 1
        altered["timing"]["paired"] = 39
        altered["events"][0]["elapsed_ms"] += 1
        altered["tracks"]["missing"] = []
        errors = reconcile.differences(rebuilt, altered)
        self.assertEqual(set(errors), {"quality","timing","events","tracks"})
        self.assertEqual(signoff.outcome(rebuilt,errors,dict(risks=[]))["status"],"FAIL")
        self.assertRaises(Rejected,reconcile.validate_stage,r,"review_lock",
                          dict(packet, recomputed=altered))
        _commit(c,office,s,"review_lock",packet)
        with _peer("V", action="report") as peer:
            permit = _grant(c, peer, "verdict", group)
            office.first_receipt = "other_receipt"
            self.assertRaises(Rejected, reconcile.compare, c, peer, permit)
            del office.first_receipt
            report = reconcile.compare(c, peer, permit)
            office.outcome_ref = sha(encode(report))
            self.assertRaises(Rejected, reconcile.verdict, c, peer, permit)
            self.assertRaises(Rejected, reconcile.present, c, peer, permit,
                              role="chief", recipient="chief", action="export")
            chief = reconcile.present(c, peer, permit, role="chief", recipient="chief")
            self.assertNotIn("support", chief)
            self.assertNotIn("metrics", chief)
            self.assertNotIn("groups", str(chief))
            self.assertNotIn("personV", str(chief))
            request, grant, _ = r._chief
            self.assertRaises(Rejected, audience.grant, r, **dict(request,recipient="personV"))
            office.crossed = True
            self.assertRaises(Rejected, audience.recheck, r, request, grant)
            office.crossed = False
            office.audience = "replacement"
            self.assertRaises(Rejected, audience.recheck, r, request, grant)
            office.audience = "inRoom"
            value = reconcile.verdict(c, peer, permit)
            office.a21_at = c.w.now().lower
            self._reject_last_confirmation(c, office, permit, peer, value, request["proof"])
        from unittest.mock import patch
        from handoff import Handoff
        from budget import cleanup_deadline
        from clock import Interval
        link = c.w._transport
        write_ack = Handoff.reply
        read = r.journal._read
        after = []
        def check_read(ref):
            if link.state["stop_seq"]:
                after.append(ref)
            return read(ref)
        def delayed(peer, result):
            self.assertTrue(c.guard.closed and c.w.closed and c._disabled)
            self.assertRaises(Rejected, c.active)
            self.assertRaises(Rejected, r.original, "verdict")
            self.assertTrue(c.guard.wait(5))
            at = c.guard.snapshot()["anchor"]["stopped_at"]
            self.assertEqual(at, link.utc_ms)
            link.advance(5000)
            self.assertEqual(c.w.anchor["stopped_at"], at)
            limit = cleanup_deadline(Interval(at, at))
            self.assertRaises(Rejected, Interval(at+86400000, at+86400000).check, 0, limit)
            return write_ack(peer, result)
        with patch.object(Handoff, "reply", delayed), patch.object(r.journal, "_read", check_read):
            _commit(c, office, s, "verdict", value)
        self.assertEqual(after, [])
        self.assertEqual(link.calls[-1][0], "recognize")
        self.assertEqual(c.sequence, ORDER)
        self.assertEqual(value["mode"], "W")
        self.assertEqual(value["real_verdict"], "NOT_EXECUTED")
        self.assertFalse(value["release"])
        self.assertFalse(value["differences"])
        self.assertRaises(Rejected, c.active)
        self.assertRaises(Rejected, audience.recheck, r, request, grant)
        self.assertRaises(Rejected, r.original, "S")

    def _reject_last_confirmation(self, c, office, permit, peer, verdict, proof):
        r = c._records
        parents = r.parents("verdict", ticket=True)
        files = pack("verdict", verdict, batch="bat", run="run",epoch=1,parents=r.parents("verdict"))
        root = describe("verdict", files)
        office.approve(permit, 20, parents, root)
        permit_end = c.authority.confirm(peer, permit, "verdict", stage_no=20,
                                         parents=parents, content_ref=root.checksum)
        for case in ("replacement", "old", "before_review"):
            data = decode(permit_end._reply)
            if case == "replacement":
                data["receipts"][-1]["subject_ref"] = "personV"
            elif case == "old":
                data["ticket"]["stage_no"] = 19
            else:
                data["receipts"][-1]["approved_at"] = NOW-100
            changed = replace(permit_end, _reply=encode(data))
            self.assertRaises(Rejected, signoff.ticket, r, permit, changed, proof, permit.scope)
        office.receipt = "revoked"
        self.assertRaises(Rejected, reconcile.before_recognition, r, permit, permit_end)
        office.receipt = "sealedByV"


def environment(prefix=20):
    w, link = session()
    for i, name in enumerate(ORDER[:prefix], 1):
        hold = w.call("reserve", purpose="stage", kind=name, number=i)
        terminal = dict(request=dict(kind=name, stage_no=20), budget_ms=0, expires=END)
        w.call("recognize", **hold, ticket_ref="stage"+str(i), **(terminal if i == 20 else {}))
    if prefix < 20:
        w.call("stop", reason="fault")
    link.exit_index = len(link.calls)
    runs, prior, cases = [], [], []
    phases = (("foundation", None, 0),
              ("foundation", "stop", 0),
              ("foundation", "stop", 0),
              ("qualification", None, 0),
              ("fault", "wrong_ticket", 9),
              ("fault", "early_compare", 10),
              ("fault", "disconnect", 14),
              ("fault", "wrong_signature", 19),
              ("fault", "stop", 19),
              ("full", None, 20))
    for i, (phase, trigger, length) in enumerate(phases, 1):
        full = phase == "full"
        identity = dict(batch="bat" if full else "b"+str(i), run="run" if full else "r"+str(i),
                        epoch=1, version=1, scope="05.5" if full else "05.3",
                        scenario_ref="case"+str(i),
                        prefix=list(ORDER[:length]))
        runs.append(dict(**identity, phase=phase, trigger=trigger,
                         registration_ref="reg"+str(i), root_ref="dir"+str(i),
                         cleanup_ref="clean"+str(i),approval_ref="auth"+str(i)))
        prior.append(dict(**identity, baseline="base", exit_ref="quit"+str(i), evidence_ref="facts"+str(i),
                          started=NOW-200+i*5, finished=NOW-198+i*5,
                          qualification_ref="qualification" if phase=="qualification" else None,
                          outcome="completed" if full else "qualified" if phase=="qualification"
                          else "trigger_verified"))
    catalog = dict(plan=dict(plan_ref="team", mode="W", baseline="base", device_ref="dev", build="app",
                             approved=NOW-500, until=END, checklist=evidence._CHECKS, runs=runs),
                   prior=prior)
    def register(index, n, kind, trigger=None):
        r = runs[index]
        cases.append(dict(check=f"32-{n:02d}-W", scenario="s"+str(len(cases)),
                          batch=r["batch"], run=r["run"], scenario_ref=r["scenario_ref"],
                          kind=kind, expected=evidence._EXPECTED[kind], trigger=trigger))
    for i in range(len(runs)):
        register(i, 14, "exit")
    for n in (1, 2, 3, 8, 5):
        register(0, n, "positive")
        register(0, n, "negative")
    register(1, 4, "fault", "stop")
    register(1, 3, "negative")
    register(2, 4, "silence", "stop")
    for n in (8, 5, 11):
        register(3, n, "positive")
    register(4, 7, "negative", "wrong_ticket")
    register(5, 12, "negative", "early_compare")
    register(6, 10, "fault", "disconnect")
    register(7, 13, "negative", "wrong_signature")
    register(8, 4, "fault", "stop")
    for n in (2,3,5,6,7,8,9,10,11,12,13):
        register(-1, n, "positive")
    state = dict(plan=dict(mode="W", phase="05.6", baseline="base", plan_ref="team",
                          plan_digest=sha(encode(catalog["plan"])), frozen_at=NOW-300,
                          retained_until=END, retain_ref="meta", manager="provider", reviewer="external",
                          chief="chief", independence_ref="audit", snapshot="frozen", cases=cases, risks=[]),
                 alterations={}, catalog=catalog)
    def answer(op, **fields):
        require(op == "inventory")
        if fields["purpose"] == "exit_catalog":
            return deepcopy(catalog)
        if fields["purpose"] == "environment_plan":
            return deepcopy(state["plan"])
        binding = fields["binding"]
        target = binding["case"]
        sc = target["scenario"]
        error = dict(lower_ms=950, upper_ms=1000) if target["kind"] == "silence" else None
        row = dict(receipt="e"+sc, manager="provider", observed=target["expected"], error=error,
                   validity="current", origin="exit" if target["kind"] == "exit" else "independent",
                   missing=0, violations=0, exercise="FAIL")
        override = state["alterations"].get(sc, {})
        if override is None:
            return dict(binding=binding, measurement=None, review=None)
        row.update(override)
        basis = sha(encode(dict(binding=binding, measurement=row)))
        return dict(binding=binding, measurement=row,
                    review=dict(reviewer="external", receipt="r"+sc, opinion="accepted",
                                at=NOW-5, expires=END, basis=basis))
    link.handler = answer
    return w, state


class Evidence(unittest.TestCase):
    def test_first_review_must_survive_the_final_catalog_read(self):
        for delta, violations, status in ((9,0,"PASS"), (10,0,"NOT_EXECUTED"),
                                          (11,0,"NOT_EXECUTED"), (11,1,"FAIL")):
            w, state = environment()
            state["alterations"]["s0"] = dict(violations=violations)
            link = w._transport
            original = link.handler
            read_cases = False
            def near_expiry(op, **params):
                nonlocal read_cases
                record = original(op, **params)
                if params["purpose"] == "environment_case":
                    read_cases = True
                    if params["binding"]["case"]["scenario"] == "s0":
                        record["review"]["expires"] = NOW + 10
                if read_cases and params["purpose"] == "exit_catalog":
                    link.advance(delta)
                return record
            link.handler = near_expiry
            draft = ledger.review(w, "team")
            row = draft["rows"]["32-14-W"]
            self.assertEqual(row["status"], status)
            self.assertEqual(row["covered"], row["cases"] - int(delta >= 10))
            self.assertEqual(draft["opinion"], "pending" if delta < 10 else "withheld")

    def test_all_exits_and_simulation_failure_are_only_a_draft(self):
        w, _ = environment()
        draft = ledger.review(w, "team")
        self.assertEqual(len(draft["rows"]), 14)
        self.assertTrue(all(row["status"]=="PASS" for row in draft["rows"].values()))
        self.assertEqual(draft["opinion"], "pending")
        self.assertFalse(draft["release"])
        self.assertNotIn("signature", draft)
        self.assertEqual(draft["real_verdict"], "NOT_EXECUTED")
        after = w._transport.calls[w._transport.exit_index:]
        self.assertEqual({op for op,_ in after}, {"inventory"})

    def test_gap_violation_and_missing_exit_never_vote(self):
        for missing, violations, expected in ((1,0,"NOT_EXECUTED"),(1,1,"FAIL")):
            w, state = environment()
            state["alterations"].update(s0=dict(missing=missing, violations=violations),s1=None)
            report = ledger.review(w,"team")
            self.assertEqual(report["rows"]["32-14-W"]["status"],expected)
            self.assertEqual(report["opinion"], "withheld")
        w, state = environment()
        state["plan"]["cases"].pop(1)
        self.assertIn("exit",ledger.review(w,"team")["rows"]["32-14-W"]["missing"])
        w, state = environment()
        state["plan"]["risks"] = [dict(risk_ref="issue",level="high",state="open")]
        self.assertEqual(ledger.review(w,"team")["opinion"],"withheld")

    def test_independent_cutover_missing_and_clock_bound(self):
        for lo, hi, status in ((999,1001,"NOT_EXECUTED"),(1001,1003,"FAIL"),(999,1000,"PASS")):
            w, state = environment()
            ref = next(c["scenario"] for c in state["plan"]["cases"] if c["kind"] == "silence")
            state["alterations"][ref] = dict(error=dict(lower_ms=lo, upper_ms=hi))
            self.assertEqual(ledger.review(w,"team")["rows"]["32-04-W"]["status"], status)

    def test_wrong_polarity_cannot_satisfy_operational_coverage(self):
        for check, batch, kind, reason in (
            ("32-01-W", "b1", "negative", "admission_negative"),
            ("32-02-W", "b1", "positive", "admission_positive"),
            ("32-03-W", "b2", "negative", "cold_recovery"),
            ("32-08-W", "b4", "positive", "qualification_positive"),
            ("32-11-W", "b4", "positive", "qualification_positive"),
            ("32-11-W", "bat", "positive", "full_positive"),
            ("32-09-W", "bat", "positive", "full_positive"),
        ):
            with self.subTest(check=check, reason=reason):
                w, state = environment()
                wrong = "negative" if kind == "positive" else "positive"
                item = next(v for v in state["plan"]["cases"]
                            if (v["check"], v["batch"], v["kind"]) == (check, batch, kind))
                item.update(kind=wrong, expected=evidence._EXPECTED[wrong])
                report = ledger.review(w, "team")
                self.assertEqual(report["opinion"], "withheld")
                self.assertEqual(report["rows"][check]["status"], "NOT_EXECUTED")
                self.assertIn(reason, report["rows"][check]["missing"])

    def test_pre_qualification_stop_and_late_fault_are_not_interchangeable(self):
        for batch, reason in (("b2", "foundation_fault"), ("b3", "foundation_silence"),
                              ("b9", "late_stop")):
            w, state = environment()
            cases = state["plan"]["cases"]
            cases.remove(next(c for c in cases if c["batch"] == batch and c["check"] == "32-04-W"))
            outcome = ledger.review(w, "team")
            self.assertEqual(outcome["opinion"], "withheld")
            self.assertIn(reason, outcome["rows"]["32-04-W"]["missing"])
        # All expected kinds still occur; the only silence now follows qualification.
        w, state = environment()
        cases = state["plan"]["cases"]
        for item in cases:
            if item["check"] == "32-04-W":
                kind = "silence" if item["batch"] == "b9" else "fault"
                item.update(kind=kind, expected=evidence._EXPECTED[kind])
        row = ledger.review(w, "team")["rows"]["32-04-W"]
        self.assertIn("foundation_silence", row["missing"])

    def test_late_trigger_case_must_match_approved_action_and_prefix(self):
        for name in ("wrong_ticket", "early_compare", "disconnect", "wrong_signature"):
            w, state = environment()
            item = next(v for v in state["plan"]["cases"] if v["trigger"] == name)
            # A 19-stage stop and a wrong-signature scenario have the same length.
            item.update(batch="b9", run="r9", scenario_ref="case9")
            self.assertRaises(Rejected, ledger.review, w, "team")
        for name in ("wrong_ticket", "early_compare", "disconnect", "wrong_signature"):
            w, state = environment()
            item = next(v for v in state["plan"]["cases"] if v["trigger"] == name)
            wrong = "negative" if item["kind"] == "fault" else "fault"
            item.update(kind=wrong, expected=evidence._EXPECTED[wrong])
            self.assertRaises(Rejected, ledger.review, w, "team")

    def test_exclude_wrong_run_duplicate_or_52_engineering_rows(self):
        early, _ = environment(prefix=19)
        self.assertRaises(Rejected, ledger.review, early, "team")
        for mode in ("wrong","prefix","duplicate","wrong_version","self","engineering","foreign","flag"):
            w, state = environment()
            spec = state["plan"]
            if mode == "wrong":
                spec["cases"][0]["run"] = "other"
            elif mode == "prefix":
                item = next(v for v in spec["cases"] if v["trigger"] == "disconnect")
                item.update(batch="b5", run="r5", scenario_ref="case5")
            elif mode == "duplicate":
                spec["cases"].append(spec["cases"][0])
            elif mode == "wrong_version":
                spec["baseline"] = "old"
            elif mode == "self":
                spec["reviewer"] = spec["manager"]
            elif mode == "engineering":
                spec.update(mode="E",rows=[{"status":"PASS"}]*52)
            elif mode == "flag":
                state["alterations"]["s0"] = dict(violations=False)
            else:
                spec["cases"][0]["batch"] = "outside"
            self.assertRaises(Rejected, ledger.review, w, "team")
