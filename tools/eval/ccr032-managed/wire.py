"""CCR-032 control framing and byte-bound business envelopes. No I/O or authority."""
import hashlib
import json
import re

MAX_INT = (1 << 53) - 1
CONTROL = 64 * 1024
BUSINESS = 32 * 1024 * 1024
ROWS = 10_000
KINDS = frozenset("S A B L C G M P F observations answers timing tracks verdict cleanup".split())


class Rejected(ValueError):
    def __init__(self, code="INVALID"):
        self.code = code if code in ("INVALID", "CONFLICT", "DENIED", "INCOMPLETE") else "INVALID"
        super().__init__(self.code)


def require(cond, code="INVALID"):
    if not cond:
        raise Rejected(code)


def fields(obj, names, optional=()):
    mandatory = set(names.split() if isinstance(names, str) else names)
    optional = set(optional.split() if isinstance(optional, str) else optional)
    require(type(obj) is dict and mandatory <= obj.keys() <= mandatory | optional)
    return obj


def ident(s):
    require(type(s) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", s))
    return s


def integer(n, minimum=0):
    require(type(n) is int and minimum <= n <= MAX_INT)
    return n


def sha(data):
    require(type(data) is bytes)
    return hashlib.sha256(data).hexdigest()


def _strict(o, level=0):
    if type(o) in (list, dict):
        require(level < 16)
        if type(o) is dict:
            for k, v in o.items():
                require(type(k) is str)
                k.encode()
                _strict(v, level + 1)
        else:
            for v in o:
                _strict(v, level + 1)
    elif type(o) is int:
        integer(o, -MAX_INT)
    elif type(o) is str:
        o.encode()
    else:
        require(o is None or type(o) is bool)


def _pairs(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def _invalid(_):
    raise Rejected()


def encode(obj):
    try:
        require(type(obj) is dict)
        _strict(obj)
        data = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        require(len(data) <= BUSINESS)
        return data
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise Rejected() from None


def decode(data):
    try:
        require(type(data) is bytes and 0 < len(data) <= BUSINESS)
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs,
                         parse_constant=_invalid, parse_float=_invalid)
        require(type(obj) is dict)
        _strict(obj)
        return obj
    except (ValueError, RecursionError, OverflowError):
        raise Rejected() from None


def frame(obj, *, business=False):
    data = encode(obj)
    require(len(data) <= (BUSINESS if business else CONTROL))
    return len(data).to_bytes(4, "big") + data


def _length(head, business):
    require(type(head) is bytes and len(head) == 4)
    size = int.from_bytes(head, "big")
    require(0 < size <= (BUSINESS if business else CONTROL))
    return size


def unframe(data, *, business=False):
    require(type(data) is bytes and len(data) >= 4)
    require(_length(data[:4], business) == len(data) - 4)
    return decode(data[4:])


def receive(read_exact, *, business=False):
    """Validate the prefix before asking the transport to allocate any body."""
    n = _length(read_exact(4), business)
    body = read_exact(n)
    require(type(body) is bytes and len(body) == n)
    return decode(body)


def _refs(refs):
    require(type(refs) is list and len(refs) <= ROWS)
    ids = set()
    for ref in refs:
        fields(ref, "id sha256")
        key = ident(ref["id"])
        require(key not in ids and type(ref["sha256"]) is str and
                re.fullmatch("[0-9a-f]{64}", ref["sha256"]))
        ids.add(key)


def envelope(data, *, batch, run, kind, parents):
    """E is the only admitted lane. A caller cannot select a different one."""
    obj = fields(decode(data), "schema lane batch run kind revision parents count records")
    require(obj["schema"] == "ccr031/1" and obj["lane"] == "synthetic", "DENIED")
    require((obj["batch"], obj["run"], obj["kind"]) ==
            (ident(batch), ident(run), ident(kind)) and kind in KINDS, "CONFLICT")
    require(integer(obj["revision"]) == 1 and type(obj["records"]) is list)
    require(integer(obj["count"]) == len(obj["records"]) <= ROWS)
    _refs(obj["parents"])
    require(obj["parents"] == parents, "CONFLICT")
    ids = set()
    for row in obj["records"]:
        fields(row, "id payload")
        name = ident(row["id"])
        require(name not in ids and type(row["payload"]) is dict)
        ids.add(name)
    return obj


def collect(index_bytes, expected_sha, parts, **context):
    """Read a complete, externally bound ordered index. Never infer missing pieces."""
    require(sha(index_bytes) == expected_sha, "CONFLICT")
    idx = fields(decode(index_bytes), "count parts")
    require(type(idx["parts"]) is list and type(parts) is list and
            0 < len(idx["parts"]) == len(parts) <= ROWS, "INCOMPLETE")
    rows, ids = [], set()
    for i, (entry, data) in enumerate(zip(idx["parts"], parts, strict=True)):
        fields(entry, "index offset count length sha256")
        require(integer(entry["index"]) == i and integer(entry["offset"]) == len(rows))
        require(type(data) is bytes and len(data) == integer(entry["length"]) and
                sha(data) == entry["sha256"], "CONFLICT")
        obj = envelope(data, **context)
        require(integer(entry["count"]) == obj["count"] and (len(parts) == 1 or obj["count"]))
        for row in obj["records"]:
            require(row["id"] not in ids, "CONFLICT")
            ids.add(row["id"])
            rows.append(row)
    require(len(rows) == integer(idx["count"]), "INCOMPLETE")
    return rows
