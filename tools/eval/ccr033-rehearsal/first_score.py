"""W A17 first-run validation and A18 private Q projection, then isolated scoring."""
import hashlib
import json
from copy import deepcopy
from secrets import token_hex

import findings
from admission import coverage, verify
from views import Session, approved_ranges
from algorithms import call
from freeze import BASELINE, CANDIDATE
from mapping import (CRITERIA, QUESTION, SCOPE, _row, _sources, normalize,
                     validate_observation)
from quality import assess
from wire import Rejected, ROWS, decode, encode, fields, ident, integer, require, sha

_BASE = (
    ("需求对照", "需求变更", "change"), ("需求对照", "业务规则缺口", "gap"),
    ("需求对照", "风险与追问", "risk"), ("决策追踪", "未决问题", "high"),
    ("决策追踪", "未配对问句", "other"), ("决策追踪", "决策时间线", "timeline"),
    ("决策追踪", "问题与答复", "resolved"), ("研发与测试", "技术检查建议", "impact"),
    ("研发与测试", "验收用例草稿", "case"), ("会前准备", "会前提纲", "brief"),
    ("会前准备", "需要带到下一次会议的问题", "repeat"), ("会前准备", "未配对问句", "repeat"),
)


def digest(value):
    # A logical root can span frames. Hash without building a new business frame.
    h = hashlib.sha256()
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    for block in encoder.iterencode(value):
        h.update(block.encode())
    return h.hexdigest()


def _baseline(selection, raw):
    fields(raw, "observation snapshot_ref build_ref track state rows totals before_merge exception_code")
    require(raw["state"] in ("ok", "missing", "timeout", "error", "no_evidence", "undetermined"))
    complete = raw["state"] == "ok"
    require(raw["before_merge"] is None and raw["track"] == "synthetic")
    require(raw["snapshot_ref"] == selection["snapshot_ref"] and raw["build_ref"] == BASELINE)
    if raw["exception_code"] is not None:
        require(not complete and ident(raw["exception_code"]))
    panels = fields(raw["totals"], "panels")["panels"]
    rows = raw["rows"]
    require(type(rows) is list and len(rows) <= ROWS and type(panels) is list and
            len(panels) <= len(_BASE) and (not complete or len(panels) == len(_BASE)))
    offset, sources = 0, _sources(selection["input"])
    for i, panel in enumerate(panels):
        fields(panel, "tab section count")
        require((panel["tab"], panel["section"]) == _BASE[i][:2])
        count = integer(panel["count"])
        require(count <= ROWS)
        if complete or i+1 < len(panels):
            require(offset + count <= len(rows))
        for j, row in enumerate(rows[offset:offset+count], 1):
            _row(row, offset+j, _BASE[i], j, sources)
        offset += count
    require(len(rows) <= offset)


def _sidecar(raw, seen, key):
    fields(seen, "task key observation raw_ref rows root")
    require(seen["key"] == key and integer(seen["key"]["epoch"]) == key["epoch"])
    require(seen["observation"] == raw["observation"] and seen["raw_ref"] == sha(encode(raw))
            and seen["root"] == digest({k: v for k, v in seen.items() if k != "root"}), "CONFLICT")
    require(type(seen["rows"]) is list and len(seen["rows"]) == len(raw["rows"]), "INCOMPLETE")
    for i, (row, detail) in enumerate(zip(raw["rows"], seen["rows"], strict=True), 1):
        fields(detail, "row order tab section ordinal content expanded source links stale")
        require(ident(detail["row"]) == row["id"] and integer(detail["order"]) == i and
                integer(detail["ordinal"]) == row["ordinal"] and
                all(detail[k] == row[k] for k in ("tab", "section")), "CONFLICT")
        links = [item["reason"] for item in row["links"]]
        require(detail["source"] == row["reason"] and detail["links"] == links and
                detail["stale"] is ("stale" in [row["reason"], *links]), "CONFLICT")
        content = detail["content"]
        require(content is not None, "INCOMPLETE")
        fields(content, "title badge status paragraph old current details")
        require(type(content["title"]) is str and content["title"].strip(), "INCOMPLETE")
        for k in ("badge", "status", "paragraph", "old", "current"):
            require(content[k] is None or type(content[k]) is str)
        for values in (content["details"], detail["expanded"]):
            require(type(values) is list and all(type(v) is str for v in values))
        if raw["state"] == "ok":
            require(len(detail["expanded"]) == len(links) - int(row["direct"]), "INCOMPLETE")
            if row["kind"] in ("case", "check"):
                require(len(content["details"]) == 3, "INCOMPLETE")


