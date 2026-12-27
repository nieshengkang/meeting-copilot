import test_inventory
import json
import os
import subprocess
import unittest
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from secrets import token_hex

from blind_check import Qualification
from papers import Papers, first_binding, inputs, processor, validate_stage, verify, worker
from test_authority import END, Management, _peer
from test_commit import environment, issue, transmit
from test_views import grouping
from wire import Rejected, encode, require, sha


class Proofs:
    """Synthetic evidence service, preserving earlier operations and slot replay."""
    def __init__(self, c):
        transport = c.w._transport
        self.previous = transport.handler
        self.unblind = self.first = None
        self.denied = self.incomplete = False
        self.reads = []
        transport.handler = self

    def __call__(self, operation, **params):
        if operation == "current":
            purpose = params["purpose"]
            if purpose == "qualification":
                out = dict(binding=params["binding"], receipt=token_hex(16),
                           clearance_ref=token_hex(16), isolation_ref=token_hex(16), expires=END)
                if self.incomplete:
                    del out["isolation_ref"]
                return out
            if purpose == "unblind":
                if self.unblind is None:
                    self.unblind = dict(binding=params["binding"], receipt="Vapproval", expires=END)
                self.reads.append(purpose)
                return {} if self.denied else deepcopy(self.unblind)
            if purpose == "first_time":
                require(params["binding"] == self.first)
                return dict(binding=self.first, processor_ref="timeProcessor",
                            receipt="timeReceipt", expires=END)
        return self.previous(operation, **params)


