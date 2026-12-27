"""Controller-owned receipts. Never follow a participant's filename when publishing."""
from contextlib import contextmanager
from dataclasses import dataclass
import os
import json
from pathlib import Path
import stat
import tempfile
import threading

from contracts import MAX_BYTES, check, code, decode, digest, sha256, strict_loads

_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _id(st):
    return st.st_dev, st.st_ino


def _plain(st):
    return not stat.S_ISLNK(st.st_mode) and not getattr(st, "st_file_attributes", 0) & _REPARSE


def _file(st):
    check(_plain(st) and stat.S_ISREG(st.st_mode) and st.st_nlink == 1
          and 0 < st.st_size <= MAX_BYTES, "DENIED")
    return _id(st)


def _root(path):
    check(path.is_absolute() and ".." not in path.parts and not str(path).startswith(("//","\\\\")),
          "DENIED")
    for part in [*reversed(path.parents), path]:
        st = part.lstat()
        check(_plain(st) and stat.S_ISDIR(st.st_mode), "DENIED")
    return _id(st)


def _signature(st):
    return (_file(st), st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _capture(path):
    """Read a pinned regular file, rejecting links, swaps and in-place edits."""
    before = _signature(path.lstat())
    flags = os.O_RDONLY | getattr(os,"O_BINARY",0) | getattr(os,"O_NOFOLLOW",0)
    with os.fdopen(os.open(path, flags), "rb") as fp:
        # On Windows lstat and fstat may expose different ctime semantics.
        # Compare identity/length/mtime across APIs and ctime within each API.
        opened = _signature(os.fstat(fp.fileno()))
        check(before[:3] == opened[:3], "CONFLICT")
        data = fp.read(MAX_BYTES + 1)
        check(len(data) == before[1] and opened == _signature(os.fstat(fp.fileno()))
              and before == _signature(path.lstat()), "CONFLICT")
    return data


@dataclass(frozen=True)
class Receipt:
    batch: str
    run: str
    id: str
    kind: str
    epoch: int
    seq: int
    length: int
    sha256: str
    previous: str

    def ref(self):
        return {"id": self.id, "sha256": self.sha256}


class Vault:
    """Fresh synthetic store. Crash reopening is inventory-only, never a new writer."""

    def __init__(self, batch, run, controller):
        self.__controller = controller
        self.batch, self.run = code(batch), code(run)
        self.root = Path(tempfile.mkdtemp(prefix="ccr031-"))
        self.inbox = self.root / "inbox"
        self.inbox.mkdir()
        self._dirs = {p: _root(p) for p in (self.root,self.inbox)}
        self._files = {}
        self._chain = {}
        self._writer = threading.RLock()
        self.retired = False

    def _anchor(self):
        check(set(self._dirs) == {self.root, self.inbox}, "DENIED")
        check(all(_root(p) == identity for p, identity in self._dirs.items()),"DENIED")

    @contextmanager
    def _serial(self):
        with self._writer:
            try:
                self._anchor()
                yield
            except OSError:
                raise ValueError("INCOMPLETE") from None

    def pickup(self, handoff, token=None):
        check(token is self.__controller,'DENIED')
        # Caller supplies an opaque id, never a path. Prefix also avoids device names.
        with self._serial():
            check(not self.retired, "DENIED")
            data = _capture(self.inbox / ("msg-" + code(handoff)))
            self._anchor()
            return data

    def _write_new(self, name, data, guard):
        self._anchor()
        temp = self.root / ("stage-" + name)
        final = self.root / name
        with temp.open("xb") as f:
            self._files[temp] = _id(os.fstat(f.fileno()))
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        check(_file(temp.lstat()) == self._files[temp] and _capture(temp) == data, "CONFLICT")
        self._anchor()
        guard()
        check(not final.exists() and not final.is_symlink(), "CONFLICT")
        # Windows rename fails on collision. POSIX tests use exclusive hard-link creation.
        if os.name == "nt":
            os.rename(temp,final)
        else:
            os.link(temp,final,follow_symlinks=False)
            temp.unlink()
        self._files[final] = self._files.pop(temp)
        check(_file(final.lstat()) == self._files[final], "CONFLICT")

    def _body(self, rec):
        data = _capture(self.root / f"obj-{rec.seq}")
        check(len(data) == rec.length and sha256(data) == rec.sha256, "CONFLICT")
        return data

    def inventory(self):
        with self._serial():
            previous = "0"*64
            for n, rec in enumerate(self._chain.values(),1):
                check(rec.previous == previous and n == rec.seq and
                      _capture(self.root / f"commit-{n}") == json.dumps(vars(rec),sort_keys=True).encode(), "CONFLICT")
                if not self.retired:
                    self._body(rec)
                previous = digest(vars(rec))
            return tuple(self._chain.values())

    def recover_index(self, expected, token=None):
        """Reopen only the protected journal up to the controller's last acknowledged tip."""
        with self._serial():
            check(token is self.__controller and self.retired, "DENIED")
            restored = {}
            for n, tip in enumerate(expected,1):
                path = self.root / f"commit-{n}"
                check(path in self._files and _file(path.lstat())==self._files[path],"CONFLICT")
                data = _capture(path)
                entry = strict_loads(data)
                check(digest(entry)==tip and entry["batch"]==self.batch and entry["run"]==self.run,
                      "CONFLICT")
                check(entry["id"] not in restored, "CONFLICT")
                restored[entry["id"]] = Receipt(**entry)
            self._chain = restored
            return self.inventory()

    def publish(self, name, data, kind, parent_ids, epoch, guard, validate, token=None):
        check(token is self.__controller,'DENIED')
        with self._serial():
            check(not self.retired, "DENIED")
            guard()
            code(name)
            records = self.inventory()
            check(all(x in self._chain and x != name for x in parent_ids), "CONFLICT")
            parents = [self._chain[x].ref() for x in parent_ids]
            obj = decode(data, batch=self.batch, run=self.run, kind=kind, parents=parents)
            validate(obj)
            if name in self._chain:
                old = self._chain[name]
                check(old.epoch == epoch and self._body(old) == data, "CONFLICT")
                guard()
                return old
            n = len(records)+1
            rec = Receipt(self.batch,self.run,name,kind,epoch,n,len(data),sha256(data),
                          digest(vars(records[-1])) if records else "0"*64)
            self._write_new(f"obj-{n}",data,guard)
            self._write_new(f"commit-{n}",json.dumps(vars(rec),sort_keys=True).encode(),guard)
            guard()
            self._chain[name] = rec
            return rec

    def read(self, name, guard, token=None):
        check(token is self.__controller,'DENIED')
        with self._serial():
            check(not self.retired, "DENIED")
            guard()
            self.inventory()
            check(name in self._chain,"DENIED")
            data = self._body(self._chain[name])
            guard()
            return data

    def purge(self, token=None):
        """Metadata-only cleanup of owned files, never recurse or delete by supplied path."""
        with self._serial():
            check(token is self.__controller and self.retired, "DENIED")
            for path, identity in list(self._files.items()):
                self._anchor()
                st = path.lstat()
                check(_plain(st) and stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and
                      _id(st) == identity, "DENIED")
                path.unlink()
                del self._files[path]
            check(not list(self.inbox.iterdir()) and set(self.root.iterdir()) == {self.inbox},
                  "INCOMPLETE")
            self.inbox.rmdir()
            self.root.rmdir()
