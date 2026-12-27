"""Single-run W controller composition. Loaded by launcher only after its preflight.

All entry points here belong to the isolated trusted host. No argv, path,
process mode, roster or desktop-controlled dispatch table is accepted.
"""
from contextlib import contextmanager

from alignment_ui import Work
from authority import Authority
from cleanup import retire
from controller import Controller
from first_score import ObservationRun, Review, digest
from gold import build
from handoff import Handoff, Rpc
from journal import Journal
from ledger import admit
from permits import _QUALIFY
from release import Release
from stages import POLICY
from stop import Stop
from views import BallotBatch, IntakeBatch
from wire import Rejected, decode, ident, require, sha


def _ack(peer):
    return dict(status="OK", receipt=peer.entry.request, next=None)


def attach(witness, scope, build_ref, *, protection, emergency, material):
    """Both private connections come from separate management launchers."""
    require(type(witness._transport) is Rpc and callable(material), "DENIED")
    guard = Stop(witness, Rpc(protection, emergency))
    try:
        rights = Authority(witness, scope=scope, tool_ref=build_ref, stop=guard.stop)
        guard.check()
        approval = admit(rights)
        control = Controller(rights, Journal(witness), guard)
        Release(control, material)
        return Run(control, approval)
    except Exception:
        guard.stop("registration")
        raise Rejected("DENIED") from None


class Run:
    """Controller-local object. Desks receive only their own projections/acks."""
    def __init__(self, c, approval):
        from approvals import digest as check_digest
        require(type(c) is Controller and not c.sequence and c._records.release
                and not hasattr(c._records, "_managed"))
        c.active()
        self.c, self.plan = c, check_digest(approval)
        self._started, self._output = {}, {}
        from cleanup import arm
        arm(c.w, c.authority._registration()[0])
        self._staged = None
        self._records = c._records
        self._records._managed = self

    @contextmanager
    def action(self, entry, kind, *, group, columns, target):
        """One non-transfer action, with an authenticated peer through the last ack."""
        try:
            require(entry.kind is None)
            with Handoff.take(entry, self.c.close) as peer:
                self.c.active()
                policy = _QUALIFY[kind][:2] if kind in _QUALIFY else POLICY[kind]
                permit = self.c.authority.authorize(peer, *policy, group, columns,
                                                    kind=kind, object_ref=ident(target))
                peer.receive()
                yield peer, permit
                self.c.active()
                self.c.authority.reauthorize(peer, permit)
                peer.reply(_ack(peer))
        except Exception:
            self.c.close("action")
            raise Rejected("DENIED") from None

    def stage(self, kind, value, *, chunk=None):
        """Controller memory only. No private aggregate passes through an operator."""
        from parts import pack
        self._records.check_next(kind)
        self.verify(kind, value)
        require(self._staged is None and self.c._pending is None, "CONFLICT")
        domain = self.c.w.domain
        parts = pack(kind, value, batch=domain["batch"], run=domain["run"], epoch=domain["epoch"],
                     parents=self._records.parents(kind), chunk=chunk)
        self._staged = kind, parts
        return tuple((len(raw), sha(raw)) for raw in parts)

    def take(self, root, ordinal):
        self.c.active()
        require(self._staged is not None, "INCOMPLETE")
        kind, parts = self._staged
        require(root.kind == kind and len(parts) == root.parts+1 and root.checksum == sha(parts[0])
                and root.total == sum(map(len, parts)), "CONFLICT")
        raw = parts[ordinal]
        if ordinal == root.parts:
            self._staged = None
        return raw

    def submit(self, entry, *, group, columns, target):
        with Handoff.take(entry, self.c.close) as peer:
            self.c.active()
            require(entry.kind is None and self._staged is not None, "DENIED")
            kind = self._staged[0]
            permit = self.c.authority.authorize(peer, *POLICY[kind], group, columns,
                                                kind=kind, object_ref=ident(target))
            return self.c.submit(peer, permit)

    def begin(self, peer, permit, *, selections=None, links=(), judge_ref=None):
        """Start an in-memory task only at its approved original prefix."""
        kind = permit.kind
        self.c.active()
        self.c.authority.reauthorize(peer, permit)
        self._records.check_next(kind)
        require(kind not in self._started and self.c._pending is None, "CONFLICT")
        if kind == "S":
            job = IntakeBatch(self.c, peer, permit, selections, links=links)
        elif kind in ("A","B"):
            job = BallotBatch(self.c, peer, permit)
        elif kind in ("L","C","P"):
            job = Work(self.c, peer, permit, judge_ref=judge_ref)
        elif kind == "observations":
            job = ObservationRun(self.c, peer, permit, self._records.release)
        elif kind == "tracks":
            job = Review.open(self.c, peer, permit)
        elif kind == "answers":
            from papers import Papers
            job = Papers(self.c)
        else:
            raise Rejected("DENIED")
        self._started[kind] = job
        return job

    def page(self, peer, permit, exchange):
        """exchange runs in the trusted host's supervised, single-page adapter."""
        try:
            kind = permit.kind
            require(kind in ("S","A","B","L","C","P","answers"))
            self._records.check_next(kind)
            job = self._started[kind]
            card = job.open(peer, permit)
            self.c.authority.reauthorize(peer, permit)
            message = exchange(card)
            self.c.authority.reauthorize(peer, permit)
            job.submit(peer, message)
            self.c.active()
            return True  # Explicit desk ack, never a stage receipt.
        except Exception:
            self.c.close("desk")
            raise Rejected("DENIED") from None

    def lock(self, peer, permit):
        kind = permit.kind
        self.c.active()
        self._records.check_next(kind)
        self.c.authority.reauthorize(peer, permit)
        require(kind in ("S","A","B","L","C","P","answers") and kind not in self._output)
        result = self._started[kind].lock(peer, permit)
        if kind == "P":
            self._calibration = digest(list(result[:2]))
        self._output[kind] = digest(result[2] if kind=="P" else result)
        self.c.authority.reauthorize(peer, permit)
        return result

    def derive(self, peer, permit):
        self._records.check_next("G")
        require(permit.kind=="G" and permit.role=="Q" and "G" not in self._output)
        source = lambda k: self.c.original(peer, permit, k)
        g, m = build(source("S"), {k:source(k) for k in "ABLC"})
        self._output.update(G=digest(g), M=digest(m))
        return g, m

    def verify(self, kind, payload):
        self.c.active()
        if kind == "F":
            raw = self._records.release._material()
            ctx = decode(raw)
            require(sha(raw) == payload["context_sha256"] and
                    self._calibration == digest([ctx["items"], ctx["reasons"]]), "CONFLICT")
        if kind in ("S","A","B","L","C","G","M","P"):
            require(self._output.get(kind) == digest(payload), "CONFLICT")

    @contextmanager
    def slot(self, entry):
        """Slots.open consumes the request. Only the terminal may acknowledge it."""
        require(entry.kind is None and entry.action == "answer" and
                entry.role in ("X","Y") and hasattr(self._records, "_timed"), "DENIED")
        self._records.check_next("timing_collected")
        with Handoff.take(entry, self.c.close) as peer:
            self.c.active()
            yield peer
            require(self._records._timed._previous is peer, "INCOMPLETE")
            self.c.active()

    def timed(self, issue):
        from slots import Slots
        self.c.active()
        self._records.check_next("timing_collected")
        return Slots(self.c, issue)

    def stop(self, reason):
        self.c.close(reason)

    def exit(self):
        require(self.c.guard.wait() and self.c.guard.snapshot()["confirmed"], "INCOMPLETE")
        return retire(self._records.journal)
