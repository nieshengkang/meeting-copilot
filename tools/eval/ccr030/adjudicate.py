"""CCR-030 B3-02. Anonymous synthetic labels, frozen before comparison.

Each file has schema, mode, run_id, task_count and tasks in manifest order.
Run each blind labeler separately with
    python adjudicate.py lock MANIFEST.json BALLOT.json
Then use the two sealed ballots and a third person's decisions with
    python adjudicate.py resolve MANIFEST.json FIRST.json SECOND.json RULINGS.json

Evidence and accepted clauses use anonymous codes for exact locations, including
the version in the latter case. No source text or candidate output is accepted.
"""

import sys
from collections import Counter

from split import check, code, codes, envelope, fields, header, run_cli, sealed, verify_seal


STATUSES = {
    "question": {"pending", "ordinary", "possible", "answered", "not_question"},
    "decision": {"current", "withdrawn", "superseded", "conflict"},
    "clause": {"positive", "negative"},
    "case": {"testable", "incomplete"},
}
SCOPE = ("object", "action", "scope", "condition", "unit", "version")
COMMON = {"id", "kind", "status", "evidence", *SCOPE}
CRITERIA = ("precondition", "operation", "expected", "evidence")
OBSERVER = {"reviewer", "blind", "manifest_seal"}
RULE = "exact-location-lifecycle-v1"


def _event(item):
    check(type(item) is dict and COMMON <= item.keys())
    kind, status = item["kind"], item["status"]
    check(type(kind) is str and kind in STATUSES and type(status) is str)
    for name in ("id", *SCOPE):
        code(item[name])
    out = dict(item, evidence=sorted(codes(item["evidence"], required=status != "undetermined")))
    if status == "undetermined":
        fields(item, COMMON | {"reason"})
        code(item["reason"])
        return out
    check(status in STATUSES[kind])
    if kind == "question":
        fields(item, COMMON | {"lifecycle", "explicit", "reply_evidence"})
        code(item["lifecycle"])
        check(type(item["explicit"]) is bool)
        check(status != "pending" or item["explicit"])
        check(status not in ("ordinary", "not_question") or not item["explicit"])
        out["reply_evidence"] = sorted(codes(item["reply_evidence"]))
        check(bool(out["reply_evidence"]) == (status in ("possible", "answered")))
    elif kind == "clause":
        fields(item, COMMON | {"accepted", "distractors", "exclusion"})
        out["accepted"] = sorted(codes(item["accepted"]))
        out["distractors"] = sorted(codes(item["distractors"], required=status == "negative"))
        check(bool(out["accepted"]) == (status == "positive"))
        check(set(out["accepted"]).isdisjoint(out["distractors"]))
        code(item["exclusion"])
    elif kind == "decision":
        fields(item, COMMON | {"related", "chain"})
        code(item["chain"])
        out["related"] = sorted(codes(item["related"], required=status != "current"))
    else:
        fields(item, COMMON | {"criteria", "purpose", "expected"})
        code(item["purpose"])
        code(item["expected"])
        fields(item["criteria"], CRITERIA)
        check(all(type(flag) is bool for flag in item["criteria"].values()))
        check(all(item["criteria"].values()) == (status == "testable"))
    return out


def _labels(items):
    """Merge repeated questions only within one annotated lifecycle in one task."""
    check(type(items) is list)
    by_id = {}
    threads = {}
    for raw in items:
        event = _event(raw)
        key = event["id"]
        if "lifecycle" in event:
            thread = tuple(event[name] for name in (*SCOPE, "lifecycle"))
            prior = threads.setdefault(thread, event)
            if prior is not event:
                check(prior["status"] != "answered", "reopened_question_needs_new_lifecycle")
                check("not_question" not in (prior["status"], event["status"]))
                check(key == prior["id"] or key not in by_id)
                for field in ("evidence", "reply_evidence"):
                    prior[field] = sorted(set(prior[field]) | set(event[field]))
                prior["explicit"] |= event["explicit"]
                status = {prior["status"], event["status"]}
                prior["status"] = next(s for s in ("answered", "possible", "pending", "ordinary") if s in status)
                continue
        check(key not in by_id, "duplicate_event")
        by_id[key] = event
    check(sum(e["kind"] == "clause" for e in by_id.values()) <= 1, "split_clause_task")
    return [by_id[key] for key in sorted(by_id)]


def _manifest(manifest):
    verify_seal(manifest)
    rows = envelope(manifest, {"plan_seal", "seal", "summary", "freeze", "gold_roles"})
    check(manifest["summary"]["synthetic_only"] is True)
    check(all(row["enabled"] is True for row in rows), "revoked_selection")
    return rows


