import test_inventory
import unittest
from copy import deepcopy
from functools import lru_cache

from algorithms import REQUIRED, call
from calibration import spec, validate_calibration
from freeze import BASELINE, CANDIDATE, VERSION_KEYS, material
from gold import verify
from roster import MINIMUM, check_support, plan, verify_support, verify_plan
from test_authority import END
from test_commit import Office, environment, issue, transmit
from test_peer import peer_session
from wire import Rejected, decode, encode, require, sha

JUDGE = sha(b"W synthetic rubric 2")

def materials(s, g):
    snapshots = {r["snapshot_ref"]: r["input"] for r in call("primary", s)}
    locators = {key: call("Locator", value) for key, value in snapshots.items()}
    roster, items = call("eligible", g), {}

    def spans(keys):
        return [{k: g["locations"][key][k] for k in ("source", "version", "start", "end")}
                for key in keys]

    for event in g["events"]:
        target = event["target"]
        if target not in roster:
            continue
        owner = g["owners"][target]
        kind = event["kind"]
        proof = spans(event["evidence"] + event.get("reply_evidence", []) + event.get("related", []))
        pos = proof[0]
        text = locators[owner].read(pos)

        def take(start, end):
            return [dict(pos, start=pos["start"] + start, end=pos["start"] + end)]

        base = dict(status=event["status"], evidence=proof, reason=event.get("exclusion") or "none")
        if kind == "question":
            idx = text.index("需要")
            answers = [dict(base, object=take(0, idx), issue=take(idx, len(text)))]
            prompt = f"核查{text[:idx]}的事项及处理状态。"
        elif kind == "clause":
            idx = text.index("限额")
            answers = [dict(base, object=take(0, idx), condition=take(idx, len(text)),
                            document=spans(group))
                       for group in event["accepted"] or [event["distractors"]]]
            prompt = f"核对{text[:idx]}的适用规则与出处。"
        elif kind == "case":
            begin, end = text.index("选择"), text.index("应")
            answers = [dict(base, precondition=take(0, text.index('，')), operation=take(begin, end),
                            expected=take(end, len(text)))]
            prompt = f"核验{text[begin:end]}的前提和操作结果。"
        else:
            idx = text.index("方案")
            answers = [dict(base, object=take(idx, len(text)-1), value=take(0, idx))]
            prompt = f"核验{text[idx:-1]}在指定时点的决定。"
        items[target] = dict(target=target, prompt_ref=f"prompt{len(items)}",
                             rubric_ref=f"rubric{len(items)}", cap_ms=180000, prompt=prompt,
                             field_spec=spec(kind), alternatives=answers, judge_ref=JUDGE)
    return items


@lru_cache(maxsize=1)
def _fixture():
    from test_views import assembly
    s, g, m, labels = assembly()
    items = materials(s, g)
    criteria = verify(s, g, m, labels)
    cal = validate_calibration(s, g, items, judge_ref=JUDGE, case_criteria=criteria)
    return s, g, m, labels, items, cal, plan(m, cal)


def fixture():
    return deepcopy(_fixture())


def expected_tracks(p, s=None):
    """Full synthetic source ledger. P is intentionally not a sampling filter."""
    if s is None:
        from test_views import assembly
        s = assembly()[0]
    rows = []
    denial = {"managed_pause", "denial", "unauthorized", "external", "unconfirmed_write"}

    def append(track, group, chain, step, scenario, source):
        result = "denied" if scenario in denial else "ok_" + scenario
        rows.append(dict(track=track, build_ref=CANDIDATE, group=group, chain=chain,
                         step=step, scenario=scenario, applicable=True, expected=result,
                         source_ref=source))

    for track, scenarios in REQUIRED.items():
        if track == "cross_meeting":
            continue
        for step, scenario in enumerate(scenarios, 1):
            append(track, "suite", track, step, scenario, f"proof{len(rows)}")
    chains = {}
    for r in call("primary", s):
        if r["chain"] is not None:
            chains.setdefault((r["group"], r["chain"]), []).append(r)
    for (group, chain), selections in sorted(chains.items()):
        setup, checks = [], []
        for selected in sorted(selections, key=lambda r: (
                r["input"]["meetings"][0]["started_at"], r["snapshot_ref"])):
            ref = selected["snapshot_ref"]
            main, *prior = selected["input"]["meetings"]
            for m in sorted(prior, key=lambda m: (m["started_at"], m["id"])):
                setup.append(("previous", m["id"]))
            setup.extend([("main", main["id"]), ("broad", ref), ("narrow", main["rows"][0]["id"])])
            checks.extend((scenario, ref) for scenario in REQUIRED["cross_meeting"]
                          if scenario not in ("previous", "main", "broad", "narrow"))
        for step, (scenario, source) in enumerate(setup + checks, 1):
            append("cross_meeting", group, chain, step, scenario, source)
    return rows


