"""Permission-gated Windows computer-control tools.

The tools are only registered when the user explicitly enables the
``computerControl`` permission in Settings. State-changing mouse/keyboard
actions are marked for approval by the tool policy. Carvy uses its own virtual
cursor coordinates and window-message clicks/scrolls so the user's physical
mouse is never moved. A shared emergency-stop event halts running actions.
"""

from __future__ import annotations

import asyncio
import ctypes
import inspect
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import webbrowser
from ctypes import wintypes
from datetime import datetime
from typing import Any, Awaitable, Callable

from .base import ToolSpec
from .policy import is_destructive_tool

COMPUTER_TOOL_NAMES = (
    "computer_list_windows",
    "computer_open_app",
    "computer_open_path",
    "computer_focus_window",
    "computer_move_mouse",
    "computer_click",
    "computer_drag",
    "computer_draw",
    "computer_type",
    "computer_press_hotkey",
    "computer_scroll",
    "computer_screenshot",
    "computer_clipboard",
    "computer_set_volume",
    "computer_media_control",
    "computer_set_brightness",
    "computer_set_night_light",
    "computer_set_dark_mode",
    "computer_close_app",
    "computer_lock",
    "computer_power",
    "computer_file_read",
    "computer_file_write",
    "computer_schedule_reminder",
    "computer_list_reminders",
    "computer_run_routine",
)

# Tools whose behaviour is inherently sensitive even when their name does not
# contain a mutation verb.
_EXPLICIT_APPROVAL = {
    "computer_clipboard",
    "computer_lock",
    "computer_power",
    "computer_file_write",
    "computer_run_routine",
}

_TOOL_PERMISSION_GROUPS = {
    "systemControls": {
        "computer_set_volume",
        "computer_media_control",
        "computer_set_brightness",
        "computer_set_night_light",
        "computer_set_dark_mode",
    },
    "appControls": {"computer_open_app", "computer_close_app", "computer_draw"},
    "powerControls": {"computer_lock", "computer_power"},
    "fileAccess": {"computer_file_read", "computer_file_write"},
    "reminders": {
        "computer_schedule_reminder",
        "computer_list_reminders",
        "computer_run_routine",
    },
}

_NIGHT_LIGHT_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\CloudStore\Store\DefaultAccount"
    r"\Current\default$windows.data.bluelightreduction.bluelightreductionstate"
    r"\windows.data.bluelightreduction.bluelightreductionstate"
)
_NIGHT_LIGHT_HEADER = bytes.fromhex("43420100")
_NIGHT_LIGHT_MODIFIED_TAG = bytes.fromhex("2A06")
_NIGHT_LIGHT_INNER_TAG = bytes.fromhex("2A2B0E")
_NIGHT_LIGHT_STATE_HEADER = bytes.fromhex("43420100")
_NIGHT_LIGHT_ACTIVE = bytes.fromhex("1000")
_NIGHT_LIGHT_MANUAL = bytes.fromhex("D00A02")
_NIGHT_LIGHT_TRANSITION_TAG = bytes.fromhex("C614")

_MAX_FILE_READ_BYTES = 200_000
_MAX_FILE_WRITE_CHARS = 200_000
_MAX_FILE_LIST_ENTRIES = 200

_PROTECTED_PROCESSES = {
    "system",
    "system idle process",
    "registry",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "winlogon.exe",
    "services.exe",
    "lsass.exe",
    "lsaiso.exe",
    "fontdrvhost.exe",
    "dwm.exe",
    "memory compression",
    "securityhealthservice.exe",
    "explorer.exe",
}

_APP_PROCESS_ALIASES = {
    "browser": ("chrome.exe",),
    "web browser": ("chrome.exe",),
    "chrome": ("chrome.exe",),
    "google chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "microsoft edge": ("msedge.exe",),
    "firefox": ("firefox.exe",),
    "mozilla firefox": ("firefox.exe",),
    "brave": ("brave.exe",),
    "brave browser": ("brave.exe",),
    "opera": ("opera.exe",),
    "arc": ("arc.exe",),
    "spotify": ("spotify.exe",),
    "vscode": ("code.exe",),
    "vs code": ("code.exe",),
    "visual studio code": ("code.exe",),
    "cursor": ("cursor.exe",),
    "slack": ("slack.exe",),
    "teams": ("ms-teams.exe", "teams.exe"),
    "microsoft teams": ("ms-teams.exe", "teams.exe"),
    "zoom": ("zoom.exe",),
    "steam": ("steam.exe",),
    "vlc": ("vlc.exe",),
    "vlc media player": ("vlc.exe",),
    "discord": ("discord.exe",),
    "telegram": ("telegram.exe",),
    "whatsapp": ("whatsapp.exe",),
    "word": ("winword.exe",),
    "microsoft word": ("winword.exe",),
    "excel": ("excel.exe",),
    "microsoft excel": ("excel.exe",),
    "powerpoint": ("powerpnt.exe",),
    "microsoft powerpoint": ("powerpnt.exe",),
    "outlook": ("outlook.exe",),
    "microsoft outlook": ("outlook.exe",),
    "notepad": ("notepad.exe",),
    "calculator": ("calculatorapp.exe", "calc.exe"),
    "calc": ("calculatorapp.exe", "calc.exe"),
    "paint": ("mspaint.exe",),
    "ms paint": ("mspaint.exe",),
    "microsoft paint": ("mspaint.exe",),
    "mspaint": ("mspaint.exe",),
    "task manager": ("taskmgr.exe",),
    "taskmgr": ("taskmgr.exe",),
    "file explorer": ("explorer.exe",),
    "explorer": ("explorer.exe",),
    "control panel": ("control.exe",),
    "wordpad": ("wordpad.exe", "write.exe"),
    "snipping tool": ("snippingtool.exe",),
    "terminal": ("windowsterminal.exe", "wt.exe"),
    "windows terminal": ("windowsterminal.exe", "wt.exe"),
    "command prompt": ("cmd.exe",),
    "cmd": ("cmd.exe",),
    "powershell": ("powershell.exe", "pwsh.exe"),
}

_KEY_ALIASES = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "shift": "shift",
    "win": "win",
    "windows": "win",
    "meta": "win",
    "enter": "enter",
    "return": "enter",
    "esc": "esc",
    "escape": "esc",
    "tab": "tab",
    "space": "space",
    "backspace": "backspace",
    "delete": "delete",
    "del": "delete",
    "insert": "insert",
    "home": "home",
    "end": "end",
    "pageup": "pageup",
    "pagedown": "pagedown",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "printscreen": "printscreen",
}

_VK = {
    "ctrl": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "enter": 0x0D,
    "esc": 0x1B,
    "tab": 0x09,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "printscreen": 0x2C,
}

_EXTENDED_KEYS = {
    "delete",
    "insert",
    "home",
    "end",
    "pageup",
    "pagedown",
    "up",
    "down",
    "left",
    "right",
    "printscreen",
}

_MOUSE_BUTTONS = {
    "left": (0x0002, 0x0004, 0x0201, 0x0202, 0x0001),
    "right": (0x0008, 0x0010, 0x0204, 0x0205, 0x0002),
    "middle": (0x0020, 0x0040, 0x0207, 0x0208, 0x0010),
}

_CURSOR_VISIBLE_ACTIONS = {
    "computer_open_app",
    "computer_open_path",
    "computer_move_mouse",
    "computer_click",
    "computer_drag",
    "computer_scroll",
    "computer_type",
    "computer_press_hotkey",
    "computer_focus_window",
}

_APP_ALIASES = {
    "paint": ("mspaint.exe", "mspaint"),
    "mspaint": ("mspaint.exe", "mspaint"),
    "ms paint": ("mspaint.exe", "mspaint"),
    "microsoft paint": ("mspaint.exe", "mspaint"),
    "notepad": ("notepad.exe", "notepad"),
    "calculator": ("calc.exe", "calc", "calculatorapp.exe"),
    "calc": ("calc.exe", "calc", "calculatorapp.exe"),
    "command prompt": ("cmd.exe", "cmd"),
    "cmd": ("cmd.exe", "cmd"),
    "powershell": ("powershell.exe", "powershell"),
    "file explorer": ("explorer.exe", "explorer"),
    "explorer": ("explorer.exe", "explorer"),
    "task manager": ("taskmgr.exe", "taskmgr"),
    "control panel": ("control.exe", "control"),
    "wordpad": ("wordpad.exe", "write.exe", "write"),
    "snipping tool": ("SnippingTool.exe", "snippingtool.exe", "snippingtool"),
    "browser": ("chrome.exe",),
    "web browser": ("chrome.exe",),
    "chrome": ("chrome.exe",),
    "google chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "microsoft edge": ("msedge.exe",),
    "firefox": ("firefox.exe",),
    "mozilla firefox": ("firefox.exe",),
    "brave": ("brave.exe",),
    "brave browser": ("brave.exe",),
    "opera": ("opera.exe",),
    "spotify": ("Spotify.exe", "spotify"),
    "vscode": ("Code.exe", "code"),
    "vs code": ("Code.exe", "code"),
    "visual studio code": ("Code.exe", "code"),
    "cursor": ("Cursor.exe", "cursor"),
    "slack": ("slack.exe",),
    "teams": ("ms-teams.exe", "Teams.exe"),
    "microsoft teams": ("ms-teams.exe", "Teams.exe"),
    "zoom": ("Zoom.exe", "zoom"),
    "steam": ("steam.exe",),
    "vlc": ("vlc.exe",),
    "vlc media player": ("vlc.exe",),
    "discord": ("Discord.exe", "discord"),
    "telegram": ("Telegram.exe", "telegram"),
    "whatsapp": ("WhatsApp.exe", "whatsapp"),
    "word": ("WINWORD.EXE", "winword"),
    "microsoft word": ("WINWORD.EXE", "winword"),
    "excel": ("EXCEL.EXE", "excel"),
    "microsoft excel": ("EXCEL.EXE", "excel"),
    "powerpoint": ("POWERPNT.EXE", "powerpnt"),
    "microsoft powerpoint": ("POWERPNT.EXE", "powerpnt"),
    "outlook": ("OUTLOOK.EXE", "outlook"),
    "microsoft outlook": ("OUTLOOK.EXE", "outlook"),
    "terminal": ("wt.exe", "windowsterminal.exe"),
    "windows terminal": ("wt.exe", "windowsterminal.exe"),
}

_stop_event = threading.Event()
_cursor_lock = threading.Lock()
_virtual_cursor: dict[str, int | None] = {"x": None, "y": None}


class ComputerControlError(RuntimeError):
    pass


class ComputerControlStopped(ComputerControlError):
    pass


def request_computer_stop() -> dict[str, Any]:
    """Emergency stop: interrupt the current and all following desktop actions."""
    _stop_event.set()
    return {"stopped": True, "cursorVisible": False}


def reset_computer_stop() -> None:
    """Clear the emergency stop at the start of a new user request."""
    _stop_event.clear()


def computer_stop_requested() -> bool:
    return _stop_event.is_set()


def _check_stop() -> None:
    if _stop_event.is_set():
        raise ComputerControlStopped(
            "Computer control was stopped by the user. No further desktop actions were performed."
        )


def _require_windows() -> None:
    if os.name != "nt":
        raise ComputerControlError("Computer control is only supported on Windows.")