def _submission(manifest, submission, extras, column):
    expected = _manifest(manifest)
    rows = envelope(submission, OBSERVER | extras)
    check(header(submission) == header(manifest) and submission["manifest_seal"] == manifest["seal"],
          "wrong_manifest")
    check(submission["blind"] is True)
    code(submission["reviewer"])
    for row, task in zip(rows, expected, strict=True):
        fields(row, ("id", "group", column))
        check((row["id"], row["group"]) == (task["id"], task["group"]), "wrong_task")
        check(type(row[column]) is list)
    return rows


def lock(manifest, ballot):
    """Validate and freeze one independent label set. Does not accept another ballot."""
    rows = _submission(manifest, ballot, {"independent"}, "labels")
    check(ballot["independent"] is True)
    return sealed(dict(ballot, tasks=[dict(t, labels=_labels(t["labels"])) for t in rows]))


def _review(first, second, rulings, counts):
    left = {e["id"]: e for e in first}
    right = {e["id"]: e for e in second}
    common = left.keys() & right.keys()
    counts["discovered_both"] += len(common)
    counts["missing_first"] += len(right.keys() - common)
    counts["missing_second"] += len(left.keys() - common)
    conflicts = {}
    final = {}
    for key in sorted(left.keys() | right.keys()):
        a, b = left.get(key), right.get(key)
        if a is None or b is None:
            conflicts[key] = "discovery"
            continue
        if (a["kind"], a["status"]) != (b["kind"], b["status"]):
            conflicts[key] = "classification"
            continue
        counts["classification_agreed"] += 1
        if a != b:
            conflicts[key] = "scope" if any(a[k] != b[k] for k in SCOPE) else "evidence"
        else:
            final[key] = a
    reasons = []
    for ruling in rulings:
        fields(ruling, ("id", "reason", "answer"))
        key, reason, answer = code(ruling["id"]), code(ruling["reason"]), ruling["answer"]
        check(key in conflicts, "unexpected_ruling")
        difference = conflicts.pop(key)
        counts["ruled"] += 1
        counts[difference] += 1
        if answer is None:
            check(reason == "not_event" and difference == "discovery")
            counts["excluded_non_events"] += 1
        else:
            check(reason != "not_event")
            event = _event(answer)
            check(event["id"] == key, "changed_event")
            final[key] = event
        reasons.append({"id": key, "difference": difference, "reason": reason})
    check(not conflicts, "missing_ruling")
    gold = _labels(list(final.values()))
    for item in gold:
        if item["status"] == "undetermined":
            counts["unresolved"] += 1
        elif item["kind"] == "question":
            item["high"] = item["explicit"] and item["status"] in ("pending", "possible")
    return gold, reasons


def adjudicate(manifest, first, second, arbitration):
    """Resolve all omissions and differences using a third blinded reviewer."""
    for ballot in (first, second):
        verify_seal(ballot)
        check(lock(manifest, {k: v for k, v in ballot.items() if k != "seal"}) == ballot)
    rulings = _submission(manifest, arbitration, {"initial_seals"}, "rulings")
    check(arbitration["initial_seals"] == [first["seal"], second["seal"]], "wrong_ballots")
    check(len({first["reviewer"], second["reviewer"], arbitration["reviewer"]}) == 3, "roles_overlap")
    check([first["reviewer"], second["reviewer"], arbitration["reviewer"]] == manifest["gold_roles"],
          "role_drift")
    counts = Counter(dict.fromkeys((
        "discovered_both", "missing_first", "missing_second", "classification_agreed", "ruled",
        "discovery", "classification", "scope", "evidence", "excluded_non_events", "unresolved",
    ), 0))
    tasks = []
    for task, a, b, r in zip(manifest["tasks"], first["tasks"], second["tasks"], rulings, strict=True):
        gold, reasons = _review(a["labels"], b["labels"], r["rulings"], counts)
        tasks.append(dict(task, gold=gold, rulings=reasons))
    both = counts["discovered_both"]
    summary = {
        **counts, "synthetic_only": True,
        "classification_agreement": counts["classification_agreed"] / both if both else None,
        "ready_for_scoring": counts["unresolved"] == 0 and any(t["partition"] == "holdout" for t in tasks),
    }
    return sealed({
        **header(manifest), "tasks": tasks, "summary": summary, "matching_rule": RULE,
        "manifest_seal": manifest["seal"], "initial_seals": arbitration["initial_seals"],
    })


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("lock", "resolve"):
        sys.exit("Specify lock or resolve.")
    if sys.argv.pop(1) == "lock":
        run_cli(lock, "manifest", "ballot")
    else:
        run_cli(adjudicate, "manifest", "first", "second", "arbitration")
