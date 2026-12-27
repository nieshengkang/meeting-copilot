"""Validate anonymized D handoffs, never an original directory or a live database.

The protected reader attests the exact transfer, time window, content fidelity,
exclusion register, sampling order and partition. These properties cannot be
inferred from a client's mock flag, name or computed checksum.
"""
from copy import deepcopy

from algorithms import call
from wire import ROWS, Rejected, encode, fields, ident, integer, require, sha


_PROOF = ("mode batch run domain start end custody_ref fidelity_ref exclusions_ref "
          "excluded sources allocation reserves losses")
_ROW = ("snapshot_ref input group partition reason chain questions diagnosed exposed "
        "revoked replay_of")


def _same(copies, key, value):
    require(copies.setdefault(key, value) == value, "CONFLICT")


def _link_groups(rows, links, proof):
    """Union all sharing edges before checking ownership or reserve substitution."""
    index, parent, seen, immutable, main, chains = {}, {}, {}, {}, set(), {}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(i, j):
        parent[root(j)] = root(i)

    def edge(i, key):
        join(i, seen.setdefault(key, i))

    excluded = set(ident(v) for v in proof["excluded"])
    for row in rows:
        fields(row, _ROW)
        ref, group = ident(row["snapshot_ref"]), ident(row["group"])
        ident(row["reason"])
        require(ref not in index and ref not in excluded and group not in excluded, "DENIED")
        require(row["partition"] in ("holdout", "reserve", "development", "calibration"))
        require(all(row[k] is False for k in ("diagnosed", "exposed", "revoked")), "DENIED")
        # Only opaque relation keys, never candidate questions or expected findings.
        questions = row["questions"]
        require(type(questions) is list and len({ident(q) for q in questions}) == len(questions))
        require(excluded.isdisjoint(questions), "DENIED")
        index[ref], parent[ref] = row, ref
        edge(ref, ("group", group))
        for value in questions:
            edge(ref, ("question", value))

        data = call("validate_snapshot", row["input"])
        start, end = proof["start"], proof["end"]
        require(start <= data["timepoint"] < end, "DENIED")
        current = data["meetings"][0]
        if row["replay_of"] is None:
            require(current["id"] not in main, "CONFLICT")
            main.add(current["id"])
        if row["chain"] is not None:
            chain = ident(row["chain"])
            require(len(data["meetings"]) >= 2 and chain not in excluded, "DENIED")
            edge(ref, ("chain", chain))
            _same(chains, group, chain)
        for item in data["meetings"] + data["documents"]:
            key = item["id"]
            require(key not in excluded, "DENIED")
            _same(immutable, ("source", key), item)
            if "rows" in item:
                require(start <= item["started_at"] <= item["ended_at"] < end, "DENIED")
                edge(ref, ("meeting", key))
                if item is not current:
                    require(item["started_at"] < current["started_at"])
                parts = item["rows"]
            else:
                require(item["family"] not in excluded, "DENIED")
                edge(ref, ("family", item["family"]))
                _same(immutable, ("version", item["family"], item["version"]), key)
                parts = item["chunks"]
                require(all(chunk["chunk_index"] == i for i, chunk in enumerate(parts)))
            for part in parts:
                require(part["id"] not in excluded, "DENIED")
                _same(immutable, ("part", part["id"]), key)

        # D/V bind all byte-preserving properties, including queries and same-name
        # relationships, to this copy; metadata must also identify every source.
        source = fields(proof["sources"].get(ref), "source_refs digest copy_version")
        ident(source["copy_version"])
        ids = [item["id"] for item in data["meetings"] + data["documents"]]
        require(source["source_refs"] == ids and source["digest"] == sha(encode(data)), "CONFLICT")

    require(set(proof["sources"]) == set(index), "DENIED")
    relations = {}
    for item in links:
        fields(item, "left right relation")
        a, b = ident(item["left"]), ident(item["right"])
        require(a in index and b in index and a != b)
        disposition = item["relation"]
        require(disposition in ("related", "independent"), "INCOMPLETE")
        _same(relations, frozenset((a, b)), disposition)
        if disposition == "related":
            join(a, b)
    for ref, row in index.items():
        if row["replay_of"] is not None:
            base = index.get(ident(row["replay_of"]))
            require(base and base["replay_of"] is None and row["partition"] == "holdout")
            for key in ("meetings", "documents"):
                require(all(x in base["input"][key] for x in row["input"][key]), "CONFLICT")
            join(ref, row["replay_of"])
    for ref, row in index.items():
        representative = index[root(ref)]
        require(all(row[k] == representative[k] for k in ("group", "partition")), "CONFLICT")

    # Substitutions are whole reserve groups authorized before S, in registered order.
    reserve = proof["reserves"]
    loss = proof["losses"]
    require(type(reserve) is list and type(loss) is list and len(loss) <= len(reserve))
    require(len({ident(key) for key in reserve}) == len(reserve))
    require(len({ident(key) for key in loss}) == len(loss))
    groups = {row["group"]: row["partition"] for row in rows}
    require(set(loss).isdisjoint(groups), "CONFLICT")
    require({g for g, p in groups.items() if p == "reserve"} == set(reserve[len(loss):]))
    require(all(groups.get(key) == "holdout" for key in reserve[:len(loss)]), "CONFLICT")
    # The external allocation binds order, diagnosis history, all edges and losses.
    require(proof["allocation"] == allocation(rows, links), "CONFLICT")


