#!/usr/bin/env python3
"""Static architecture gate for Meeting Copilot.

Zero external dependencies (Python standard library only).
Enforces the architectural red lines defined in AGENTS.md and
docs/02-architecture/01-技术基线-v1.0.md.

Exit codes:
    0: All present scopes passed with zero violations.
    1: One or more architectural violations (or unparseable Python files) found.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

IGNORED_DIRS = frozenset(
    {
        "__pycache__",
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "dist",
        "build",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
    }
)

FORBIDDEN_API_DB_MODULES = frozenset({"sqlite3", "aiosqlite"})

FORBIDDEN_RENDERER_MODULES = frozenset(
    {
        "electron",
        "fs",
        "node:fs",
        "child_process",
        "node:child_process",
    }
)

# Matches wildcard bind addresses such as "0.0.0.0", "0.0.0.0:8000", "http://0.0.0.0:8000"
WILDCARD_ADDRESS_RE = re.compile(
    r"^\s*(?:(?:https?|wss?)://)?0\.0\.0\.0(?::\d+)?(?:/.*)?\s*$"
)
WILDCARD_FSTRING_PART_RE = re.compile(r"(?:^|://)0\.0\.0\.0(?::|$)")

JS_IMPORT_PATTERNS = (
    # import ... from 'mod' / export ... from 'mod' (supports multiline and `import type`)
    re.compile(r"\b(?:import|export)\b[^;]*?\bfrom\s*(['\"])([^'\"\n]+)\1"),
    # Side-effect import: import 'mod'
    re.compile(r"\bimport\s*(['\"])([^'\"\n]+)\1"),
    # Dynamic import: import('mod')
    re.compile(r"\bimport\s*\(\s*(['\"])([^'\"\n]+)\1\s*\)"),
    # CommonJS require: require('mod')
    re.compile(r"\brequire\s*\(\s*(['\"])([^'\"\n]+)\1\s*\)"),
)


@dataclass(frozen=True)
class Violation:
    rule: str
    path: str
    line: int
    message: str


@dataclass(frozen=True)
class RuleResult:
    rule: str
    scope: str
    skipped: bool
    skip_reason: str | None
    checked_files: int
    violations: list[Violation]


def _rel_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _iter_files(base_dir: Path, suffixes: tuple[str, ...]) -> list[Path]:
    matched: list[Path] = []
    for path in base_dir.rglob("*"):
        if any(part in IGNORED_DIRS for part in path.relative_to(base_dir).parts):
            continue
        if path.is_file() and path.suffix.lower() in suffixes:
            matched.append(path)
    matched.sort()
    return matched


def _parse_python(path: Path, root: Path, rule: str) -> tuple[ast.AST | None, Violation | None]:
    source = path.read_text(encoding="utf-8")
    try:
        return ast.parse(source, filename=str(path)), None
    except SyntaxError as exc:
        return None, Violation(
            rule=rule,
            path=_rel_posix(path, root),
            line=exc.lineno or 1,
            message=f"Failed to parse Python file: {exc.msg}",
        )


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                ids.add(id(node.body[0].value))
    return ids


def _iter_python_imports(
    tree: ast.AST, file_path: Path, backend_dir: Path
) -> Iterator[tuple[int, str]]:
    """Yield (lineno, resolved_module_name) for all imports in a Python AST."""
    rel_to_backend = file_path.relative_to(backend_dir)
    pkg_parts = rel_to_backend.parts[:-1]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                if node.module:
                    yield node.lineno, node.module
                    for alias in node.names:
                        if alias.name != "*":
                            yield node.lineno, f"{node.module}.{alias.name}"
            else:
                up = node.level - 1
                if up > len(pkg_parts):
                    continue
                base = pkg_parts[: len(pkg_parts) - up]
                mod_parts = tuple(node.module.split(".")) if node.module else ()
                full_base = base + mod_parts
                if full_base:
                    yield node.lineno, ".".join(full_base)
                for alias in node.names:
                    if alias.name != "*":
                        yield node.lineno, ".".join(full_base + (alias.name,))


def _normalize_backend_module(mod: str) -> str:
    if mod.startswith("backend."):
        return mod[len("backend.") :]
    return mod


def check_no_wildcard_bind(root: Path) -> RuleResult:
    rule = "NO_WILDCARD_BIND"
    scope_rel = "backend/app"
    scope_dir = root / "backend" / "app"
    if not scope_dir.is_dir():
        return RuleResult(
            rule=rule,
            scope=scope_rel,
            skipped=True,
            skip_reason=f"SKIPPED (dir not present: {scope_rel})",
            checked_files=0,
            violations=[],
        )

    files = _iter_files(scope_dir, (".py",))
    violations: list[Violation] = []

    for path in files:
        tree, parse_err = _parse_python(path, root, rule)
        if parse_err is not None or tree is None:
            if parse_err is not None:
                violations.append(parse_err)
            continue

        doc_ids = _docstring_node_ids(tree)
        rel = _rel_posix(path, root)
        reported_lines: set[int] = set()

        for node in ast.walk(tree):
            if isinstance(node, ast.JoinedStr):
                for part in node.values:
                    if (
                        isinstance(part, ast.Constant)
                        and isinstance(part.value, str)
                        and WILDCARD_FSTRING_PART_RE.search(part.value)
                    ):
                        if node.lineno not in reported_lines:
                            reported_lines.add(node.lineno)
                            violations.append(
                                Violation(
                                    rule=rule,
                                    path=rel,
                                    line=node.lineno,
                                    message=(
                                        "Forbidden wildcard bind address '0.0.0.0' in f-string; "
                                        "only '127.0.0.1' loopback binding is allowed."
                                    ),
                                )
                            )
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in doc_ids
                and WILDCARD_ADDRESS_RE.match(node.value)
            ):
                if node.lineno not in reported_lines:
                    reported_lines.add(node.lineno)
                    violations.append(
                        Violation(
                            rule=rule,
                            path=rel,
                            line=node.lineno,
                            message=(
                                f"Forbidden wildcard bind address {node.value!r}; "
                                "only '127.0.0.1' loopback binding is allowed."
                            ),
                        )
                    )

    return RuleResult(
        rule=rule,
        scope=scope_rel,
        skipped=False,
        skip_reason=None,
        checked_files=len(files),
        violations=violations,
    )


def check_no_cross_domain_import(root: Path) -> RuleResult:
    rule = "NO_CROSS_DOMAIN_IMPORT"
    scope_rel = "backend/app/domain"
    scope_dir = root / "backend" / "app" / "domain"
    backend_dir = root / "backend"
    if not scope_dir.is_dir():
        return RuleResult(
            rule=rule,
            scope=scope_rel,
            skipped=True,
            skip_reason=f"SKIPPED (dir not present: {scope_rel})",
            checked_files=0,
            violations=[],
        )

    files = _iter_files(scope_dir, (".py",))
    violations: list[Violation] = []

    for path in files:
        rel_to_domain = path.relative_to(scope_dir)
        # Top-level domain/__init__.py is the package marker and excluded;
        # top-level domain/<mod>.py and subpackage domain/<pkg>/... each form a domain boundary.
        if len(rel_to_domain.parts) == 1:
            if path.name == "__init__.py":
                continue
            current_domain = path.stem
        else:
            current_domain = rel_to_domain.parts[0]

        tree, parse_err = _parse_python(path, root, rule)
        if parse_err is not None or tree is None:
            if parse_err is not None:
                violations.append(parse_err)
            continue

        rel = _rel_posix(path, root)
        seen: set[tuple[int, str]] = set()

        for lineno, raw_mod in _iter_python_imports(tree, path, backend_dir):
            mod = _normalize_backend_module(raw_mod)
            parts = mod.split(".")
            if len(parts) >= 3 and parts[0] == "app" and parts[1] == "domain":
                target_domain = parts[2]
                if target_domain != current_domain and (lineno, target_domain) not in seen:
                    seen.add((lineno, target_domain))
                    violations.append(
                        Violation(
                            rule=rule,
                            path=rel,
                            line=lineno,
                            message=(
                                f"Cross-domain import forbidden: domain '{current_domain}' "
                                f"must not directly import 'app.domain.{target_domain}'."
                            ),
                        )
                    )

    return RuleResult(
        rule=rule,
        scope=scope_rel,
        skipped=False,
        skip_reason=None,
        checked_files=len(files),
        violations=violations,
    )


def check_no_api_direct_sqlite(root: Path) -> RuleResult:
    rule = "NO_API_DIRECT_SQLITE"
    scope_rel = "backend/app/api"
    scope_dir = root / "backend" / "app" / "api"
    backend_dir = root / "backend"
    if not scope_dir.is_dir():
        return RuleResult(
            rule=rule,
            scope=scope_rel,
            skipped=True,
            skip_reason=f"SKIPPED (dir not present: {scope_rel})",
            checked_files=0,
            violations=[],
        )

    files = _iter_files(scope_dir, (".py",))
    violations: list[Violation] = []

    for path in files:
        tree, parse_err = _parse_python(path, root, rule)
        if parse_err is not None or tree is None:
            if parse_err is not None:
                violations.append(parse_err)
            continue

        rel = _rel_posix(path, root)
        seen: set[tuple[int, str]] = set()

        for lineno, raw_mod in _iter_python_imports(tree, path, backend_dir):
            top_level = raw_mod.split(".", 1)[0]
            if top_level in FORBIDDEN_API_DB_MODULES and (lineno, top_level) not in seen:
                seen.add((lineno, top_level))
                violations.append(
                    Violation(
                        rule=rule,
                        path=rel,
                        line=lineno,
                        message=(
                            f"API layer must not import '{top_level}' directly; "
                            "route persistence through storage/service layer."
                        ),
                    )
                )

    return RuleResult(
        rule=rule,
        scope=scope_rel,
        skipped=False,
        skip_reason=None,
        checked_files=len(files),
        violations=violations,
    )


def check_no_provider_import_api(root: Path) -> RuleResult:
    rule = "NO_PROVIDER_IMPORT_API"
    scope_rel = "backend/app/providers"
    scope_dir = root / "backend" / "app" / "providers"
    backend_dir = root / "backend"
    if not scope_dir.is_dir():
        return RuleResult(
            rule=rule,
            scope=scope_rel,
            skipped=True,
            skip_reason=f"SKIPPED (dir not present: {scope_rel})",
            checked_files=0,
            violations=[],
        )

    files = _iter_files(scope_dir, (".py",))
    violations: list[Violation] = []

    for path in files:
        tree, parse_err = _parse_python(path, root, rule)
        if parse_err is not None or tree is None:
            if parse_err is not None:
                violations.append(parse_err)
            continue

        rel = _rel_posix(path, root)
        seen_lines: set[int] = set()

        for lineno, raw_mod in _iter_python_imports(tree, path, backend_dir):
            mod = _normalize_backend_module(raw_mod)
            if (mod == "app.api" or mod.startswith("app.api.")) and lineno not in seen_lines:
                seen_lines.add(lineno)
                violations.append(
                    Violation(
                        rule=rule,
                        path=rel,
                        line=lineno,
                        message=(
                            f"Provider layer must not reverse-import API layer ('{mod}')."
                        ),
                    )
                )

    return RuleResult(
        rule=rule,
        scope=scope_rel,
        skipped=False,
        skip_reason=None,
        checked_files=len(files),
        violations=violations,
    )


def _strip_js_comments_preserve_lines(source: str) -> str:
    """Strip // and /* */ comments from JS/TS while keeping strings and line numbers intact."""
    out: list[str] = []
    i = 0
    n = len(source)
    state = "normal"  # normal | single | double | template | line_comment | block_comment

    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""

        if state == "normal":
            if ch == "/" and nxt == "/":
                out.append("  ")
                i += 2
                state = "line_comment"
            elif ch == "/" and nxt == "*":
                out.append("  ")
                i += 2
                state = "block_comment"
            elif ch == "'":
                out.append(ch)
                i += 1
                state = "single"
            elif ch == '"':
                out.append(ch)
                i += 1
                state = "double"
            elif ch == "`":
                out.append(ch)
                i += 1
                state = "template"
            else:
                out.append(ch)
                i += 1
        elif state == "line_comment":
            if ch == "\n":
                out.append("\n")
                state = "normal"
            else:
                out.append(" ")
            i += 1
        elif state == "block_comment":
            if ch == "*" and nxt == "/":
                out.append("  ")
                i += 2
                state = "normal"
            elif ch == "\n":
                out.append("\n")
                i += 1
            else:
                out.append(" ")
                i += 1
        elif state in ("single", "double", "template"):
            quote = "'" if state == "single" else ('"' if state == "double" else "`")
            if ch == "\\" and i + 1 < n:
                out.append(ch)
                out.append(source[i + 1])
                i += 2
            elif ch == quote:
                out.append(ch)
                i += 1
                state = "normal"
            else:
                out.append(ch)
                i += 1

    return "".join(out)


