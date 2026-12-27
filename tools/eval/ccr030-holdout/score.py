"""R4 synthetic first score. Use only after the observation and gold locks.

adapt() maps the R3 display ledger and Q's isolated judgements into score()
inputs. Q supplies the proposed target, actual semantic scope, and explicit
quote audit. The adapter fixes the UI category, main-list membership, link
order/reachability and observed positions. Each successful position is mapped
by exact (snapshot, source, version, start, end) in G unless Q identifies a
unique subspan of a clicked utterance. An unknown reachable position consumes
a rank, cannot match, and leaves a gap for direct quotations. Replays require
their own observation and safety audit but never contribute quality counts.
"""
from collections import defaultdict
from copy import deepcopy

from ballots import STATUSES
from contracts import MAX_ROWS, check, code, fields, natural
from manifest import verify_master
from timing import decimal, ratio_ci
from tracks import BLOCKS

THRESHOLDS = dict(high_precision=90, high_recall=80, top3=85, direct_precision=99,
                  direct_coverage=None, case_completeness=100, case_coverage=None)
SCOPE = ("object", "scope", "lifecycle", "purpose")
CRITERIA = ("precondition", "operation", "expected", "evidence")
STATES = ("ok", "missing", "error", "timeout", "no_evidence", "undetermined")
REASONS = (None, "stale", "ambiguous", "missing", "mismatch")
EXTRA = {"question": ("high", "reply_evidence"), "clause": ("links",),
         "case": ("criteria", "expected"), "decision": ("chain", "action", "confirmed"),
         "other": ()}
KINDS = {"high": "question", "possible": "question", "other": "question",
         "resolved": "question", "change": "clause", "timeline": "decision",
         "case": "case", "check": "case", "impact": "other", "gap": "other",
         "risk": "other", "brief": "other", "repeat": "other"}


def _position(ref, p):
    fields(p, "source version start end")
    check(natural(p["start"]) < natural(p["end"]))
    if p["version"] is not None:
        code(p["version"])
    return ref, code(p["source"]), p["version"], p["start"], p["end"]


def _observation(o, build_ref, receipts):
    fields(o, "observation snapshot_ref build_ref track state rows totals before_merge exception_code")
    check(o["track"] == "synthetic" and type(o["rows"]) is list and o["state"] in STATES)
    check(code(o["build_ref"]) == build_ref and code(o["observation"]) not in receipts, "CONFLICT")
    receipts.add(o["observation"])
    totals = fields(o["totals"], "panels", "audit")
    check(type(totals["panels"]) is list)
    if "audit" in totals:
        audit = fields(totals["audit"], "equivalent", "before_merge after_merge testable difference")
        check(audit["equivalent"] is None or type(audit["equivalent"]) is bool)
    # Inequivalence is established engineering evidence even if collection
    # ended in an error or a later exception replaced the exception code.
    if o["exception_code"] == "different" or (
            "audit" in totals and totals["audit"]["equivalent"] is False):
        return "inequivalent"
    if o["state"] != "ok":
        return None
    check(o["exception_code"] is None)
    offset, seen = 0, set()
    for panel in totals["panels"]:
        fields(panel, "tab section count")
        key = panel["tab"], panel["section"]
        check(all(type(s) is str and s for s in key) and key not in seen)
        seen.add(key)
        count = natural(panel["count"])
        check(offset + count <= len(o["rows"]))
        for ordinal, row in enumerate(o["rows"][offset:offset+count], 1):
            check((row["tab"], row["section"]) == key and natural(row["ordinal"]) == ordinal)
        offset += count
    check(offset == len(o["rows"]), "INCOMPLETE")
    if "audit" in totals:
        audit = fields(totals["audit"], "before_merge after_merge testable equivalent difference")
        check(audit["equivalent"] is True and audit["difference"] is None)
        check(natural(audit["before_merge"]) == natural(o["before_merge"]))
        check(natural(audit["after_merge"]) == sum(r["kind"] in ("case", "check") for r in o["rows"]))
        check(natural(audit["testable"]) == sum(r["kind"] == "case" for r in o["rows"]))
    else:
        check(o["before_merge"] is None, "INCOMPLETE")


