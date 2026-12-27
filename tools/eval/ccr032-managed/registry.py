"""Controller-only authorization. A permission is not an approval ticket.

The engineering root is pinned by the constructor. Scope comes from a privileged
reader, never from an operator. A real or rehearsal registration is refused.
"""
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from threading import Lock
from zoneinfo import ZoneInfo

from win_identity import ROLES
from wire import Rejected, encode, fields as shape, ident, integer, require, sha


# A11 grants a ceiling only. Stop and cleanup have a separate, non-reading path.
ALLOWED = {
    "A07": {"preflight": "D"}, "A08": {"preflight": "D"},
    "A09": {"preflight": "D"}, "A10": {"preflight": "D"},
    "A12": {"preflight": "DV"}, "A13": {"admit": "D"},
    "A14": {"lock": "AB"}, "A15": {"align": "Q", "resolve": "C"},
    "A16": {"freeze": "QV"}, "A17": {"observe": "DQV"},
    "A18": {"lock": "Q"}, "A19": {"answer": "XY"},
    "A20": {"blind-check": "Q", "reconcile": "V"},
    # Reporting only produces a restricted view. Chief sign-off is external.
    "A21": {"reconcile": "V", "report": "V"},
}
ROOT = ("batch run purpose device_ref tool_ref mode root_ref zone first_access "
        "expires retention epoch status approver_refs")
GRANT = ("grant_ref batch stage subject_ref group_set source_set copy_version purpose "
         "fields actions device_ref not_before expires epoch status audiences")


@dataclass(frozen=True, slots=True)
class Permit:
    role: str
    stage: str
    action: str
    group: str | tuple[str, ...]
    batch: str
    run: str
    epoch: int
    subject_ref: str
    device_ref: str
    copy_version: str
    expires: int
    audience: str
    fields: frozenset
    sources: frozenset
    scope: str


def names(values):
    require(type(values) in (list, tuple, set, frozenset) and values)
    result = frozenset(ident(v) for v in values)
    require(len(result) == len(values))
    return result


def _cutoff(root):
    tz = timezone.utc if root["zone"] == "UTC" else ZoneInfo(root["zone"])
    first = datetime.fromtimestamp(integer(root["first_access"]) / 1000, tz)
    day = first.date() + timedelta(days=30)
    midnight = datetime.combine(day, datetime.min.time(), tzinfo=tz)
    return min(integer(root["expires"]), integer(root["retention"]),
               int(midnight.timestamp() * 1000))


