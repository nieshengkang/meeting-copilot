"""Synthetic-only A19/A20 controls, including deliberately repeated submissions."""
from copy import deepcopy
from types import SimpleNamespace
import unittest

from adjudicator import Judge
from blind import Blind
from rubrics import Book
from test_freeze import context, fixture
from wire import Rejected, encode, sha


def make_book():
    s, g, m, labels, items, _, p = fixture()
    c = SimpleNamespace(batch="batch1", run="run1", device_ref="device1", epoch=1)
    ctx = context(c, items, p)
    raw = encode(ctx)
    frozen = dict(context_sha256=sha(raw), versions=ctx["versions"],
                  material_sha256=ctx["review"]["material_digest"])
    return Book(s, g, m, p, labels, raw=raw, frozen=frozen)


def wrong(answer):
    result = deepcopy(answer)
    result["evidence"][0]["end"] -= 1
    return result


def series(book):
    rows, notes = [], []
    for plan in book._slots:
        slot = plan["slot"]
        answer = book.task(slot)[1]["alternatives"][0]
        session = "session"+str(slot)
        attempts = []
        for seq, entry in enumerate(([wrong(answer)] if slot == 1 else [])+[answer], 1):
            ok = entry == answer
            attempts.append(dict(seq=seq, received_tick=slot*100+seq, answer=entry, correct=ok))
            notes.append(dict(slot=slot, session=session, seq=seq, answer=entry, correct=ok))
        rows.append(dict(plan, actor_ref=book.actor(plan["reader"]), session=session,
                         consume_seq=slot, start_tick=slot*100, end_tick=slot*100+seq,
                         frequency=1000, end_state="correct", elapsed_ms=seq,
                         wrong_attempts=seq-1, attempts=attempts))
    return rows, notes


def mark(blind, paper, judgment=None):
    if judgment is None:
        judgment = "correct" if paper["response"] in paper["criteria"] else "incorrect"
    blind.mark(paper["paper_ref"], judgment, "evidence", list(paper["evidence"]))


def desk(book, rows, notes, actor):
    locks = dict(timing_collected=dict(exposures=rows, notes=notes))
    fixture = Blind(book, rows, notes, actor, read_lock=lambda k: locks.get(k, {}))
    fixture.test_store = locks
    return fixture


class BlindTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = make_book()

    def test_every_form_matches_an_entire_alternative_only(self):
        seen = set()
        for slot in range(1, 81):
            item = self.book.task(slot)[1]
            kind = item["field_spec"]["kind"]
            seen.add(kind)
            for answer in item["alternatives"]:
                self.assertTrue(self.book.check(slot, answer))
                field = dict(clause="condition", decision="value", question="issue",
                             case="expected")[kind]
                for bad in [dict(answer, **{field: []}), dict(answer, extra=True), {}, True]:
                    with self.assertRaises(Rejected):
                        self.book.check(slot, bad)
                # A different quantity/unit, old value, or additional incorrect citation.
                other = deepcopy(answer)
                other[field] = other["evidence"]
                self.assertFalse(self.book.check(slot, other))
                self.assertFalse(self.book.check(slot, wrong(answer)))
                mixed = deepcopy(answer)
                mixed["evidence"].extend(mixed[field])
                self.assertFalse(self.book.check(slot, mixed))
        self.assertEqual(seen, {"question", "decision", "clause", "case"})

    def test_single_use_private_judge_and_invalid_sequences(self):
        book = self.book
        reader = book._slots[0]["reader"]
        self.assertEqual(set(book.blank(1, reader)), {"prompt", "field_spec"})
        with self.assertRaises(Rejected):
            book.blank(1, "Q")
        answer = book.task(1)[1]["alternatives"][0]
        with Judge(book, lambda: True) as judge:
            judge.bind("trial", 1)
            self.assertIs(judge.submit("trial", 1, wrong(answer)), False)
            self.assertIs(judge.submit("trial", 2, wrong(answer)), False)
            self.assertIs(judge.submit("trial", 3, answer), True)
            self.assertEqual([n["correct"] for n in judge.seal()], [False, False, True])
            with self.assertRaises(Rejected):
                judge.submit("trial", 4, answer)
        with Judge(book, lambda: True) as judge:
            judge.bind("trial", 1)
            with self.assertRaisesRegex(Rejected, "^DENIED$"):
                judge.submit("trial", 1, {"debug": answer})
            with self.assertRaises(Rejected):
                judge.seal()

    def test_redaction_lock_and_irreversible_dispute(self):
        book = self.book
        rows, notes = series(book)
        blind = desk(book, rows, notes, book.actor)
        with self.assertRaises(Rejected):
            blind.unblind()
        with self.assertRaises(Rejected):
            blind.lock()
        used = set()
        for index in range(len(notes)):
            paper = blind.present()
            self.assertEqual(set(paper), {"paper_ref", "rubric_alias", "prompt", "kind",
                                          "response", "criteria", "evidence"})
            aliases = {paper["paper_ref"], paper["rubric_alias"], *paper["evidence"],
                       *(p["source"] for p in paper["evidence"].values())}
            self.assertTrue(used.isdisjoint(aliases))
            used.update(aliases)
            self.assertFalse(any(k in encode(paper) for k in
                             (b"personX", b"session", b"target", b"candidate", b"tick", b"correct")))
            mark(blind, paper, "conflict" if not index else None)
            with self.assertRaises(Rejected):
                mark(blind, paper)
        lock = blind.lock()
        with self.assertRaises(Rejected):
            blind.unblind()
        blind.test_store["answers"] = lock
        self.assertEqual(len(lock["rows"]), 81)
        self.assertEqual(len(lock["conflicts"]), 1)
        self.assertEqual([e["slot"] for e in blind.unblind() if not e["blind_ok"]], lock["conflicts"])
        for op in [blind.unblind, blind.present, blind.lock]:
            with self.assertRaises(Rejected):
                op()

    def test_omission_tampering_and_loss_of_grant(self):
        book = self.book
        rows, notes = series(book)
        for r, n in [(rows, notes[1:]), (rows[:-1], notes), (rows[::-1], notes)]:
            with self.assertRaises(Rejected):
                desk(book, r, n, book.actor)
        last = rows[-1]
        last.update(attempts=[], elapsed_ms=None, end_state="omitted")
        blind = desk(book, rows, notes[:-1], lambda _: "personV")
        with self.assertRaises(Rejected):
            blind.present()
        blind = desk(book, rows, notes[:-1], book.actor)
        for _ in notes[:-1]:
            mark(blind, blind.present())
        blind.test_store["answers"] = blind.lock()
        self.assertEqual(blind.test_store["answers"]["missing"], [80])
        self.assertEqual(blind.unblind()[-1]["status"], "omitted")

    def test_blind_desk_receives_only_local_selections(self):
        blind = desk(self.book, *series(self.book), self.book.actor)
        view = blind.desk()
        self.assertEqual(view["notes"], [])
        self.assertTrue(all(s["version"] is None for s in view["sources"]))
        entry = dict(source=view["sources"][0]["source"], version=None, start=0, end=1)
        row = dict(id=view["items"][0]["id"], decision="conflict", reason="check", positions=[entry])
        for changed in [dict(entry, end=100000), dict(entry, source="old"), dict(entry, version="v1")]:
            with self.assertRaises(Rejected):
                blind.review(dict(reviewed=[dict(row, positions=[changed])]))
        blind.review(dict(reviewed=[row]))
        with self.assertRaises(Rejected):
            blind.review(dict(reviewed=[row]))

    def test_timing_requires_original_collection_and_monotone_ticks(self):
        rows, notes = series(self.book)
        saved = dict(exposures=deepcopy(rows), notes=deepcopy(notes))
        for key, value in [("end_tick", 99), ("frequency", 2000), ("consume_seq", 2),
                           ("elapsed_ms", 4), ("start_tick", 101)]:
            changed = [dict(rows[0], **{key:value}), *rows[1:]]
            with self.assertRaises(Rejected):
                Blind(self.book, changed, notes, self.book.actor, read_lock=lambda _: saved)
            with self.assertRaises(Rejected):
                desk(self.book, changed, notes, self.book.actor)
