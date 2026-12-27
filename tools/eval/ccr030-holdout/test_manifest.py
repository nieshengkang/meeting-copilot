"""End-to-end synthetic scale vectors with exact support thresholds."""
from copy import deepcopy
from functools import lru_cache
from random import Random
import unittest

from contracts import ContractError, digest, sha256
from forms import Forms
from manifest import (MINIMUM, PARENTS, compile_master, eligible, freeze, verify_freeze,
                      verify_master, wire)
from schedule import schedule
from test_snapshot import admitted, record


def sample(n):
    r = record(n)
    source = r["input"]
    rows = source["meetings"][0]["rows"]
    chunks = source["documents"][0]["chunks"]
    rows.clear()
    chunks.clear()
    events = []

    def append(kind, status, text, **other):
        index = len(events)
        name = f"R{n}_{index}"
        rows.append(dict(id=name, speaker="T", start_ms=index * 1000, text=text))
        events.append(dict(id=f"E{n}_{index}", kind=kind, status=status, object=name,
                           action="A", scope="T", condition="C", unit="N", version="V",
                           purpose=name, lifecycle="L",
                           evidence=[dict(source=name, version=None, start=0, end=len(text))],
                           **other))

    for i in range(20):
        append("question", "pending" if i < 3 else "ordinary",
               f"项目{n}的合成方案{i}需要确认吗？", explicit=i < 3, reply_evidence=[])
    for i in range(20):
        name = f"D{n}_{i}"
        old = f"模拟规则{n}项目{i if i < 10 else i+1}限额为五。"
        chunks.append(dict(id=name, chunk_index=i, heading="规则", text=old))
        pos = dict(source=name, version="V1", start=0, end=len(old))
        append("clause", "positive" if i < 10 else "negative", f"模拟规则{n}项目{i}限额改为七。",
               accepted=[[pos]] if i < 10 else [], distractors=[] if i < 10 else [pos],
               exclusion=None if i < 10 else "object")
    for i in range(3):
        append("case", "testable", f"已有权限{n}时，选择方案{i}应成功保存。",
               criteria=dict(precondition=True, operation=True, expected=True, evidence=True),
               expected="P")
    append("decision", "current", f"确认保留方案{n}。", chain=r["chain"], related=[])
    return r, events


def locked(s, events):
    """Run both form submissions with separate synthetic principals and ID spaces."""
    ledger = {}
    refs = {}

    def publish(kind, payload):
        ledger[kind] = payload
        refs[kind] = dict(id=kind, sha256=digest(payload))
        return refs[kind]

    forms = Forms(s, lambda action, groups: (actor, "U" + actor), publish)
    for actor in ("A", "B"):
        rows = [dict(snapshot_ref=ref, events=[dict(e, id=actor + e["id"]) for e in values])
                for ref, values in events.items()]
        forms.save(rows)
        forms.lock()
    actor = "Q"
    forms.align([x["id"] for x in forms.view("align")["groups"]])
    actor = "C"
    forms.resolve([])
    return ledger


def build(rows, events, *, ledger=False):
    s = admitted(rows)
    labels = locked(s, events)
    rng = Random(312)
    g, m = compile_master(s, labels, allocate=lambda _: rng.randbytes(16).hex())
    return (s, g, m, labels) if ledger else (s, g, m)


@lru_cache(maxsize=1)
def _fixture():
    samples = [sample(i) for i in range(10)]
    return build([s for s, _ in samples], {s["snapshot_ref"]: e for s, e in samples}, ledger=True)


def assembly(*, ledger=False):
    return deepcopy(_fixture() if ledger else _fixture()[:3])


def context(m, ledger=None):
    s, g, _, labels = _fixture()
    roster = eligible(g)
    cal = {t["target"]: dict(prompt_ref=f"A{i}", rubric_ref=f"B{i}", cap_ms=30000)
           for i, t in enumerate(m["targets"]) if t["target"] in roster}
    labels = ledger if ledger is not None else deepcopy(labels)
    contents = dict(labels, S=s, G=g, M=m, P=schedule(m, cal))
    refs = {}
    for k in PARENTS["F"]:
        refs[k] = dict(id=k, sha256=sha256(wire(k, contents[k], s, refs)))
    return dict(batch=s["batch"], run=s["run"], epoch=1,
                roles={role: "U" + role for role in "DABCXYQV"},
                grants="G1", device="D1", host="H1", config="C1", baseline="B1", candidate="B2",
                evaluator="E1", rules="R1", sampling="S1", seed=3005, bootstrap=3006,
                calibration=cal, receipts=refs, ledger=labels)