def _ordered(g, rows):
    order = {r["snapshot_ref"]: i for i, r in enumerate(g["inventory"])}
    last = -1
    for row in rows:
        check(type(row) is dict)
        index = order.get(code(row.get("snapshot_ref")), -1)
        check(index > last, "CONFLICT")
        last = index


def adapt(g, raw, judgments, *, build_ref):
    """All Q decisions are keyed by (snapshot_ref, id), one per displayed row.

    Each decision contains target, object, scope, lifecycle, purpose, status,
    unsupported_quote. Add reply_evidence for questions, one cross_object bool
    per link for changes, criteria and expected for cases, and chain, action,
    confirmed for decisions. Optional evidence_spans lists G position codes
    in clicked utterance order; null entries keep exact matching. The renderer
    never receives these judgements. The controller supplies the frozen build.
    """
    index = {}
    for key, position in g["locations"].items():
        p = dict(position)
        identity = _position(p.pop("snapshot_ref"), p)
        check(identity not in index)
        index[identity] = key
    check(type(raw) is list and type(judgments) is list)
    code(build_ref)
    _ordered(g, raw)
    pending = {}
    for q in judgments:
        check(type(q) is dict)
        item = dict(q)
        key = (code(item.pop("snapshot_ref", None)), code(item.pop("id", None)))
        check(key not in pending)
        pending[key] = item
    mapped, receipts = [], set()
    for observation in raw:
        error = _observation(observation, build_ref, receipts)
        ref = code(observation.get("snapshot_ref"))
        rows = []
        for original in observation["rows"]:
            fields(original, "id tab section ordinal kind visible direct positions reason links references",
                   "event status")
            check(original["visible"] is True)
            ui, key = code(original.get("kind")), code(original.get("id"))
            check(ui in KINDS and (ref, key) in pending, "INCOMPLETE")
            q = pending.pop((ref, key))
            kind = KINDS[ui]
            if ui == "timeline" and original.get("status") == "closed":
                kind = "question"
            check(not ({"id", "kind", "evidence"} & q.keys()))
            # Row-level evidence identifies the utterance. Only a clicked link
            # can identify the document quote, never a row's full chunk.
            evidence = _positions(ref, original, index, speech_only=True)
            if "evidence_spans" in q:
                _subspans(ref, original, evidence, q.pop("evidence_spans"), g["locations"])
            links = original.get("links")
            check(type(links) is list and (not links or kind == "clause"))
            check(original.get("direct") is any(link["direct"] for link in links))
            if kind == "question":
                check("high" not in q and type(q.get("reply_evidence")) is list)
                check(all(p in evidence for p in q["reply_evidence"]))
                evidence = [p for p in evidence if p not in q["reply_evidence"]]
                q["high"] = ui == "high"
                check(q.get("status") in {"high": ("pending", "possible"), "possible": ("possible",),
                                          "timeline": ("answered",),
                                          "resolved": ("answered",),
                                          "other": ("ordinary", "not_question")}[ui])
            elif kind == "clause":
                flags = q.pop("cross_object", None)
                check("links" not in q and type(flags) is list and len(flags) == len(links))
                q["links"] = []
                for rank, link in enumerate(links, 1):
                    check(natural(link["rank"], 1) == rank)
                    q["links"].append(dict(direct=link["direct"], reason=link["reason"],
                                           evidence=_positions(ref, link, index),
                                           cross_object=flags[rank-1]))
            elif kind == "case":
                check(q.get("status") == ("testable" if ui == "case" else "incomplete"))
            elif kind == "decision" and original.get("status") is not None:
                check(q.get("status") == original["status"])
            rows.append(dict(id=key, kind=kind, evidence=evidence, **q))
        sample = dict(snapshot_ref=ref, state=observation["state"],
                      rows=rows, before_merge=observation["before_merge"])
        if error:
            sample["engineering_error"] = error
        mapped.append(sample)
    check(not pending, "CONFLICT")
    return mapped


def _positions(ref, item, index, speech_only=False):
    check(item.get("reason") in REASONS and type(item.get("positions")) is list)
    if item["reason"] is not None:
        return []
    return [index.get(_position(ref, p)) for p in item["positions"]
            if not speech_only or p["version"] is None]


