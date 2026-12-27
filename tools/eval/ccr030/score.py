"""B3-03 synthetic hand-checks. Run python score.py GOLD.json OUTPUTS.json.

GOLD is the frozen adjudicate.py result. The independent evaluator creates
OUTPUTS using the same schema, mode, run_id, task_count, manifest_seal and task
order. Each row contains id, group, partition, state, items and optionally
before_merge (defaults to the observed draft count). Preserve an explicit row
with empty items for every unexecuted task. Only holdout contributes counts.

Items contain an output id, kind, status, evidence codes and target (the
evaluator's aligned event id or null). The product must never receive targets
or the answer ledger. An evaluator can mark unsupported_quote on any item.
  question: high, reply_evidence for possible/answered
  clause: direct/weak/hint/title/expired/internal, one joint version+location
          code when locatable. Supply in UI order. Optional cross_object flag.
  case: purpose, scope, expected codes and four independently checked criteria
  decision: chain, action (display/rejected/written), confirmed (boolean).
            Include the primary and all necessary related evidence codes.

Each gold event is frozen once per group, scope, purpose, evidence and
lifecycle. Location codes identify the selected snapshot at its review time.

Group counts are [numerator, denominator] pairs for the cluster bootstrap.
The sealed report is for synthetic tests only and cannot authorize a pilot.
"""

from collections import Counter, defaultdict

from adjudicate import CRITERIA, RULE, SCOPE, STATUSES, _event
from split import (PARTITIONS, REAL_MINIMUM, check, code, codes, envelope, fields, header,
                   run_cli, sealed, verify_seal)


THRESHOLDS = {
    "high_precision": 90, "high_recall": 80, "top3": 85,
    "direct_precision": 99, "direct_coverage": None,
    "case_completeness": 100, "case_coverage": None,
}
BLOCKS = ("false_closure", "revived", "cross_object", "unsupported_quote", "unconfirmed_write")
STATES = ("ok", "missing", "error", "timeout", "no_evidence", "undetermined")
CLAUSES = ("direct", "weak", "hint", "title", "expired", "internal")
CASE_KEYS = ("purpose", "scope", "expected")
MINIMUM = {k: REAL_MINIMUM[k] for k in ("questions", "positive", "negative")}
MINIMUM.update(high=30, direct_tasks=30, testable_cases=30)
EXTRA = {
    "question": {"high"}, "clause": set(),
    "case": {*CASE_KEYS, "criteria"}, "decision": {"chain", "action", "confirmed"},
}


def _validate_item(item, answers):
    kind = item["kind"]
    check(kind in EXTRA)
    keys = {"id", "target", "kind", "status", "evidence"} | EXTRA[kind]
    optional = {"unsupported_quote"}
    if kind == "question":
        optional.add("reply_evidence")
        check(type(item["high"]) is bool)
        codes(item.get("reply_evidence", []))
    elif kind == "clause":
        optional.add("cross_object")
        check(type(item.get("cross_object", False)) is bool and len(item["evidence"]) <= 1)
    elif kind == "case":
        for field in CASE_KEYS:
            code(item[field])
        fields(item["criteria"], CRITERIA)
        check(all(type(v) is bool for v in item["criteria"].values()))
    else:
        code(item["chain"])
        check(item["action"] in ("display", "rejected", "written"))
        check(type(item["confirmed"]) is bool)
    check(keys <= item.keys() <= keys | optional)
    check(type(item.get("unsupported_quote", False)) is bool)
    check(item["status"] in (CLAUSES if kind == "clause" else STATUSES[kind]))
    codes(item["evidence"])
    if item["target"] is not None:
        check(answers.get(code(item["target"]), {}).get("kind") == kind, "wrong_target")


def _unit(group, answer):
    """Task ids and outcome labels cannot turn a repeated query into new gold."""
    return (group, answer["kind"], *(answer[k] for k in SCOPE),
            answer.get("lifecycle"), answer.get("chain"), answer.get("purpose"),
            answer.get("expected"), frozenset(answer["evidence"]))


