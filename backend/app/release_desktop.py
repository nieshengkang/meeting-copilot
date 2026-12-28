"""Opt-in operations for the packaged desktop, before any service or logging starts."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import BinaryIO

from app.core.config import RuntimeConfig
from app.main import _pipe_capability, run_server
from app.storage import release_memory
from app.storage.database import Database


def dispatch(args: list[str], pipe: BinaryIO) -> int:
    if args not in (["--j4-official"], ["--j4-rollback"]):
        return 2
    try:
        grant = _pipe_capability(pipe)
        if not grant:
            return 2
        path = release_memory.official_path()
        if Path(os.environ["MC_DATA_DIR"]) != path.parent:
            return 2
        if args == ["--j4-rollback"]:
            release_memory.rollback(path)
            return 0

        config = RuntimeConfig.from_env()
        if (not config.is_production or config.port != 0 or config.db_path != path
                or len(config.auth_token) < 32):
            return 2
        if not release_memory.needs_protection(path):
            # Never let the legacy initializer repair a pre-existing database
            # before migration validation. A fresh install starts at baseline v8.
            if not path.exists():
                Database(path).initialize()
            release_memory.upgrade(path)
        run_server(config, desktop_grant=grant)
        return 0
    except Exception:
        print("Desktop memory operation unavailable.", file=sys.stderr)
        return 2