def validate_observations(s, observations, domain):
    verify(s)
    fields(domain, "batch run epoch freeze")
    require(all(domain[k] == s[k] for k in ("batch", "run")))
    integer(domain["epoch"], 1)
    ident(domain["freeze"])
    fields(observations, "raw seen baseline")
    chosen = [r for r in s["selections"] if r["partition"] == "holdout"]
    require(all(type(arr) is list and len(arr) == len(chosen)
                for arr in observations.values()), "INCOMPLETE")
    identities, tasks = set(), set()
    for i, selection in enumerate(chosen):
        ref = selection["snapshot_ref"]
        commitment = sha(encode(dict(snapshot_ref=ref, snapshot=selection["input"])))
        base = fields(observations["baseline"][i], "raw seen")
        candidate = observations["raw"][i]
        _baseline(selection, base["raw"])
        validate_observation(selection, candidate)
        if candidate["state"] == "ok":
            require(candidate["totals"].get("audit", {}).get("equivalent") is True, "INCOMPLETE")
        for arm, raw, seen in (("candidate", candidate, observations["seen"][i]),
                               ("baseline", base["raw"], base["seen"])):
            key = dict(**domain, arm=arm, snapshot_ref=ref, build_ref=raw["build_ref"],
                       commitment=commitment)
            _sidecar(raw, seen, key)
            require(ident(raw["observation"]) not in identities and ident(seen["task"]) not in tasks,
                    "CONFLICT")
            tasks.add(seen["task"])
            identities.add(raw["observation"])
    return observations["raw"]


def _category(row):
    ui = row["kind"]
    if ui in ("case", "check"):
        return "case", ["testable" if ui == "case" else "incomplete"]
    if ui == "timeline" and row.get("status") != "closed":
        return "decision", ([row["status"]] if row.get("status") else
                            ["current", "withdrawn", "superseded", "conflict", "uncertain"])
    if ui in QUESTION:
        return "question", list(QUESTION[ui])
    return ("clause", ["change"]) if ui == "change" else ("other", ["other"])


def _mix(values, nonce, ref):
    return sorted(values, key=lambda value: sha(encode(dict(nonce=nonce, ref=ref, value=value))))


def _rows(s, g, observations, *, present=False, nonce=None):
    # Use one private seed for this A18 review only. It is sealed in the
    # restricted marks, never sent to a desk or used for blind examination.
    nonce = token_hex(16) if nonce is None else ident(nonce)
    source = {r["snapshot_ref"]: r for r in s["selections"] if r["partition"] == "holdout"}
    arms = list(zip(observations["raw"], observations["seen"], strict=True))
    order = _mix(range(len(arms)), nonce, "snapshot")
    first, cursor = {}, 0
    for i in order:
        first[i] = cursor
        cursor += len(arms[i][0]["rows"])
    for i in (order if present else range(len(arms))):
        raw, seen = arms[i]
        ref = raw["snapshot_ref"]
        chosen = source[ref]
        owner = chosen["replay_of"] or ref
        targets = [e for e in g["events"] if g["owners"][e["target"]] == owner]
        points = {k: {n: v for n, v in p.items() if n != "snapshot_ref"}
                  for k, p in g["locations"].items() if p["snapshot_ref"] == ref}
        reader = call("Locator", chosen["input"])
        primary = call("Locator", source[owner]["input"])
        matched = set()
        labels = set(_sources(chosen["input"])) | set(_sources(source[owner]["input"]))
        aliases = {name: j for j, name in enumerate(_mix(labels, nonce, ref), 1)}
        for row, detail in zip(raw["rows"], seen["rows"], strict=True):
            layout = dict(nonce=nonce, displayed=first[i]+detail["order"])
            yield _Line(raw, seen, row, detail, g, points, targets, reader, primary,
                        bool(chosen["replay_of"]), matched, aliases, layout)


