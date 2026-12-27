"""Audit only the files explicitly nominated by CCR-033. No directory discovery for imports."""
import ast
import re
import sys
from pathlib import Path

from bundle import PYTHON, names, read_bound, source_tree
from wire import Rejected, fields, integer, require

PROGRAM = frozenset("""
inventory.py bundle.py launcher.py win_api.py win_peer.py pipe.py handoff.py
authority.py permits.py approvals.py witness.py clock.py budget.py volume.py
custody.py journal.py parts.py records.py commit.py controller.py jobs.py guardian.py
stop.py shield.py observation.py cutover.py admission.py views.py forms.py desk.cjs
desk.html desk.css desk.js alignment_ui.py calibrate.js freeze.py release.py
browser.py launch.cjs surface.cjs renderer.cjs observe.cjs marks.js findings.py
first_score.py slots.py judge.py answer.cjs timed.cjs blind_check.py papers.py
blind.js reconcile.py signoff.py audience.py evidence.py cleanup.py ledger.py
rehearsal.py
""".split())

CORE = {
    "algorithms.py": (3629, "2bacff104caeb62d7e0ae258bf3eed328adf4a4079cf5157e6ed3de52f618be2"),
    "assets.cjs": (4231, "634d36bb18a96718211c9faf6f090a2d6d9708866d43011572b60e0c51321a8a"),
    "blind.py": (9558, "3c169a8a5b6d4450a7bd0ffeabd9728965e6a931bb0d421f7b0fdb762b6ac775"),
    "calibration.py": (7264, "76c07f8b9764a167f4af41a20a9d2970f49594895731c3d26afb4a6c181b69b4"),
    "capture.cjs": (13357, "029b9260ca84083d2422d7a501f8a87f09a72c5945fd97388113e48d0237c4a4"),
    "count.cjs": (6320, "e05912a5613ed7ff0aa597d194975f64d51416bdad70e3bcea10c70ca5b9d479"),
    "discovery.py": (12767, "8b9565297f5615a0a1076e7dc73d5fe61ca6756af02381948568fba6fa2f391e"),
    "gold.py": (8353, "9dc87fa7ec6f8dd0de6cfc4dcc21446207714df7d26486b1a02dcc8a2df8217d"),
    "guard.cjs": (5101, "50bbbc78191ce62b2668a1c38902837aa51d97be5ec83a4f865d45ad648e112b"),
    "locate.cjs": (3955, "dbbafddfcf2fc871f3edd1164f59ef342f169363771b08a62a2e4041cd28f7a5"),
    "mapping.py": (12599, "0ca2b1a43bbbcbc8bd24ab1b4e7f720109dc769c49421fd4aeea70c0792f11c0"),
    "quality.py": (1069, "d928da2004bd062e915ee43140a5bf7c6b7625b4a27b013044d2d678cfb14f32"),
    "rebuild.py": (39115, "620d47a8661953c16fb41abd543b3e9c2508a1cf0afa0648c6db67dcb7fe5549"),
    "response.js": (4750, "27afae95464a245de333c47890fbf5498936d338a0412325be3c4ae5b25a2850"),
    "roster.py": (3635, "04f546b9f8b61128e8dfe13fd208c9f862a22b50b11d16ff8dfb30733a4c9f5e"),
    "rubrics.py": (2519, "5bfa6cb8254f44f586b823434a77268ac2b957b04a910e991072dfe68d397ef7"),
    "stages.py": (7133, "d99539437c1cae473977ba1499332d75717b0ba6bd43aa889bbc0ce0a9525244"),
    "track_evidence.py": (5785, "9afd28460e8646235922362c9cd675066a691c2035e1b0473e9875687bf7a047"),
    "wire.py": (5731, "f7caafea13589ca87443d4683ba2260af38a0857c0b6ae63a68b362a49c53b23"),
}
ALL = PROGRAM | CORE.keys()
VIEWS = {"baseline": "23dd87800a284fab535d01bc8eef5c3e66bad44d7390c3467afbc620dbc44d3a",
         "candidate": "f61cf24d60b069c228637caf85d42b25344b7e968f2104624766267bed742c1c"}
VERSIONS = dict(python="3.13.14", node="22.23.2", playwright="1.66.0-alpha-2026-11-18",
                typescript="5.9.3", platform="win32-x64")
STANDARD_JS = frozenset("fs crypto path child_process vm util events buffer stream assert "
                        "worker_threads timers module url".split())


_LIMITED = {
    "stages": {"ORDER", "POLICY", "PARENTS", "_CONTROL", "references"},
    "algorithms": {"call", "BLOCKS", "REQUIRED", "SETUP"},
    "quality": {"assess"},
    "track_evidence": {"evaluate"},
}


_DESK_BASE = frozenset(("desk.html","desk.css","desk.js"))
_DESK_SCRIPT = dict(admit=None, discover=None, inspect=None, align="calibrate.js",
                    resolve="calibrate.js", calibrate="calibrate.js",
                    marks="marks.js", blind="blind.js")