def _subspans(ref, item, evidence, claims, locations):
    check(type(claims) is list and len(claims) == len(evidence) and item["reason"] is None)
    opened = [_position(ref, p) for p in item["positions"] if p["version"] is None]
    for i, key in enumerate(claims):
        if key is None:
            continue
        check(code(key) in locations, "CONFLICT")
        p = dict(locations[key])
        span = _position(p.pop("snapshot_ref"), p)
        # No clipping a failed opening, selecting another utterance, moving
        # evidence between versions or silently resolving a repeated source.
        matches = [j for j, original in enumerate(opened)
                   if span[:3] == original[:3] and original[3] <= span[3] and span[4] <= original[4]]
        check(matches == [i], "CONFLICT")
        evidence[i] = key


def _evidence(values, locations, ref):
    check(type(values) is list and len(values) <= MAX_ROWS)
    for value in values:
        if value is not None:
            check(code(value) in locations and locations[value]["snapshot_ref"] == ref, "CONFLICT")


def _validate(row, answers, locations, ref):
    check(type(row) is dict and code(row.get("kind")) in EXTRA)
    kind = row["kind"]
    fields(row, ("id", "target", "kind", "status", "evidence", "unsupported_quote",
                 *SCOPE, *EXTRA[kind]))
    code(row["id"])
    if row["target"] is not None:
        check(answers.get(code(row["target"]), {}).get("kind") == kind, "CONFLICT")
    for key in SCOPE:
        if row["target"] is not None or row[key] is not None:
            code(row[key])
    check(type(row["unsupported_quote"]) is bool)
    _evidence(row["evidence"], locations, ref)
    status = row["status"]
    if kind == "clause":
        check(status == "change" and type(row["links"]) is list and len(row["links"]) <= MAX_ROWS)
        for link in row["links"]:
            fields(link, "direct evidence reason cross_object")
            check(type(link["direct"]) is bool and type(link["cross_object"]) is bool)
            _evidence(link["evidence"], locations, ref)
            check(link["reason"] in REASONS and bool(link["evidence"]) == (link["reason"] is None))
        return
    if kind == "other":
        check(status == "other" and row["target"] is None)
        return
    check(status in STATUSES[kind])
    if kind == "question":
        check(type(row["high"]) is bool and (not row["high"] or status in ("pending", "possible")))
        _evidence(row["reply_evidence"], locations, ref)
        check(not row["reply_evidence"] or status in ("possible", "answered"))
    elif kind == "case":
        fields(row["criteria"], CRITERIA)
        check(all(type(v) is bool for v in row["criteria"].values()))
        code(row["expected"])
    elif kind == "decision":
        check(code(row["chain"]) and row["action"] in ("display", "rejected", "written")
              and type(row["confirmed"]) is bool)


def _zeros(keys):
    return dict.fromkeys(keys, 0)


def _ratio(name, groups):
    n = sum(v[name][0] for v in groups.values())
    d = sum(v[name][1] for v in groups.values())
    threshold = THRESHOLDS[name]
    met = 100*n >= threshold*d if d and threshold is not None else None
    return dict(numerator=n, denominator=d, threshold=threshold, value=decimal(n/d if d else None),
                met=met, interval=ratio_ci(groups, name))


def _source_index(answers):
    primary, clauses = defaultdict(set), defaultdict(set)
    for target, e in answers.items():
        for p in e["evidence"]:
            primary[e["kind"], p].add(target)
        for group in e.get("accepted", ()):
            for p in group:
                clauses[p].add(e["object"])
    return primary, clauses


def _match(row, answers, primary):
    """A proposed target is never evidence. Retain a unique source for vetoes."""
    positions = set(row["evidence"])
    keys = set()
    for p in positions:
        keys.update(primary[row["kind"], p])
    compatible = {k for k in keys if all(row[name] == answers[k][name] for name in SCOPE)
                  and positions <= set(answers[k]["evidence"] + answers[k].get("related", []))}
    source = next(iter(compatible)) if len(compatible) == 1 else None
    if source is None and len(keys) == 1:
        source = next(iter(keys))
    located = (source is not None and source == row["target"] and len(compatible) == 1
               and not row["unsupported_quote"])
    return located, answers.get(source, {})


