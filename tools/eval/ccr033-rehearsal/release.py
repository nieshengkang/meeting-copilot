"""Separate freeze, observation and timing gates, all derived from the same actual F."""
from algorithms import BLOCKS
from budget import check_release
from freeze import scope
from stages import ORDER
from wire import decode, encode, fields, ident, integer, require, sha


class Release:
    def __init__(self, controller, read_context):
        self.c, self._material = controller, read_context
        self._locked = {}
        require(controller._records.release is None, "CONFLICT")
        controller._records.release = self

    def check_safety(self, result):
        """Only the sealed processor sees scores. Metric misses remain countable."""
        try:
            for key in ("quality", "tracks"):
                section = result[key]
                hard = fields(section["hard"], list(BLOCKS))
                for row in hard.values():
                    require(integer(row["errors"]) == 0, "DENIED")
                failures = section["failures"]
                require(type(failures) is list and
                        not set(failures).intersection((*BLOCKS, "write")) and
                        not any(f.startswith("security_") for f in failures), "DENIED")
        except Exception:
            self.c.close("safety")
            raise

    def prepare(self, peer, permit):
        """For V's sealed verifier only. Confirmation and recognition are separate."""
        c, kind = self.c, permit.kind
        require(kind in ("F", "start_quality", "start_timing"))
        require(len(c.sequence) == ORDER.index(kind), "CONFLICT")
        raw = self._material()
        frozen, ctx, slots, grants = scope(c, raw, peer, permit)
        budget = fields(ctx["budget"], "turnover_ms review_ms quality_ms")
        overhead = integer(budget["turnover_ms"], 1) + integer(budget["review_ms"], 1)
        stage = "A19" if kind == "start_timing" else "A17"
        if stage == "A17":
            overhead += integer(budget["quality_ms"], 1)
        parents = c.parents(kind, ticket=True)
        deadline = c._records.cutoff(frozen["expires"])
        ready = None
        if kind != "F":
            records = c._records
            deadline = min(deadline, records.at("F").approval.expires)
            require(encode(records.original("F")) == encode(frozen), "CONFLICT")
            if stage == "A19":
                quality = records.original("start_quality")
                require(quality["parents"] == records.parents("start_quality", ticket=True)
                        and quality["stage"] == "A17", "CONFLICT")
                self.check_safety(records.original("quality_lock")["result"])
            preflight = dict(stage=stage, **c.w.domain, parents=parents,
                             material=frozen["context_sha256"], scope=permit.scope)
            ready = c.w.call("current", purpose="release", preflight=preflight)
            fields(ready, "scope_ref clearance_ref blind_ref expires")
            require(ready["scope_ref"] == sha(encode(preflight)) and
                    ident(ready["clearance_ref"]) and ready["blind_ref"] == ctx["blind_ref"])
            deadline = min(deadline, integer(ready["expires"]))
        require(self._material() == raw, "CONFLICT")
        c.authority.reauthorize(peer, permit)
        cost = check_release(stage, c.w.now(), not_before=0, deadlines=[deadline,permit.expires],
                             caps_ms=[row["cap_ms"] for row in slots], overhead_ms=overhead)
        if kind == "F":
            value = frozen
        else:
            value = dict(**preflight, ready_ref=sha(encode(ready)), expires=deadline, budget_ms=cost)
        return value, cost, grants

    def validate(self, peer, permit, submitted, *, approval=None):
        expected, budget, grants = self.prepare(peer, permit)
        require(encode(expected) == encode(submitted), "CONFLICT")
        if approval:
            require(approval.request["scope_ref"] == permit.scope and
                    approval.request["kind"] == permit.kind, "DENIED")
            self.c.w.now().check(approval.ticket["valid_from"],
                                 min(expected["expires"], approval.expires), budget)
        if permit.kind != "F":
            self._locked[permit.kind] = (encode(expected), tuple(encode(g) for g in grants))
        return budget

    def check(self, stage, *, remaining_ms, slot=None):
        """Before every actual dispatch. An unrecognized preparation is useless."""
        require(stage in ("A17","A19"))
        c = self.c
        c.active()
        kind = "start_quality" if stage == "A17" else "start_timing"
        require(len(c.sequence) == ORDER.index(kind) + 1 and kind in self._locked)
        raw, grants = self._locked[kind]
        stored = c._records.original(kind)
        require(encode(stored) == raw)
        preflight = {k:v for k,v in stored.items() if k not in ("expires","budget_ms","ready_ref")}
        ready = c.w.call("current", purpose="release", preflight=preflight)
        require(sha(encode(ready)) == stored["ready_ref"])
        require(sha(self._material()) == stored["material"])
        require((stage == "A19") == (slot is not None))
        remaining = integer(remaining_ms, 1)
        if slot is not None:
            require(integer(slot, 1) <= len(grants))
            grant = decode(grants[slot-1])
            actual = c.w.call("current", purpose="timing_scope", slot=grant["slot"])
            require(encode(actual) == grants[slot-1], "DENIED")
            timing = c._records.original("P")
            bound = sum(pair["cap_ms"] for pair in timing["pairs"] for n in pair["slots"] if n >= slot)
            require(remaining >= bound)
        else:
            timing = c._records.original("P")
            require(remaining >= sum(2 * pair["cap_ms"] for pair in timing["pairs"]))
        receipt = c._records.at(kind)
        c.active()
        c.w.now().check(0, min(stored["expires"], receipt.approval.expires, c._records.cutoff(stored["expires"])), remaining)
        return receipt.receipt
