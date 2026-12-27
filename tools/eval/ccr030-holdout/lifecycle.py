"""Single-batch coordinator. Stop is out of band and takes priority over the writer."""
from __future__ import annotations
import threading
from contextlib import contextmanager

from authority import STAGES
from contracts import check, digest
from store import Vault

# Fixed publication kinds for the persistent part of each stage.
TYPES = {"admit": {"S"}, "lock": {"A","B"}, "align":{"L"}, "resolve":{"C"},
         "freeze":{"G","M","P","F"}, "observe":{"observations","tracks"},
         "score":{"verdict"}, "answer":{"answers"}, "blind-check":{"answers"},
         "unblind":{"timing"}, "reconcile":{"verdict"}, "report":{"verdict"}}


PARENTS = {"S":"", "A":"S", "B":"S", "L":"SAB", "C":"L", "G":"SLC", "M":"SG", "P":"M",
           "F":"SABLCGMP", "observations":"F", "tracks":"F",
           "score":["observations","tracks","G","M"],
           "X":["score","P"], "Y":["score","P"], "blind-check":"XY",
           "timing":["blind-check","P"],
           "reconcile":["score","timing","tracks"], "report":["reconcile"]}
VISIBLE = {"admit":{"S"}, "lock":set(), "align":set("AB"), "resolve":set(),
           "freeze":set("SABLCGMPF"), "observe":set(),
           "score":{"S","observations","tracks","G","M"},
           "unblind":{"X","Y","blind-check","P"}, "reconcile":set(PARENTS)-{"report"},
           "report":{"reconcile"}}


