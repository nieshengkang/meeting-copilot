"""W synthetic intake. A valid S alone is never a credential or a grant."""
from copy import deepcopy

from algorithms import call
from wire import ROWS, Rejected, encode, fields, ident, integer, require, sha


_PROOF = ("mode batch run domain start end custody_ref fidelity_ref exclusions_ref delivery_ref "
          "excluded sources allocation reserves losses")
_ROW = ("snapshot_ref input group partition reason chain questions diagnosed exposed "
        "revoked replay_of")


def allocation(rows, links):
    detached = [{k: v for k, v in row.items() if k != "input"} for row in rows]
    return sha(encode(dict(rows=detached, links=list(links))))


def _unique(values):
    require(type(values) is list and len(values) <= ROWS)
    result = {ident(key) for key in values}
    require(len(result) == len(values))
    return result


def _fix(table, key, value):
    require(table.setdefault(key, value) == value, "CONFLICT")


def verify(s):
    """Reconstruct the protected closure. A shared edge must have the same
    group *and* partition at both ends, thus also along any transitive path.
    Used for detached computation too, never to authenticate a handoff.
    """
    fields(s, "batch run lane selections links proof")
    proof = fields(s["proof"], _PROOF)
    require(s["lane"] == proof["domain"] == "synthetic" and proof["mode"] == "W")
    require(ident(s["batch"]) == proof["batch"] and ident(s["run"]) == proof["run"])
    for name in ("delivery_ref", "custody_ref", "fidelity_ref", "exclusions_ref"):
        ident(proof[name])
    require(proof["custody_ref"] != proof["fidelity_ref"])
    start, end = integer(proof["start"]), integer(proof["end"])
    require(start < end and type(proof["sources"]) is dict)
    excluded = _unique(proof["excluded"])
    rows, links = s["selections"], s["links"]
    require(type(rows) is list and 0 < len(rows) <= ROWS and
            type(links) is list and len(links) <= ROWS)
    require(proof["allocation"] == allocation(rows, links))
    owners, copies, groups, order, chains, current, index = {}, {}, {}, {}, {}, set(), {}
    for row in rows:
        fields(row, _ROW)
        ref, group = ident(row["snapshot_ref"]), ident(row["group"])
        ident(row["reason"])
        require(ref not in index and ref not in excluded and group not in excluded)
        require(row["partition"] in ("holdout", "reserve"))
        require(all(row[k] is False for k in ("diagnosed", "exposed", "revoked")))
        _fix(groups, group, row["partition"])
        index[ref] = row
        for question in _unique(row["questions"]):
            require(question not in excluded)
            _fix(owners, ("question", question), group)
        data = call("validate_snapshot", row["input"])
        require(start <= data["timepoint"] < end)
        if row["chain"] is not None:
            require(len(data["meetings"]) > 1 and ident(row["chain"]) not in excluded)
            _fix(owners, ("chain", row["chain"]), group)
            _fix(chains, group, row["chain"])
        if row["replay_of"] is None:
            first = data["meetings"][0]["id"]
            require(first not in current)
            current.add(first)
        parts = data["meetings"] + data["documents"]
        bound = fields(proof["sources"].get(ref), "source_refs digest copy_version")
        require(ident(bound["copy_version"]) and bound["digest"] == sha(encode(data)))
        require(bound["source_refs"] == [item["id"] for item in parts])
        for item in parts:
            key = ident(item["id"])
            require(key not in excluded)
            _fix(owners, ("source", key), group)
            _fix(copies, key, sha(encode(item)))
            if "rows" in item:
                require(start <= item["started_at"] <= item["ended_at"] < end)
                segments = item["rows"]
            else:
                require(item["family"] not in excluded)
                _fix(owners, ("family", item["family"]), group)
                _fix(order, ("version", item["family"], item["version"]), key)
                segments = item["chunks"]
                require(all(part["chunk_index"] == i for i, part in enumerate(segments)))
            for part in segments:
                require(part["id"] not in excluded)
                _fix(order, ("segment", part["id"]), key)
    require(index.keys() == proof["sources"].keys())
    for row in rows:
        if row["replay_of"] is not None:
            original = index.get(ident(row["replay_of"]))
            require(original and original["replay_of"] is None and row["partition"] == "holdout"
                    and row["group"] == original["group"])
            for name in ("meetings", "documents"):
                require(all(v in original["input"][name] for v in row["input"][name]))
    relations = {}
    for link in links:
        fields(link, "left right relation")
        a, b, relation = ident(link["left"]), ident(link["right"]), link["relation"]
        require(a in index and b in index and a != b and relation in ("related", "independent"))
        _fix(relations, frozenset((a, b)), relation)
        if relation == "related":
            require(index[a]["group"] == index[b]["group"], "CONFLICT")
    reserve, losses = proof["reserves"], _unique(proof["losses"])
    require(len(losses) <= len(_unique(reserve)) and losses.isdisjoint(groups))
    require(set(reserve[len(losses):]) == {g for g in groups if groups[g] == "reserve"})
    require(all(groups.get(g) == "holdout" for g in reserve[:len(losses)]))
    require(call("primary", s), "INCOMPLETE")


