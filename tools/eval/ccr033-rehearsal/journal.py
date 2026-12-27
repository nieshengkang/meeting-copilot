"""Single writer. Physical publication only prepares objects for W recognition."""
from contextlib import contextmanager
from dataclasses import asdict
import re
from secrets import token_hex
from threading import Lock

from custody import Custody
from volume import Volume
from wire import BUSINESS, Rejected, encode, fields, ident, integer, require, sha
from witness import Witness


def _row(row):
    fields(row, "object_ref kind category length sha256 reservation status disposal binding")
    if row["binding"] is not None:
        item = fields(row["binding"], "volume identity created")
        require(re.fullmatch("[0-9a-f]{16}", item["volume"]) and
                re.fullmatch("[0-9a-f]{32}", item["identity"]) and item["identity"] != "0"*32
                and re.fullmatch("[0-9a-f]{16}", item["created"]) and item["created"] != "0"*16)
    require(re.fullmatch("[a-f0-9]{32}", row["object_ref"]) and
            re.fullmatch("[a-f0-9]{64}", row["sha256"]) and
            integer(row["length"], 1) <= BUSINESS)
    for key in ("kind", "category", "reservation"):
        ident(row[key])
    require((row["status"] == "held" and row["disposal"] is None) or
            (row["status"] == "disposed" and ident(row["disposal"])))


