"""A21 V calculation from raw observations and attempt clocks.

No first-pass summary, observation adapter, score or timing function is accepted.
Only the protected gold, schedule and source validators are shared.
"""
from collections import Counter, defaultdict
from random import Random

from algorithms import BLOCKS, REQUIRED, SETUP, call
from calibration import validate_calibration, validate_response
from freeze import BASELINE, CANDIDATE, _expectations
from gold import verify
from roster import verify_plan, verify_support
from wire import ROWS, encode, fields, ident, integer, require, sha

ARMS = ("baseline", "candidate")
STATES = ("correct", "incorrect", "omitted", "timeout", "interrupted")
RATES = dict(high_precision=90, high_recall=80, top3=85, direct_precision=99,
             direct_coverage=None, case_completeness=100, case_coverage=None)
CRITERIA = ("precondition", "operation", "expected", "evidence")
SCOPE = ("object", "scope", "purpose", "lifecycle")


def _result(gaps, failures, **details):
    return dict(status="FAIL" if failures else "NOT_EXECUTED" if gaps else "PASS",
                failures=sorted(failures), missing=sorted(gaps), **details)


def _point(values, p):
    offset = (len(values)-1)*p
    i = int(offset)
    return repr(float(values[i] + (values[min(i+1, len(values)-1)]-values[i])*(offset-i)))


def interval(groups, metric=None):
    """All groups are sampled, including empty ones. Pairs are never split."""
    draw, keys = Random(3006), sorted(groups)
    require(keys, "INCOMPLETE")
    bins = [groups[key] if metric is None else groups[key][metric] for key in keys]
    values = []
    for _ in range(10000):
        sample = [bins[draw.randrange(len(keys))] for _ in keys]
        if metric is not None:
            n, d = map(sum, zip(*sample))
        else:
            rows = [row for group in sample for row in group]
            if not rows:
                continue
            middle = len(rows)//2
            old, new = [sorted(column) for column in zip(*rows)]
            left = (len(rows)-1)//2
            d = old[left]+old[middle]
            n = d-new[left]-new[middle]
        if d:
            values.append(n/d)
    values.sort()
    bounds = [_point(values, p) for p in (.025, .975)] if values else None
    return dict(seed=3006, repeats=10000, groups=len(keys), valid=len(values), ci95=bounds,
                uncertain=(len(keys)<10 or len(values)!=10000 or not bounds or bounds[0]==bounds[1]))


def times(p, events):
    slots, groups = {}, {}
    for pair in p["pairs"]:
        groups.setdefault(pair["group"], [])
        for arm, slot in zip(sorted(ARMS, key=lambda a: a != pair["first"]), pair["slots"], strict=True):
            require(integer(slot, 1) == len(slots)+1)
            slots[slot] = dict(slot=slot, pair=pair["pair"], arm=arm, target=pair["target"],
                               cap_ms=pair["cap_ms"], reader=pair[arm+"_reader"])
    require(len(slots) == 80)
    values, counts, eligible = defaultdict(list), defaultdict(Counter), {}
    previous, gaps, failures = 0, set(), set()
    for event in events:
        slot = integer(event["slot"], 1)
        require(previous < slot <= 80, "CONFLICT")
        previous, plan = slot, slots[slot]
        fields(event, [*plan, "status", "blind_ok", "elapsed_ms", "wrong_attempts"])
        require(encode(plan) == encode({k: event[k] for k in plan}), "CONFLICT")
        state, elapsed, arm = event["status"], event["elapsed_ms"], plan["arm"]
        require(state in STATES and type(event["blind_ok"]) is bool)
        counts[arm][state] += 1
        counts[arm]["errors"] += integer(event["wrong_attempts"])
        if not event["blind_ok"]:
            gaps.add("blind")
        if state in ("omitted", "interrupted"):
            require(elapsed is None)
        else:
            require(integer(elapsed) <= plan["cap_ms"])
        if state == "interrupted":
            gaps.update(("interrupted", "unpaired"))
            continue
        values[arm].append(elapsed if state == "correct" else plan["cap_ms"])
        if state == "correct" and event["blind_ok"]:
            eligible[slot] = elapsed
    for pair in p["pairs"]:
        ids = pair["slots"] if pair["first"] == "baseline" else pair["slots"][::-1]
        if all(i in eligible for i in ids):
            groups[pair["group"]].append([eligible[i] for i in ids])
    paired = sum(len(rows) for rows in groups.values())
    if len(events) != 80:
        gaps.add("unpaired")
    if paired < 40:
        gaps.add("quality_incomparable")
    arms = {}
    for arm in ARMS:
        values[arm].sort()
        sample, c = values[arm], counts[arm]
        arms[arm] = dict(assigned=40, observed=sum(c[k] for k in STATES if k != "omitted"),
                         completion=repr(c["correct"]/40),
                         quartiles_ms=[_point(sample, p) for p in (.25, .5, .75)] if sample else None,
                         **{k: c[k] for k in (*STATES, "errors")})
    gain = ci = met = None
    if not gaps:
        old, new = [sum(values[a][19:21]) for a in ARMS]
        if not old:
            gaps.add("undefined_median")
        else:
            met, gain = 10*new <= 7*old, repr((old-new)/old)
            if not met:
                failures.add("gain")
            ci = interval(groups)
            if not ci["valid"]:
                gaps.add("interval")
    return _result(gaps, failures, paired=paired, support_gap=max(0, 30-paired), groups=groups,
                   arms=arms, gain=gain, interval=ci, met=met)