def _user32():
    _require_windows()
    return ctypes.windll.user32


def _virtual_screen_bounds() -> tuple[int, int, int, int]:
    user32 = _user32()
    left = int(user32.GetSystemMetrics(76) or 0)
    top = int(user32.GetSystemMetrics(77) or 0)
    width = int(user32.GetSystemMetrics(78) or 0)
    height = int(user32.GetSystemMetrics(79) or 0)
    if width <= 0 or height <= 0:
        left = 0
        top = 0
        width = int(user32.GetSystemMetrics(0) or 0)
        height = int(user32.GetSystemMetrics(1) or 0)
    return left, top, max(1, width), max(1, height)


def _screen_size() -> tuple[int, int]:
    _left, _top, width, height = _virtual_screen_bounds()
    return width, height


def _clamp_point(x: int, y: int) -> tuple[int, int]:
    left, top, width, height = _virtual_screen_bounds()
    return (
        max(left, min(int(x), left + width - 1)),
        max(top, min(int(y), top + height - 1)),
    )


def get_virtual_cursor() -> dict[str, int]:
    """Return Carvy's own cursor position (never the user's physical cursor)."""
    with _cursor_lock:
        x, y = _virtual_cursor.get("x"), _virtual_cursor.get("y")
    if x is None or y is None:
        left, top, width, height = _virtual_screen_bounds()
        x, y = left + width // 2, top + height // 2
    return {"x": int(x), "y": int(y)}


def _set_virtual_cursor(x: int, y: int) -> tuple[int, int]:
    clamped = _clamp_point(x, y)
    with _cursor_lock:
        _virtual_cursor["x"], _virtual_cursor["y"] = clamped
    return clamped


def _cursor_point(x: int | None = None, y: int | None = None) -> tuple[int, int]:
    if x is not None and y is not None:
        return _set_virtual_cursor(x, y)
    cursor = get_virtual_cursor()
    return cursor["x"], cursor["y"]


def _window_at(x: int, y: int) -> int:
    import win32gui

    point = wintypes.POINT(int(x), int(y))
    handle = int(_user32().WindowFromPoint(point) or 0)
    if not handle:
        raise ComputerControlError(
            f"No desktop window found at Carvy cursor position ({x}, {y})."
        )
    try:
        title = win32gui.GetWindowText(handle) or ""
    except Exception:
        title = ""
    return handle


def _key_bit(mask: int, key: str) -> int:
    return 1 << mask if key == "alt" else 0


def _normalise_keys(value: Any) -> list[str]:
    if isinstance(value, str):
        parts = [part.strip() for part in value.replace("+", " ").split() if part.strip()]
    elif isinstance(value, (list, tuple)):
        parts = [str(part).strip() for part in value if str(part).strip()]
    else:
        parts = []
    keys: list[str] = []
    for part in parts:
        lowered = part.lower()
        if lowered in _VK or lowered in _KEY_ALIASES:
            key = _KEY_ALIASES.get(lowered, lowered)
        elif len(part) == 1 and (part.isalnum() or part in "`-=[]\\;',./ "):
            key = lowered
        else:
            raise ComputerControlError(f"Unsupported key: {part!r}")
        if key not in keys:
            keys.append(key)
    if not keys:
        raise ComputerControlError("At least one key is required.")
    return keys


def _virtual_key(key: str) -> int:
    if key in _VK:
        return _VK[key]
    if len(key) == 1:
        code = ord(key.upper())
        if 0x30 <= code <= 0x5A:
            return code
    raise ComputerControlError(f"Unsupported key: {key!r}")


def _clipboard_get() -> str:
    import win32clipboard

    last_error: Exception | None = None
    for _ in range(5):
        try:
            win32clipboard.OpenClipboard()
            try:
                if win32clipboard.IsClipboardFormatAvailable(win32clipboard.CF_UNICODETEXT):
                    return str(win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT) or "")
                return ""
            finally:
                win32clipboard.CloseClipboard()
        except Exception as exc:  # clipboard may be briefly locked by another app
            last_error = exc
            time.sleep(0.05)
    raise ComputerControlError(f"Could not read the clipboard: {last_error}")


def _clipboard_set(text: str) -> None:
    import win32clipboard

    last_error: Exception | None = None
    for _ in range(5):
        try:
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32clipboard.CF_UNICODETEXT, str(text))
                return
            finally:
                win32clipboard.CloseClipboard()
        except Exception as exc:
            last_error = exc
            time.sleep(0.05)
    raise ComputerControlError(f"Could not write the clipboard: {last_error}")


def _screenshot(path: str | None = None) -> str:
    _check_stop()
    target = path or os.path.join(
        tempfile.gettempdir(), f"carvy-screen-{int(time.time() * 1000)}.png"
    )
    target = os.path.abspath(os.path.expanduser(target))
    try:
        from PIL import ImageGrab  # type: ignore

        ImageGrab.grab().save(target)
        return target
    except Exception:
        pass

    script = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "Add-Type -AssemblyName System.Drawing;"
        "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds;"
        "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
        "$g=[System.Drawing.Graphics]::FromImage($bmp);"
        "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size);"
        f"$bmp.Save('{target.replace(chr(39), chr(39) * 2)}');"
        "$g.Dispose();$bmp.Dispose();"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        check=True,
        capture_output=True,
        timeout=20,
    )
    if not os.path.exists(target):
        raise ComputerControlError("Screenshot was not created.")
    return target


def list_windows(limit: int = 40) -> list[dict[str, Any]]:
    import win32gui
    import win32process

    from context_reader import _get_process_name

    windows: list[dict[str, Any]] = []

    def enum_cb(hwnd: int, _extra: Any) -> bool:
        if len(windows) >= max(1, min(int(limit or 40), 200)):
            return False
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = (win32gui.GetWindowText(hwnd) or "").strip()
        if not title:
            return True
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
        except Exception:
            pid = 0
        windows.append(
            {
                "hwnd": int(hwnd),
                "title": title[:300],
                "process": _get_process_name(pid) if pid else "",
                "minimized": bool(win32gui.IsIconic(hwnd)),
                "foreground": int(hwnd) == int(win32gui.GetForegroundWindow() or 0),
            }
        )
        return True

    try:
        win32gui.EnumWindows(enum_cb, None)
    except Exception as exc:
        raise ComputerControlError(f"Could not list windows: {exc}") from exc
    return windows


def _find_window(hwnd: int | None = None, title: str = "") -> int:
    import win32gui

    if hwnd:
        if not win32gui.IsWindow(int(hwnd)):
            raise ComputerControlError(f"Window handle {hwnd} does not exist.")
        return int(hwnd)
    wanted = str(title or "").strip().lower()
    if not wanted:
        raise ComputerControlError("A window title or hwnd is required.")
    exact: list[int] = []
    partial: list[int] = []

    def enum_cb(handle: int, _extra: Any) -> bool:
        if not win32gui.IsWindowVisible(handle):
            return True
        current = (win32gui.GetWindowText(handle) or "").strip().lower()
        if not current:
            return True
        if current == wanted:
            exact.append(handle)
        elif wanted in current:
            partial.append(handle)
        return True

    win32gui.EnumWindows(enum_cb, None)
    matches = exact or partial
    if not matches:
        raise ComputerControlError(f"No visible window matches {title!r}.")
    return matches[0]


def focus_window(hwnd: int | None = None, title: str = "") -> dict[str, Any]:
    import win32con
    import win32gui

    _check_stop()
    handle = _find_window(hwnd, title)
    try:
        if win32gui.IsIconic(handle):
            win32gui.ShowWindow(handle, win32con.SW_RESTORE)
        win32gui.BringWindowToTop(handle)
        win32gui.SetForegroundWindow(handle)
    except Exception:
        try:
            _user32().SetForegroundWindow(handle)
        except Exception as exc:
            raise ComputerControlError(f"Could not focus the window: {exc}") from exc
    return {
        "focused": True,
        "hwnd": handle,
        "title": win32gui.GetWindowText(handle),
    }


def _windows_app_path(name: str) -> str | None:
    try:
        import winreg
    except ImportError:
        return None
    key_path = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{name}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, key_path) as key:
                value, _kind = winreg.QueryValueEx(key, "")
        except OSError:
            continue
        candidate = os.path.expandvars(str(value or "").strip().strip('"'))
        if candidate and os.path.exists(candidate):
            return os.path.abspath(candidate)
    return None


def _resolve_app_executable(name: str) -> str:
    expanded = os.path.expanduser(name.strip().strip('"'))
    if os.path.exists(expanded):
        return os.path.abspath(expanded)
    direct = shutil.which(expanded)
    if direct:
        return direct
    normalized = re.sub(r"\s+", " ", expanded.lower())
    candidates = tuple(_APP_ALIASES.get(normalized, ()))
    for candidate in candidates:
        found = shutil.which(candidate)
        if found:
            return found
    registry_candidates = candidates or (
        expanded,
        expanded if expanded.lower().endswith(".exe") else f"{expanded}.exe",
    )
    for candidate in registry_candidates:
        found = _windows_app_path(candidate)
        if found:
            return found
    return expanded


