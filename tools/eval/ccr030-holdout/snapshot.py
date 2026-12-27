"""CCR-031 synthetic snapshots. All offsets address the verbatim source."""
from time import time_ns

from contracts import ContractError, check, code, fields, natural


def units(text):
    check(type(text) is str)
    try:
        return len(text.encode("utf-16-le")) // 2
    except UnicodeError:
        raise ContractError() from None


def validate_snapshot(data, *, now=None):
    """Keep caller's order, including same-time speakers and original block indexes."""
    fields(data, "topic timepoint meetings documents")
    meetings, docs = data["meetings"], data["documents"]
    cutoff = natural(data["timepoint"])
    check(cutoff <= (time_ns() // 1_000_000 if now is None else natural(now)))
    check(type(meetings) is list and 1 <= len(meetings) <= 8)
    check(type(docs) is list and len(docs) <= 3)
    check(units(data["topic"]) <= 60 and (len(meetings) == 1 or data["topic"].strip()))
    ids = set()

    def unique(item):
        key = code(item["id"])
        check(key not in ids)
        ids.add(key)

    total = rows = blocks = 0
    for i, meeting in enumerate(meetings):
        fields(meeting, "id started_at ended_at status source_mode rows")
        unique(meeting)
        check(meeting["status"] == "ended" and meeting["source_mode"] == "live")
        start, end = natural(meeting["started_at"]), natural(meeting["ended_at"])
        check(start <= end <= cutoff and (not i or start < meetings[0]["started_at"]))
        check(type(meeting["rows"]) is list and meeting["rows"])
        rows += len(meeting["rows"])
        check(rows <= 6000)
        last = 0
        for row in meeting["rows"]:
            fields(row, "id speaker start_ms text")
            unique(row)
            code(row["speaker"])
            last_ms = natural(row["start_ms"])
            check(last <= last_ms <= end - start)
            last = last_ms
            total += units(row["text"])
            check(row["text"].strip() and total <= 240000)

    revisions = set()
    for doc in docs:
        fields(doc, "id kb_id family version filename updated_at enabled status chunks")
        unique(doc)
        check(code(doc["kb_id"]) == docs[0]["kb_id"])
        check(doc["enabled"] is True and doc["status"] == "ready")
        check(natural(doc["updated_at"]) <= cutoff)
        code(doc["filename"])
        revision = (code(doc["family"]), code(doc["version"]))
        check(revision not in revisions)
        revisions.add(revision)
        chunks = doc["chunks"]
        check(type(chunks) is list and chunks)
        blocks += len(chunks)
        check(blocks <= 400)
        for chunk in chunks:
            fields(chunk, "id chunk_index heading text")
            unique(chunk)
            natural(chunk["chunk_index"])
            units(chunk["heading"])
            total += units(chunk["text"])
            check(chunk["text"].strip() and total <= 600000)
        check(sorted(c["chunk_index"] for c in chunks) == list(range(len(chunks))))
    return data


class Locator:
    """Position lookups distinguish equal texts, revisions and code-point boundaries."""
    def __init__(self, data):
        validate_snapshot(data)
        self._sources = {}
        for owner in data["meetings"] + data["documents"]:
            for row in owner.get("rows", owner.get("chunks")):
                self._sources[row["id"]] = owner["id"], owner.get("version"), row["text"]

    def _source(self, span):
        fields(span, "source version start end")
        key = code(span["source"])
        check(key in self._sources)
        owner, version, text = self._sources[key]
        check(span["version"] == version)
        check(natural(span["start"]) < natural(span["end"]))
        return owner, text

    def read(self, span):
        _, text = self._source(span)
        check(span["end"] <= len(text))
        return text[span["start"]:span["end"]]

    def owner(self, span):
        self.read(span)
        return self._source(span)[0]

    def dom_range(self, span):
        self.read(span)
        _, text = self._source(span)
        return dict(span, start=units(text[:span["start"]]), end=units(text[:span["end"]]))

    def from_dom(self, span):
        _, text = self._source(span)
        data = text.encode("utf-16-le")
        check(span["end"] * 2 <= len(data))
        try:
            positions = [len(data[:span[k] * 2].decode("utf-16-le")) for k in ("start", "end")]
        except UnicodeError:
            raise ContractError() from None
        return dict(span, start=positions[0], end=positions[1])

    def find_unique(self, source, fragment):
        check(code(source) in self._sources and units(fragment) > 0)
        _, version, text = self._sources[source]
        start = text.find(fragment)
        check(start >= 0 and text.find(fragment, start + 1) < 0)
        return dict(source=source, version=version, start=start, end=start + len(fragment))