class _Line:
    def __init__(self, raw, seen, row, detail, g, points, targets, reader, primary, replay,
                 matched, aliases, layout):
        self.kind, self.statuses = _category(row)
        self.row, self.detail = row, detail
        self.observation = raw["observation"]
        self.bound = sha(encode(dict(root=seen["root"], detail=detail)))
        self.replay, self.matched = replay, matched
        self.aliases, self.layout = aliases, layout
        choices = [e for e in targets if e["kind"] == self.kind]
        self.targets = _mix(choices, layout["nonce"], self.observation)
        self.g, self.reader, self.primary, self.points = g, reader, primary, points
        self.opened = [] if row["reason"] else [p for p in row["positions"] if p["version"] is None]
        self.options = [[k for k, span in points.items() if span["source"] == p["source"] and
                         span["version"] is None and p["start"] <= span["start"] and
                         span["end"] <= p["end"]] for p in self.opened]
        self.options = [_mix(opts, layout["nonce"], self.observation) for opts in self.options]

    def project(self, approved):
        def text(event):
            return " · ".join(self.primary.read({k: v for k, v in self.g["locations"][key].items()
                                                 if k != "snapshot_ref"}) for key in event["evidence"])
        def position(point):
            return "来源 {} [{}，{})".format(self.aliases[point["source"]],
                                              point["start"], point["end"])

        def semantics(event):
            # Only the fields needed for the comparison and for distinguishing
            # targets with coincident evidence. No G key or labeler reaches Q.
            target = event["target"]
            require(target in approved, "INCOMPLETE")
            original = approved[target]
            spans = {k: original["semantic"][k] for k in SCOPE}
            if self.kind in ("question", "decision"):
                spans.update({k: original["semantic"][k] for k in ("action", "condition")})
            if self.kind == "case":
                spans["expected"] = original["expected"]
            return {k: [position(p) + " · " + self.primary.read(p) for p in values]
                    for k, values in spans.items()}

        item = dict(category=self.kind, statuses=self.statuses, section=self.row["section"],
                    order=self.detail["order"], content=self.detail["content"],
                    expanded=self.detail["expanded"], source=self.detail["source"],
                    links=[dict(reason=link["reason"],
                                text=[position(p) + " · " + self.reader.read(p)
                                      for p in link["positions"]]) for link in self.row["links"]],
                    targets=[text(e) for e in self.targets],
                    target_semantics=[semantics(e) for e in self.targets],
                    target_labels=[" · ".join(position(self.g["locations"][key])
                                   for key in e["evidence"]) for e in self.targets],
                    position_labels=[[position(p), *(position(self.points[k]) for k in opts)]
                                     for p, opts in zip(self.opened, self.options, strict=True)],
                    positions=[[self.reader.read(p), *(self.reader.read(self.points[k]) for k in opts)]
                               for p, opts in zip(self.opened, self.options, strict=True)])
        return deepcopy(item)

    def resolve(self, answer):
        extra = dict(question="reply", case="criteria expected", clause="cross_object",
                     decision="chain action confirmed", other="")
        fields(answer, "target decision reason status unsupported_quote positions scope " + extra[self.kind])
        number = integer(answer["target"])
        require(number <= len(self.targets))
        event = self.targets[number-1] if number else None
        target = event["target"] if event else None
        decision, reason = answer["decision"], answer["reason"]
        if target is None:
            require((decision, reason) in (("extra", "unrelated"), ("undetermined", "insufficient")))
        else:
            require(decision == ("duplicate" if target in self.matched else "match") and
                    reason == ("repeated" if decision == "duplicate" else "aligned"), "CONFLICT")
        ownership = "replay" if self.replay else "primary" if decision == "match" else decision
        require(answer["status"] in self.statuses and type(answer["unsupported_quote"]) is bool)
        components = dict(status=answer["status"], unsupported_quote=answer["unsupported_quote"])

        def semantic(key, value):
            require(value in (("same", "different") if target else ("unknown",)))
            return event[key] if value == "same" else value
        scope = fields(answer["scope"], SCOPE)
        for key, value in scope.items():
            components[key] = semantic(key, value) if event else None
            require(event or value == "unknown")
        positions = answer["positions"]
        require(type(positions) is list and len(positions) == len(self.options))
        keys = []
        for pos, opts in zip(positions, self.options, strict=True):
            require(integer(pos) <= len(opts))
            keys.append(opts[pos-1] if pos else None)
        if self.kind == "question":
            reply = answer["reply"]
            require(type(reply) is list and len(reply) == len(keys) and all(type(x) is bool for x in reply))
            evidence = [k for k, yes in zip(keys, reply, strict=True) if yes]
            require(None not in evidence and len(evidence) == len(set(evidence)))
            require(not evidence or answer["status"] in ("answered", "possible"))
            components["reply_evidence"] = evidence
        elif self.kind == "case":
            criteria = fields(answer["criteria"], CRITERIA)
            require(all(type(v) is bool for v in criteria.values()))
            components.update(criteria=criteria.copy(), expected=semantic("expected", answer["expected"]))
        elif self.kind == "clause":
            flags = answer["cross_object"]
            require(type(flags) is list and len(flags) == len(self.row["links"])
                    and all(type(x) is bool for x in flags))
            components["cross_object"] = flags.copy()
        elif self.kind == "decision":
            require(answer["action"] in ("display", "rejected", "written") and
                    type(answer["confirmed"]) is bool)
            components.update(chain=semantic("chain", answer["chain"]),
                              action=answer["action"], confirmed=answer["confirmed"])
        mark = dict(observation=self.observation, row=self.row["id"], target=target,
                    ownership=ownership, decision=decision, reason=reason,
                    positions=keys, components=components)
        if target:
            self.matched.add(target)
        return dict(seen_ref=self.bound, answer=deepcopy(answer), mark=mark, layout=self.layout.copy())


