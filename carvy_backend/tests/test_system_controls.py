import asyncio
import contextlib
import unittest
from unittest.mock import MagicMock, patch

import carvy.tools.computer as computer
from carvy.core.context import runtime_context
from carvy.core.conversation import DEFAULT_SYSTEM_PROMPT
from carvy.core.planner import COMPUTER_DISABLED_MESSAGE, build_plan
from carvy.tools.base import ToolRegistry


class FakeEndpoint:
    def __init__(self, scalar=0.3, muted=False):
        self.scalar = float(scalar)
        self.muted = bool(muted)

    def GetMasterVolumeLevelScalar(self):
        return self.scalar

    def SetMasterVolumeLevelScalar(self, value, context):
        self.scalar = float(value)

    def GetMute(self):
        return self.muted

    def SetMute(self, value, context):
        self.muted = bool(value)


def fake_audio_endpoint(endpoint):
    @contextlib.contextmanager
    def manager():
        yield endpoint

    return manager


def plan(prompt, enabled=True):
    return build_plan(
        prompt,
        browser_control_enabled=True,
        extension_connected=True,
        github_token="token",
        notion_token="token",
        computer_control_enabled=enabled,
    )


class SystemControlTestBase(unittest.TestCase):
    def setUp(self):
        computer.reset_computer_stop()
        self.addCleanup(computer.reset_computer_stop)


class AudioEndpointCompatibilityTests(SystemControlTestBase):
    def test_audio_endpoint_uses_pycaw_wrapper_endpoint(self):
        class WrappedDevice:
            def __init__(self, endpoint):
                self.EndpointVolume = endpoint

            def Activate(self, *_args):
                raise AssertionError("wrapper device must not be activated directly")

        sentinel = object()
        device = WrappedDevice(sentinel)
        with (
            patch("pycaw.pycaw.AudioUtilities.GetSpeakers", return_value=device),
            patch("comtypes.CoInitialize"),
            patch("comtypes.CoUninitialize"),
        ):
            with computer._audio_endpoint() as endpoint:
                self.assertIs(endpoint, sentinel)

    def test_set_volume_reads_and_changes_without_raising(self):
        endpoint = FakeEndpoint(scalar=0.30)
        with patch.object(
            computer, "_audio_endpoint", side_effect=lambda: fake_audio_endpoint(endpoint)()
        ):
            read = computer.set_volume()
            self.assertEqual(read, {"volume": 30, "muted": False, "changed": False})
            raised = computer.set_volume(delta=25)
            self.assertEqual(raised["volume"], 55)
            self.assertTrue(raised["changed"])
            absolute = computer.set_volume(percent=80)
            self.assertEqual(absolute["volume"], 80)
            muted = computer.set_volume(muted=True)
            self.assertTrue(muted["muted"])

    def test_set_brightness_reads_and_changes_relatively(self):
        completed = MagicMock(returncode=0, stdout="55", stderr="")
        with (
            patch.object(computer, "get_brightness", return_value={"brightness": 40}),
            patch.object(computer, "_run_powershell", return_value=completed) as run,
        ):
            read = computer.set_brightness()
            self.assertEqual(read, {"brightness": 40, "changed": False})
            changed = computer.set_brightness(delta=15)
            self.assertEqual(changed, {"brightness": 55, "changed": True})
            self.assertIn("Brightness = 55", run.call_args.args[0])

    def test_computer_handler_errors_are_not_swallowed_as_success(self):
        with patch.object(
            computer,
            "set_brightness",
            side_effect=computer.ComputerControlError("demo failure"),
        ):
            registry = ToolRegistry()
            registry.extend(
                computer.computer_tool_specs(
                    permissions={"computerControl": True, "systemControls": True}
                )
            )
        result = asyncio.run(
            registry.execute_result("computer_set_brightness", {"level": 50})
        )
        self.assertFalse(result.ok)
        self.assertTrue(result.content.startswith("TOOL ERROR:"))
        self.assertIn("demo failure", result.content)


