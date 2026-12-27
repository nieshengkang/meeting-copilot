"""Only the trusted, isolated organization host can supply the bootstrap channel.

The managed launcher verifies the interpreter and this entry before importing it.
No credentials, directories, role assignments or modes arrive through argv.
"""
import sys
from pathlib import Path

if __name__ == "__main__":
    print('{"status":"REJECTED","code":"DENIED"}')
    sys.exit(1)


# This entry (including the bootstrap pins) is checked by the independent loader.
# The directory stays read-only, with no bytecode cache, throughout its lifetime.
_BOOT = {
    "bundle": "e9d5d6eef9c1d1e592ff7b8ef2f18f4fd30caa4f93d4eb4cc25db149e94b3462",
    "inventory": "afe7a330099382156993c3332d2e3d4e545f2a776a8f94324489df2dc54f78ac",
    "handoff": "38401a963c5ca2c7fd6a24a340759a7bdf26c6a1110c5181bda4c6c7671faa15",
    "pipe": "8830cf0e04722fa064ff6b301171cde1c8dc2484c273ada42093876604799c2e",
    "win_peer": "3eef8d854fe71d75e3c13bf809fa6f6bf1ceb1cf7358e93de954e046f8574848",
    "win_api": "8d1f27138c1e1f18461d36d83918ba6c14a7226565249cfa4500c5b42a1dbd27",
    "witness": "6a737879e55f073f2800762d4c238dd610111f697cdc57f48454ad93886054b7",
    "clock": "86c818e19ad58699abe6bc7d836cc6eae7e8ccae27ca285c7888d667556a4c5a",
    "wire": "f7caafea13589ca87443d4683ba2260af38a0857c0b6ae63a68b362a49c53b23",
}


def _preload(root):
    import os
    from hashlib import sha256
    from importlib.machinery import BuiltinImporter, FrozenImporter, PathFinder
    base = Path(sys.base_prefix).resolve(strict=True)
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and
            sys.platform == "win32" and sys.version_info[:3] == (3, 13, 14) and
            sys.maxsize > 2**32 and sys.path[-1] == str(root) and
            sys.meta_path == [BuiltinImporter, FrozenImporter, PathFinder] and
            all(Path(p).is_absolute() and Path(p).resolve() in
                {base, base / "Lib", base / "DLLs", base / "python313.zip"}
                for p in sys.path[:-1]) and
            not any(k.upper().startswith(("PYTHON", "NODE_", "QA_", "PLAYWRIGHT_",
                                          "MC_", "ELECTRON_")) for k in os.environ) and
            not (root / "__pycache__").exists() and not sys.gettrace() and not sys.getprofile()):
        raise PermissionError("DENIED")
    for module, pin in _BOOT.items():
        path = root / (module + ".py")
        spec = PathFinder.find_spec(module)
        if (module in sys.modules or spec is None or spec.origin != str(path) or
                path.resolve(strict=True) != path or path.stat().st_nlink != 1 or
                sha256(path.read_bytes()).hexdigest() != pin):
            raise PermissionError("DENIED")


def authorized_tree(directory, witness):
    from inventory import inspect_tree
    from wire import fields, ident, require
    nomination = fields(witness.call("current", purpose="distribution"),
                        "policy scope tool_ref")
    scope = nomination["scope"]
    require(scope in ("05.3", "05.5") and
            ident(nomination["tool_ref"]) == nomination["policy"]["build"], "DENIED")
    edges = inspect_tree(directory, nomination["policy"])
    require(nomination == witness.call("current", purpose="distribution"), "CONFLICT")
    return scope, edges, nomination["tool_ref"]


def bootstrap(issue, stop, launch):
    """Preflight only. This grants no job or role. Failure burns this launch."""
    directory = Path(__file__).absolute().parent
    try:
        _preload(directory)
    except Exception:
        stop("preload")
        raise PermissionError("DENIED") from None
    from inventory import check_interpreter
    from wire import Rejected, ident
    check_interpreter(directory)
    from handoff import Rpc
    from witness import Witness
    witness = Witness(Rpc(issue, stop))
    try:
        witness.call("begin", launch=ident(launch))
        scope, edges, tool_ref = authorized_tree(directory, witness)
        return witness, scope, edges, tool_ref
    except Exception:
        try:
            witness.call("stop", reason="preflight")
        except Exception:
            pass
        raise Rejected("DENIED") from None


def open_run(issue, stop, launch, *, protection, material):
    """Sole business entry in the verified non-interactive controller host."""
    witness, scope, _, build = bootstrap(issue, stop, launch)
    try:
        from rehearsal import attach
        return attach(witness, scope, build, protection=protection, emergency=stop,
                      material=material)
    except Exception:
        if not witness.closed:
            witness.call("stop", reason="composition")
        raise PermissionError("DENIED") from None