def _is_forbidden_renderer_module(specifier: str) -> bool:
    spec = specifier.strip()
    return spec in FORBIDDEN_RENDERER_MODULES or any(
        spec.startswith(f"{mod}/") for mod in FORBIDDEN_RENDERER_MODULES
    )


def _is_under_dir(target: Path, directory: Path) -> bool:
    try:
        target.relative_to(directory)
        return True
    except ValueError:
        return False


def _is_forbidden_renderer_electron_path(
    specifier: str, file_path: Path, forbidden_dirs: tuple[Path, ...]
) -> bool:
    spec = specifier.strip().replace("\\", "/")
    spec_path = spec.split("?", 1)[0].split("#", 1)[0]
    if not (spec_path == ".." or spec_path.startswith("./") or spec_path.startswith("../")):
        return False
    resolved_target = (file_path.resolve().parent / spec_path).resolve()
    return any(_is_under_dir(resolved_target, forbidden_dir) for forbidden_dir in forbidden_dirs)


def check_no_renderer_node_import(root: Path) -> RuleResult:
    rule = "NO_RENDERER_NODE_IMPORT"
    scope_rel = "frontend/src"
    scope_dir = root / "frontend" / "src"
    if not scope_dir.is_dir():
        return RuleResult(
            rule=rule,
            scope=scope_rel,
            skipped=True,
            skip_reason=f"SKIPPED (dir not present: {scope_rel})",
            checked_files=0,
            violations=[],
        )

    electron_dirs = (
        (root / "frontend" / "electron").resolve(),
        (root / "frontend" / "dist-electron").resolve(),
    )
    files = _iter_files(scope_dir, (".ts", ".tsx", ".js", ".jsx"))
    violations: list[Violation] = []

    for path in files:
        source = path.read_text(encoding="utf-8")
        cleaned = _strip_js_comments_preserve_lines(source)
        rel = _rel_posix(path, root)
        seen: set[tuple[int, str]] = set()

        for pattern in JS_IMPORT_PATTERNS:
            for match in pattern.finditer(cleaned):
                specifier = match.group(2)
                is_forbidden_mod = _is_forbidden_renderer_module(specifier)
                is_forbidden_rel = (
                    False
                    if is_forbidden_mod
                    else _is_forbidden_renderer_electron_path(specifier, path, electron_dirs)
                )
                if not (is_forbidden_mod or is_forbidden_rel):
                    continue
                line = cleaned.count("\n", 0, match.start(2)) + 1
                if (line, specifier) not in seen:
                    seen.add((line, specifier))
                    if is_forbidden_rel:
                        msg = (
                            f"Renderer code must not import Electron main-process code via "
                            f"'{specifier}'; use preload-exposed window.copilotBridge instead."
                        )
                    else:
                        msg = (
                            f"Renderer code must not import '{specifier}' directly; "
                            "use preload-exposed window.copilotBridge instead."
                        )
                    violations.append(
                        Violation(
                            rule=rule,
                            path=rel,
                            line=line,
                            message=msg,
                        )
                    )

    violations.sort(key=lambda v: (v.path, v.line, v.message))
    return RuleResult(
        rule=rule,
        scope=scope_rel,
        skipped=False,
        skip_reason=None,
        checked_files=len(files),
        violations=violations,
    )


