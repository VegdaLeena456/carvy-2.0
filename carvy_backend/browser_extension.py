"""Bridge between the Carvy backend and the Carvy Chrome extension.

The extension connects over WebSocket (`/extension`), sends a small JSON
protocol, and executes browser commands in the user's real Chrome window. The
backend exposes async tools that send a command and await its result.
"""

import asyncio
import json
import os
import re
import shutil
import subprocess
import uuid
import webbrowser
from typing import Any
from urllib.parse import quote_plus

_FOCUS_ACTIONS = {
    "open_url",
    "search_web",
    "youtube_search_and_play",
    "switch_tab",
}
_NAV_FALLBACK_ACTIONS = {
    "open_url",
    "search_web",
    "youtube_search_and_play",
}
_BROWSER_PROCESS_NAMES = {"chrome.exe", "msedge.exe", "brave.exe"}


def _normalize_target_url(url: str) -> str:
    target = str(url or "").strip()
    if not target:
        raise RuntimeError("A url is required.")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
        target = "https://" + target
    return target


def _registry_app_path(exe_name: str) -> str | None:
    try:
        import winreg
    except ImportError:
        return None
    key_path = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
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


def _find_browser_executable() -> str | None:
    env_path = os.getenv("CHROME_PATH") or os.getenv("CARVY_BROWSER_PATH")
    if env_path and os.path.exists(env_path):
        return env_path
    for name in ("chrome.exe", "msedge.exe", "brave.exe"):
        found = _registry_app_path(name)
        if found:
            return found
    roots = [
        os.getenv("PROGRAMFILES", r"C:\Program Files"),
        os.getenv("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
        os.getenv("LOCALAPPDATA", ""),
    ]
    relative_paths = [
        r"Google\Chrome\Application\chrome.exe",
        r"Microsoft\Edge\Application\msedge.exe",
        r"BraveSoftware\Brave-Browser\Application\brave.exe",
    ]
    for root in roots:
        if not root:
            continue
        for relative in relative_paths:
            candidate = os.path.join(root, relative)
            if os.path.exists(candidate):
                return candidate
    for exe in ("chrome", "msedge", "brave"):
        found = shutil.which(exe)
        if found:
            return found
    return None


def launch_url_in_browser(url: str) -> dict[str, Any]:
    target = _normalize_target_url(url)
    executable = _find_browser_executable()
    if executable:
        creation = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        detached = getattr(subprocess, "DETACHED_PROCESS", 0)
        subprocess.Popen(
            [executable, target],
            shell=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=creation | detached,
        )
        browser = os.path.basename(executable)
    else:
        if not webbrowser.open(target):
            raise RuntimeError("Could not open the default web browser.")
        browser = "default browser"
    return {"url": target, "browser": browser}


def focus_browser_window() -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes
        import psutil
        import win32con
        import win32gui
        import win32process
    except Exception:
        return False

    candidates: list[int] = []

    def enum_cb(handle: int, _extra: Any) -> bool:
        try:
            if not win32gui.IsWindowVisible(handle):
                return True
            if not (win32gui.GetWindowText(handle) or "").strip():
                return True
            _, pid = win32process.GetWindowThreadProcessId(handle)
            name = psutil.Process(pid).name().lower()
            if name in _BROWSER_PROCESS_NAMES:
                candidates.append(int(handle))
        except Exception:
            pass
        return len(candidates) < 12

    try:
        win32gui.EnumWindows(enum_cb, None)
    except Exception:
        return False
    if not candidates:
        return False

    handle = candidates[0]
    try:
        if win32gui.IsIconic(handle):
            win32gui.ShowWindow(handle, win32con.SW_RESTORE)
        else:
            win32gui.ShowWindow(handle, win32con.SW_SHOW)
        win32gui.BringWindowToTop(handle)
        try:
            win32gui.SetForegroundWindow(handle)
        except Exception:
            pass
        if int(win32gui.GetForegroundWindow() or 0) != handle:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            attached: list[int] = []
            try:
                current_thread = kernel32.GetCurrentThreadId()
                for other in (
                    user32.GetForegroundWindow(),
                    handle,
                ):
                    other_thread = user32.GetWindowThreadProcessId(other, None)
                    if other_thread and other_thread != current_thread:
                        if user32.AttachThreadInput(
                            current_thread, other_thread, True
                        ):
                            attached.append(other_thread)
                user32.keybd_event(0x12, 0, 0, 0)
                user32.BringWindowToTop(handle)
                user32.SetForegroundWindow(handle)
            finally:
                user32.keybd_event(0x12, 0, 0x0002, 0)
                current_thread = kernel32.GetCurrentThreadId()
                for other_thread in attached:
                    user32.AttachThreadInput(current_thread, other_thread, False)
        return int(win32gui.GetForegroundWindow() or 0) == handle
    except Exception:
        return False


class ExtensionManager:
    def __init__(self) -> None:
        self._ws = None
        self._pending: dict[str, asyncio.Future] = {}
        self._pending_ws: dict[str, Any] = {}
        self._send_lock = asyncio.Lock()
        self.last_error: str | None = None

    @property
    def connected(self) -> bool:
        return self._ws is not None

    def status(self) -> dict[str, Any]:
        return {"connected": self.connected, "pending": len(self._pending)}

    def _fail_pending(self, ws=None, message: str = "Chrome extension disconnected.") -> None:
        for command_id, future in list(self._pending.items()):
            bound_ws = self._pending_ws.get(command_id)
            if ws is not None and bound_ws is not ws:
                continue
            self._pending.pop(command_id, None)
            self._pending_ws.pop(command_id, None)
            if not future.done():
                future.set_exception(RuntimeError(message))

    async def handle_connection(self, ws) -> None:
        previous = self._ws
        if previous is not None and previous is not ws:
            self._fail_pending(previous)
            try:
                await previous.close()
            except Exception:
                pass
        self._ws = ws
        self.last_error = None
        print("-> Chrome extension connected")
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    message = json.loads(raw)
                except Exception:
                    continue
                if isinstance(message, dict):
                    self._resolve(message, ws)
        except Exception:
            pass
        finally:
            self._fail_pending(ws)
            if self._ws is ws:
                self._ws = None
            print("-> Chrome extension disconnected")

    def _resolve(self, message: dict, ws=None) -> None:
        command_id = message.get("id")
        future = self._pending.get(command_id)
        if future is None or future.done():
            return
        if ws is not None and self._pending_ws.get(command_id) is not ws:
            return
        self._pending.pop(command_id, None)
        self._pending_ws.pop(command_id, None)
        if message.get("ok"):
            future.set_result(message.get("result"))
        else:
            error = str(message.get("error") or "Extension command failed.")
            if error.startswith("Unknown action:"):
                error = (
                    f"{error} The connected Chrome extension is running an older "
                    "build. Open chrome://extensions and click Reload on "
                    "'Carvy Browser Bridge', then try again."
                )
            future.set_exception(RuntimeError(error))

    async def _wait_for_connection(self, timeout: float) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.0, timeout)
        while self._ws is None and loop.time() < deadline:
            await asyncio.sleep(0.15)
        return self._ws is not None

    async def _focus_browser(self, attempts: int = 3) -> bool:
        for index in range(max(1, attempts)):
            if await asyncio.to_thread(focus_browser_window):
                return True
            if index + 1 < attempts:
                await asyncio.sleep(0.2)
        return False

    async def _launch_navigation(
        self, action: str, params: dict[str, Any], timeout: float
    ) -> Any:
        if action == "open_url":
            target = _normalize_target_url(str(params.get("url") or ""))
        elif action == "search_web":
            query = str(params.get("query") or "").strip()
            if not query:
                raise RuntimeError("A search query is required.")
            target = "https://www.google.com/search?q=" + quote_plus(query)
        else:
            query = str(params.get("query") or "").strip()
            if not query:
                raise RuntimeError("A YouTube search query is required.")
            target = (
                "https://www.youtube.com/results?search_query=" + quote_plus(query)
            )

        launched = await asyncio.to_thread(launch_url_in_browser, target)
        await self._focus_browser()
        connected = await self._wait_for_connection(min(6.0, max(0.0, timeout)))
        await self._focus_browser()
        if connected and action == "youtube_search_and_play":
            return await self.command(action, params, timeout=timeout)
        result: dict[str, Any] = {
            "url": launched["url"],
            "browser": launched["browser"],
            "active": True,
            "launched": True,
            "extension_connected": connected,
        }
        if action == "youtube_search_and_play":
            result["playback"] = "opened_search_only"
        return result

    async def command(
        self, action: str, params: dict | None = None, timeout: float = 45.0
    ) -> Any:
        ws = self._ws
        if ws is None:
            if action in _NAV_FALLBACK_ACTIONS:
                return await self._launch_navigation(action, params or {}, timeout)
            raise RuntimeError(
                "The Carvy Chrome extension is not connected. Open Chrome with the "
                "'Carvy Browser Bridge' extension enabled, then try again."
            )
        command_id = uuid.uuid4().hex
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[command_id] = future
        self._pending_ws[command_id] = ws
        try:
            async with self._send_lock:
                await ws.send_json(
                    {"id": command_id, "action": action, "params": params or {}}
                )
            result = await asyncio.wait_for(future, timeout=timeout)
            if action in _FOCUS_ACTIONS:
                await self._focus_browser(attempts=2)
            return result
        finally:
            self._pending.pop(command_id, None)
            self._pending_ws.pop(command_id, None)


extension_manager = ExtensionManager()
