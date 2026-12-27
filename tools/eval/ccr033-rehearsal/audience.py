"""Restricted managed view of the simulated outcome. No generic export interface."""
from math import isfinite

from algorithms import BLOCKS
from rebuild import RATES
from wire import Rejected, encode, fields, ident, integer, require, sha

_SECTIONS = frozenset(("state", "categories", "support", "metrics", "timing", "risks"))
_ALLOWED = {"review": _SECTIONS, "chief": _SECTIONS, "owner": _SECTIONS,
            "development": frozenset(("categories",))}
_SUPPORT = "meetings chains questions positive negative high cases direct_tasks testable_cases"


def _value(s):
    require(type(s) is str and len(s) <= 32)
    n = float(s)
    require(isfinite(n) and repr(n) == s)
    return s


def _bounds(series):
    require(integer(series["seed"]) == 3006 and integer(series["repeats"]) == 10000)
    values = series["ci95"]
    require(type(values) is list and len(values) == 2 and type(series["uncertain"]) is bool)
    return dict(valid=integer(series["valid"], 1), uncertain=series["uncertain"],
                ci95=[_value(v) for v in values])


def _project(verdict, values, sections, restricted):
    """Closed fields only, no arbitrary labels, individual IDs, groups or fingerprints."""
    require(verdict["mode"] == "W" and verdict["status"] in ("PASS", "FAIL", "NOT_EXECUTED"))
    result = dict(mode="W", real_verdict="NOT_EXECUTED", release=False)
    if "state" in sections:
        result.update(scope="rehearsal", status=verdict["status"], approval="pending",
                      candidate="27dfc95", protocol="ccr032/1")
    if "categories" in sections:
        names = [key for key in ("quality", "timing", "tracks") if values[key]["status"] != "PASS"]
        names += [k for k in ("differences", "missing", "failures", "risks") if verdict[k]]
        result["categories"] = names
    if restricted or not sections.difference({"categories", "state"}):
        return result
    q = values["quality"]
    support = {k: integer(q["support"][k]) for k in _SUPPORT.split()}
    if len(q["groups"]) < 10 or support["chains"] < 10:
        return result
    # Suppress correlated families together. Do not release a complementary
    # count from which a suppressed cell can be recovered.
    if (all(n >= 30 for k, n in support.items() if k != "chains") and
            all(integer(q["metrics"][k]["denominator"]) >= 30 for k in RATES)):
        if "support" in sections:
            result["support"] = support
            result["execution"] = {k: integer(q["execution"][k]) for k in
                                   ("expected", "ran", "empty", "unmatched", "duplicates", "missed")}
        if "metrics" in sections:
            result["metrics"] = {}
            for k in RATES:
                row = q["metrics"][k]
                result["metrics"][k] = dict(numerator=integer(row["numerator"]),
                                            denominator=integer(row["denominator"]),
                                            value=_value(row["value"]), interval=_bounds(row["interval"]))
        if "risks" in sections:
            result["risks"] = {key: {part: {k: integer(values[part]["hard"][key][k])
                                           for k in ("triggers", "errors")}
                                    for part in ("quality", "tracks")} for key in BLOCKS}
    timing = values["timing"]
    if ("timing" in sections and integer(timing["paired"]) == 40 and
            len(timing["groups"]) >= 10 and timing["gain"] is not None):
        display = dict(paired=40, gain=_value(timing["gain"]), interval=_bounds(timing["interval"]))
        for key in ("baseline", "candidate"):
            arm = timing["arms"][key]
            display[key] = {k: integer(arm[k]) for k in
                            ("assigned","observed","correct","incorrect","omitted","timeout",
                             "interrupted","errors")}
            display[key].update(completion=_value(arm["completion"]),
                                quartiles_ms=[_value(v) for v in arm["quartiles_ms"]])
        result["timing"] = display
    return result


def grant(records, *, subject, recipient, role, scope, source, proof):
    """The recipient is identified again by the local authority, not a desktop form."""
    c = records.release.c
    c.active()
    records.check_next("verdict")
    data, end = c.authority._registration()
    require(role in _ALLOWED and subject == data["roles"]["V"], "DENIED")
    assigned = {"review": subject, "chief": data["plan"]["approvers"]["chief"],
                "owner": data["plan"]["approvers"]["rights"]}
    if role == "development":
        require(ident(recipient) not in set(data["roles"].values()) |
                set(data["plan"]["approvers"].values()), "DENIED")
    else:
        require(assigned[role] == recipient, "DENIED")
    binding = dict(domain=c.w.domain, stage="A21", action="view", scope=ident(scope),
                   subject=subject, recipient=ident(recipient), audience=role,
                   source=source, audience_ref=proof["audience_ref"],
                   review_receipt=records.at("review_lock").receipt)
    row = c.w.call("current", purpose="review_audience", binding=binding)
    fields(row, "binding approval_ref sections restricted not_before expires")
    require(encode(row["binding"]) == encode(binding) and ident(row["approval_ref"]), "DENIED")
    columns = row["sections"]
    require(type(row["restricted"]) is bool and type(columns) is list and columns
            and len(columns) == len(set(columns)) and set(columns) <= _ALLOWED[role], "DENIED")
    c.w.now().check(row["not_before"], min(end, integer(row["expires"]), proof["valid_until"]))
    return row


def recheck(records, request, pinned):
    row = grant(records, **request)
    require(encode(row) == pinned, "DENIED")
    return row["expires"]


def show(records, request, verdict, values, *, action="view"):
    """Private controller call. Reserve recall metadata before issuing a single view."""
    require(action == "view" and hasattr(records, "_report") and
            records._report[0] == encode(verdict) and request["source"] == sha(records._report[0]) and
            records._report[1] == request["scope"], "DENIED")
    c = records.release.c
    try:
        row = grant(records, **request)
        pinned = encode(row)
        lock = records.original("review_lock")
        require(sha(encode(values)) == lock["recomputed_ref"] and
                sha(encode(request["proof"])) == lock["proof_ref"], "CONFLICT")
        address = (request["role"], request["recipient"])
        grants = vars(records).setdefault("_disclosures", {})
        require(grants.setdefault(address, pinned) == pinned, "DENIED")
        parent = records.at("review_lock").receipt
        held = c.w.call("reserve", category="audience", parent=parent, approval=sha(pinned),
                        audience_ref=request["proof"]["audience_ref"], recipient=request["recipient"])
        c.guard.watch(held["reservation"], (parent,))
        display = _project(verdict, values, set(row["sections"]), row["restricted"])
        recheck(records, request, pinned)
        c.active()
        return display, pinned
    except Exception:
        c.close("authority")
        raise Rejected("DENIED") from None
