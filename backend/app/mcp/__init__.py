"""Read-only local MCP server for Meeting Copilot (CCR-013 / 22 号裁决).

`python -m app.mcp_server` speaks JSON-RPC 2.0 over **stdio** to an external MCP client
(Claude Desktop, Cursor, Codex).  The process never listens on a port, never needs
`MC_AUTH_TOKEN`, opens `MC_DATA_DIR/meeting_copilot.db` **read-only** (`mode=ro` +
`PRAGMA query_only=ON`), writes nothing, reads no secrets and makes no network calls.

Only the 8 read-only tools listed in `TOOL_NAMES` are exposed.  Explanation cards
(`explanations`), follow-up Q&A (`meeting_qas`), voiceprint vectors
(`utterance_voiceprints`), `app_settings` raw values, secrets and raw audio paths are
deliberately never exposed.
"""

from __future__ import annotations

from .server import (
    PROTOCOL_VERSION,
    SERVER_NAME,
    TOOL_NAMES,
    TOOL_DEFINITIONS,
    McpServer,
    build_parser,
    main,
)
from .tools import MCP_FORBIDDEN_TABLES, MCP_MAX_CONTENT_CHARS, MCP_TRANSCRIPT_PAGE_SIZE

__all__ = [
    "MCP_FORBIDDEN_TABLES",
    "MCP_MAX_CONTENT_CHARS",
    "MCP_TRANSCRIPT_PAGE_SIZE",
    "PROTOCOL_VERSION",
    "SERVER_NAME",
    "TOOL_DEFINITIONS",
    "TOOL_NAMES",
    "McpServer",
    "build_parser",
    "main",
]
