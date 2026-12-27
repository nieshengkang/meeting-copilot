"""Pre-register the synthetic timing sublist. No runner output or gold is an input.

Python 3.13.14, seed 3005. Sort anonymous group and target identifiers, shuffle
groups, then shuffle targets within each group in that order. Use the first ten
complete groups if available (first five assigned X baseline); otherwise visit
the same groups in order, taking the lexicographically largest feasible counts
in STRATA order, X baseline before Y. Within each stratum take the first targets.
Shuffle the 40 selected targets, then shuffle 20 of each first arm. Slots are
consecutive and one-based, in this final pair order. Freeze this source version,
the input M and calibration, and the final P together before observing results.
The R2 freezer checks the calibration roster against every eligible gold item.
"""
from functools import lru_cache
from itertools import product
from random import Random

from contracts import MAX_ROWS, check, code, digest, fields, natural

STRATA = ("question", "clause", "case", "decision")
ARMS = ("baseline", "candidate")
SEED = 3005
LINK = ("target", "group", "snapshot_ref", "timepoint", "purpose")


def _candidates(m, calibration, rng):
    check(type(m) is dict and type(m.get("targets")) is list
          and 40 <= len(m["targets"]) <= MAX_ROWS and type(calibration) is dict)
    check(type(m.get("snapshots")) is list and len(m["snapshots"]) <= MAX_ROWS)
    snapshots = {}
    for s in m["snapshots"]:
        check(type(s) is dict)
        key = code(s.get("snapshot_ref"))
        check(key not in snapshots)
        snapshots[key] = (code(s.get("group")), natural(s.get("timepoint")))
    targets, buckets = set(), {}
    for t in m["targets"]:
        fields(t, (*LINK, "object", "scope", "lifecycle", "scoring_owner", "stratum"))
        for key in t.keys() - {"timepoint"}:
            code(t[key])
        target = t["target"]
        check(t["stratum"] in STRATA and t["scoring_owner"] == target
              and snapshots.get(t["snapshot_ref"]) == (t["group"], natural(t["timepoint"]))
              and target not in targets)
        targets.add(target)
        if target not in calibration:
            continue
        c = fields(calibration.get(target), "prompt_ref rubric_ref cap_ms")
        code(c["prompt_ref"])
        code(c["rubric_ref"])
        natural(c["cap_ms"], 1)
        buckets.setdefault(t["group"], []).append(t)
    check(calibration.keys() <= targets)
    names = sorted(buckets)
    rng.shuffle(names)
    groups = []
    for name in names:
        items = sorted(buckets[name], key=lambda t: t["target"])
        rng.shuffle(items)
        groups.append([[t for t in items if t["stratum"] == kind] for kind in STRATA])
    return groups


def _select(groups):
    complete = [group for group in groups if all(group)]
    if len(complete) >= 10:
        return [(bucket[0], "X" if i < 5 else "Y")
                for i, group in enumerate(complete[:10]) for bucket in group]

    # Branch on selected groups, not omissions: recursion depth is at most 40.
    # A suffix bound rejects prefixes which already starve a required stratum.
    n = len(groups)
    suffix = [(0,) * 4] * (n + 1)
    for i in reversed(range(n)):
        suffix[i] = tuple(len(b) + rest for b, rest in zip(groups[i], suffix[i + 1]))

    @lru_cache(maxsize=100_000)
    def solve(start, need, x_left, min_groups):
        total = sum(need)
        if not total:
            return () if not min_groups and not x_left else None
        for i in range(start, n):
            if n - i < min_groups or any(a > b for a, b in zip(need, suffix[i])):
                break
            choices = [range(min(len(bucket), count), max(0, count - rest) - 1, -1)
                       for bucket, count, rest in zip(groups[i], need, suffix[i + 1])]
            for take in product(*choices):
                size = sum(take)
                if not size or total - size < min_groups - 1:
                    continue
                remaining = tuple(a - b for a, b in zip(need, take))
                for reader, quota in (("X", x_left), ("Y", total - x_left)):
                    if size > quota:
                        continue
                    tail = solve(i + 1, remaining, x_left - (size if reader == "X" else 0),
                                 max(0, min_groups - 1))
                    if tail is not None:
                        return ((i, reader, take), *tail)
        return None

    solution = solve(0, (10,) * 4, 20, 10)
    solve.cache_clear()
    check(solution is not None, "INCOMPLETE")
    return [(t, reader) for i, reader, take in solution
            for bucket, count in zip(groups[i], take) for t in bucket[:count]]


def schedule(m, calibration):
    rng = Random(SEED)
    selected = _select(_candidates(m, calibration, rng))
    rng.shuffle(selected)
    first = [arm for arm in ARMS for _ in range(20)]
    rng.shuffle(first)
    pairs = []
    for i, (t, reader) in enumerate(selected):
        pairs.append(dict(**{k: t[k] for k in LINK}, **calibration[t["target"]],
                          pair=f"P{i + 1:02}", first=first[i], slots=[2*i + 1, 2*i + 2],
                          baseline_reader=reader, candidate_reader="Y" if reader == "X" else "X"))
    return dict(master_ref=digest(m), calibration_ref=digest(calibration), seed=SEED, pairs=pairs)


def validate_plan(m, p, calibration):
    """Compare every association, including input receipts, types and slot order."""
    check(type(p) is dict and digest(p) == digest(schedule(m, calibration)), "CONFLICT")