def validate_marks(s, g, observations, marks):
    require(type(marks) is list)
    result, relevant = [], False
    nonce = None
    if marks:
        first = fields(marks[0], "seen_ref answer mark layout")
        nonce = ident(fields(first["layout"], "nonce displayed")["nonce"])
    for i, line in enumerate(_rows(s, g, observations, nonce=nonce)):
        require(i < len(marks), "INCOMPLETE")
        original = fields(marks[i], "seen_ref answer mark layout")
        rebuilt = line.resolve(original["answer"])
        require(encode(rebuilt) == encode(original), "CONFLICT")
        result.append(rebuilt["mark"])
        relevant |= bool(line.targets)
    require(len(result) == len(marks), "CONFLICT")
    require(not relevant or any(m["target"] for m in result), "INCOMPLETE")
    normalize(s, g, observations["raw"], result)
    return result


def _domain(controller):
    root = controller.w.domain
    return dict(batch=root["batch"], run=root["run"], epoch=root["epoch"],
                freeze=controller._records.at("F").root.name)


def _claim(release, operation):
    """Bind a single producer to this release, including an interrupted start."""
    token = object()
    claims = vars(release).setdefault("_quality_claims", {})
    require(claims.setdefault(operation, token) is token, "CONFLICT")


class ObservationRun:
    """A17 controller side. Management consumes the key before any window opens."""
    def __init__(self, controller, peer, permit, release):
        from release import Release
        require(type(release) is Release and release.c is controller and
                controller._records.release is release)
        require(permit.kind == "observations" and permit.role in "DQV")
        self.c, self.release = controller, release
        self.peer, self.permit = peer, permit
        self.domain = _domain(controller)
        self._pending, self._saved, self._spent = {}, {}, {}
        self._s = controller.original(peer, permit, "S")
        controller.authority.check_roster(None, coverage(self._s, primary_only=True), permit=permit)
        self._budget = controller._records.original("start_quality")["budget_ms"]
        self._selected = {v["snapshot_ref"]: v for v in self._s["selections"]
                          if v["partition"] == "holdout"}
        self._check()
        _claim(release, "observations")

    def _check(self):
        self.c.authority.reauthorize(self.peer, self.permit)
        return self.release.check("A17", remaining_ms=self._budget)

    def key(self, arm, ref):
        require(ref in self._selected and arm in ("candidate", "baseline"))
        packet = dict(snapshot_ref=ref, snapshot=self._selected[ref]["input"])
        return dict(**self.domain, arm=arm, snapshot_ref=ref,
                    build_ref=CANDIDATE if arm == "candidate" else BASELINE,
                    commitment=sha(encode(packet)))

    def recheck(self, key, phase):
        require(phase in ("consume", "open", "seal"))
        require(encode(key) == encode(self.key(key["arm"], key["snapshot_ref"])))
        self._check()
        slot = key["arm"], key["snapshot_ref"]
        require(slot not in self._saved and (slot in self._pending) == (phase != "consume"))
        return True

    def consume(self, key):
        self.recheck(key, "consume")
        token = object()
        require(self._spent.setdefault((key["arm"], key["snapshot_ref"]), token) is token, "CONFLICT")
        held = self.c.w.call("reserve", purpose="first_observation", key=key,
                             approval=self._check(), scope=self.permit.scope)
        task = ident(held["reservation"])
        self._pending[key["arm"], key["snapshot_ref"]] = task
        return task

    def seal(self, pair):
        raw, seen = fields(pair, "raw seen")["raw"], pair["seen"]
        key = seen["key"]
        self.recheck(key, "seal")
        slot = key["arm"], key["snapshot_ref"]
        task = self._pending.pop(slot)
        require(seen["task"] == task, "CONFLICT")
        journal = self.c._records.journal
        # Immutable pending evidence survives an interrupted run. Only the
        # later recognized observations object can become visible to Q.
        refs = [journal.stage(encode(item), kind="observations", category="pending")
                for item in (raw, seen)]
        self._saved[slot] = refs
        self.c.w.call("reserve", purpose="observation_binding", parent=task,
                      key=key, refs=refs, root=seen["root"])
        self._check()
        return True

    def finish(self):
        self._check()
        require(not self._pending and len(self._saved) == 2 * len(self._selected), "INCOMPLETE")
        product = dict(raw=[], seen=[], baseline=[])
        journal = self.c._records.journal
        for ref in self._selected:
            for arm in ("candidate", "baseline"):
                raw, seen = [decode(journal.audit(r)) for r in self._saved[arm, ref]]
                if arm == "baseline":
                    product["baseline"].append(dict(raw=raw, seen=seen))
                else:
                    product["raw"].append(raw)
                    product["seen"].append(seen)
        validate_observations(self._s, product, self.domain)
        self._check()
        self.release._observations_root = digest(product)
        return product


