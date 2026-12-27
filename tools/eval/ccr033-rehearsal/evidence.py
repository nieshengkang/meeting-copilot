"""05.6 restricted receipt collation only. No originals or route for signing 05.7."""
from ledger import _history
from signoff import risks
from wire import encode, fields, ident, integer, require, sha
from witness import Witness

_CHECKS = [f"32-{i:02d}-W" for i in range(1, 15)]
_ADMISSION = {"32-01-W", "32-02-W", "32-03-W", "32-08-W", "32-05-W"}
_QUALIFICATION = {"32-05-W", "32-08-W", "32-11-W"}
_FULL = set(_CHECKS) - {"32-01-W", "32-04-W", "32-14-W"}
_EXPECTED = {"positive": "observed", "negative": "denied", "fault": "stopped",
             "silence": "isolated", "exit": "cleared"}
_BATCH = "batch run epoch version scope baseline exit_ref"
# Minimum distinct late drills from RUNBOOK §1. The frozen matrix may require more.
_DRILLS = {"wrong_ticket": ("32-07-W", "negative"),
           "disconnect": ("32-10-W", "fault"),
           "early_compare": ("32-12-W", "negative"),
           "wrong_signature": ("32-13-W", "negative")}


def _required(runs):
    """A pilot, its qualification and the full run have non-interchangeable evidence."""
    needed = {k: set() for k in _CHECKS}
    for check in _ADMISSION:
        needed[check].update(((None, "admission_positive"), (None, "admission_negative")))
    needed["32-03-W"].add((None, "cold_recovery"))
    needed["32-04-W"].update(((None, "foundation_fault"), (None, "foundation_silence"),
                              (None, "late_stop")))
    for batch, (run, _, _) in runs.items():
        phase, trigger = run["phase"], run["trigger"]
        needed["32-14-W"].add((batch, "exit"))
        if phase == "full":
            for check in _FULL:
                needed[check].add((batch, "full_positive"))
        elif phase == "qualification":
            for check in _QUALIFICATION:
                needed[check].add((batch, "qualification_positive"))
        elif trigger == "stop":
            needed["32-04-W"].add((batch, "stop"))
        elif phase == "fault":
            check, _ = _DRILLS[trigger]
            needed[check].add((batch, trigger))
    return needed


def _match(case, run, prior, needed, triggered):
    """The approved prefix was validated by ledger._history. Bind each use to that run."""
    check, kind = case["check"], case["kind"]
    batch, phase = run["batch"], run["phase"]
    trigger = case["trigger"]
    require((check == "32-14-W") == (kind == "exit"))
    if kind == "exit":
        require(trigger is None and (batch, "exit") in needed, "CONFLICT")
        needed.remove((batch, "exit"))
        return
    if trigger is not None:
        require(trigger == run["trigger"] and prior["outcome"] == "trigger_verified"
                and batch not in triggered, "CONFLICT")
        if trigger == "stop":
            require(check == "32-04-W" and kind in ("silence", "fault"), "CONFLICT")
            needed.discard((None, "foundation_" + kind if phase == "foundation" else "late_stop"))
        else:
            require(phase == "fault" and _DRILLS[trigger] == (check, kind), "CONFLICT")
        needed.remove((batch, trigger))
        triggered.add(batch)
        return
    require(kind in ("positive", "negative"), "CONFLICT")
    if phase == "foundation":
        require(check in _ADMISSION, "CONFLICT")
        if run["trigger"] is None:
            needed.discard((None, "admission_" + kind))
        elif check == "32-03-W" and kind == "negative":
            # A denied business read after cold recovery cannot be an admission check.
            needed.discard((None, "cold_recovery"))
    elif phase == "qualification":
        require(check in _QUALIFICATION and ident(prior["qualification_ref"]), "CONFLICT")
        needed.discard((batch, "qualification_" + kind))
    elif phase == "full":
        needed.discard((batch, "full_" + kind))


