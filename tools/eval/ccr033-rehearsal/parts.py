"""Lossless W projections. Whole selected snapshots, observations and judgments only."""
from dataclasses import dataclass

from approvals import digest
from wire import (BUSINESS, KINDS, ROWS, collect, decode, encode, envelope,
                  fields, ident, integer, require, sha)

# A list entry is indivisible. All remaining properties travel exactly once.
_SERIES = {"S": ("selections",), "observations": ("raw", "seen", "baseline", "events"),
           "tracks": ("marks", "findings", "events"), "answers": ("papers",),
           "timing": ("events",)}


def _rows(kind, obj):
    keys = [k for k in _SERIES[kind] if type(obj.get(k)) is list]
    require(keys and any(obj[k] for k in keys))
    header = dict(order=list(obj), sizes={k: len(obj[k]) for k in keys},
                  fixed={k: v for k, v in obj.items() if k not in keys})
    yield dict(id="metadata", payload=header)
    for k in keys:
        for i, item in enumerate(obj[k]):
            require(type(item) is dict)
            yield dict(id=k + "_" + str(i), payload=item)


def _restore(kind, rows):
    require(kind in _SERIES and len(rows) > 1 and rows[0]["id"] == "metadata")
    header = fields(rows[0]["payload"], "order sizes fixed")
    order, sizes, obj = (header[n] for n in ("order", "sizes", "fixed"))
    require(type(order) is list and type(obj) is dict and type(sizes) is dict)
    require(not (obj.keys() & sizes.keys()) and sizes.keys() <= set(_SERIES[kind]))
    require(not any(type(obj.get(k)) is list for k in _SERIES[kind]))
    require(len(order) == len(set(order)) and set(order) == obj.keys() | sizes.keys())
    cursor = 1
    for k in _SERIES[kind]:
        if k in sizes:
            n = integer(sizes[k])
            require(cursor + n <= len(rows))
            obj[k] = []
            for i in range(n):
                row = rows[cursor]
                require(row["id"] == k + "_" + str(i), "CONFLICT")
                obj[k].append(row["payload"])
                cursor += 1
    require(cursor == len(rows))
    return {k: obj[k] for k in order}


def _envelope(context, records):
    return dict(schema="ccr031/1", lane="synthetic", **context, revision=1,
                count=len(records), records=records)


def pack(kind, obj, *, batch, run, parents, epoch, chunk=None):
    """Produce a sealed root and zero or more exact parts. Never split a scalar."""
    require(type(obj) is dict)
    context = dict(batch=ident(batch), run=ident(run), kind=ident(kind), parents=parents)
    if kind not in KINDS:
        require(chunk is None)
        return (encode(dict(schema="ccr032/1", **context, epoch=integer(epoch, 1), payload=obj)),)
    if chunk is None:
        return (encode(_envelope(context, [dict(id="whole", payload=obj)])),)
    require(kind in _SERIES and integer(chunk, 1) <= BUSINESS)
    grouped, page = [], []
    base = len(encode(_envelope(context, [])))
    size = base
    for row in _rows(kind, obj):
        length = len(encode(row))
        if page and (len(page) == ROWS or size + length + 1 + len(str(len(page)+1)) > chunk):
            grouped.append(encode(_envelope(context, page)))
            size, page = base, []
        require(base + length <= chunk)
        size += length + int(bool(page))
        page.append(row)
    grouped.append(encode(_envelope(context, page)))
    require(len(grouped) <= ROWS)
    info, offset = [], 0
    for i, raw in enumerate(grouped):
        count = decode(raw)["count"]
        info.append(dict(index=i, offset=offset, count=count, length=len(raw), sha256=sha(raw)))
        offset += count
    return (encode(dict(count=offset, parts=info)), *grouped)


@dataclass(frozen=True)
class Root:
    name: str
    kind: str
    checksum: str
    total: int
    count: int
    parts: int

    def ref(self):
        return dict(id=self.name, sha256=self.checksum)

    def record(self):
        return dict(**self.ref(), kind=self.kind, total=self.total, count=self.count, parts=self.parts)

    @classmethod
    def registered(cls, row):
        fields(row, "id sha256 kind total count parts")
        root = cls(ident(row["id"]), ident(row["kind"]), digest(row["sha256"]),
                   integer(row["total"], 1), integer(row["count"], 1), integer(row["parts"]))
        require(root.parts <= ROWS and root.total <= BUSINESS * (1 + root.parts))
        require((not root.parts and root.count == 1) or
                (root.kind in _SERIES and 0 < root.parts <= root.count <= root.parts * ROWS))
        return root


def index(data, root):
    require(sha(data) == root.checksum, "CONFLICT")
    if root.parts == 0:
        require(root.total == len(data))
        return ()
    idx = fields(decode(data), "count parts")
    require(integer(idx["count"]) == root.count and type(idx["parts"]) is list and
            len(idx["parts"]) == root.parts)
    offset, size = 0, len(data)
    for i, part in enumerate(idx["parts"]):
        fields(part, "index offset count length sha256")
        require(integer(part["index"]) == i and integer(part["offset"]) == offset)
        require(integer(part["length"], 1) <= BUSINESS and integer(part["count"], 1) <= ROWS)
        digest(part["sha256"])
        size += part["length"]
        offset += part["count"]
    require(offset == root.count and size == root.total)
    return tuple(idx["parts"])


def unpack(root, files, *, batch, run, parents, epoch):
    require(len(files) == root.parts + 1, "INCOMPLETE")
    context = dict(batch=batch, run=run, kind=root.kind, parents=parents)
    index(files[0], root)
    if root.parts:
        return _restore(root.kind, collect(files[0], root.checksum, list(files[1:]), **context))
    if root.kind in KINDS:
        rec = envelope(files[0], **context)["records"]
        require(len(rec) == 1 and rec[0]["id"] == "whole")
        return rec[0]["payload"]
    obj = fields(decode(files[0]), "schema batch run kind epoch parents payload")
    require(obj["schema"] == "ccr032/1" and integer(obj["epoch"], 1) == epoch and
            all(obj[k] == v for k, v in context.items()) and type(obj["payload"]) is dict)
    return obj["payload"]


def require_atomic(**sections):
    """Apply before calibration, blind projection and full recomputation."""
    encode(sections)
    return sections