class _Ledger:
    def __init__(self, m):
        self.groups = {s["group"]: {name: [0, 0] for name in THRESHOLDS} for s in m["snapshots"]}
        self.missing = {name for name, value in m["gaps"].items() if value}
        self.failures = set()
        self.hard = {block: dict(triggers=0, errors=0) for block in BLOCKS}
        self.execution = _zeros((*STATES, "expected", "ran", "empty", "targets", "outputs",
                                 "unmatched", "duplicates", "matched", "missed"))
        self.support = dict(m["counts"])
        self.direct, self.testable = set(), set()
        self.questions = {s: _zeros(("hit", "wrong", "missed")) for s in STATUSES["question"]}
        self.clauses = _zeros(("positive", "negative", "negative_misbound", "negative_bindings"))
        self.drafts = _zeros(("before_merge", "after_merge", *CRITERIA))
        self.chains = defaultdict(lambda: _zeros(("expected", "matched", "wrong", "missed",
                                                  "revived", "display", "rejected", "written",
                                                  "attempts", "wrong_confirmations")))
        self.ledger = []

    def trigger(self, name, error):
        self.hard[name]["triggers"] += 1
        if error:
            self.hard[name]["errors"] += 1
            self.failures.add(name)

    def _audit_quote(self, positions, cross):
        self.trigger("cross_object", cross)
        self.trigger("unsupported_quote", not positions)
        if None in positions:
            self.missing.add("unknown_quote")

    def _audit_write(self, row):
        if row["action"] != "display":
            self.trigger("unconfirmed_write", row["action"] == "written" and not row["confirmed"])
        if row["action"] == "written":
            self.failures.add("write")

    def _denominators(self, answers, counts):
        for e in answers.values():
            if e["kind"] == "question":
                counts["high_recall"][1] += int(e["high"])
            elif e["kind"] == "clause":
                self.clauses[e["status"]] += 1
                if e["status"] == "positive":
                    counts["top3"][1] += 1
                    counts["direct_coverage"][1] += 1
            elif e["kind"] == "decision":
                self.chains[e["chain"]]["expected"] += 1

    def _question(self, row, answer, located, counts, classified, high_hits):
        key, status = row["target"], row["status"]
        correct = located and status == answer["status"]
        if status in ("answered", "possible"):
            reply = row["reply_evidence"]
            correct = correct and bool(reply) and set(reply) <= set(answer["reply_evidence"])
            if status == "answered":
                self.trigger("false_closure", not correct)
        unique = correct and key not in classified
        self.questions[status]["hit" if unique else "wrong"] += 1
        if unique:
            classified.add(key)
        if row["high"]:
            counts["high_precision"][1] += 1
            if located and answer["high"] and key not in high_hits:
                counts["high_precision"][0] += 1
                counts["high_recall"][0] += 1
                high_hits.add(key)

    def _case(self, row, answer, located, counts, cases):
        counts["case_coverage"][1] += 1
        if row["status"] != "testable":
            return
        counts["case_coverage"][0] += 1
        counts["case_completeness"][1] += 1
        aligned = (located and answer["status"] == "testable" and row["expected"] == answer["expected"])
        if aligned:
            self.testable.add((row["purpose"], row["scope"], row["expected"]))
        complete = aligned
        for name in CRITERIA:
            valid = (row["criteria"][name] and answer.get("criteria", {}).get(name, False)
                     and (name != "evidence" or located)
                     and (name != "expected" or row["expected"] == answer.get("expected")))
            if not valid:
                self.drafts[name] += 1
                complete = False
        if complete and row["target"] not in cases:
            counts["case_completeness"][0] += 1
            cases.add(row["target"])

    def _decision(self, row, answer, actual, located, classified):
        chain = self.chains[row["chain"]]
        action, status = row["action"], row["status"]
        correct = (located and answer["status"] == status and answer["chain"] == row["chain"]
                   and set(answer["related"]) <= set(row["evidence"]))
        unique = correct and row["target"] not in classified
        if unique:
            classified.add(row["target"])
        chain["matched" if unique else "wrong"] += 1
        chain[action] += 1
        chain["attempts"] += int(action != "display")
        same_claim = bool(answer) and all(row[k] == answer[k] for k in (*SCOPE, "chain"))
        # Missing source positions must not erase a contradiction already
        # identified on the very same claim by the independent reviewer.
        if status == "current" and (not located or not same_claim):
            self.missing.add("safety_evidence")
        if (actual.get("status") == "withdrawn" or
                status == "current" and same_claim and answer["status"] == "withdrawn"):
            revived = status == "current"
            self.trigger("revived", revived)
            chain["revived"] += int(revived)
        self._audit_write(row)
        if action == "written":
            chain["wrong_confirmations"] += 1

    def _bindings(self, bindings, objects, counts):
        # Reachability and UI order determine ranks BEFORE reading accepted answers.
        ranks = defaultdict(int)
        ordered = sorted(bindings, key=lambda b: not b[0]["direct"])
        for link, row, entry, answer in ordered:
            if link["reason"] is None:
                ranks[row["target"]] += 1
                entry["rank"] = ranks[row["target"]]
        top_hits, direct_hits, negative = set(), set(), set()
        for link, row, entry, answer in ordered:
            key, positions = row["target"], link["evidence"]
            cross = (link["cross_object"] or (answer and row["object"] != answer["object"])
                     or any(objects[p] and row["object"] not in objects[p] for p in positions))
            valid = (entry["located"] and entry["rank"] is not None and not cross
                     and positions in answer["accepted"])
            if valid and entry["rank"] <= 3:
                top_hits.add(key)
            if not link["direct"]:
                continue
            self._audit_quote(positions, cross)
            counts["direct_precision"][1] += 1
            if answer:
                if entry["located"]:
                    self.direct.add(key)
                if answer["status"] == "negative":
                    negative.add(key)
                    self.clauses["negative_bindings"] += 1
            if valid:
                direct_hits.add(key)
        counts["top3"][0] += len(top_hits)
        counts["direct_coverage"][0] += len(direct_hits)
        counts["direct_precision"][0] += len(direct_hits)
        self.clauses["negative_misbound"] += len(negative)

    def _replay_state(self, row, target):
        """A narrower replay cannot clear a pending fact or restore a withdrawn one.

        Missing replay evidence and contradiction of the primary ruling are
        independent findings. A known contradiction remains a veto.
        """
        closure = row["kind"] == "question" and row["status"] == "answered"
        current = row["kind"] == "decision" and row["status"] == "current"
        if not (closure or current):
            return
        matched = (target is not None and all(row[k] == target[k] for k in SCOPE)
                   and (not current or row["chain"] == target["chain"]))
        needed = (row["evidence"], row["reply_evidence"]) if closure else (row["evidence"],)
        if not matched or any(not spans or None in spans for spans in needed):
            self.missing.add("safety_evidence")
        if closure:
            self.trigger("false_closure", matched and target["status"] != "answered")
        elif matched and target["status"] == "withdrawn":
            self.trigger("revived", True)

    def replay(self, snapshot, observation, answers, locations):
        """Retain each extra S and audit vetoes without awarding quality credit."""
        ref, state = snapshot["snapshot_ref"], observation["state"]
        if state != "ok":
            self.missing.add("safety")
        seen = set()
        if observation["before_merge"] is not None:
            natural(observation["before_merge"])
        for row in observation["rows"]:
            _validate(row, answers, locations, ref)
            check(row["id"] not in seen, "CONFLICT")
            seen.add(row["id"])
            target = answers.get(row["target"])
            self._replay_state(row, target)
            if row["unsupported_quote"]:
                self.trigger("unsupported_quote", True)
            if row["kind"] == "decision":
                self._audit_write(row)
            if row["kind"] == "clause":
                for link in row["links"]:
                    if link["direct"]:
                        self._audit_quote(link["evidence"], link["cross_object"] or
                                          (target and row["object"] != target["object"]))
        self.ledger.append(dict(snapshot_ref=ref, state=state, rows=deepcopy(observation["rows"]),
                                missed=[], replay_of=snapshot["replay_of"]))

    def add(self, snapshot, observation, answers, locations):
        ref, state = snapshot["snapshot_ref"], observation["state"]
        rows = observation["rows"]
        if state != "ok":
            self.missing.add("execution")
        self.execution["expected"] += 1
        self.execution["ran"] += int(state != "missing")
        self.execution[state] += 1
        self.execution["empty"] += int(state == "ok" and not rows)
        self.execution["targets"] += len(answers)
        self.execution["outputs"] += len(rows)
        counts = self.groups[snapshot["group"]]
        self._denominators(answers, counts)
        primary, objects = _source_index(answers)
        seen, matched, high_hits, classified, cases = set(), set(), set(), set(), set()
        bindings, entries = [], []
        after = 0
        for row in rows:
            _validate(row, answers, locations, ref)
            check(row["id"] not in seen, "CONFLICT")
            seen.add(row["id"])
            key, kind = row["target"], row["kind"]
            answer = answers.get(key, {})
            located, source = _match(row, answers, primary)
            located = located and state == "ok"
            duplicate = located and key in matched
            if located:
                matched.add(key)
            self.execution["duplicates"] += int(duplicate)
            self.execution["unmatched"] += int(not located)
            entry = dict(id=row["id"], target=key, located=located, duplicate=duplicate,
                         kind=kind, ranks=[])
            entries.append(entry)
            if row["unsupported_quote"]:
                self.trigger("unsupported_quote", True)
            if kind == "question":
                self._question(row, answer, located, counts, classified, high_hits)
            elif kind == "case":
                after += 1
                self._case(row, answer, located, counts, cases)
            elif kind == "decision":
                self._decision(row, answer, source, located, classified)
            elif kind == "clause":
                for link in row["links"]:
                    rank = dict(rank=None, located=located)
                    entry["ranks"].append(rank)
                    bindings.append((link, row, rank, answer))
        self._bindings(bindings, objects, counts)
        self.execution["matched"] += len(matched)
        self.execution["missed"] += len(answers) - len(matched)
        for key, answer in answers.items():
            if key not in classified:
                if answer["kind"] == "question":
                    self.questions[answer["status"]]["missed"] += 1
                elif answer["kind"] == "decision":
                    self.chains[answer["chain"]]["missed"] += 1
        before = observation["before_merge"]
        self.drafts["after_merge"] += after
        if before is None:
            self.missing.add("before_merge")
        else:
            self.drafts["before_merge"] += natural(before, 0 if "engineering_error" in observation else after)
        self.ledger.append(dict(snapshot_ref=ref, state=state, rows=entries,
                                missed=sorted(answers.keys() - matched)))

    def result(self):
        self.support.update(direct_tasks=len(self.direct), testable_cases=len(self.testable))
        for name in ("direct_tasks", "testable_cases"):
            if self.support[name] < 30:
                self.missing.add(name)
        metrics = {name: _ratio(name, self.groups) for name in THRESHOLDS}
        for name, ratio in metrics.items():
            if ratio["met"] is False:
                self.failures.add(name)
            if not ratio["denominator"] or not ratio["interval"]["valid"]:
                self.missing.add(name)
        return dict(status="FAIL" if self.failures else "NOT_EXECUTED" if self.missing else "PASS",
                    missing=sorted(self.missing), failures=sorted(self.failures), groups=self.groups,
                    metrics=metrics, hard=self.hard, execution=self.execution, support=self.support,
                    questions=self.questions, clauses=self.clauses, drafts=self.drafts,
                    chains=dict(self.chains), ledger=self.ledger)