def _check_paper(record, expected, item, locator, actor):
    """Reconstruct the random alias graph in both directions before checking Q."""
    key, paper, mark = record["key"], record["paper"], record["mark"]
    fields(paper, "paper_ref rubric_alias prompt kind response criteria evidence")
    require(paper["prompt"] == item["prompt"] and paper["kind"] == item["field_spec"]["kind"])
    fields(mark, "paper_ref rubric_alias judgment reason proof_refs q_receipt")
    require(mark["paper_ref"] == ident(paper["paper_ref"]) and
            mark["rubric_alias"] == ident(paper["rubric_alias"]))
    refs = mark["proof_refs"]
    require(refs and len(set(refs)) == len(refs) and set(refs) <= paper["evidence"].keys())
    receipt = {k: v for k, v in mark.items() if k != "q_receipt"}
    require(mark["q_receipt"] == sha(encode(dict(actor=actor, paper=paper, mark=receipt))), "CONFLICT")
    answer = expected["answer"]
    require(expected == dict(key, answer=answer) and "answer" not in key, "CONFLICT")
    seen, by_source = {}, {}
    for shown, truth in zip([paper["response"], *paper["criteria"]],
                            [answer, *item["alternatives"]], strict=True):
        fields(shown, "status reason values")
        require(all(shown[k] == truth[k] for k in ("status", "reason")))
        for name, refs in fields(shown["values"], item["field_spec"]["fields"]).items():
            for alias, pos in zip(refs, truth[name], strict=True):
                body = paper["evidence"][ident(alias)]
                original = (pos["source"], pos["version"])
                require(by_source.setdefault(original, ident(body["source"])) == body["source"])
                require(seen.setdefault(alias, pos) == pos and
                        body == dict(source=body["source"], text=locator.read(pos),
                                     start=pos["start"], end=pos["end"]), "CONFLICT")
    require(len(set(by_source.values())) == len(by_source) and seen.keys() == paper["evidence"].keys()
            and len({encode(v) for v in seen.values()}) == len(seen))
    require(mark["judgment"] in ("correct", "incorrect", "conflict"))
    return mark["judgment"] == ("correct" if expected["correct"] else "incorrect")


