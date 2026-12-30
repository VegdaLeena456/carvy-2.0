"""Tool schemas and adapters for the Carvy Chrome extension."""

from __future__ import annotations

import json
from typing import Any

from browser_extension import extension_manager

from .base import EXTENSION_ERROR_HINT, ToolSpec
from .policy import is_destructive_tool

# Tools served by the Carvy Chrome extension. These act on the user's real,
# already-signed-in Chrome window (as opposed to the Playwright MCP browser,
# which runs in a separate profile).
EXTENSION_TOOL_SPECS = [
    (
        "chrome_get_active_tab",
        "Return the user's currently active Chrome tab (id, title, url). Call this "
        "first when the user says 'this page', 'current tab', or 'my Chrome'.",
        {"type": "object", "properties": {}},
    ),
    (
        "chrome_list_tabs",
        "List the open tabs in the user's Chrome (id, title, url, active).",
        {"type": "object", "properties": {}},
    ),
    (
        "chrome_switch_tab",
        "Switch to one of the user's Chrome tabs by its id.",
        {
            "type": "object",
            "properties": {
                "tab_id": {"type": "integer", "description": "Id from chrome_list_tabs."}
            },
            "required": ["tab_id"],
        },
    ),
    (
        "chrome_open_url",
        "Open a URL in the user's active Chrome tab (default). Pass new_tab=true "
        "only when the user asks for a new tab.",
        {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "new_tab": {
                    "type": "boolean",
                    "description": "Open in a new tab (default false: reuse current tab).",
                },
            },
            "required": ["url"],
        },
    ),
    (
        "chrome_search_web",
        "Run a Google search in the user's active Chrome tab (default). Pass "
        "new_tab=true only when the user asks for a new tab.",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "new_tab": {
                    "type": "boolean",
                    "description": "Default false: reuse current tab.",
                },
            },
            "required": ["query"],
        },
    ),
    (
        "chrome_youtube_search_and_play",
        "Search YouTube in the user's active Chrome tab. Returns a ranked list "
        "of candidates with available quality signals. Only set play=true when "
        "the user asks to play/watch a video; search-only requests use "
        "play=false and must not auto-play.",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "play": {
                    "type": "boolean",
                    "description": "Select the top-ranked candidate, open it, and start playback (default false; set true only when the user asks to play or watch).",
                },
            },
            "required": ["query"],
        },
    ),
    (
        "chrome_read_page",
        "Read the visible text, title and URL of the user's current Chrome tab. "
        "Use this to summarize or answer questions about the page the user is "
        "looking at.",
        {
            "type": "object",
            "properties": {
                "max_chars": {
                    "type": "integer",
                    "description": "Max characters of visible text (default 12000).",
                }
            },
        },
    ),
    (
        "chrome_inspect_form_fields",
        "List visible form fields (inputs, textareas, selects, contenteditable "
        "editors, buttons) on the user's current Chrome tab with labels and CSS "
        "selectors. Call before filling any form.",
        {
            "type": "object",
            "properties": {
                "max_fields": {
                    "type": "integer",
                    "description": "Maximum fields to return (default 40).",
                }
            },
        },
    ),
    (
        "chrome_fill_form",
        "Fill one or more fields in the current Chrome tab from the user's "
        "request or saved profile. This NEVER submits the form. Requires approval; "
        "to submit afterward, call the appropriate click or press-key tool and "
        "let Carvy's runtime approval gate ask the user.",
        {
            "type": "object",
            "properties": {
                "fields": {
                    "type": "array",
                    "description": "Fields to fill by selector, label, or name.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "selector": {"type": "string"},
                            "label": {"type": "string"},
                            "name": {"type": "string"},
                            "value": {"type": "string"},
                            "clear": {"type": "boolean"},
                        },
                        "required": ["value"],
                    },
                },
                "selector": {"type": "string"},
                "value": {"type": "string"},
            },
        },
    ),
    (
        "chrome_extract_links",
        "List the visible links (text and href) on the current Chrome tab.",
        {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Default 30."}
            },
        },
    ),
    (
        "chrome_click",
        "Click an element in the current Chrome tab by CSS selector or by its "
        "visible text.",
        {
            "type": "object",
            "properties": {
                "selector": {"type": "string", "description": "CSS selector (optional)."},
                "text": {
                    "type": "string",
                    "description": "Visible link/button text to click (optional).",
                },
                "index": {
                    "type": "integer",
                    "description": "Which match to click when several match (default 0).",
                },
            },
        },
    ),
    (
        "chrome_type",
        "Focus an input in the current Chrome tab and type text. Optionally submit "
        "the form (Enter or submit button).",
        {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "selector": {
                    "type": "string",
                    "description": "CSS selector for the input (optional; first visible input is used).",
                },
                "submit": {"type": "boolean", "description": "Submit after typing."},
                "clear": {
                    "type": "boolean",
                    "description": "Clear the field first (default true).",
                },
            },
            "required": ["text"],
        },
    ),
    (
        "chrome_press_key",
        "Press a keyboard key in the current Chrome tab (e.g. Enter, Escape, Tab, "
        "ArrowDown, Backspace).",
        {
            "type": "object",
            "properties": {"key": {"type": "string"}},
            "required": ["key"],
        },
    ),
    (
        "chrome_control_video",
        "Control playback of the video or audio on the user's current Chrome tab. "
        "Use this to pause, play, resume, toggle, stop, mute, unmute, seek, or "
        "toggle fullscreen instead of saying you cannot control video playback. "
        "Returns the observed player state.",
        {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "play",
                        "pause",
                        "toggle",
                        "stop",
                        "mute",
                        "unmute",
                        "seek",
                        "fullscreen",
                    ],
                    "description": "Playback action to perform (default toggle).",
                },
                "seconds": {
                    "type": "number",
                    "description": "Target time in seconds when action is seek.",
                },
            },
        },
    ),
    (
        "chrome_scroll",
        "Scroll the current Chrome tab.",
        {
            "type": "object",
            "properties": {
                "direction": {
                    "type": "string",
                    "enum": ["up", "down", "top", "bottom"],
                },
                "amount": {
                    "type": "integer",
                    "description": "Number of screens to scroll (default 1).",
                },
            },
        },
    ),
    (
        "chrome_go_back",
        "Navigate back in the current Chrome tab's history.",
        {"type": "object", "properties": {}},
    ),
    (
        "chrome_close_tab",
        "Close a tab in the user's Chrome. ONLY use when the user explicitly asks "
        "to close a tab; defaults to the active tab.",
        {
            "type": "object",
            "properties": {
                "tab_id": {
                    "type": "integer",
                    "description": "Tab id to close (defaults to the active tab).",
                }
            },
        },
    ),
]