def context(controller, items, p, expectations=None):
    versions = {k: sha(k.encode()) for k in VERSION_KEYS.split()}
    versions.update(baseline=BASELINE, candidate=CANDIDATE, evaluator=JUDGE)
    if expectations is None:
        expectations = expected_tracks(p)
    digest = sha(encode(dict(items=items, versions=versions, expectations=expectations)))
    return dict(batch="bat", run="run", device_ref="dev", epoch=1,
                reasons={k:"原始裁决覆盖" for k in items}, roles={r: "person"+r for r in "DABCXYQV"},
                versions=versions, items=items, expectations=expectations, blind_ref="check",
                review=dict(q_ref="qcheck", v_ref="vcheck", material_digest=digest),
                budget=dict(quality_ms=5000, turnover_ms=1000, review_ms=3000))

from alignment_ui import Alignment, Calibration, _anonymous
from discovery import Discovery
from release import Release
from stages import POLICY
from test_authority import _peer


def calibration_answer(desk, key, item):
    return dict(prompt=item["prompt"], cap_ms=item["cap_ms"], rationale="核对实见位置与裁决",
                alternatives=_anonymous(item["alternatives"], desk._codes[key]))


def resolved(s, g, m, labels, items):
    desk = Calibration(s, g, m, labels, JUDGE)
    for key in desk.targets:
        desk.open(key)
        desk.record(key, calibration_answer(desk, key, items[key]))
    return desk.lock()


