"""MCP integration: server specs, sessions, clients, and lifecycle."""

from __future__ import annotations

from .client import MCPClient, mcp_tool_specs, open_mcp_session
from .manager import (
    BrowserMCPManager,
    MCPManager,
    browser_manager,
    get_browser_mcp,
    shutdown_browser_mcp,
)
from .models import (
    MCPToolInfo,
    configured_mcp_server_names,
    configured_mcp_server_specs,
    github_server_spec,
    notion_server_spec,
)

__all__ = [
    "BrowserMCPManager",
    "MCPClient",
    "MCPManager",
    "MCPToolInfo",
    "browser_manager",
    "configured_mcp_server_names",
    "configured_mcp_server_specs",
    "get_browser_mcp",
    "github_server_spec",
    "mcp_tool_specs",
    "notion_server_spec",
    "open_mcp_session",
    "shutdown_browser_mcp",
]
