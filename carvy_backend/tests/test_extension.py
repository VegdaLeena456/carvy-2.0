import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

from browser_extension import ExtensionManager
from carvy.tools.base import ToolRegistry
from carvy.tools.extension import extension_tool_specs


class FakeManager:
    def __init__(self):
        self.commands = []

    async def command(self, action, arguments):
        self.commands.append((action, arguments))
        return {"ok": True, "action": action}


class ExtensionToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_extension_specs_dispatch_through_manager(self):
        manager = FakeManager()
        registry = ToolRegistry()
        registry.extend(extension_tool_specs(manager))

        result = await registry.execute("chrome_get_active_tab", {})

        self.assertEqual(manager.commands, [("get_active_tab", {})])
        self.assertEqual(json.loads(result)["ok"], True)

    async def test_control_video_extension_action(self):
        manager = FakeManager()
        registry = ToolRegistry()
        registry.extend(extension_tool_specs(manager))

        result = await registry.execute(
            "chrome_control_video", {"action": "pause"}
        )

        self.assertEqual(
            manager.commands, [("control_video", {"action": "pause"})]
        )
        self.assertEqual(json.loads(result)["ok"], True)

    def test_all_extension_tool_names_are_chrome_tools(self):
        specs = extension_tool_specs(FakeManager())

        self.assertTrue(specs)
        self.assertTrue(all(spec.name.startswith("chrome_") for spec in specs))


class _Closed:
    pass


class FakeSocket:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.sent = []
        self.closed = False

    async def receive_text(self):
        if self.closed:
            raise RuntimeError("closed")
        item = await self.incoming.get()
        if isinstance(item, _Closed):
            self.closed = True
            raise RuntimeError("closed")
        return item

    async def send_json(self, payload):
        self.sent.append(payload)

    async def close(self):
        self.closed = True
        await self.incoming.put(_Closed())


class ExtensionManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_reconnect_fails_commands_bound_to_old_socket(self):
        manager = ExtensionManager()
        first = FakeSocket()
        second = FakeSocket()
        first_task = asyncio.create_task(manager.handle_connection(first))
        await asyncio.sleep(0)

        pending = asyncio.create_task(manager.command("get_active_tab", timeout=5))
        await asyncio.sleep(0)
        self.assertEqual(len(first.sent), 1)

        second_task = asyncio.create_task(manager.handle_connection(second))
        with self.assertRaises(RuntimeError):
            await asyncio.wait_for(pending, timeout=1)
        await asyncio.sleep(0)

        command = asyncio.create_task(manager.command("list_tabs", timeout=5))
        await asyncio.sleep(0)
        self.assertEqual(second.sent[-1]["action"], "list_tabs")
        second_id = second.sent[-1]["id"]
        await second.incoming.put(json.dumps({"id": second_id, "ok": True, "result": []}))
        self.assertEqual(await asyncio.wait_for(command, timeout=1), [])

        manager._ws = None
        for task in (first_task, second_task):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def test_disconnected_open_url_launches_chrome_with_target(self):
        manager = ExtensionManager()
        with (
            patch(
                "browser_extension.launch_url_in_browser",
                return_value={"url": "https://youtube.com", "browser": "chrome.exe"},
            ) as launched,
            patch("browser_extension.focus_browser_window", return_value=True),
            patch.object(
                ExtensionManager, "_wait_for_connection", new=AsyncMock(return_value=False)
            ),
        ):
            result = await manager.command("open_url", {"url": "youtube.com"}, timeout=1)

        launched.assert_called_once_with("https://youtube.com")
        self.assertTrue(result["launched"])
        self.assertEqual(result["url"], "https://youtube.com")
        self.assertFalse(result["extension_connected"])

    async def test_disconnected_search_launches_encoded_google_url(self):
        manager = ExtensionManager()
        with (
            patch(
                "browser_extension.launch_url_in_browser",
                return_value={
                    "url": "https://www.google.com/search?q=python+tips",
                    "browser": "chrome.exe",
                },
            ) as launched,
            patch("browser_extension.focus_browser_window", return_value=True),
            patch.object(
                ExtensionManager, "_wait_for_connection", new=AsyncMock(return_value=False)
            ),
        ):
            result = await manager.command("search_web", {"query": "python tips"}, timeout=1)

        launched.assert_called_once_with(
            "https://www.google.com/search?q=python+tips"
        )
        self.assertEqual(result["browser"], "chrome.exe")

    async def test_disconnected_page_control_still_requires_extension(self):
        manager = ExtensionManager()
        with patch("browser_extension.launch_url_in_browser") as launched:
            with self.assertRaises(RuntimeError):
                await manager.command("read_page", {})
        launched.assert_not_called()

    async def test_navigation_focuses_chrome_after_extension_success(self):
        manager = ExtensionManager()
        socket = FakeSocket()
        connection = asyncio.create_task(manager.handle_connection(socket))
        await asyncio.sleep(0)
        with patch("browser_extension.focus_browser_window", return_value=True) as focus:
            pending = asyncio.create_task(
                manager.command("open_url", {"url": "https://example.com"}, timeout=5)
            )
            await asyncio.sleep(0)
            command_id = socket.sent[-1]["id"]
            await socket.incoming.put(
                json.dumps(
                    {
                        "id": command_id,
                        "ok": True,
                        "result": {"url": "https://example.com", "active": True},
                    }
                )
            )
            result = await asyncio.wait_for(pending, timeout=1)

        self.assertTrue(result["active"])
        self.assertTrue(focus.called)

        manager._ws = None
        connection.cancel()
        try:
            await connection
        except asyncio.CancelledError:
            pass

    async def test_unknown_action_tells_user_to_reload_stale_extension(self):
        manager = ExtensionManager()
        socket = FakeSocket()
        connection = asyncio.create_task(manager.handle_connection(socket))
        await asyncio.sleep(0)

        pending = asyncio.create_task(manager.command("control_video", timeout=5))
        await asyncio.sleep(0)
        command_id = socket.sent[-1]["id"]
        await socket.incoming.put(
            json.dumps(
                {
                    "id": command_id,
                    "ok": False,
                    "error": "Unknown action: control_video",
                }
            )
        )

        with self.assertRaises(RuntimeError) as caught:
            await asyncio.wait_for(pending, timeout=1)
        message = str(caught.exception)
        self.assertIn("older build", message)
        self.assertIn("chrome://extensions", message)
        self.assertIn("Reload", message)

        manager._ws = None
        connection.cancel()
        try:
            await connection
        except asyncio.CancelledError:
            pass


if __name__ == "__main__":
    unittest.main()