class FreezeTests(unittest.TestCase):
    def test_e1_one_sided_challenged_equal_ids_and_unresolved(self):
        from test_views import intake, sample
        row, events = sample(0)
        s = intake([row])
        d = Discovery(s, lambda role: "person"+role)
        ballots = {}
        for side in "AB":
            copy = deepcopy(events[:2 if side=="A" else 1])
            if side == "B":
                copy[0]["semantic"]["object"] = [dict(copy[0]["evidence"][0], end=2)]
            ballots[side] = d.lock(side, [dict(snapshot_ref=row["snapshot_ref"], events=copy)])
        saved = encode(ballots)
        ui = Alignment(s, ballots, d)
        self.assertEqual(ui.count, 2)
        for i in range(ui.count):
            proj = ui.open(i)
            self.assertTrue(proj["differences"])
            self.assertNotIn("E0_0", str(proj))
            self.assertNotIn("person", str(proj))
            ui.record(i, {"decision":"challenge"})
        match = ui.lock()
        self.assertEqual(match["disputes"], 2)
        self.assertRaises(Rejected, ui.lock)
        for i in range(ui.count):
            proj = ui.open(i)
            original = next(x for group in proj["proposals"] for x in group)
            ui.record(i, dict(reason="unclear" if not i else "duplicate",
                              disposition="unresolved" if not i else "excluded",
                              positions=original["evidence"], events=[]))
        outcome = ui.lock()
        self.assertTrue(outcome["unresolved"])
        self.assertEqual(saved, encode(ballots))
        from gold import build
        self.assertRaises(Rejected, build, s, d.labels())

    def test_e1_split_merge_preserve_both_original_ballots(self):
        from test_views import intake, sample
        row, events = sample(0)
        s = intake([row])
        for count in (1,2):
            d = Discovery(s, lambda role: "person"+role)
            ballots = {}
            for side in "AB":
                items = [dict(deepcopy(events[0]),id=side+"1")]
                if side == "A":
                    other = dict(deepcopy(events[0]),id=side+"2")
                    other["semantic"]["object"] = [dict(other["evidence"][0],end=2)]
                    items.append(other)
                ballots[side] = d.lock(side, [dict(snapshot_ref=row["snapshot_ref"], events=items)])
            saved = encode(ballots)
            wrong = deepcopy(ballots)
            wrong["A"]["rows"][0]["events"][0]["status"] = "changed"
            self.assertRaises(Rejected, Alignment,s,wrong,d)
            w = Alignment(s,ballots,d)
            group = w.open(0)
            self.assertIn("ambiguous",group["differences"])
            w.record(0,dict(decision="challenge"))
            w.lock()
            group = w.open(0)
            combined = next(events for events in group["proposals"] if len(events)==2)
            w.record(0,dict(reason="evidence",disposition="resolved",
                            positions=combined[0]["evidence"],events=combined[:count]))
            ruled = w.lock()["rulings"][0]
            self.assertEqual(len(ruled["events"]), count)
            self.assertEqual(encode(ballots),saved)

    def test_e2_calibrate_all_before_sampling_and_bound_locations(self):
        s,g,m,labels,items,cal,p = fixture()
        generated, reasons, scheduled = resolved(s,g,m,labels,items)
        self.assertEqual(len(generated), 270)
        self.assertEqual(set(generated), set(cal))
        self.assertEqual(set(reasons), set(cal))
        self.assertEqual(len(scheduled["pairs"]), 40)
        for k in generated:
            self.assertEqual(generated[k]["alternatives"], items[k]["alternatives"])
        desk = Calibration(s,g,m,labels,JUDGE)
        k = desk.targets[0]
        desk.open(k)
        self.assertRaises(Rejected, desk.record, k, {"checked":True})
        desk.open(k)
        answer = calibration_answer(desk,k,items[k])
        answer["alternatives"][0]["evidence"][0]["key"] = "unrelated"
        self.assertRaises(Rejected, desk.record, k, answer)
        self.assertRaises(Rejected, desk.lock)

    def test_exact_seven_and_one_short(self):
        s, g, m, *_ = fixture()
        self.assertEqual(m["counts"], MINIMUM)
        verify_support(s, g, m)
        for key in MINIMUM:
            short = dict(MINIMUM)
            short[key] -= 1
            with self.subTest(key=key), self.assertRaises(Rejected):
                check_support(short)
        for partition in ("reserve", "development"):
            fake = deepcopy(s)
            fake["selections"][0]["partition"] = partition
            with self.assertRaises(Rejected):
                verify_support(fake, g, m)
        fake = deepcopy(s)
        fake["selections"][0]["replay_of"] = fake["selections"][1]["snapshot_ref"]
        with self.assertRaises(Rejected):
            verify_support(fake, g, m)

    def test_no_missing_or_truncated_material(self):
        s, g, m, labels, items, cal, p = fixture()
        criteria = verify(s, g, m, labels)
        self.assertGreater(len(items), len(p["pairs"]))
        unused = next(iter(set(items) - {q["target"] for q in p["pairs"]}))
        partial = dict(items)
        del partial[unused]
        with self.assertRaises(Rejected):
            validate_calibration(s, g, partial, judge_ref=JUDGE, case_criteria=criteria)
        for key, value in (("prompt", "正确答案已给出"), ("judge_ref", "other"),
                           ("cap_ms", True), ("alternatives", []), ("field_spec", {})):
            broken = dict(items)
            broken[unused] = dict(items[unused], **{key: value})
            with self.subTest(field=key), self.assertRaises(Rejected):
                validate_calibration(s, g, broken, judge_ref=JUDGE, case_criteria=criteria)

    def test_each_kind_requires_locatable_complete_semantics(self):
        s, g, m, labels, items, _, _ = fixture()
        criteria = verify(s, g, m, labels)
        for kind in ("question", "clause", "case", "decision"):
            key = next(t for t, x in items.items() if x["field_spec"]["kind"] == kind)
            altered = {**items, key: deepcopy(items[key])}
            answer = altered[key]["alternatives"][0]
            answer["evidence"][0]["start"] += 1
            with self.subTest(kind=kind), self.assertRaises(Rejected):
                validate_calibration(s, g, altered, judge_ref=JUDGE, case_criteria=criteria)
        neg = next(k for k, x in items.items() if x["alternatives"][0]["status"] == "negative")
        items[neg]["alternatives"][0]["reason"] = "version"
        with self.assertRaises(Rejected):
            validate_calibration(s, g, items, judge_ref=JUDGE, case_criteria=criteria)

    def test_case_answer_cannot_swap_action_and_effect(self):
        s, g, m, labels, items, _, _ = fixture()
        criteria = verify(s, g, m, labels)
        item = next(x for x in items.values() if x["field_spec"]["kind"] == "case")
        a = item["alternatives"][0]
        a["operation"], a["expected"] = a["expected"], a["operation"]
        with self.assertRaises(Rejected):
            validate_calibration(s, g, items, judge_ref=JUDGE, case_criteria=criteria)

    def test_two_equivalent_case_answers_keep_batch_identity(self):
        s, g, m, labels, items, _, _ = fixture()
        verified = verify(s, g, m, labels)
        target = next(iter(verified))
        item = items[target]
        second = deepcopy(verified[target][0])
        second["precondition"][0]["end"] += 1
        verified[target].append(second)
        item["alternatives"].append(dict(item["alternatives"][0], **second))
        self.assertIn(target, validate_calibration(s, g, items, judge_ref=JUDGE,
                                                   case_criteria=verified))

    def test_balanced_schedule_recomputed_from_master(self):
        _, _, m, _, _, cal, p = fixture()
        slots = verify_plan(m, p, cal)
        self.assertEqual([r["slot"] for r in slots], list(range(1, 81)))
        for key, replacement in (("first", "bad"), ("baseline_reader", "wrong"),
                                 ("cap_ms", 1000), ("slots", [2, 1])):
            bad = deepcopy(p)
            bad["pairs"][0][key] = replacement
            with self.assertRaises(Rejected):
                verify_plan(m, bad, cal)
        # Removing one complete stratum must not fall back to another seed.
        no_decisions = {t["target"]: cal[t["target"]] for t in m["targets"]
                        if t["stratum"] != "decision" and t["target"] in cal}
        with self.assertRaises(Rejected):
            plan(m, no_decisions)

    def test_fixed_3005_vector(self):
        m, cal = dict(targets=[], snapshots=[]), {}
        for i in range(10):
            snap = dict(group=f"g{i}", snapshot_ref=f"s{i}", timepoint=i)
            m["snapshots"].append(snap)
            for name in ("question", "clause", "case", "decision"):
                t = name[:2] + str(i)
                m["targets"].append(dict(**snap, purpose="p", object="o", scope="s",
                                         lifecycle="l", stratum=name, target=t, scoring_owner=t))
                cal[t] = dict(prompt_ref="p"+t, rubric_ref="r"+t, cap_ms=500)
        rows = plan(m, cal)["pairs"]
        expected = ("qu4Xb qu2Xb cl9Xc qu9Xc de7Xc qu5Yb cl3Yb qu3Yb qu8Xc qu1Yc "
                    "ca9Xc qu6Yc ca3Yc cl7Xc cl5Yb ca8Xb ca0Yc de5Yb cl2Xb de0Yb "
                    "cl1Yb ca6Yc de4Xb de8Xc cl6Yc de3Yb cl0Yc de1Yc qu7Xc cl8Xc "
                    "de6Yb de9Xc ca1Yc ca2Xb de2Xb ca7Xb qu0Yc ca4Xb ca5Yb cl4Xb")
        self.assertEqual(" ".join(r["target"] + r["baseline_reader"] + r["first"][0]
                                  for r in rows), expected)

