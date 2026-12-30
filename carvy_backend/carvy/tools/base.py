"""Provider-neutral tool registry and execution primitives."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .policy import is_destructive_tool

logger = logging.getLogger("carvy.tools")

ToolHandler = Callable[[dict[str, Any]], Awaitable[str]]
AuditCallback = Callable[[str, dict[str, Any], str], None]

DEFAULT_ERROR_HINT = "Read the error, fix the arguments, and try once more."
EXTENSION_ERROR_HINT = (
    "Read the error, adjust, and try once more. If it says the extension is "
    "not connected, ask the user to enable 'Carvy Browser Bridge' in Chrome."
)
REPEATED_CALL_MESSAGE = (
    "TOOL ERROR: this exact call was already made twice. "
    "Do not repeat it — use the earlier result, or change the "
    "arguments/tool."
)
TIMEOUT_HINT = (
    "The tool took too long. Try a narrower request, or check that the "
    "service is reachable, before retrying."
)
APPROVAL_DENIED_MESSAGE = (
    "TOOL ERROR: the user did not approve '{tool}' ({reason}). The action was "
    "NOT performed. Do not retry it; tell the user it was cancelled."
)
APPROVAL_REPEAT_MESSAGE = (
    "TOOL ERROR: the user already denied '{tool}' in this request. Do not ask "
    "again; tell the user it was cancelled."
)
APPROVAL_UNAVAILABLE_MESSAGE = (
    "TOOL ERROR: '{tool}' needs explicit user approval, but no approval "
    "channel is available. The action was NOT performed."
)

_SIMPLE_TYPES = {"string", "integer", "number", "boolean", "array", "object"}
_UNION_KEYS = {"anyOf", "oneOf", "allOf"}


def unknown_tool_message(name: str) -> str:
    return (
        f"TOOL ERROR: '{name}' is not available in this request. "
        "Use one of the tools listed in the request."
    )


@dataclass(frozen=True)
class ToolResult:
    """Structured outcome of one tool execution."""

    tool: str
    ok: bool
    content: str
    source: str = "local"
    error: str | None = None
    duration_ms: float = 0.0
    timed_out: bool = False


@dataclass(frozen=True)
class ToolSpec:
    """One callable tool plus the schema exposed to the model."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: ToolHandler
    source: str = "local"
    error_hint: str = DEFAULT_ERROR_HINT
    timeout_seconds: float | None = None
    requires_approval: bool = False

    def schema(self) -> dict[str, Any]:
        parameters = self.parameters or {"type": "object", "properties": {}}
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description or "",
                "parameters": parameters,
            },
        }

    def validate_arguments(self, arguments: Any) -> tuple[bool, str]:
        """Validate shape, required keys, declared enums, and simple types.

        Deliberately conservative: complex union/unknown schemas are skipped
        so complex MCP schemas are never over-rejected, but explicit enum
        constraints are always enforced.
        """
        if not isinstance(arguments, dict):
            return False, "tool arguments must be an object"

        parameters = self.parameters if isinstance(self.parameters, dict) else {}
        required = parameters.get("required") or []
        missing = [
            str(key)
            for key in required
            if isinstance(key, str) and key not in arguments
        ]
        if missing:
            return False, "missing required argument(s): " + ", ".join(sorted(missing))

        properties = parameters.get("properties")
        if not isinstance(properties, dict):
            return True, ""

        for key, value in arguments.items():
            if value is None:
                # Treat null as an omitted optional field rather than
                # rejecting an otherwise valid model call.
                continue
            schema = properties.get(key)
            if not isinstance(schema, dict):
                continue
            allowed = schema.get("enum")
            if isinstance(allowed, (list, tuple)) and allowed:
                if value not in allowed:
                    choices = ", ".join(str(item) for item in allowed)
                    return False, f"argument '{key}' must be one of: {choices}"
            if any(union_key in schema for union_key in _UNION_KEYS):
                continue
            expected = schema.get("type")
            if not isinstance(expected, str) or expected not in _SIMPLE_TYPES:
                continue
            if not _type_matches(expected, value):
                return False, f"argument '{key}' must be a {expected}"

        return True, ""


