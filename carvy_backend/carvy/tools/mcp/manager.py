"""MCP client lifecycle management (per-request and persistent browser)."""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .client import MCPClient, open_mcp_session

if TYPE_CHECKING:
    from mcp import ClientSession, StdioServerParameters

BACKEND_ROOT = Path(__file__).resolve().parents[3]


class MCPManager:
    """Track MCP clients opened within one request scope.

    The caller owns the ``AsyncExitStack``; closing it tears down every client
    this manager opened. This keeps MCP processes from leaking between turns.
    """

    def __init__(self) -> None:
        self._clients: dict[str, MCPClient] = {}

    async def open(
        self,
        stack: AsyncExitStack,
        name: str,
        params: "StdioServerParameters",
        *,
        timeout_seconds: float | None = None,
    ) -> MCPClient:
        session, tools = await open_mcp_session(stack, params)
        client = MCPClient(
            session,
            tools,
            name=name,
            timeout_seconds=timeout_seconds,
        )
        self._clients[name] = client
        return client

    def get(self, name: str) -> MCPClient | None:
        return self._clients.get(name)

    @property
    def clients(self) -> dict[str, MCPClient]:
        return dict(self._clients)

    def __contains__(self, name: str) -> bool:
        return name in self._clients

    def __len__(self) -> int:
        return len(self._clients)


class BrowserMCPManager:
    """Keep the Playwright MCP process alive across user requests."""

    def __init__(self, script_path: str | None = None) -> None:
        self.script_path = script_path or str(BACKEND_ROOT / "browser_server.py")
        self._lock = asyncio.Lock()
        self._stack: AsyncExitStack | None = None
        self._session: "ClientSession | None" = None
        self._tools: list[Any] = []

    async def get(self) -> tuple["ClientSession", list[Any]]:
        async with self._lock:
            if self._session is not None:
                return self._session, self._tools

            import sys

            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client

            stack = AsyncExitStack()
            await stack.__aenter__()
            try:
                read_stream, write_stream = await stack.enter_async_context(
                    stdio_client(
                        StdioServerParameters(
                            command=sys.executable, args=[self.script_path]
                        )
                    )
                )
                session = await stack.enter_async_context(
                    ClientSession(read_stream, write_stream)
                )
                await session.initialize()
                tools = list((await session.list_tools()).tools)
            except Exception:
                await stack.aclose()
                raise

            self._stack = stack
            self._session = session
            self._tools = tools
            return session, tools

    async def shutdown(self) -> None:
        async with self._lock:
            stack = self._stack
            session = self._session
            tools = self._tools
            self._stack = None
            self._session = None
            self._tools = []

        if stack is None:
            return

        try:
            if session is not None and any(
                tool.name == "shutdown_browser" for tool in tools
            ):
                await session.call_tool("shutdown_browser", {})
        finally:
            await stack.aclose()


browser_manager = BrowserMCPManager()


async def get_browser_mcp() -> tuple["ClientSession", list[Any]]:
    return await browser_manager.get()


async def shutdown_browser_mcp() -> None:
    await browser_manager.shutdown()
