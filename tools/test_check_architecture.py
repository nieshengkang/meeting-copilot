"""Unit tests (positive & negative fixtures) for tools/check-architecture.py."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
CHECK_SCRIPT = TOOLS_DIR / "check-architecture.py"


def _write_files(root: Path, files: dict[str, str]) -> None:
    for rel_path, content in files.items():
        full_path = root / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(textwrap.dedent(content).lstrip("\n"), encoding="utf-8")


def _run_gate(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECK_SCRIPT), "--root", str(root)],
        capture_output=True,
        text=True,
        check=False,
    )


class ArchitectureGateTest(unittest.TestCase):
    def test_missing_directories_are_skipped_without_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_gate(Path(tmp))
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            for rule in (
                "NO_WILDCARD_BIND",
                "NO_CROSS_DOMAIN_IMPORT",
                "NO_API_DIRECT_SQLITE",
                "NO_PROVIDER_IMPORT_API",
                "NO_RENDERER_NODE_IMPORT",
            ):
                self.assertIn(f"[SKIP] {rule}: SKIPPED (dir not present:", proc.stdout)

    def test_compliant_structure_passes_all_five_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_files(
                root,
                {
                    "backend/app/__init__.py": "",
                    "backend/app/main.py": """
                        \"\"\"Local service entrypoint. Binding 0.0.0.0 is forbidden.\"\"\"
                        HOST = "127.0.0.1"
                    """,
                    "backend/app/core/config.py": """
                        # Never bind 0.0.0.0 on any interface
                        def validate_host(host: str) -> str:
                            if host != "127.0.0.1":
                                raise ValueError("Binding 0.0.0.0 or non-loopback host is forbidden")
                            return host
                    """,
                    "backend/app/storage/db.py": """
                        import sqlite3

                        def open_db(path: str) -> sqlite3.Connection:
                            return sqlite3.connect(path)
                    """,
                    "backend/app/api/settings.py": """
                        from app.storage.db import open_db

                        def get_settings(path: str):
                            return open_db(path)
                    """,
                    "backend/app/providers/llm.py": """
                        from app.core.config import validate_host

                        class MockLLMProvider:
                            pass
                    """,
                    "backend/app/domain/__init__.py": """
                        from .session_state import SessionState
                        from .kb.models import Chunk
                    """,
                    "backend/app/domain/session_state.py": """
                        from app.core.config import validate_host

                        class SessionState:
                            pass
                    """,
                    "backend/app/domain/kb/models.py": """
                        class Chunk:
                            pass
                    """,
                    "backend/app/domain/kb/indexer.py": """
                        from app.domain.kb.models import Chunk
                        from .models import Chunk as LocalChunk
                    """,
                    "backend/app/domain/meeting/state.py": """
                        class MeetingState:
                            pass
                    """,
                    "frontend/electron/main.ts": """
                        import { app, safeStorage } from 'electron';
                        import fs from 'node:fs';
                        import { spawn } from 'node:child_process';
                        export { app, safeStorage, fs, spawn };
                    """,
                    "frontend/src/electron/mockBridge.ts": """
                        export const mockBridge = true;
                    """,
                    "frontend/src/pages/OkPage.tsx": """
                        // Resolves to frontend/src/electron/mockBridge (still inside renderer src)
                        import { mockBridge } from '../electron/mockBridge';
                        // Commented-out forbidden import must be ignored:
                        // import { app } from '../../electron/main';
                        export const ok = mockBridge;
                    """,
                    "frontend/src/App.tsx": """
                        // Never import 'electron' or 'node:fs' in renderer
                        /* import fs from 'fs'; */
                        /* import { spawn } from '../electron/main'; */
                        const docsUrl = "https://example.com/no-electron-here";
                        export function App() {
                          return docsUrl;
                        }
                    """,
                },
            )
            proc = _run_gate(root)
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            for rule in (
                "NO_WILDCARD_BIND",
                "NO_CROSS_DOMAIN_IMPORT",
                "NO_API_DIRECT_SQLITE",
                "NO_PROVIDER_IMPORT_API",
                "NO_RENDERER_NODE_IMPORT",
            ):
                self.assertIn(f"[PASS] {rule}:", proc.stdout)

    def test_rule1_blocks_wildcard_bind_double_and_single_quotes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_files(
                root,
                {
                    "backend/app/main.py": """
                        import os
                        DEFAULT_HOST = "0.0.0.0"
                        ALT_HOST = '0.0.0.0'
                        URL = "http://0.0.0.0:8000"
                        PORT = 8000
                        FSTR = f"0.0.0.0:{PORT}"
                    """,
                },
            )
            proc = _run_gate(root)
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("[FAIL] NO_WILDCARD_BIND:", proc.stdout)
            self.assertIn("backend/app/main.py:2:", proc.stdout)
            self.assertIn("backend/app/main.py:3:", proc.stdout)
            self.assertIn("backend/app/main.py:4:", proc.stdout)
            self.assertIn("backend/app/main.py:6:", proc.stdout)

    def test_rule2_blocks_cross_domain_imports_absolute_and_relative(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_files(
                root,
                {
                    "backend/app/domain/kb/indexer.py": """
                        from app.domain.meeting.state import MeetingState
                        import app.domain.explainer
                        from app.domain import summary
                        from ..meeting import state
                    """,
                    "backend/app/domain/meeting/state.py": "class MeetingState: pass\n",
                },
            )
            proc = _run_gate(root)
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("[FAIL] NO_CROSS_DOMAIN_IMPORT:", proc.stdout)
            self.assertIn("backend/app/domain/kb/indexer.py:1:", proc.stdout)
            self.assertIn("backend/app/domain/kb/indexer.py:2:", proc.stdout)
            self.assertIn("backend/app/domain/kb/indexer.py:3:", proc.stdout)
            self.assertIn("backend/app/domain/kb/indexer.py:4:", proc.stdout)

    def test_rule2_blocks_top_level_sibling_and_subpackage_cross_domain_imports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_files(
                root,
                {
                    "backend/app/domain/__init__.py": """
                        from .foo import Foo
                        from .kb import indexer
                    """,
                    "backend/app/domain/foo.py": """
                        import app.domain.bar
                        from app.domain import bar
                        from . import bar as rel_bar
                        from .bar import something
                        from app.domain.kb.indexer import index_doc
                        from .kb import indexer

                        class Foo:
                            pass
                    """,
                    "backend/app/domain/bar.py": "something = 1\n",
                    "backend/app/domain/kb/indexer.py": """
                        from app.domain.foo import Foo
                        from .. import bar
                        from ..foo import Foo as RelFoo

                        def index_doc():
                            return None
                    """,
                },
            )
            proc = _run_gate(root)
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("[FAIL] NO_CROSS_DOMAIN_IMPORT:", proc.stdout)
            # __init__.py must NOT be flagged
            self.assertNotIn("backend/app/domain/__init__.py:", proc.stdout)
            # Top-level foo.py -> sibling bar.py and subpackage kb/
            for line_no in (1, 2, 3, 4, 5, 6):
                self.assertIn(f"backend/app/domain/foo.py:{line_no}:", proc.stdout)
            # Subpackage kb/indexer.py -> top-level foo.py and bar.py
            for line_no in (1, 2, 3):
                self.assertIn(f"backend/app/domain/kb/indexer.py:{line_no}:", proc.stdout)

    def test_rule3_blocks_api_direct_sqlite_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_files(
                root,
                {
                    "backend/app/api/routes.py": """
                        import sqlite3
                        from sqlite3 import connect
                    """,
                },
            )
            proc = _run_gate(root)
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("[FAIL] NO_API_DIRECT_SQLITE:", proc.stdout)
            self.assertIn("backend/app/api/routes.py:1:", proc.stdout)
            self.assertIn("backend/app/api/routes.py:2:", proc.stdout)

    def test_rule4_blocks_provider_import_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_files(
                root,
                {
                    "backend/app/providers/llm.py": """
                        from app.api.deps import get_token
                        import app.api
                        from app import api
                        from ..api import ws
                    """,
                },
            )
            proc = _run_gate(root)
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("[FAIL] NO_PROVIDER_IMPORT_API:", proc.stdout)
            self.assertIn("backend/app/providers/llm.py:1:", proc.stdout)
            self.assertIn("backend/app/providers/llm.py:2:", proc.stdout)
            self.assertIn("backend/app/providers/llm.py:3:", proc.stdout)
            self.assertIn("backend/app/providers/llm.py:4:", proc.stdout)

    def test_rule5_blocks_renderer_node_and_electron_imports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_files(
                root,
                {
                    "frontend/src/services/bad.ts": """
                        import { ipcRenderer } from 'electron';
                        import fs from 'fs';
                        import { readFileSync } from "node:fs";
                        import { spawn } from 'child_process';
                        import { execFile } from 'node:child_process';
                        const cp = require('child_process');
                        async function load() {
                          return await import('electron');
                        }
                    """,
                    "frontend/src/pages/BadPage.jsx": """
                        import 'node:fs/promises';
                    """,
                },
            )
            proc = _run_gate(root)
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("[FAIL] NO_RENDERER_NODE_IMPORT:", proc.stdout)
            for line_no in (1, 2, 3, 4, 5, 6, 8):
                self.assertIn(f"frontend/src/services/bad.ts:{line_no}:", proc.stdout)
            self.assertIn("frontend/src/pages/BadPage.jsx:1:", proc.stdout)

    def test_rule5_blocks_renderer_relative_imports_into_electron_main(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_files(
                root,
                {
                    "frontend/electron/main.ts": "export const main = true;\n",
                    "frontend/electron/backendManager.ts": "export class BackendManager {}\n",
                    "frontend/src/App.tsx": """
                        import { main } from '../electron/main';
                        import '../electron';
                        const preload = require('../electron/preload');
                        export { main, preload };
                    """,
                    "frontend/src/pages/SettingsPage.tsx": """
                        import type { BackendManager } from '../../electron/backendManager';
                        export * from '../../electron/secretStore';
                        async function bad() {
                          return await import('../../dist-electron/main.js');
                        }
                        export { bad };
                    """,
                },
            )
            proc = _run_gate(root)
            self.assertNotEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("[FAIL] NO_RENDERER_NODE_IMPORT:", proc.stdout)
            for line_no in (1, 2, 3):
                self.assertIn(f"frontend/src/App.tsx:{line_no}:", proc.stdout)
            for line_no in (1, 2, 4):
                self.assertIn(f"frontend/src/pages/SettingsPage.tsx:{line_no}:", proc.stdout)

    def test_all_five_rules_fail_together_when_all_violated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_files(
                root,
                {
                    "backend/app/main.py": "HOST = '0.0.0.0'\n",
                    "backend/app/domain/kb/a.py": "import app.domain.meeting\n",
                    "backend/app/api/settings.py": "import sqlite3\n",
                    "backend/app/providers/asr.py": "from app.api import routes\n",
                    "frontend/src/App.tsx": "import { ipcRenderer } from 'electron';\n",
                },
            )
            proc = _run_gate(root)
            self.assertEqual(proc.returncode, 1, msg=proc.stdout + proc.stderr)
            for rule in (
                "NO_WILDCARD_BIND",
                "NO_CROSS_DOMAIN_IMPORT",
                "NO_API_DIRECT_SQLITE",
                "NO_PROVIDER_IMPORT_API",
                "NO_RENDERER_NODE_IMPORT",
            ):
                self.assertIn(f"[FAIL] {rule}:", proc.stdout)


if __name__ == "__main__":
    unittest.main()