def run_all_checks(root: Path) -> list[RuleResult]:
    return [
        check_no_wildcard_bind(root),
        check_no_cross_domain_import(root),
        check_no_api_direct_sqlite(root),
        check_no_provider_import_api(root),
        check_no_renderer_node_import(root),
    ]


def main(argv: list[str] | None = None) -> int:
    default_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(
        description="Run static architecture red-line checks for Meeting Copilot."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=default_root,
        help="Repository root directory to inspect (defaults to repo root).",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()

    if not root.is_dir():
        print(f"ERROR: Root directory does not exist: {root}", file=sys.stderr)
        return 2

    results = run_all_checks(root)
    all_violations: list[Violation] = []
    skipped_count = 0

    print(f"Architecture Gate — root: {root}")
    for res in results:
        if res.skipped:
            skipped_count += 1
            print(f"  [SKIP] {res.rule}: {res.skip_reason}")
        elif res.violations:
            all_violations.extend(res.violations)
            print(
                f"  [FAIL] {res.rule}: checked {res.checked_files} file(s), "
                f"{len(res.violations)} violation(s)"
            )
            for v in res.violations:
                print(f"         - [{v.rule}] {v.path}:{v.line}: {v.message}")
        else:
            print(
                f"  [PASS] {res.rule}: checked {res.checked_files} file(s), 0 violation(s)"
            )

    checked_rules = len(results) - skipped_count
    if all_violations:
        print(
            f"\nArchitecture gate FAILED: {len(all_violations)} violation(s) "
            f"across {checked_rules} checked rule(s) ({skipped_count} skipped)."
        )
        return 1

    print(
        f"\nArchitecture gate PASSED: {checked_rules} checked rule(s), "
        f"{skipped_count} skipped, 0 violations."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
