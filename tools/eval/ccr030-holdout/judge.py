"""Trusted one-use scoring controller for synthetic slots. No renderer gets the rubric."""
from copy import deepcopy
import secrets
from random import SystemRandom

from contracts import check, code, natural, fields
from schedule import validate_plan


def blind_id():
    return secrets.token_hex(16)


class Judge:
    def __init__(self, m, p, calibration, rubric):
        validate_plan(m, p, calibration)
        self._queue = []
        for pair in p["pairs"]:
            first = pair["first"]
            for slot, arm in zip(pair["slots"], [first, "candidate" if first == "baseline"
                                                 else "baseline"], strict=True):
                self._queue.append(dict(slot=slot, arm=arm, reader=pair[arm+"_reader"],
                                        pair=pair["pair"], cap_ms=pair["cap_ms"],
                                        target=pair["target"]))
        self._keys = {}
        for target, entry in calibration.items():
            ref = entry["rubric_ref"]
            self._keys[target] = code(rubric[ref])
        check(set(rubric) == {v["rubric_ref"] for v in calibration.values()})
        self._rows = []
        self._attempts = {}
        self._active = None
        self._sealed = False
        self._blinded = None
        self.rejected = 0

    def open(self, slot, reader):
        check(not self._active and len(self._rows) < len(self._queue), "CONFLICT")
        plan = self._queue[len(self._rows)]
        check(natural(slot, 1) == plan["slot"] and reader == plan["reader"], "DENIED")
        self._active = dict(session=blind_id(), plan=plan, last=0, wrong=0, exposed=False)
        return self._active["session"]

    def event(self, reader, item):
        """Private pipe only. Times are sampled by the host, never supplied by a participant."""
        try:
            return self._event(reader, item)
        except ValueError:
            self.rejected += 1
            raise

    def _event(self, reader, item):
        fields(item, "session seq elapsed_ms action answer")
        a = self._active
        check(a and item["session"] == a["session"] and reader == a["plan"]["reader"], "DENIED")
        plan = a["plan"]
        ms = natural(item["elapsed_ms"])
        action = item["action"]
        check(natural(item["seq"],1) == a["wrong"]+1 and ms >= a["last"], "CONFLICT")
        check(action in ("submit","finish","interrupt","expire"))
        if action == "submit":
            code(item["answer"])
        else:
            check(item["answer"] is None)
        cap = plan["cap_ms"]
        if action == "expire":
            check(ms > cap)
        correct = False
        if action == "interrupt":
            status, elapsed = "interrupted", None
        elif ms > cap:
            status, elapsed = "timeout", cap
        elif action == "finish":
            status, elapsed = ("incorrect",cap) if a["wrong"] else ("omitted",None)
        else:
            correct = self._keys[plan["target"]] == item["answer"]
            status, elapsed = ("correct", ms) if correct else ("retry", ms)
        a["last"] = ms
        self._attempts[blind_id()] = dict(slot=plan["slot"], answer=item["answer"],
                                          target=plan["target"], correct=correct,
                                          action=action, elapsed_ms=ms, seq=item["seq"],
                                          review=(action=="submit" and ms<=cap))
        if status=="retry":
            a["wrong"]+=1
            return "continue"
        self._rows.append(dict(**plan, status=status, elapsed_ms=elapsed,
                               wrong_attempts=a["wrong"], blind_ok=not a["exposed"]))
        self._active = None
        return "complete"

    def expose(self):
        check(self._active is not None)
        self._active["exposed"] = True

    def locked(self, reader):
        check(len(self._rows) == 80 and reader in ("X","Y"))
        return {k: deepcopy(v) for k,v in self._attempts.items()
                if self._rows[v["slot"]-1]["reader"] == reader}

    def papers(self):
        check(len(self._rows)==80 and not self._sealed)
        if self._blinded is None:
            self._blinded = [dict(id=k, target=v["target"], answer=v["answer"])
                             for k,v in self._attempts.items() if v["review"]]
            SystemRandom().shuffle(self._blinded)
        return deepcopy(self._blinded)

    def lock(self, marks):
        check(self._blinded is not None and not self._sealed and type(marks) is dict)
        check(set(marks)=={r["id"] for r in self._blinded})
        check(all(type(v) is bool or v is None for v in marks.values()))
        for k, mark in marks.items():
            item = self._attempts[k]
            if mark is not item["correct"]:
                self._rows[item["slot"]-1]["blind_ok"]=False
        self._sealed=True

    def reveal(self):
        check(self._sealed,"DENIED")
        return deepcopy(self._rows)