EXTENSION_ACTIONS = {
    "chrome_get_active_tab": "get_active_tab",
    "chrome_list_tabs": "list_tabs",
    "chrome_switch_tab": "switch_tab",
    "chrome_open_url": "open_url",
    "chrome_search_web": "search_web",
    "chrome_youtube_search_and_play": "youtube_search_and_play",
    "chrome_read_page": "read_page",
    "chrome_inspect_form_fields": "inspect_form_fields",
    "chrome_fill_form": "fill_form",
    "chrome_extract_links": "extract_links",
    "chrome_click": "click",
    "chrome_type": "type",
    "chrome_press_key": "press_key",
    "chrome_control_video": "control_video",
    "chrome_scroll": "scroll",
    "chrome_go_back": "go_back",
    "chrome_close_tab": "close_tab",
}


async def call_extension_tool(
    tool_name: str, arguments: dict[str, Any], manager=None
) -> str:
    manager = manager or extension_manager
    action = EXTENSION_ACTIONS[tool_name]
    result = await manager.command(action, arguments)
    if isinstance(result, str):
        try:
            parsed = json.loads(result)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, dict) and parsed.get("ok") is False:
            raise RuntimeError(
                str(parsed.get("error") or f"{tool_name} failed in the browser.")
            )
        return result
    if isinstance(result, dict) and result.get("ok") is False:
        raise RuntimeError(
            str(result.get("error") or f"{tool_name} failed in the browser.")
        )
    return json.dumps(result, ensure_ascii=False, indent=1)


def extension_tool_specs(manager=None) -> list[ToolSpec]:
    specs: list[ToolSpec] = []
    for name, description, parameters in EXTENSION_TOOL_SPECS:
        async def handler(arguments, _name=name):
            return await call_extension_tool(_name, arguments, manager)

        specs.append(
            ToolSpec(
                name=name,
                description=description,
                parameters=parameters,
                handler=handler,
                source="chrome_extension",
                error_hint=EXTENSION_ERROR_HINT,
                requires_approval=is_destructive_tool(name),
            )
        )
    return specs
