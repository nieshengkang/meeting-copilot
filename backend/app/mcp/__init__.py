"""Read-only local MCP server for Meeting Copilot (CCR-013 / 22 号裁决).

`python -m app.mcp_server` speaks JSON-RPC 2.0 over **stdio** to an external MCP client
(Claude Desktop, Cursor, Codex).  The process never listens on a port, never needs
`MC_AUTH_TOKEN`, opens `MC_DATA_DIR/meeting_copilot.db` **read-only** (`mode=ro` +
`PRAGMA query_only=ON`), writes nothing, reads no secrets and makes no network calls.

Only the 8 read-only tools listed in `TOOL_NAMES` are exposed by default; a conditional
9th read-only tool (`list_action_items`, CCR-025) stays disabled behind
`MCP_ACTION_ITEMS_BUILD_ENABLED = False`.  Explanation cards (`explanations`), follow-up Q&A (`meeting_qas`), voiceprint vectors
(`utterance_voiceprints`), `app_settings` raw values, secrets and raw audio paths are
deliberately never exposed.
"""

from __future__ import annotations

from .server import (
    ACTION_ITEMS_TOOL_DEFINITION,
    PROTOCOL_VERSION,
    SERVER_NAME,
    TOOL_NAMES,
    TOOL_DEFINITIONS,
    McpServer,
    build_parser,
    main,
)
from .tools import (
    MCP_ACTION_ITEMS_BUILD_ENABLED,
    MCP_ACTION_ITEMS_TOOL_NAME,
    MCP_FORBIDDEN_TABLES,
    MCP_MAX_CONTENT_CHARS,
    MCP_TRANSCRIPT_PAGE_SIZE,
    serialize_mcp_json,
)

__all__ = [
    "ACTION_ITEMS_TOOL_DEFINITION",
    "MCP_ACTION_ITEMS_BUILD_ENABLED",
    "MCP_ACTION_ITEMS_TOOL_NAME",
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
    "serialize_mcp_json",
]