def coverage(s, *, primary_only=False):
    result = {}
    for row in s["selections"]:
        if primary_only and row["partition"] != "holdout":
            continue
        transfer = s["proof"]["sources"][row["snapshot_ref"]]
        version = ident(transfer["copy_version"])
        item = result.setdefault(row["group"], dict(sources=set(), copy_version=version))
        require(item["copy_version"] == version, "CONFLICT")
        item["sources"].update(transfer["source_refs"])
    return {key: dict(sources=sorted(group["sources"]), copy_version=group["copy_version"])
            for key, group in sorted(result.items())}


def validate_current(controller, peer, permit, s, *, page=None):
    """Check the registered copy and the current external exclusion closure."""
    controller.active()
    authority = controller.authority
    authority.reauthorize(peer, permit)
    try:
        if page is None:
            verify(s)
        else:
            require(any(page is row for row in s["selections"]))
            delivery = s["proof"]["sources"][page["snapshot_ref"]]
            require(delivery["digest"] == sha(encode(page["input"])))
        require((s["batch"], s["run"]) == (permit.batch, permit.run))
        proof = s["proof"]
        groups = coverage(s, primary_only=permit.kind != "S")
        if page is not None:
            groups = {page["group"]: groups[page["group"]]}
        authority.check_roster(None, groups, permit=permit)
        # This comparison uses the registration's protected delivery ledger,
        # not a provenance field set by D on a submitted business envelope.
        root = authority._registration()[0]
        require(proof["delivery_ref"] == root["plan"]["origin"]["delivery_ref"])
        require(root["groups"].keys() == coverage(s).keys())
        observed = _read(controller, permit, proof["allocation"])
        require(encode(observed) == encode(proof))
        authority.reauthorize(peer, permit)
        controller.active()
    except Exception:
        controller.close("contamination")
        raise Rejected("DENIED") from None


def _read(controller, permit, allocation_ref):
    return controller.w.call("current", purpose="intake", scope=permit.scope,
                             connection=permit.connection, allocation_ref=allocation_ref)


def admit(controller, peer, permit, rows, *, links=()):
    """Build the controller's private candidate using only bound W proof."""
    controller.active()
    controller.authority.reauthorize(peer, permit)
    require(permit.kind == "S" and permit.role == "D" and not controller.sequence)
    require(type(rows) is list and type(links) in (tuple, list))
    try:
        rows, links = deepcopy(rows), deepcopy(list(links))
        receipt = _read(controller, permit, allocation(rows, links))
        s = dict(batch=permit.batch, run=permit.run, lane="synthetic",
                 selections=rows, links=links, proof=receipt)
        validate_current(controller, peer, permit, s)
        return s
    except Exception:
        controller.close("contamination")
        raise Rejected("DENIED") from None
