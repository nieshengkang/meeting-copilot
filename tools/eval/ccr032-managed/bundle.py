"""Sealed source inventory for the CCR-032 engineering build.

No runtime package search and no operator-selected roots. A distribution is
verified against an external inventory. This build grants no W or B capability.
"""
from pathlib import Path
import stat
import sys

from wire import Rejected, fields, require, sha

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
PY_FILES = frozenset("""
    bundle wire algorithms win_identity registry channel custody journal stages
    controller watchdog stop projections admission discovery gold calibration roster
    freeze slots rubrics adjudicator blind mapping quality track_evidence rebuild
    review decision audience disposal
""".split())
JS_FILES = frozenset("""
    desk.cjs desk.html desk.css desk.js assets.cjs renderer.cjs guard.cjs
    capture.cjs locate.cjs count.cjs timed.cjs response.js
""".split())
DISTRIBUTION = {n + ".py" for n in PY_FILES} | JS_FILES


def verify_inventory(files, manifest, expected):
    """Compare an already collected, immutable media listing, never import it."""
    require(type(files) is dict and type(manifest) is dict, "DENIED")
    require(set(files) == set(manifest) == set(expected), "CONFLICT")
    for name, data in files.items():
        require(type(data) is bytes and (len(data), sha(data)) == manifest[name], "CONFLICT")


def verify_distribution(files, record):
    # The caller holds the independent management-side inventory.
    fields(record, "lane files python node playwright")
    require(record["lane"] == "synthetic", "DENIED")
    require(record["python"] == "3.13.14" and record["node"] == "22.23.2" and
            record["playwright"] == "1.66.0-alpha-2026-11-18", "CONFLICT")
    verify_inventory(files, record["files"], DISTRIBUTION)


def _regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
            not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            "DENIED")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def algorithms_source():
    """E-only read of frozen siblings. Verify all before compiling any."""
    require(sys.version_info[:3] == PYTHON, "INCOMPLETE")
    base = Path(__file__).resolve().parents[1] / "ccr030-holdout"
    files = {}
    try:
        require(base.resolve(strict=True) == base, "DENIED")
        for name, (size, _) in FROZEN.items():
            path = base / name
            before = _regular(path)
            require(before[2] == size, "CONFLICT")
            with path.open("rb") as source:
                files[name] = source.read(size + 1)
            require(before == _regular(path), "CONFLICT")
    except OSError:
        raise Rejected("INCOMPLETE") from None
    verify_inventory(files, FROZEN, FROZEN)
    return files
