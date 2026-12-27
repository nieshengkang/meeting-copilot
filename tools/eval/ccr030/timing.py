"""Offline B3-04. Only synthetic monotonic millisecond observations; no recording."""
import random
from collections import Counter, defaultdict
from statistics import median

from split import check, code, codes, envelope, fields, header, run_cli, sealed, verify_seal

REPEATS = 10_000
SEED = 3006
ARMS = ("baseline", "candidate")


def percentile(values, p):
    data = sorted(values)
    x = (len(data) - 1) * p
    lo = int(x)
    return data[lo] + (data[min(lo + 1, len(data) - 1)] - data[lo]) * (x - lo)


def bootstrap(groups, statistic):
    """Sample whole connected groups including every pair with replacement."""
    rng = random.Random(SEED)
    keys = sorted(groups)
    values = []
    for _ in range(REPEATS):
        estimate = statistic([groups[rng.choice(keys)] for _ in keys])
        if estimate is not None:
            values.append(estimate)
    bounds = [percentile(values, q) for q in (.025, .975)] if values else None
    return dict(seed=SEED, repeats=REPEATS, valid=len(values), ci95=bounds, groups=len(keys),
                uncertain=len(keys) < 10 or not bounds or bounds[0] == bounds[1] or len(values) < REPEATS)


def ratio_ci(groups, name):
    def ratio(sample):
        pairs = [s[name] for s in sample]
        total = sum(d for _, d in pairs)
        return sum(n for n, _ in pairs) / total if total else None
    return bootstrap(groups, ratio)


def _elapsed(reading, cap, counts):
    fields(reading, ("reviewer", "status", "elapsed_ms", "wrong_attempts"))
    code(reading["reviewer"])
    status, duration = reading["status"], reading["elapsed_ms"]
    check(status in ("correct", "incorrect", "omitted", "timeout", "interrupted"))
    check(type(duration) is int and 0 <= duration <= 2**53)
    check(type(reading["wrong_attempts"]) is int and reading["wrong_attempts"] >= 0)
    counts["errors"] += max(reading["wrong_attempts"], int(status == "incorrect"))
    if status == "correct" and duration > cap:
        status = "timeout"
    counts[status] += 1
    if status == "interrupted":
        return None
    return duration if status == "correct" else cap


def _describe(values, counts, n):
    return dict(assigned=n, observed=len(values), outcomes=dict(counts), completion=counts["correct"] / n,
                quartiles_ms=[percentile(values, p) for p in (.25, .5, .75)] if values else None)


def _gain(groups):
    pairs = [pair for group in groups for pair in group]
    if not pairs:
        return None
    old, new = map(median, zip(*pairs))
    return (old - new) / old if old else None


def timing(manifest, log):
    """Paired, preassigned crossover observations; an invalid pair blocks the verdict."""
    verify_seal(manifest)
    check(manifest["mode"] == "synthetic" and not manifest["summary"]["revoked_groups"])
    tasks = envelope(log, ("manifest_seal", "gold_roles", "blind", "same_conditions"))
    check(log["manifest_seal"] == manifest["seal"] and log["run_id"] == manifest["run_id"])
    check(log["blind"] is True and log["same_conditions"] is True)
    roles = codes(log["gold_roles"], required=True)
    check(roles == manifest["gold_roles"], "role_drift")
    expected = [(t["id"], t["group"]) for t in manifest["tasks"] if t["partition"] == "holdout"]
    check(expected == [(t["id"], t["group"]) for t in tasks])
    counts = {arm: Counter() for arm in ARMS}
    times = {arm: [] for arm in ARMS}
    seen, assignments, orders, pairs = defaultdict(set), defaultdict(Counter), Counter(), defaultdict(list)
    missing = set()
    for task in tasks:
        fields(task, ("id", "group", "cap_ms", "first", *ARMS))
        cap = task["cap_ms"]
        check(type(cap) is int and 0 < cap <= 2**53 and task["first"] in ARMS)
        orders[task["first"]] += 1
        pair = []
        for arm in ARMS:
            reading = task[arm]
            if reading is None:
                missing.add("unpaired")
                continue
            elapsed = _elapsed(reading, cap, counts[arm])
            reviewer = reading["reviewer"]
            check(reviewer not in roles, "role_overlap")
            seen[(reviewer, task["group"])].add(arm)
            assignments[reviewer][arm] += 1
            if elapsed is None:
                missing.add("interrupted")
                continue
            times[arm].append(elapsed)
            pair.append(elapsed)
        if len(pair) == 2:
            pairs[task["group"]].append(tuple(pair))
    if any(len(arms) != 1 for arms in seen.values()):
        # A reviewer who saw both versions of a connected group contaminates the whole group.
        for (_, group), arms in seen.items():
            if len(arms) > 1:
                pairs.pop(group, None)
        missing.add("exposed_group_replace")
    if any(abs(c["baseline"] - c["candidate"]) > 1 for c in [orders, *assignments.values()]):
        missing.add("unbalanced")
    if any(c["correct"] != len(tasks) for c in counts.values()):
        missing.add("quality_incomparable")
    gain = _gain(pairs.values())
    if gain is None:
        missing.add("undefined_median")
    eligible = sum(map(len, pairs.values()))
    result = None if missing else gain
    return sealed({**header(log), "manifest_seal": manifest["seal"], "pilot_eligible": False,
                   "arms": {a: _describe(times[a], counts[a], len(tasks)) for a in ARMS},
                   "paired": eligible, "support_gap": max(0, 30 - eligible),
                   "missing": sorted(missing), "gain": result,
                   "met": None if result is None else result >= .30,
                   "interval": bootstrap(pairs, _gain) if result is not None else None})


if __name__ == "__main__":
    run_cli(timing, "manifest", "observations")