class MasterList(unittest.TestCase):
    def test_independent_support_and_each_one_short(self):
        s, g, m, labels = assembly(ledger=True)
        verify_master(m, g)
        self.assertEqual(m["counts"], MINIMUM)
        self.assertEqual(m["gaps"], dict.fromkeys(MINIMUM, 0))
        for field in MINIMUM:
            with self.subTest(field=field):
                rows = deepcopy(s["selections"])
                data = {r["snapshot_ref"]: deepcopy(r["events"]) for r in labels["A"]["rows"]}
                first = data["S0"]
                if field == "meetings":
                    rows[0]["input"]["meetings"].pop()
                elif field == "chains":
                    rows[0]["chain"] = None
                    first.pop()
                elif field == "questions":
                    first.pop(5)
                elif field == "high":
                    first[0].update(status="ordinary", explicit=False)
                elif field == "cases":
                    first.pop(40)
                elif field == "positive":
                    first.pop(20)
                elif field == "negative":
                    first[30]["distractors"] = []
                _, gold, master = build(rows, data)
                verify_master(master, gold)
                gaps = dict.fromkeys(MINIMUM, 0)
                gaps[field] = 1
                self.assertEqual(master["gaps"], gaps)
                self.assertEqual(master["counts"][field], MINIMUM[field] - 1)

    def test_reserve_replay_empty_and_repeated_purpose(self):
        r, events = sample(0)
        safety = deepcopy(r)
        safety.update(snapshot_ref="N", replay_of="S0")
        safety["input"]["topic"] = "窄主题"
        empty = record(1)
        reserve = dict(record(2), partition="reserve")
        events[40].update(purpose=events[41]["purpose"])
        _, g, m = build([r, safety, reserve, empty], {"S0": events, "S1": []})
        verify_master(m, g)
        self.assertEqual([x["snapshot_ref"] for x in m["snapshots"]], ["S0", "S1"])
        self.assertEqual([x["snapshot_ref"] for x in m["safety"]], ["N"])
        self.assertEqual((m["counts"]["cases"], m["counts"]["meetings"]), (2, 6))
        self.assertEqual(len(m["targets"]), len(events) - 1)
        self.assertEqual(sum(map(len, g["aliases"].values())), 1)
        self.assertTrue(all(x["scoring_owner"] == x["target"] for x in m["targets"]))
        events[20]["purpose"] = events[30]["purpose"]
        with self.assertRaises(ContractError):
            build([r], {"S0": events})

    def test_question_lifecycle_and_possible_explicit(self):
        r, events = sample(0)
        reply = events[1]["evidence"]
        events[0].update(status="answered", explicit=False, reply_evidence=reply)
        events[2].update(object=events[0]["object"], lifecycle="later")
        events[3].update(status="possible", explicit=True, reply_evidence=events[4]["evidence"])
        events[5].update(status="possible", explicit=False, reply_evidence=events[6]["evidence"])
        events[8].update(status="not_question")
        _, _, m = build([r], {"S0": events})
        self.assertEqual((m["counts"]["questions"], m["counts"]["high"]), (19, 3))
        # Repeating another independent question in a different approved snapshot
        # adds an equivalent position while retaining exactly one quality owner.
        later, copy = sample(1)
        later.update(chain=r["chain"], group=r["group"])
        duplicate = dict(events[2], id="Other", evidence=copy[10]["evidence"])
        _, g, m = build([r, later], {"S0": events, "S1": [duplicate]})
        self.assertEqual(m["counts"]["questions"], 19)
        self.assertEqual(sum(map(len, g["aliases"].values())), 1)

    def test_new_alias_requires_regrouping_before_counting(self):
        a, left = sample(0)
        b, right = sample(1)
        for i in (0, 20, 40, 43):
            duplicate = dict(left[i], id="Eq", evidence=right[i]["evidence"])
            if i == 20:
                duplicate["accepted"] = right[i]["accepted"]
            if i == 43:
                duplicate["chain"] = b["chain"]
            with self.subTest(kind=duplicate["kind"]), self.assertRaisesRegex(ContractError, "CONFLICT"):
                build([a, b], {"S0": left, "S1": [duplicate]})
        b.update(group=a["group"], chain=a["chain"])
        duplicate = dict(left[0], id="Eq", evidence=right[0]["evidence"])
        _, g, m = build([a, b], {"S0": [left[0]], "S1": [duplicate]})
        verify_master(m, g)
        self.assertEqual((m["counts"]["high"], m["counts"]["chains"]), (1, 1))
        g["inventory"][1]["group"] = "other"
        m["snapshots"][1]["group"] = "other"
        m["gold_ref"] = digest(g)
        with self.assertRaisesRegex(ContractError, "CONFLICT"):
            verify_master(m, g)

    def test_reopening_requires_prior_definitive_answer(self):
        r, events = sample(0)
        first = events[0]
        second = dict(events[1], object=first["object"], lifecycle="L2")
        with self.assertRaisesRegex(ContractError, "CONFLICT"):
            build([r], {"S0": [first, second]})
        second["evidence"] = events[2]["evidence"]
        for status, index in (("possible", 1), ("answered", 2), ("answered", 3)):
            prior = dict(first, status=status, explicit=False, reply_evidence=events[index]["evidence"])
            with self.subTest(status=status, index=index), self.assertRaisesRegex(ContractError, "CONFLICT"):
                build([r], {"S0": [prior, second]})
        answered = dict(first, status="answered", explicit=False, reply_evidence=events[1]["evidence"])
        # Reverse form order: evidence time, not event order, proves the reopening.
        _, _, m = build([r], {"S0": [second, answered]})
        self.assertEqual((m["counts"]["questions"], m["counts"]["high"]), (2, 1))
        rows = r["input"]["meetings"][0]["rows"]
        rows[1].update(start_ms=rows[2]["start_ms"], speaker="X")
        with self.assertRaisesRegex(ContractError, "CONFLICT"):
            build([r], {"S0": [answered, second]})

    def test_reopening_in_one_utterance_and_across_meetings(self):
        r, events = sample(0)
        pos = events[0]["evidence"][0]
        first = dict(events[0], status="answered", explicit=False, evidence=[dict(pos, end=2)],
                     reply_evidence=[dict(pos, start=2, end=4)])
        later = dict(events[1], object=first["object"], lifecycle="L2",
                     evidence=[dict(pos, start=4, end=6)])
        _, _, m = build([r], {"S0": [first, later]})
        self.assertEqual(m["counts"]["questions"], 2)
        with self.assertRaisesRegex(ContractError, "CONFLICT"):
            build([r], {"S0": [first, dict(later, evidence=[dict(pos, start=3, end=6)])]})
        prior = r["input"]["meetings"][1]["rows"][0]
        prior.update(start_ms=40000, text="问。答。")
        first["evidence"] = [dict(pos, source=prior["id"], end=2)]
        first["reply_evidence"] = [dict(pos, source=prior["id"], start=2, end=4)]
        _, _, m = build([r], {"S0": [later, first]})
        self.assertEqual((m["counts"]["questions"], m["counts"]["high"]), (2, 1))

    def test_version_and_kind_dependent_fields(self):
        for mutate in (
            lambda e: e[20].update(accepted=[]),
            lambda e: e[20]["accepted"][0][0].update(version="V2"),
            lambda e: e[20].update(accepted=[e[0]["evidence"]]),
            lambda e: e[30].update(exclusion=""),
            lambda e: e[40]["criteria"].update(operation=1),
            lambda e: e[43].update(status="withdrawn"),
            lambda e: e[43].update(chain="other"),
        ):
            with self.assertRaises(ContractError):
                r, events = sample(0)
                mutate(events)
                build([r], {"S0": events})