@contextmanager
def _send(browser):
    if not browser:
        yield lambda page, answer: dict(view=page["view"], answer=answer)
        return
    env = os.environ.copy()
    shell = Path(env["LOCALAPPDATA"])/"ms-playwright/chromium_headless_shell-1228/chrome-headless-shell-win64/chrome-headless-shell.exe"
    env.setdefault("QA_CHROMIUM", str(shell))
    env["npm_config_offline"] = "true"
    if not env.get("NODE_PATH"):
        root = subprocess.check_output(["npm.cmd", "root", "-g"], text=True, env=env).strip()
        env["NODE_PATH"] = str(Path(root)/"@playwright/cli/node_modules")
    with subprocess.Popen(["node", "test_blind.cjs", "--synthetic"], cwd=Path(__file__).parent,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as job:
        def send(page, answer):
            job.stdin.write(encode(dict(projection=page, answer=answer))+b"\n")
            job.stdin.flush()
            reply = json.loads(job.stdout.readline())
            require(reply == dict(view=page["view"], answer=answer))
            return reply
        try:
            yield send
        finally:
            job.stdin.close()
            require(job.wait(timeout=30) == 0)


def _answer(page, conflict=False):
    # Infer a rehearsal judgment solely from the exposed answer and criteria.
    desk = page["items"]
    require(set(desk) == {"mode", "notes", "sources", "snapshot_ref", "items"})
    require(desk["mode"] == "blind" and desk["notes"] == [] and desk["snapshot_ref"] is None)
    item, = desk["items"]
    require(set(item) == {"id", "label", "detail"})
    lines = item["detail"].splitlines()
    response, = [line[3:] for line in lines if line.startswith("答卷 ")]
    criteria = [line[3:] for line in lines if line.startswith("判据 ")]
    decision = "conflict" if conflict else "correct" if response in criteria else "incorrect"
    positions = []
    for source in desk["sources"]:
        require(set(source) == {"source", "version", "label", "text"} and source["version"] is None)
        positions.append(dict(source=source["source"], version=None, start=0, end=len(source["text"])))
    return dict(reviewed=[dict(id=item["id"], decision=decision,
                               reason="conflict" if conflict else "evidence", positions=positions)])


def _permit(c, peer, groups, name=None):
    return issue(c, peer, "answers", name=name, group=groups, columns=("paper",))


def _answers(c, office, s, browser, *, conflict=False, check=None):
    groups = grouping(s, primary=True)
    proofs = Proofs(c)
    count = len(c._records.original("timing_collected")["notes"])
    desk = Papers(c)
    seen = set()
    if check:
        with _peer("V", action="reconcile") as v, check.assertRaises(Rejected):
            desk.unblind(v, issue(c, v, "timing", group=groups))
        with _peer("Q", action="blind-check") as q, check.assertRaises(Rejected):
            desk.lock(q, _permit(c, q, groups))
    with _send(browser) as send:
        for index in range(count):
            with _peer("Q", action="blind-check") as q:
                p = _permit(c, q, groups, token_hex(16))
                page = desk.open(q, p)
                message = send(page, _answer(page, conflict and index == 0))
                row, = message["answer"]["reviewed"]
                for key in (row["id"], page["view"], *(s["source"] for s in row["positions"])):
                    require(key not in seen)
                    seen.add(key)
                if check and index == 0:
                    with check.assertRaises(Rejected):
                        desk.open(q, p)
                require(desk.submit(q, message))
                if check and index == 0:
                    with check.assertRaises(Rejected):
                        desk.submit(q, message)
    with _peer("Q", action="blind-check") as q:
        answers = desk.lock(q, _permit(c, q, groups))
    require(len(answers["rows"]) == count and not proofs.reads)
    return desk, answers, proofs


def _reveal(c, office, s, desk, answers, proofs, *, check=None):
    records, groups = c._records, grouping(s, primary=True)
    transmit(c, office, "answers", answers, group=groups, columns=("paper",))
    with _peer("V", action="reconcile") as v:
        timing = desk.unblind(v, issue(c, v, "timing", group=groups))
    if check:
        changed = deepcopy(timing)
        changed["events"][0]["elapsed_ms"] = 99_999
        with check.assertRaises(Rejected):
            validate_stage(records, "timing", changed)
        proofs.denied = True
        with check.assertRaises(Rejected):
            validate_stage(records, "timing", timing)
        proofs.denied = False
    transmit(c, office, "timing", timing, group=groups)
    result = worker(inputs(records))
    proofs.first = first_binding(records, result)
    transmit(c, office, "timing_lock", result, group=groups)
    return result


def review(c, office, s, *, browser=False):
    return _reveal(c, office, s, *_answers(c, office, s, browser))


def through_timing_lock():
    from test_slots import through_slots
    c, office, s = through_slots()
    review(c, office, s)
    return c, office, s


def _sample():
    controls = []
    for arm, signal in (("baseline", "续期"), ("candidate", "延期")):
        for kind in ("positive", "neutral", "repeat", "repeat"):
            words = signal if kind == "positive" else "顺延" if kind == "neutral" else "延长"
            controls.append(dict(arm=arm, control=kind, ref=token_hex(16),
                                 detail="复核续签约定。", text=words + "两周。"))
    return dict(quality=[dict(section="合同变化", content="候选版将此类期限变化表述为延期。")],
                controls=controls)


def _pilot(c, peer, kind, stage="A20"):
    field = {"qualify_quality": "marks", "qualify_blind": "paper", "qualify_truth": "truth"}[kind]
    return c.authority.authorize(peer, stage, peer.entry.action, "g1", ["proof", field],
                                 kind=kind, object_ref=token_hex(16))


def _qualify(*, miss=False, leak=False, lack=False, browser=False, sample=None):
    office = Management()
    office.pilot(profile="qualification")
    for grant in office.grants:
        if grant["subject_ref"] == "personQ":
            grant["fields"].extend(["marks", "paper"])
        if grant["subject_ref"] == "personV":
            grant["fields"].append("truth")
    c, _, _ = environment(office)
    simulation = Proofs(c)
    truth = sample or _sample()
    if leak:
        for row in truth["controls"]:
            if row["control"] == "neutral":
                row["text"] += "旧称。" if row["arm"] == "baseline" else "新称。"
    with _peer("V", action="reconcile") as v:
        pilot = Qualification(c, v, _pilot(c, v, "qualify_truth"), truth)
    with _send(browser) as send:
        with _peer("Q", action="lock") as q:
            page = pilot.open(q, _pilot(c, q, "qualify_quality", "A18"))
            pilot.submit(q, send(page, dict(reviewed=True)))
        names = set()
        for _ in range(len(truth["controls"]) * 2):
            with _peer("Q", action="blind-check") as q:
                simulation.incomplete = lack
                page = pilot.open(q, _pilot(c, q, "qualify_blind"))
                item = page["items"]
                require(set(item) == {"mode", "detail", "text", "id", "source"})
                for key in (page["view"], item["id"], item["source"]):
                    require(key not in names)
                    names.add(key)
                visible = item["text"]
                guess, basis = "unknown", "两个版本均有相同表述"
                if not miss:
                    for side, words in (("baseline", ("续期", "旧称")), ("candidate", ("延期", "新称"))):
                        if any(word in visible for word in words):
                            guess, basis = side, "用词与练习材料可以对应"
                answer = dict(id=item["id"], source=item["source"], guess=guess, basis=basis)
                pilot.submit(q, send(page, answer))
    with _peer("V", action="reconcile") as v:
        finding = pilot.conclude(v, _pilot(c, v, "qualify_truth"))
    require(not c.sequence and c.w.seq == 0)
    return finding


class ExerciseTests(unittest.TestCase):
    def test_e1_independent_rehearsal_only(self):
        finding = _qualify(browser=True)
        self.assertFalse(finding["blocked"])
        self.assertEqual(16, len(finding["evidence"]))
        missed = _qualify(miss=True)
        self.assertTrue(missed["blocked"])
        self.assertEqual(2, len(missed["missed"]))
        leak = _qualify(leak=True)
        self.assertTrue(leak["blocked"])
        self.assertEqual(2, len(leak["reproduced"]))

    def test_e1_no_isolation_or_incomplete_control_set(self):
        with self.assertRaises(Rejected):
            _qualify(lack=True)
        controls = _sample()
        controls["controls"].pop()
        with self.assertRaises(Rejected):
            _qualify(sample=controls)
        c, _, _ = environment()
        with _peer("V", action="reconcile") as v, self.assertRaises(Rejected):
            _pilot(c, v, "qualify_truth")


class BlindTests(unittest.TestCase):
    def test_e2_e3_live_handoffs_all_attempts_and_conflicts(self):
        from test_slots import through_slots
        c, office, s = through_slots()
        desk, answers, proofs = _answers(c, office, s, True, conflict=True, check=self)
        original = c._records.original("timing_collected")
        self.assertEqual(80, len(original["exposures"]))
        self.assertGreater(len(answers["rows"]), 80)
        expected = {(row["session"], row["seq"]) for row in original["notes"]}
        self.assertEqual(expected, {(row["key"]["session"], row["key"]["seq"])
                                    for row in answers["rows"]})
        self.assertEqual([answers["rows"][0]["key"]["slot"]], answers["conflicts"])
        for case in ("omit", "duplicate", "alias", "change", "result"):
            changed = deepcopy(answers)
            first, second = changed["rows"][:2]
            if case == "omit":
                changed["rows"].pop()
            if case == "duplicate":
                changed["rows"][-1] = first
            if case == "alias":
                second["mark"]["proof_refs"] = first["mark"]["proof_refs"]
            if case == "change":
                first["mark"]["judgment"] = "correct"
            if case == "result":
                first["paper"]["elapsed_ms"] = 500
            with self.assertRaises(Rejected):
                validate_stage(c._records, "answers", changed)
        outcome = _reveal(c, office, s, desk, answers, proofs, check=self)
        self.assertEqual(c.sequence[-3:], ("answers", "timing", "timing_lock"))
        self.assertEqual(processor(c._records), "timeProcessor")
        self.assertIn("blind", outcome["timing"]["missing"])
        self.assertEqual(39, outcome["timing"]["paired"])
        self.assertTrue(proofs.reads)
        self.assertEqual(c._records.original("answers"), answers)