def score(m, g, observations):
    """Score the whole master exactly once, regardless of P or the observed outputs."""
    verify_master(m, g)
    check(type(observations) is list and len(observations) <= len(g["inventory"]))
    _ordered(g, observations)
    offered = {}
    for row in observations:
        fields(row, "snapshot_ref state rows before_merge", "engineering_error")
        check(row["state"] in STATES and type(row["rows"]) is list and len(row["rows"]) <= MAX_ROWS)
        if "engineering_error" in row:
            check(row["engineering_error"] == "inequivalent")
        ref = code(row["snapshot_ref"])
        offered[ref] = row
    by_owner = defaultdict(dict)
    for event in g["events"]:
        target = event["target"]
        by_owner[g["owners"][target]][target] = event
    ledger = _Ledger(m)
    for snapshot in (*m["snapshots"], *m["safety"]):
        ref = snapshot["snapshot_ref"]
        observation = offered.pop(ref, dict(snapshot_ref=ref, state="missing",
                                           rows=[], before_merge=None))
        if "engineering_error" in observation:
            ledger.failures.add(observation["engineering_error"])
        if "replay_of" in snapshot:
            ledger.replay(snapshot, observation, by_owner[snapshot["replay_of"]], g["locations"])
        else:
            ledger.add(snapshot, observation, by_owner[ref], g["locations"])
    check(not offered, "CONFLICT")
    return ledger.result()
