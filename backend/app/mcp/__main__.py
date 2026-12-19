"""Entry point: `python -m app.mcp_server` (stdio JSON-RPC 2.0, CCR-013)."""

from __future__ import annotations

import sys

from .server import main

if __name__ == "__main__":
    sys.exit(main())