def collect_forms(pages):
    import json
    import os
    from pathlib import Path
    import subprocess
    env = os.environ.copy()
    shell = Path(env["LOCALAPPDATA"])/"ms-playwright/chromium_headless_shell-1228/chrome-headless-shell-win64/chrome-headless-shell.exe"
    env.setdefault("QA_CHROMIUM", str(shell))
    if not env.get("NODE_PATH"):
        root = subprocess.check_output(["npm.cmd","root","-g"],text=True,env=env).strip()
        env["NODE_PATH"] = str(Path(root)/"@playwright/cli/node_modules")
    out = subprocess.run(["node", "test_forms.cjs", "--synthetic"],
                         cwd=Path(__file__).parent, input=json.dumps(pages,ensure_ascii=False).encode(),
                         env=env,capture_output=True,timeout=300,check=True)
    replies = json.loads(out.stdout)
    require(len(replies) == len(pages))
    for reply, sent in zip(replies,pages,strict=True):
        require(reply["view"] == sent["projection"]["view"])
    return [r["answer"] for r in replies]


def browser_calibration(s,g,m,labels,items):
    desk = Calibration(s,g,m,labels,JUDGE)
    pages = []
    for i,key in enumerate(desk.targets):
        projection = dict(kind="calibrate",view="page"+str(i),items=desk.open(key))
        pages.append(dict(projection=projection,answer=calibration_answer(desk,key,items[key])))
    for key,answer in zip(desk.targets,collect_forms(pages),strict=True):
        desk.record(key,answer)
    return desk.lock()