def _status(failures, gaps):
    return "FAIL" if failures else "NOT_EXECUTED" if gaps else "PASS"


def _table(w, plan_ref, batches):
    catalog = fields(w.call("inventory", purpose="exit_catalog", plan_ref=plan_ref), "plan prior")
    plan = catalog["plan"]
    require(plan["plan_ref"] == plan_ref and plan["device_ref"] == w.domain["device_ref"])
    runs, _, _ = _history(catalog, len(plan["runs"]), w.cleanup_now())
    require(type(batches) is list and len(batches) == len(runs))
    registered = {}
    for run, row, prior in zip(runs, batches, catalog["prior"], strict=True):
        fields(row, _BATCH)
        require(encode(row) == encode({k:prior[k] for k in row}), "CONFLICT")
        registered[run["batch"]] = run, row, prior
    local = [run for run in runs if all(run[k] == w.domain[k] for k in
                                        ("batch", "run", "epoch", "version"))]
    # A stopped earlier prefix cannot stand in for a reported full run.
    require(len(local) == 1 and len(local[0]["prefix"]) == w.seq, "CONFLICT")
    return catalog, registered


def _case(w, spec, binding, marks, cutoff):
    """The observation and the independent assessment are different custodians."""
    item = w.call("inventory", purpose="environment_case", binding=binding)
    fields(item, "binding measurement review")
    require(encode(item["binding"]) == encode(binding), "CONFLICT")
    measured, signed = item["measurement"], item["review"]
    failures, gaps = set(), set()
    if measured is None:
        require(signed is None)
        return set(), {"absent"}, None
    fields(measured, "receipt manager observed error validity origin missing violations exercise")
    receipt = ident(measured["receipt"])
    require(receipt not in marks and measured["manager"] == spec["manager"], "CONFLICT")
    marks.add(receipt)
    code = binding["case"]
    kind = code["kind"]
    active = measured["validity"]
    require(active in ("current", "revoked", "expired"))
    require(measured["exercise"] in (None, "PASS", "NOT_EXECUTED", "FAIL"))
    # A failed synthetic business example is an observation. It does not
    # establish that an environmental control failed.
    missing, violations = integer(measured["missing"]), integer(measured["violations"])
    actual = measured["observed"]
    require(actual in (*_EXPECTED.values(), "exposed", "late", "residual", "unexpected", None))
    if active != "current":
        gaps.add("invalidated")
    elif measured["origin"] != ("exit" if kind == "exit" else "independent"):
        gaps.add("origin")
    else:
        if missing or actual is None:
            gaps.add("incomplete")
        if violations or actual is not None and actual != code["expected"]:
            failures.add("violation")
        if kind == "silence":
            limits = measured["error"]
            if limits is None:
                gaps.add("clock")
            else:
                fields(limits, "lower_ms upper_ms")
                low = integer(limits["lower_ms"])
                high = integer(limits["upper_ms"])
                require(low <= high)
                if low > 1000:
                    failures.add("late")
                elif high > 1000:
                    gaps.add("clock")
        else:
            require(measured["error"] is None)
    expiry = None
    if signed is None:
        gaps.add("unreviewed")
    else:
        fields(signed, "reviewer receipt basis opinion at expires")
        require(ident(signed["receipt"]) not in marks and signed["reviewer"] == spec["reviewer"])
        marks.add(signed["receipt"])
        require(signed["basis"] == sha(encode(dict(binding=binding, measurement=measured))))
        require(signed["opinion"] in ("accepted", "rejected", "incomplete"))
        require(cutoff <= integer(signed["at"]) <= w.cleanup_now().lower)
        expiry = integer(signed["expires"])
        if signed["opinion"] != "accepted":
            gaps.add("unreviewed")
    return failures, gaps, expiry