def open_app(app: str, arguments: list[str] | None = None) -> dict[str, Any]:
    _check_stop()
    name = str(app or "").strip()
    if not name:
        raise ComputerControlError("An app path or name is required.")
    args = [str(item) for item in (arguments or [])]
    executable = _resolve_app_executable(name)
    creation = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        process = subprocess.Popen(
            [executable, *args],
            shell=False,
            creationflags=creation,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise ComputerControlError(f"Could not open app {name!r}: {exc}") from exc
    return {
        "opened": True,
        "pid": process.pid,
        "app": name,
        "executable": executable,
    }


def open_path(path: str) -> dict[str, Any]:
    _check_stop()
    target = str(path or "").strip()
    if not target:
        raise ComputerControlError("A path or URL is required.")
    if target.lower().startswith(("http://", "https://")):
        opened = webbrowser.open(target)
        return {"opened": bool(opened), "url": target}
    expanded = os.path.abspath(os.path.expanduser(target))
    if not os.path.exists(expanded):
        raise ComputerControlError(f"Path does not exist: {expanded}")
    try:
        os.startfile(expanded)  # type: ignore[attr-defined]
    except OSError as exc:
        raise ComputerControlError(f"Could not open {expanded}: {exc}") from exc
    return {"opened": True, "path": expanded}


def move_mouse(x: int, y: int) -> dict[str, Any]:
    """Move Carvy's virtual cursor without touching the user's physical cursor."""
    _check_stop()
    cx, cy = _set_virtual_cursor(x, y)
    return {"moved": True, "x": cx, "y": cy, "virtual": True}


def _post_mouse_message(handle: int, message: int, wparam: int, x: int, y: int) -> None:
    import win32gui

    try:
        client_x, client_y = win32gui.ScreenToClient(handle, (int(x), int(y)))
    except Exception:
        client_x, client_y = int(x), int(y)
    lparam = ((int(client_y) & 0xFFFF) << 16) | (int(client_x) & 0xFFFF)
    win32gui.PostMessage(handle, message, int(wparam), lparam)


def _system_mouse_button_flags(name: str) -> tuple[int, int]:
    if name == "left":
        return 0x0002, 0x0004
    if name == "right":
        return 0x0008, 0x0010
    if name == "middle":
        return 0x0020, 0x0040
    raise ComputerControlError(f"Unsupported mouse button: {name!r}")


def _system_click(x: int, y: int, button: str, count: int) -> None:
    user32 = _user32()
    down_flag, up_flag = _system_mouse_button_flags(button)
    if not user32.SetCursorPos(int(x), int(y)):
        raise ComputerControlError("Windows rejected the system cursor move.")
    time.sleep(0.06)
    for _ in range(count):
        _check_stop()
        user32.mouse_event(down_flag, 0, 0, 0, 0)
        time.sleep(0.04)
        user32.mouse_event(up_flag, 0, 0, 0, 0)
        time.sleep(0.08)


def click(
    x: int | None = None,
    y: int | None = None,
    button: str = "left",
    clicks: int = 1,
    use_system_input: bool = False,
) -> dict[str, Any]:
    """Click at Carvy's cursor, using window messages or system mouse input."""
    _check_stop()
    name = str(button or "left").lower()
    if name not in _MOUSE_BUTTONS:
        raise ComputerControlError(f"Unsupported mouse button: {button!r}")
    _down_flag, _up_flag, down_message, up_message, button_flag = _MOUSE_BUTTONS[name]
    count = max(1, min(int(clicks or 1), 5))
    cursor_x, cursor_y = _cursor_point(x, y)
    anchor_x, anchor_y = cursor_x, cursor_y
    import win32gui

    clicked_title = ""
    if use_system_input:
        _system_click(anchor_x, anchor_y, name, count)
        return {
            "clicked": True,
            "button": name,
            "clicks": count,
            "x": anchor_x,
            "y": anchor_y,
            "virtual": True,
            "method": "system-input",
        }
    for _ in range(count):
        _check_stop()
        cursor_x, cursor_y = _cursor_point(anchor_x, anchor_y)
        handle = _window_at(cursor_x, cursor_y)
        try:
            clicked_title = win32gui.GetWindowText(handle) or ""
        except Exception:
            clicked_title = ""
        _post_mouse_message(handle, 0x0200, 0, cursor_x, cursor_y)
        _post_mouse_message(handle, down_message, button_flag, cursor_x, cursor_y)
        _post_mouse_message(handle, up_message, 0, cursor_x, cursor_y)
        time.sleep(0.05)
    return {
        "clicked": True,
        "button": name,
        "clicks": count,
        "x": cursor_x,
        "y": cursor_y,
        "virtual": True,
        "targetWindow": clicked_title,
        "method": "window-message",
    }


def drag(
    start_x: int,
    start_y: int,
    end_x: int,
    end_y: int,
    button: str = "left",
    steps: int = 24,
    duration_ms: int = 450,
) -> dict[str, Any]:
    """Drag with real system mouse input so canvas apps such as Paint draw."""
    _check_stop()
    name = str(button or "left").lower()
    if name not in _MOUSE_BUTTONS:
        raise ComputerControlError(f"Unsupported mouse button: {button!r}")
    down_flag, up_flag = _system_mouse_button_flags(name)
    total_steps = max(2, min(int(steps or 24), 120))
    duration = max(50, min(int(duration_ms or 450), 3000)) / 1000.0
    sx, sy = _clamp_point(int(start_x), int(start_y))
    ex, ey = _clamp_point(int(end_x), int(end_y))
    user32 = _user32()
    _set_virtual_cursor(sx, sy)
    if not user32.SetCursorPos(sx, sy):
        raise ComputerControlError("Windows rejected the system cursor move.")
    time.sleep(0.06)
    try:
        user32.mouse_event(down_flag, 0, 0, 0, 0)
        time.sleep(0.04)
        for index in range(1, total_steps + 1):
            _check_stop()
            progress = index / total_steps
            x = round(sx + (ex - sx) * progress)
            y = round(sy + (ey - sy) * progress)
            user32.SetCursorPos(int(x), int(y))
            _set_virtual_cursor(int(x), int(y))
            time.sleep(duration / total_steps)
    finally:
        user32.mouse_event(up_flag, 0, 0, 0, 0)
    return {
        "dragged": True,
        "button": name,
        "from": {"x": sx, "y": sy},
        "to": {"x": ex, "y": ey},
        "steps": total_steps,
        "virtual": True,
        "method": "system-input",
    }


_DRAW_COLORS = {
    "black": "#000000",
    "white": "#FFFFFF",
    "red": "#E53935",
    "green": "#2E7D32",
    "blue": "#1E88E5",
    "yellow": "#FDD835",
    "orange": "#FB8C00",
    "purple": "#8E24AA",
    "pink": "#EC407A",
    "gray": "#757575",
    "grey": "#757575",
    "brown": "#6D4C41",
    "cyan": "#00ACC1",
    "aqua": "#00ACC1",
    "magenta": "#D81B60",
    "lime": "#7CB342",
    "navy": "#1A237E",
    "teal": "#00897B",
    "gold": "#FFB300",
    "silver": "#B0BEC5",
    "maroon": "#8E0000",
    "olive": "#827717",
}

_DRAW_SHAPE_ALIASES = {
    "line": "line",
    "straight_line": "line",
    "rectangle": "rectangle",
    "rect": "rectangle",
    "square": "rectangle",
    "box": "rectangle",
    "circle": "circle",
    "oval": "oval",
    "ellipse": "oval",
    "triangle": "triangle",
}


def _ps_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _draw_color_hex(color: Any) -> str:
    raw = str(color or "black").strip()
    lowered = raw.lower().replace(" ", "")
    if lowered in _DRAW_COLORS:
        return _DRAW_COLORS[lowered]
    match = re.fullmatch(r"#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})", raw)
    if match:
        digits = match.group(1)
        if len(digits) == 3:
            digits = "".join(char * 2 for char in digits)
        return "#" + digits.upper()
    raise ComputerControlError(
        "Color must be a common color name or a hex color such as #1E88E5."
    )


def _draw_output_path(
    path: Any, permissions: dict[str, Any] | None
) -> str:
    roots = _normalized_roots(permissions)
    raw = str(path or "").strip().strip('"')
    if raw:
        if "\x00" in raw or "\n" in raw or "\r" in raw:
            raise ComputerControlError("Drawing path contains invalid characters.")
        expanded = os.path.expandvars(os.path.expanduser(raw))
        if not os.path.isabs(expanded):
            if not roots:
                raise ComputerControlError(
                    "No approved file roots exist. Add folders under Allowed file roots in Settings."
                )
            expanded = os.path.join(roots[0], expanded)
        if not os.path.splitext(expanded)[1]:
            expanded += ".png"
        candidate, _roots = _resolve_scoped_path(
            expanded, permissions, allow_root=False
        )
        folder = os.path.dirname(candidate)
        base, extension = os.path.splitext(candidate)
        resolved = candidate
        suffix = 1
        while os.path.exists(resolved):
            resolved = f"{base}-{suffix}{extension}"
            suffix += 1
        return resolved
    if roots:
        folder = os.path.join(roots[0], "Carvy")
    else:
        folder = os.path.join(tempfile.gettempdir(), "Carvy")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return os.path.join(folder, f"carvy-drawing-{stamp}-{int(time.time() * 1000) % 1000:03d}.png")


def draw(
    shape: str = "line",
    color: str = "black",
    size: int = 6,
    width: int = 800,
    height: int = 560,
    path: str | None = None,
    open_in_paint: bool = True,
    *,
    permissions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render a drawing to PNG and optionally open it in Paint."""
    _check_stop()
    _require_windows()
    shape_key = re.sub(r"[\s-]+", "_", str(shape or "line").strip().lower())
    canonical = _DRAW_SHAPE_ALIASES.get(shape_key)
    if canonical is None:
        raise ComputerControlError(
            "Drawing shape must be line, rectangle, circle, oval, or triangle."
        )
    color_hex = _draw_color_hex(color)
    try:
        stroke = max(1, min(int(round(float(size))), 40))
        canvas_w = max(240, min(int(round(float(width))), 3840))
        canvas_h = max(240, min(int(round(float(height))), 2160))
    except (TypeError, ValueError) as exc:
        raise ComputerControlError(
            "Drawing size, width, and height must be numbers."
        ) from exc

    target = _draw_output_path(path, permissions)
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
    except OSError as exc:
        raise ComputerControlError(
            f"Could not create the drawing folder: {exc}"
        ) from exc

    draw_commands: list[str] = []
    if canonical == "line":
        x1, y1 = round(canvas_w * 0.16), round(canvas_h * 0.78)
        x2, y2 = round(canvas_w * 0.84), round(canvas_h * 0.22)
        draw_commands.append(
            f"$g.DrawLine($pen, {x1}, {y1}, {x2}, {y2})"
        )
    elif canonical == "rectangle":
        bx = round(canvas_w * 0.18)
        by = round(canvas_h * 0.22)
        bw = round(canvas_w * 0.64)
        bh = round(canvas_h * 0.56)
        draw_commands.append(
            f"$g.DrawRectangle($pen, {bx}, {by}, {bw}, {bh})"
        )
    elif canonical == "circle":
        diameter = round(min(canvas_w, canvas_h) * 0.64)
        bx = (canvas_w - diameter) // 2
        by = (canvas_h - diameter) // 2
        draw_commands.append(
            f"$g.DrawEllipse($pen, {bx}, {by}, {diameter}, {diameter})"
        )
    elif canonical == "oval":
        bx = round(canvas_w * 0.16)
        by = round(canvas_h * 0.25)
        bw = round(canvas_w * 0.68)
        bh = round(canvas_h * 0.50)
        draw_commands.append(f"$g.DrawEllipse($pen, {bx}, {by}, {bw}, {bh})")
    elif canonical == "triangle":
        points = [
            (round(canvas_w * 0.50), round(canvas_h * 0.16)),
            (round(canvas_w * 0.16), round(canvas_h * 0.82)),
            (round(canvas_w * 0.84), round(canvas_h * 0.82)),
        ]
        point_array = ", ".join(
            f"([System.Drawing.Point]::new({x}, {y}))" for x, y in points
        )
        draw_commands.append(
            f"$points = [System.Drawing.Point[]]@({point_array});"
            "$g.DrawPolygon($pen, $points)"
        )

    script = (
        "$ErrorActionPreference='Stop';"
        "[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false);"
        "Add-Type -AssemblyName System.Drawing;"
        f"$bmp=[System.Drawing.Bitmap]::new({canvas_w},{canvas_h});"
        "$g=[System.Drawing.Graphics]::FromImage($bmp);"
        "$g.SmoothingMode=[System.Drawing.Drawing2D.SmoothingMode]::AntiAlias;"
        "$g.Clear([System.Drawing.Color]::White);"
        f"$color=[System.Drawing.ColorTranslator]::FromHtml({_ps_quote(color_hex)});"
        f"$pen=[System.Drawing.Pen]::new($color,{stroke});"
        + ";".join(draw_commands)
        + ";"
        f"$target={_ps_quote(target)};"
        "$bmp.Save($target,[System.Drawing.Imaging.ImageFormat]::Png);"
        "$info=Get-Item -LiteralPath $target;"
        "[pscustomobject]@{path=$target;width=$bmp.Width;height=$bmp.Height;bytes=$info.Length}"
        "|ConvertTo-Json -Compress;"
        "$pen.Dispose();$g.Dispose();$bmp.Dispose();"
    )
    try:
        result = _run_powershell(script, timeout=30.0)
    except subprocess.TimeoutExpired as exc:
        raise ComputerControlError("Creating the drawing timed out.") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise ComputerControlError(
            "Windows could not create the drawing." + (f" {detail}" if detail else "")
        )
    if not os.path.isfile(target):
        raise ComputerControlError("The drawing file was not created.")
    try:
        info = json.loads((result.stdout or "").strip())
    except (TypeError, ValueError):
        info = {}
    bytes_written = int(info.get("bytes") or os.path.getsize(target))
    if bytes_written <= 0:
        raise ComputerControlError("The drawing file is empty.")

    opened = False
    viewer = ""
    open_error = ""
    if open_in_paint is not False:
        try:
            open_app("Paint", [target])
            opened = True
            viewer = "Paint"
        except Exception as exc:
            open_error = str(exc)
        if not opened:
            try:
                opened_result = open_path(target)
                opened = bool(opened_result.get("opened"))
                viewer = "default image viewer" if opened else ""
            except Exception as exc:
                open_error = str(exc)

    return {
        "drawn": True,
        "shape": canonical,
        "color": color_hex,
        "size": stroke,
        "path": target,
        "width": canvas_w,
        "height": canvas_h,
        "bytes": bytes_written,
        "opened": opened,
        "viewer": viewer,
        "openError": open_error,
    }


def type_text(text: str, interval: float = 0.0) -> dict[str, Any]:
    _check_stop()
    user32 = _user32()
    payload = str(text if text is not None else "")
    if not payload:
        raise ComputerControlError("Text is required.")

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class INPUT(ctypes.Structure):
        class _I(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]

        _anonymous_ = ("i",)
        _fields_ = [("type", wintypes.DWORD), ("i", _I)]

    key_unicode = 0x0004
    key_up = 0x0002
    delay = max(0.0, min(float(interval or 0.0), 0.2))
    for char in payload:
        _check_stop()
        for scan, flags in ((ord(char), key_unicode), (ord(char), key_unicode | key_up)):
            inp = INPUT(type=1, ki=KEYBDINPUT(0, scan, flags, 0, None))
            sent = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
            if not sent:
                raise ComputerControlError("Windows rejected synthetic keyboard input.")
        if delay:
            time.sleep(delay)
    return {"typed": True, "chars": len(payload)}


def press_hotkey(keys: Any, press_enter: bool = False) -> dict[str, Any]:
    _check_stop()
    user32 = _user32()
    sequence = _normalise_keys(keys)
    if press_enter and "enter" not in sequence:
        sequence.append("enter")
    pressed: list[tuple[str, int]] = []
    try:
        for key in sequence:
            vk = _virtual_key(key)
            flags = 0x0001 if key in _EXTENDED_KEYS else 0
            extra = _key_bit(0, key)
            user32.keybd_event(vk, 0, flags | extra, 0)
            pressed.append((key, vk))
            time.sleep(0.02)
    finally:
        for key, vk in reversed(pressed):
            flags = 0x0001 if key in _EXTENDED_KEYS else 0
            extra = _key_bit(0, key)
            user32.keybd_event(vk, 0, flags | extra | 0x0002, 0)
    return {"pressed": sequence}


def scroll(direction: str = "down", amount: int = 3, x: int | None = None, y: int | None = None) -> dict[str, Any]:
    _check_stop()
    name = str(direction or "down").lower()
    if name not in {"up", "down"}:
        raise ComputerControlError("Scroll direction must be 'up' or 'down'.")
    notches = max(1, min(int(amount or 3), 30))
    cursor_x, cursor_y = _cursor_point(x, y)
    handle = _window_at(cursor_x, cursor_y)
    delta = 120 * notches * (1 if name == "up" else -1)
    wparam = ((delta & 0xFFFF) << 16) & 0xFFFFFFFF
    lparam = ((cursor_y & 0xFFFF) << 16) | (cursor_x & 0xFFFF)
    import win32gui

    win32gui.PostMessage(handle, 0x020A, wparam, lparam)
    return {
        "scrolled": True,
        "direction": name,
        "amount": notches,
        "x": cursor_x,
        "y": cursor_y,
        "virtual": True,
    }


def clipboard(action: str = "get", text: str = "") -> dict[str, Any]:
    _check_stop()
    name = str(action or "get").lower()
    if name == "get":
        value = _clipboard_get()
        return {"action": "get", "text": value, "length": len(value)}
    if name == "set":
        _clipboard_set(str(text if text is not None else ""))
        return {"action": "set", "stored": True, "length": len(str(text or ""))}
    raise ComputerControlError("Clipboard action must be 'get' or 'set'.")


def _audio_endpoint():
    from contextlib import contextmanager
    from ctypes import POINTER, cast

    @contextmanager
    def manager():
        _require_windows()
        import comtypes
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        com_initialized = False
        try:
            comtypes.CoInitialize()
            com_initialized = True
        except OSError:
            pass
        try:
            device = AudioUtilities.GetSpeakers()
            if device is None:
                raise ComputerControlError("No Windows audio output device was found.")
            # pycaw >= 0.6 wraps IMMDevice in an AudioDevice and exposes the
            # activated endpoint as ``EndpointVolume``. Older releases returned
            # the raw IMMDevice, so keep the Activate fallback for compatibility.
            endpoint = getattr(device, "EndpointVolume", None)
            if endpoint is None:
                raw_device = getattr(device, "_dev", device)
                interface = raw_device.Activate(
                    IAudioEndpointVolume._iid_, CLSCTX_ALL, None
                )
                endpoint = cast(interface, POINTER(IAudioEndpointVolume))
            yield endpoint
        except ComputerControlError:
            raise
        except Exception as exc:
            raise ComputerControlError(f"Could not access the Windows audio endpoint: {exc}") from exc
        finally:
            if com_initialized:
                try:
                    comtypes.CoUninitialize()
                except Exception:
                    pass

    return manager()


def _volume_state_from_endpoint(endpoint) -> dict[str, Any]:
    level = round(float(endpoint.GetMasterVolumeLevelScalar() or 0.0) * 100)
    muted = bool(endpoint.GetMute())
    return {"volume": max(0, min(level, 100)), "muted": muted}


def get_volume() -> dict[str, Any]:
    _check_stop()
    with _audio_endpoint() as endpoint:
        return _volume_state_from_endpoint(endpoint)


def set_volume(
    level: int | float | None = None,
    muted: bool | None = None,
    delta: int | float | None = None,
    percent: int | float | None = None,
) -> dict[str, Any]:
    _check_stop()
    if level is None and percent is not None:
        level = percent
    if level is None and muted is None and delta is None:
        with _audio_endpoint() as endpoint:
            state = _volume_state_from_endpoint(endpoint)
        state["changed"] = False
        return state
    if muted is not None and not isinstance(muted, bool):
        raise ComputerControlError("muted must be true or false.")
    with _audio_endpoint() as endpoint:
        state = _volume_state_from_endpoint(endpoint)
        current = int(state["volume"])
        if level is not None:
            try:
                current = int(round(float(level)))
            except (TypeError, ValueError) as exc:
                raise ComputerControlError("Volume level must be a number from 0 to 100.") from exc
        elif delta is not None:
            try:
                current = current + int(round(float(delta)))
            except (TypeError, ValueError) as exc:
                raise ComputerControlError("Volume delta must be a number.") from exc
        target = max(0, min(current, 100))
        if level is not None or delta is not None:
            endpoint.SetMasterVolumeLevelScalar(target / 100.0, None)
        if muted is not None:
            endpoint.SetMute(bool(muted), None)
        result = _volume_state_from_endpoint(endpoint)
        result["changed"] = True
        return result


_MEDIA_ACTION_ALIASES = {
    "play": "play",
    "resume": "play",
    "unpause": "play",
    "pause": "pause",
    "toggle": "toggle",
    "play_pause": "toggle",
    "playpause": "toggle",
    "next": "next",
    "next_track": "next",
    "skip": "next",
    "previous": "previous",
    "prev": "previous",
    "previous_track": "previous",
    "stop": "stop",
}

_SMTC_METHODS = {
    "play": "TryPlayAsync",
    "pause": "TryPauseAsync",
    "toggle": "TryTogglePlayPauseAsync",
    "next": "TrySkipNextAsync",
    "previous": "TrySkipPreviousAsync",
    "stop": "TryStopAsync",
}

_SMTC_PRELUDE = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionPlaybackStatus, Windows.Media.Control, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType=WindowsRuntime] | Out-Null
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($op, $type) {
  $task = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op))
  if (-not $task.Wait(5000)) { throw 'Windows media request timed out.' }
  $task.Result
}
$manager = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
function Get-MediaInfo($session) {
  $title = ''
  $artist = ''
  try {
    $props = Await ($session.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
    $title = [string]$props.Title
    $artist = [string]$props.Artist
  } catch {}
  $info = $session.GetPlaybackInfo()
  [pscustomobject]@{
    id = [string]$session.SourceAppUserModelId
    status = [string]$info.PlaybackStatus
    title = $title
    artist = $artist
  }
}
$sessions = @($manager.GetSessions() | Where-Object { $null -ne $_ })
$current = $manager.GetCurrentSession()
"""

_SMTC_STATE_SCRIPT = _SMTC_PRELUDE + r"""
$sessionData = @()
foreach ($session in $sessions) { $sessionData += (Get-MediaInfo $session) }
$currentData = $null
if ($null -ne $current) { $currentData = Get-MediaInfo $current }
[pscustomobject]@{
  sessions = @($sessionData)
  current = $currentData
} | ConvertTo-Json -Compress -Depth 5
"""

_SMTC_CONTROL_SCRIPT = _SMTC_PRELUDE + r"""
$action = '__ACTION__'
$method = '__METHOD__'
$playing = @($sessions | Where-Object {
  [string]$_.GetPlaybackInfo().PlaybackStatus -eq 'Playing'
}) | Select-Object -First 1
$target = $playing
if ($null -eq $target) { $target = $current }
if ($null -eq $target -and $sessions.Count -gt 0) { $target = $sessions[0] }
if ($null -eq $target) {
  [Console]::Error.WriteLine('No active Windows media session was found. Start playback in a media app or browser first.')
  exit 2
}
$before = Get-MediaInfo $target
$accepted = $false
try {
  $accepted = [bool](Await ($target.$method()) ([bool]))
} catch {
  [Console]::Error.WriteLine(('Windows media control failed: ' + $_.Exception.Message))
  exit 3
}
$expected = @()
if ($action -eq 'play') { $expected = @('Playing') }
elseif ($action -eq 'pause') { $expected = @('Paused') }
elseif ($action -eq 'stop') { $expected = @('Stopped') }
elseif ($action -eq 'toggle') {
  if ($before.status -eq 'Playing') { $expected = @('Paused') } else { $expected = @('Playing') }
}
if ($action -eq 'next' -or $action -eq 'previous') {
  Start-Sleep -Milliseconds 350
  $after = Get-MediaInfo $target
  $verified = $accepted
} else {
  $verified = $false
  $deadline = (Get-Date).AddMilliseconds(2800)
  while ($true) {
    $after = Get-MediaInfo $target
    if ($expected -contains $after.status) { $verified = $true; break }
    if ((Get-Date) -ge $deadline) { break }
    Start-Sleep -Milliseconds 150
  }
}
[pscustomobject]@{
  sent = $true
  action = $action
  accepted = $accepted
  verified = $verified
  expected = @($expected)
  before = $before
  after = $after
  target = $after
} | ConvertTo-Json -Compress -Depth 5
"""


def _run_smtc_script(script: str) -> dict[str, Any]:
    _check_stop()
    _require_windows()
    try:
        result = _run_powershell(script)
    except subprocess.TimeoutExpired as exc:
        raise ComputerControlError("Windows media control timed out.") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise ComputerControlError(
            detail or "Windows media control request failed."
        )
    text = (result.stdout or "").strip()
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ComputerControlError(
            "Windows returned an unreadable media state."
        ) from exc
    if not isinstance(data, dict):
        raise ComputerControlError("Windows returned an invalid media state.")
    return data


def get_media_state() -> dict[str, Any]:
    """Return current Windows media sessions and their playback state."""
    data = _run_smtc_script(_SMTC_STATE_SCRIPT)
    current = data.get("current") if isinstance(data.get("current"), dict) else None
    sessions = data.get("sessions")
    if not isinstance(sessions, list):
        sessions = [sessions] if isinstance(sessions, dict) else []
    data["sessions"] = sessions
    data["current"] = current
    return data


def media_control(action: str = "play_pause") -> dict[str, Any]:
    """Control and verify the selected Windows media session via WinRT SMTC."""
    _check_stop()
    raw_key = str(action or "play_pause").strip().lower().replace("-", "_").replace(" ", "_")
    canonical = _MEDIA_ACTION_ALIASES.get(raw_key)
    if canonical is None:
        raise ComputerControlError(
            "Media action must be play, pause, resume, toggle, play_pause, next, previous, or stop."
        )
    script = _SMTC_CONTROL_SCRIPT.replace("__ACTION__", canonical).replace(
        "__METHOD__", _SMTC_METHODS[canonical]
    )
    data = _run_smtc_script(script)
    if not data.get("verified"):
        after = data.get("after") if isinstance(data.get("after"), dict) else {}
        state = after.get("status") or "unknown"
        expected = data.get("expected") or []
        expected_text = ", ".join(str(item) for item in expected) or "the requested state"
        raise ComputerControlError(
            f"Windows media session did not confirm '{canonical}' "
            f"(state {state}; expected {expected_text})."
        )
    data["action"] = canonical
    data["verified"] = True
    return data


def _run_powershell(script: str, timeout: float = 20.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def get_brightness() -> dict[str, Any]:
    _check_stop()
    _require_windows()
    script = (
        "$ErrorActionPreference='Stop';"
        "$b=Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness "
        "-ErrorAction SilentlyContinue | Select-Object -First 1;"
        "if ($null -eq $b) { [Console]::Error.WriteLine('No WMI brightness controller'); exit 2 };"
        "[Console]::Out.Write($b.CurrentBrightness)"
    )
    try:
        result = _run_powershell(script)
    except subprocess.TimeoutExpired as exc:
        raise ComputerControlError("Reading screen brightness timed out.") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise ComputerControlError(
            "This display does not expose Windows WMI brightness control."
            + (f" {detail}" if detail else "")
        )
    text = (result.stdout or "").strip()
    try:
        level = max(0, min(int(float(text)), 100))
    except (TypeError, ValueError) as exc:
        raise ComputerControlError("Windows returned an unreadable brightness value.") from exc
    return {"brightness": level}


def set_brightness(
    level: int | float | None = None,
    delta: int | float | None = None,
    percent: int | float | None = None,
) -> dict[str, Any]:
    _check_stop()
    _require_windows()
    if level is None and percent is not None:
        level = percent
    if level is None and delta is None:
        state = get_brightness()
        state["changed"] = False
        return state
    if level is None:
        try:
            change = int(round(float(delta)))
        except (TypeError, ValueError) as exc:
            raise ComputerControlError("Brightness delta must be a number.") from exc
        value = max(0, min(get_brightness()["brightness"] + change, 100))
    else:
        try:
            value = max(0, min(int(round(float(level))), 100))
        except (TypeError, ValueError) as exc:
            raise ComputerControlError("Brightness must be a number from 0 to 100.") from exc
    script = (
        "$ErrorActionPreference='Stop';"
        "try {"
        "$m=Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods "
        "-ErrorAction Stop | Select-Object -First 1;"
        "if ($null -eq $m) { throw 'No WMI brightness controller' };"
        f"$m | Invoke-CimMethod -MethodName WmiSetBrightness "
        f"-Arguments @{{ Timeout = 1; Brightness = {value} }} | Out-Null;"
        "Start-Sleep -Milliseconds 250;"
        "$b=Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness "
        "-ErrorAction SilentlyContinue | Select-Object -First 1;"
        "if ($null -ne $b) { [Console]::Out.Write($b.CurrentBrightness) }"
        "} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }"
    )
    last_detail = ""
    for attempt in range(2):
        try:
            result = _run_powershell(script, timeout=25.0)
        except subprocess.TimeoutExpired as exc:
            last_detail = "timed out"
            if attempt == 0:
                time.sleep(0.4)
                continue
            raise ComputerControlError("Changing screen brightness timed out.") from exc
        if result.returncode == 0:
            actual = value
            output = (result.stdout or "").strip()
            if output:
                try:
                    actual = max(0, min(int(float(output)), 100))
                except (TypeError, ValueError):
                    actual = value
            return {"brightness": actual, "changed": True}
        last_detail = (result.stderr or result.stdout or "").strip()
        if attempt == 0:
            time.sleep(0.4)
    raise ComputerControlError(
        "Could not change screen brightness with Windows WMI."
        + (f" {last_detail}" if last_detail else "")
    )


def _encode_varint(value: int) -> bytes:
    number = int(value)
    if number < 0:
        raise ComputerControlError("Night Light timestamp cannot be negative.")
    output = bytearray()
    while number >= 0x80:
        output.append((number & 0x7F) | 0x80)
        number >>= 7
    output.append(number)
    return bytes(output)


def _decode_varint(data: bytes, offset: int) -> tuple[int, int]:
    value = 0
    shift = 0
    position = offset
    while position < len(data):
        byte = data[position]
        position += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, position
        shift += 7
        if shift > 63:
            break
    raise ComputerControlError("Night Light registry data is malformed.")


def _filetime_from_unix(seconds: float) -> int:
    return max(1, int((float(seconds) + 11644473600.0) * 10_000_000))


def _nightlight_inner(data: bytes) -> tuple[bytes, int, int]:
    index = data.find(_NIGHT_LIGHT_INNER_TAG)
    if index < 0:
        raise ComputerControlError("Night Light registry state is missing its inner payload.")
    length, start = _decode_varint(data, index + len(_NIGHT_LIGHT_INNER_TAG))
    end = start + length
    if length <= 0 or end > len(data):
        raise ComputerControlError("Night Light registry state has an invalid payload length.")
    return data[start:end], index, end


def _nightlight_is_active(data: bytes) -> bool:
    inner, _index, _end = _nightlight_inner(data)
    return inner[4:6] == _NIGHT_LIGHT_ACTIVE


def build_nightlight_state(
    current: bytes | None, active: bool, now_seconds: float | None = None
) -> bytes:
    now = int(now_seconds if now_seconds is not None else time.time())
    modified = now
    last_transition = _filetime_from_unix(now)
    if current:
        try:
            _inner, index, _end = _nightlight_inner(current)
            marker = current.find(_NIGHT_LIGHT_MODIFIED_TAG)
            if 0 <= marker < index:
                previous_modified, _ = _decode_varint(
                    current, marker + len(_NIGHT_LIGHT_MODIFIED_TAG)
                )
                modified = max(modified, previous_modified + 2)
            previous_inner, _inner_index, _end = _nightlight_inner(current)
            transition_index = previous_inner.find(_NIGHT_LIGHT_TRANSITION_TAG)
            if transition_index >= 0:
                previous_transition, _ = _decode_varint(
                    previous_inner,
                    transition_index + len(_NIGHT_LIGHT_TRANSITION_TAG),
                )
                last_transition = max(last_transition, previous_transition + 1_000_000)
        except ComputerControlError:
            pass
    inner = bytearray(_NIGHT_LIGHT_STATE_HEADER)
    if active:
        inner.extend(_NIGHT_LIGHT_ACTIVE)
    inner.extend(_NIGHT_LIGHT_MANUAL)
    inner.extend(_NIGHT_LIGHT_TRANSITION_TAG)
    inner.extend(_encode_varint(last_transition))
    inner.append(0)
    envelope = bytearray(_NIGHT_LIGHT_HEADER)
    envelope.extend(bytes.fromhex("0A020100"))
    envelope.extend(_NIGHT_LIGHT_MODIFIED_TAG)
    envelope.extend(_encode_varint(modified))
    envelope.append(0x2A)
    envelope.extend(_NIGHT_LIGHT_INNER_TAG[1:])
    envelope.extend(_encode_varint(len(inner)))
    envelope.extend(inner)
    envelope.extend(b"\x00\x00\x00")
    return bytes(envelope)


def get_night_light() -> dict[str, Any]:
    _check_stop()
    _require_windows()
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _NIGHT_LIGHT_KEY, 0, winreg.KEY_READ) as key:
            raw, _kind = winreg.QueryValueEx(key, "Data")
    except FileNotFoundError as exc:
        raise ComputerControlError(
            "Windows Night Light registry state was not found on this device."
        ) from exc
    except OSError as exc:
        raise ComputerControlError(f"Could not read Windows Night Light state: {exc}") from exc
    data = bytes(raw)
    return {"enabled": _nightlight_is_active(data)}


def set_night_light(enabled: bool) -> dict[str, Any]:
    _check_stop()
    _require_windows()
    if not isinstance(enabled, bool):
        raise ComputerControlError("Night Light enabled must be true or false.")
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            _NIGHT_LIGHT_KEY,
            0,
            winreg.KEY_READ | winreg.KEY_SET_VALUE,
        ) as key:
            raw, _kind = winreg.QueryValueEx(key, "Data")
            data = bytes(raw)
            was_active = _nightlight_is_active(data)
            updated = build_nightlight_state(data, enabled)
            if updated != data:
                winreg.SetValueEx(key, "Data", 0, winreg.REG_BINARY, updated)
    except FileNotFoundError as exc:
        raise ComputerControlError(
            "Windows Night Light registry state was not found on this device."
        ) from exc
    except OSError as exc:
        raise ComputerControlError(f"Could not update Windows Night Light state: {exc}") from exc
    return {"enabled": enabled, "changed": was_active != enabled, "previous": was_active}


def _broadcast_setting_change(name: str) -> None:
    try:
        user32 = _user32()
        user32.SendMessageTimeoutW(
            0xFFFF,
            0x001A,
            0,
            ctypes.c_wchar_p(name),
            0x0002,
            1000,
            None,
        )
    except Exception:
        pass


def set_dark_mode(enabled: bool) -> dict[str, Any]:
    _check_stop()
    _require_windows()
    if not isinstance(enabled, bool):
        raise ComputerControlError("Dark mode enabled must be true or false.")
    import winreg

    key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    value = 0 if enabled else 1
    previous: dict[str, Any] = {}
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            key_path,
            0,
            winreg.KEY_READ | winreg.KEY_SET_VALUE,
        ) as key:
            for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
                try:
                    old, _kind = winreg.QueryValueEx(key, name)
                    previous[name] = int(old)
                except OSError:
                    previous[name] = None
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
    except OSError as exc:
        raise ComputerControlError(f"Could not update Windows dark mode: {exc}") from exc
    _broadcast_setting_change("ImmersiveColorSet")
    return {
        "darkMode": enabled,
        "appsUseLightTheme": value,
        "systemUsesLightTheme": value,
        "previous": previous,
    }