class Workbench(unittest.TestCase):
    def test_all_eligible_targets_calibrated_in_current_form(self):
        s,g,m,labels,items,cal,p = fixture()
        output, reasons, schedule = browser_calibration(s,g,m,labels,items)
        self.assertEqual(set(output),set(cal))
        self.assertEqual(set(output),set(reasons))
        for key,entry in output.items():
            for k in ("field_spec","alternatives","cap_ms","prompt","judge_ref"):
                self.assertEqual(entry[k],items[key][k])
        self.assertEqual(len(schedule["pairs"]),40)

from test_views import Office as IntakeOffice, grouping


class Registry(IntakeOffice):
    def __init__(self,s,ctx):
        super().__init__(s["selections"],links=s["links"])
        self.ctx = encode(ctx)
        self.histories = {}
        self.disabled_slot = None
        self.expiry = END
        self.readiness = "clear"

    def issue(self, permit, stage_no, parents, content_ref):
        ref = super().issue(permit,stage_no,parents,content_ref)
        if permit.stage == "A21" and hasattr(self,"a21_at"):
            for row in self.receipts:
                row["approved_at"] = self.a21_at
        if permit.kind=="F" and hasattr(self,"short"):
            self.ticket["expires"] = self.short
            for row in self.receipts:
                row.update(ticket_hash=sha(encode(self.ticket)),expires=self.short)
        return ref

    def __call__(self,operation,**params):
        purpose = params.get("purpose")
        if operation == "current" and purpose in ("review_proof", "review_audience"):
            from test_reconcile import reply
            return reply(self, **params)
        if operation == "current" and purpose == "ballot_history":
            return dict(refs=list(self.histories[params["actor"]]))
        if operation == "current" and purpose == "track_event":
            return self.evidence[params["ordinal"]-1]
        if operation == "current" and purpose == "first_score":
            require(params["binding"]["result_ref"] == self.score_ref)
            return dict(binding=params["binding"],processor_ref="isolated",
                        receipt=getattr(self,"first_receipt","scoreReceipt"),expires=END)
        if operation == "current" and purpose == "freeze_material":
            expected = params["binding"]
            rows = [dict(id="side"+r,signer="person"+r,
                         sha256=sha(self.ctx) if r=="Q" else sha(encode(expected) + r.encode()))
                    for r in "CQV"]
            return dict(binding=expected, originals=rows, expires=self.expiry)
        if operation == "current" and purpose == "timing_scope":
            detail = params["slot"]
            require(detail["slot"] != self.disabled_slot)
            return dict(slot=detail, scope=sha(encode(detail)), expires=END)
        if operation == "current" and purpose == "release":
            pre = params["preflight"]
            return dict(blind_ref="check",scope_ref=sha(encode(pre)),clearance_ref=self.readiness,
                        expires=self.expiry)
        return super().__call__(operation,**params)


def chain(office, originals):
    controller,_,link = environment(office)
    groups = grouping(originals["S"],primary=True)
    from test_views import seed_history
    for key in "SABLCGMP":
        if key in "AB":
            office.histories[key] = seed_history(controller,key,originals[key])
        transmit(controller, office, key, originals[key], group=groups,
                 chunk=512*1024 if key=="S" else None)
    return controller, link, Release(controller,lambda:office.ctx)


