"""Bounded immutable copies on the controller's exclusive, registered volume.

Only the controller supplies directory handles and object numbers.  This is
not a Windows ACL enrolment API. W requires a separately approved manager.
"""
import os
import re
import stat
from pathlib import Path

from wire import BUSINESS, encode, integer, require, sha


def _key(info):
    return info.st_dev, info.st_ino


def _stamp(info):
    return _key(info), info.st_size, info.st_mtime_ns


def _ordinary(info, *, folder=False):
    require(not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            "DENIED")
    require(info.st_ino and (stat.S_ISDIR(info.st_mode) if folder else
                            stat.S_ISREG(info.st_mode) and info.st_nlink == 1), "DENIED")
    return info


def _directory(root):
    require(root.is_absolute() and not root.drive.startswith("\\\\") and
            '..' not in root.parts and ':' not in str(root)[len(root.drive):], "DENIED")
    for directory in reversed(root.parents):
        _ordinary(directory.lstat(), folder=True)
    require(root.resolve(strict=True) == root, "DENIED")
    return _key(_ordinary(root.lstat(), folder=True))


class Custody:
    """No paths from the transport. All leaves are controller-assigned names."""

    def __init__(self, root):
        self.root = Path(root)
        self.identity = _directory(self.root)

    def _path(self, name):
        require(type(name) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name),
                "DENIED")
        require(_directory(self.root) == self.identity, "DENIED")
        return self.root / name

    def _stat(self, name):
        info = _ordinary(self._path(name).lstat())
        require(info.st_dev == self.identity[0], "DENIED")
        return info

    def take(self, name, *, length, digest, identity=None):
        """Check the opened file before/after reading and detach immutable bytes."""
        path = self._path(name)
        before = self._stat(name)
        require(0 < length <= BUSINESS and before.st_size == length, "CONFLICT")
        if identity is not None:
            require(_key(before) == identity, "DENIED")
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
        with os.fdopen(os.open(path, flags), 'rb') as fp:
            require(_stamp(_ordinary(os.fstat(fp.fileno()))) == _stamp(before), "DENIED")
            blob = fp.read(length + 1)
            after = _ordinary(os.fstat(fp.fileno()))
            require(_stamp(before) == _stamp(after) == _stamp(self._stat(name)), "CONFLICT")
        require(len(blob) == length and sha(blob) == digest, "CONFLICT")
        return blob

    def metadata(self, name):
        """Controller-only recovery metadata. Never open a payload or temporary copy."""
        require(re.fullmatch(r"(?:entry|claim)[0-9]{9}|owner", name), "DENIED")
        path = self._path(name)
        info = self._stat(name)
        require(info.st_size <= BUSINESS, "INCOMPLETE")
        with path.open("rb") as fp:
            require(_stamp(_ordinary(os.fstat(fp.fileno()))) == _stamp(info), "DENIED")
            data = fp.read(info.st_size + 1)
            require(_stamp(_ordinary(os.fstat(fp.fileno()))) == _stamp(info) ==
                    _stamp(self._stat(name)) and len(data) == info.st_size, "CONFLICT")
        return data

    def create(self, name, data, checkpoint=None):
        require(type(data) is bytes and len(data) <= BUSINESS)
        with self._path(name).open("xb", buffering=0) as fp:
            if checkpoint:
                checkpoint("staged")
            require(fp.write(data) == len(data), "INCOMPLETE")
            os.fsync(fp.fileno())
            info = _ordinary(os.fstat(fp.fileno()))
            require(_stamp(info) == _stamp(self._stat(name)), "DENIED")
        if checkpoint:
            checkpoint("flushed")
        return _key(info)

    def promote(self, temporary, name, identity):
        """Move to a fresh name. Windows rename is atomic and refuses replacement."""
        require(_key(self._stat(temporary)) == identity, "DENIED")
        src, dst = self._path(temporary), self._path(name)
        if os.name == "nt":
            os.rename(src, dst)
        else:
            os.link(src, dst)
            src.unlink()
        require(_key(self._stat(name)) == identity, "CONFLICT")

    def reserve(self, seq, object_id):
        """The disposal inventory is durable before either business file exists."""
        self.create(f"claim{seq:09d}", encode(dict(seq=seq, id=object_id)))

    def reject_if_unowned(self):
        require(not any(self.root.iterdir()), "CONFLICT")

    def missing(self, name):
        try:
            self._path(name).lstat()
            return False
        except FileNotFoundError:
            return True

    def ordinals(self):
        """Only anonymous control entries inside the manager-created private root."""
        require(_directory(self.root) == self.identity, "DENIED")
        claims, entries = set(), set()
        with os.scandir(self.root) as items:
            for item in items:
                m = re.fullmatch(r"(entry|claim)([0-9]{9})", item.name)
                if m:
                    (claims if m[1] == "claim" else entries).add(integer(int(m[2]), 1))
        require(_directory(self.root) == self.identity, "DENIED")
        return claims, entries