def _normalise_process_names(app: str) -> list[str]:
    raw = str(app or "").strip().strip('"')
    if not raw:
        raise ComputerControlError("An app name is required.")
    base = os.path.basename(raw.replace("/", "\\")).lower()
    normalized = re.sub(r"\s+", " ", raw.lower())
    names: list[str] = []
    for candidate in _APP_PROCESS_ALIASES.get(normalized, ()) or _APP_PROCESS_ALIASES.get(base, ()):
        if candidate.lower() not in names:
            names.append(candidate.lower())
    if not names:
        names.append(base if base.endswith(".exe") else f"{base}.exe")
    return names


def close_app(app: str, force: bool = False) -> dict[str, Any]:
    _check_stop()
    _require_windows()
    names = _normalise_process_names(app)
    blocked = sorted(set(names) & _PROTECTED_PROCESSES)
    if blocked:
        raise ComputerControlError(
            f"Refusing to close protected Windows process: {blocked[0]}."
        )
    try:
        import psutil
    except ImportError as exc:
        raise ComputerControlError("psutil is required to close applications.") from exc
    current_pid = os.getpid()
    processes = []
    for process in psutil.process_iter(["pid", "name"]):
        try:
            pid = int(process.info.get("pid") or 0)
            name = str(process.info.get("name") or "").lower()
        except Exception:
            continue
        if pid == current_pid or name in _PROTECTED_PROCESSES:
            continue
        if name in names:
            processes.append(process)
    if not processes:
        raise ComputerControlError(f"{app!r} is not running.")
    for process in processes:
        try:
            process.terminate()
        except Exception:
            pass
    _gone, alive = psutil.wait_procs(processes, timeout=1.5)
    forced: list[int] = []
    if force and alive:
        for process in alive:
            try:
                process.kill()
                forced.append(int(process.pid))
            except Exception:
                pass
        _gone, alive = psutil.wait_procs(alive, timeout=1.0)
    remaining = [int(process.pid) for process in alive]
    return {
        "app": app,
        "processes": names,
        "matched": len(processes),
        "closed": len(remaining) == 0,
        "remaining": remaining,
        "forced": forced,
    }