class Batch:
    """A trusted stage adapter supplies validators and dependencies, never the renderer."""
    def __init__(self, registry, run):
        self.registry = registry
        self.epoch = registry.epoch
        self.stage = STAGES[0]
        registry.claim()
        self.__token = object()
        self.vault = Vault(registry.batch, run, self.__token)
        self._writer = threading.RLock()
        self._clean = threading.RLock()
        self._stopped_at = None
        self._closed_at = None
        self._signatures = set()
        self._commit = {}
        self._scopes = {}
        self._approval = None
        self.interrupted = False
        self.invalidated = False

    def _guard(self, subject, action, scope):
        try:
            scopes = scope if type(scope) is tuple else (scope,)
            check(scopes and len({x.group for x in scopes}) == len(scopes), "DENIED")
            for x in scopes:
                role = self.registry.verify(subject,action,x,self.stage,self.epoch)
            return role
        except ValueError:
            if self.registry.interrupt.is_set():
                self._halt()
            raise

    def pickup(self, subject, scope, handoff):
        with self.session(subject,"admit",scope):
            return self.vault.pickup(handoff,self.__token)

    def read(self, subject, action, scope, slot):
        with self.session(subject,action,scope) as guard:
            check(slot in VISIBLE.get(action,()) and slot in self._commit and
                  self._scopes[slot] == scope, "DENIED")
            return self.vault.read(self._commit[slot].id,guard,self.__token)

    @contextmanager
    def session(self, subject, action, scope, shut=lambda:None, period=.25):
        """Deliver a cancellable session. The independent observer never takes _writer."""
        check(0 < period <= 1)
        with self._writer:
            self._guard(subject,action,scope)
            done = threading.Event()

            def guard():
                check(not done.is_set(),"DENIED")
                return self._guard(subject,action,scope)

            def watch():
                while not done.wait(period):
                    try:
                        self._guard(subject,action,scope)
                    except (ValueError,OSError):
                        self._halt()
                        shut()
                        return
            thread = threading.Thread(target=watch,daemon=True)
            thread.start()
            try:
                yield guard
                guard()
            finally:
                done.set()
                thread.join(timeout=period+.1)

    def commit(self, subject, action, scope, name, data, kind, parents, validate):
        with self.session(subject,action,scope) as guard:
            role = guard()
            check(kind in TYPES.get(action,()) and (action != "lock" or kind == role), "DENIED")
            slot = (role if action == "answer" else
                    action if kind in ("answers","verdict") else kind)
            check(all(k == slot or rec.id != name for k, rec in self._commit.items()), "CONFLICT")
            if slot in self._commit:
                check(self._commit[slot].id == name and self._scopes[slot] == scope, "CONFLICT")
            check(all(k in self._commit for k in PARENTS[slot]), "INCOMPLETE")
            check(parents == [self._commit[k].id for k in PARENTS[slot]], "CONFLICT")
            if slot != "S":
                check(self._scopes["S"] == scope, "DENIED")
            rec = self.vault.publish(name,data,kind,parents,self.epoch,guard,validate,self.__token)
            with self._clean:
                guard()
                self._commit[slot] = rec
                self._scopes[slot] = scope
            return rec

    def advance(self, subject, action, scope, receipt):
        """Transition only on the controller's last accepted receipt for this action."""
        next_action = dict(registered="admit",admitted="lock",labels_locked="resolve",
                           gold_locked="freeze",approved_run="observe",observed="score",
                           product_quality_locked="answer",timing_collected="blind-check",
                           answers_locked="unblind",timing_unblinded="report")
        with self._writer:
            role = self._guard(subject,action,scope)
            required = dict(admit=["S"],lock=["A","B"],resolve=["C"],freeze=["F"],
                            observe=["observations","tracks"],score=["score"],answer=["X","Y"],
                            **{"blind-check":["blind-check"]},unblind=["timing"],report=["report"])
            check(next_action.get(self.stage) == action, "CONFLICT")
            keys = required[action]
            check(all(k in self._commit for k in keys), "INCOMPLETE")
            slot = role if action in ("answer","lock") else keys[-1]
            check(receipt == self._commit[slot] and self._scopes[slot] == scope and
                  receipt in self.vault.inventory(), "CONFLICT")
            with self._clean:
                self._guard(subject,action,scope)
                self.stage = STAGES[STAGES.index(self.stage)+1]
                if self.stage == "reviewed":
                    self._halt(normal=True)

    def approve_synthetic(self, freeze_receipt):
        # A simulation receipt cannot approve a holdout lane.
        with self._writer:
            check(self.registry.lane == "synthetic" and self.stage == "frozen" and
                  not self.registry.interrupt.is_set() and freeze_receipt and
                  self._commit.get("F") == freeze_receipt and
                  freeze_receipt in self.vault.inventory(),"DENIED")
            with self._clean:
                try:
                    self.registry.time()
                    check(not self.registry.interrupt.is_set() and
                          self.registry.epoch == self.epoch,"DENIED")
                except ValueError:
                    self._halt()
                    raise
                self._approval = digest(vars(freeze_receipt))
                self.stage = "approved_run"

    def _halt(self, normal=False):
        self.registry.interrupt.set()
        self.vault.retired = True
        if not normal:
            self.invalidated = True
        with self._clean:
            if self._stopped_at is None:
                try:
                    now = self.registry.time()
                except ValueError:
                    now = self.registry.start
                self._stopped_at = min(now,self.registry.expires)
                self.stage = "cleanup_only"

    def stop(self, subject):
        self.registry.stop(subject)
        self._halt()

    def recover(self):
        self.interrupted = True
        self._halt()
        with self._writer:
            tips = [digest(vars(r)) for r in self._commit.values()]
            return len(self.vault.recover_index(tips,self.__token))

    def dispose(self, subject):
        role = self.registry.role(subject)
        check(role in ("D","V"),"DENIED")
        with self._writer, self._clean:
            check(self.stage in ("cleanup_only","cleanup_overdue"),"DENIED")
            now = self.registry.time()
            if now > self._stopped_at + 86400000:
                self.stage = "cleanup_overdue"
            self._signatures.add(role)
            if self._signatures == {"D","V"} and self._closed_at is None:
                self.vault.purge(self.__token)
                self._closed_at = now
                if self.stage != "cleanup_overdue":
                    self.stage = "closed"
            return self.stage
