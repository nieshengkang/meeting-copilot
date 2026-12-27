"""E-only: load only approved modules, without putting the old project on sys.path."""
import importlib.util
import sys
import tempfile
import unittest
import ast
import shutil
from copy import deepcopy
import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREV = HERE.parent / "ccr032-managed"
OLD = HERE.parent / "ccr030-holdout"


# Simulate only the offline import layout. Never import an old command or host.
_package = tempfile.TemporaryDirectory()
PKG = Path(_package.name)
LIB = PKG / 'modules'
LIB.mkdir()
shutil.copyfile(HERE / "bundle.py", LIB / "bundle.py")


class _Selected:
    def find_spec(self, fullname, path=None, target=None):
        from_file = fullname + ".py"
        if fullname == 'bundle':
            return importlib.util.spec_from_file_location(fullname, LIB / from_file)
        if from_file in _PINS:
            data = (PREV / from_file).read_bytes()
            if _PINS[from_file] != [len(data), hashlib.sha256(data).hexdigest()]:
                raise ImportError("frozen dependency changed")
            return importlib.util.spec_from_file_location(fullname, PREV / from_file)


_PINS = {
  "algorithms.py": [
    3629,
    "2bacff104caeb62d7e0ae258bf3eed328adf4a4079cf5157e6ed3de52f618be2"
  ],
  "discovery.py": [
    12767,
    "8b9565297f5615a0a1076e7dc73d5fe61ca6756af02381948568fba6fa2f391e"
  ],
  "quality.py": [
    1069,
    "d928da2004bd062e915ee43140a5bf7c6b7625b4a27b013044d2d678cfb14f32"
  ],
  "count.cjs": [
    6320,
    "e05912a5613ed7ff0aa597d194975f64d51416bdad70e3bcea10c70ca5b9d479"
  ],
  "roster.py": [
    3635,
    "04f546b9f8b61128e8dfe13fd208c9f862a22b50b11d16ff8dfb30733a4c9f5e"
  ],
  "wire.py": [
    5731,
    "f7caafea13589ca87443d4683ba2260af38a0857c0b6ae63a68b362a49c53b23"
  ],
  "mapping.py": [
    12599,
    "0ca2b1a43bbbcbc8bd24ab1b4e7f720109dc769c49421fd4aeea70c0792f11c0"
  ],
  "capture.cjs": [
    13357,
    "029b9260ca84083d2422d7a501f8a87f09a72c5945fd97388113e48d0237c4a4"
  ],
  "guard.cjs": [
    5101,
    "50bbbc78191ce62b2668a1c38902837aa51d97be5ec83a4f865d45ad648e112b"
  ],
  "rubrics.py": [
    2519,
    "5bfa6cb8254f44f586b823434a77268ac2b957b04a910e991072dfe68d397ef7"
  ],
  "gold.py": [
    8353,
    "9dc87fa7ec6f8dd0de6cfc4dcc21446207714df7d26486b1a02dcc8a2df8217d"
  ],
  "response.js": [
    4750,
    "27afae95464a245de333c47890fbf5498936d338a0412325be3c4ae5b25a2850"
  ],
  "calibration.py": [
    7264,
    "76c07f8b9764a167f4af41a20a9d2970f49594895731c3d26afb4a6c181b69b4"
  ],
  "blind.py": [
    9558,
    "3c169a8a5b6d4450a7bd0ffeabd9728965e6a931bb0d421f7b0fdb762b6ac775"
  ],
  "track_evidence.py": [
    5785,
    "9afd28460e8646235922362c9cd675066a691c2035e1b0473e9875687bf7a047"
  ],
  "rebuild.py": [
    39115,
    "620d47a8661953c16fb41abd543b3e9c2508a1cf0afa0648c6db67dcb7fe5549"
  ],
  "assets.cjs": [
    4231,
    "634d36bb18a96718211c9faf6f090a2d6d9708866d43011572b60e0c51321a8a"
  ],
  "locate.cjs": [
    3955,
    "dbbafddfcf2fc871f3edd1164f59ef342f169363771b08a62a2e4041cd28f7a5"
  ],
  "stages.py": [
    7133,
    "d99539437c1cae473977ba1499332d75717b0ba6bd43aa889bbc0ce0a9525244"
  ]
}
sys.meta_path.insert(0, _Selected())