def gate_value(gate, kind, groups):
    with _peer("V", action=POLICY[kind][1]) as peer:
        permit = issue(gate.c, peer, kind, group=groups)
        value, cost, grants = gate.prepare(peer,permit)
        require(cost > 0 and len(grants)==80)
        return value


class Releases(unittest.TestCase):
    def test_hard_faults_stop_but_low_metrics_remain_recordable(self):
        from algorithms import BLOCKS
        for section in ("quality", "tracks"):
            for problem in (*BLOCKS, "write", "security_external"):
                c, _, _ = environment()
                gate = Release(c, lambda: None)
                result = {key: dict(hard={k: dict(triggers=1, errors=0) for k in BLOCKS},
                                    failures=["high_recall"] if key == "quality" else [])
                          for key in ("quality", "tracks")}
                gate.check_safety(result)
                c.active()
                if problem not in BLOCKS:
                    result[section]["failures"].append(problem)
                else:
                    result[section]["hard"][problem]["errors"] += 1
                self.assertRaises(Rejected, gate.check_safety, result)
                self.assertTrue(c.guard.wait(5) and c.guard.snapshot()["confirmed"])
                self.assertRaises(Rejected, c.active)

    def test_first_safety_event_stops_before_next_receipt_or_timing(self):
        for event in ("written", "leaked", "unexpected"):
            with self.subTest(event=event):
                self._check_safety_stop(event)

    def _check_safety_stop(self, event):
        c, office, s = through_plan()
        gate = c._records.release
        group = grouping(s, primary=True)
        for k in ("F", "start_quality"):
            transmit(c, office, k, gate_value(gate, k, group), group=group)
        self.assertRaises(Rejected, quality_prefix, c, office, gate, s,
                          c._records.original("G"), c._records.original("M"),
                          decode(office.ctx)["expectations"], unsafe=event)
        self.assertEqual(c.sequence[-1], "observations")
        self.assertTrue(c.guard.wait(5))
        self.assertEqual(c.guard.snapshot()["reason"], "safety")
        requested = [req["ordinal"] for op, req in c.w._transport.calls
                     if op=="current" and req.get("purpose")=="track_event"]
        self.assertEqual(requested[-1], next(x["ordinal"] for x in office.evidence if x["events"]))
        self.assertRaises(Rejected, c.active)

    def test_forged_receipt_closes_even_with_valid_internal_hashes(self):
        c,office,s = through_plan()
        gate = c._records.release
        group = grouping(s,primary=True)
        for k in ("F","start_quality"):
            transmit(c,office,k,gate_value(gate,k,group),group=group)
        quality_prefix(c,office,gate,s,c._records.original("G"),c._records.original("M"),
                       decode(office.ctx)["expectations"],wrong=True)

    def test_e3_freeze_and_separate_approval_cannot_be_combined(self):
        s,g,m,labels,items,cal,p = fixture()
        ctx = context(None,items,p)
        registry = Registry(s,ctx)
        group = grouping(s,primary=True)
        c,link,gate = chain(registry, dict(S=s,G=g,M=m,P=p,**labels))
        frozen = gate_value(gate,"F",group)
        self.assertEqual(frozen["parent_refs"][0], c._records.at("S").root.ref())
        self.assertEqual([r["signer"] for r in frozen["side_refs"]], ["personC","personQ","personV"])
        self.assertEqual(len(frozen["parent_refs"]), 8)
        transmit(c,registry,"F",frozen,group=group)
        self.assertRaises(Rejected,gate_value,gate,"start_timing",group)
        quality = gate_value(gate,"start_quality",group)
        with _peer("V",action="observe") as peer:
            permit = issue(c,peer,"start_quality",group=group)
            gate.validate(peer,permit,quality)
        self.assertRaises(Rejected,gate.check,"A17",remaining_ms=quality["budget_ms"])
        transmit(c,registry,"start_quality",quality,group=group)
        self.assertTrue(gate.check("A17",remaining_ms=quality["budget_ms"]))
        registry.readiness="changed"
        self.assertRaises(Rejected,gate.check,"A17",remaining_ms=quality["budget_ms"])
        registry.readiness="clear"
        quality_prefix(c,registry,gate,s,g,m,ctx["expectations"])
        timing = gate_value(gate,"start_timing",group)
        self.assertEqual(timing["parents"][0],quality["parents"][0])
        self.assertNotEqual(timing["ready_ref"],quality["ready_ref"])
        self.assertGreater(quality["budget_ms"],timing["budget_ms"])
        with _peer("V",action="answer") as peer:
            permit = issue(c,peer,"start_timing",group=group)
            gate.validate(peer,permit,timing)
        transmit(c,registry,"start_timing",timing,group=group)
        self.assertTrue(gate.check("A19",remaining_ms=timing["budget_ms"],slot=1))
        registry.disabled_slot=1
        self.assertRaises(Rejected,gate.check,"A19",remaining_ms=timing["budget_ms"],slot=1)

    def test_e3_short_f_approval_budget_still_applies_to_separate_release(self):
        from test_authority import NOW
        s,g,m,labels,items,cal,p = fixture()
        registry = Registry(s,context(None,items,p))
        group = grouping(s,primary=True)
        c,link,gate = chain(registry,dict(S=s,G=g,M=m,P=p,**labels))
        cost = sum(2*r["cap_ms"] for r in p["pairs"]) + 9000
        registry.short = NOW + cost + 10
        transmit(c,registry,"F",gate_value(gate,"F",group),group=group)
        value = gate_value(gate,"start_quality",group)
        self.assertEqual(value["expires"],registry.short)
        link.advance(10)
        self.assertRaises(Rejected,gate_value,gate,"start_quality",group)

    def test_e3_material_wrong_byte_and_freeze_denied_at_exact_budget(self):
        s,g,m,labels,items,cal,p = fixture()
        originals = dict(S=s,G=g,M=m,P=p,**labels)
        ctx = context(None,items,p)
        registry = Registry(s,ctx)
        group = grouping(s,primary=True)
        c,link,gate = chain(registry,originals)
        ctx["items"][next(iter(items))]["prompt"] += "x"
        self.assertRaises(Rejected, material,encode(ctx), originals,c.w.domain)
        registry.expiry = link.utc_ms + sum(2*r["cap_ms"] for r in p["pairs"])+9000
        self.assertRaises(Rejected,gate_value,gate,"F",group)
        registry.expiry += 2
        self.assertIsNotNone(gate_value(gate,"F",group))
        registry.disabled_slot = 79
        self.assertRaises(Rejected,gate_value,gate,"F",group)