def lock_workstation() -> dict[str, Any]:
    _check_stop()
    user32 = _user32()
    if not user32.LockWorkStation():
        raise ComputerControlError("Windows rejected the lock request.")
    return {"locked": True}


def _enable_shutdown_privilege() -> bool:
    try:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    except Exception:
        return False

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class LUID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]

    class TOKEN_PRIVILEGES(ctypes.Structure):
        _fields_ = [
            ("PrivilegeCount", wintypes.DWORD),
            ("Privileges", LUID_AND_ATTRIBUTES * 1),
        ]

    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.LookupPrivilegeValueW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.POINTER(LUID),
    ]
    advapi32.LookupPrivilegeValueW.restype = wintypes.BOOL
    advapi32.AdjustTokenPrivileges.argtypes = [
        wintypes.HANDLE,
        wintypes.BOOL,
        ctypes.POINTER(TOKEN_PRIVILEGES),
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    advapi32.AdjustTokenPrivileges.restype = wintypes.BOOL

    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(), 0x0020 | 0x0008, ctypes.byref(token)
    ):
        return False
    try:
        luid = LUID()
        if not advapi32.LookupPrivilegeValueW(
            None, "SeShutdownPrivilege", ctypes.byref(luid)
        ):
            return False
        privileges = TOKEN_PRIVILEGES()
        privileges.PrivilegeCount = 1
        privileges.Privileges[0].Luid = luid
        privileges.Privileges[0].Attributes = 0x00000002
        if not advapi32.AdjustTokenPrivileges(
            token, False, ctypes.byref(privileges), 0, None, None
        ):
            return False
        return ctypes.get_last_error() in (0, 1300)
    finally:
        kernel32.CloseHandle(token)


