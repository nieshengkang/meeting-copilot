"""Build one role's view from an already anonymised, current-stage assignment.

The caller resolves the approved snapshot. Assignment issues fresh aliases. Never give this function an untrusted renderer-provided assignment.
"""
from secrets import SystemRandom, token_hex
from threading import Lock

from algorithms import call
from channel import Handoff
from registry import Permit, names
from wire import Rejected, decode, encode, fields, ident, integer, require, sha


# Each entry is the *complete* field cut needed to perform this task. A missing
# field in the grant cannot silently turn an incomplete assignment into a pass.
VIEWS = {
    ("A07", "D"): ("check", "version"),
    ("A08", "D"): ("check", "count version"),
    ("A09", "D"): ("check", "proof"),
    ("A10", "D"): ("check", "proof inventory"),
    ("A12", "D"): ("check", "proof"),
    ("A12", "V"): ("check", "proof"),
    ("A13", "D"): ("check", "snapshot proof"),
    ("A14", "A"): ("discover", "snapshot rules"),
    ("A14", "B"): ("discover", "snapshot rules"),
    ("A15", "Q"): ("align", "snapshot rows"),
    ("A15", "C"): ("resolve", "snapshot rows"),
    ("A16", "Q"): ("calibrate", "snapshot rows balance"),
    ("A16", "V"): ("check", "proof inventory rows"),
    ("A18", "Q"): ("quality", "snapshot rows"),
    ("A19", "X"): ("answer", "snapshot prompt"),
    ("A19", "Y"): ("answer", "snapshot prompt"),
    # Q at A20 can only see Blind.desk(). Never send a general selection.
    ("A20", "V"): ("check", "proof"),
    ("A21", "V"): ("review", "inventory rows"),
}
_TITLES = {"version": "版本", "count": "目录计数", "proof": "核对凭据", "inventory": "清单量",
           "prompt": "当前任务", "rules": "标注规则", "balance": "配平汇总"}


def _text(value):
    require(type(value) is str and value.strip() and len(value) <= 600000)
    return value


def _sources(snapshot):
    call("validate_snapshot", snapshot)
    result = []
    for n, meet in enumerate(snapshot["meetings"]):
        label = "主会" if n == 0 else f"前会 {n}"
        for row in meet["rows"]:
            result.append(dict(source=row["id"], version=None, text=row["text"],
                               label=f'{label} · {meet["started_at"]} + {row["start_ms"]} ms · {row["speaker"]}'))
    for doc in snapshot["documents"]:
        for n, chunk in enumerate(doc["chunks"]):
            require(n == chunk["chunk_index"], "CONFLICT")
            result.append(dict(source=chunk["id"], version=doc["version"], text=chunk["text"],
                               label=f'{doc["filename"]} · {doc["version"]} · {chunk["heading"]} · {n+1}'))
    return result


def _items(rows, mode):
    require(type(rows) is list and len(rows) <= 10000)
    require(mode != "blind" or len(rows) == 1)
    seen, result = set(), []
    for row in rows:
        # Closed primitive schema, including during A18/A20. Never pass an
        # original observation, ballot, score ledger or identity mapping here.
        fields(row, "id label detail")
        key = ident(row["id"])
        require(key not in seen)
        seen.add(key)
        result.append(dict(id=key, label=_text(row["label"]), detail=_text(row["detail"])))
    if mode in ("align", "resolve", "calibrate"):
        SystemRandom().shuffle(result)
    return result


def _project(permit, data, *, recheck):
    """Return only a disposable view. Drafts never enter via an assignment."""
    try:
        require(type(permit) is Permit and permit.audience == permit.role)
        require(type(getattr(recheck, "__self__", None)) is Handoff and
                recheck.__func__ is Handoff.recheck)
        recheck(permit)
        require(type(data) is dict and data["group"] == permit.group and
                data["copy_version"] == permit.copy_version and
                names(data["source_set"]) == permit.sources)
        mode, cut = VIEWS[permit.stage, permit.role]
        require(permit.fields == names(cut.split()))
        view = dict(mode=mode, notes=[], sources=[], items=[], snapshot_ref=None)
        for key in cut.split():
            value = data[key]
            if key == "snapshot":
                view["sources"] = _sources(value)
                owners = {row['id'] for row in value['meetings'] + value['documents']}
                require(owners <= permit.sources)
                view["notes"].append(dict(name="选区时点", value=str(value["timepoint"])))
                if value["topic"]:
                    view["notes"].append(dict(name="主题", value=_text(value["topic"])))
            elif key == "rows":
                view["items"] = _items(value, mode)
            else:
                text = str(integer(value)) if key in ("inventory", "count") else _text(value)
                view["notes"].append(dict(name=_TITLES[key], value=text))
        if mode == "check":
            if "rows" in cut.split():
                require(view["items"], "INCOMPLETE")
            else:
                # One explicit disposition for a whole proof, even without a row list.
                view["items"] = [dict(id=permit.stage, label="本次核对",
                                      detail="请核对所示材料，选择符合或有差异并填写理由代号。")]
        if mode == "discover":
            view["snapshot_ref"] = ident(data["snapshot_ref"])
        encode(view)
        recheck(permit)
        return view
    except Exception:
        raise Rejected("DENIED") from None


