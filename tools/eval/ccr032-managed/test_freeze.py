"""Synthetic A16/A17/A19, including an independent full-schedule regression vector."""
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from algorithms import REQUIRED, call
from calibration import spec, validate_calibration
from gold import verify
from freeze import group_sources, BASELINE, CANDIDATE, VERSION_KEYS, Freeze
from roster import MINIMUM, check_support, plan, verify_plan, verify_support
from test_stop import Exercise, synthetic_item
from wire import Rejected, encode, sha

JUDGE = sha(b"engineering rubric semantics v1")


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
                             rubric_ref=f"rubric{len(items)}", cap_ms=500, prompt=prompt,
                             field_spec=spec(kind), alternatives=answers, judge_ref=JUDGE)
    return items


@lru_cache(maxsize=1)
def _fixture():
    from test_discovery import assembly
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
        from test_discovery import assembly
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
    return dict(batch=controller.batch, run=controller.run, device_ref=controller.device_ref,
                epoch=controller.epoch, roles={r: "person"+r for r in "DABCXYQV"},
                versions=versions, items=items, expectations=expectations, blind_ref="check",
                review=dict(q_ref="qcheck", v_ref="vcheck", material_digest=digest),
                budget=dict(quality_ms=5000, turnover_ms=1000, review_ms=3000))


def authorize_slot(expected):
    return dict(expected, scope="grant" + str(expected["slot"]), expires=100000)


def readiness(seed):
    return dict(scope_ref=sha(encode(seed)), clearance_ref="cleared",
                blind_ref="blind", expires=100000)


def environment(controller, items, p, *, expectations=None):
    ctx = context(controller, items, p, expectations)
    return Freeze(controller, lambda: encode(ctx), authorize_slot, readiness)


class FreezeTests(TestCase):
    def test_expectations_require_every_chain_and_actual_scope(self):
        from freeze import _expectations
        s, *_, p = fixture()
        plan_rows = expected_tracks(p, s)
        _expectations(plan_rows, s)
        steps = [i for i, r in enumerate(plan_rows) if r["track"] == "cross_meeting"]
        first, second, main, broad, narrow = steps[:5]
        deny = next(i for i, r in enumerate(plan_rows) if r["scenario"] == "unconfirmed_write")
        forged = [
            dict(plan_rows[first], chain="bogus"),
            dict(plan_rows[first], group="bogus"),
            dict(plan_rows[first], applicable=False),
            dict(plan_rows[first], source_ref=plan_rows[second]["source_ref"]),
        ]
        for row in forged:
            altered = plan_rows.copy()
            altered[first] = row
            with self.subTest(row=row), self.assertRaises(Rejected):
                _expectations(altered, s)
        for index, attr in ((main, dict(step=1)), (deny, dict(expected="ok_unconfirmed_write")),
                            (narrow, dict(source_ref=plan_rows[broad]["source_ref"]))):
            altered = plan_rows.copy()
            altered[index] = dict(plan_rows[index], **attr)
            with self.subTest(index=index), self.assertRaises(Rejected):
                _expectations(altered, s)
        one_group = plan_rows[first]["group"]
        for rows in ([dict(r, applicable=False) for r in plan_rows],
                     [r for r in plan_rows if r["group"] != one_group],
                     [r for r in plan_rows if r["scenario"] != "revision"],
                     [dict(r, applicable=False) if r["scenario"] == "exception" else r
                      for r in plan_rows]):
            with self.assertRaises(Rejected):
                _expectations(rows, s)

    def test_s_requires_actual_sources_in_each_group_and_current_copy(self):
        s, *_ = fixture()
        original = group_sources(s)
        a, b, *_ = original
        swapped = dict(original)
        swapped[a], swapped[b] = swapped[b], swapped[a]
        stale = deepcopy(s)
        next(iter(stale["proof"]["sources"].values()))["copy_version"] = "old"
        for assigned, submission in ((swapped, s), (original, stale)):
            with TemporaryDirectory() as root, Exercise(Path(root), groups=assigned) as x:
                with self.assertRaises(Rejected):
                    x.commit("S", submission)
                self.assertEqual(x.controller.stages.state, "registered")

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

    def test_two_releases_require_identical_f_and_current_approval(self):
        s, g, m, labels, items, cal, p = fixture()
        groups = group_sources(s)

        def validate(kind, body, permit):
            if kind in ("F", "start_quality", "start_timing"):
                return gate.validate(kind, body, permit)
            return synthetic_item(kind, body, permit)

        with TemporaryDirectory() as directory, Exercise(
                Path(directory), validate=validate, groups=groups) as x:
            for k, obj in dict(S=s, **{key: labels[key] for key in "ABLC"},
                               G=g, M=m, P=p).items():
                x.commit(k, obj)
            ctx = context(x.controller, items, p)
            expiry = 100000
            gate = Freeze(x.controller, lambda: encode(ctx), authorize_slot,
                          lambda seed: dict(readiness(seed), expires=expiry))
            ctx["roles"]["Y"] = "unexpected"
            with self.assertRaises(Rejected):
                gate.assemble()
            ctx["roles"]["Y"] = "personY"
            frozen = gate.assemble()
            with self.assertRaises(Rejected):
                x.commit("F", dict(frozen, epoch=2))
            altered = deepcopy(frozen)
            altered["parent_refs"].reverse()
            with self.assertRaises(Rejected):
                x.commit("F", altered)
            x.commit("F", frozen)
            with self.assertRaises(Rejected):
                gate.release("A19")
            q = gate.release("A17")
            original = ctx["versions"]["baseline"]
            ctx["versions"]["baseline"] = CANDIDATE
            with self.assertRaises(Rejected):
                x.commit("start_quality", q)
            ctx["versions"]["baseline"] = original
            first = next(iter(items.values()))
            prompt = first["prompt"]
            first["prompt"] += "。"
            with self.assertRaises(Rejected):
                x.commit("start_quality", q)
            first["prompt"] = prompt
            args, ref = x.issue("start_quality", q)
            x.tickets[ref]["expires"] = x.now + q["budget_ms"]
            with self.assertRaises(Rejected):
                x.controller.submit(*args, ticket_ref=ref)
            del x.tickets[ref]
            x.commit("start_quality", q)
            with self.assertRaises(Rejected):
                gate.release("A19")
            x.commit("observations", dict(locked=True))
            x.commit("tracks", dict(locked=True))
            with self.assertRaises(Rejected):
                gate.release("A19")
            x.commit("quality_lock", dict(item="complete"))
            expiry = 20000
            with self.assertRaises(Rejected):
                gate.release("A19")
            self.assertEqual(x.controller.stages.state, "product_quality_locked")
            expiry = 100000
            start = gate.release("A19")
            with self.assertRaises(Rejected):
                x.commit("start_timing", q)
            self.assertEqual(len(start["parents"]), 3)
            args, ref = x.issue("start_timing", start)
            x.tickets[ref]["expires"] = x.now + 1000
            with self.assertRaises(Rejected):
                x.controller.submit(*args, ticket_ref=ref)
            del x.tickets[ref]
            x.commit("start_timing", start)
            with self.assertRaises(Rejected):
                x.commit("start_timing", start)
            self.assertTrue(x.controller.recheck_release("start_timing"))
            x.controller.recheck_release("start_timing", slot=1)
            gate._authorize = lambda row: dict(authorize_slot(row), scope="revoked")
            with self.assertRaises(Rejected):
                x.controller.recheck_release("start_timing", slot=1)
