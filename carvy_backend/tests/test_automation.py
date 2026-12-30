import tempfile
import time
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient

import card_core
import main
from carvy.core import automation
from carvy.core.planner import COMPUTER_DISABLED_MESSAGE, build_plan
from carvy.tools.computer import (
    COMPUTER_TOOL_NAMES,
    ComputerControlError,
    _nightlight_is_active,
    build_nightlight_state,
    computer_tool_specs,
    file_read,
    file_write,
    reset_computer_stop,
    run_routine,
)
from carvy.tools.policy import is_destructive_tool
from context_reader import _normalize_permissions


class ReminderParsingTests(unittest.TestCase):
    def test_parse_relative_reminder_with_spoken_task(self):
        now_ms = 1_800_000_000_000
        parsed = automation.parse_reminder_command(
            "remind me in 10 minutes to drink water", now_ms=now_ms
        )
        self.assertEqual(parsed["kind"], "reminder")
        self.assertEqual(parsed["title"], "drink water")
        self.assertEqual(parsed["recurrence"], "none")
        self.assertEqual(parsed["at"], now_ms + 10 * 60_000)

    def test_parse_alarm_recurrence_and_default_title(self):
        parsed = automation.parse_reminder_command(
            "set an alarm for 7 am every day", now_ms=1_800_000_000_000
        )
        self.assertEqual(parsed["kind"], "alarm")
        self.assertEqual(parsed["title"], "Wake up")
        self.assertEqual(parsed["recurrence"], "daily")

    def test_parse_reminder_absolute_time_and_weekdays(self):
        now = datetime(2026, 6, 15, 20, 0).astimezone()
        now_ms = int(now.timestamp() * 1000)
        parsed = automation.parse_reminder_command(
            "remind me to call mom at 9 pm on weekdays", now_ms=now_ms
        )
        self.assertEqual(parsed["title"], "call mom")
        self.assertEqual(parsed["recurrence"], "weekdays")
        self.assertEqual(
            datetime.fromtimestamp(parsed["at"] / 1000).hour,
            21,
        )

    def test_tonight_uses_evening_hour(self):
        now = datetime.fromtimestamp(1_800_000_000)
        parsed = automation.parse_when(
            "tonight at 9", now_ms=int(now.timestamp() * 1000)
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(
            datetime.fromtimestamp(parsed["at"] / 1000),
            now.replace(hour=21, minute=0, second=0, microsecond=0),
        )

    def test_parse_routine_command(self):
        self.assertEqual(
            automation.parse_routine_command("run my morning routine"),
            "morning",
        )
        self.assertEqual(
            automation.parse_routine_command("start evening routine"),
            "evening",
        )
        self.assertIsNone(automation.parse_routine_command("what is a routine"))


class AutomationPersistenceTests(unittest.TestCase):
    def test_reminder_and_routine_storage(self):
        with tempfile.TemporaryDirectory() as directory:
            data_file = Path(directory) / "automation.json"
            with patch.object(automation, "AUTOMATION_FILE", data_file):
                now = int(time.time() * 1000)
                reminder = automation.create_reminder(
                    "stretch", now + 1000, recurrence="none"
                )
                due = automation.process_due(now_ms=now + 2000)
                self.assertEqual([item["id"] for item in due], [reminder["id"]])
                stored = automation.list_reminders()[0]
                self.assertFalse(stored["enabled"])
                self.assertEqual(stored["lastTriggeredAt"], now + 2000)

                routine = automation.create_routine(
                    "Morning setup",
                    [{"tool": "computer_set_volume", "arguments": {"percent": 25}}],
                )
                self.assertEqual(automation.get_routine("morning setup")["id"], routine["id"])
                self.assertTrue(automation.has_dangerous_steps(routine) is False)
                self.assertTrue(automation.delete_routine(routine["name"]))


class PlannerRoutingTests(unittest.TestCase):
    def plan(self, prompt, *, enabled=True):
        return build_plan(
            prompt,
            browser_control_enabled=True,
            extension_connected=True,
            github_token="token",
            notion_token="token",
            computer_control_enabled=enabled,
        )

    def test_reminder_routes_only_to_computer(self):
        plan = self.plan("remind me in 10 minutes to stretch")
        self.assertTrue(plan.include_computer)
        self.assertFalse(plan.include_browser)

    def test_close_desktop_chrome_routes_to_computer(self):
        plan = self.plan("close chrome")
        self.assertTrue(plan.include_computer)
        self.assertFalse(plan.include_browser)

    def test_close_chrome_tab_stays_browser(self):
        plan = self.plan("close the tab in chrome")
        self.assertTrue(plan.include_browser)

    def test_local_media_routes_to_computer(self):
        plan = self.plan("play some lo-fi music")
        self.assertTrue(plan.include_computer)
        self.assertFalse(plan.include_browser)

    def test_youtube_media_stays_browser(self):
        plan = self.plan("play a video on YouTube")
        self.assertTrue(plan.include_browser)
        self.assertFalse(plan.include_computer)

    def test_automation_blocked_without_computer_control(self):
        plan = self.plan("set an alarm for 7 am", enabled=False)
        self.assertEqual(plan.early_message, COMPUTER_DISABLED_MESSAGE)


class ComputerPermissionAndPolicyTests(unittest.TestCase):
    def setUp(self):
        reset_computer_stop()
        self.addCleanup(reset_computer_stop)

    def test_default_normalization_adds_scoped_keys(self):
        normalized = _normalize_permissions({"computerControl": True})
        self.assertTrue(normalized["reminders"])
        self.assertTrue(normalized["fileAccess"])
        self.assertTrue(normalized["systemControls"])
        self.assertIn("Desktop", [Path(path).name for path in normalized["allowedRoots"]])

    def test_tool_specs_follow_master_and_group_permissions(self):
        self.assertEqual(
            [spec.name for spec in computer_tool_specs()],
            list(COMPUTER_TOOL_NAMES),
        )
        off = _normalize_permissions({"computerControl": False})
        self.assertEqual(computer_tool_specs(permissions=off), [])
        permissions = _normalize_permissions(
            {
                "computerControl": True,
                "systemControls": False,
                "appControls": False,
                "powerControls": False,
                "fileAccess": False,
                "reminders": False,
            }
        )
        names = [spec.name for spec in computer_tool_specs(permissions=permissions)]
        for blocked in (
            "computer_set_volume",
            "computer_open_app",
            "computer_lock",
            "computer_file_read",
            "computer_run_routine",
        ):
            self.assertNotIn(blocked, names)
        self.assertIn("computer_screenshot", names)

    def test_policy_safe_and_destructive_classification(self):
        self.assertFalse(is_destructive_tool("computer_close_app"))
        self.assertFalse(is_destructive_tool("computer_set_volume"))
        self.assertFalse(is_destructive_tool("computer_file_read"))
        self.assertTrue(is_destructive_tool("computer_file_write"))
        self.assertTrue(is_destructive_tool("computer_run_routine"))
        self.assertTrue(is_destructive_tool("computer_lock"))
        self.assertTrue(is_destructive_tool("computer_power"))

    def test_nightlight_state_toggles(self):
        off = build_nightlight_state(None, False, now_seconds=1_700_000_000)
        self.assertFalse(_nightlight_is_active(off))
        on = build_nightlight_state(off, True, now_seconds=1_700_000_100)
        self.assertTrue(_nightlight_is_active(on))
        off_again = build_nightlight_state(on, False, now_seconds=1_700_000_200)
        self.assertFalse(_nightlight_is_active(off_again))
        self.assertTrue(off_again.startswith(bytes.fromhex("43420100")))

    def test_scoped_file_roundtrip_and_escape_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "approved"
            root.mkdir()
            outside = Path(directory) / "outside.txt"
            outside.write_text("secret", encoding="utf-8")
            permissions = _normalize_permissions(
                {"computerControl": True, "allowedRoots": [str(root)]}
            )
            target = root / "notes.txt"
            written = file_write(
                action="write",
                path=str(target),
                content="hello",
                permissions=permissions,
            )
            self.assertTrue(written["changed"])
            read = file_read(action="read", path=str(target), permissions=permissions)
            self.assertEqual(read["content"], "hello")
            file_write(
                action="append", path=str(target), content=" world", permissions=permissions
            )
            copied = file_write(
                action="copy",
                path=str(target),
                destination=str(root / "copy.txt"),
                permissions=permissions,
            )
            self.assertTrue(Path(copied["destination"]).exists())
            listing = file_read(action="list", path=str(root), permissions=permissions)
            self.assertGreaterEqual(listing["count"], 2)
            with self.assertRaises(ComputerControlError):
                file_read(action="read", path=str(outside), permissions=permissions)
            with self.assertRaises(ComputerControlError):
                file_write(action="delete", path=str(root), permissions=permissions)

    def test_dangerous_routine_needs_confirmation_and_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                automation, "AUTOMATION_FILE", Path(directory) / "automation.json"
            ):
                automation.create_routine(
                    "Lock up", [{"tool": "computer_lock", "arguments": {}}]
                )
                permissions = _normalize_permissions(
                    {"computerControl": True, "powerControls": True}
                )
                with self.assertRaises(ComputerControlError):
                    run_routine("Lock up", False, permissions=permissions)
                denied = _normalize_permissions(
                    {"computerControl": True, "powerControls": False}
                )
                with self.assertRaises(ComputerControlError):
                    run_routine("Lock up", True, permissions=denied)
                with patch(
                    "carvy.tools.computer.lock_workstation",
                    return_value={"locked": True},
                ) as lock:
                    result = run_routine("Lock up", True, permissions=permissions)
                self.assertTrue(result["ok"])
                lock.assert_called_once_with()


class AutomationApiTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.file_patch = patch.object(
            automation,
            "AUTOMATION_FILE",
            Path(self.directory.name) / "automation.json",
        )
        self.file_patch.start()
        self.addCleanup(self.file_patch.stop)
        settings = replace(
            main._settings,
            auth_token="secret",
            extension_token="",
            allowed_origins=("http://testserver",),
        )
        self.settings_patch = patch.object(main, "_settings", settings)
        self.settings_patch.start()
        self.addCleanup(self.settings_patch.stop)
        self.permissions = _normalize_permissions({"computerControl": True})
        self.permissions_patch = patch.object(
            main, "load_permissions", return_value=self.permissions
        )
        self.permissions_patch.start()
        self.addCleanup(self.permissions_patch.stop)
        self.headers = {"Authorization": "Bearer secret"}
        self.client_context = TestClient(main.app)
        self.client = self.client_context.__enter__()
        self.addCleanup(self.client_context.__exit__, None, None, None)

    def test_reminder_crud_and_snooze(self):
        at = int(time.time() * 1000) + 60_000
        created = self.client.post(
            "/automation/reminders",
            headers=self.headers,
            json={"title": "Stretch", "at": at, "kind": "reminder", "recurrence": "none"},
        )
        self.assertEqual(created.status_code, 200, created.text)
        reminder = created.json()["reminder"]
        self.assertEqual(reminder["title"], "Stretch")
        overview = self.client.get("/automation", headers=self.headers)
        self.assertEqual(len(overview.json()["reminders"]), 1)
        snoozed = self.client.post(
            f"/automation/reminders/{reminder['id']}/snooze",
            headers=self.headers,
            json={"minutes": 5},
        )
        self.assertEqual(snoozed.status_code, 200)
        self.assertGreater(snoozed.json()["reminder"]["at"], at)
        updated = self.client.put(
            f"/automation/reminders/{reminder['id']}",
            headers=self.headers,
            json={"title": "Walk", "recurrence": "daily"},
        )
        self.assertEqual(updated.json()["reminder"]["title"], "Walk")
        deleted = self.client.delete(
            f"/automation/reminders/{reminder['id']}", headers=self.headers
        )
        self.assertTrue(deleted.json()["deleted"])

    def test_routine_crud_validation_and_run_route(self):
        bad = self.client.post(
            "/automation/routines",
            headers=self.headers,
            json={
                "name": "Bad",
                "steps": [{"tool": "computer_delete_everything", "arguments": {}}],
            },
        )
        self.assertEqual(bad.status_code, 400)
        created = self.client.post(
            "/automation/routines",
            headers=self.headers,
            json={
                "name": "Focus",
                "steps": [
                    {"tool": "computer_set_volume", "arguments": {"percent": 20}},
                    {"tool": "computer_lock", "arguments": {}},
                ],
            },
        )
        self.assertEqual(created.status_code, 200, created.text)
        routine = created.json()["routine"]
        self.assertTrue(automation.has_dangerous_steps(routine))
        with patch.object(
            main,
            "run_saved_routine",
            return_value={
                "ok": True,
                "completedSteps": 2,
                "totalSteps": 2,
                "summary": "2/2 steps succeeded.",
            },
        ) as run:
            response = self.client.post(
                f"/automation/routines/{routine['id']}/run",
                headers=self.headers,
                json={"confirm": True},
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(run.call_args.args[:2], ("Focus", True))
        deleted = self.client.delete(
            f"/automation/routines/{routine['id']}", headers=self.headers
        )
        self.assertTrue(deleted.json()["deleted"])

    def test_automation_api_requires_reminders_permission(self):
        permissions = _normalize_permissions(
            {"computerControl": True, "reminders": False}
        )
        with patch.object(main, "load_permissions", return_value=permissions):
            response = self.client.get("/automation", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json()["enabled"])
            created = self.client.post(
                "/automation/reminders",
                headers=self.headers,
                json={"title": "Test", "at": int(time.time() * 1000) + 60_000},
            )
            self.assertEqual(created.status_code, 403)


class CardAutomationCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_reminder_command_reply(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    automation, "AUTOMATION_FILE", Path(directory) / "automation.json"
                ),
                patch.object(
                    card_core,
                    "load_permissions",
                    return_value=_normalize_permissions({"computerControl": True}),
                ),
            ):
                reply = await card_core._handle_automation_command(
                    "remind me in 10 minutes to stretch"
                )
        self.assertIn("remind you to stretch", reply)

    async def test_disabled_automation_is_ignored(self):
        with patch.object(
            card_core, "load_permissions", return_value={"computerControl": False}
        ):
            reply = await card_core._handle_automation_command(
                "remind me in 10 minutes to stretch"
            )
        self.assertIsNone(reply)

    async def test_dangerous_routine_approval_flow(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    automation, "AUTOMATION_FILE", Path(directory) / "automation.json"
                ),
                patch.object(
                    card_core,
                    "load_permissions",
                    return_value=_normalize_permissions({"computerControl": True}),
                ),
            ):
                automation.create_routine(
                    "Lock up", [{"tool": "computer_lock", "arguments": {}}]
                )
                denied = await card_core._handle_automation_command(
                    "run my Lock up routine",
                    approval_callback=AsyncMock(
                        return_value=SimpleNamespace(approved=False)
                    ),
                )
                self.assertIn("wasn't approved", denied)
                callback = AsyncMock(return_value=SimpleNamespace(approved=True))
                with patch.object(
                    card_core,
                    "run_routine",
                    Mock(
                        return_value={
                            "ok": True,
                            "summary": "1/1 steps succeeded.",
                        }
                    ),
                ) as run:
                    approved = await card_core._handle_automation_command(
                        "run my Lock up routine", approval_callback=callback
                    )
                self.assertIn("finished", approved)
                callback.assert_awaited_once()
                run.assert_called_once()
                self.assertTrue(run.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
