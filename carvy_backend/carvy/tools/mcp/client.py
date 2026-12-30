"""MCP session opening, client wrapper, and tool-spec conversion."""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from typing import TYPE_CHECKING, Any

from ..base import ToolSpec
from ..messages import extract_tool_text
from ..policy import is_destructive_tool
from .models import MCPToolInfo

if TYPE_CHECKING:
    from mcp import ClientSession, StdioServerParameters


async def open_mcp_session(
    stack: AsyncExitStack, params: "StdioServerParameters"
) -> tuple["ClientSession", list[Any]]:
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client

    read_stream, write_stream = await stack.enter_async_context(stdio_client(params))
    session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
    await session.initialize()
    tools = list((await session.list_tools()).tools)
    return session, tools


def _raise_for_mcp_error(result: Any, tool_name: str) -> None:
    if bool(getattr(result, "isError", False) or getattr(result, "is_error", False)):
        detail = extract_tool_text(result)[:800] or "no error details"
        raise RuntimeError(f"MCP tool '{tool_name}' returned an error: {detail}")


def _make_handler(session: "ClientSession", tool_name: str):
    async def handler(arguments: dict[str, Any]) -> str:
        result = await session.call_tool(tool_name, arguments)
        _raise_for_mcp_error(result, tool_name)
        return extract_tool_text(result)

    return handler


def mcp_tool_specs(
    session: "ClientSession",
    tools: list[Any],
    *,
    allowlist: set[str] | None = None,
    exclude: set[str] | None = None,
    timeout_seconds: float | None = None,
    source: str = "mcp",
) -> list[ToolSpec]:
    specs: list[ToolSpec] = []
    exclude = exclude or set()
    for raw_tool in tools:
        info = MCPToolInfo.from_tool(raw_tool)
        if not info.name or info.name in exclude:
            continue
        if allowlist is not None and info.name not in allowlist:
            continue
        specs.append(
            ToolSpec(
                name=info.name,
                description=info.description,
                parameters=info.parameters,
                handler=_make_handler(session, info.name),
                source=source,
                timeout_seconds=timeout_seconds,
                requires_approval=is_destructive_tool(info.name),
            )
        )
    return specs


class MCPClient:
    """A connected MCP session plus the tools it advertised."""

    def __init__(
        self,
        session: "ClientSession",
        tools: list[Any],
        *,
        name: str = "mcp",
        timeout_seconds: float | None = None,
    ) -> None:
        self.session = session
        self.tools = list(tools)
        self.name = name
        self.timeout_seconds = timeout_seconds
        self.tool_infos = [MCPToolInfo.from_tool(tool) for tool in self.tools]

    async def call(self, tool_name: str, arguments: dict[str, Any]) -> str:
        if self.timeout_seconds is not None and self.timeout_seconds > 0:
            result = await asyncio.wait_for(
                self.session.call_tool(tool_name, arguments),
                timeout=self.timeout_seconds,
            )
        else:
            result = await self.session.call_tool(tool_name, arguments)
        _raise_for_mcp_error(result, tool_name)
        return extract_tool_text(result)

    def specs(
        self,
        *,
        allowlist: set[str] | None = None,
        exclude: set[str] | None = None,
    ) -> list[ToolSpec]:
        return mcp_tool_specs(
            self.session,
            self.tools,
            allowlist=allowlist,
            exclude=exclude,
            timeout_seconds=self.timeout_seconds,
            source=self.name,
        )
