"""Validated value helpers for personality configuration."""

from __future__ import annotations

from typing import Any


def text(value: Any, default: str, max_chars: int = 200) -> str:
    """Return a trimmed non-empty string, or ``default``."""
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned:
            return cleaned[:max_chars]
    return default


def choice(value: Any, default: str, allowed: set[str]) -> str:
    """Return a lowercase value from ``allowed``, or ``default``."""
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned in allowed:
            return cleaned
    return default


def percent(value: Any, default: str) -> str:
    """Validate an edge-tts percentage such as ``+10%`` or ``-5%``."""
    return _signed_unit(value, default, "%")


def hertz(value: Any, default: str) -> str:
    """Validate an edge-tts pitch such as ``+5Hz`` or ``-10Hz``."""
    return _signed_unit(value, default, "Hz")


def bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _signed_unit(value: Any, default: str, unit: str) -> str:
    if not isinstance(value, str):
        return default
    cleaned = value.strip().replace(" ", "")
    if not cleaned:
        return default
    if cleaned[0] not in "+-":
        cleaned = "+" + cleaned
    if not cleaned.endswith(unit):
        return default
    digits = cleaned[1 : -len(unit)]
    if not digits.isdigit() or not 1 <= len(digits) <= 3:
        return default
    return cleaned
