"""Single-writer originals and recognition chain. No restart into a live batch."""
from copy import deepcopy
from secrets import token_hex
from threading import Event, Lock

from custody import Custody
from wire import Rejected, collect, decode, encode, fields, ident, integer, require, sha


def _sequence(seq):
    return f"entry{seq:09d}"


def _body(key):
    return "body" + key


def _ref(record):
    return dict(id=record["id"], sha256=record["sha256"])


def _verify_metadata(row, context, previous, seq):
    fields(row, "receipt links claim")
    rec = fields(row["receipt"], "schema batch run epoch stage_no seq id kind length "
                 "sha256 parents previous committed_at")
    require(rec["schema"] == "ccr032/1" and
            all(rec[k] == context[k] for k in ("batch", "run", "epoch")) and
            integer(rec["seq"], 1) == seq and rec["previous"] == previous and
            rec["parents"] == sha(encode(dict(links=row["links"]))), "CONFLICT")
    ident(rec["id"])
    ident(rec["kind"])
    integer(rec["length"], 1)
    integer(rec["stage_no"], 1)
    integer(rec["committed_at"])
    return rec


class Journal:
    """Internal E sink. Guard rechecks current controller authority, never input flags.

    An immutable acknowledgement or an empty stop tombstone competes for
    the same successive entry name. No file is overwritten. A crash leaves
    at most an unacknowledged claim. Stop does not acquire the writer lock.
    """

    def __init__(self, root, *, batch, run, epoch, guard, clock):
        self.batch, self.run, self.epoch = ident(batch), ident(run), integer(epoch, 1)
        self.clock, self._guard = clock, guard
        self._closed, self._writer = Event(), Lock()
        self._objects, self._entries, self._slots = {}, [], {}
        self._claimed = []
        self._pieces = {}
        self._business_count = {}
        self.check_active()
        self.volume = Custody(root)
        self.volume.reject_if_unowned()
        self._context = encode(dict(batch=batch, run=run, epoch=epoch, mode="E"))
        try:
            self.volume.create("owner", self._context)
        except OSError:
            raise Rejected("CONFLICT") from None

    def check_active(self):
        require(not self._closed.is_set(), "DENIED")
        require(self._guard() is not False and not self._closed.is_set(), "DENIED")

    def stop(self):
        """Stop always closes local authority even if the disk is unavailable."""
        if self._closed.is_set():
            return
        self._closed.set()
        seq = len(self._entries) + 1
        while True:
            try:
                self.volume.create(_sequence(seq), b"")
                return
            except FileExistsError:
                if not self.volume.metadata(_sequence(seq)):
                    return
                seq += 1

    def inventory(self):
        """Independent in-memory metadata, including a reserved but uncommitted body."""
        require(self._writer.acquire(blocking=False), "INCOMPLETE")
        try:
            count = len(self._entries)
            tip = sha(encode(self._entries[-1])) if count else sha(self._context)
            return dict(state="cleanup_only", batch=self.batch, run=self.run, epoch=self.epoch,
                        committed=count, tip=tip, claims=list(self._claimed),
                        pending=len(self._claimed)-count)
        finally:
            self._writer.release()

    def slot_events(self):
        """Controller-only replay of the entire physically ordered A19 event interval."""
        self.check_active()
        first = self._slots.get("start_timing")
        last = self._slots.get("timing_collected")
        require(first and last, "INCOMPLETE")
        start, stop = first["receipt"]["seq"], last["receipt"]["seq"]
        receipts = [deepcopy(e["receipt"]) for e in self._entries[start:stop-1]]
        require(receipts and len(receipts) == stop - start - 1, "INCOMPLETE")
        originals = self.read_many(receipts)
        result = []
        for n, (rec, raw) in enumerate(zip(receipts, originals, strict=True), start+1):
            event = fields(decode(raw), "schema release event session slot payload")
            require(rec["seq"] == n and rec["stage_no"] == first["receipt"]["stage_no"]
                    and event["schema"] == "ccr032/1" and event["event"] == rec["kind"]
                    and event["release"] == first["receipt"]["id"], "CONFLICT")
            result.append((rec, event))
        self.check_active()
        return result

    def _read_pieces(self, key):
        result = []
        for name, identity, size, digest in self._pieces.get(key, ()):
            self.check_active()
            result.append(self.volume.take(name, identity=identity, length=size, digest=digest))
        return result

    def read_index(self, receipt):
        """Only the recognized root can retrieve the bound original parts."""
        index = self.read(receipt)
        name = receipt["id"]
        try:
            parts = self._read_pieces(name)
            require(parts, "INCOMPLETE")
            rows = collect(index, receipt["sha256"], parts, batch=self.batch, run=self.run,
                           kind=receipt["kind"], parents=[_ref(p) for p in self._objects[name][1][:self._business_count[name]]])
            self.check_active()
            return rows
        except OSError:
            raise Rejected("INCOMPLETE") from None

    def _originals(self, receipts, *, many=False):
        """Validate the complete ordered prefix and all identity-bound originals."""
        self.check_active()
        latest = 0
        for receipt in receipts:
            require(type(receipt) is dict, "DENIED")
            seq = integer(receipt.get("seq"), 1)
            require(seq <= len(self._entries) and encode(receipt) ==
                    encode(self._entries[seq - 1]["receipt"]), "CONFLICT")
            latest = max(latest, seq)
        require(self.volume.metadata("owner") == self._context, "CONFLICT")
        first = self._slots.get("start_timing")
        collected = self._slots.get("timing_collected")
        timing = first and collected and latest >= collected["receipt"]["seq"]
        for index, entry in enumerate(self._entries[:latest], 1):
            self.check_active()
            require(self.volume.metadata(_sequence(index)) == encode(entry), "CONFLICT")
            # The ordered A19 side records also belong to the sealed collection.
            # Check their original bytes on every downstream use, including
            # Journal.publish's last pre-commit read, without exposing them to Q.
            if timing and first["receipt"]["seq"] < index < collected["receipt"]["seq"]:
                event = entry["receipt"]
                name = event["id"]
                self.volume.take(_body(name), identity=self._objects[name][0],
                                 length=event["length"], digest=event["sha256"])
        # Only controller-internal code sees originals; publication clients get a receipt.
        todo, verified, result = list(receipts), set(), None
        wanted = {r["id"]: None for r in receipts} if many else {}
        while todo:
            current = todo.pop()
            key = current["id"]
            if key in verified:
                continue
            self.check_active()
            identity, parents = self._objects[key]
            data = self.volume.take(_body(key), identity=identity, length=current["length"],
                                    digest=current["sha256"])
            self._read_pieces(key)
            if key in wanted:
                wanted[key] = data
            if len(receipts) == 1 and key == receipts[0]["id"]:
                result = data
            todo.extend(parents)
            verified.add(key)
        self.check_active()
        return [wanted[r["id"]] for r in receipts] if many else result

    def read_many(self, receipts):
        """Check once per prefix, retain the caller's order. No active-batch recovery."""
        require(type(receipts) in (tuple, list) and receipts)
        try:
            return self._originals(deepcopy(receipts), many=True)
        except OSError:
            raise Rejected("INCOMPLETE") from None

    def read(self, receipt):
        try:
            return self._originals([deepcopy(receipt)])
        except OSError:
            raise Rejected("INCOMPLETE") from None

    def _binding(self, kind, data, stage_no, subject, grant, slot, parents):
        self.check_active()
        require(type(data) is bytes and data)
        require(type(parents) in (list, tuple))
        try:
            self._originals(parents)
        except OSError:
            raise Rejected("INCOMPLETE") from None
        links = [_ref(x) for x in parents]
        require(len({x["id"] for x in links}) == len(links), "CONFLICT")
        claim = dict(kind=ident(kind), stage_no=integer(stage_no, 1), subject=ident(subject),
                     grant=ident(grant), slot=ident(slot), links=links, sha256=sha(data))
        return sha(encode(claim)), links

    def lookup(self, kind, data, *, stage_no, subject, grant, slot, parents=()):
        """Recheck exact bytes, role grant, stage, parent order and slot. Never reissue."""
        with self._writer:
            claim, _ = self._binding(kind, data, stage_no, subject, grant, slot, parents)
            require(slot in self._slots, "DENIED")
            entry = self._slots[slot]
            require(entry["claim"] == claim and self.read(entry["receipt"]) == data, "CONFLICT")
            self.check_active()
            return deepcopy(entry["receipt"])

    def publish(self, kind, data, *, stage_no, subject, grant, slot, parents=(),
                recheck=None, checkpoint=None, index_sha=None, parts=None, business_count=None):
        """The stage handler validates content. Here bind the actual accepted bytes."""
        with self._writer:
            parents = deepcopy(tuple(parents))
            claim, links = self._binding(kind, data, stage_no, subject, grant, slot, parents)
            require(slot not in self._slots, "CONFLICT")
            require((parts is None) == (index_sha is None))
            if parts is not None:
                require(type(parts) is list)
                parts = list(parts)
                if business_count is None:
                    business_count = len(links)
                require(integer(business_count) <= len(links))
                collect(data, index_sha, parts, batch=self.batch, run=self.run,
                        kind=kind, parents=links[:business_count])
            seq, key = len(self._entries) + 1, token_hex(16)
            require(seq <= 999_999_999 and key not in self._objects)
            previous = self._entries[-1] if self._entries else None
            if previous:
                require(stage_no >= previous["receipt"]["stage_no"], "CONFLICT")

            def check(point):
                if checkpoint:
                    checkpoint(point)
                self.check_active()

            try:
                self.volume.reserve(seq, key)
                self._claimed.append(key)
                check("reserved")
                if parts is not None:
                    bound = []
                    for i, piece in enumerate(parts):
                        self.check_active()
                        leaf = f"piece{key}_{i}"
                        token = self.volume.create(leaf, piece, check)
                        bound.append((leaf, token, len(piece), sha(piece)))
                    self._pieces[key] = tuple(bound)
                    self._business_count[key] = business_count
                identity = self.volume.create("part" + key, data, check)
                self.volume.promote("part" + key, _body(key), identity)
                check("published")
                self.volume.take(_body(key), identity=identity, length=len(data), digest=sha(data))
                when = integer(self.clock())
                require(not previous or when >= previous["receipt"]["committed_at"], "DENIED")
                rec = dict(schema="ccr032/1", batch=self.batch, run=self.run, epoch=self.epoch,
                           stage_no=stage_no, seq=seq, id=key, kind=kind, length=len(data),
                           sha256=sha(data), parents=sha(encode(dict(links=links))),
                           previous=sha(encode(previous)) if previous else sha(self._context),
                           committed_at=when)
                entry = dict(receipt=rec, links=links, claim=claim)
                meta_id = self.volume.create("pending" + key, encode(entry))
                check("before_commit")
                self._read_pieces(key)
                self._originals(parents)
                self.volume.take(_body(key), identity=identity, length=len(data), digest=sha(data))
                if recheck:
                    require(recheck() is not False, "DENIED")
                self.check_active()
                self.volume.promote("pending" + key, _sequence(seq), meta_id)
                self._entries.append(entry)
                self._slots[slot] = entry
                self._objects[key] = identity, parents
                check("committed")
                return deepcopy(rec)
            except BaseException as error:
                # Any ambiguous publication retires this batch; never overwrite/retry.
                self.stop()
                if isinstance(error, OSError):
                    raise Rejected("INCOMPLETE") from None
                raise

    @staticmethod
    def recover(root, *, expected_tip=None):
        """Metadata only. Counts aid disposal, not anti-rollback proof or read authority."""
        volume = Custody(root)
        owner = volume.metadata("owner")
        context = fields(decode(owner), "batch run epoch mode")
        require(context["mode"] == "E", "DENIED")
        count, previous, claims, valid = 0, sha(owner), [], {}
        allocated, entries = volume.ordinals()
        # Do not silently discard later cleanup claims after a journal gap.
        for index, seq in enumerate(sorted(allocated), 1):
            require(index == seq, "INCOMPLETE")
            claim = fields(decode(volume.metadata(f"claim{seq:09d}")), "seq id")
            require(integer(claim["seq"]) == seq, "CONFLICT")
            claims.append(ident(claim["id"]))
        require(len(set(claims)) == len(claims), "CONFLICT")
        for index, seq in enumerate(sorted(entries), 1):
            require(index == seq, "INCOMPLETE")
            blob = volume.metadata(_sequence(seq))
            if not blob:
                require(seq == len(entries), "CONFLICT")
                break
            row = decode(blob)
            rec = _verify_metadata(row, context, previous, seq)
            require(seq <= len(claims) and claims[seq-1] == rec["id"] and
                    rec["id"] not in valid, "CONFLICT")
            for parent in row["links"]:
                fields(parent, "id sha256")
                require(parent["id"] in valid and valid[parent["id"]] == parent["sha256"],
                        "CONFLICT")
            valid[rec["id"]] = rec["sha256"]
            previous, count = sha(blob), seq
        require(len(claims) - count in (0, 1), "INCOMPLETE")
        require(expected_tip is None or previous == expected_tip, "CONFLICT")
        return dict(state="cleanup_only", batch=context["batch"], run=context["run"],
                    epoch=context["epoch"], committed=count, tip=previous, claims=claims,
                    pending=len(claims) - count)
