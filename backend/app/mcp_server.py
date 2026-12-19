"""`python -m app.mcp_server` — the local read-only MCP server entry point (CCR-013).

Thin module so both `python -m app.mcp_server` and the packaged `--mcp` path work.
See `app.mcp.server` for the JSON-RPC 2.0 stdio implementation.
"""

from __future__ import annotations

from app.mcp.server import main

__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
