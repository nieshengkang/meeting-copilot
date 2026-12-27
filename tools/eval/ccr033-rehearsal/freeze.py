"""W freeze evidence. The sealed F never grants permission to observe or time."""
from approvals import digest
from algorithms import REQUIRED
from calibration import validate_calibration
from gold import verify
from parts import require_atomic
from roster import verify_plan, verify_support
from wire import ROWS, decode, encode, fields, ident, integer, require, sha

BASELINE = "23dd87800a284fab535d01bc8eef5c3e66bad44d7390c3467afbc620dbc44d3a"
CANDIDATE = "f61cf24d60b069c228637caf85d42b25344b7e968f2104624766267bed742c1c"
VERSION_KEYS = "baseline candidate host runtime config tool evaluator rules sampling grants semantic"
_EXPECTED = "track build_ref group chain step scenario applicable expected source_ref"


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



def material(source, original, domain):
    """Reconstruct the approved material from bytes. Files and receipts are separate."""
    ctx = fields(decode(source), "batch run device_ref epoch roles versions review items "
                 "expectations blind_ref budget reasons")
    for k in ("batch", "run", "epoch", "device_ref"):
        require(domain[k] == ctx[k], "CONFLICT")
    integer(ctx["epoch"], 1)
    actors = fields(ctx["roles"], "D A B C X Y Q V")
    require(len({ident(v) for v in actors.values()}) == 8)
    versions = fields(ctx["versions"], VERSION_KEYS)
    for value in versions.values():
        digest(value)
    require(versions["baseline"] == BASELINE and versions["candidate"] == CANDIDATE)
    review = fields(ctx["review"], "q_ref v_ref material_digest")
    require(ident(review["q_ref"]) != ident(review["v_ref"]))
    ident(ctx["blind_ref"])
    selection = require_atomic(**{k: ctx[k] for k in ("items", "versions", "expectations")})
    require(sha(encode(selection)) == review["material_digest"], "CONFLICT")
    s, g, m, p = [original[k] for k in "SGMP"]
    require((s["batch"], s["run"]) == (domain["batch"], domain["run"]))
    require(all(original[k]["signer"] == actors[k] for k in "AB"), "DENIED")
    labels = {k: original[k] for k in "ABLC"}
    criteria = verify(s, g, m, labels)
    verify_support(s, g, m)
    _expectations(ctx["expectations"], s)
    cal = validate_calibration(s, g, ctx["items"], judge_ref=versions["evaluator"],
                               case_criteria=criteria)
    require(type(ctx["reasons"]) is dict and ctx["reasons"].keys() == cal.keys())
    for reason in ctx["reasons"].values():
        require(type(reason) is str and reason.strip() and reason.isprintable())
    return ctx, verify_plan(m, p, cal)


def scope(controller, source, peer, permit):
    # Only the private verifier receives the original material. No desk access.
    from admission import coverage, validate_current
    from views import verify_history
    controller.active()
    authority = controller.authority
    authority.reauthorize(peer, permit)
    require(permit.role == "V" and permit.kind in ("F", "start_quality", "start_timing"))
    records, w = controller._records, controller.w
    originals = {kind: records.original(kind) for kind in "SABLCGMP"}
    domain = w.domain
    ctx, slots = material(source, originals, domain)
    validate_current(controller, peer, permit, originals["S"])
    groups = coverage(originals["S"], primary_only=True)
    require(set(groups) == set(permit.groups) and permit.subject_ref == ctx["roles"]["V"])
    authority.check_roster(ctx["roles"], groups, permit=permit)
    parents = records.parents("F", ticket=True)
    digest_ctx = sha(source)
    history = []
    for role in "AB":
        sealed = originals[role]
        approval = w.call("current",purpose="ballot_history",actor=role,
                          ballot=sha(encode(sealed)))
        history.append(verify_history(controller,role,sealed,fields(approval,"refs")["refs"]))
    expected = dict(parents=parents, history=history, context=digest_ctx, batch=domain["batch"],
                    run=domain["run"], epoch=domain["epoch"], blind_ref=ctx["blind_ref"],
                    review=ctx["review"], versions=ctx["versions"])
    receipt = w.call("current", purpose="freeze_material", binding=expected)
    fields(receipt, "binding originals expires")
    require(encode(receipt["binding"]) == encode(expected), "DENIED")
    # The protected pre-freeze ledger owns the actual bytes, their order and
    # the separation between Q's calibration, C's decisions and V's review.
    sides = receipt["originals"]
    require(type(sides) is list and len(sides) == 3)
    for role, row in zip(("C", "Q", "V"), sides, strict=True):
        fields(row, "id sha256 signer")
        require(ident(row["signer"]) == ctx["roles"][role])
        digest(row["sha256"])
    require(len({ident(row["id"]) for row in sides + parents}) == len(sides) + len(parents))
    require(sides[1]["sha256"] == digest_ctx, "CONFLICT")
    require(not {r["id"] for r in history} & {r["id"] for r in sides+parents})
    end = integer(receipt["expires"])
    groups_by_pair = {row["pair"]:row["group"] for row in originals["P"]["pairs"]}
    grants = []
    for slot in slots:
        expected = dict(slot=slot["slot"], group=groups_by_pair[slot["pair"]],
                        reader_ref=ctx["roles"][slot["reader"]], arm=slot["arm"],
                        target=slot["target"], **domain)
        grant = w.call("current", purpose="timing_scope", slot=expected)
        fields(grant, "slot scope expires")
        require(encode(grant["slot"]) == encode(expected) and ident(grant["scope"]), "DENIED")
        end = min(end, integer(grant["expires"]))
        grants.append(grant)
    require(len({g["scope"] for g in grants}) == 80)
    authority.reauthorize(peer, permit)
    w.now().check(0, end)
    frozen = dict(schema="ccr032/1", **domain, parent_refs=parents, history=history, side_refs=sides,
                  seed=3005, bootstrap=3006, context_sha256=digest_ctx,
                  material_sha256=ctx["review"]["material_digest"],
                  grants_sha256=sha(encode(dict(grants=grants))),
                  versions=ctx["versions"], expires=end)
    return frozen, ctx, slots, grants