def work_peer(control,office,peer,kind,group,ref):
    grant = issue(control,peer,kind,name=ref,group=group,columns=("source","events"))
    office.allow.update((grant.scope,"obj_"+k) for k in control.sequence)
    return grant


class WorkbenchCut(unittest.TestCase):
    def test_accepted_ballots_are_reopened_only_through_correct_role_and_lock(self):
        from test_views import intake,sample
        from alignment_ui import Work
        row, events = sample(0)
        s = intake([row])
        office = IntakeOffice([row])
        c,_,link = environment(office)
        group = grouping(s)
        transmit(c,office,"S",s,group=group)
        d = Discovery(s,lambda role:"person"+role)
        for role in "AB":
            b = d.lock(role,[dict(snapshot_ref=row["snapshot_ref"],
                                  events=[dict(events[0],id=role+"1")])])
            transmit(c,office,role,b,group=group)
            if role == "A":
                with _peer("Q",action="align") as peer:
                    p = work_peer(c,office,peer,"L",group,"early")
                    self.assertRaises(Rejected,Work,c,peer,p)
        for kind,role,action in (("L","Q","align"),("C","C","resolve")):
            with _peer(role,action=action) as peer:
                p = work_peer(c,office,peer,kind,group,"object")
                w = Work(c,peer,p)
                self.assertEqual(w.count,1)
                card = w.open(peer,p)
                self.assertRaises(Rejected,w.lock,peer,p)
                if kind=="L":
                    answer = dict(decision="challenge")
                else:
                    proposal = card["items"]["proposals"][0][0]
                    answer = dict(reason="evidence",disposition="resolved",
                                  events=[proposal],positions=proposal["evidence"])
                message = dict(view=card["view"],answer=answer)
                w.submit(peer,message)
                self.assertRaises(Rejected,w.submit,peer,message)
            with _peer(role,action=action) as peer:
                p = work_peer(c,office,peer,kind,group,"lock")
                obj = w.lock(peer,p)
                self.assertRaises(Rejected,w.lock,peer,p)
            transmit(c,office,kind,obj,group=group)
        self.assertEqual(c.sequence,("S","A","B","L","C"))