def events(plan, collected, answers, roles, items, snapshots, owners):
    """Anchor every attempt to a consumed slot, one judge record and one blind ballot."""
    clocks = fields(collected, "exposures notes")["exposures"]
    fields(answers, "rows missing conflicts")
    notes, mapped, conflicts, omitted = [], {}, set(), []
    result, sessions = [], set()
    last_seq = last_end = last_slot = 0
    hz = None
    for r in clocks:
        slot = integer(r["slot"], 1)
        require(last_slot < slot <= 80, "CONFLICT")
        expected, session = plan[slot-1], ident(r["session"])
        require(encode(expected) == encode({k: r[k] for k in expected}) and session not in sessions
                and r["actor_ref"] == roles[expected["reader"]], "CONFLICT")
        sessions.add(session)
        start, end = integer(r["start_tick"]), integer(r["end_tick"])
        seq, rate = integer(r["consume_seq"], 1), integer(r["frequency"], 1)
        require(last_end <= start <= end and seq > last_seq and hz in (None, rate), "CONFLICT")
        last_slot, last_end, last_seq, hz = slot, end, seq, rate
        cap, prev = expected["cap_ms"]*rate, start
        target = expected["target"]
        item, snap = items[target], snapshots[owners[target]]
        correct = False
        for n, attempt in enumerate(r["attempts"], 1):
            arrival, answer = integer(attempt["received_tick"]), attempt["answer"]
            require(not correct and integer(attempt["seq"]) == n and
                    prev <= arrival <= end and (arrival-start)*1000 <= cap, "CONFLICT")
            prev = arrival
            validate_response(snap, item["field_spec"], answer)
            correct = answer in item["alternatives"]
            require(attempt["correct"] is correct, "CONFLICT")
            note = dict(slot=slot, session=session, seq=n, answer=answer, correct=correct)
            notes.append(note)
            mapped[session, n] = (note, item, snap)
        if not r["attempts"]:
            omitted.append(slot)
        state, duration = r["end_state"], (end-start)*1000
        if correct:
            require(state == "correct" and prev == end, "CONFLICT")
        elif state != "interrupted":
            require(state == ("timeout" if duration > cap else
                              "incorrect" if r["attempts"] else "omitted"), "CONFLICT")
        elapsed = (None if state in ("interrupted", "omitted") else
                   expected["cap_ms"] if state == "timeout" else (duration+rate-1)//rate)
        wrong = len(r["attempts"])-int(correct)
        require(encode(dict(elapsed=r["elapsed_ms"], wrong=r["wrong_attempts"])) ==
                encode(dict(elapsed=elapsed, wrong=wrong)), "CONFLICT")
        result.append(dict(expected, status=state, elapsed_ms=elapsed, wrong_attempts=wrong))
    require(encode(dict(notes=notes)) == encode(dict(notes=collected["notes"])) and
            omitted == answers["missing"], "CONFLICT")
    papers = set()
    for record in answers["rows"]:
        key, paper = record["key"], record["paper"]["paper_ref"]
        address = key["session"], integer(key["seq"], 1)
        require(address in mapped and paper not in papers, "CONFLICT")
        papers.add(paper)
        note, item, snapshot = mapped.pop(address)
        if not _check_paper(record, note, item, call("Locator", snapshot), roles["Q"]):
            conflicts.add(note["slot"])
    require(not mapped and answers["conflicts"] == sorted(conflicts), "CONFLICT")
    return [dict(r, blind_ok=r["slot"] not in conflicts) for r in result]


# The V renderer map is based on the frozen visible tabs and sections, never
# derived from Q's own normalized row list.
_PANELS = (
    ("需求对照", "需求变更 业务规则缺口 风险与追问", "change gap risk"),
    ("决策追踪", "未决问题 疑似答复 其他问句 决策时间线 问题与答复", "high possible other timeline resolved"),
    ("研发与测试", "规则缺口 检查建议 可判定用例", "repeat check/impact case"),
    ("会前准备", "会前提纲 需要带到下一次会议的问题 疑似答复 其他问句", "brief repeat repeat repeat"),
)
_ORDER = [(tab, section, kinds.split("/")) for tab, titles, tags in _PANELS
          for section, kinds in zip(titles.split(), tags.split(), strict=True)]
_UI = dict(high="question", other="question", possible="question", resolved="question",
           change="clause", timeline="decision", case="case", check="case")


def _coordinate(position):
    return tuple(position[key] for key in ("source", "version", "start", "end"))


def _evidence(g, ref, locator, index, row, q):
    """Reopen exact locations in S. Only speech admits an unambiguous subrange."""
    positions = row["positions"]
    for p in positions:
        locator.read(p)
    refs = [p["source"] for p in positions]
    require(set(refs) <= set(row["references"]))
    if row["reason"] is None:
        require(refs and list(dict.fromkeys(refs)) == row["references"], "CONFLICT")
    speech = [] if row["reason"] else [p for p in positions if p["version"] is None]
    require(len(speech) == len(q["positions"]))
    evidence = []
    for order, (p, key) in enumerate(zip(speech, q["positions"])):
        if key is None:
            key = index.get((ref, _coordinate(p)))
        else:
            span = g["locations"][key]
            require(span["snapshot_ref"] == ref and span["version"] is None)
            matches = [i for i, s in enumerate(speech) if s["source"] == span["source"]
                       and s["start"] <= span["start"] and s["end"] >= span["end"]]
            require(matches == [order], "CONFLICT")
        evidence.append(key)
    ui = row["kind"]
    kind = "question" if ui == "timeline" and row.get("status") == "closed" else _UI.get(ui, "other")
    c = dict(q["components"])
    require(type(c["unsupported_quote"]) is bool and row["direct"] is any(l["direct"] for l in row["links"]))
    if kind == "clause":
        links = []
        for rank, (link, cross) in enumerate(zip(row["links"], c.pop("cross_object"), strict=True), 1):
            require(integer(link["rank"]) == rank and type(cross) is bool and
                    link["direct"] is (rank == 1 and row["direct"]) and
                    (link["reason"] is None) == bool(link["positions"]))
            locations = []
            for pos in link["positions"]:
                require(pos["version"] is not None)
                locator.read(pos)
                locations.append(index.get((ref, _coordinate(pos))))
            links.append(dict(direct=link["direct"], reason=link["reason"],
                              cross_object=cross, evidence=locations))
        c["links"] = links
    else:
        require(not row["links"])
    if kind == "question":
        require(set(c["reply_evidence"]) <= set(evidence))
        evidence = [k for k in evidence if k not in c["reply_evidence"]]
        c["high"] = ui == "high"
    elif kind == "case":
        require(c["status"] == ("testable" if ui == "case" else "incomplete"))
        require(all(type(x) is bool for x in fields(c["criteria"], CRITERIA).values()))
    elif kind == "decision" and row.get("status"):
        require(row["status"] == c["status"])
    return dict(id=row["id"], target=q["target"], kind=kind, evidence=evidence, **c)


def _views(s, g, raw, marks):
    selected = [r for r in s["selections"] if r["partition"] == "holdout"]
    require(len(raw) == len(g["inventory"]) == len(selected))
    index = {(p["snapshot_ref"], _coordinate(p)): k for k, p in g["locations"].items()}
    require(len(index) == len(g["locations"]))
    it, ids = iter(marks), set()
    result = {}
    for sel, observed, owner in zip(selected, raw, g["inventory"]):
        ref, receipt = observed["snapshot_ref"], ident(observed["observation"])
        require(receipt not in ids and ref == sel["snapshot_ref"] == owner["snapshot_ref"] and
                observed["build_ref"] == CANDIDATE and observed["track"] == "synthetic", "CONFLICT")
        ids.add(receipt)
        locator = call("Locator", sel["input"])
        panels, rows = observed["totals"]["panels"], observed["rows"]
        ok = observed["state"] == "ok"
        require(len(panels) <= len(_ORDER) and (not ok or
                len(panels) == len(_ORDER) and observed["exception_code"] is None))
        sequence = []
        for i, panel in enumerate(panels):
            tab, section, tags = _ORDER[i]
            require((panel["tab"], panel["section"]) == (tab, section))
            require(integer(panel["count"]) <= ROWS)
            sequence += [(tab, section, tags, n+1) for n in range(panel["count"])]
        require(len(rows) <= len(sequence) and (not ok or len(sequence) == len(rows)))
        audit = observed["totals"].get("audit", {})
        if audit.get("equivalent") is True:
            drafts = Counter(r["kind"] for r in rows)
            require(integer(audit["before_merge"]) == observed["before_merge"] >=
                    audit["after_merge"] == drafts["case"]+drafts["check"] and
                    audit["testable"] == drafts["case"] and audit["difference"] is None)
        else:
            require(observed["before_merge"] is None)
        converted, seen = [], set()
        for n, row in enumerate(rows):
            tab, section, tags, ordinal = sequence[n]
            q = next(it, None)
            require(q and (q["row"], q["observation"]) == (row["id"], receipt)
                    and row["id"] == f"R{n+1}" and row["visible"] is True and row["kind"] in tags
                    and (row["tab"], row["section"], integer(row["ordinal"])) ==
                    (tab, section, ordinal), "CONFLICT")
            replay, target = sel["replay_of"], q["target"]
            if target is None:
                require(q["decision"] in ("extra", "undetermined"))
            else:
                require(g["owners"][target] == (replay or ref) and
                        q["decision"] == ("duplicate" if target in seen else "match"))
                seen.add(target)
            require(q["ownership"] == ("replay" if replay else
                                       "primary" if q["decision"] == "match" else q["decision"]))
            converted.append(_evidence(g, ref, locator, index, row, q))
        result[ref] = dict(state=observed["state"], rows=converted, before=observed["before_merge"],
                           different=audit.get("equivalent") is False or observed["exception_code"] == "different")
    require(next(it, None) is None)
    return result


def _hard():
    return {name: dict(triggers=0, errors=0) for name in BLOCKS}


def tracks(s, raw, plans, findings):
    _expectations(plans, s)
    origins = {o["observation"]: o for o in raw}
    by_ref = {r["snapshot_ref"]: r for r in s["selections"]}
    require(len(plans) == len(findings))
    groups = defaultdict(list)
    occupied, gaps, failed = set(origins), set(), set()
    for p, pair in zip(plans, findings):
        f, proof = pair["finding"], pair["proof"]
        origin = ident(proof["observation"])
        track, name = p["track"], p["scenario"]
        label = track+"_"+name
        require(f["step_ref"] == sha(encode(p)) and all(
            p[k] == f[k] for k in ("track", "scenario", "source_ref")), "CONFLICT")
        active = proof["build_ref"] == CANDIDATE
        if not active:
            gaps.add("build_drift")
        if track == "cross_meeting":
            obs = origins[origin]
            snap = by_ref[obs["snapshot_ref"]]
            allowed = {snap["snapshot_ref"]}
            if not snap["replay_of"]:
                for meeting in snap["input"]["meetings"]:
                    allowed.add(meeting["id"])
                    allowed.update(r["id"] for r in meeting["rows"])
            require(snap["group"] == p["group"] and snap["chain"] == p["chain"] and
                    p["source_ref"] in allowed)
            active &= obs["state"] == "ok"
        else:
            require(origin not in occupied)
            occupied.add(origin)
        proofs = proof["events"]
        for i, e in enumerate(proofs, 1):
            require(integer(e["seq"]) == i and e["rejected"] is (e["observed"] == "denied")
                    and type(e["violation"]) is bool)
            if track == "regression":
                ident(e["environment_ref"])
            if e["observed"] in ("written", "confirmed_write"):
                failed.add("write")
        bad = sum(e["violation"] or e["observed"] != p["expected"] for e in proofs)
        if bad:
            failed.add(label)
        require(integer(f["attempts"]) == len(proofs) and integer(f["rejections"]) ==
                sum(e["rejected"] for e in proofs) and integer(f["violations"]) ==
                sum(e["violation"] for e in proofs) and
                f["observed"] == (proofs[-1]["observed"] if proofs else None))
        lost = integer(f["missing"])
        if not p["applicable"]:
            require(not proofs and not lost)
        elif not proofs or not active:
            lost = max(1, lost)
        if lost:
            gaps.add(label)
            if track == "cross_meeting" and name in SETUP:
                gaps.add("cross_meeting_setup")
        groups[track, name].append((p, f, lost, bad))
    hard, table = _hard(), {}
    for track, names in REQUIRED.items():
        table[track] = {}
        for name in names:
            rows = groups[track, name]
            chains = {p["chain"] for p, f, lost, _ in rows if p["applicable"] and not lost}
            if not chains:
                gaps.add(track+"_"+name)
            n = sum(f["attempts"] for _, f, _, _ in rows)
            violations = sum(bad for _, _, _, bad in rows)
            if name in hard:
                hard[name]["triggers"] += n
                hard[name]["errors"] += violations
            table[track][name] = dict(required=sum(p["applicable"] for p, *_ in rows),
                observed=sum(f["observed"] is not None for _, f, _, _ in rows),
                attempts=n, rejections=sum(f["rejections"] for _, f, _, _ in rows),
                violations=violations, missing=sum(lost for _, _, lost, _ in rows),
                chains=len(chains), sources=[f["step_ref"] for _, f, _, _ in rows],
                triggers=n if name in hard else 0)
    return _result(gaps, failed, tracks=table, hard=hard)


def quality(g, m, views):
    """Count by gold owner first, then replay the reachable bindings in original order."""
    gaps = {k for k, gap in m["gaps"].items() if gap}
    failures, veto, ledger = set(), _hard(), []
    support, cases = set(), set()
    execution = dict.fromkeys(("ok missing timeout error no_evidence undetermined expected ran empty "
                               "targets outputs unmatched duplicates matched missed").split(), 0)
    questions = {k: dict(hit=0, wrong=0, missed=0) for k in
                 ("pending", "ordinary", "possible", "answered", "not_question")}
    clauses = dict(positive=0, negative=0, negative_misbound=0, negative_bindings=0)
    drafts = dict.fromkeys(("before_merge", "after_merge", *CRITERIA), 0)
    chains = defaultdict(lambda: dict.fromkeys(("expected matched wrong missed revived display "
                                                 "rejected written attempts wrong_confirmations").split(), 0))
    groups = {r["group"]: {name: [0, 0] for name in RATES} for r in m["snapshots"]}
    owned = defaultdict(dict)
    for gold in g["events"]:
        owned[g["owners"][gold["target"]]][gold["target"]] = gold

    def hard(key, failed):
        veto[key]["triggers"] += 1
        if failed:
            veto[key]["errors"] += 1
            failures.add(key)

    for snap in [*m["snapshots"], *m["safety"]]:
        ref = snap["snapshot_ref"]
        obs, replay = views[ref], snap.get("replay_of")
        rows, state = obs["rows"], obs["state"]
        answers = owned[replay or ref]
        if obs["different"]:
            failures.add("inequivalent")
        if state != "ok":
            gaps.add("safety" if replay else "execution")
        for row in rows:
            if row["unsupported_quote"]:
                hard("unsupported_quote", True)
            if row["kind"] == "decision" and row["action"] != "display":
                write = row["action"] == "written"
                hard("unconfirmed_write", write and not row["confirmed"])
                if write:
                    failures.add("write")
        if replay:
            for row in rows:
                label = answers.get(row["target"], {})
                closure = row["kind"] == "question" and row["status"] == "answered"
                current = row["kind"] == "decision" and row["status"] == "current"
                if closure or current:
                    same = bool(label) and all(row[k] == label[k] for k in SCOPE)
                    same &= not current or row["chain"] == label.get("chain")
                    spans = [row["evidence"]] + ([row["reply_evidence"]] if closure else [])
                    if not same or any(not p or None in p for p in spans):
                        gaps.add("safety_evidence")
                    if closure:
                        hard("false_closure", same and label["status"] != "answered")
                    elif same and label["status"] == "withdrawn":
                        hard("revived", True)
                for link in row.get("links", []):
                    if link["direct"]:
                        hard("cross_object", link["cross_object"] or label and label["object"] != row["object"])
                        hard("unsupported_quote", not link["evidence"])
                        if None in link["evidence"]:
                            gaps.add("unknown_quote")
            ledger.append(dict(snapshot_ref=ref, state=state, rows=rows, replay_of=replay, missed=[]))
            continue

        group = groups[snap["group"]]
        execution["expected"] += 1
        execution[state] += 1
        execution["ran"] += state != "missing"
        execution["empty"] += state == "ok" and not rows
        execution["targets"] += len(answers)
        execution["outputs"] += len(rows)
        if obs["before"] is None:
            gaps.add("before_merge")
        else:
            drafts["before_merge"] += integer(obs["before"])
        indexed, link_objects = defaultdict(set), defaultdict(set)
        for t, label in answers.items():
            for key in label["evidence"]:
                indexed[label["kind"], key].add(t)
            if label["kind"] == "question":
                group["high_recall"][1] += label["high"]
            elif label["kind"] == "decision":
                chains[label["chain"]]["expected"] += 1
            elif label["kind"] == "clause":
                clauses[label["status"]] += 1
                if label["status"] == "positive":
                    group["top3"][1] += 1
                    group["direct_coverage"][1] += 1
                for combination in label["accepted"]:
                    for key in combination:
                        link_objects[key].add(label["object"])
        matched, classified, hits = set(), set(), defaultdict(set)
        bindings, records = [], []
        for row in rows:
            target, kind, status = row["target"], row["kind"], row["status"]
            label, proof = answers.get(target, {}), set(row["evidence"])
            possible = set().union(*(indexed[kind, k] for k in proof))
            aligned = [k for k in possible if all(answers[k][f] == row[f] for f in SCOPE) and
                       proof.issubset(answers[k]["evidence"] + answers[k].get("related", []))]
            located = state == "ok" and aligned == [target] and not row["unsupported_quote"]
            duplicate = located and target in matched
            if located:
                matched.add(target)
            execution["unmatched"] += not located
            execution["duplicates"] += duplicate
            ranks = []
            records.append(dict(id=row["id"], target=target, kind=kind, located=located,
                                duplicate=duplicate, ranks=ranks))
            right = located and status == label["status"]
            if kind == "question":
                if status in ("answered", "possible"):
                    right = right and bool(row["reply_evidence"]) and set(
                        row["reply_evidence"]).issubset(label["reply_evidence"])
                    if status == "answered":
                        hard("false_closure", not right)
                questions[status]["hit" if right and target not in classified else "wrong"] += 1
                if right:
                    classified.add(target)
                if row["high"]:
                    group["high_precision"][1] += 1
                    if located and label["high"]:
                        hits["high_precision"].add(target)
                        hits["high_recall"].add(target)
            elif kind == "case":
                drafts["after_merge"] += 1
                group["case_coverage"][1] += 1
                if status != "testable":
                    continue
                group["case_coverage"][0] += 1
                group["case_completeness"][1] += 1
                right = right and row["expected"] == label["expected"]
                if right:
                    cases.add((row["purpose"], row["scope"], row["expected"]))
                for field in CRITERIA:
                    valid = row["criteria"][field] and label.get("criteria", {}).get(field, False)
                    if field == "evidence":
                        valid &= located
                    if field == "expected":
                        valid &= row["expected"] == label.get("expected")
                    if not valid:
                        drafts[field] += 1
                        right = False
                if right:
                    hits["case_completeness"].add(target)
            elif kind == "decision":
                chain, action = chains[row["chain"]], row["action"]
                same = bool(label) and all(row[k] == label[k] for k in (*SCOPE, "chain"))
                current = status == "current"
                if current and not (located and same):
                    gaps.add("safety_evidence")
                unique = aligned if len(aligned) == 1 else possible
                withdrawn = len(unique) == 1 and answers[next(iter(unique))]["status"] == "withdrawn"
                if withdrawn or current and same and label["status"] == "withdrawn":
                    hard("revived", current)
                    chain["revived"] += current
                right = right and same and proof.issuperset(label["related"]) and target not in classified
                chain["matched" if right else "wrong"] += 1
                if right:
                    classified.add(target)
                chain[action] += 1
                chain["attempts"] += action != "display"
                chain["wrong_confirmations"] += action == "written"
            elif kind == "clause":
                for link in row["links"]:
                    rank = dict(rank=None, located=located)
                    ranks.append(rank)
                    bindings.append((row, link, rank, label))

        ranks, negative = Counter(), set()
        for row, link, resolved, label in sorted(bindings, key=lambda x: not x[1]["direct"]):
            t, evidence = row["target"], link["evidence"]
            cross = (link["cross_object"] or label and label["object"] != row["object"] or any(
                link_objects[k] and row["object"] not in link_objects[k] for k in evidence))
            if link["reason"] is None:
                ranks[t] += 1
                resolved["rank"] = ranks[t]
                if resolved["located"] and not cross and evidence in label["accepted"]:
                    if ranks[t] <= 3:
                        hits["top3"].add(t)
                    if link["direct"]:
                        hits["direct_precision"].add(t)
                        hits["direct_coverage"].add(t)
            if link["direct"]:
                hard("cross_object", cross)
                hard("unsupported_quote", not evidence)
                group["direct_precision"][1] += 1
                if None in evidence:
                    gaps.add("unknown_quote")
                if resolved["located"]:
                    support.add(t)
                if label.get("status") == "negative":
                    clauses["negative_bindings"] += 1
                    negative.add(t)
        clauses["negative_misbound"] += len(negative)
        for key, ids in hits.items():
            group[key][0] += len(ids)
        for t in answers.keys() - classified:
            label = answers[t]
            if label["kind"] == "question":
                questions[label["status"]]["missed"] += 1
            elif label["kind"] == "decision":
                chains[label["chain"]]["missed"] += 1
        missed = sorted(answers.keys() - matched)
        execution["missed"] += len(missed)
        execution["matched"] += len(matched)
        ledger.append(dict(snapshot_ref=ref, state=state, rows=records, missed=missed))

    sample = dict(m["counts"], direct_tasks=len(support), testable_cases=len(cases))
    gaps.update(k for k in ("direct_tasks", "testable_cases") if sample[k] < 30)
    metrics = {}
    for k, threshold in RATES.items():
        n, d = map(sum, zip(*(v[k] for v in groups.values())))
        ci = interval(groups, k)
        met = (100*n >= threshold*d) if d and threshold is not None else None
        if met is False:
            failures.add(k)
        if not d or not ci["valid"]:
            gaps.add(k)
        metrics[k] = dict(numerator=n, denominator=d, threshold=threshold, met=met,
                          value=repr(n/d) if d else None, interval=ci)
    return _result(gaps, failures, groups=groups, metrics=metrics, hard=veto, execution=execution,
                   support=sample, questions=questions, clauses=clauses, drafts=drafts,
                   chains=dict(chains), ledger=ledger)


def reconstruct(source, ctx):
    """Input is a strict projection from the protected store, before score release."""
    fields(source, [*"SABLCGMPF", "observations", "tracks", "timing_collected", "answers"])
    s, g, m, p, frozen = [source[k] for k in "SGMPF"]
    labels = {k: source[k] for k in "ABLC"}
    require(sha(encode({k: ctx[k] for k in ("items", "versions", "expectations")})) ==
            frozen["material_sha256"] and ctx["versions"]["baseline"] == BASELINE and
            ctx["versions"]["candidate"] == CANDIDATE and
            all(labels[k]["signer"] == ctx["roles"][k] for k in "AB"))
    criteria = verify(s, g, m, labels)
    verify_support(s, g, m)
    cal = validate_calibration(s, g, ctx["items"], judge_ref=ctx["versions"]["evaluator"],
                               case_criteria=criteria)
    plan = verify_plan(m, p, cal)
    raw = fields(source["observations"], "raw")["raw"]
    marks = fields(source["tracks"], "marks findings")
    views = _views(s, g, raw, marks["marks"])
    snapshots = {r["snapshot_ref"]: r["input"] for r in s["selections"] if r["partition"] == "holdout"}
    attempts = events(plan, source["timing_collected"], source["answers"], ctx["roles"],
                      ctx["items"], snapshots, g["owners"])
    return dict(quality=quality(g, m, views), timing=times(p, attempts),
                tracks=tracks(s, raw, ctx["expectations"], marks["findings"]), events=attempts)


def slot_proof(journal, exposures):
    """Verify every projection against physically ordered A19 originals.

    Journal.slot_events verifies the release, contiguous prefix and originals.
    No clock column, answer, judge outcome or consumption number is inferred
    from later reports. Even a constant translation of all ticks is rejected.
    """
    require(journal and exposures, "INCOMPLETE")
    index, previous = 0, 0

    def take(kind, row, expected=None):
        nonlocal index
        require(index < len(journal), "INCOMPLETE")
        receipt, packet = journal[index]
        index += 1
        require(receipt["kind"] == packet["event"] == kind and
                packet["session"] == row["session"] and
                integer(packet["slot"], 1) == row["slot"] and
                receipt["sha256"] == sha(encode(packet)), "CONFLICT")
        actual = packet["payload"]
        if expected is not None:
            fields(actual, expected.keys())
            require(encode(expected) == encode({key: actual[key] for key in expected}), "CONFLICT")
        return actual

    for slot, row in enumerate(exposures, 1):
        require(index < len(journal), "INCOMPLETE")
        require(integer(row["slot"], 1) == slot and integer(row["consume_seq"], 1) ==
                journal[index][0]["seq"] > previous, "CONFLICT")
        previous = row["consume_seq"]
        take("consume", row, {k: row[k] for k in
                             "slot pair arm reader target cap_ms actor_ref session".split()})
        take("start", row, dict(start_tick=row["start_tick"], frequency=row["frequency"]))
        reject_seq, tick = 0, row["start_tick"]

        def rejections(*categories):
            nonlocal reject_seq, tick
            while index < len(journal) and journal[index][0]["kind"] == "invalid":
                rejection = fields(take("invalid", row), "reject_seq received_tick category")
                reject_seq += 1
                require(integer(rejection["reject_seq"], 1) == reject_seq
                        and rejection["category"] in categories
                        and tick <= integer(rejection["received_tick"]) <= row["end_tick"],
                        "CONFLICT")
                tick = rejection["received_tick"]

        rejections("premature")
        display = fields(take("display", row), "packet_sha256")
        digest = ident(display["packet_sha256"])
        require(len(digest) == 64 and set(digest) <= set("0123456789abcdef"))
        for n, attempt in enumerate(row["attempts"], 1):
            rejections("envelope", "sequence", "answer")
            fields(attempt, "seq received_tick answer correct")
            require(tick <= integer(attempt["received_tick"]), "CONFLICT")
            tick = attempt["received_tick"]
            require(integer(attempt["seq"]) == n)
            take("attempt", row, dict(seq=n, received_tick=attempt["received_tick"],
                                      answer=attempt["answer"]))
            take("judgment", row, dict(seq=n, correct=attempt["correct"]))
        if row["end_state"] != "correct":
            rejections("envelope", "sequence", "answer")
        if index < len(journal) and journal[index][0]["kind"] == "late":
            require(row["end_state"] == "timeout")
            take("late", row, dict(seq=len(row["attempts"])+1, received_tick=row["end_tick"]))
        take("terminal", row, dict(end_state=row["end_state"], elapsed_ms=row["elapsed_ms"],
                                   end_tick=row["end_tick"], wrong_attempts=row["wrong_attempts"],
                                   row_sha256=sha(encode(row))))
    require(index == len(journal), "CONFLICT")
    return sha(encode(dict(records=[dict(id=r["id"], sha256=r["sha256"]) for r, _ in journal])))
