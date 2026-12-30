"""Helpers for normalising arguments and shrinking tool messages."""

from __future__ import annotations

import json
from typing import Any

from carvy.core.untrusted import split_tool_output, wrap_tool_output

DEFAULT_TOOL_RESULT_MAX_CHARS = 12000


def _schema_allows_numeric_coercion(schema: Any, key: str) -> bool:
    if not isinstance(schema, dict):
        return True
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return True
    field_schema = properties.get(key)
    if not isinstance(field_schema, dict):
        return False
    return field_schema.get("type") in {"integer", "number"}


def clean_tool_arguments(
    arguments: Any, schema: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Normalize tool arguments and convert digit-only strings for numeric fields."""
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except Exception:
            return {}
    if not isinstance(arguments, dict):
        return {}

    cleaned: dict[str, Any] = {}
    for key, value in arguments.items():
        if (
            isinstance(value, str)
            and value.isdigit()
            and _schema_allows_numeric_coercion(schema, key)
        ):
            cleaned[key] = int(value)
        else:
            cleaned[key] = value
    return cleaned


def prepare_tool_arguments(
    tool_name: str,
    arguments: Any,
    *,
    schema: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Clean generic arguments and repair predictable Notion mistakes."""
    cleaned = clean_tool_arguments(arguments, schema=schema)
    if tool_name.startswith("API-"):
        from carvy.tools.notion import normalize_notion_arguments

        cleaned = normalize_notion_arguments(tool_name, cleaned)
    return cleaned


def extract_tool_text(result: Any) -> str:
    """Extract readable text from an MCP CallToolResult."""
    if result is None:
        return "Tool unavailable."
    content = getattr(result, "content", None)
    if isinstance(content, list):
        parts = []
        for item in content:
            text = getattr(item, "text", None)
            if text:
                parts.append(text)
            elif item is not None:
                parts.append(str(item))
        if parts:
            return "\n".join(parts)
    return str(content) if content is not None else "Done."


def truncate_tool_text(
    text: str, max_chars: int = DEFAULT_TOOL_RESULT_MAX_CHARS
) -> str:
    """Keep both ends of long tool output so recent content is not lost."""
    limit = max_chars
    text = text or ""
    if len(text) <= limit:
        return text
    head = limit // 2
    tail = limit - head
    omitted = len(text) - limit
    return text[:head] + f"\n... [omitted {omitted} chars] ...\n" + text[-tail:]


def compact_tool_messages(
    messages: list[dict[str, Any]],
    keep_full: int = 2,
    max_chars: int = DEFAULT_TOOL_RESULT_MAX_CHARS,
) -> list[dict[str, Any]]:
    """Shrink older tool results so an overflowing prompt can be retried."""
    tool_indices = [
        i for i, message in enumerate(messages) if message.get("role") == "tool"
    ]
    keep_from = len(tool_indices) - keep_full
    for position, index in enumerate(tool_indices):
        limit = max_chars // 3 if position >= keep_from else max_chars // 15
        limit = max(limit, 200)
        content = messages[index].get("content", "")
        inner, trailing, wrapped = split_tool_output(content)
        if wrapped:
            messages[index]["content"] = (
                wrap_tool_output(truncate_tool_text(inner, limit)) + trailing
            )
        else:
            messages[index]["content"] = truncate_tool_text(content, limit)
    return messages
