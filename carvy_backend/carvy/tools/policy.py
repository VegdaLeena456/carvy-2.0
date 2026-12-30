"""Deterministic policy for tool calls that can change user data.

The registry always gates specs explicitly marked ``requires_approval``. This
name-based policy is the defense-in-depth fallback: even if an adapter forgets
to mark a tool, a tool whose name implies mutation still needs approval.
"""

from __future__ import annotations

# Substrings that usually mean a tool changes state. Keep this list about
# verbs, not domains, so it covers browser, GitHub, Notion, and future MCPs.
_MUTATING_HINTS = (
    "click",
    "type",
    "press",
    "submit",
    "fill",
    "select",
    "drag",
    "drop",
    "upload",
    "delete",
    "remove",
    "create",
    "update",
    "append",
    "replace",
    "patch",
    "post",
    "put",
    "send",
    "publish",
    "share",
    "invite",
    "archive",
    "trash",
    "move",
    "copy",
    "clipboard",
    "merge",
    "push",
    "fork",
    "close",
    "evaluate",
    "handle_dialog",
    "purchase",
    "withdraw",
    "transfer",
    "pay",
    "book",
    "reserve",
)

# Notion exposes reads as HTTP POST/GET endpoints with prefixes that would
# otherwise trip the mutation verbs (for example API-post-search).
# Read-only prefixes are exempt from mutation hints. Desktop controls in the
# allowlist below are reversible low-risk actions; external confirmation is
# still used for locks, power changes, file writes, and routine execution.
_READ_ONLY_PREFIXES = (
    "api_retrieve",
    "api_get",
    "api_query",
    "api_post_search",
)

_SAFE_COMPUTER_TOOLS = {
    "computer_close_app",
    "computer_set_volume",
    "computer_media_control",
    "computer_set_brightness",
    "computer_set_night_light",
    "computer_set_dark_mode",
    "computer_schedule_reminder",
    "computer_list_reminders",
    "computer_file_read",
}

_EXPLICIT_DESTRUCTIVE_COMPUTER_TOOLS = {
    "computer_lock",
    "computer_power",
    "computer_run_routine",
    "computer_file_write",
}


def is_destructive_tool(name: str) -> bool:
    """Return True when a tool name implies a state-changing action."""
    if not isinstance(name, str) or not name:
        return False

    lowered = name.strip().lower().replace("-", "_")
    if lowered.startswith(_READ_ONLY_PREFIXES) or lowered in _SAFE_COMPUTER_TOOLS:
        return False
    if lowered in _EXPLICIT_DESTRUCTIVE_COMPUTER_TOOLS:
        return True
    if lowered == "computer_move_mouse":
        return False
    verb_surface = (
        lowered[len("computer_") :] if lowered.startswith("computer_") else lowered
    )
    return any(hint in verb_surface for hint in _MUTATING_HINTS)
