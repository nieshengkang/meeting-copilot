"""Precommitted 05.3/05.5 run order. Cross-run data is receipt metadata only."""
from stages import ORDER
from wire import encode, fields, ident, integer, require, sha

_SEQUENCE = (ORDER, (ORDER[0], ORDER[2], ORDER[1], *ORDER[3:]))
_STEPS = ("foundation", "qualification", "fault", "full")
_UNIQUE = "batch run registration_ref root_ref cleanup_ref scenario_ref".split()


def _validate(plan, now):
    fields(plan, "plan_ref mode baseline device_ref build checklist approved until runs")
    require(plan["mode"] == "W" and plan["checklist"] == [f"32-{i:02d}-W" for i in range(1,15)])
    for key in ("plan_ref", "baseline", "device_ref", "build"):
        ident(plan[key])
    now.check(plan["approved"], plan["until"])
    runs = plan["runs"]
    require(type(runs) is list and runs)
    refs = set()
    phases, drills = [], set()
    required = dict(wrong_ticket=(9,13), early_compare=(10,), disconnect=(14,), wrong_signature=(19,))
    basic = []
    for row in runs:
        fields(row, "batch run registration_ref root_ref cleanup_ref scenario_ref "
                    "phase scope prefix approval_ref epoch version trigger")
        for key in _UNIQUE:
            require(ident(row[key]) not in refs, "CONFLICT")
            refs.add(row[key])
        ident(row["approval_ref"])
        for key in ("epoch", "version"):
            integer(row[key],1)
        step = row["phase"]
        phases.append(_STEPS.index(step) if step in _STEPS else -1)
        prefix = row["prefix"]
        require(type(prefix) is list and any(tuple(prefix)==p[:len(prefix)] for p in _SEQUENCE))
        require(row["scope"] == ("05.5" if step=="full" else "05.3"))
        if step in ("foundation","qualification"):
            require(not prefix)
            if step == "foundation":
                require(row["trigger"] in (None,"stop"))
                require(row["trigger"] == "stop" or "stop" not in basic)
                basic.append(row["trigger"])
            else:
                require(row["trigger"] is None)
        elif step == "fault":
            trigger = ident(row["trigger"])
            require(0 < len(prefix) < len(ORDER) and
                    (trigger == "stop" or len(prefix) in required.get(trigger, ())))
            drills.add(trigger)
        else:
            require(step == "full" and len(prefix)==len(ORDER) and row["trigger"] is None)
    require(None in basic and basic.count("stop") >= 2 and "stop" in drills and
            drills >= required.keys(), "INCOMPLETE")
    require(phases == sorted(phases) and set(phases)==set(range(4)))
    # A shared approval may cover a list of pilots, never the subsequent full run.
    require(not {r["approval_ref"] for r in runs if r["scope"]=="05.3"} &
            {r["approval_ref"] for r in runs if r["scope"]=="05.5"})
    return runs


def _prior(index, row, catalog, previous, latest, *, complete):
    """No borrowing a predecessor's prefix. Only independent exit/trigger receipts cross."""
    fields(previous, "batch run epoch version scope baseline exit_ref scenario_ref "
                     "started finished prefix outcome evidence_ref qualification_ref")
    for k in ("batch","run","epoch","version","scope","scenario_ref","prefix"):
        require(encode(dict(value=previous[k])) == encode(dict(value=row[k])), "CONFLICT")
    require(previous["baseline"] == catalog["baseline"])
    require(latest <= integer(previous["started"]) <= integer(previous["finished"])
            < catalog["until"])
    require(ident(previous["exit_ref"]) != ident(previous["evidence_ref"]))
    phase = row["phase"]
    if phase == "qualification":
        require(previous["outcome"] == "qualified" and ident(previous["qualification_ref"]))
    else:
        require(previous["qualification_ref"] is None)
        require(previous["outcome"] == ("completed" if phase=="full" else "trigger_verified"))
    if not complete:
        require(index < len(catalog["runs"])-1)
    return previous["finished"]