def power_action(action: str) -> dict[str, Any]:
    _check_stop()
    _require_windows()
    key = str(action or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "poweroff": "shutdown",
        "power_off": "shutdown",
        "shut_down": "shutdown",
        "reboot": "restart",
        "suspend": "sleep",
        "hibernation": "hibernate",
    }
    key = aliases.get(key, key)
    if key not in {"sleep", "hibernate", "restart", "shutdown"}:
        raise ComputerControlError(
            "Power action must be sleep, hibernate, restart, or shutdown."
        )
    if key in {"sleep", "hibernate"}:
        try:
            result = ctypes.windll.powrprof.SetSuspendState(
                1 if key == "hibernate" else 0, 0, 0
            )
        except Exception as exc:
            raise ComputerControlError(f"Windows rejected the {key} request: {exc}") from exc
        if not result:
            raise ComputerControlError(f"Windows rejected the {key} request.")
        return {"action": key, "accepted": True}
    _enable_shutdown_privilege()
    flags = 0x00000010 | (0x00000002 if key == "restart" else 0x00000001)
    user32 = _user32()
    try:
        result = user32.ExitWindowsEx(flags, 0)
    except Exception as exc:
        raise ComputerControlError(f"Windows rejected the {key} request: {exc}") from exc
    if not result:
        raise ComputerControlError(
            f"Windows rejected the {key} request. Shutdown rights may be unavailable."
        )
    return {"action": key, "accepted": True}


def _normalized_roots(permissions: dict[str, Any] | None) -> list[str]:
    from context_reader import _normalize_permissions

    normalized = (
        _normalize_permissions(permissions)
        if permissions is not None
        else _normalize_permissions({})
    )
    roots: list[str] = []
    for raw in normalized.get("allowedRoots") or []:
        root = os.path.realpath(os.path.abspath(os.path.expanduser(str(raw))))
        if os.path.isdir(root) and root not in roots:
            roots.append(root)
    return roots


def _resolve_scoped_path(
    path: Any, permissions: dict[str, Any] | None, *, allow_root: bool = True
) -> tuple[str, list[str]]:
    roots = _normalized_roots(permissions)
    if not roots:
        raise ComputerControlError(
            "No approved file roots exist. Add folders under Allowed file roots in Settings."
        )
    raw = str(path or "").strip().strip('"')
    if not raw:
        raise ComputerControlError("A file path is required.")
    if "\x00" in raw:
        raise ComputerControlError("File path contains an invalid character.")
    expanded = os.path.expandvars(os.path.expanduser(raw))
    if not os.path.isabs(expanded):
        expanded = os.path.join(roots[0], expanded)
    candidate = os.path.realpath(os.path.abspath(expanded))
    normalized_candidate = os.path.normcase(candidate)
    for root in roots:
        normalized_root = os.path.normcase(root)
        try:
            if os.path.commonpath([normalized_candidate, normalized_root]) == normalized_root:
                if not allow_root and normalized_candidate == normalized_root:
                    raise ComputerControlError("That operation cannot target an approved root itself.")
                return candidate, roots
        except ValueError:
            continue
    raise ComputerControlError(
        f"Access denied: {raw!r} is outside the approved file roots."
    )


def _path_info(target: str) -> dict[str, Any]:
    entry: dict[str, Any] = {"path": target, "name": os.path.basename(target)}
    try:
        stat = os.lstat(target)
    except OSError as exc:
        raise ComputerControlError(f"Could not inspect {target}: {exc}") from exc
    if os.path.islink(target):
        entry["type"] = "link"
    elif os.path.isdir(target):
        entry["type"] = "directory"
    else:
        entry["type"] = "file"
    entry["size"] = int(stat.st_size)
    entry["modifiedAt"] = int(stat.st_mtime * 1000)
    return entry


