"""A16 binds sealed originals to approved material. A17 and A19 are distinct actions.

Only the trusted control host calls this module. The inputs from read_context,
authorize_slot and ready are protected registration reads, never role fields.
"""
from algorithms import REQUIRED
from calibration import validate_calibration
from roster import verify_plan, verify_support
from stages import references
from wire import ROWS, decode, encode, fields, ident, integer, require, sha

BASELINE = "23dd87800a284fab535d01bc8eef5c3e66bad44d7390c3467afbc620dbc44d3a"
CANDIDATE = "f61cf24d60b069c228637caf85d42b25344b7e968f2104624766267bed742c1c"
VERSION_KEYS = "baseline candidate host runtime config tool evaluator rules sampling grants semantic"
_EXPECTED = "track build_ref group chain step scenario applicable expected source_ref"
_PHASES = {"F": "A16", "start_quality": "A17", "start_timing": "A19"}


def _expectations(rows, s):
    """Bind the plan to S, independently of which targets the timing sample picked.

    A setup uses every earlier meeting in time order, the main meeting, then
    two distinct topic references. The broad topic is the approved snapshot's
    topic. The narrow topic is an approved utterance or its same-selection
    replay topic. Only actual primary chains contribute setup coverage.
    """
    require(type(rows) is list and 0 < len(rows) <= ROWS)
    primaries, replays = {}, {}
    groups, chains = {}, {}
    for selected in s["selections"]:
        if selected["partition"] != "holdout" or selected["chain"] is None:
            continue
        group, chain = ident(selected["group"]), ident(selected["chain"])
        require(chains.setdefault(chain, group) == group and
                groups.setdefault(group, chain) == chain, "CONFLICT")
        if selected["replay_of"] is None:
            primaries.setdefault(chain, []).append(selected)
        else:
            replays.setdefault(selected["replay_of"], []).append(selected)
    require(set(chains) == set(primaries), "INCOMPLETE")

    setup, allowed = {}, {}
    for chain, selections in primaries.items():
        steps, sources = [], set()
        for selected in sorted(selections, key=lambda r: (
                r["input"]["meetings"][0]["started_at"], r["snapshot_ref"])):
            ref, data = selected["snapshot_ref"], selected["input"]
            main, *prior = data["meetings"]
            require(prior and all(m["started_at"] < main["started_at"] for m in prior))
            for meeting in sorted(prior, key=lambda m: (m["started_at"], m["id"])):
                steps.append(("previous", {meeting["id"]}))
            steps.append(("main", {main["id"]}))
            broad = data["topic"].strip()
            require(broad, "INCOMPLETE")
            steps.append(("broad", {ref}))
            topics = {r["id"]: r["text"].strip() for m in data["meetings"] for r in m["rows"]}
            sources.add(ref)
            for replay in replays.get(ref, ()):
                require(replay["chain"] == chain and replay["group"] == selected["group"],
                        "CONFLICT")
                topics[replay["snapshot_ref"]] = replay["input"]["topic"].strip()
                sources.add(replay["snapshot_ref"])
            narrow = {k for k, v in topics.items() if v and v != broad and k != ref
                      and len(v.encode("utf-16-le")) <= 120}
            steps.append(("narrow", narrow))
        setup[chain], allowed[chain] = steps, sources

    denial = {"managed_pause", "denial", "unauthorized", "external", "unconfirmed_write"}
    last, next_setup, coverage = {}, dict.fromkeys(primaries, 0), set()
    for entry in rows:
        fields(entry, _EXPECTED)
        for k in "track build_ref group chain scenario expected source_ref".split():
            ident(entry[k])
        track, scenario, chain = entry["track"], entry["scenario"], entry["chain"]
        require(track in REQUIRED and scenario in REQUIRED[track])
        require(entry["build_ref"] == CANDIDATE, "CONFLICT")
        require(type(entry["applicable"]) is bool)
        expected = "denied" if scenario in denial else "ok_" + scenario
        require(entry["expected"] == expected, "CONFLICT")
        key = (track, entry["group"], chain)
        step = integer(entry["step"], 1)
        require(step > last.get(key, 0), "CONFLICT")
        last[key] = step
        if track == "cross_meeting":
            require(chains.get(chain) == entry["group"], "CONFLICT")
            i = next_setup[chain]
            if scenario in ("previous", "main", "broad", "narrow"):
                require(entry["applicable"] and i < len(setup[chain]), "INCOMPLETE")
                label, sources = setup[chain][i]
                require(scenario == label and entry["source_ref"] in sources, "CONFLICT")
                next_setup[chain] += 1
            else:
                require(i == len(setup[chain]) and entry["source_ref"] in allowed[chain],
                        "CONFLICT")
        if entry["applicable"]:
            coverage.add((track, scenario))
    require(all(next_setup[k] == len(v) for k, v in setup.items()), "INCOMPLETE")
    require(coverage == {(t, n) for t, names in REQUIRED.items() for n in names}, "INCOMPLETE")