def _history(report, n, now):
    plan, prior = report["plan"], report["prior"]
    rows = _validate(plan, now)
    require(type(prior) is list and len(prior) == n <= len(rows))
    end, receipts, qualification = plan["approved"], set(), None
    for i, previous in enumerate(prior):
        end = _prior(i, rows[i], plan, previous, end, complete=n==len(rows))
        for key in ("exit_ref","evidence_ref","qualification_ref"):
            ref = previous[key]
            if ref is not None:
                require(ref not in receipts, "CONFLICT")
                receipts.add(ref)
        if previous["qualification_ref"]:
            qualification = previous["qualification_ref"]
    require(end <= now.lower)
    return rows, qualification, end


def admit(authority):
    data, _ = authority._registration()
    w, p, root = authority._w, data["plan"], data["root"]
    request = dict(purpose="scenario_plan", registration=p["registration_ref"])
    report = fields(w.call("current", **request), "plan prior approval")
    plan = report["plan"]
    n = len(report["prior"])
    rows, qualification, end = _history(report, n, w.now())
    require(n < len(rows))
    row = rows[n]
    require(plan["build"] == root["tool_ref"] and plan["baseline"] == p["baseline_ref"]
            and plan["device_ref"] == root["device_ref"])
    for key in ("scope","prefix","approval_ref","registration_ref","cleanup_ref","version"):
        require(p[key] == row[key])
    for key in ("batch","run","root_ref","epoch"):
        require(root[key] == row[key])
    require(p["profile"] == {"foundation":"pilot", "fault":"pilot",
                             "qualification":"qualification", "full":"full"}[row["phase"]])
    if p["prefix"]:
        require(qualification and qualification == p["qualification_ref"])
    approval = fields(report["approval"], "id issued scope plan_ref review_ref reviewer_ref reviewed")
    require(approval["id"] == p["approval_ref"] and approval["scope"] == row["scope"] and
            approval["plan_ref"] == plan["plan_ref"] and
            plan["approved"] <= integer(approval["issued"]) <= root["first_access"] and
            end <= root["first_access"])
    if row["phase"] == "full":
        review = p["review"]
        pilots = [r for r in report["prior"] if r["scope"]=="05.3"]
        require((review["batch"],review["run"]) in {(r["batch"],r["run"]) for r in pilots})
        require(approval["reviewer_ref"] == review["reviewer_ref"] and
                approval["review_ref"] == review["review_ref"] and
                pilots[-1]["finished"] <= integer(approval["reviewed"]) <= approval["issued"])
    else:
        require(all(approval[k] is None for k in ("reviewer_ref","review_ref","reviewed")))
    require(w.call("current", **request) == report and w.seq == 0)
    authority.current()
    w.now().check(plan["approved"],plan["until"])
    # This is an authorization for the terminal drill only, never a ticket.
    manifest = sha(encode(report))
    with authority._lock:
        require(authority._scenario_until is None and not authority._bindings
                and not authority._lost.is_set(), "CONFLICT")
        authority._scenario_until = plan["until"]
        authority._pilot_drill = (row["trigger"], len(row["prefix"]), manifest)
    authority.current()
    return manifest


def review(w, plan_ref):
    """05.6 after all exits. This function grants no use of any original or A05 signature."""
    from evidence import review as evaluate
    require(w.closed and w.anchor["stop_seq"])
    request = dict(purpose="exit_catalog", plan_ref=ident(plan_ref))
    report = fields(w.call("inventory", **request), "plan prior")
    require(report["plan"]["plan_ref"] == plan_ref)
    rows, _, _ = _history(report, len(report["plan"]["runs"]), w.cleanup_now())
    require(any(all(row[k] == w.domain[k] for k in ("batch","run","epoch","version"))
                for row in rows))
    batches = [{k:v[k] for k in ("batch","run","epoch","version","scope","baseline","exit_ref")}
               for v in report["prior"]]
    # Let evaluate make the final catalog comparison before its common time cut.
    return evaluate(w, plan_ref, batches, expected=report)
