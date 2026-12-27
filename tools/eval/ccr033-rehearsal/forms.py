"""Controller-only anonymous positions and unseeded A/B event reconstruction."""
from copy import deepcopy
from secrets import token_hex

from algorithms import call
from calibration import spec
from wire import ROWS, Rejected, fields, ident, integer, require

SEMANTIC = "object action scope condition unit version purpose lifecycle".split()
CRITERIA = "precondition operation expected evidence".split()
_EXTRA = {"question": "explicit reply_evidence", "clause": "accepted distractors exclusion",
          "case": "criteria", "decision": "related"}


def clause_exclusion(status, value):
    """'none' belongs to the response form only. Positive events use null."""
    if status == "positive":
        require(value is None)
    else:
        require(status == "negative" and ident(value) in spec("clause")["reasons"] and
                value != "none")
    return value


class Sources:
    """One projection, one random namespace, no textual first-match fallback."""
    def __init__(self, row):
        data = row["input"]
        self._locator = call("Locator", data)
        self._items, self._in, self._out = [], {}, {}
        # Local ordinal aliases preserve equality without exposing source IDs.
        speakers = {}
        for i, meeting in enumerate(data["meetings"]):
            for j, speech in enumerate(meeting["rows"]):
                name = speakers.setdefault(speech["speaker"], len(speakers)+1)
                at = meeting["started_at"] + speech["start_ms"]
                label = (f"会议 {i+1} · {meeting['started_at']}–{meeting['ended_at']} · "
                         f"第 {j+1} 句 · 发言人 {name} · {at}")
                self._add(speech, label, None)
        for i, doc in enumerate(data["documents"]):
            for block in doc["chunks"]:
                label = (f"文档 {i+1} · {doc['filename']} · {doc['version']} · "
                         f"{doc['updated_at']} · 第 {block['chunk_index']+1} 块 · {block['heading']}")
                self._add(block, label, doc["version"])

    def _add(self, part, label, version):
        key = token_hex(16)
        require(key not in self._in and part["id"] not in self._out)
        self._in[key] = (part["id"], version)
        self._out[part["id"]] = key
        self._items.append(dict(key=key, label=label, text=part["text"],
                                document=version is not None))

    @property
    def items(self):
        return deepcopy(self._items)

    def encode(self, position):
        try:
            dom = self._locator.dom_range(position)
            require(self._locator.from_dom(dom) == position)
            return dict(key=self._out[dom["source"]], start=dom["start"], end=dom["end"])
        except Exception:
            raise Rejected("DENIED") from None

    def span(self, position):
        try:
            fields(position, "key start end")
            source, version = self._in[ident(position["key"])]
            dom = dict(source=source, version=version, start=integer(position["start"]),
                       end=integer(position["end"]))
            require(dom["start"] < dom["end"])
            decoded = self._locator.from_dom(dom)
            require(self.encode(decoded) == position and self._locator.read(decoded).strip())
            return decoded
        except Exception:
            raise Rejected("DENIED") from None

    def _ranges(self, rows, *, required=False, document=None):
        require(type(rows) is list and int(required) <= len(rows) <= ROWS)
        result = [self.span(p) for p in rows]
        require(len({(p["source"], p["start"], p["end"]) for p in result}) == len(rows))
        if document is not None:
            require(all((p["version"] is not None) == document for p in result))
        return result

    def decode(self, event, event_id):
        require(type(event) is dict and ident(event.get("kind")) in _EXTRA)
        kind = event["kind"]
        fields(event, "kind status evidence semantic " + _EXTRA[kind])
        values = fields(event["semantic"], SEMANTIC)
        sem = {k: self._ranges(values[k], required=k not in ("condition", "unit", "version"))
               for k in SEMANTIC}
        result = dict(id=ident(event_id), kind=kind, status=ident(event["status"]),
                      evidence=self._ranges(event["evidence"], required=True, document=False),
                      semantic=sem)
        if kind == "question":
            require(type(event["explicit"]) is bool)
            result.update(explicit=event["explicit"],
                          reply_evidence=self._ranges(event["reply_evidence"], document=False))
        elif kind == "clause":
            groups = event["accepted"]
            require(type(groups) is list and len(groups) <= ROWS)
            result.update(accepted=[self._ranges(g, required=True, document=True) for g in groups],
                          distractors=self._ranges(event["distractors"], document=True),
                          exclusion=clause_exclusion(event["status"], event["exclusion"]))
        elif kind == "decision":
            result["related"] = self._ranges(event["related"], document=False)
        else:
            criteria = fields(event["criteria"], CRITERIA)
            result["criteria"] = {k: self._ranges(criteria[k]) for k in CRITERIA}
        return result