def comparison_rows(comparison, a, b, ref, snapshot, *, disputes_only=False):
    """Render one snapshot's two sealed ballots without author IDs or stable row IDs."""
    sources = {s["source"]: s for s in _sources(snapshot)}
    locator = call("Locator", snapshot)

    def spans(positions):
        return "、".join(f'{sources[pos["source"]]["label"]} [{pos["start"]},{pos["end"]}) '
                         + locator.read(pos) for pos in positions)

    def item(event):
        lines = [ident(event["kind"]) + " · " + ident(event["status"])]
        for k in ("evidence", "related", "distractors", "reply_evidence"):
            if event.get(k):
                lines.append(k + "　" + spans(event[k]))
        for k in ("semantic", "criteria"):
            for field, value in event.get(k, {}).items():
                if value:
                    lines.append(ident(field) + "　" + spans(value))
        for option in event.get("accepted", []):
            lines.append("等价组合　" + spans(option))
        if event.get("exclusion"):
            lines.append("排除理由　" + ident(event["exclusion"]))
        if "explicit" in event:
            lines.append("明确待处理" if event["explicit"] else "非明确待处理")
        return "\n".join(lines)

    def index(ballot):
        return {e["id"]: e for row in ballot["rows"] if row["snapshot_ref"] == ref
                for e in row["events"]}

    result = []
    left, right = index(a), index(b)
    for group in comparison["groups"]:
        if group["snapshot_ref"] != ref or (disputes_only and not group["reasons"]):
            continue
        sides = ["\n".join(item(events[key]) for key in ids) or "无发现"
                 for ids, events in ((group["left"], left), (group["right"], right))]
        SystemRandom().shuffle(sides)
        reasons = "、".join(ident(r) for r in group["reasons"])
        result.append(dict(id=group["id"], label=reasons or "待确认",
                           detail="\n\n".join(sides)))
    return result


class Assignment:
    """Controller-side alias table scoped to a single permit and one submission."""

    def __init__(self, permit, data, *, recheck):
        self._permit, self._check = permit, recheck
        self._task = None
        if permit.stage == "A19":
            try:
                sealed = encode(dict(snapshot=data["snapshot"], prompt=data["prompt"]))
                data = dict(data, **decode(sealed))
                self._task = sha(sealed)
            except Exception:
                raise Rejected("DENIED") from None
        view = _project(permit, data, recheck=recheck)
        self._rows, self._sources = {}, {}
        for row in view["items"]:
            alias = token_hex(16)
            self._rows[alias], row["id"] = row["id"], alias
        for row in view["sources"]:
            alias = token_hex(16)
            self._sources[alias] = (row["source"], row["version"], len(row["text"]))
            row["source"] = alias
        self._snapshot = view["snapshot_ref"]
        if self._snapshot:
            view["snapshot_ref"] = token_hex(16)
        self._bytes = encode(view)
        self._lock = Lock()

    def view(self):
        with self._lock:
            require(self._bytes is not None, "DENIED")
            self._check(self._permit)
            return decode(self._bytes)

    def matches(self, snapshot, prompt):
        """A19 controller-only binding to the actual projected input and task."""
        with self._lock:
            require(self._bytes is not None and self._task is not None, "DENIED")
            self._check(self._permit)
            return self._task == sha(encode(dict(snapshot=snapshot, prompt=prompt)))

    def _positions(self, obj):
        if type(obj) is list:
            for row in obj:
                self._positions(row)
        if type(obj) is dict:
            if "source" in obj:
                fields(obj, "source version start end")
                source, version, size = self._sources[ident(obj["source"])]
                require(version == obj["version"] and integer(obj["start"]) < integer(obj["end"]) <= size)
                obj["source"] = source
            else:
                for item in obj.values():
                    self._positions(item)

    def restore_attempt(self, permit, submission):
        """A19 only. Retry may use this slot's view, never another slot's alias."""
        with self._lock:
            require(permit is self._permit and permit.stage == "A19" and
                    permit.role in ("X", "Y") and self._bytes is not None, "DENIED")
            self._check(permit)
            try:
                result = decode(encode(submission))
                self._positions(result)
                self._check(permit)
                return result
            except Exception:
                raise Rejected("DENIED") from None

    def _clear(self):
        self._bytes = self._task = self._snapshot = None
        self._rows.clear()
        self._sources.clear()

    def close(self):
        with self._lock:
            self._clear()

    def restore(self, permit, submission):
        """Undo aliasing once. The receiving stage must still validate the full event."""
        with self._lock:
            require(permit is self._permit and self._bytes is not None, "DENIED")
            self._check(permit)
            try:
                view = decode(self._bytes)
                result = decode(encode(submission))
                mode = view["mode"]
                if mode == "discover":
                    fields(result, "snapshot_ref events")
                    require(result["snapshot_ref"] == view["snapshot_ref"])
                    result["snapshot_ref"] = self._snapshot
                elif mode == "align":
                    ids = fields(result, "confirmed")["confirmed"]
                    require(type(ids) is list and len(ids) == len(set(ids)))
                    result["confirmed"] = [self._rows[ident(k)] for k in ids]
                elif mode != "answer":
                    key = "rulings" if mode == "resolve" else "reviewed"
                    rows = fields(result, key)[key]
                    require(type(rows) is list and len(rows) == len(self._rows))
                    require({row["id"] for row in rows} == self._rows.keys())
                    for row in rows:
                        if mode == "check":
                            fields(row, "id decision reason positions")
                            require(row["decision"] in ("verified", "blocked") and row["positions"] == [])
                            ident(row["reason"])
                        row["id"] = self._rows[row["id"]]
                self._positions(result)
                self._check(permit)
                return result
            except Exception:
                raise Rejected("DENIED") from None
            finally:
                self._clear()


def project(permit, data, *, recheck):
    """Read-only projection. Keep the Assignment for any editable view."""
    return Assignment(permit, data, recheck=recheck).view()
