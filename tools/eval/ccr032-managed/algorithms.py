"""Load just the approved, byte-pinned CCR-031 arithmetic.

No insertion of the legacy QA directory into sys.path or sys.modules. Sibling
imports are linked by name in private namespaces. Excluded functions are never
compiled. The digest check in bundle is mandatory before parsing.
"""
import ast
from types import MappingProxyType

from bundle import algorithms_source
from wire import Rejected, require

# In dependency order. Helpers used only inside a verified algorithm are private.
_PUBLIC = {
    "contracts": "strict_loads check fields code natural sha256 digest",
    "snapshot": "validate_snapshot Locator",
    "partition": "primary",
    "ballots": "ballot validate_event",
    "alignment": "compare alignment adjudicate",
    "manifest": "verify_master eligible",
    "schedule": "schedule validate_plan",
    "timing": "timing",
    "tracks": "BLOCKS REQUIRED SETUP",
    "score": "score",
}
_INTERNAL = {
    "contracts": "ContractError _pairs _reject _strict",
    "snapshot": "units",
    "ballots": "_positions",
    "alignment": "_components _diff",
    "manifest": "_identity _project",
    "schedule": "_candidates _select",
    "timing": "decimal percentile bootstrap ratio_ci _gain _event _describe",
    "score": ("_position _ordered _positions _subspans _evidence _validate _zeros "
              "_ratio _source_index _match _Ledger"),
}
_STANDARD = {"__future__", "hashlib", "json", "re", "copy", "collections",
             "time", "functools", "itertools", "random", "statistics"}
_UNUSED = {("manifest", "contracts", "packet"), ("manifest", "partition", "verify_snapshot")}


def _link():
    sources = algorithms_source()
    modules = {}
    exposed = {}
    for name, api in _PUBLIC.items():
        allowed = set(api.split() + _INTERNAL.get(name, "").split())
        ns = {"__name__": "ccr032_verified_" + name}
        tree = ast.parse(sources[name + ".py"])
        body = []
        for node in tree.body:
            if isinstance(node, (ast.ClassDef, ast.FunctionDef)):
                if node.name not in allowed:
                    continue
            elif isinstance(node, ast.ImportFrom):
                if node.module in modules:
                    for item in node.names:
                        if (name, node.module, item.name) not in _UNUSED:
                            ns[item.name] = modules[node.module][item.name]
                    continue
                if name == "manifest" and node.module == "secrets":
                    continue
                require(node.module in _STANDARD, "DENIED")
            elif isinstance(node, ast.Import):
                require(all(alias.name in _STANDARD for alias in node.names), "DENIED")
            else:
                require(isinstance(node, (ast.Assign, ast.Expr)), "DENIED")
            body.append(node)
        tree.body = body
        exec(compile(tree, "<verified-" + name + ">", "exec", dont_inherit=True), ns)
        modules[name] = ns
        for key in api.split():
            exposed[key] = ns[key]
    return MappingProxyType(exposed), modules["contracts"]["ContractError"]


_API, _Error = _link()


def call(name, *args, **kwargs):
    require(type(name) is str and name in _API and callable(_API[name]), "DENIED")
    try:
        return _API[name](*args, **kwargs)
    except _Error as exc:
        raise Rejected(exc.code) from None
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
        raise Rejected() from None


BLOCKS = tuple(_API["BLOCKS"])
REQUIRED = MappingProxyType({k: tuple(v) for k, v in _API["REQUIRED"].items()})
SETUP = tuple(_API["SETUP"])