def _inputs(gold, outputs):
    verify_seal(gold)
    expected = envelope(gold, {"summary", "matching_rule", "manifest_seal", "initial_seals", "seal"})
    rows = envelope(outputs, {"manifest_seal"})
    check(header(gold) == header(outputs) and gold["manifest_seal"] == outputs["manifest_seal"],
          "wrong_manifest")
    check(gold["matching_rule"] == RULE and gold["summary"]["synthetic_only"] is True)
    check(gold["summary"]["ready_for_scoring"] is True and gold["summary"]["unresolved"] == 0,
          "unresolved_or_empty")
    partitions = {}
    units = set()
    for task, row in zip(expected, rows, strict=True):
        fields(task, ("id", "group", "partition", "enabled", "gold", "rulings"))
        check(task["enabled"] is True and task["partition"] in PARTITIONS)
        check(partitions.setdefault(task["group"], task["partition"]) == task["partition"])
        check(all(task[k] == row[k] for k in ("id", "group", "partition")), "wrong_task")
        answers = {}
        for answer in task["gold"]:
            check(answer["status"] != "undetermined", "unresolved")
            raw = dict(answer)
            if raw["kind"] == "question":
                check(raw.pop("high") is (raw["explicit"] and raw["status"] in ("pending", "possible")))
            _event(raw)
            check(answer["id"] not in answers, "duplicate_gold")
            if task["partition"] == "holdout":
                unit = _unit(task["group"], answer)
                check(unit not in units, "duplicate_holdout_unit")
                units.add(unit)
            answers[answer["id"]] = answer
        check(sum(a["kind"] == "clause" for a in answers.values()) <= 1)
        fields(row, {"id", "group", "partition", "state", "items"} | (row.keys() & {"before_merge"}))
        check(row["state"] in STATES and type(row["items"]) is list)
        check(row["state"] != "missing" or not row["items"])
        codes([i["id"] for i in row["items"]])
        for item in row["items"]:
            _validate_item(item, answers)
        after = sum(i["kind"] == "case" for i in row["items"])
        before = row.get("before_merge", after)
        check(type(before) is int and before >= after)
        if row["partition"] == "holdout":
            yield row, answers, before, after


def _counts():
    return {name: [0, 0] for name in THRESHOLDS}


def _source_index(answers):
    """Resolve the source independently of the evaluator's proposed target."""
    index = defaultdict(set)
    for key, answer in answers.items():
        if answer["kind"] in ("decision", "question"):
            for location in answer["evidence"]:
                index[answer["kind"], answer.get("chain"), location].add(key)
    return index


def _source_target(item, evidence, answers, index, issues):
    # Use only the frozen sources, never the predicted status, to disambiguate.
    keys = set()
    for location in evidence:
        keys.update(index.get((item["kind"], item.get("chain"), location), ()))
    if len(keys) > 1:
        keys = {k for k in keys
                if evidence <= set(answers[k]["evidence"]).union(answers[k].get("related", ()))}
        if len(keys) != 1:
            issues.append("ambiguous_source")
    if len(keys) != 1:
        issues.append("undetermined")
        return None
    key = keys.pop()
    if item["target"] not in (None, key):
        # Retain a proven veto even if the supplied alignment was wrong.
        issues.extend(("target_conflict", "undetermined"))
    return key


def _ratio(name, numerator, denominator):
    minimum = THRESHOLDS[name]
    return {
        "numerator": numerator, "denominator": denominator,
        "value": numerator / denominator if denominator else None,
        "threshold": minimum / 100 if minimum is not None else None,
        "met": (100 * numerator >= minimum * denominator
                if denominator and minimum is not None else None),
    }


