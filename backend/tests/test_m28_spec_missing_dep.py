"""Unit tests for Wave 28 M4 `missing_dep` datas/bins/hiddenimports filter in backend spec.

Loads only the pure helper functions (`_is_test_artifact`, `_is_checkpoint_memory_path`,
`_collect_w28_langgraph`) via AST so tests run with zero PyInstaller installation required.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

SPEC_PATH = Path(__file__).resolve().parent.parent / "meeting_copilot_backend.spec"


def _load_spec_helpers(mock_collect_all: Any) -> dict[str, Any]:
    source = SPEC_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(SPEC_PATH))
    target_names = {"_is_test_artifact", "_is_checkpoint_memory_path", "_collect_w28_langgraph"}
    selected = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in target_names
    ]
    assert {n.name for n in selected} == target_names, "Expected helper functions missing in spec"
    mod = ast.Module(body=selected, type_ignores=[])
    ns: dict[str, Any] = {"collect_all": mock_collect_all}
    exec(compile(mod, str(SPEC_PATH), "exec"), ns)
    return ns


def _fake_collect_all(pkg: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]], list[str]]:
    if pkg == "langgraph":
        return (
            [
                (r"C:\venv\Lib\site-packages\langgraph\graph\state.py", "langgraph/graph"),
                (r"C:\venv\Lib\site-packages\langgraph\tests\test_graph.py", "langgraph/tests"),
            ],
            [(r"C:\venv\Lib\site-packages\langgraph\native.pyd", "langgraph")],
            ["langgraph.graph", "langgraph.tests.test_graph"],
        )
    if pkg == "langgraph_checkpoint":
        return (
            [
                (
                    r"C:\venv\Lib\site-packages\langgraph\checkpoint\memory\__init__.py",
                    r"langgraph\checkpoint\memory",
                ),
                (
                    r"C:\venv\Lib\site-packages\langgraph\checkpoint\memory\utils.py",
                    "langgraph/checkpoint/memory/sub",
                ),
                (
                    r"C:\venv\Lib\site-packages\langgraph\checkpoint\base\__init__.py",
                    "langgraph/checkpoint/base",
                ),
            ],
            [
                (
                    r"C:\venv\Lib\site-packages\langgraph\checkpoint\memory\helper.pyd",
                    "langgraph/checkpoint/memory",
                ),
                (
                    r"C:\venv\Lib\site-packages\langgraph\checkpoint\base\core.pyd",
                    "langgraph/checkpoint/base",
                ),
            ],
            [
                "langgraph.checkpoint.base",
                "langgraph.checkpoint.memory",
                "langgraph.checkpoint.memory.utils",
            ],
        )
    return ([], [], [])


def test_is_checkpoint_memory_path_variants() -> None:
    ns = _load_spec_helpers(_fake_collect_all)
    fn = ns["_is_checkpoint_memory_path"]

    assert fn("langgraph/checkpoint/memory") is True
    assert fn(r"langgraph\checkpoint\memory") is True
    assert fn("langgraph/checkpoint/memory/__init__.py") is True
    assert fn(r"C:\venv\Lib\site-packages\langgraph\checkpoint\memory\saver.py") is True
    assert fn("langgraph/checkpoint/memory/sub") is True

    assert fn("langgraph/checkpoint/base") is False
    assert fn("langgraph/checkpoint/memory_other/foo.py") is False
    assert fn("langgraph/graph/state.py") is False


def test_collect_w28_langgraph_retains_memory_when_not_omitted() -> None:
    ns = _load_spec_helpers(_fake_collect_all)
    lg_datas, lg_bins, lg_hidden = ns["_collect_w28_langgraph"](omit_checkpoint_memory=False)

    assert any("memory" in d[1].replace("\\", "/") for d in lg_datas)
    assert any("memory" in b[1].replace("\\", "/") for b in lg_bins)
    assert "langgraph.checkpoint.memory" in lg_hidden
    assert "langgraph.checkpoint.memory.utils" in lg_hidden
    assert not any("tests" in m for m in lg_hidden)


def test_collect_w28_langgraph_strips_memory_datas_bins_and_hiddenimports() -> None:
    ns = _load_spec_helpers(_fake_collect_all)
    lg_datas, lg_bins, lg_hidden = ns["_collect_w28_langgraph"](omit_checkpoint_memory=True)

    # Zero memory entries across datas, bins, and hiddenimports (both slash conventions).
    for src, dst in lg_datas:
        assert "checkpoint/memory" not in src.replace("\\", "/").lower()
        assert "checkpoint/memory" not in dst.replace("\\", "/").lower()
    for src, dst in lg_bins:
        assert "checkpoint/memory" not in src.replace("\\", "/").lower()
        assert "checkpoint/memory" not in dst.replace("\\", "/").lower()
    for mod in lg_hidden:
        assert mod != "langgraph.checkpoint.memory"
        assert not mod.startswith("langgraph.checkpoint.memory.")

    # Unrelated LangGraph datas, bins, and hiddenimports stay intact.
    assert any(d[1] == "langgraph/graph" for d in lg_datas)
    assert any(d[1] == "langgraph/checkpoint/base" for d in lg_datas)
    assert any(b[1] == "langgraph/checkpoint/base" for b in lg_bins)
    assert "langgraph.checkpoint.base" in lg_hidden
    assert "langgraph.graph" in lg_hidden