class ToolRegistry:
    """Per-request registry with a duplicate-call guard.

    A registry is built per user request so call counts and tool visibility are
    isolated between sessions. Execution returns a plain string through
    ``execute`` for compatibility; ``execute_result`` returns the structured
    :class:`ToolResult` used for logging and lifecycle tracking.
    """

    def __init__(
        self,
        max_repeats: int = 2,
        audit_callback: AuditCallback | None = None,
        default_timeout: float | None = None,
        approval_callback: Callable[[ToolSpec, dict[str, Any]], Awaitable[Any]]
        | None = None,
    ) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._call_counts: dict[str, int] = {}
        self._denied: set[str] = set()
        self.max_repeats = max_repeats
        self._audit_callback = audit_callback
        self.default_timeout = default_timeout
        self._approval_callback = approval_callback

    def add(self, tool: ToolSpec) -> ToolSpec:
        # Last registration wins, matching the previous session-map behavior.
        self._tools[tool.name] = tool
        return tool

    def extend(self, tools: list[ToolSpec]) -> None:
        for tool in tools:
            self.add(tool)

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def __len__(self) -> int:
        return len(self._tools)

    @property
    def names(self) -> list[str]:
        return list(self._tools)

    def spec(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self._tools.values()]

    def subset(self, include: Callable[[str, ToolSpec], bool]) -> "ToolRegistry":
        """Return a registry sharing policies but exposing only matching tools."""
        registry = ToolRegistry(
            max_repeats=self.max_repeats,
            audit_callback=self._audit_callback,
            default_timeout=self.default_timeout,
            approval_callback=self._approval_callback,
        )
        for name, tool in self._tools.items():
            if include(name, tool):
                registry.add(tool)
        return registry

    def validate(self, name: str, arguments: Any) -> tuple[bool, str]:
        tool = self._tools.get(name)
        if tool is None:
            return False, f"tool '{name}' is not available in this request"
        return tool.validate_arguments(arguments)

    def reset_call_counts(self) -> None:
        self._call_counts.clear()

    async def execute(self, name: str, arguments: dict[str, Any]) -> str:
        result = await self.execute_result(name, arguments)
        return result.content

    async def execute_result(
        self,
        name: str,
        arguments: Any,
        *,
        count_attempt: bool = True,
    ) -> ToolResult:
        """Execute a tool and return a structured result.

        ``count_attempt=False`` is used by the executor for an internal retry
        of a transient failure. It still enforces approvals and denial memory,
        but does not consume the model's duplicate-call budget.
        """
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(
                tool=str(name),
                ok=False,
                content=unknown_tool_message(name),
                error="unknown tool",
            )

        arguments = arguments if isinstance(arguments, dict) else {}
        signature = name + "|" + json.dumps(arguments, sort_keys=True, default=str)

        if signature in self._denied:
            return ToolResult(
                tool=tool.name,
                ok=False,
                content=APPROVAL_REPEAT_MESSAGE.format(tool=tool.name),
                source=tool.source,
                error="approval denied",
            )

        if count_attempt:
            count = self._call_counts.get(signature, 0) + 1
            self._call_counts[signature] = count
            if count > self.max_repeats:
                return ToolResult(
                    tool=tool.name,
                    ok=False,
                    content=REPEATED_CALL_MESSAGE,
                    source=tool.source,
                    error="repeated call",
                )

        if self._audit_callback is not None:
            try:
                self._audit_callback(tool.name, arguments, tool.source)
            except Exception:
                logger.debug("audit callback failed for %s", tool.name, exc_info=True)

        if tool.requires_approval or is_destructive_tool(tool.name):
            if self._approval_callback is None:
                logger.warning(
                    "tool_approval_unavailable tool=%s source=%s",
                    tool.name,
                    tool.source,
                )
                return ToolResult(
                    tool=tool.name,
                    ok=False,
                    content=APPROVAL_UNAVAILABLE_MESSAGE.format(tool=tool.name),
                    source=tool.source,
                    error="approval unavailable",
                )
            try:
                decision = await self._approval_callback(tool, arguments)
                approved, reason = _interpret_approval(decision)
            except Exception:
                logger.warning(
                    "tool_approval_error tool=%s", tool.name, exc_info=True
                )
                approved, reason = False, "approval failed"

            if not approved:
                self._denied.add(signature)
                logger.info(
                    "tool_approval_denied tool=%s source=%s reason=%s",
                    tool.name,
                    tool.source,
                    reason,
                )
                return ToolResult(
                    tool=tool.name,
                    ok=False,
                    content=APPROVAL_DENIED_MESSAGE.format(
                        tool=tool.name, reason=reason or "denied"
                    ),
                    source=tool.source,
                    error=f"denied: {reason or 'user denied'}",
                )

        timeout = (
            tool.timeout_seconds
            if tool.timeout_seconds is not None
            else self.default_timeout
        )
        started = time.perf_counter()
        logger.debug("tool_start tool=%s source=%s", tool.name, tool.source)

        try:
            if timeout is not None and timeout > 0:
                result = await asyncio.wait_for(tool.handler(arguments), timeout=timeout)
            else:
                result = await tool.handler(arguments)
        except asyncio.TimeoutError:
            duration = _elapsed_ms(started)
            if timeout is not None and timeout > 0:
                content = (
                    f"TOOL ERROR: tool '{tool.name}' timed out after "
                    f"{timeout:g}s. {TIMEOUT_HINT}"
                )
            else:
                content = (
                    f"TOOL ERROR: tool '{tool.name}' timed out. "
                    f"{TIMEOUT_HINT}"
                )
            logger.warning(
                "tool_timeout tool=%s source=%s timeout=%ss duration_ms=%.1f",
                tool.name,
                tool.source,
                timeout,
                duration,
            )
            return ToolResult(
                tool=tool.name,
                ok=False,
                content=content,
                source=tool.source,
                error="timeout",
                duration_ms=duration,
                timed_out=True,
            )
        except Exception as exc:
            duration = _elapsed_ms(started)
            content = (
                f"TOOL ERROR: {type(exc).__name__}: {str(exc)[:800]}. "
                f"{tool.error_hint}"
            )
            logger.warning(
                "tool_error tool=%s source=%s error=%s duration_ms=%.1f",
                tool.name,
                tool.source,
                type(exc).__name__,
                duration,
            )
            return ToolResult(
                tool=tool.name,
                ok=False,
                content=content,
                source=tool.source,
                error=f"{type(exc).__name__}: {exc}",
                duration_ms=duration,
            )

        duration = _elapsed_ms(started)
        content = "Done." if result is None else str(result)
        logger.info(
            "tool_finish tool=%s source=%s duration_ms=%.1f",
            tool.name,
            tool.source,
            duration,
        )
        return ToolResult(
            tool=tool.name,
            ok=True,
            content=content,
            source=tool.source,
            duration_ms=duration,
        )


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