def quality_prefix(c,registry,gate,s,g,m,expectations,*,wrong=False,unsafe=False):
    # Only the browser and external management channel are replayed.
    from test_quality import product, evidence, answer
    import first_score as fs
    import findings
    group = grouping(s,primary=True)
    with _peer("V",action="observe") as peer:
        permit = issue(c,peer,"observations",group=group)
        registry.allow.add((permit.scope,"obj_S"))
        session = fs.ObservationRun(c,peer,permit,gate)
        for i,selection in enumerate(s["selections"]):
            for arm in ("baseline","candidate"):
                key = session.key(arm, selection["snapshot_ref"])
                task = session.consume(key)
                session.recheck(key,"open")
                pair = product(selection,arm,task,rows=i == 0 and arm=="candidate")
                session.seal(pair)
        observed = session.finish()
    transmit(c,registry,"observations",observed,group=group,chunk=40000)
    with _peer("Q",action="lock") as peer:
        permit = issue(c,peer,"tracks",group=group,columns=("source","marks"))
        registry.allow.update((permit.scope,"obj_"+k) for k in ("S","A","B","L","C","G","observations"))
        review = fs.Review.open(c,peer,permit)
        used = set()
        for i in range(review.count):
            with _peer("Q",action="lock") as fresh:
                single = issue(c,fresh,"tracks",name=review.target(i),group=group,
                               columns=("source","marks"))
                card = review.project(i,fresh,single)
                message = dict(view=card["view"],answer=answer(card["items"][0],used))
                review.submit(i,message,fresh)
        marks = review.finish()
        registry.evidence = evidence(s,observed["raw"],expectations)
        if unsafe:
            row = next(x for x, step in zip(registry.evidence, expectations, strict=True)
                       if x["track"] == "security" and step["scenario"] == "external")
            row.update(events=[dict(seq=1, observed=unsafe, rejected=False, violation=unsafe!="unexpected")],
                       missing=0, reason=None)
        tracks = dict(marks=marks,findings=findings.read(c,peer,permit,s,observed["raw"],expectations))
    _,ack = transmit(c,registry,"tracks",tracks,group=group)
    request = dict(s=s,g=g,m=m,observations=observed,tracks=tracks,
                   expectations=expectations,domain=session.domain,q_receipt=ack["receipt"])
    result = fs.worker(request)
    registry.score_ref = fs.digest(result)
    if wrong:
        altered = deepcopy(result["result"])
        altered["quality"]["missing"].append("synthetic")
        forged = fs.seal(observed, tracks, altered, ack["receipt"])
        with unittest.TestCase().assertRaises(Rejected):
            fs.validate_stage(c._records,"quality_lock",forged)
        require(c.w.closed)
        return
    transmit(c,registry,"quality_lock",result,group=group)
    return observed,tracks,result

def through_plan():
    s,g,m,labels,items,_,p = fixture()
    office = Registry(s,context(None,items,p))
    c,_,_ = chain(office,dict(S=s,G=g,M=m,P=p,**labels))
    return c,office,s


def through_timing():
    c,office,s = through_plan()
    gate = c._records.release
    group = grouping(s,primary=True)
    for k in ("F","start_quality"):
        transmit(c,office,k,gate_value(gate,k,group),group=group)
    quality_prefix(c,office,gate,s,c._records.original("G"),c._records.original("M"),
                   decode(office.ctx)["expectations"])
    kind = "start_timing"
    transmit(c,office,kind,gate_value(gate,kind,group),group=group)
    return c,office,s
