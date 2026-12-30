import unittest

from browser_server import _youtube_rank
from carvy.agents.workers import available_workers
from carvy.core.planner import COMPUTER_DISABLED_MESSAGE, build_plan
from carvy.tools.base import ToolRegistry
from carvy.tools.computer import (
    COMPUTER_TOOL_NAMES,
    computer_stop_requested,
    computer_tool_specs,
    request_computer_stop,
    reset_computer_stop,
)
from carvy.tools.mcp import configured_mcp_server_names
from carvy.tools.policy import is_destructive_tool
from context_reader import _normalize_permissions


class ComputerPermissionTests(unittest.TestCase):
    def test_computer_control_defaults_off_and_normalizes(self):
        normalized = _normalize_permissions({"computerControl": True})
        self.assertIs(normalized["computerControl"], True)
        self.assertIs(
            _normalize_permissions({"computerControl": "true"})["computerControl"],
            False,
        )
        self.assertIs(_normalize_permissions(None)["computerControl"], False)


class ComputerPlannerTests(unittest.TestCase):
    def plan(self, prompt, *, enabled=False):
        return build_plan(
            prompt,
            browser_control_enabled=True,
            extension_connected=True,
            github_token="token",
            notion_token="token",
            computer_control_enabled=enabled,
        )

    def test_computer_request_is_blocked_without_permission(self):
        plan = self.plan("open notepad on my computer")
        self.assertEqual(plan.early_message, COMPUTER_DISABLED_MESSAGE)
        self.assertFalse(plan.use_tools)

    def test_computer_request_uses_computer_tools_when_enabled(self):
        plan = self.plan("take a screenshot of my desktop", enabled=True)
        self.assertIsNone(plan.early_message)
        self.assertTrue(plan.use_tools)
        self.assertTrue(plan.include_computer)
        self.assertFalse(plan.include_browser)
        self.assertIn("computer_control", [skill.name for skill in plan.skills])

    def test_browser_click_does_not_enable_computer_control(self):
        plan = self.plan("click on the login button", enabled=True)
        self.assertTrue(plan.include_browser)
        self.assertFalse(plan.include_computer)

    def test_draw_on_canvas_uses_computer_tools(self):
        for prompt in (
            "From anywhere just draw the line on the canvas.",
            "draw a line in Paint",
            "open Paint",
        ):
            with self.subTest(prompt=prompt):
                plan = self.plan(prompt, enabled=True)
                self.assertIsNone(plan.early_message)
                self.assertTrue(plan.use_tools)
                self.assertTrue(plan.include_computer)
                self.assertFalse(plan.include_browser)
                self.assertIn("computer_control", [skill.name for skill in plan.skills])

    def test_notepad_actions_use_computer_tools_without_browser_tools(self):
        for prompt in (
            "open notepad",
            "write down this in notepad i mean",
            "file menu in notepad",
            "click in file menu in notepad",
            "type hello in notepad",
        ):
            with self.subTest(prompt=prompt):
                plan = self.plan(prompt, enabled=True)
                self.assertIsNone(plan.early_message)
                self.assertTrue(plan.use_tools)
                self.assertTrue(plan.include_computer)
                self.assertFalse(plan.include_browser)
                self.assertIn("computer_control", [skill.name for skill in plan.skills])

    def test_explicit_browser_request_keeps_browser_tools(self):
        plan = self.plan("open notepad and search google for notepad", enabled=True)
        self.assertTrue(plan.include_computer)
        self.assertTrue(plan.include_browser)

    def test_master_skill_does_not_trigger_tools_for_plain_chat(self):
        plan = self.plan("hello there")
        self.assertFalse(plan.use_tools)
        self.assertEqual([skill.name for skill in plan.skills], ["master_agent"])

    def test_configured_gmail_mcp_works_without_browser_control(self):
        plan = build_plan(
            "check my unread gmail",
            browser_control_enabled=False,
            extension_connected=False,
            github_token=None,
            notion_token=None,
            configured_mcp_servers=("gmail",),
        )
        self.assertIsNone(plan.early_message)
        self.assertTrue(plan.use_tools)
        self.assertFalse(plan.include_browser)


