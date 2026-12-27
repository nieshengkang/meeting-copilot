"""Intersection of operator grants from one pinned, externally witnessed W snapshot."""
from dataclasses import dataclass

from stages import POLICY
from wire import encode, fields, ident, integer, require, sha

ROLES = "DABCXYQV"
GRANT = ("grant_ref batch stage subject_ref group_set source_set copy_version purpose "
         "fields actions device_ref not_before expires epoch status audiences")
# Operator rights include side records. Only the narrower set in approvals.py
# can present the corresponding object for recognition.
OPERATORS = {
    "S": "D", "A": "A", "B": "B", "L": "Q", "C": "C",
    "G": "Q", "M": "Q", "P": "QV", "F": "DQV",
    "start_quality": "DQV", "observations": "DQV",
    "tracks": "Q", "quality_lock": "Q",
    "start_timing": "DV", "timing_collected": "XYV",
    "answers": "Q", "timing": "V", "timing_lock": "V",
    "review_lock": "V", "verdict": "V",
}
_PREFLIGHT = {"A07": "D", "A08": "D", "A09": "D", "A10": "D", "A12": "DV"}
# Independent pilot sheets. Never generate an A18 or A20 receipt for these.
_QUALIFY = {"qualify_quality": ("A18", "lock", "Q"),
            "qualify_blind": ("A20", "blind-check", "Q"),
            "qualify_truth": ("A20", "reconcile", "V")}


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
    kind: str
    object_ref: str | None
    connection: str

    @property
    def groups(self):
        return (self.group,) if type(self.group) is str else self.group


def names(values):
    require(type(values) in (tuple, list, set, frozenset) and values)
    result = frozenset(ident(x) for x in values)
    require(len(result) == len(values))
    return result


def intent(data, role, stage, action, group, columns, audience, kind, object_ref, *, drill=None):
    subject = data["roles"][ident(role)]
    selected = names(columns)
    require(type(group) is str or (type(group) is tuple and len(group) > 1))
    groups = sorted(names([group] if type(group) is str else group))
    require(data["groups"].keys() >= set(groups))
    if action == "preflight":
        require(kind in (None, "preflight") and role in _PREFLIGHT[stage])
        require(selected <= {"count", "version", "proof", "inventory"})
        kind = "preflight"
    elif data["plan"]["profile"] == "qualification":
        expected_stage, expected_action, operator = _QUALIFY[ident(kind)]
        require((stage, action, role) == (expected_stage, expected_action, operator))
    else:
        candidates = [k for k in POLICY if POLICY[k] == (stage, action) and role in OPERATORS[k]]
        if kind is None:
            require(len(candidates) == 1)
            kind = candidates[0]
        prefix = data["plan"]["prefix"]
        require(ident(kind) in candidates)
        if kind not in prefix:
            require(data["plan"]["scope"] == "05.3" and data["plan"]["profile"] == "pilot")
            require((drill=="disconnect" and len(prefix)==14 and kind=="timing_collected"
                     and role in ("X","Y") and selected=={"prompt","source"}) or
                    (drill=="wrong_signature" and len(prefix)==19 and kind=="verdict"
                     and role=="V" and selected=={"count","proof"}) or
                    (drill=="wrong_ticket" and role=="V" and
                     (len(prefix),kind) in ((9,"start_quality"),(13,"start_timing"))))
    if role in ("X", "Y") or object_ref is not None:
        ident(object_ref)
    return dict(object_ref=object_ref, subject_ref=subject, role=role, stage=stage, action=action, kind=kind,
                groups=groups, fields=sorted(selected),
                audience=role if audience is None else ident(audience))


def intersection(data, query, grants, now, end, pin, connection):
    """The authority returns only the grants for the requested principal and action.

    The source mask is evaluated independently for every group. In particular,
    equal unions of sources across different groups do not imply equal rights.
    """
    root = data["root"]
    selected = names(query["fields"])
    covered = {g: set() for g in query["groups"]}
    versions = {g: data["groups"][g]["copy_version"] for g in covered}
    sources = {g: names(data["groups"][g]["sources"]) for g in covered}
    seen = set()
    for row in grants:
        fields(row, GRANT)
        require(ident(row["grant_ref"]) not in seen)
        seen.add(row["grant_ref"])
        require(row["status"] == "active" and integer(row["epoch"], 1) == root["epoch"])
        require(all(row[k] == root[k] for k in ("batch", "purpose", "device_ref")))
        require(all(row[k] == query[k] for k in ("subject_ref", "stage")))
        require(query["action"] in names(row["actions"]) and selected <= names(row["fields"]))
        require(query["audience"] in names(row["audiences"]))
        now.check(row["not_before"], row["expires"])
        end = min(end, row["expires"])
        matched = False
        source_mask = names(row["source_set"])
        for group in names(row["group_set"]) & covered.keys():
            subset = source_mask & sources[group]
            if subset:
                require(row["copy_version"] == versions[group])
                require(covered[group].isdisjoint(subset))
                covered[group].update(subset)
                matched = True
        require(matched)
    require(covered == sources)
    now.check(root["first_access"], end)
    # Bind exact grant material, including unused fields, to the requested cut.
    scope = sha(encode(dict(pin=pin, request=query, grants=grants)))
    single = len(covered) == 1
    group = query["groups"][0] if single else tuple(query["groups"])
    copy_version = versions[group] if single else sha(encode(versions))
    return Permit(query["role"], query["stage"], query["action"], group,
                  root["batch"], root["run"], root["epoch"], query["subject_ref"],
                  root["device_ref"], copy_version, end, query["audience"], selected,
                  frozenset().union(*sources.values()), scope, query["kind"], query["object_ref"], connection)