def desk_files(kind):
    """Executable desk script and non-import reads needed for this single task."""
    require(kind in _DESK_SCRIPT, "DENIED")
    extra = _DESK_SCRIPT[kind]
    return _DESK_BASE | ({extra} if extra else set())


def imports(name, raw, available=ALL):
    """Check direct edges. No dynamically supplied import names."""
    source = raw.decode("utf-8")
    result = set()
    if name.endswith(".py"):
        root = ast.parse(source, filename=name)
        for node in ast.walk(root):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                require(node.func.id not in ("__import__", "eval") and
                        (node.func.id != "exec" or name == "algorithms.py"), "DENIED")
            if isinstance(node, ast.ImportFrom):
                require(not node.level and node.module, "DENIED")
                targets = [node.module]
            elif isinstance(node, ast.Import):
                targets = [n.name for n in node.names]
            else:
                continue
            for target in targets:
                top = target.split(".")[0]
                if top in _LIMITED:
                    require(isinstance(node, ast.ImportFrom) and
                            all(n.name in _LIMITED[top] for n in node.names), "DENIED")
                if top == "importlib":
                    require(name in ("launcher.py", "inventory.py") and target == "importlib.machinery", "DENIED")
                if top not in sys.stdlib_module_names:
                    require(target + ".py" in available, "DENIED")
                    result.add(target + ".py")
    elif name.endswith((".js", ".cjs")):
        require(not re.search(r"\bimport\s*\(", source), "DENIED")
        for edge in re.finditer(r"\brequire\s*\(\s*([^)]*)\)", source):
            item = re.fullmatch(r"""(['"])([^'"]+)\1""", edge[1])
            require(item is not None, "DENIED")
            target = item[2]
            if target.startswith("node:"):
                require(target[5:] in STANDARD_JS, "DENIED")
            else:
                require(target.startswith("./") and target[2:] in available, "DENIED")
                result.add(target[2:])
        if name == "desk.cjs":
            # Include the host's file reads, not just CommonJS imports. The
            # full static union is narrowed by desk_files for each handoff.
            expected = frozenset().union(*(desk_files(kind) for kind in _DESK_SCRIPT))
            literal = frozenset(re.findall(r"""['"]([A-Za-z0-9_.-]+\.(?:js|css|html))['"]""",
                                            source))
            require(not source.strip() or literal == expected, "DENIED")
            require(expected <= available)
            result.update(expected)
    return frozenset(result)


def inspect_tree(directory, policy):
    """policy is obtained through the protected launcher before first import."""
    fields(policy, "mode build releases versions modules")
    require(policy["mode"] == "W" and policy["versions"] == VERSIONS and
            sys.version_info[:3] == PYTHON and policy["releases"] == VIEWS, "DENIED")
    files = policy["modules"]
    require(type(files) is list and len(files) == len(ALL), "INCOMPLETE")
    directory = Path(directory)
    require(names(directory) == set(ALL), "CONFLICT")
    edges = {}
    for expected, row in zip(sorted(ALL), files, strict=True):
        fields(row, "name length sha256")
        require(row["name"] == expected, "CONFLICT")
        record = integer(row["length"], 1), row["sha256"]
        require(expected not in CORE or CORE[expected] == record, "CONFLICT")
        content = read_bound(directory / expected, *record)
        try:
            edges[expected] = imports(expected, content)
        except (SyntaxError, UnicodeError):
            raise Rejected("INVALID") from None
    source_tree(directory.parent / "ccr030-holdout")
    return edges


def closure(edges, entries):
    pending, selected = list(entries), set()
    while pending:
        name = pending.pop()
        if name not in selected:
            require(name in edges, "INCOMPLETE")
            selected.add(name)
            pending.extend(edges[name])
    return frozenset(selected)


def check_interpreter(directory):
    """Managed bootstrap must have pinned the interpreter and disallowed ambient paths."""
    import os
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and
            sys.platform == "win32" and sys.maxsize > 2**32, "DENIED")
    require(not any(k.upper().startswith(("PYTHON", "NODE_", "QA_", "PLAYWRIGHT_",
                                         "MC_", "ELECTRON_")) for k in os.environ), "DENIED")
    root, base = Path(directory), Path(sys.base_prefix).resolve(strict=True)
    require(root == Path(__file__).absolute().parent and root == root.resolve(strict=True), "DENIED")
    from importlib.machinery import BuiltinImporter, FrozenImporter, PathFinder
    require(sys.meta_path == [BuiltinImporter, FrozenImporter, PathFinder] and
            sys.path.count(str(root)) == 1 and sys.path[-1] == str(root) and
            not sys.gettrace() and not sys.getprofile(), "DENIED")
    for path in sys.path:
        require(path and Path(path).is_absolute(), "DENIED")
        loc = Path(path).resolve()
        require(loc == root or loc in {base, base / "Lib", base / "DLLs", base / "python313.zip"}, "DENIED")
    for name in ALL:
        if name.endswith(".py") and name[:-3] in sys.modules:
            actual = getattr(sys.modules[name[:-3]], "__file__", None)
            spec = getattr(sys.modules[name[:-3]], "__spec__", None)
            require(actual and Path(actual).absolute() == root / name and spec and
                    spec.origin == actual, "DENIED")