def _interpret_approval(decision: Any) -> tuple[bool, str]:
    """Normalize an approval callback result into ``(approved, reason)``."""
    if decision is None:
        return True, ""
    if isinstance(decision, bool):
        return decision, "" if decision else "user denied"
    if isinstance(decision, str):
        return False, decision

    approved = getattr(decision, "approved", None)
    if isinstance(approved, bool):
        return approved, str(getattr(decision, "reason", "") or "")
    return bool(decision), ""


def _type_matches(expected: str, value: Any) -> bool:
    if expected == "string":
        # Scalar coercion is common (the model or argument prep may send a
        # number where the schema says string), so accept scalar values.
        return isinstance(value, (str, int, float)) and not isinstance(value, bool)
    if expected == "integer":
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return True
        return isinstance(value, str) and _is_integer(value)
    if expected == "number":
        if isinstance(value, bool):
            return False
        if isinstance(value, (int, float)):
            return True
        return isinstance(value, str) and _is_number(value)
    if expected == "boolean":
        if isinstance(value, bool):
            return True
        return isinstance(value, str) and value.strip().lower() in {"true", "false"}
    if expected == "array":
        return isinstance(value, (list, tuple))
    if expected == "object":
        return isinstance(value, dict)
    return True


def _is_integer(value: str) -> bool:
    text = value.strip()
    if not text:
        return False
    if text[0] in "+-":
        text = text[1:]
    return text.isdigit()


def _is_number(value: str) -> bool:
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True