def file_read(
    action: str = "read",
    path: str = "",
    *,
    permissions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    _check_stop()
    name = str(action or "read").strip().lower()
    if name not in {"read", "list", "info"}:
        raise ComputerControlError("File read action must be read, list, or info.")
    if not str(path or "").strip() and name == "list":
        roots = _normalized_roots(permissions)
        if not roots:
            raise ComputerControlError(
                "No approved file roots exist. Add folders under Allowed file roots in Settings."
            )
        target = roots[0]
    else:
        target, _roots = _resolve_scoped_path(path, permissions)
    if not os.path.exists(target):
        raise ComputerControlError(f"Path does not exist: {target}")
    if name == "info":
        return _path_info(target)
    if name == "list":
        if not os.path.isdir(target):
            raise ComputerControlError(f"Not a directory: {target}")
        entries: list[dict[str, Any]] = []
        try:
            with os.scandir(target) as iterator:
                raw_entries = sorted(iterator, key=lambda entry: entry.name.casefold())
        except OSError as exc:
            raise ComputerControlError(f"Could not list {target}: {exc}") from exc
        truncated = len(raw_entries) > _MAX_FILE_LIST_ENTRIES
        for entry in raw_entries[:_MAX_FILE_LIST_ENTRIES]:
            item: dict[str, Any] = {"name": entry.name, "path": entry.path}
            try:
                stat = entry.stat(follow_symlinks=False)
                item["size"] = int(stat.st_size)
                item["modifiedAt"] = int(stat.st_mtime * 1000)
                if entry.is_symlink():
                    item["type"] = "link"
                elif entry.is_dir(follow_symlinks=False):
                    item["type"] = "directory"
                else:
                    item["type"] = "file"
            except OSError:
                item["type"] = "unreadable"
            entries.append(item)
        return {
            "action": "list",
            "path": target,
            "entries": entries,
            "count": len(entries),
            "truncated": truncated,
        }
    if os.path.isdir(target):
        raise ComputerControlError(f"Cannot read a directory as a file: {target}")
    try:
        with open(target, "rb") as handle:
            data = handle.read(_MAX_FILE_READ_BYTES + 1)
    except OSError as exc:
        raise ComputerControlError(f"Could not read {target}: {exc}") from exc
    truncated = len(data) > _MAX_FILE_READ_BYTES
    if not truncated and b"\x00" in data[:4096]:
        raise ComputerControlError("This file appears to be binary and cannot be read as text.")
    raw = data[:_MAX_FILE_READ_BYTES]
    return {
        "action": "read",
        "path": target,
        "content": raw.decode("utf-8", errors="replace"),
        "truncated": truncated,
        "size": os.path.getsize(target),
    }


def file_write(
    action: str = "write",
    path: str = "",
    content: str = "",
    destination: str = "",
    recursive: bool = False,
    *,
    permissions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    _check_stop()
    name = str(action or "write").strip().lower()
    if name not in {"write", "append", "mkdir", "copy", "move", "delete"}:
        raise ComputerControlError(
            "File write action must be write, append, mkdir, copy, move, or delete."
        )
    if name in {"copy", "move"}:
        source, _roots = _resolve_scoped_path(path, permissions, allow_root=False)
        dest, _roots = _resolve_scoped_path(destination, permissions, allow_root=False)
        if not os.path.exists(source):
            raise ComputerControlError(f"Source does not exist: {source}")
        if os.path.isdir(dest):
            dest = os.path.join(dest, os.path.basename(source))
        try:
            if name == "copy":
                if not os.path.isfile(source):
                    raise ComputerControlError("Only files can be copied.")
                shutil.copy2(source, dest)
            else:
                shutil.move(source, dest)
        except ComputerControlError:
            raise
        except OSError as exc:
            raise ComputerControlError(f"Could not {name} {source}: {exc}") from exc
        return {"action": name, "path": source, "destination": dest, "changed": True}
    target, _roots = _resolve_scoped_path(
        path,
        permissions,
        allow_root=(name == "mkdir"),
    )
    if name == "delete":
        if not os.path.lexists(target):
            raise ComputerControlError(f"Path does not exist: {target}")
        try:
            if os.path.islink(target) or os.path.isfile(target):
                os.remove(target)
            elif os.path.isdir(target):
                if recursive:
                    shutil.rmtree(target)
                else:
                    os.rmdir(target)
            else:
                raise ComputerControlError("Unsupported path type for deletion.")
        except ComputerControlError:
            raise
        except OSError as exc:
            raise ComputerControlError(f"Could not delete {target}: {exc}") from exc
        return {"action": "delete", "path": target, "changed": True, "recursive": bool(recursive)}
    if name == "mkdir":
        existed = os.path.exists(target)
        try:
            os.makedirs(target, exist_ok=True)
        except OSError as exc:
            raise ComputerControlError(f"Could not create directory {target}: {exc}") from exc
        return {"action": "mkdir", "path": target, "created": not existed}
    text = str(content if content is not None else "")
    if len(text) > _MAX_FILE_WRITE_CHARS:
        raise ComputerControlError(
            f"Content exceeds the {_MAX_FILE_WRITE_CHARS} character write limit."
        )
    if os.path.isdir(target):
        raise ComputerControlError(f"Target is a directory: {target}")
    if not os.path.isdir(os.path.dirname(target)):
        raise ComputerControlError(f"Parent directory does not exist: {os.path.dirname(target)}")
    try:
        if name == "write":
            fd, temp_name = tempfile.mkstemp(
                prefix=".carvy-write-", dir=os.path.dirname(target)
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                    handle.write(text)
                os.replace(temp_name, target)
            finally:
                if os.path.exists(temp_name):
                    os.remove(temp_name)
        else:
            with open(target, "a", encoding="utf-8", newline="") as handle:
                handle.write(text)
    except OSError as exc:
        raise ComputerControlError(f"Could not write {target}: {exc}") from exc
    return {
        "action": name,
        "path": target,
        "characters": len(text),
        "changed": True,
    }


def _parse_reminder_at(args: dict[str, Any]) -> int:
    from carvy.core import automation

    raw = args.get("at")
    if raw is None or raw == "":
        raw = args.get("when")
    if raw is None or raw == "":
        raise ComputerControlError("A reminder time is required.")
    if isinstance(raw, bool):
        raise ComputerControlError("Invalid reminder time.")
    if isinstance(raw, (int, float)):
        return int(raw if raw > 10_000_000_000 else raw * 1000)
    text = str(raw).strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        number = float(text)
        return int(number if number > 10_000_000_000 else number * 1000)
    iso = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(iso)
    except ValueError:
        parsed = None
    if parsed is not None:
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()
        return int(parsed.timestamp() * 1000)
    when = automation.parse_when(text)
    if when is None:
        raise ComputerControlError(f"Could not understand reminder time: {text!r}")
    return int(when["at"])


def _display_reminder(item: dict[str, Any]) -> dict[str, Any]:
    result = dict(item)
    try:
        result["display"] = datetime.fromtimestamp(
            int(item["at"]) / 1000.0
        ).strftime("%a %b %d, %I:%M %p").replace(" 0", " ")
    except Exception:
        result["display"] = ""
    return result


def schedule_reminder(
    title: str = "",
    when: str = "",
    at: Any = None,
    kind: str = "reminder",
    recurrence: str | None = None,
) -> dict[str, Any]:
    _check_stop()
    from carvy.core import automation

    timestamp = _parse_reminder_at({"at": at, "when": when})
    clean_kind = "alarm" if str(kind or "").strip().lower() == "alarm" else "reminder"
    clean_title = str(title or "").strip() or ("Wake up" if clean_kind == "alarm" else "Reminder")
    try:
        item = automation.create_reminder(
            clean_title,
            timestamp,
            kind=clean_kind,
            recurrence=(str(recurrence).strip().lower() if recurrence else None),
        )
    except ValueError as exc:
        raise ComputerControlError(str(exc)) from exc
    return _display_reminder(item)


def list_scheduled_reminders(includeDisabled: bool = True) -> dict[str, Any]:
    _check_stop()
    from carvy.core import automation

    reminders = automation.list_reminders()
    if includeDisabled is False:
        reminders = [item for item in reminders if item.get("enabled")]
    reminders = [_display_reminder(item) for item in reminders]
    reminders.sort(key=lambda item: int(item.get("at") or 0))
    return {"reminders": reminders, "count": len(reminders)}


def _routine_step_result_ok(result: Any) -> bool:
    if isinstance(result, dict):
        if result.get("ok") is False or result.get("closed") is False:
            return False
    if isinstance(result, str) and result.startswith("TOOL ERROR:"):
        return False
    return True


def _run_routine_step(
    tool: str, arguments: dict[str, Any], permissions: dict[str, Any] | None
) -> Any:
    args = dict(arguments or {})
    if tool == "computer_set_volume":
        return set_volume(**args)
    if tool == "computer_media_control":
        return media_control(**args)
    if tool == "computer_set_brightness":
        return set_brightness(**args)
    if tool == "computer_set_night_light":
        return set_night_light(**args)
    if tool == "computer_set_dark_mode":
        return set_dark_mode(**args)
    if tool == "computer_open_app":
        return open_app(**args)
    if tool == "computer_close_app":
        return close_app(**args)
    if tool == "computer_focus_window":
        return focus_window(**args)
    if tool == "computer_lock":
        return lock_workstation()
    if tool == "computer_power":
        return power_action(**args)
    if tool == "computer_screenshot":
        return {"path": _screenshot(**args)}
    if tool == "computer_file_read":
        return file_read(permissions=permissions, **args)
    if tool == "computer_file_write":
        return file_write(permissions=permissions, **args)
    if tool == "computer_schedule_reminder":
        return schedule_reminder(**args)
    raise ComputerControlError(f"Unsupported routine step: {tool}")


def run_routine(
    name: str,
    confirm: bool = False,
    *,
    permissions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    _check_stop()
    from carvy.core import automation

    identifier = str(name or "").strip()
    if not identifier:
        raise ComputerControlError("A routine name is required.")
    routine = automation.get_routine(identifier)
    if routine is None:
        raise ComputerControlError(f"No routine named {identifier!r} was found.")
    from context_reader import _normalize_permissions

    effective_permissions = _normalize_permissions(permissions if permissions is not None else {})
    if effective_permissions.get("computerControl") is not True:
        raise ComputerControlError("Computer control is turned off in Settings.")
    group_by_tool = {
        tool: group for group, tools in _TOOL_PERMISSION_GROUPS.items() for tool in tools
    }
    steps = list(routine.get("steps") or [])
    for index, step in enumerate(steps, start=1):
        tool = str(step.get("tool") or "")
        if tool not in automation.ROUTINE_ALLOWED_TOOLS:
            raise ComputerControlError(f"Routine step {index} uses unsupported tool {tool!r}.")
        group = group_by_tool.get(tool)
        if group and effective_permissions.get(group) is not True:
            raise ComputerControlError(
                f"Routine step {index} ({tool}) needs the {group} permission in Settings."
            )
    if automation.has_dangerous_steps(routine) and confirm is not True:
        raise ComputerControlError(
            f"Routine {routine['name']!r} includes sensitive steps such as lock, power, or file writes. "
            "Ask the user to confirm and pass confirm=true."
        )
    results: list[dict[str, Any]] = []
    ok = True
    for index, step in enumerate(steps, start=1):
        _check_stop()
        tool = str(step.get("tool") or "")
        try:
            result = _run_routine_step(tool, step.get("arguments") or {}, permissions)
            step_ok = _routine_step_result_ok(result)
            error = ""
            if not step_ok:
                error = "The step reported failure."
        except Exception as exc:
            result = None
            step_ok = False
            error = str(exc) or type(exc).__name__
        summary = json.dumps(result, ensure_ascii=False, default=str) if result is not None else ""
        results.append(
            {
                "index": index,
                "tool": tool,
                "ok": step_ok,
                "summary": summary[:240],
                "error": error[:240],
            }
        )
        if not step_ok:
            ok = False
            break
    completed = sum(1 for item in results if item["ok"])
    summary = (
        f"{completed}/{len(steps)} steps succeeded."
        if ok
        else f"Stopped at step {len(results)}/{len(steps)}: {results[-1]['tool']} failed - {results[-1]['error']}"
    )
    updated = automation.record_routine_run(routine["id"], ok, summary)
    return {
        "routine": updated or routine,
        "ok": ok,
        "completedSteps": completed,
        "totalSteps": len(steps),
        "results": results,
        "summary": summary,
    }


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1)


COMPUTER_TOOL_SPECS = [
    (
        "computer_list_windows",
        "List visible desktop windows with hwnd, title, process, minimized state, and foreground flag.",
        {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Maximum windows (default 40)."}
            },
        },
    ),
    (
        "computer_open_app",
        "Open a desktop application by executable path or command name. Only when the user asks.",
        {
            "type": "object",
            "properties": {
                "app": {"type": "string"},
                "arguments": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["app"],
        },
    ),
    (
        "computer_open_path",
        "Open a file, folder, or URL in its default Windows application/browser.",
        {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    ),
    (
        "computer_focus_window",
        "Bring a visible window to the foreground by hwnd or title.",
        {
            "type": "object",
            "properties": {
                "hwnd": {"type": "integer"},
                "title": {"type": "string"},
            },
        },
    ),
    (
        "computer_move_mouse",
        "Move the desktop mouse cursor to absolute screen coordinates.",
        {
            "type": "object",
            "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}},
            "required": ["x", "y"],
        },
    ),
    (
        "computer_click",
        "Click the mouse at optional coordinates (defaults to current cursor). Set use_system_input=true for Paint and other canvas/UWP apps that ignore window-message clicks. Requires approval.",
        {
            "type": "object",
            "properties": {
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "button": {"type": "string", "enum": ["left", "right", "middle"]},
                "clicks": {"type": "integer"},
                "use_system_input": {"type": "boolean"},
            },
        },
    ),
    (
        "computer_drag",
        "Press, move, and release the mouse between screen coordinates. Use this to draw lines or shapes in Paint or another canvas app, and to drag objects or sliders. Uses system mouse input so canvas apps receive the stroke. Requires approval.",
        {
            "type": "object",
            "properties": {
                "start_x": {"type": "integer"},
                "start_y": {"type": "integer"},
                "end_x": {"type": "integer"},
                "end_y": {"type": "integer"},
                "button": {"type": "string", "enum": ["left", "right", "middle"]},
                "steps": {"type": "integer"},
                "duration_ms": {"type": "integer"},
            },
            "required": ["start_x", "start_y", "end_x", "end_y"],
        },
    ),
    (
        "computer_draw",
        "Create a visible PNG drawing. Defaults to a line; supports line, rectangle, circle, oval, and triangle with a chosen color and size, saves it under an approved folder, and opens it in Paint by default. Use this for general drawing requests such as 'draw a line' instead of guessing canvas coordinates.",
        {
            "type": "object",
            "properties": {
                "shape": {
                    "type": "string",
                    "enum": ["line", "rectangle", "circle", "oval", "triangle"],
                },
                "color": {
                    "type": "string",
                    "description": "Color name such as black, red, blue, green, or a hex color like #1E88E5.",
                },
                "size": {"type": "integer", "description": "Stroke width in pixels (default 6)."},
                "width": {"type": "integer", "description": "Canvas width in pixels (default 800)."},
                "height": {"type": "integer", "description": "Canvas height in pixels (default 560)."},
                "path": {
                    "type": "string",
                    "description": "Optional output path inside an approved file root (defaults to an auto-named PNG).",
                },
                "open_in_paint": {
                    "type": "boolean",
                    "description": "Open the finished drawing in Paint (default true).",
                },
            },
        },
    ),
    (
        "computer_type",
        "Type Unicode text into the focused desktop application. Requires approval.",
        {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "interval": {"type": "number"},
            },
            "required": ["text"],
        },
    ),
    (
        "computer_press_hotkey",
        "Press a key or hotkey such as ['ctrl','shift','s'] or 'ctrl+c'. Requires approval.",
        {
            "type": "object",
            "properties": {
                "keys": {
                    "oneOf": [
                        {"type": "array", "items": {"type": "string"}},
                        {"type": "string"},
                    ]
                },
                "press_enter": {"type": "boolean"},
            },
            "required": ["keys"],
        },
    ),
    (
        "computer_scroll",
        "Scroll the desktop mouse wheel up or down.",
        {
            "type": "object",
            "properties": {
                "direction": {"type": "string", "enum": ["up", "down"]},
                "amount": {"type": "integer"},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
            },
        },
    ),
    (
        "computer_screenshot",
        "Capture a screenshot and return the saved PNG path so it can be inspected.",
        {
            "type": "object",
            "properties": {"path": {"type": "string"}},
        },
    ),
    (
        "computer_clipboard",
        "Read or write the Windows clipboard text. Requires approval.",
        {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["get", "set"]},
                "text": {"type": "string"},
            },
        },
    ),
    (
        "computer_set_volume",
        "Read or change the Windows output volume and mute state. Call with no fields to read the current volume; use level 0-100 for an absolute target, delta for a relative change, or muted to mute/unmute.",
        {
            "type": "object",
            "properties": {
                "level": {"type": "number", "minimum": 0, "maximum": 100},
                "delta": {"type": "number", "minimum": -100, "maximum": 100},
                "muted": {"type": "boolean"},
            },
        },
    ),
    (
        "computer_media_control",
        "Control and verify the active Windows media session with play, pause, resume, toggle, next, previous, or stop. Fails honestly when no active media session exists or Windows does not confirm the requested state; it cannot select a song by itself.",
        {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "play",
                        "pause",
                        "resume",
                        "toggle",
                        "play_pause",
                        "next",
                        "previous",
                        "stop",
                    ],
                }
            },
            "required": ["action"],
        },
    ),
    (
        "computer_set_brightness",
        "Read or change laptop or monitor screen brightness using Windows WMI. Call with no fields to read the current brightness; use level 0-100 for an absolute target or delta for a relative increase/decrease. Fails on displays without WMI brightness control.",
        {
            "type": "object",
            "properties": {
                "level": {"type": "number", "minimum": 0, "maximum": 100},
                "delta": {"type": "number", "minimum": -100, "maximum": 100},
            },
        },
    ),
    (
        "computer_set_night_light",
        "Turn Windows Night Light on or off by updating its Windows 11 registry state.",
        {
            "type": "object",
            "properties": {"enabled": {"type": "boolean"}},
            "required": ["enabled"],
        },
    ),
    (
        "computer_set_dark_mode",
        "Switch Windows apps and system dark mode on (true) or off (false).",
        {
            "type": "object",
            "properties": {"enabled": {"type": "boolean"}},
            "required": ["enabled"],
        },
    ),
    (
        "computer_close_app",
        "Close a running desktop application such as Chrome, Edge, Spotify, VS Code, Discord, or Notepad. The generic name 'browser' targets Chrome. Critical Windows processes are protected.",
        {
            "type": "object",
            "properties": {
                "app": {"type": "string"},
                "force": {"type": "boolean"},
            },
            "required": ["app"],
        },
    ),
    (
        "computer_lock",
        "Lock the Windows workstation immediately. Requires approval.",
        {"type": "object", "properties": {}},
    ),
    (
        "computer_power",
        "Put Windows to sleep or hibernate, or restart or shut it down. Requires approval and prior user confirmation.",
        {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["sleep", "hibernate", "restart", "shutdown"],
                }
            },
            "required": ["action"],
        },
    ),
    (
        "computer_file_read",
        "List, read, or inspect a text file or directory inside the user's approved file roots.",
        {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["read", "list", "info"]},
                "path": {"type": "string"},
            },
        },
    ),
    (
        "computer_file_write",
        "Write, append, create a folder, copy, move, or delete inside the user's approved file roots. Requires approval.",
        {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["write", "append", "mkdir", "copy", "move", "delete"],
                },
                "path": {"type": "string"},
                "content": {"type": "string"},
                "destination": {"type": "string"},
                "recursive": {"type": "boolean"},
            },
            "required": ["action", "path"],
        },
    ),
    (
        "computer_schedule_reminder",
        "Save a persistent reminder or recurring alarm. Pass when as natural text like 'in 20 minutes' or 'at 7:30 pm', or an ISO time in at.",
        {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "when": {"type": "string"},
                "at": {"oneOf": [{"type": "string"}, {"type": "number"}]},
                "kind": {"type": "string", "enum": ["reminder", "alarm"]},
                "recurrence": {
                    "type": "string",
                    "enum": ["none", "daily", "weekdays"],
                },
            },
        },
    ),
    (
        "computer_list_reminders",
        "List saved reminders and alarms with their times and recurrence.",
        {
            "type": "object",
            "properties": {"includeDisabled": {"type": "boolean"}},
        },
    ),
    (
        "computer_run_routine",
        "Run a saved Carvy routine by name. Sensitive routines containing lock, power, or file-write steps require confirm=true.",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "confirm": {"type": "boolean"},
            },
            "required": ["name"],
        },
    ),
]