class SystemControlRoutingTests(SystemControlTestBase):
    def test_volume_and_brightness_requests_route_to_computer(self):
        for prompt in (
            "increase volume to 60",
            "increase brightness to 80",
            "increase volume and brightness",
            "set volume to 50 and brightness to 70",
            "turn down the volume",
            "make the screen brighter",
            "what is the current volume?",
            "unmute",
            "turn on night light",
            "turn off dark mode",
        ):
            with self.subTest(prompt=prompt):
                result = plan(prompt)
                self.assertIsNone(result.early_message)
                self.assertTrue(result.use_tools)
                self.assertTrue(result.include_computer)
                self.assertFalse(result.include_browser)
                self.assertIn(
                    "computer_control", [skill.name for skill in result.skills]
                )

    def test_plain_math_question_about_volume_does_not_use_computer_tools(self):
        result = plan("what is the volume of a sphere")
        self.assertFalse(result.use_tools)
        self.assertFalse(result.include_computer)

    def test_browser_media_request_stays_on_browser(self):
        for prompt in (
            "mute the video on YouTube",
            "mute the video",
            "mute this video",
            "mute the song",
            "mute music",
            "mute some music",
            "unmute the video",
            "make the video quieter",
            "make the music quieter",
            "turn the video down",
            "pause music",
            "resume music",
        ):
            with self.subTest(prompt=prompt):
                result = plan(prompt)
                self.assertIsNone(result.early_message)
                self.assertTrue(result.use_tools)
                self.assertTrue(result.include_browser)
                self.assertFalse(result.include_computer)
                self.assertTrue(result.current_browser_requested)

    def test_system_audio_and_local_media_requests_stay_on_computer(self):
        for prompt in (
            "unmute",
            "mute the computer",
            "unmute the speakers",
            "make it quieter",
            "make the volume quieter",
            "play some lo-fi music",
            "next song",
            "mute the song on Spotify",
        ):
            with self.subTest(prompt=prompt):
                result = plan(prompt)
                self.assertIsNone(result.early_message)
                self.assertTrue(result.use_tools)
                self.assertTrue(result.include_computer)
                self.assertFalse(result.include_browser)

    def test_close_browser_app_routes_to_computer_but_close_tab_stays_browser(self):
        for prompt in (
            "close the browser",
            "quit the browser",
            "close google chrome",
            "close chrome",
        ):
            with self.subTest(prompt=prompt):
                result = plan(prompt)
                self.assertTrue(result.include_computer)
                self.assertFalse(result.include_browser)
        for prompt in ("close the browser tab", "close the tab in chrome"):
            with self.subTest(prompt=prompt):
                result = plan(prompt)
                self.assertFalse(result.include_computer)
                self.assertTrue(result.include_browser)

    def test_system_controls_blocked_when_computer_control_disabled(self):
        result = plan("increase brightness to 80", enabled=False)
        self.assertEqual(result.early_message, COMPUTER_DISABLED_MESSAGE)
        self.assertFalse(result.use_tools)

    def test_generic_browser_app_name_targets_chrome_process(self):
        self.assertEqual(computer._normalise_process_names("browser"), ["chrome.exe"])
        self.assertEqual(computer._normalise_process_names("web browser"), ["chrome.exe"])

    def test_prompt_and_runtime_context_state_windows_without_asking(self):
        self.assertIn("Do not ask which operating system", DEFAULT_SYSTEM_PROMPT)
        self.assertIn("volume", DEFAULT_SYSTEM_PROMPT)
        self.assertIn("brightness", DEFAULT_SYSTEM_PROMPT)
        context = runtime_context("Windows")
        self.assertIn("Operating system: Windows", context)
        self.assertIn("Do not ask the user which operating system", context)


if __name__ == "__main__":
    unittest.main()