import bundle

LEGACY = PKG / 'ccr030-holdout'
LEGACY.mkdir()
for filename in bundle.FROZEN:
    shutil.copyfile(OLD / filename, LEGACY / filename)
import subprocess
import inventory
from launcher import authorized_tree
from wire import Rejected, sha


def nominate(base, *, complete=False):
    """Build a disposable distribution tree. Never use it to start actual sessions."""
    lib = base / "modules"
    lib.mkdir()
    shutil.copytree(LEGACY, base / "ccr030-holdout")
    record = dict(build="revision", mode="W", releases=inventory.VIEWS.copy(),
                  modules=[], versions=inventory.VERSIONS.copy())
    for name in sorted(inventory.ALL):
        if name in _PINS:
            raw = (PREV / name).read_bytes()
        else:
            raw = (HERE / name).read_bytes() if complete else b"\n"
        (lib / name).write_bytes(raw)
        record["modules"].append(dict(name=name, length=len(raw), sha256=sha(raw)))
    return lib, record


class InventoryTests(unittest.TestCase):
    def test_e1_fixed_members_digest_layout_and_orphans(self):
        with tempfile.TemporaryDirectory() as td:
            directory, policy = nominate(Path(td))
            inspect = inventory.inspect_tree
            self.assertEqual((len(inventory.PROGRAM), len(_PINS), len(bundle.FROZEN)), (59, 19, 11))
            self.assertEqual(len(inspect(directory, policy)), 78)
            for extra in ("cli.py", "test_peer.py", ".env"):
                (directory / extra).write_text("#", encoding="utf8")
                self.assertRaises(Rejected, inspect, directory, policy)
                (directory / extra).unlink()
            for file in (directory / "wire.py", directory / "launcher.py",
                         directory.parent / "ccr030-holdout" / "contracts.py"):
                data = file.read_bytes()
                file.write_bytes(data + b" ")
                self.assertRaises(Rejected, inspect, directory, policy)
                file.unlink()
                self.assertRaises(Rejected, inspect, directory, policy)
                file.write_bytes(data)
            for key, value in (("mode", "E"), ("mode", "B"), ("modules", policy["modules"][::-1]),
                               ("versions", dict(policy["versions"], python="3.11"))):
                self.assertRaises(Rejected, inspect, directory, dict(policy, **{key:value}))

    def test_e2_real_edges_and_read_only_legacy_compute(self):
        import algorithms
        from stages import ORDER
        self.assertEqual(len(ORDER), 20)
        self.assertEqual(algorithms.call("strict_loads", b'{"n":7}'), {"n":7})
        for op in ("header", "packet", "decode", "freeze", "commit", "judge"):
            self.assertRaises(Rejected, algorithms.call, op)
        self.assertFalse(any(str(OLD) == item or str(PREV) == item for item in sys.path))
        self.assertRaises(Rejected, inventory.imports, "a.py", b"import cli")
        self.assertRaises(Rejected, inventory.imports, "a.cjs", b"require('../test.cjs')")
        self.assertRaises(Rejected, inventory.imports, "a.cjs", b"require(user)")
        self.assertRaises(Rejected, inventory.imports, "a.py", b"__import__('arbitrary')")
        for source in (b"from quality import lock", b"from stages import Ledger",
                       b"from algorithms import _API", b"import importlib"):
            self.assertRaises(Rejected, inventory.imports, "a.py", source)
        graph = {f: inventory.imports(f, (PREV/f).read_bytes()) for f in _PINS}
        self.assertIn("bundle.py", graph["algorithms.py"])
        self.assertIn("freeze.py", graph["rebuild.py"])
        self.assertIn("admission.py", graph["gold.py"])
        self.assertEqual(inventory.closure(graph, ["stages.py"]), {"wire.py","stages.py"})
        self.assertRaises(Rejected, inventory.closure, graph, ["rebuild.py"])

    def test_e3_no_ambient_startup_or_transplanted_approval(self):
        for args in ([], ["--mode", "W"], ["--mode", "engineering"], ["--mode", "holdout"]):
            p = subprocess.run([sys.executable, "-I", "-S", "-B", str(HERE/"launcher.py"), *args],
                               capture_output=True, check=False, text=True)
            self.assertEqual((p.returncode,p.stdout.strip()), (1,'{"status":"REJECTED","code":"DENIED"}'))
        with tempfile.TemporaryDirectory() as td:
            lib, policy = nominate(Path(td))
            class Host:
                def call(self, *a, **kw):
                    return deepcopy(self.responses.pop(0))

            host = Host()
            good = dict(policy=policy, scope="05.3", tool_ref="revision")
            host.responses = [good,good]
            self.assertEqual(authorized_tree(lib, host)[0], "05.3")
            for bad in (dict(good, scope="A19"),dict(good, tool_ref="another"),dict(good, scope="05.5")):
                host.responses = [good,bad]
                self.assertRaises(Rejected, authorized_tree, lib, host)

    def test_e2_isolated_process_checks_every_search_path_and_cached_origin(self):
        import os
        with tempfile.TemporaryDirectory() as td:
            lib, policy = nominate(Path(td))
            for name in ("bundle.py", "inventory.py"):
                shutil.copyfile(HERE / name, lib / name)
            script = """
import sys
sys.path.append(sys.argv[1])
from inventory import check_interpreter
from wire import Rejected
check_interpreter(sys.argv[1])
for inject in ('sys.path.insert(0, sys.argv[2])', 'sys.meta_path.append(object())',
               'sys.modules["wire"].__file__ = sys.argv[2]'):
    old = sys.path.copy(),sys.meta_path.copy()
    exec(inject)
    try:
        check_interpreter(sys.argv[1])
    except Rejected:
        pass
    else:
        raise AssertionError(inject)
    sys.path[:],sys.meta_path[:] = old
"""
            env = {k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR")}
            p = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", script, str(lib), str(PREV)],
                               capture_output=True, check=False, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)

    def test_e3_bootstrap_checks_before_any_candidate_code_and_burns_retry(self):
        import os
        import launcher
        with tempfile.TemporaryDirectory() as td:
            lib, _ = nominate(Path(td))
            for name in (*launcher._BOOT, "launcher"):
                if name != "wire":
                    shutil.copyfile(HERE / (name + ".py"), lib / (name + ".py"))
            env = {k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR")}
            script = """
import sys, os
from pathlib import Path
sys.path.append(sys.argv[1])
import launcher
calls = []
stops = []
def issue(op):
    calls.append(op)
    raise PermissionError("No management evidence")
def rejected():
    try:
        launcher.bootstrap(issue, stops.append, "first")
    except (PermissionError, ValueError):
        return
    raise AssertionError("accepted")
def clean():
    assert not calls and not set(launcher._BOOT).intersection(sys.modules)
os.environ["MC_MODE"] = "W"
rejected()
clean()
del os.environ["MC_MODE"]
for name in launcher._BOOT:
    path = Path(sys.argv[1]) / (name + ".py")
    raw = path.read_bytes()
    path.write_bytes(b"raise SystemExit(17)")
    rejected()
    clean()
    path.write_bytes(raw)
sys.path.insert(0, sys.argv[2])
rejected()
clean()
sys.path.pop(0)
rejected()
assert calls[0] == "begin" and set(calls) <= {"begin", "stop"}
before = calls.copy()
rejected()
assert before == calls and stops[-1] == "preload"
"""
            p = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", script, str(lib), str(PREV)],
                               capture_output=True, check=False, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