class ComputerToolTests(unittest.TestCase):
    def test_specs_cover_expected_names(self):
        specs = computer_tool_specs()
        self.assertEqual([spec.name for spec in specs], list(COMPUTER_TOOL_NAMES))
        self.assertTrue(all(spec.source == "computer" for spec in specs))

    def test_risky_actions_require_approval(self):
        specs = {spec.name: spec for spec in computer_tool_specs()}
        for name in (
            "computer_click",
            "computer_drag",
            "computer_type",
            "computer_press_hotkey",
            "computer_clipboard",
        ):
            self.assertTrue(specs[name].requires_approval, name)
            self.assertTrue(is_destructive_tool(name), name)
        for name in (
            "computer_list_windows",
            "computer_move_mouse",
            "computer_screenshot",
        ):
            self.assertFalse(specs[name].requires_approval, name)
            self.assertFalse(is_destructive_tool(name), name)

    def test_virtual_cursor_allows_negative_secondary_monitor_coordinates(self):
        from unittest.mock import patch

        import carvy.tools.computer as computer

        with patch.object(
            computer,
            "_virtual_screen_bounds",
            return_value=(-1920, 0, 3840, 1080),
        ):
            self.assertEqual(computer._clamp_point(-1900, 500), (-1900, 500))
            self.assertEqual(computer._clamp_point(-5000, -50), (-1920, 0))
            self.assertEqual(computer._clamp_point(5000, 2000), (1919, 1079))

    def test_open_app_resolves_windows_paint_alias(self):
        from unittest.mock import MagicMock, patch

        from carvy.tools.computer import open_app

        process = MagicMock(pid=4321)
        with (
            patch("carvy.tools.computer.shutil.which", return_value=r"C:\Windows\System32\mspaint.exe"),
            patch("carvy.tools.computer.subprocess.Popen", return_value=process) as popen,
        ):
            result = open_app("Paint")

        self.assertTrue(result["opened"])
        self.assertEqual(result["executable"], r"C:\Windows\System32\mspaint.exe")
        self.assertEqual(popen.call_args.args[0][0], r"C:\Windows\System32\mspaint.exe")

    def test_computer_worker_is_available_when_tools_registered(self):
        registry = ToolRegistry()
        for spec in computer_tool_specs():
            registry.add(spec)
        self.assertIn("computer", available_workers(registry))

    def test_emergency_stop_sets_and_resets_shared_flag(self):
        reset_computer_stop()
        self.assertFalse(computer_stop_requested())
        request_computer_stop()
        self.assertTrue(computer_stop_requested())
        reset_computer_stop()
        self.assertFalse(computer_stop_requested())

    def test_configured_mcp_servers_parse_without_exposing_secrets(self):
        import json
        import os
        from unittest.mock import patch

        raw = json.dumps(
            [
                {
                    "name": "gmail",
                    "command": "npx",
                    "args": ["-y", "fake-gmail-mcp"],
                    "env": {"GMAIL_TOKEN": "secret-token"},
                }
            ]
        )
        with patch.dict(os.environ, {"CARVY_MCP_SERVERS": raw}, clear=False):
            self.assertEqual(configured_mcp_server_names(), ["gmail"])

        with patch.dict(os.environ, {"CARVY_MCP_SERVERS": "not-json"}, clear=False):
            self.assertEqual(configured_mcp_server_names(), [])


class YouTubeRankingTests(unittest.TestCase):
    def test_ranks_relevance_before_raw_popularity(self):
        candidates = [
            {
                "title": "Unrelated popular clip",
                "url": "https://youtube.com/watch?v=popular",
                "channel": "Big",
                "views": "10M views",
                "age": "1 day ago",
            },
            {
                "title": "Best Python tutorial for beginners",
                "url": "https://youtube.com/watch?v=relevant",
                "channel": "Learn",
                "views": "200K views",
                "age": "2 months ago",
            },
        ]
        ranked = _youtube_rank("best python tutorial", candidates)
        self.assertEqual(ranked[0]["url"], "https://youtube.com/watch?v=relevant")
        self.assertIn("3/3 query terms in title", ranked[0]["reason"])

    def test_empty_candidates_return_empty_list(self):
        self.assertEqual(_youtube_rank("anything", []), [])


if __name__ == "__main__":
    unittest.main()