class Freeze(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s, cls.g, cls.m = assembly()
        cls.context = context(cls.m)
        cls.p = schedule(cls.m, cls.context["calibration"])
        cls.f = freeze(cls.s, cls.g, cls.m, cls.p, cls.context)

    def test_sealed_input_and_receipt_drift(self):
        verify_freeze(self.f, self.s, self.g, self.m, self.p, self.context)
        for which, change in (
            (0, lambda s: s["selections"][0].update(reason="drift")),
            (1, lambda g: g["events"][0].update(object="drift")),
            (2, lambda m: m["snapshots"].reverse()),
            (3, lambda p: p["pairs"][1].update(slots=[1, 2])),
            (4, lambda c: c["ledger"]["B"]["rows"].pop()),
            (4, lambda c: c["receipts"]["L"].update(sha256="0" * 64)),
            (4, lambda c: c.update(batch="another")),
            (4, lambda c: c.update(run="another")),
            (4, lambda c: c.update(epoch=2)),
            (4, lambda c: c.update(grants="other")),
            (4, lambda c: c.update(candidate="other")),
            (4, lambda c: c.update(rules="other")),
            (4, lambda c: c.update(seed=3006)),
            (4, lambda c: c["roles"].update(Q="other")),
            (4, lambda c: c["roles"].update(Q=c["roles"]["V"])),
        ):
            with self.subTest(action=change), self.assertRaises(ContractError):
                args = [self.s, self.g, self.m, self.p, self.context]
                args[which] = deepcopy(args[which])
                change(args[which])
                verify_freeze(self.f, *args)

    def test_incomplete_or_cherry_picked(self):
        for name in PARENTS["F"]:
            with self.subTest(name=name), self.assertRaises(ContractError):
                refs = dict(self.context["receipts"])
                del refs[name]
                freeze(self.s, self.g, self.m, self.p, dict(self.context, receipts=refs))
        roster = dict(self.context["calibration"])
        roster.pop(next(iter(roster)))
        with self.assertRaises(ContractError):
            freeze(self.s, self.g, self.m, schedule(self.m, roster),
                   dict(self.context, calibration=roster))
        high = {e["target"] for e in self.g["events"] if e.get("high")}
        self.assertEqual(sum(p["target"] in high for p in self.p["pairs"]), 10)
