"""Pre-output answer contracts. Every semantic value is a list of source spans."""
from algorithms import call
from wire import ROWS, Rejected, encode, fields, ident, integer, require

_FORMS = {
    "question": ("object issue evidence", "pending ordinary possible answered not_question"),
    "clause": ("object condition document evidence", "positive negative"),
    "case": ("precondition operation expected evidence", "testable incomplete"),
    "decision": ("object value evidence", "current withdrawn superseded conflict uncertain"),
}
_REASONS = "none object action scope condition unit version timepoint lifecycle purpose".split()
_SPAN = "source version start end"
_ITEM = "target prompt_ref rubric_ref cap_ms prompt field_spec alternatives judge_ref"


def spec(kind):
    require(ident(kind) in _FORMS)
    names, statuses = _FORMS[kind]
    return dict(kind=kind, fields=names.split(), statuses=statuses.split(),
                reasons=list(_REASONS) if kind == "clause" else ["none"])


def _span(p):
    fields(p, _SPAN)
    source = ident(p["source"])
    version = None if p["version"] is None else ident(p["version"])
    start, end = integer(p["start"]), integer(p["end"], 1)
    require(start < end)
    return source, version, start, end


def _spans(positions):
    require(type(positions) is list and 0 < len(positions) <= ROWS)
    result = tuple(_span(p) for p in positions)
    require(len(set(result)) == len(result))
    return result


def _response(locator, form, answer):
    require(type(form) is dict and form == spec(form.get("kind")))
    fields(answer, ["status", "reason", *form["fields"]])
    require(ident(answer["status"]) in form["statuses"] and
            ident(answer["reason"]) in form["reasons"])
    require((answer["reason"] != "none") == (answer["status"] == "negative"))
    for key in form["fields"]:
        _spans(answer[key])
        for span in answer[key]:
            require((span["version"] is not None) == (key == "document"))
            try:
                require(locator.read(span).strip())
            except ValueError:
                raise Rejected() from None
    return answer


def validate_response(snapshot, field_spec, answer):
    """Validate an untrusted answer, without disclosing whether any field is right."""
    return _response(call("Locator", snapshot), field_spec, answer)


def _locations(g, keys, owner):
    require(type(keys) is list and keys)
    positions = []
    for key in keys:
        row = fields(g["locations"].get(ident(key)), "snapshot_ref " + _SPAN)
        require(row["snapshot_ref"] == owner, "CONFLICT")
        positions.append({k: row[k] for k in _SPAN.split()})
    return _spans(positions)


def _case_key(answer, form):
    return tuple(_spans(answer[name]) for name in form["fields"])


def _combinations(locator, g, event, form, alternatives, *, source=None, cases=None):
    target, kind = event["target"], event["kind"]
    owner = g["owners"][target]
    base = event["evidence"] + event.get("reply_evidence", []) + event.get("related", [])
    proof = _locations(g, base, owner)
    expected = {None}
    if kind == "case":
        require(type(cases) is list and 0 < len(cases) <= ROWS and source is not None,
                "INCOMPLETE")
        expected = {_case_key(fields(combo, form["fields"]), form) for combo in cases}
        require(len(expected) == len(cases), "CONFLICT")
    elif kind == "clause":
        groups = event["accepted"] or [event["distractors"]]
        expected = {_locations(g, group, owner) for group in groups}
        require(len(expected) == len(groups), "CONFLICT")
    require(type(alternatives) is list and 0 < len(alternatives) <= ROWS)
    found, distinct = set(), set()
    for answer in alternatives:
        _response(locator, form, answer)
        require(answer["status"] == event["status"] and
                answer["reason"] == (event.get("exclusion") or "none"), "CONFLICT")
        if kind == "case":
            # Test the four roles as one adjudicated tuple, not independent
            # subsets of the sentence or a recombination across aliases.
            key = _case_key(answer, form)
            values = [locator.read(p) for p in answer["expected"]]
            require(call("digest", (source["batch"], source["run"], "expected", values)) ==
                    event["expected"], "CONFLICT")
        else:
            require(_spans(answer["evidence"]) == proof, "CONFLICT")
            key = _spans(answer["document"]) if kind == "clause" else None
        require(key in expected, "CONFLICT")
        found.add(key)
        semantic = set()
        for name in form["fields"]:
            if name in ("document", "evidence"):
                continue
            spans = _spans(answer[name])
            require(spans not in semantic, "CONFLICT")
            semantic.add(spans)
            for span_source, version, start, end in spans:
                require(any((src, ver) == (span_source, version) and a <= start < end <= b
                            for src, ver, a, b in proof), "CONFLICT")
        signature = call("digest", answer)
        require(signature not in distinct, "CONFLICT")
        distinct.add(signature)
    require(found == expected, "INCOMPLETE")


def validate_calibration(s, g, items, *, judge_ref, case_criteria=None):
    """Check every eligible target before reducing to the CCR-031 schedule input."""
    require(type(items) is dict and set(items) == call("eligible", g), "INCOMPLETE")
    ident(judge_ref)
    required_cases = {e["target"] for e in g["events"]
                      if e["kind"] == "case" and e["status"] == "testable"}
    if case_criteria is None:
        case_criteria = {}
    require(type(case_criteria) is dict and set(case_criteria) == required_cases, "INCOMPLETE")
    snapshots = {r["snapshot_ref"]: r["input"] for r in call("primary", s)}
    locators, refs, roster = {}, set(), {}
    for event in g["events"]:
        target = event["target"]
        if target not in items:
            continue
        entry = fields(items[target], _ITEM)
        require(entry["target"] == target and entry["judge_ref"] == judge_ref, "CONFLICT")
        form = spec(event["kind"])
        require(form == entry["field_spec"], "CONFLICT")
        for field in ("prompt_ref", "rubric_ref"):
            key = ident(entry[field])
            require(key not in refs, "CONFLICT")
            refs.add(key)
        prompt = entry["prompt"]
        require(type(prompt) is str and prompt.strip() and prompt.isprintable())
        require(not any(word in prompt for word in
                        ("正确答案", "标准答案", "正确选项", "答案为", "参考答案", "候选版本", "基线版本")))
        integer(entry["cap_ms"], 1)
        owner = g["owners"][target]
        require(owner in snapshots, "CONFLICT")
        if owner not in locators:
            locators[owner] = call("Locator", snapshots[owner])
        _combinations(locators[owner], g, event, form, entry["alternatives"],
                      source=s, cases=case_criteria.get(target))
        roster[target] = {k: entry[k] for k in ("prompt_ref", "rubric_ref", "cap_ms")}
    require(len(roster) == len(items), "CONFLICT")
    encode(items)
    return roster
