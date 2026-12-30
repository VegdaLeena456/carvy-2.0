"""MCP server definitions and tool metadata models."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

# Fallback schema used when an MCP tool exposes no input schema.
EMPTY_SCHEMA: dict[str, Any] = {"type": "object", "properties": {}}


def _stdio_parameters_type() -> Any:
    """Return the MCP transport parameter class.

    The MCP SDK is an optional runtime dependency for local development. A
    compatible stand-in keeps server-spec construction testable when the SDK is
    not installed; actually opening a session still requires the real package.
    """
    try:
        from mcp import StdioServerParameters
    except ModuleNotFoundError:
        return _FallbackStdioServerParameters
    return StdioServerParameters


@dataclass
class _FallbackStdioServerParameters:
    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None
    encoding: str = "utf-8"
    encoding_error_handler: str = "strict"


def github_server_spec(token: str) -> tuple[str, Any]:
    stdio_parameters = _stdio_parameters_type()
    return (
        "github",
        stdio_parameters(
            command="npx",
            args=["-y", "@modelcontextprotocol/server-github"],
            env={**os.environ, "GITHUB_PERSONAL_ACCESS_TOKEN": token},
        ),
    )


def notion_server_spec(token: str) -> tuple[str, Any]:
    stdio_parameters = _stdio_parameters_type()
    notion_headers = json.dumps(
        {
            "Authorization": f"Bearer {token}",
            "Notion-Version": "2022-06-28",
        }
    )
    return (
        "notion",
        stdio_parameters(
            command="npx",
            args=["-y", "@notionhq/notion-mcp-server"],
            env={
                **os.environ,
                "NOTION_TOKEN": token,
                "OPENAPI_MCP_HEADERS": notion_headers,
            },
        ),
    )


def configured_mcp_server_specs() -> list[tuple[str, Any]]:
    """Read extra stdio MCP servers from CARVY_MCP_SERVERS.

    Accepts a JSON array of {name, command, args?, env?, cwd?} objects or a
    JSON object mapping server names to the same fields. This is how optional
    integrations such as Gmail, Google Calendar, or LinkedIn MCP servers can be
    wired in without hard-coding credentials in Carvy.
    """
    raw = os.getenv("CARVY_MCP_SERVERS", "").strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []

    entries: list[tuple[str, dict[str, Any]]] = []
    if isinstance(parsed, dict):
        for name, config in parsed.items():
            if isinstance(config, dict):
                entries.append((str(name), config))
    elif isinstance(parsed, list):
        for item in parsed:
            if isinstance(item, dict) and item.get("name"):
                entries.append((str(item["name"]), item))

    stdio_parameters = _stdio_parameters_type()
    specs: list[tuple[str, Any]] = []
    seen: set[str] = set()
    for raw_name, config in entries:
        name = raw_name.strip().lower().replace(" ", "-")
        command = str(config.get("command") or "").strip()
        if not name or not command or name in seen:
            continue
        args_raw = config.get("args") or []
        if not isinstance(args_raw, list):
            continue
        extra_env = config.get("env") or {}
        if not isinstance(extra_env, dict):
            continue
        env = {**os.environ, **{str(k): str(v) for k, v in extra_env.items()}}
        cwd = config.get("cwd")
        cwd = str(cwd) if cwd else None
        try:
            params = stdio_parameters(
                command=command,
                args=[str(arg) for arg in args_raw],
                env=env,
                cwd=cwd,
            )
        except TypeError:
            params = stdio_parameters(
                command=command,
                args=[str(arg) for arg in args_raw],
                env=env,
            )
        seen.add(name)
        specs.append((name, params))
    return specs


def configured_mcp_server_names() -> list[str]:
    return [name for name, _params in configured_mcp_server_specs()]


@dataclass(frozen=True)
class MCPToolInfo:
    """Normalized view of a tool advertised by an MCP server."""

    name: str
    description: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_tool(cls, tool: Any) -> "MCPToolInfo":
        schema = (
            getattr(tool, "input_schema", None)
            or getattr(tool, "inputSchema", None)
            or dict(EMPTY_SCHEMA)
        )
        if not isinstance(schema, dict):
            schema = dict(EMPTY_SCHEMA)
        return cls(
            name=str(getattr(tool, "name", "") or ""),
            description=str(getattr(tool, "description", "") or ""),
            parameters=schema,
        )
