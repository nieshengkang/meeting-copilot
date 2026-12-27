"""Ordered sealed objects. The physical id and digest always name the index, if any."""
from dataclasses import dataclass

from parts import Root, unpack
from stages import ORDER, PARENTS, _CONTROL
from wire import KINDS, encode, require, sha


def custody(refs):
    return sha(encode(dict(refs=list(refs))))


@dataclass(frozen=True)
class Sealed:
    root: Root
    refs: tuple
    parents: tuple
    permit_scope: str
    approval: object
    reservation: str
    receipt: str
    seq: int
    head: str
    expires: int

    def ref(self):
        return self.root.ref()


class Records:
    def __init__(self, journal):
        self.journal = journal
        self.w = journal.w
        self._by_kind = {}
        self.release = None

    def cut(self, kind):
        return tuple(self._by_kind[k] for k in PARENTS[kind] + _CONTROL[kind])

    def parents(self, kind, *, ticket=False):
        # Business envelopes name business parents. Control records and
        # management tickets bind both business and control roots.
        chain = self.cut(kind)
        if not ticket and kind in KINDS:
            chain = chain[:len(PARENTS[kind])]
        return [row.ref() for row in chain]

    @property
    def sequence(self):
        return tuple(self._by_kind)

    def check_next(self, kind):
        n = len(self.sequence)
        require(n < len(ORDER) and kind not in self._by_kind and
                (kind == ORDER[n] or n in (1, 2) and kind in ("A", "B")), "CONFLICT")
        if n == 2:
            require(kind in ("A", "B"), "CONFLICT")
        require(self.w.seq == n and
                (not n or self._by_kind[self.sequence[-1]].head == self.w.head), "CONFLICT")
        return self.at(self.sequence[-1]).approval.ticket['stage_no'] if n else 0

    def check_root(self, root):
        require(type(root) is Root and not any(s.root.name == root.name for s in
                                                self._by_kind.values()), "CONFLICT")

    def cutoff(self, deadline):
        return min((deadline, *(r.expires for r in self._by_kind.values())))

    def at(self, kind):
        require(kind in self._by_kind, "INCOMPLETE")
        return self._by_kind[kind]

    def register(self, row):
        kind = row.root.kind
        require(row.seq == len(self.sequence) + 1 == self.w.seq and row.head == self.w.head)
        self.check_root(row.root)
        require(kind not in self._by_kind and row.parents == self.cut(kind))
        self._by_kind[kind] = row

    def load(self, root, refs, *, pending=False):
        read = self.journal.audit if pending else self.journal.read
        d = self.w.domain
        return unpack(root, tuple(read(ref) for ref in refs), batch=d["batch"], run=d["run"],
                      epoch=d["epoch"], parents=self.parents(root.kind))

    def original(self, kind):
        row = self.at(kind)
        require(row.parents == self.cut(kind) and row.seq <= self.w.seq, "CONFLICT")
        return self.load(row.root, row.refs)

    def verify_cut(self, kind):
        # Descriptors are independent of cached logical projections.
        for row in self.cut(kind):
            self.original(row.root.kind)
