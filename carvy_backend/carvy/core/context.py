"""Assemble and bound extra prompt context."""

from __future__ import annotations

from datetime import datetime
import platform

DEFAULT_CONTEXT_MAX_CHARS = 20000
TRUNCATION_MARKER = "\n... [context truncated to fit prompt budget] ..."


def current_time_context(now: datetime | None = None) -> str:
    """Return a short trusted block with the user's current local date/time."""
    current = now or datetime.now().astimezone()
    if current.tzinfo is None:
        current = current.astimezone()
    offset = current.strftime("%z")
    if offset:
        offset = f"UTC{offset[:3]}:{offset[3:]}"
    zone = current.tzname() or offset
    zone_label = f"{zone} ({offset})" if offset and offset not in zone else zone
    return (
        "[CURRENT DATE & TIME]\n"
        f"Local date and time: {current.strftime('%A, %d %B %Y, %H:%M')} "
        f"{zone_label}.\n"
        "Use this when the user asks about today's date, the day, or the time; "
        "never guess the current time."
    )


def runtime_context(system_name: str | None = None) -> str:
    """Return short trusted environment details for desktop actions."""
    raw = (system_name or platform.system() or "Unknown").strip()
    label = {"Windows": "Windows", "Darwin": "macOS", "Linux": "Linux"}.get(
        raw, raw or "Unknown"
    )
    return (
        "[RUNTIME ENVIRONMENT]\n"
        f"Operating system: {label}.\n"
        "Desktop and system tools act on this machine. Do not ask the user which "
        "operating system they use; use the enabled tools directly."
    )


def build_context(
    *parts: str | None,
    max_chars: int = DEFAULT_CONTEXT_MAX_CHARS,
) -> str | None:
    """Join non-empty context parts, de-duplicate, and cap the total size.

    Earlier parts have priority. This keeps trusted skill instructions ahead of
    untrusted desktop context when the budget is tight.
    """
    if max_chars <= 0:
        return None

    cleaned: list[str] = []
    seen: set[str] = set()
    for part in parts:
        text = (part or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        cleaned.append(text)

    if not cleaned:
        return None

    remaining = max_chars
    output: list[str] = []
    for part in cleaned:
        separator = 2 if output else 0
        available = remaining - separator
        if available <= 0:
            break
        if len(part) <= available:
            output.append(part)
            remaining -= len(part) + separator
            continue

        if available <= len(TRUNCATION_MARKER):
            output.append(part[:available])
        else:
            cut = available - len(TRUNCATION_MARKER)
            output.append(part[:cut].rstrip() + TRUNCATION_MARKER)
        remaining = 0
        break

    result = "\n\n".join(output)
    if len(result) > max_chars:
        result = result[:max_chars].rstrip()
    return result or None
