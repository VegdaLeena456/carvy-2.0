"""Recover executable tool calls emitted as JSON text by a model."""

from __future__ import annotations

import json
import re
from typing import Any

from carvy.llm.base import ToolCall
from carvy.tools.base import ToolRegistry

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)
_ACTION_KEYS = ("tool", "tool_name", "action")
_NESTED_ARG_KEYS = ("arguments", "params", "parameters")
_NESTED_ARG_ALIASES = {
    "value": ("level", "action", "query", "text"),
    "percent": ("level",),
    "percentage": ("level",),
    "amount": ("level", "delta"),
    "to": ("level",),
    "target": ("level",),
    "change": ("delta",),
    "adjust": ("delta",),
}
_DIRECT_ALIASES = {
    "youtube_search_and_play": (
        "chrome_youtube_search_and_play",
        "youtube_search_and_play",
    ),
    "youtube_play": (
        "chrome_youtube_search_and_play",
        "youtube_search_and_play",
    ),
    "play_youtube": (
        "chrome_youtube_search_and_play",
        "youtube_search_and_play",
    ),
    "search_youtube": (
        "chrome_youtube_search_and_play",
        "youtube_search_and_play",
    ),
}


def looks_like_action_json(text: str) -> bool:
    """Return True when text contains a JSON payload that resembles a tool call."""
    return bool(_action_items(text))


def extract_leaked_tool_calls(
    content: str, registry: ToolRegistry
) -> list[ToolCall]:
    """Map leaked JSON action objects onto tools exposed in this request."""
    calls: list[ToolCall] = []
    for index, item in enumerate(_action_items(content), start=1):
        target_name, selector_key = _resolve_target(item, registry)
        if not target_name or not selector_key:
            continue
        spec = registry.spec(target_name)
        if spec is None:
            continue
        arguments = _normalise_arguments(
            _extract_arguments(item, selector_key), spec
        )
        calls.append(
            ToolCall(
                name=target_name,
                arguments=arguments,
                id=f"textcall_{index}",
            )
        )
    return calls


def _parse_json_values(text: str) -> list[Any]:
    raw = (text or "").strip()
    if not raw:
        return []
    candidates: list[str] = []
    for match in _FENCE_RE.finditer(raw):
        block = match.group(1).strip()
        if block:
            candidates.append(block)
    if raw.startswith("{") or raw.startswith("["):
        candidates.append(raw)
    if not candidates:
        starts = [pos for pos in (raw.find("{"), raw.find("[")) if pos >= 0]
        ends = [pos for pos in (raw.rfind("}"), raw.rfind("]")) if pos >= 0]
        if starts and ends:
            start, end = min(starts), max(ends)
            if end > start:
                candidates.append(raw[start : end + 1])

    values: list[Any] = []
    seen: set[str] = set()
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (TypeError, ValueError):
            continue
        items = parsed if isinstance(parsed, list) else [parsed]
        for item in items:
            if not isinstance(item, dict):
                continue
            signature = json.dumps(item, sort_keys=True, default=str)
            if signature in seen:
                continue
            seen.add(signature)
            values.append(item)
    return values


def _action_items(text: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for item in _parse_json_values(text):
        if any(key in item for key in _ACTION_KEYS):
            result.append(item)
            continue
        if "function" in item and isinstance(item.get("function"), (str, dict)):
            result.append(item)
            continue
        if "name" in item and any(key in item for key in _NESTED_ARG_KEYS):
            result.append(item)
    return result


def _normalise_identifier(value: Any) -> str:
    text = str(value or "").strip().lower()
    return re.sub(r"[\s\-]+", "_", text).strip("_")


def _lookup_tables(registry: ToolRegistry) -> tuple[dict[str, str], dict[str, str]]:
    raw: dict[str, str] = {}
    normalized: dict[str, str] = {}
    for name in registry.names:
        raw[str(name).lower()] = name
        normalized[_normalise_identifier(name)] = name
    return raw, normalized


def _resolve_target(
    item: dict[str, Any], registry: ToolRegistry
) -> tuple[str | None, str | None]:
    raw_lookup, norm_lookup = _lookup_tables(registry)

    for key in ("tool", "tool_name", "function", "name"):
        value = item.get(key)
        if isinstance(value, dict):
            value = value.get("name")
        if not isinstance(value, str):
            continue
        match = raw_lookup.get(value.strip().lower()) or norm_lookup.get(
            _normalise_identifier(value)
        )
        if match:
            return match, key

    action = item.get("action")
    if not isinstance(action, str) or not action.strip():
        return None, None
    action_norm = _normalise_identifier(action)
    match = raw_lookup.get(action.strip().lower()) or norm_lookup.get(action_norm)
    if match:
        return match, "action"

    prefixes = sorted(
        {
            name.split("_", 1)[0].lower() + "_"
            for name in registry.names
            if "_" in name
        },
        key=len,
        reverse=True,
    )
    for prefix in prefixes:
        candidate = prefix + action_norm
        match = raw_lookup.get(candidate) or norm_lookup.get(_normalise_identifier(candidate))
        if match:
            return match, "action"

    for candidate in _DIRECT_ALIASES.get(action_norm, ()):
        match = raw_lookup.get(candidate.lower())
        if match:
            return match, "action"
    return None, None


def _extract_arguments(
    item: dict[str, Any], selector_key: str
) -> dict[str, Any]:
    nested = None
    for key in _NESTED_ARG_KEYS:
        value = item.get(key)
        if isinstance(value, dict):
            nested = value
            break
    if nested is not None:
        return dict(nested)

    arguments = {
        key: value
        for key, value in item.items()
        if key not in _NESTED_ARG_KEYS and key != "function"
    }
    arguments.pop("tool", None)
    arguments.pop("tool_name", None)
    if selector_key in arguments:
        arguments.pop(selector_key, None)
    return arguments


def _normalise_arguments(
    arguments: dict[str, Any], spec: Any
) -> dict[str, Any]:
    parameters = spec.parameters if isinstance(spec.parameters, dict) else {}
    properties = parameters.get("properties")
    if not isinstance(properties, dict) or not properties:
        return arguments
    cleaned = dict(arguments)

    if "action" in properties and "action" not in cleaned:
        for source in ("command", "operation", "op", "value", "playback_action"):
            value = cleaned.get(source)
            if isinstance(value, (str, int, float, bool)):
                cleaned["action"] = value
                if source not in properties:
                    cleaned.pop(source, None)
                break

    if "level" in properties and "level" not in cleaned:
        for source in ("value", "percent", "percentage", "amount", "to", "target"):
            if source in cleaned:
                cleaned["level"] = cleaned.pop(source)
                break

    if "delta" in properties and "delta" not in cleaned:
        for source in ("change", "adjust", "by"):
            if source in cleaned:
                cleaned["delta"] = cleaned.pop(source)
                break

    for source, targets in _NESTED_ARG_ALIASES.items():
        if source not in cleaned:
            continue
        for target in targets:
            if target in properties and target not in cleaned:
                cleaned[target] = cleaned.pop(source)
                break

    if parameters.get("additionalProperties") is not True:
        cleaned = {
            key: value for key, value in cleaned.items() if key in properties
        }
    return cleaned