def group_sources(s):
    result = {}
    for row in s["selections"]:
        if row["partition"] == "holdout":
            current = result.setdefault(row["group"], set())
            current.update(doc["id"] for key in ("meetings", "documents") for doc in row["input"][key])
    return {g: sorted(values) for g, values in sorted(result.items())}


class Freeze:
    """All methods re-read original bytes. A frozen payload has no execution privilege."""

    def __init__(self, controller, read_context, authorize_slot, ready):
        self._controller = controller
        self._context = read_context
        self._authorize = authorize_slot
        self._ready = ready

    def _original(self, kind):
        c = self._controller
        receipt = c.stages.receipt(kind)
        raw = c.journal.read(receipt)
        require(sha(raw) == receipt["sha256"] and len(raw) == receipt["length"], "CONFLICT")
        item = decode(raw)
        require((item["batch"], item["run"], item["kind"]) == (c.batch, c.run, kind))
        if item["schema"] == "ccr032/1":
            payload = item["payload"]
        else:
            require(item["lane"] == "synthetic" and item["count"] == 1, "CONFLICT")
            payload = item["records"][0]["payload"]
        return payload, receipt

    def _assemble(self):
        from gold import verify

        c = self._controller
        c.guard()
        source = self._context()
        ctx = fields(decode(source), "batch run device_ref epoch roles versions review items "
                     "expectations blind_ref budget")
        require((ctx["batch"], ctx["run"], ctx["device_ref"], integer(ctx["epoch"], 1))
                == (c.batch, c.run, c.device_ref, c.epoch), "DENIED")
        roles = fields(ctx["roles"], list("DABCXYQV"))
        require(len({ident(role) for role in roles.values()}) == 8)
        versions = fields(ctx["versions"], VERSION_KEYS)
        for value in versions.values():
            require(len(ident(value)) == 64 and set(value) <= set("0123456789abcdef"))
        require((versions["baseline"], versions["candidate"]) == (BASELINE, CANDIDATE), "CONFLICT")
        review = fields(ctx["review"], "q_ref v_ref material_digest")
        require(ident(review["q_ref"]) != ident(review["v_ref"]))
        ident(ctx["blind_ref"])
        require(sha(encode(dict(items=ctx["items"], versions=versions,
                                expectations=ctx["expectations"]))) == review["material_digest"],
                "CONFLICT")
        originals, parents = {}, []
        for kind in "SABLCGMP":
            originals[kind], rec = self._original(kind)
            parents.append(rec)
        s, g, m, p = (originals[k] for k in "SGMP")
        require(s["batch"] == c.batch and s["run"] == c.run, "CONFLICT")
        require(all(roles[r] == originals[r].get("signer") for r in "AB"), "DENIED")
        criteria = verify(s, g, m, {k: originals[k] for k in "ABLC"})
        verify_support(s, g, m)
        sources = group_sources(s)
        from admission import coverage
        c.check_roster(roles, coverage(s, primary_only=True))
        groups = tuple(sources)
        _expectations(ctx["expectations"], s)
        calibration = validate_calibration(s, g, ctx["items"], judge_ref=versions["evaluator"],
                                           case_criteria=criteria)
        slots = verify_plan(m, p, calibration)
        slots_by_pair = {row["pair"]: row for row in p["pairs"]}
        grants, end = [], c.stops.window.deadline
        for slot in slots:
            group = slots_by_pair[slot["pair"]]["group"]
            expected = dict(slot=slot["slot"], group=group, reader_ref=roles[slot["reader"]],
                            device_ref=c.device_ref, batch=c.batch, run=c.run, epoch=c.epoch,
                            arm=slot["arm"], target=slot["target"])
            grant = self._authorize(dict(expected))
            fields(grant, [*expected, "scope", "expires"])
            require(encode({k: grant[k] for k in expected}) == encode(expected), "DENIED")
            ident(grant["scope"])
            end = min(end, integer(grant["expires"]))
            grants.append(grant)
        budget = fields(ctx["budget"], "quality_ms turnover_ms review_ms")
        overhead = sum(integer(budget[k], 1) for k in ("turnover_ms", "review_ms"))
        timing_ms = integer(overhead + sum(row["cap_ms"] for row in slots))
        quality_ms = integer(timing_ms + integer(budget["quality_ms"], 1))
        require(c.now() < end and self._context() == source, "DENIED")
        frozen = dict(schema="ccr032/1", batch=c.batch, run=c.run, device_ref=c.device_ref,
                      epoch=c.epoch, parent_refs=references(parents), seed=3005, bootstrap=3006,
                      context_sha256=sha(source), grants_sha256=sha(encode(dict(grants=grants))),
                      material_sha256=review["material_digest"], versions=versions,
                      expires=end, quality_ms=quality_ms, timing_ms=timing_ms)
        return frozen, groups, roles, tuple(encode(g) for g in grants)

    def assemble(self):
        require(self._controller.stages.state == "gold_locked", "CONFLICT")
        frozen, _, _, _ = self._assemble()
        require(self._controller.now() + frozen["quality_ms"] < frozen["expires"], "INCOMPLETE")
        return frozen

    def _release(self, stage):
        c = self._controller
        require(stage in ("A17", "A19"), "DENIED")
        quality = stage == "A17"
        require(c.stages.state == ("frozen" if quality else "product_quality_locked"), "DENIED")
        stored, fr = self._original("F")
        frozen, groups, roles, grants = self._assemble()
        require(encode(frozen) == encode(stored), "CONFLICT")
        parents = [fr]
        if not quality:
            first, issued = self._original("start_quality")
            require(first["stage"] == "A17" and first["parents"] == references([fr]), "CONFLICT")
            _, lock = self._original("quality_lock")
            parents.extend([issued, lock])
        preflight = dict(stage=stage, batch=c.batch, run=c.run, epoch=c.epoch,
                         device_ref=c.device_ref, parents=references(parents))
        # An independent registry must confirm readiness for this exact set of parents.
        ready = self._ready(decode(encode(preflight)))
        fields(ready, "scope_ref clearance_ref blind_ref expires")
        require(ready["scope_ref"] == sha(encode(preflight)), "DENIED")
        ident(ready["clearance_ref"])
        ident(ready["blind_ref"])
        budget = frozen["quality_ms" if quality else "timing_ms"]
        end = min(integer(ready["expires"]), frozen["expires"])
        require(c.now() + budget < end, "INCOMPLETE")
        return dict(**preflight, ready_ref=sha(encode(ready)), expires=end, budget_ms=budget), groups, roles, grants

    def release(self, stage):
        """Derive the binding to be checked when consuming a separately approved ticket."""
        return self._release(stage)[0]

    def validate(self, kind, payload, permit):
        """Trusted Controller.submit validator. Does not authorize unrelated actions."""
        require(kind in _PHASES and permit.stage == _PHASES[kind], "DENIED")
        if kind == "F":
            expected, groups, roles, _ = self._assemble()
            require(self._controller.now() + expected["quality_ms"] < expected["expires"],
                    "INCOMPLETE")
        else:
            expected, groups, roles, grants = self._release(_PHASES[kind])
        require(permit.group == groups and roles.get(permit.role) == permit.subject_ref, "DENIED")
        budget = expected["quality_ms"] if kind == "F" else expected["budget_ms"]
        require(self._controller.now() + budget < permit.expires, "INCOMPLETE")
        require(encode(payload) == encode(expected), "CONFLICT")
        if kind != "F":
            seed = encode({key: value for key, value in expected.items()
                           if key not in ("ready_ref", "expires", "budget_ms")})
            cutoff = min(expected["expires"], permit.expires)

            def current(now):
                return (now < cutoff and
                        sha(encode(self._ready(decode(seed)))) == expected["ready_ref"])

            def check_slot(number):
                approved = grants[integer(number, 1)-1]
                query = decode(approved)
                del query["scope"], query["expires"]
                return encode(self._authorize(query)) == approved

            self._controller.watch_release(kind, current, budget_ms=budget,
                                           check_slot=check_slot if kind == "start_timing" else None)
        return True
