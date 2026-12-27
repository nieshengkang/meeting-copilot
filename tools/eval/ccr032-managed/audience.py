"""A21 in-room aggregate projection. There is deliberately no export operation."""
from math import isfinite
from statistics import median

from algorithms import BLOCKS
from freeze import CANDIDATE
from stop import StopLedger
from wire import Rejected, decode, encode, fields, ident, integer, require, sha


RATES = ("high_precision", "high_recall", "top3", "direct_precision",
         "direct_coverage", "case_completeness", "case_coverage")
SUPPORT = ("meetings", "chains", "questions", "positive", "negative", "high",
           "cases", "direct_tasks", "testable_cases")
OUTCOMES = ("assigned", "observed", "correct", "incorrect", "omitted", "timeout",
            "interrupted", "errors")
SECTIONS = {
    "review": frozenset(("state", "categories", "support", "metrics", "timing", "risks")),
    "owner": frozenset(("state", "categories", "support", "metrics", "timing", "risks")),
    "development": frozenset(("categories",)),
}


def _number(value):
    if value is None:
        return None
    # Only canonical finite wire numbers. No messages, durations supplied by a
    # person, identifiers, labels, or strings formatted by a renderer.
    require(type(value) is str and len(value) <= 32)
    number = float(value)
    require(isfinite(number) and repr(number) == value)
    return repr(number)


def _interval(row):
    if row is None:
        return None
    bounds = row["ci95"]
    require(bounds is None or type(bounds) is list and len(bounds) == 2)
    require(type(row["uncertain"]) is bool)
    return dict(valid=integer(row["valid"]), uncertain=row["uncertain"],
                ci95=[_number(v) for v in bounds] if bounds else None)


def _metric(row):
    return dict(numerator=integer(row["numerator"]), denominator=integer(row["denominator"]),
                value=_number(row["value"]), interval=_interval(row["interval"]))


def _timing(timing):
    arms = {}
    for column, name in enumerate(("baseline", "candidate")):
        raw = timing["arms"][name]
        arm = {k: integer(raw[k]) for k in OUTCOMES}
        quartiles = raw["quartiles_ms"]
        require(type(quartiles) is list and len(quartiles) == 3)
        times = [integer(pair[column]) for pairs in timing["groups"].values() for pair in pairs]
        require(len(times) == 40)
        arm.update(quarter_ms=[_number(v) for v in quartiles],
                   median_ms=repr(float(median(times))), completion=_number(raw["completion"]))
        arms[name] = arm
    return dict(paired=40, arms=arms, gain=_number(timing["gain"]),
                interval=_interval(timing["interval"]))


def _project(source, selected, restricted):
    proposal = source["verdict"]
    require(proposal["mode"] == "E" and proposal["build_ref"] == CANDIDATE)
    status = proposal["status"]
    require(status in ("PASS", "FAIL", "NOT_EXECUTED"))
    result = dict(mode="E", real_verdict="NOT_EXECUTED", release=False)
    if "state" in selected:
        result.update(status=status, approval="pending", scope="synthetic_fixture",
                      candidate="27dfc95", contract="ccr032/1")
    if "categories" in selected:
        # Derive a closed set of broad issue classes. Never echo any reason
        # string from the result even if it resembles an innocuous code.
        categories = [key for key in ("quality", "timing", "tracks")
                      if source[key]["status"] != "PASS"]
        if proposal["differences"]:
            categories.append("reconciliation")
        if proposal["missing"]:
            categories.append("evidence")
        if proposal["failures"]:
            categories.append("failure")
        result["categories"] = categories
    if restricted or not (selected - {"state", "categories"}):
        return result

    quality = source["quality"]
    support = {k: integer(quality["support"][k]) for k in SUPPORT}
    if support["chains"] < 10 or len(quality["groups"]) < 10:
        return result
    # Suppress a small population as a whole, including correlated counters.
    enough = (all(integer(quality["metrics"][k]["denominator"]) >= 30 for k in RATES)
              and all(n >= 30 for k, n in support.items() if k != "chains"))
    if enough and "support" in selected:
        result["support"] = support
        result["gaps"] = {k: integer(quality["execution"][k]) for k in
                          ("expected", "ran", "empty", "unmatched", "duplicates", "missed")}
    if enough and "metrics" in selected:
        result["metrics"] = {k: _metric(quality["metrics"][k]) for k in RATES}
    if enough and "risks" in selected:
        result["risks"] = {
            part: {k: {n: integer(source[part]["hard"][k][n]) for n in ("triggers", "errors")}
                   for k in BLOCKS} for part in ("quality", "tracks")}
    timing = source["timing"]
    if ("timing" in selected and integer(timing["paired"]) == 40 and
            len(timing["groups"]) >= 10 and timing["gain"] is not None):
        result["timing"] = _timing(timing)
    return result


def show(stops, source, *, current, read_grant, clock, action="view"):
    """Resolve a protected grant again before presentation and register recall.

    current() supplies controller identity (batch, run, epoch, subject). The
    controller must have checked the A21 ticket and reviewer authorization.
    """
    try:
        require(type(stops) is StopLedger and action == "view")
        stops.guard()
        material = encode(source)
        grant = fields(read_grant(), "mode stage batch run epoch subject audience "
                       "audience_ref approval_ref scope_ref not_before expires sections restricted")
        pinned = encode(grant)
        require(grant["mode"] == "E" and grant["stage"] == "A21" and
                grant["scope_ref"] == sha(material))
        identity = (ident(grant["batch"]), ident(grant["run"]), integer(grant["epoch"], 1),
                    ident(grant["subject"]))
        require(current() == identity)
        stops.recipient(*identity[:3])
        now = integer(clock())
        require(integer(grant["not_before"]) <= now < integer(grant["expires"]))
        require(stops.window.first_access <= now < stops.window.deadline)
        ident(grant["approval_ref"])
        require(type(grant["restricted"]) is bool and type(grant["sections"]) is list)
        selected = set(grant["sections"])
        require(selected and selected <= SECTIONS[grant["audience"]])
        out = _project(decode(material), selected, grant["restricted"])
        require(pinned == encode(read_grant()) and current() == identity)
        require(now <= integer(clock()) < min(grant["expires"], stops.window.deadline))
        # Bind this delivery to the managed recipient list before exposing it.
        stops.recipient(*identity[:3], ref=ident(grant["audience_ref"]))
        stops.guard()
        return out
    except Exception:
        raise Rejected("DENIED") from None