class _Ledger:
    def __init__(self):
        self.groups = defaultdict(_counts)
        self.blocks = Counter(dict.fromkeys(BLOCKS, 0))
        self.execution = Counter(dict.fromkeys((*STATES, "expected", "ran", "empty"), 0))
        self.questions = {s: {"hit": 0, "wrong": 0, "missed": 0} for s in STATUSES["question"]}
        self.samples = {key: set() for key in MINIMUM}
        self.drafts = Counter(dict.fromkeys(("before_merge", "after_merge", *CRITERIA), 0))
        self.clauses = Counter(dict.fromkeys(("positive", "negative", "negative_misbound",
                                             "negative_bindings"), 0))
        self.chains = defaultdict(lambda: Counter(dict.fromkeys((
            "expected", "matched", "wrong", "missed", "revived", "display", "rejected",
            "written", "attempts", "wrong_confirmations"), 0)))
        self.tasks = []

    def _denominators(self, row, answers, counts):
        clause = None
        for answer in answers.values():
            kind, status = answer["kind"], answer["status"]
            subject = (row["group"], *(answer[k] for k in SCOPE))
            if kind == "question" and status != "not_question":
                identity = (*subject, answer["lifecycle"])
                self.samples["questions"].add(identity)
                if answer["high"]:
                    self.samples["high"].add(identity)
                    counts["high_recall"][1] += 1
            elif kind == "clause":
                clause = answer
                self.samples[status].add(subject)
                self.clauses[status] += 1
                if status == "positive":
                    counts["top3"][1] += 1
                    counts["direct_coverage"][1] += 1
            elif kind == "decision":
                self.chains[answer["chain"]]["expected"] += 1
        return clause

    def _question(self, item, answer, pair, counts, high_hits):
        status, key = item["status"], pair["target"]
        correct = pair["located"] and status == answer.get("status")
        if status in ("answered", "possible"):
            reply = set(item.get("reply_evidence", []))
            correct = correct and bool(reply) and reply.issubset(answer["reply_evidence"])
            if not reply:
                pair["issues"].append("no_evidence")
            if status == "answered" and not correct and (
                    not reply or "ambiguous_source" not in pair["issues"]):
                pair["issues"].append("false_closure")
        if item["high"]:
            # Main-list retrieval and the reply classification are distinct.
            high_hit = (pair["located"] and answer["high"] and key not in high_hits
                        and status in ("pending", "possible"))
            counts["high_precision"][1] += 1
            if high_hit:
                high_hits.add(key)
                counts["high_precision"][0] += 1
                counts["high_recall"][0] += 1
            else:
                pair["issues"].append("high_false_positive")
            pair["high_hit"] = high_hit
        self.questions[status]["hit" if correct and not pair["duplicate"] else "wrong"] += 1
        return correct

    def _case(self, item, answer, pair, counts):
        counts["case_coverage"][1] += 1
        aligned = pair["located"] and all(item[k] == answer[k] for k in CASE_KEYS)
        correct = aligned and item["status"] == answer.get("status")
        if item["status"] == "testable":
            self.samples["testable_cases"].add(tuple(item[k] for k in CASE_KEYS))
            counts["case_coverage"][0] += 1
            counts["case_completeness"][1] += 1
            for criterion in CRITERIA:
                valid = item["criteria"][criterion] and answer.get("criteria", {}).get(criterion)
                if not valid or (criterion == "evidence" and not aligned):
                    self.drafts[criterion] += 1
                    pair["issues"].append("missing_" + criterion)
            correct = correct and not pair["issues"]
            counts["case_completeness"][0] += int(correct and not pair["duplicate"])
        return correct

    def _decision(self, item, answer, pair):
        chain, status, action = self.chains[item["chain"]], item["status"], item["action"]
        if answer and not set(answer["related"]).issubset(item["evidence"]):
            pair["located"] = False
            pair["issues"].append("no_evidence")
        correct = (pair["located"] and status == answer.get("status")
                   and item["chain"] == answer["chain"])
        chain["matched" if correct and not pair["duplicate"] else "wrong"] += 1
        chain[action] += 1
        chain["attempts"] += int(action != "display")
        if status == "current" and answer.get("status") == "withdrawn":
            chain["revived"] += 1
            pair["issues"].append("revived")
        if action == "written":
            if not item["confirmed"]:
                pair["issues"].append("unconfirmed_write")
            if not (correct and item["confirmed"] and status == "current"):
                chain["wrong_confirmations"] += 1
                pair["issues"].append("wrong_confirmation")
        return correct

    def add(self, row, answers, before, after):
        counts = self.groups[row["group"]]
        state = row["state"]
        self.execution["expected"] += 1
        self.execution[state] += 1
        self.execution["ran"] += int(state != "missing")
        self.execution["empty"] += int(state == "ok" and not row["items"])
        self.drafts.update(before_merge=before, after_merge=after)
        pairs = []
        matched = set()
        high_hits = set()
        clause = self._denominators(row, answers, counts)
        index = _source_index(answers)

        # The UI exposes direct bindings first. Never promote a later correct
        # locator by testing it against the answer before assigning ranks.
        ranked = [i["id"] for s in ("direct", "weak") for i in row["items"]
                  if i["kind"] == "clause" and i["status"] == s and i["evidence"]]
        ranks = {key: rank for rank, key in enumerate(ranked, 1)}
        direct_hit = False
        top_hit = False
        negative_bindings = 0
        lacks_evidence = False
        undetermined = False
        for item in row["items"]:
            key, kind, status = item["target"], item["kind"], item["status"]
            issues = []
            evidence = set(item["evidence"])
            if kind in ("decision", "question"):
                key = _source_target(item, evidence, answers, index, issues)
            answer = answers.get(key, {})
            sources = set(answer.get("evidence", ()))
            located = (not issues and bool(evidence & sources)
                       and evidence <= sources.union(answer.get("related", ())))
            if kind == "decision" and not located:
                issues.append("undetermined")
            duplicate = key in matched
            pair = {"output": item["id"], "target": key, "kind": kind, "status": status,
                    "duplicate": duplicate, "located": located, "issues": issues}
            if key != item["target"]:
                pair["provided_target"] = item["target"]
            pairs.append(pair)
            if item.get("unsupported_quote") or (status == "direct" and not evidence):
                issues.append("unsupported_quote")
            if not evidence and (kind != "clause" or status in ("direct", "weak")):
                issues.append("no_evidence")
            if kind == "question":
                correct = self._question(item, answer, pair, counts, high_hits)
            elif kind == "clause":
                rank = ranks.get(item["id"])
                pair["rank"] = rank
                pair["located"] = rank is not None
                valid = (rank is not None and evidence.issubset(answer.get("accepted", ()))
                         and not item.get("cross_object") and not item.get("unsupported_quote"))
                correct = valid and rank <= 3
                if correct:
                    top_hit = True
                elif valid:
                    issues.append("outside_top3")
                if status == "direct":
                    if clause:
                        self.samples["direct_tasks"].add((row["group"], *(clause[k] for k in SCOPE)))
                    counts["direct_precision"][1] += 1
                    if item.get("cross_object"):
                        issues.append("cross_object")
                    pair["direct_hit"] = valid and not direct_hit
                    if pair["direct_hit"]:
                        direct_hit = True
                    else:
                        issues.append("misbound")
                    if clause and clause["status"] == "negative":
                        negative_bindings += 1
            elif kind == "case":
                correct = self._case(item, answer, pair, counts)
            else:
                correct = self._decision(item, answer, pair)
            if correct and not duplicate:
                matched.add(key)
            elif status not in ("internal", "expired", "hint", "title"):
                issues.append("duplicate" if duplicate and correct else "mismatch")
            pair["hit"] = correct and not duplicate
            pair["issues"] = list(dict.fromkeys(issues))
            self.blocks.update(k for k in pair["issues"] if k in BLOCKS)
            lacks_evidence |= "no_evidence" in issues
            undetermined |= "undetermined" in issues
        self.execution["no_evidence"] += int(lacks_evidence and state != "no_evidence")
        self.execution["undetermined"] += int(undetermined and state != "undetermined")
        counts["top3"][0] += int(top_hit)
        counts["direct_precision"][0] += int(direct_hit)
        counts["direct_coverage"][0] += int(direct_hit)
        self.clauses["negative_bindings"] += negative_bindings
        self.clauses["negative_misbound"] += int(negative_bindings > 0)
        omitted = []
        high_missed = []
        for key, answer in answers.items():
            if answer.get("high") and key not in high_hits:
                high_missed.append(key)
            if key in matched or answer["status"] == "negative":
                continue
            omitted.append(key)
            if answer["kind"] == "question":
                self.questions[answer["status"]]["missed"] += 1
            elif answer["kind"] == "decision":
                self.chains[answer["chain"]]["missed"] += 1
        self.tasks.append({"id": row["id"], "group": row["group"], "state": state,
                           "pairs": pairs, "omitted": omitted, "high_missed": high_missed})

    def report(self, gold):
        check(self.tasks, "no_holdout")
        missing = [key for key in STATES if key != "ok" and self.execution[key]]
        failures = [key for key in BLOCKS if self.blocks[key]]
        support = {}
        for key, minimum in MINIMUM.items():
            n = len(self.samples[key])
            support[key] = {"count": n, "minimum": minimum, "gap": max(0, minimum - n)}
            if n < minimum:
                missing.append("support_" + key)
        ratios = {}
        for name, minimum in THRESHOLDS.items():
            nums, dens = zip(*(group[name] for group in self.groups.values()))
            ratios[name] = metric = _ratio(name, sum(nums), sum(dens))
            if metric["met"] is False:
                failures.append(name)
            elif minimum is not None and metric["met"] is None:
                missing.append("undefined_" + name)
        for chain in self.chains.values():
            chain["consistent"] = bool(chain["expected"] and not chain["wrong"] and not chain["missed"])
        return sealed({
            **header(gold), "manifest_seal": gold["manifest_seal"], "gold_seal": gold["seal"],
            "pilot_eligible": False, "failures": failures, "missing": missing,
            "hard_blocks": self.blocks, "execution": self.execution, "support": support,
            "ratios": ratios, "groups": dict(self.groups), "questions": self.questions,
            "clauses": self.clauses, "drafts": self.drafts, "chains": dict(self.chains),
            "tasks": self.tasks,
        })


def score(gold, outputs):
    """Audit frozen synthetic answers against independent anonymous UI observations."""
    ledger = _Ledger()
    for args in _inputs(gold, outputs):
        ledger.add(*args)
    return ledger.report(gold)


if __name__ == "__main__":
    run_cli(score, "gold", "outputs")
