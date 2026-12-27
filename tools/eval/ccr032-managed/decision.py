"""A21 engineering verdict. Authorizations are independent management reads.

There is no signing function. No verdict from this lane can enable a trial.
"""
from collections import Counter

from wire import encode, fields, ident, integer, require, sha

# Exact rows of the 19 + 17 + 16 matrix, not caller-provided totals.
ALL = tuple(f"B{phase}-{number:02d}-{letter}"
            for phase, groups in enumerate(((4, 3, 4, 2, 3, 3), (2, 3, 2, 3, 3, 4),
                                            (3, 2, 4, 2, 3, 2)), 1)
            for number, size in enumerate(groups, 1) for letter in "ABCD"[:size])
CURRENT = ("B3-01-B", "B3-01-C", "B3-02-A", "B3-03-C", "B3-03-D",
           "B3-04-B", "B3-05-B", "B3-06-A")
UPSTREAM = tuple(key for key in ALL if key not in CURRENT)
PASS, GAP, FAIL = "PASS", "NOT_EXECUTED", "FAIL"


def _outcome(gaps, failures):
    return FAIL if failures else GAP if gaps else PASS


def verify_board(controller, board, roles):
    fields(board, "batch run epoch chief audience_ref upstream risks withdrawal_ref independence")
    # B3-01-B requires a separately authorized withdrawal exercise. E checks
    # only for its management receipt, never simulates a real-person signoff.
    if board["withdrawal_ref"] is not None:
        ident(board["withdrawal_ref"])
    # EVIDENCE §4.3: V did not implement or score the first pass. The protected
    # management record (not a desk assertion) must cover these exact parties.
    proof = fields(board["independence"], "v_ref q_ref proof_ref")
    require(proof["v_ref"] == roles["V"] != roles["Q"] == proof["q_ref"], "DENIED")
    if proof["proof_ref"] is not None:
        ident(proof["proof_ref"])
    require((board["batch"], board["run"], integer(board["epoch"], 1)) ==
            (controller.batch, controller.run, controller.epoch), "DENIED")
    require(controller.check_approver(ident(board["chief"])) is True and
            board["chief"] not in roles.values(), "DENIED")
    ident(board["audience_ref"])
    require(type(board["upstream"]) is list and type(board["risks"]) is list)
    risks = set()
    for risk in board["risks"]:
        fields(risk, "risk_ref level state")
        require(ident(risk["risk_ref"]) not in risks and
                risk["level"] in ("blocker", "high", "medium", "low") and
                risk["state"] in ("open", "closed"))
        risks.add(risk["risk_ref"])
    return risks


def signature(c, ref, authorization, board, *, role, content, v_time=None):
    """Check current signatory and the precise decision before using the receipt."""
    action, decision = (("reconcile", "sealed") if v_time is None else ("report", content["status"]))
    kind = "review_lock" if v_time is None else "verdict"
    fields(authorization, "batch run epoch stage_no actor action signed_at signoff")
    sign = fields(authorization["signoff"],
                  "scope_ref parents decision risk_refs audience_ref valid_until receipt_ref")
    expected = c.stages.ticket_parents(kind)
    now, issued = c.now(), integer(authorization["signed_at"])
    lower = max(c.stages.receipt(k)["committed_at"] for k in
                (("timing_lock", "quality_lock") if v_time is None else ("review_lock",)))
    require(authorization["actor"] == role and authorization["action"] == action and
            (authorization["batch"], authorization["run"], integer(authorization["epoch"])) ==
            (c.batch, c.run, c.epoch) and integer(authorization["stage_no"]) >
            c.stages.receipt("timing_lock" if v_time is None else "review_lock")["stage_no"],
            "DENIED")
    require(sign["receipt_ref"] == ident(ref) and sign["parents"] == expected
            and sign["scope_ref"] == sha(encode(content)) and sign["decision"] == decision
            and sign["audience_ref"] == board["audience_ref"]
            and sign["risk_refs"] == [r["risk_ref"] for r in board["risks"]]
            and lower <= issued <= now < integer(sign["valid_until"]) <= c.stops.window.deadline
            and (v_time is None or v_time <= issued), "DENIED")
    return issued


def adjudicate(version, board, quality, tracks, timing, differences):
    """Version-bound 52-row disposition. A reliable failure always dominates a gap."""
    missing, failures, status, evidence = set(), set(), {}, set()
    for entry in board["upstream"]:
        fields(entry, "case build_ref evidence_ref first_status status")
        key = ident(entry["case"])
        require(key in UPSTREAM and key not in status, "CONFLICT")
        states = [entry["first_status"], entry["status"]]
        require(all(v in (PASS, FAIL, GAP) for v in states))
        proof = entry["evidence_ref"]
        if proof is not None:
            require(ident(proof) not in evidence, "CONFLICT")
            evidence.add(proof)
        if proof is None or entry["build_ref"] != version:
            status[key] = GAP
            missing.add("upstream_evidence" if proof is None else "build_drift")
        else:
            status[key] = FAIL if FAIL in states else states[-1]
    for key in UPSTREAM:
        code = status.setdefault(key, GAP)
        if code == GAP:
            missing.add(key)
        if code == FAIL:
            failures.add(key)
    for risk in board["risks"]:
        if risk["level"] in ("blocker", "high") and risk["state"] == "open":
            missing.add("unresolved_" + risk["level"])

    for result in (quality, tracks, timing):
        missing.update(result["missing"])
        failures.update(result["failures"])
    if differences:
        failures.add("discrepancy")

    # Admission and adjudication are independently reconstructed before this function.
    # An incomplete published object never enters this path.
    metrics = quality["metrics"]
    def metric_state(keys, support):
        gaps = quality["missing"]
        return _outcome(any(k in gaps for k in (*keys, *support, "execution")),
                        any(metrics[k]["met"] is False for k in keys))

    sample = ("meetings", "chains", "questions", "positive", "negative", "high", "cases")
    if not board.get("withdrawal_ref"):
        missing.add("withdrawal_proof")
    if not board.get("independence", {}).get("proof_ref"):
        missing.add("independence_proof")
    status[CURRENT[0]] = _outcome("withdrawal_proof" in missing, False)
    status[CURRENT[1]] = _outcome(set(quality["missing"]).intersection(sample), False)
    status[CURRENT[2]] = PASS
    status[CURRENT[3]] = metric_state(("high_precision", "high_recall", "top3", "direct_precision"),
                                     ("direct_tasks", "unknown_quote"))
    status[CURRENT[4]] = metric_state(("case_completeness",), ("testable_cases", "before_merge"))
    if "inequivalent" in quality["failures"]:
        status[CURRENT[4]] = FAIL
    status[CURRENT[5]] = timing["status"]
    status[CURRENT[6]] = _outcome(tracks["missing"] or
                                  {"safety", "safety_evidence"}.intersection(quality["missing"]),
                                  tracks["failures"] or any(r["errors"] for r in quality["hard"].values())
                                  or "write" in quality["failures"])
    for key in CURRENT[:-1]:
        if status[key] == FAIL:
            failures.add(key)
        if status[key] == GAP:
            missing.add(key)
    outcome = status[CURRENT[-1]] = _outcome(missing, failures)
    counts = Counter(k[:2] for k in ALL if status[k] == PASS)
    return dict(mode="E", build_ref=version, status=outcome,
                recommendation="exercise_only" if outcome == PASS else "withheld",
                rows={key: status[key] for key in ALL},
                passed={"G1": counts["B1"], "G2": counts["B2"], "B3": counts["B3"]},
                failures=sorted(failures), missing=sorted(missing), differences=differences)