def _unsafe_mark(kind, links, targets, mark, replay):
    """Veto facts already established on this row. Defer aggregate joins to score."""
    values = mark["components"]
    if values["unsupported_quote"] or values.get("action") == "written":
        return True
    target = next((e for e in targets if e["target"] == mark["target"]), None)
    if kind == "clause":
        return any(link["direct"] and (cross or not link["positions"] or
                   (not replay and target is not None and values["object"] != target["object"]))
                   for link, cross in zip(links, values["cross_object"], strict=True))
    if kind not in ("decision", "question"):
        return False
    same = target is not None and all(target[k] == values[k] for k in SCOPE)
    if kind == "decision":
        return (values["status"] == "current" and same and target["status"] == "withdrawn"
                and values["chain"] == target["chain"])
    if values["status"] != "answered":
        return False
    if replay:
        # Narrow evidence is a gap unless it contradicts a known primary ruling.
        return same and target["status"] != "answered"
    reply = set(values["reply_evidence"])
    return (not same or target["status"] != "answered" or not reply or
            not reply <= set(target["reply_evidence"]))


class Review:
    """A one-use projection per actual row. No review before both arms are locked."""
    def __init__(self, controller, peer, permit):
        self._c, self._peer, self._permit = controller, peer, permit
        self._reader = Session(controller, peer, permit, kind="marks", target=permit.object_ref)
        self._connections = {permit.connection}
        self._check()
        s, g, observations = (controller.original(peer, permit, kind)
                              for kind in ("S", "G", "observations"))
        controller.authority.check_roster(None, coverage(s, primary_only=True), permit=permit)
        validate_observations(s, observations, _domain(controller))
        # The controller reauthorizes each sealed parent before and after reading.
        # The original ballots are never retained in the presentation session.
        self._approved = approved_ranges(s, g, {
            kind: controller.original(peer, permit, kind) for kind in "ABLC"})
        self._check()
        self._s, self._g, self._data = s, g, observations
        self.count = sum(len(o["rows"]) for o in observations["raw"])
        self._source = _rows(s, g, observations, present=True)
        self._rank = {o["observation"]: i for i, o in enumerate(observations["raw"])}
        self._pending = None
        self._marks = []
        self._done = False
        _claim(controller._records.release, "marks")

    @classmethod
    def open(cls, controller, peer, permit):
        return cls(controller, peer, permit)

    def _check(self):
        self._reader._check(self._peer)

    def target(self, index):
        require(integer(index) < self.count, "DENIED")
        return sha(encode(dict(observations=self._c._records.at("observations").receipt,
                               ordinal=index+1)))

    def project(self, index, peer, permit):
        self._check()
        require(not self._done and self._pending is None and
                integer(index) == len(self._marks) < self.count, "CONFLICT")
        require(permit.connection not in self._connections and
                permit.subject_ref == self._permit.subject_ref and
                permit.groups == self._permit.groups, "DENIED")
        session = Session(self._c, peer, permit, kind="marks", target=self.target(index))
        self._connections.add(permit.connection)
        self._done = True
        line = next(self._source)
        item = session._seal([line.project(self._approved)])
        self._check()
        self._pending = line, session
        self._done = False
        return item

    def submit(self, index, message, peer):
        self._check()
        require(self._pending and integer(index) == len(self._marks), "CONFLICT")
        line, session = self._pending
        self._pending = None
        self._done = True
        record = line.resolve(session.consume(peer, message))
        if _unsafe_mark(line.kind, line.row["links"], line.targets, record["mark"], line.replay):
            self._c.close("safety")
            raise Rejected("DENIED")
        self._check()
        self._marks.append(record)
        self._done = False
        return True

    def finish(self):
        self._check()
        require(not self._done and len(self._marks) == self.count, "INCOMPLETE")
        self._marks.sort(key=lambda r: (self._rank[r["mark"]["observation"]],
                                       int(r["mark"]["row"][1:])))
        validate_marks(self._s, self._g, self._data, self._marks)
        self._done = True
        self._check()
        self._reader.close()
        self._approved.clear()
        self._c._records.release._marks_root = digest(self._marks)
        return deepcopy(self._marks)


