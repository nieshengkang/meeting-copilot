"""CCR-031 wire format. Digests detect drift, they never grant access."""
from __future__ import annotations

import hashlib
import json
import re

SCHEMA = "ccr031/1"
MAX_BYTES = 32 * 1024 * 1024
MAX_ROWS = 10_000
MAX_INT = (1 << 53) - 1
KINDS = frozenset("S A B L C G M P F observations answers timing tracks verdict cleanup".split())
ERRORS = frozenset(("INVALID", "DENIED", "CONFLICT", "INCOMPLETE"))


class ContractError(ValueError):
    def __init__(self, reason="INVALID"):
        self.code = reason if reason in ERRORS else "INVALID"
        super().__init__(self.code)


def check(condition, code="INVALID"):
    if not condition:
        raise ContractError(code)


def fields(obj, required, optional=()):
    req = set(required.split() if isinstance(required, str) else required)
    opt = set(optional.split() if isinstance(optional, str) else optional)
    check(type(obj) is dict and req <= obj.keys() <= req | opt)
    return obj


def code(value):
    check(type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value))
    return value


def natural(n, minimum=0):
    check(type(n) is int and minimum <= n <= MAX_INT)
    return n


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def digest(obj):
    """Logical identity inside a single Python evaluator. NOT a wire receipt."""
    return sha256(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True,
                             allow_nan=False).encode("utf-8"))


def _pairs(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs))
    return obj


def _reject(_):
    raise ContractError()


def _strict(obj, depth=0):
    if type(obj) in (dict, list):
        check(depth < 16)
        if type(obj) is dict:
            for k, v in obj.items():
                check(type(k) is str)
                k.encode("utf-8")
                _strict(v, depth + 1)
        else:
            for v in obj:
                _strict(v, depth + 1)
    elif type(obj) is str:
        obj.encode("utf-8")
    elif type(obj) is int:
        check(abs(obj) <= MAX_INT)
    else:
        check(obj is None or type(obj) is bool)


def strict_loads(data):
    try:
        if type(data) is str:
            data = data.encode("utf-8")
        check(type(data) is bytes and len(data) <= MAX_BYTES)
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs,
                         parse_float=_reject, parse_constant=_reject)
        _strict(obj)
        return obj
    except (ValueError, RecursionError, OverflowError):
        raise ContractError() from None


def header(obj):
    fields(obj, "schema lane batch run kind revision parents count records")
    check(obj["schema"] == SCHEMA and obj["lane"] == "synthetic", "DENIED")
    code(obj["batch"])
    code(obj["run"])
    check(code(obj["kind"]) in KINDS)
    check(natural(obj["revision"], 1) == 1, "CONFLICT")
    check(type(obj["records"]) is list and
          natural(obj["count"]) == len(obj["records"]) <= MAX_ROWS)
    check(type(obj["parents"]) is list)
    names = set()
    for parent in obj["parents"]:
        fields(parent, "id sha256")
        key = code(parent["id"])
        check(key not in names and type(parent["sha256"]) is str
              and re.fullmatch("[0-9a-f]{64}", parent["sha256"]))
        names.add(key)
    ids = set()
    for item in obj["records"]:
        # A transport row wraps exactly one typed payload. Its semantic validator
        # belongs to the handler for this kind and must run before publication.
        fields(item, "id payload")
        key = code(item["id"])
        check(key not in ids and type(item["payload"]) is dict)
        ids.add(key)
    return obj


def packet(kind, rows, *, batch, run, parents=(), revision=1):
    obj = header(dict(schema=SCHEMA, lane="synthetic", batch=batch, run=run, kind=kind,
                      revision=revision, parents=list(parents), count=len(rows), records=rows))
    try:
        _strict(obj)
        data = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        check(len(data) <= MAX_BYTES)
        return data
    except (ValueError, RecursionError, OverflowError):
        raise ContractError() from None


def decode(data, *, batch, run, kind, parents):
    obj = header(strict_loads(data))
    check((obj["batch"], obj["run"], obj["kind"], obj["parents"]) ==
          (batch, run, kind, list(parents)), "CONFLICT")
    return obj


def split_rows(parts, index):
    """Check a sealed, ordered index. Never infer a missing part from file names."""
    check(len(parts) == len(index) > 0)
    ids, rows = set(), []
    for data, expected in zip(parts, index, strict=True):
        fields(expected, "offset count sha256")
        check(sha256(data) == expected["sha256"] and
              natural(expected["offset"]) == len(rows), "CONFLICT")
        obj = header(strict_loads(data))
        check(natural(expected["count"]) == obj["count"])
        key = tuple(obj[k] for k in ("batch", "run", "kind", "revision", "parents"))
        if not rows:
            identity = key
        check(key == identity and (len(parts) == 1 or obj["count"] > 0))
        for row in obj["records"]:
            check(row["id"] not in ids)
            ids.add(row["id"])
            rows.append(row)
    return rows