class Journal:
    """The managed host supplies this exact live Witness, never a filesystem path."""

    def __init__(self, w):
        require(type(w) is Witness and not w.closed and w.seq == 0, "DENIED")
        self._initialize(w)
        # No resumption after a previous stage, stopped run or untracked copy.
        require(not self.metadata(), "CONFLICT")

    @classmethod
    def recover(cls, w):
        require(type(w) is Witness and w.closed and w.anchor["stop_seq"], "DENIED")
        instance = object.__new__(cls)
        instance._initialize(w)
        return instance

    def _initialize(self, w):
        self._w, self._lock = w, Lock()
        self._objects, self._published, self._seen = {}, {}, set()
        self._disk = Custody(Volume(self._policy()))

    w = property(lambda self: self._w)

    def _query(self, purpose, **params):
        op = "inventory" if self.w.closed else "current"
        result = self.w.call(op, purpose=purpose, **params)
        if op == "inventory":
            self.w.cleanup_now()
        else:
            self.w.now()
        return result

    def _policy(self):
        reply = fields(self._query("custody_policy"), "domain policy")
        require(reply["domain"] == self.w.domain, "DENIED")
        return reply["policy"]

    def _live(self):
        require(not self.w.closed and self._policy() == self._disk.volume.policy
                and not self.w.closed, "DENIED")

    @contextmanager
    def _operation(self, *, ledger=False):
        # Contention never delays the independent stop channel.
        require(self._lock.acquire(blocking=False), "CONFLICT")
        try:
            if not ledger:
                self._live()
            yield
            if not ledger:
                self._live()
        except Exception:
            if not self.w.closed:
                try:
                    self.w.call("stop", reason="custody")
                except Exception:
                    pass  # Witness has already closed its local gate.
            raise Rejected("DENIED") from None
        finally:
            self._lock.release()

    def _write(self, root, data, kind, category):
        ref = token_hex(16)
        require(ref not in self._seen, "CONFLICT")
        self._seen.add(ref)
        held = self.w.call("reserve", purpose="custody", object_ref=ref,
                           kind=kind, category=category, length=len(data), sha256=sha(data))
        self._live()

        def bind(binding):
            # W1 persists this second reservation against the original hold.
            # Its independent inventory returns the joined binding after a crash.
            self.w.call("reserve", purpose="custody_binding", parent=held["reservation"],
                        object_ref=ref, binding=binding)

        return self._disk.seal(root, ref, data, self._live, bind), held["reservation"]

    def stage(self, data, *, kind, category):
        require(type(data) is bytes and 0 < len(data) <= BUSINESS)
        ident(kind)
        ident(category)
        with self._operation():
            with self._disk.volume.directory() as root:
                body, hold = self._write(root, data, kind, category)
                # The pending descriptor is itself registered before it can exist.
                record = asdict(body)
                for field in ("created", "written", "changed"):
                    record["stamp"][field] = f"{record['stamp'][field]:016x}"
                raw = encode(dict(domain=self.w.domain, kind=kind, category=category,
                                  reservation=hold, object=record))
                descriptor, _ = self._write(root, raw, kind, "pending")
            self._objects[body.ref] = body, descriptor
            return body.ref

    def _read(self, ref):
        body, descriptor = self._objects[ref]
        with self._disk.volume.directory() as root:
            self._disk.read(root, descriptor)
            self._live()
            return self._disk.read(root, body)

    def audit(self, ref):
        """Only for the controller's pre-recognition verification of pending objects."""
        require(ident(ref) in self._objects and ref not in self._published, "DENIED")
        with self._operation():
            require(ref not in self._published, "DENIED")
            return self._read(ref)

    def publish(self, refs, reservation, receipt):
        """The provider matches the ordered reference digest against recognition."""
        require(type(refs) is tuple and 0 < len(refs) <= 10001 and
                all(ident(ref) in self._objects for ref in refs) and len(set(refs)) == len(refs))
        binding = dict(reservation=ident(reservation), receipt=ident(receipt),
                       custody=sha(encode(dict(refs=list(refs)))))
        with self._operation():
            # A provider lookup alone must never reconstruct a working run.
            require(self.w._receipts.get(reservation) == receipt and
                    not self._published.keys() & set(refs), "CONFLICT")
            require(self._query("custody_publication", **binding) == binding, "DENIED")
            for ref in refs:
                self._read(ref)
            require(self._query("custody_publication", **binding) == binding, "DENIED")
            self._published.update(dict.fromkeys(refs, binding))

    def read(self, ref):
        require(ident(ref) in self._published, "DENIED")
        with self._operation():
            binding = self._published[ref]
            require(self._query("custody_publication", **binding) == binding, "DENIED")
            data = self._read(ref)
            require(self._query("custody_publication", **binding) == binding, "DENIED")
            return data

    def _inventory(self):
        anchor, rows, manifest, seen, reservations = self.w.anchor, [], None, set(), set()
        digest = "0" * 64
        identities, policy = set(), self._disk.volume.policy
        while True:
            page = fields(self._query("custody_inventory", offset=len(rows)),
                          "domain offset manifest more rows")
            require(page["domain"] == self.w.domain and integer(page["offset"]) == len(rows)
                    and type(page["rows"]) is list and type(page["more"]) is bool
                    and (page["rows"] or not page["more"]), "CONFLICT")
            if not rows:
                manifest = page["manifest"]
            require(page["manifest"] == manifest, "CONFLICT")
            for row in page["rows"]:
                _row(row)
                binding = row["binding"]
                if binding is not None:
                    require(binding["volume"] == policy["volume"] and
                            binding["identity"] != policy["directory"] and
                            binding["identity"] not in identities, "CONFLICT")
                    identities.add(binding["identity"])
                require(row["object_ref"] not in seen and row["reservation"] not in reservations,
                        "CONFLICT")
                seen.add(row["object_ref"])
                reservations.add(row["reservation"])
                digest = sha(encode(dict(prior=digest, row=row)))
                rows.append(row.copy())
            if not page["more"]:
                break
        latest = self.w.anchor
        require(digest == manifest and all(anchor[k] == latest[k] for k in
                ("domain", "occupied", "head", "stop_seq", "cleanup")), "CONFLICT")
        return rows

    def metadata(self):
        """Reconcile from protected reservations, without opening any data stream."""
        with self._operation(ledger=True):
            policy = self._disk.volume.policy
            require(self._policy() == policy, "DENIED")
            rows = self._inventory()
            self._disk.survey(rows)
            require(self._policy() == policy, "DENIED")
            again = self._inventory()
            require(len(rows) == len(again) and
                    all(row == other | {"physical": row["physical"]}
                        for row, other in zip(rows, again)), "CONFLICT")
            return tuple(rows)