def score(s, g, m, observations, tracks, expectations, domain):
    fields(tracks, "marks findings")
    raw = validate_observations(s, observations, domain)
    marks = validate_marks(s, g, observations, tracks["marks"])
    proof = findings.verify(s, raw, expectations, tracks["findings"])
    return assess(s, g, m, raw, marks, expectations, proof)


def seal(observations, tracks, result, q_receipt):
    """Private first-score object. Only references are eligible for disclosure."""
    fields(result, "quality tracks")
    return dict(observations_ref=digest(observations), marks_ref=digest(tracks["marks"]),
                counts_ref=digest([o["totals"].get("audit") for o in observations["raw"]]),
                tracks_ref=digest(result["tracks"]), score_ref=digest(result["quality"]),
                missing_ref=digest([result[k]["missing"] for k in ("quality", "tracks")]),
                q_receipt=ident(q_receipt), result=deepcopy(result))


def worker(request):
    """Entry for the isolated processor, never the desktop or V's reconstruction."""
    fields(request, "s g m observations tracks expectations domain q_receipt")
    data = dict(request)
    q_receipt = data.pop("q_receipt")
    result = score(**data)
    return seal(data["observations"], data["tracks"], result, q_receipt)


def validate_stage(records, kind, payload):
    """At final recognition pin the actual pending bytes to the active producers."""
    release = records.release
    records.check_next(kind)
    require(release is not None and release.c._records is records, "DENIED")
    domain = _domain(release.c)
    start = records.original("start_quality")
    frozen = records.original("F")
    original = release._material()
    require(frozen["context_sha256"] == sha(original) == start["material"], "CONFLICT")
    if kind == "observations":
        require(digest(payload) == getattr(release, "_observations_root", None), "CONFLICT")
        validate_observations(records.original("S"), payload, domain)
        return min(integer(start["expires"]), records.at("start_quality").approval.expires)
    if kind == "tracks":
        fields(payload, "marks findings")
        require(digest(payload["marks"]) == getattr(release, "_marks_root", None)
                and findings.root(payload["findings"]) == getattr(release, "_findings_root", None),
                "CONFLICT")
        s, g = records.original("S"), records.original("G")
        observations = records.original("observations")
        validate_marks(s, g, observations, payload["marks"])
        findings.verify(s, observations["raw"], decode(original)["expectations"], payload["findings"])
        return integer(frozen["expires"])

    require(kind == "quality_lock")
    fields(payload, "observations_ref marks_ref counts_ref tracks_ref score_ref missing_ref "
                    "q_receipt result")
    tracks_receipt = records.at("tracks").receipt
    expected = seal(records.original("observations"), records.original("tracks"),
                    payload["result"], tracks_receipt)
    require(encode(expected) == encode(payload), "CONFLICT")
    # The protected processor's receipt binds the input roots and full private
    # result. A self-consistent set of client-provided hashes alone cannot pass.
    binding = dict(domain=domain, parents=records.parents(kind, ticket=True),
                   tracks_receipt=tracks_receipt, context_ref=sha(original),
                   result_ref=digest(payload))
    confirmation = records.w.call("current", purpose="first_score", binding=binding)
    fields(confirmation, "binding processor_ref receipt expires")
    require(encode(confirmation["binding"]) == encode(binding) and
            ident(confirmation["processor_ref"]) not in decode(original)["roles"].values() and
            ident(confirmation["receipt"]) != tracks_receipt, "DENIED")
    expiry = min(integer(confirmation["expires"]), integer(frozen["expires"]))
    release.check_safety(payload["result"])
    release._first_score = (sha(encode(confirmation)), confirmation["processor_ref"])
    records.w.now().check(0, expiry)
    return expiry