def review(w, plan_ref, batches, *, expected):
    """Join only the frozen cases for these exited runs to the retained W receipts."""
    require(type(w) is Witness and w.closed and w.anchor["stop_seq"], "DENIED")
    catalog, runs = _table(w, ident(plan_ref), batches)
    require(encode(catalog) == encode(expected), "CONFLICT")
    plan = catalog["plan"]
    request = dict(purpose="environment_plan", plan_ref=plan_ref, catalog=sha(encode(catalog)))
    spec = w.call("inventory", **request)
    fields(spec, "mode phase baseline plan_ref plan_digest frozen_at retained_until retain_ref "
                 "manager reviewer chief independence_ref snapshot cases risks")
    require(spec["mode"] == "W" and spec["phase"] == "05.6" and spec["plan_ref"] == plan_ref
            and spec["baseline"] == plan["baseline"] and
            spec["plan_digest"] == sha(encode(plan)), "DENIED")
    require(len({ident(spec[k]) for k in ("manager","reviewer","chief")}) == 3)
    require(ident(spec["independence_ref"]) and ident(spec["snapshot"]) and ident(spec["retain_ref"]))
    require(plan["approved"] <= integer(spec["frozen_at"]) <= catalog["prior"][0]["started"])
    until = min(integer(spec["retained_until"]), plan["until"])
    w.cleanup_now().check(spec["frozen_at"], until)
    missing_risks = risks(spec["risks"])
    rows = {k:dict(cases=0, covered=0, missing=set(), failures=set()) for k in _CHECKS}
    pending = _required(runs)
    seen, triggered, used = set(), set(), set()
    results = []
    cases = spec["cases"]
    require(type(cases) is list)
    for case in cases:
        fields(case, "check scenario batch run scenario_ref kind expected trigger")
        check, kind, batch = case["check"], case["kind"], ident(case["batch"])
        require(check in rows and batch in runs and kind in _EXPECTED and
                case["expected"] == _EXPECTED[kind], "DENIED")
        approved, row, prior = runs[batch]
        require(case["run"] == row["run"] and case["scenario_ref"] == approved["scenario_ref"])
        identity = check, ident(case["scenario"]), row["scope"]
        require(identity not in used, "CONFLICT")
        used.add(identity)
        _match(case, approved, prior, pending[check], triggered)
        binding = dict(plan_ref=plan_ref, snapshot=spec["snapshot"], baseline=plan["baseline"],
                       plan_digest=spec["plan_digest"], phase=approved["phase"],
                       prefix=approved["prefix"], qualification_ref=prior["qualification_ref"],
                       approval_ref=approved["approval_ref"], retained=spec["retain_ref"],
                       run=row, evidence_ref=prior["evidence_ref"], case=case)
        results.append((check, *_case(w, spec, binding, seen, prior["finished"])))
    require(encode(spec) == encode(w.call("inventory", **request)), "CONFLICT")
    require(encode(_table(w, plan_ref, batches)[0]) == encode(expected), "CONFLICT")
    # Signatures must still cover the common decision cut, including the last
    # management read. Expiry removes coverage, never a measured violation.
    cut = w.cleanup_now()
    cut.check(spec["frozen_at"], until)
    for check, fail, gaps, expiry in results:
        if expiry is not None and expiry <= cut.upper:
            gaps.add("unreviewed")
        record = rows[check]
        record["cases"] += 1
        record["covered"] += int(not gaps and not fail)
        record["failures"].update(fail)
        record["missing"].update(gaps)
    for check, row in rows.items():
        row["missing"].update(label for _, label in pending[check])
        row.update(status=_status(row["failures"], row["missing"]),
                   failures=sorted(row["failures"]), missing=sorted(row["missing"]))
    ready = all(x["status"] == "PASS" for x in rows.values()) and not missing_risks
    return dict(mode="W", phase="05.6", rows=rows, opinion="pending" if ready else "withheld",
                risks=sorted(missing_risks), real_verdict="NOT_EXECUTED", release=False)