async def _emit_cursor_event(
    callback: Callable[[dict[str, Any]], Any] | None,
    payload: dict[str, Any],
) -> None:
    if callback is None:
        return
    try:
        result = callback(payload)
        if inspect.isawaitable(result):
            await result
    except Exception:
        pass


def computer_tool_specs(
    on_event: Callable[[dict[str, Any]], Any] | None = None,
    permissions: dict[str, Any] | None = None,
) -> list[ToolSpec]:
    """Build the desktop-control tools for the shared task registry."""
    effective_permissions: dict[str, Any] | None = None
    if permissions is not None:
        from context_reader import _normalize_permissions

        effective_permissions = _normalize_permissions(permissions)
        if effective_permissions.get("computerControl") is not True:
            return []

    handlers = {
        "computer_list_windows": list_windows,
        "computer_open_app": open_app,
        "computer_open_path": open_path,
        "computer_focus_window": focus_window,
        "computer_move_mouse": move_mouse,
        "computer_click": click,
        "computer_drag": drag,
        "computer_draw": lambda **kwargs: draw(
            permissions=permissions, **kwargs
        ),
        "computer_type": type_text,
        "computer_press_hotkey": press_hotkey,
        "computer_scroll": scroll,
        "computer_screenshot": _screenshot,
        "computer_clipboard": clipboard,
        "computer_set_volume": set_volume,
        "computer_media_control": media_control,
        "computer_set_brightness": set_brightness,
        "computer_set_night_light": set_night_light,
        "computer_set_dark_mode": set_dark_mode,
        "computer_close_app": close_app,
        "computer_lock": lock_workstation,
        "computer_power": power_action,
        "computer_file_read": lambda **kwargs: file_read(
            permissions=permissions, **kwargs
        ),
        "computer_file_write": lambda **kwargs: file_write(
            permissions=permissions, **kwargs
        ),
        "computer_schedule_reminder": schedule_reminder,
        "computer_list_reminders": list_scheduled_reminders,
        "computer_run_routine": lambda **kwargs: run_routine(
            permissions=permissions, **kwargs
        ),
    }
    group_by_tool = {
        tool: group for group, tools in _TOOL_PERMISSION_GROUPS.items() for tool in tools
    }

    specs: list[ToolSpec] = []
    for name, description, parameters in COMPUTER_TOOL_SPECS:
        if effective_permissions is not None:
            group = group_by_tool.get(name)
            if group and effective_permissions.get(group) is not True:
                continue
        func = handlers[name]

        async def handler(arguments: dict[str, Any], _func=func, _name=name) -> str:
            _check_stop()
            args = dict(arguments or {})
            cursor_visible = _name in _CURSOR_VISIBLE_ACTIONS
            if cursor_visible:
                cursor_x = args.get("x", args.get("start_x"))
                cursor_y = args.get("y", args.get("start_y"))
                if isinstance(cursor_x, (int, float)) and isinstance(cursor_y, (int, float)):
                    start_x, start_y = _clamp_point(int(cursor_x), int(cursor_y))
                else:
                    start = get_virtual_cursor()
                    start_x, start_y = start["x"], start["y"]
                await _emit_cursor_event(
                    on_event,
                    {
                        "x": start_x,
                        "y": start_y,
                        "visible": True,
                        "action": _name,
                    },
                )
            try:
                if _name == "computer_drag":
                    action_task = asyncio.create_task(asyncio.to_thread(_func, **args))
                    while not action_task.done():
                        await asyncio.sleep(0.03)
                        if action_task.done():
                            break
                        cursor = get_virtual_cursor()
                        await _emit_cursor_event(
                            on_event,
                            {
                                "x": cursor["x"],
                                "y": cursor["y"],
                                "visible": True,
                                "action": _name,
                            },
                        )
                    result = await action_task
                else:
                    result = await asyncio.to_thread(_func, **args)
            except ComputerControlStopped:
                await _emit_cursor_event(
                    on_event, {"visible": False, "stopped": True, "action": _name}
                )
                raise
            except ComputerControlError:
                if cursor_visible:
                    await _emit_cursor_event(
                        on_event, {"visible": False, "action": _name}
                    )
                raise
            except Exception:
                if cursor_visible:
                    await _emit_cursor_event(
                        on_event, {"visible": False, "action": _name}
                    )
                raise
            if cursor_visible and not _stop_event.is_set():
                cursor = get_virtual_cursor()
                await _emit_cursor_event(
                    on_event,
                    {
                        "x": cursor["x"],
                        "y": cursor["y"],
                        "visible": True,
                        "action": _name,
                    },
                )
            return _json(result)

        specs.append(
            ToolSpec(
                name=name,
                description=description,
                parameters=parameters,
                handler=handler,
                source="computer",
                requires_approval=is_destructive_tool(name) or name in _EXPLICIT_APPROVAL,
            )
        )
    return specs
