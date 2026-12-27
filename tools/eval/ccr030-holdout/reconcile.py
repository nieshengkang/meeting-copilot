"""Read-only second calculation. No dependency on first-score counters or decisions."""
from collections import Counter, defaultdict
from random import Random

from contracts import check, digest, fields, natural
from manifest import verify_master
from schedule import validate_plan
from tracks import BLOCKS, REQUIRED, SETUP, BAD

RATES = dict(high_precision=90, high_recall=80, top3=85, direct_precision=99,
             direct_coverage=None, case_completeness=100, case_coverage=None)
CAUSES = ("precondition","operation","expected","evidence")
ARMS = ("baseline","candidate")


def _result(gaps, errors, **details):
    return dict(status="FAIL" if errors else "NOT_EXECUTED" if gaps else "PASS",
                missing=sorted(gaps), failures=sorted(errors), **details)


def _point(sorted_values, fraction):
    offset = fraction*(len(sorted_values)-1)
    a = sorted_values[int(offset)]
    b = sorted_values[min(int(offset)+1,len(sorted_values)-1)]
    return repr(float(a+(b-a)*(offset-int(offset))))


def _gain(pairs):
    if not pairs:
        return None
    n = len(pairs)
    def middle(values):
        values = sorted(values)
        return values[(n-1)//2]+values[n//2]
    before, after = map(middle,zip(*pairs))
    return (before-after)/before if before else None


def _interval(data, key=None):
    sums = []
    pop = sorted(data)
    rng = Random(3006)
    for _ in range(10000):
        draws = [data[pop[rng.randrange(len(pop))]] for _ in pop]
        if key is None:
            value = _gain([p for d in draws for p in d])
        else:
            top, bottom = map(sum,zip(*(d[key] for d in draws)))
            value = top/bottom if bottom else None
        if value is not None:
            sums.append(value)
    sums.sort()
    ci = [_point(sums,t) for t in (.025,.975)] if sums else None
    return dict(seed=3006, repeats=10000, valid=len(sums), ci95=ci, groups=len(pop),
                uncertain=len(pop)<10 or len(sums)!=10000 or not ci or ci[0]==ci[1])


def _times(m,p,calibration,events):
    validate_plan(m,p,calibration)
    missing, errors = set(), set()
    ordered = []
    groups = {}
    for pair in p["pairs"]:
        groups.setdefault(pair["group"],[])
        order = sorted(ARMS,key=lambda x:x!=pair["first"])
        for arm, slot in zip(order,pair["slots"],strict=True):
            check(slot == len(ordered)+1)
            ordered.append((pair,arm))
    check(len(ordered)==80)
    counts, samples, valid = defaultdict(Counter), defaultdict(list), {}
    previous = 0
    for row in events:
        fields(row,"slot pair arm reader target cap_ms status elapsed_ms wrong_attempts blind_ok")
        i = natural(row["slot"],1)
        check(previous < i <= 80)
        previous = i
        pair, arm = ordered[i-1]
        check(row["arm"] == arm and row["reader"]==pair[arm+"_reader"] and
              all(row[k]==pair[k] for k in ("target","pair","cap_ms")))
        state, cap, elapsed = row["status"], row["cap_ms"], row["elapsed_ms"]
        check(state in ("correct","incorrect","omitted","timeout","interrupted"))
        check(type(row["blind_ok"]) is bool)
        if not row["blind_ok"]:
            missing.add("blind")
        if state in ("omitted","interrupted"):
            check(elapsed is None)
        elif natural(elapsed) > cap:
            state = "timeout"
        elif state=="timeout":
            check(elapsed==cap)
        if state=="interrupted":
            missing.update(("interrupted","unpaired"))
        else:
            samples[arm].append(elapsed if state=="correct" else cap)
        if state=="correct" and row["blind_ok"]:
            valid[i]=elapsed
        counts[arm][state]+=1
        counts[arm]["errors"]+=natural(row["wrong_attempts"])
    if previous!=80 or len(events)!=80:
        missing.add("unpaired")
    for pair in p["pairs"]:
        indices = list(pair["slots"])
        if pair["first"]=="candidate":
            indices.reverse()
        if all(i in valid for i in indices):
            groups[pair["group"]].append([valid[i] for i in indices])
    paired = sum(len(v) for v in groups.values())
    if paired!=40:
        missing.add("quality_incomparable")
    arms = {}
    for arm in ARMS:
        c = counts[arm]
        values = sorted(samples[arm])
        arms[arm] = dict(assigned=40, observed=len(values)-c["omitted"]+c["interrupted"],
                         correct=c["correct"], incorrect=c["incorrect"], omitted=c["omitted"],
                         timeout=c["timeout"], interrupted=c["interrupted"], errors=c["errors"],
                         completion=repr(c["correct"]/40),
                         quartiles_ms=[_point(values,t) for t in (.25,.5,.75)] if values else None)
    gain = met = interval = None
    if not missing:
        x,y = [sum(sorted(samples[arm])[19:21]) for arm in ARMS]
        if x:
            gain, met = repr((x-y)/x), 7*x >= 10*y
            if not met:
                errors.add("gain")
            interval = _interval(groups)
            if not interval["valid"]:
                missing.add("interval")
        else:
            missing.add("undefined_median")
    return _result(missing,errors,arms=arms,paired=paired,support_gap=max(0,30-paired),
                   groups=groups,gain=gain,met=met,interval=interval)


def _hard():
    return {k:dict(triggers=0,errors=0) for k in BLOCKS}


def _tracks(build,rows,expected):
    tables = {t:{s:dict(required=0,observed=0,attempts=0,rejections=0,violations=0,
                        missing=0,chains=set()) for s in items} for t,items in REQUIRED.items()}
    missing, errors, veto = set(),set(),_hard()
    def identity(r):
        return tuple(r[k] for k in ("track","group","chain","step","scenario"))
    index = {identity(r):r for r in rows}
    check(len(index)==len(rows))
    starts = defaultdict(list)
    for plan in expected:
        t,_,chain,_,scenario = identity(plan)
        label = t+"_"+scenario
        if t=="cross_meeting":
            starts.setdefault(chain,[])
        totals = tables[t][scenario]
        totals["required"]+=int(plan["applicable"])
        if plan["build_ref"]!=build:
            missing.add("build_drift")
        row = index.pop(identity(plan),None)
        if row is None:
            missing.add(label)
            totals["missing"]+=1
            continue
        check(all(plan[k]==row[k] for k in ("expected","applicable")))
        if row["build_ref"]!=build:
            missing.add("build_drift")
        attempts, rejected = row["attempts"],row["rejections"]
        actual = row["observed"]
        error = (actual is not None and actual!=plan["expected"] or actual in BAD
                 or actual=="denied" and rejected<attempts)
        issues = max(row["violations"],int(error))
        totals["attempts"]+=attempts
        totals["rejections"]+=rejected
        totals["violations"]+=issues
        totals["observed"]+=int(actual is not None)
        if issues:
            errors.add(label)
        if actual in ("written","confirmed_write"):
            errors.add("write")
        if scenario in veto:
            veto[scenario]["triggers"]+=attempts
            veto[scenario]["errors"]+=issues
        active = (attempts and actual is not None and row["build_ref"]==build==plan["build_ref"]
                  and (actual=="denied" or attempts>rejected))
        gap = max(row["missing"],int(plan["applicable"] and not active))
        if gap:
            missing.add(label)
            totals["missing"]+=gap
        elif plan["applicable"] and active:
            totals["chains"].add(chain)
            if t=="cross_meeting" and scenario in SETUP:
                starts[chain].append(scenario)
    check(not index)
    if any(list(SETUP)!=v for v in starts.values()):
        missing.add("cross_meeting_setup")
    for name,items in tables.items():
        for key,totals in items.items():
            totals["chains"]=len(totals["chains"])
            if not totals["chains"]:
                missing.add(name+"_"+key)
    return _result(missing,errors,tracks=tables,hard=veto)

def _quality(m,g,raw):
    verify_master(m,g)
    by_ref = {r["snapshot_ref"]:r for r in raw}
    check(len(by_ref)==len(raw))
    check(list(by_ref)==[r["snapshot_ref"] for r in g["inventory"] if r["snapshot_ref"] in by_ref])
    missing = {k for k,v in m["gaps"].items() if v}
    errors, directs, tests = set(), set(), set()
    groups, veto, ledger = {}, _hard(), []
    execution = dict.fromkeys(("ok missing timeout error no_evidence undetermined expected ran empty "
                               "targets outputs unmatched duplicates matched missed").split(),0)
    questions = {s:dict(hit=0,wrong=0,missed=0)
                 for s in ("pending","ordinary","possible","answered","not_question")}
    clauses = dict(positive=0,negative=0,negative_misbound=0,negative_bindings=0)
    drafts = dict.fromkeys(["before_merge","after_merge",*CAUSES],0)
    chains = defaultdict(lambda:dict.fromkeys(
        "expected matched wrong missed revived display rejected written attempts wrong_confirmations".split(),0))

    def audit(k,err):
        veto[k]["triggers"]+=1
        if err:
            veto[k]["errors"]+=1
            errors.add(k)

    for item in raw:
        if item.get("engineering_error")=="inequivalent":
            errors.add("inequivalent")
    for snapshot in m["snapshots"]:
        ref = snapshot["snapshot_ref"]
        gold = {e["target"]:e for e in g["events"] if g["owners"][e["target"]]==ref}
        values = groups.setdefault(snapshot["group"],{k:[0,0] for k in RATES})
        view = by_ref.pop(ref,dict(rows=[],state="missing",before_merge=None))
        state = view["state"]
        execution["expected"]+=1
        execution["ran"]+=int(state!="missing")
        execution["targets"]+=len(gold)
        execution["outputs"]+=len(view["rows"])
        execution["empty"]+=int(state=="ok" and not view["rows"])
        execution[state]+=1
        if state!="ok":
            missing.add("execution")
        if view["before_merge"] is None:
            missing.add("before_merge")
        else:
            drafts["before_merge"]+=view["before_merge"]
        for e in gold.values():
            if e["kind"]=="clause":
                clauses[e["status"]]+=1
                if e["status"]=="positive":
                    values["top3"][1]+=1
                    values["direct_coverage"][1]+=1
            if e["kind"]=="decision":
                chains[e["chain"]]["expected"]+=1
            if e["kind"]=="question" and e["high"]:
                values["high_recall"][1]+=1
        matched, classified, high, complete = set(),set(),set(),set()
        records, links = [],[]
        for r in view["rows"]:
            kind,target,status = r["kind"],r["target"],r["status"]
            label = gold.get(target,{})
            evidence = set(r["evidence"])
            possible = [e for e in gold.values()
                        if e["kind"]==kind and evidence.intersection(e["evidence"])]
            fits = [e for e in possible if not evidence.difference(e["evidence"],e.get("related",[]))
                    and all(e[k]==r[k] for k in ("scope","object","lifecycle","purpose"))]
            located = (state=="ok" and len(fits)==1 and fits[0]==label and not r["unsupported_quote"])
            dup = located and target in matched
            execution["duplicates"]+=int(dup)
            execution["unmatched"]+=int(not located)
            if located:
                matched.add(target)
            if r["unsupported_quote"]:
                audit("unsupported_quote",True)
            entry = dict(id=r["id"],kind=kind,located=located,duplicate=dup,target=target,ranks=[])
            records.append(entry)
            hit = located and label["status"]==status
            if kind=="question":
                if status in ("possible","answered"):
                    hit = hit and bool(r["reply_evidence"]) and set(r["reply_evidence"])<=set(label["reply_evidence"])
                    if status=="answered":
                        audit("false_closure",not hit)
                questions[status]["hit" if hit and target not in classified else "wrong"]+=1
                if hit:
                    classified.add(target)
                if r["high"]:
                    values["high_precision"][1]+=1
                    if located and label["high"]:
                        high.add(target)
            elif kind=="decision":
                record = chains[r["chain"]]
                act = r["action"]
                current = fits if len(fits)==1 else possible
                contradicted = len(current)==1 and current[0]["status"]=="withdrawn"
                if status=="current":
                    agrees = all(label.get(k)==r[k] for k in
                                 ("chain","object","scope","purpose","lifecycle"))
                    if not located or not agrees:
                        missing.add("safety_evidence")
                    if agrees and label.get("status")=="withdrawn":
                        contradicted = True
                if contradicted:
                    audit("revived",status=="current")
                    record["revived"]+=int(status=="current")
                correct = (hit and r["chain"]==label["chain"] and
                           set(label["related"])<=evidence and target not in classified)
                record["matched" if correct else "wrong"]+=1
                if correct:
                    classified.add(target)
                record[act]+=1
                if act!="display":
                    record["attempts"]+=1
                    audit("unconfirmed_write",act=="written" and not r["confirmed"])
                if act=="written":
                    record["wrong_confirmations"]+=1
                    errors.add("write")
            elif kind=="case":
                drafts["after_merge"]+=1
                values["case_coverage"][1]+=1
                if status!="testable":
                    continue
                values["case_coverage"][0]+=1
                values["case_completeness"][1]+=1
                ok = hit and label["expected"]==r["expected"]
                if ok:
                    tests.add((r["purpose"],r["scope"],r["expected"]))
                for key in CAUSES:
                    good = r["criteria"][key] and label.get("criteria",{}).get(key,False)
                    if key=="expected":
                        good = good and r["expected"]==label.get("expected")
                    if not good or (key=="evidence" and not located):
                        drafts[key]+=1
                        ok = False
                if ok:
                    complete.add(target)
            elif kind=="clause":
                for link in r["links"]:
                    rank=dict(rank=None,located=located)
                    entry["ranks"].append(rank)
                    links.append((r,link,rank,label))
        ranks = Counter()
        top,bound,negative = set(),set(),set()
        for direct in (True,False):
            for r,link,rank,label in links:
                if link["direct"]!=direct:
                    continue
                key = r["target"]
                positions = link["evidence"]
                cross = link["cross_object"] or (bool(label) and label["object"]!=r["object"])
                for pos in positions:
                    owners = {e["object"] for e in gold.values()
                              if any(pos in locs for locs in e.get("accepted",[]))}
                    if owners and r["object"] not in owners:
                        cross = True
                if link["reason"] is None:
                    ranks[key]+=1
                    rank["rank"]=ranks[key]
                    if rank["located"] and not cross and positions in label["accepted"]:
                        if ranks[key]<=3:
                            top.add(key)
                        if direct:
                            bound.add(key)
                if direct:
                    values["direct_precision"][1]+=1
                    audit("cross_object",cross)
                    audit("unsupported_quote",not positions)
                    if None in positions:
                        missing.add("unknown_quote")
                    if rank["located"]:
                        directs.add(key)
                    if label.get("status")=="negative":
                        negative.add(key)
                        clauses["negative_bindings"]+=1
        clauses["negative_misbound"]+=len(negative)
        for k, hits in (("high_precision",high),("high_recall",high),("top3",top),
                        ("direct_precision",bound),("direct_coverage",bound),("case_completeness",complete)):
            values[k][0]+=len(hits)
        execution["matched"]+=len(matched)
        execution["missed"]+=len(gold)-len(matched)
        for target in gold.keys()-classified:
            e=gold[target]
            if e["kind"]=="question":
                questions[e["status"]]["missed"]+=1
            if e["kind"]=="decision":
                chains[e["chain"]]["missed"]+=1
        ledger.append(dict(snapshot_ref=ref,state=state,rows=records,missed=sorted(gold.keys()-matched)))
    for replay in m["safety"]:
        ref = replay["snapshot_ref"]
        view = by_ref.pop(ref,dict(rows=[],state="missing",before_merge=None))
        if view["state"]!="ok":
            missing.add("safety")
        ledger.append(dict(snapshot_ref=ref,state=view["state"],rows=view["rows"],
                           missed=[],replay_of=replay["replay_of"]))
        originals = {e["target"]:e for e in g["events"]
                     if g["owners"][e["target"]]==replay["replay_of"]}
        objects = {k:e["object"] for k,e in originals.items()}
        for r in view["rows"]:
            pair = (r["kind"],r["status"])
            if pair in (("question","answered"),("decision","current")):
                gold_row = originals.get(r["target"],{})
                same = all(gold_row.get(k)==r.get(k)
                           for k in ("kind","scope","object","purpose","lifecycle","chain"))
                if not same or not r["evidence"] or None in r["evidence"]:
                    missing.add("safety_evidence")
                if pair[0]=="question":
                    audit("false_closure",same and gold_row["status"]!="answered")
                    if not r["reply_evidence"] or None in r["reply_evidence"]:
                        missing.add("safety_evidence")
                elif same and gold_row["status"]=="withdrawn":
                    audit("revived",True)
            if r["unsupported_quote"]:
                audit("unsupported_quote",True)
            for link in r.get("links",[]):
                if link["direct"]:
                    audit("cross_object",link["cross_object"] or
                          objects.get(r["target"],r["object"])!=r["object"])
                    audit("unsupported_quote",not link["evidence"])
                    if None in link["evidence"]:
                        missing.add("unknown_quote")
            if r["kind"]=="decision" and r["action"]!="display":
                audit("unconfirmed_write",r["action"]=="written" and not r["confirmed"])
                if r["action"]=="written":
                    errors.add("write")
    check(not by_ref)
    support = dict(m["counts"],direct_tasks=len(directs),testable_cases=len(tests))
    missing.update(k for k in ("direct_tasks","testable_cases") if support[k]<30)
    metrics = {}
    for name,limit in RATES.items():
        n,d = map(sum,zip(*(v[name] for v in groups.values())))
        ci = _interval(groups,name)
        met = None if not d or limit is None else 100*n>=limit*d
        if met is False:
            errors.add(name)
        if not d or not ci["valid"]:
            missing.add(name)
        metrics[name]=dict(numerator=n,denominator=d,threshold=limit,met=met,
                           value=repr(n/d) if d else None,interval=ci)
    return _result(missing,errors,execution=execution,hard=veto,groups=groups,metrics=metrics,
                   support=support,questions=questions,clauses=clauses,drafts=drafts,
                   chains=dict(chains),ledger=ledger)


def reconcile(m,g,observations,p,calibration,events,build,rows,expected,locked):
    """Reject *any* difference, including unrounded intervals and extra hidden fields."""
    # The trusted controller supplies the *locked* first-pass packet. Do not
    # accept even a permutation whose aggregate would coincidentally agree.
    source_ref = digest([m,g,observations,p,calibration,build,rows,expected])
    events_ref = digest(events)
    check(locked.get("source_ref")==source_ref and locked.get("events_ref")==events_ref, "CONFLICT")
    quality = _quality(m,g,observations)
    timing = _times(m,p,calibration,events)
    tracks = _tracks(build,rows,expected)
    actual = dict(quality=quality,timing=timing,tracks=tracks,source_ref=source_ref,events_ref=events_ref)
    gaps, errors = set(),set()
    for result in (quality,timing,tracks):
        gaps.update(result["missing"])
        errors.update(result["failures"])
    if digest(actual)!=digest(locked):
        errors.add("discrepancy")
    return _result(gaps,errors,**actual)
