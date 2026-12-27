"""R4 scoring side only. Read locked judge events in observed order, never sort them.

The judge binds the session, device, reviewer and monotonic attempts before
revealing a blind verdict. Compare each revealed row to the recomputed P. A
missing event stays missing. Extra, duplicate or reordered events are invalid.
The string representation of a statistic preserves the exact Python float
before display rounding and is compatible with the integer-only wire format.
"""
from collections import Counter
from random import Random
from statistics import median

from contracts import check, fields, natural
from schedule import ARMS, validate_plan

SEED = 3006
REPEATS = 10_000
OUTCOMES = ("correct", "incorrect", "omitted", "timeout", "interrupted")


def decimal(value):
    return repr(float(value)) if value is not None else None


def percentile(values, p):
    data = sorted(values)
    offset = (len(data) - 1) * p
    i = int(offset)
    return data[i] + (data[min(i + 1, len(data) - 1)] - data[i]) * (offset - i)


def bootstrap(groups, statistic):
    """Input includes groups with no events. Omit only undefined replicates."""
    keys, rng = sorted(groups), Random(SEED)
    values = []
    for _ in range(REPEATS):
        result = statistic([groups[rng.choice(keys)] for _ in keys])
        if result is not None:
            values.append(result)
    bounds = [decimal(percentile(values, p)) for p in (.025, .975)] if values else None
    uncertain = (len(keys) < 10 or len(values) != REPEATS or not bounds or bounds[0] == bounds[1])
    return dict(seed=SEED, repeats=REPEATS, valid=len(values), ci95=bounds,
                groups=len(keys), uncertain=uncertain)


def ratio_ci(groups, name):
    def ratio(sample):
        numerator = denominator = 0
        for group in sample:
            n, d = group[name]
            numerator += n
            denominator += d
        return numerator / denominator if denominator else None

    return bootstrap(groups, ratio)


def _gain(sample):
    old, new = zip(*(pair for group in sample for pair in group))
    base = median(old)
    return (base - median(new)) / base if base else None


def _event(event, planned):
    fields(event, (*planned, "status", "elapsed_ms", "wrong_attempts", "blind_ok"))
    check(all(event[k] == v and type(event[k]) is type(v) for k, v in planned.items()),
          "CONFLICT")
    check(type(event["blind_ok"]) is bool)
    status, elapsed, cap = event["status"], event["elapsed_ms"], planned["cap_ms"]
    check(status in OUTCOMES)
    errors = natural(event["wrong_attempts"])
    if status in ("omitted", "interrupted"):
        check(elapsed is None)
        check(status != "omitted" or not errors)
    elif natural(elapsed) > cap:
        status = "timeout"
    elif status == "timeout":
        check(elapsed == cap)
    if status == "incorrect":
        check(errors > 0)
    duration = elapsed if status == "correct" else None if status == "interrupted" else cap
    return status, duration, errors


def _describe(times, counts):
    return dict(assigned=40, observed=sum(counts[k] for k in OUTCOMES if k != "omitted"),
                **{k: counts[k] for k in (*OUTCOMES, "errors")},
                completion=decimal(counts["correct"] / 40),
                quartiles_ms=[decimal(percentile(times, p)) for p in (.25, .5, .75)]
                if times else None)


def timing(m, p, calibration, events):
    validate_plan(m, p, calibration)
    check(type(events) is list and len(events) <= 80)
    slots = {}
    for pair in p["pairs"]:
        first = pair["first"]
        order = (first, "candidate" if first == "baseline" else "baseline")
        for slot, arm in zip(pair["slots"], order, strict=True):
            slots[slot] = dict(slot=slot, pair=pair["pair"], arm=arm,
                               target=pair["target"], reader=pair[arm + "_reader"],
                               cap_ms=pair["cap_ms"])

    times, counts = {a: [] for a in ARMS}, {a: Counter() for a in ARMS}
    missing, valid, last = set(), {}, 0
    for event in events:
        check(type(event) is dict)
        slot = natural(event.get("slot"), 1)
        check(last < slot <= 80, "CONFLICT")
        last = slot
        plan = slots[slot]
        status, duration, errors = _event(event, plan)
        arm = plan["arm"]
        counts[arm][status] += 1
        counts[arm]["errors"] += errors
        if not event["blind_ok"]:
            missing.add("blind")
        if duration is None:
            missing.add("interrupted")
        else:
            times[arm].append(duration)
        if status == "correct" and event["blind_ok"]:
            valid[plan["pair"], arm] = duration

    groups = {pair["group"]: [] for pair in p["pairs"]}
    for pair in p["pairs"]:
        durations = [valid.get((pair["pair"], arm)) for arm in ARMS]
        if None not in durations:
            groups[pair["group"]].append(durations)
    paired = sum(map(len, groups.values()))
    if len(events) != 80 or any(counts[a]["interrupted"] for a in ARMS):
        missing.add("unpaired")
    if paired != 40:
        missing.add("quality_incomparable")

    gain = interval = met = None
    if not missing:
        old, new = (sum(sorted(times[a])[19:21]) for a in ARMS)
        if not old:
            missing.add("undefined_median")
        else:
            gain, met = decimal((old - new) / old), 10 * new <= 7 * old
            interval = bootstrap(groups, _gain)
            if not interval["valid"]:
                missing.add("interval")
    failures = ["gain"] if met is False else []
    return dict(status="FAIL" if failures else "NOT_EXECUTED" if missing else "PASS",
                missing=sorted(missing), failures=failures, paired=paired,
                support_gap=max(0, 30 - paired), groups=groups,
                arms={a: _describe(times[a], counts[a]) for a in ARMS},
                gain=gain, interval=interval, met=met)
