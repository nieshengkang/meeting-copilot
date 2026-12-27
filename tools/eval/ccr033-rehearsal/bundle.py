"""Pinned CCR-031 inputs. Paths are relative to the protected distribution."""
import os
import stat
import sys
from pathlib import Path

from wire import Rejected, require, sha

# 5214d79. These are exact bytes, including line endings.
FROZEN = {
    "contracts.py": (5328, "3decb2c509e532da703513c2768af815f643f3f8e2249481ca50df0250e9221c"),
    "snapshot.py": (4899, "44f1bfe5711fac44a6e050f3d5408609fe91e27fa7662c11f853a414f95a1928"),
    "partition.py": (4209, "88f193b66e773e67073652671f383dd41e612466c0f5e1c23fb3dc9ae7ba87f3"),
    "ballots.py": (3960, "061c5d27886ef4fb946a17c5305a9d39ae9f8159b476ac497747ffe6ea62b6be"),
    "alignment.py": (5448, "e81de80edb388e5b0e386b2bc60011b4c01cfa5e5f5772fe4ee10c254201ed12"),
    "manifest.py": (13155, "6ac3fb4254efb40af0ba40ce2fd338fbfdc759996db2c641f68078959cc613f7"),
    "schedule.py": (5541, "92d71cae019e964eff1c3743369d34ed7bd2e4284a89ecc70c4cd3338c55b6c5"),
    "timing.py": (5933, "9abaf7b8040d9b64cd157f4295cbb87c6b9d4e4ae985d98aa90443808b16d7dd"),
    "tracks.py": (6530, "e063a62c15c8884c691b1aa918a5ed5f7e1d32d8caabf6bdd77b1e1b8f9c9e07"),
    "score.py": (28953, "2bb5f4fd3f87e260adf5bd2f157e46a0d3fe5d3f5a452b516fe9055f0ca8870f"),
    "reader.cjs": (7165, "5a87f77aa36d635507b4fb8bb0a067107ec0e6ed9d8977122f911c9ba0dc0e15"),
}

PYTHON = (3, 13, 14)


def file_stamp(path):
    obj = path.lstat()
    require(stat.S_ISREG(obj.st_mode) and obj.st_nlink == 1 and not
            getattr(obj, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT, "DENIED")
    return obj.st_dev, obj.st_ino, obj.st_size, obj.st_mtime_ns


def read_bound(path, length, digest):
    """The managed launcher denies content writes for the whole run."""
    try:
        require(path.resolve(strict=True) == path and 0 < length <= 32 * 1024**2, "DENIED")
        before = file_stamp(path)
        with path.open("rb") as stream:
            actual = os.fstat(stream.fileno())
            require(before[:3] == (actual.st_dev, actual.st_ino, actual.st_size)
                    and actual.st_size == length, "CONFLICT")
            raw = stream.read(length + 1)
        require(len(raw) == length and sha(raw) == digest and file_stamp(path) == before, "CONFLICT")
        return raw
    except OSError:
        raise Rejected("INCOMPLETE") from None


def names(root):
    try:
        require(root.absolute() == root.resolve(strict=True) and root.is_dir(), "DENIED")
        return {p.name for p in root.iterdir()}
    except OSError:
        raise Rejected("INCOMPLETE") from None


def source_tree(root, *, exact=True):
    if exact:
        require(names(root) == FROZEN.keys(), "CONFLICT")
    return {name: read_bound(root / name, *record) for name, record in FROZEN.items()}


def algorithms_source():
    require(sys.version_info[:3] == PYTHON, "INCOMPLETE")
    return source_tree(Path(__file__).absolute().parents[1] / "ccr030-holdout")