class Registry:
    """One fixed run. Unavailable, stopped or rolled-back roots cannot revive."""

    def __init__(self, read, clock):
        self._read, self._clock = read, clock
        self._lock, self._spent = Lock(), set()
        self._pinned, self._last, self._lost = None, -1, False
        self._state()

    def _state(self):
        with self._lock:
            try:
                require(not self._lost)
                data = shape(deepcopy(self._read()), "root roles groups grants")
                root = shape(data["root"], ROOT)
                require(root["mode"] == "engineering" and root["status"] == "active")
                for key in ("batch", "run", "purpose", "device_ref", "tool_ref", "root_ref"):
                    ident(root[key])
                integer(root["epoch"], 1)
                require(len(names(root["approver_refs"])) >= 2)
                roles = shape(data["roles"], ROLES)
                require(len(names(list(roles.values()))) == len(ROLES))
                require(type(data["groups"]) is dict and type(data["grants"]) is list)
                pin = sha(encode(dict(root=root, roles=roles, groups=data["groups"])))
                require(self._pinned in (None, pin))
                self._pinned = pin
                now, end = integer(self._clock()), _cutoff(root)
                require(self._last <= now and root["first_access"] <= now < end)
                self._last = now
                return data, now, end
            except Exception:
                self._lost = True
                raise Rejected("DENIED") from None

    def current(self):
        root = self._state()[0]["root"]
        return root["batch"], root["run"], root["epoch"], root["device_ref"]

    def check_approver(self, subject):
        data = self._state()[0]
        require(ident(subject) in data["root"]["approver_refs"] and
                subject not in data["roles"].values(), "DENIED")
        return True

    def check_roster(self, roles, group_sources, *, permit=None):
        """A16: the role map and per-group source IDs come from protected enrollment."""
        data = self._state()[0]
        require(type(group_sources) is dict and group_sources, "DENIED")
        if permit is None:
            require(roles == data["roles"], "DENIED")
        else:
            self.reauthorize(permit)
            keys = (permit.group,) if type(permit.group) is str else permit.group
            require(set(keys) == group_sources.keys(), "DENIED")
        for group, row in group_sources.items():
            enrolled = data["groups"].get(ident(group))
            require(enrolled and names(enrolled["sources"]) == names(row["sources"]) and
                    enrolled["copy_version"] == row["copy_version"], "DENIED")

    def claim(self, request, handoff):
        with self._lock:
            keys = {("request", ident(request)), ("handoff", ident(handoff))}
            require(not self._lost and not self._spent.intersection(keys), "DENIED")
            self._spent.update(keys)

    def authorize(self, role, stage, action, group, fields, *, audience=None):
        try:
            data, now, end = self._state()
            def check_group(name):
                return self._one(data, now, end, role, stage, action, name, fields, audience)
            if type(group) is str:
                return check_group(group)
            # A full-batch lock has one principal, but every constituent group
            # needs a separate source intersection from the SAME registry read.
            require(type(group) is tuple and len(group) > 1)
            ordered = tuple(sorted(names(group)))
            # Index this one current read, retaining the original grant order.
            # A recheck must not turn into a full group-by-grant cross product
            # for every single record of an 80-slot batch.
            by_group = {g: [] for g in ordered}
            for row in data["grants"]:
                shape(row, GRANT)
                if row["subject_ref"] != data["roles"][role] or row["stage"] != stage:
                    continue
                for name in names(row["group_set"]):
                    if name in by_group:
                        by_group[name].append(row)
            approvals = [self._one(dict(data, grants=by_group[g]), now, end, role, stage,
                                   action, g, fields, audience) for g in ordered]
            versions = {p.group: p.copy_version for p in approvals}
            scope = sha(encode({p.group: p.scope for p in approvals}))
            return replace(approvals[0], group=ordered, copy_version=sha(encode(versions)),
                           sources=frozenset().union(*(p.sources for p in approvals)),
                           expires=min(p.expires for p in approvals), scope=scope)
        except Exception:
            # No distinction between missing objects, malformed records and denied grants.
            raise Rejected("DENIED") from None

    def _one(self, data, now, end, role, stage, action, group, fields, audience):
        root = data["root"]
        require(role in ROLES and role in ALLOWED[stage][action])
        subject = data["roles"][role]
        selected = names(fields)
        audience = role if audience is None else ident(audience)
        if stage in ("A07", "A08", "A09", "A10", "A12"):
            require(selected <= {"count", "version", "proof", "inventory"})
        group_row = shape(data["groups"][ident(group)], "sources copy_version")
        sources = names(group_row["sources"])
        version = ident(group_row["copy_version"])
        grants, covered = [], set()
        for row in data["grants"]:
            shape(row, GRANT)
            if (row["subject_ref"] != subject or row["stage"] != stage or
                    group not in names(row["group_set"]) or action not in names(row["actions"])):
                continue
            scope = names(row["source_set"]) & sources
            if not scope:
                continue
            # No union of two partial grants or cherry-picking overlapping grants.
            require(not covered.intersection(scope))
            require(all(row[k] == root[k] for k in ("batch", "purpose", "device_ref")))
            require(row["copy_version"] == version and row["status"] == "active")
            require(integer(row["epoch"], 1) == root["epoch"])
            require(selected <= names(row["fields"]) and audience in names(row["audiences"]))
            require(integer(row["not_before"]) <= now < integer(row["expires"]))
            end = min(end, row["expires"])
            grants.append(row)
            covered.update(scope)
        require(covered == sources)
        for grant in grants:
            ident(grant["grant_ref"])
        # Even a single reference may be reused with a different principal or
        # narrower field list. Bind to exact material and the requested cut.
        scope_hash = sha(encode(dict(root=self._pinned, group=group, grants=grants,
                                     role=role, subject=subject, stage=stage,
                                     fields=sorted(selected), action=action, audience=audience)))
        return Permit(role, stage, action, group, root["batch"], root["run"], root["epoch"],
                      subject, root["device_ref"], version, end, audience,
                      selected, sources, scope_hash)

    def reauthorize(self, permit):
        require(type(permit) is Permit, "DENIED")
        fresh = self.authorize(permit.role, permit.stage, permit.action, permit.group,
                               permit.fields, audience=permit.audience)
        require(fresh == permit, "DENIED")
        return fresh