def allocation(rows, links):
    detached = [{k: v for k, v in row.items() if k != "input"} for row in rows]
    return sha(encode(dict(rows=detached, links=list(links))))


def verify(s):
    """Revalidate sealed lineage for downstream handlers. Does not grant admission."""
    fields(s, "batch run lane selections links proof")
    require(s["lane"] == "synthetic", "DENIED")
    proof = fields(s["proof"], _PROOF)
    require(proof["mode"] == "engineering" and proof["batch"] == ident(s["batch"]) and
            proof["run"] == ident(s["run"]), "DENIED")
    for key in ("domain", "custody_ref", "fidelity_ref", "exclusions_ref"):
        ident(proof[key])
    require(integer(proof["start"]) < integer(proof["end"]))
    require(type(proof["excluded"]) is list and type(proof["sources"]) is dict)
    rows, links = s["selections"], s["links"]
    require(type(rows) is list and 0 < len(rows) <= ROWS and type(links) is list and
            len(links) <= ROWS)
    _link_groups(rows, links, proof)
    require(call("primary", s), "INCOMPLETE")


def admit(rows, *, batch, run, read_proof, links=()):
    """A13. read_proof is a controller-only, current A10/A11/A12 proof reader."""
    def read():
        try:
            return deepcopy(read_proof())
        except Exception:
            raise Rejected("DENIED") from None

    require(type(links) in (list, tuple))
    s = dict(batch=batch, run=run, lane="synthetic", selections=deepcopy(rows),
             links=deepcopy(list(links)), proof=read())
    verify(s)
    require(encode(read()) == encode(s["proof"]), "CONFLICT")
    return s

def coverage(s, *, primary_only=False):
    """Return the exact alias set and transfer version for each independent group."""
    result = {}
    for row in s["selections"]:
        if primary_only and row["partition"] != "holdout":
            continue
        transfer = s["proof"]["sources"][row["snapshot_ref"]]
        version = ident(transfer["copy_version"])
        bucket = result.setdefault(row["group"], dict(sources=set(), copy_version=version))
        require(bucket["copy_version"] == version, "CONFLICT")
        bucket["sources"].update(transfer["source_refs"])
    return {k: dict(sources=sorted(r["sources"]), copy_version=r["copy_version"])
            for k, r in sorted(result.items())}
