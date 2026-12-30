import unittest

from carvy.core.planner import (
    BROWSER_DISABLED_MESSAGE,
    BROWSER_MODE_EMPTY_MESSAGE,
    EXTENSION_DISCONNECTED_MESSAGE,
    GITHUB_TOKEN_MISSING_MESSAGE,
    NOTION_TOKEN_MISSING_MESSAGE,
    build_plan,
)
from skill_manager import Skill


def browser_skill():
    return Skill(
        name="browser_navigation",
        description="",
        triggers=[],
        instructions="NAV INSTRUCTIONS",
        path="",
    )


class PlannerTests(unittest.TestCase):
    def plan(
        self,
        prompt,
        *,
        browser=True,
        extension=True,
        github="token",
        notion="token",
        computer=False,
        skills=None,
    ):
        kwargs = {}
        if skills is not None:
            kwargs["skill_selector"] = lambda _prompt: list(skills)
        return build_plan(
            prompt,
            browser_control_enabled=browser,
            extension_connected=extension,
            github_token=github,
            notion_token=notion,
            computer_control_enabled=computer,
            **kwargs,
        )

    def test_plain_prompt_does_not_use_tools(self):
        plan = self.plan("hello there")

        self.assertEqual(plan.prompt, "hello there")
        self.assertFalse(plan.use_tools)
        self.assertFalse(plan.include_browser)

    def test_browser_prefix_uses_browser_tools(self):
        plan = self.plan("/browser open example.com")

        self.assertEqual(plan.prompt, "open example.com")
        self.assertTrue(plan.force_browser)
        self.assertTrue(plan.include_browser)
        self.assertTrue(plan.use_tools)

    def test_empty_browser_prefix_returns_message(self):
        plan = self.plan("/browser")

        self.assertEqual(plan.prompt, "")
        self.assertEqual(plan.early_message, BROWSER_MODE_EMPTY_MESSAGE)

    def test_custom_browser_request_requires_extension(self):
        plan = self.plan("summarize this page", extension=False)

        self.assertEqual(plan.early_message, EXTENSION_DISCONNECTED_MESSAGE)

    def test_browser_disabled_blocks_browser_requests(self):
        plan = self.plan("search google for cats", browser=False)

        self.assertEqual(plan.early_message, BROWSER_DISABLED_MESSAGE)

    def test_playwright_is_allowed_for_generic_web_search(self):
        plan = self.plan("search google for cats", extension=False)

        self.assertIsNone(plan.early_message)
        self.assertTrue(plan.include_browser)
        self.assertFalse(plan.current_browser_requested)

    def test_youtube_open_can_launch_chrome_when_extension_is_offline(self):
        plan = self.plan("open youtube and play a video", extension=False)

        self.assertIsNone(plan.early_message)
        self.assertTrue(plan.current_browser_requested)
        self.assertTrue(plan.include_browser)
        self.assertTrue(plan.use_tools)

    def test_current_page_control_still_requires_extension(self):
        plan = self.plan("pause the video", extension=False)

        self.assertEqual(plan.early_message, EXTENSION_DISCONNECTED_MESSAGE)
        self.assertTrue(plan.current_browser_requested)

    def test_pause_video_uses_the_real_chrome_extension(self):
        plan = self.plan("pause the video", extension=False)

        self.assertEqual(plan.early_message, EXTENSION_DISCONNECTED_MESSAGE)
        self.assertTrue(plan.current_browser_requested)

        plan = self.plan("pause the video")
        self.assertIsNone(plan.early_message)
        self.assertTrue(plan.use_tools)
        self.assertTrue(plan.include_browser)
        self.assertTrue(plan.current_browser_requested)

    def test_resume_video_is_routed_to_browser_tools(self):
        plan = self.plan("resume the video")

        self.assertIsNone(plan.early_message)
        self.assertTrue(plan.use_tools)
        self.assertTrue(plan.include_browser)

    def test_github_requires_token(self):
        plan = self.plan("create a github issue", github=None)

        self.assertEqual(plan.early_message, GITHUB_TOKEN_MISSING_MESSAGE)

    def test_github_intent_filters_browser_skills(self):
        plan = self.plan("create a github issue", skills=[browser_skill()])

        self.assertIsNone(plan.early_message)
        self.assertTrue(plan.include_github)
        self.assertFalse(plan.include_browser)
        self.assertEqual(plan.skills, ())
        self.assertTrue(plan.use_tools)

    def test_notion_requires_token(self):
        plan = self.plan("update my notion page", notion=None)

        self.assertEqual(plan.early_message, NOTION_TOKEN_MISSING_MESSAGE)

    def test_notion_intent_exposes_notion_tools(self):
        plan = self.plan("update my notion page")

        self.assertTrue(plan.include_notion)
        self.assertTrue(plan.use_tools)

    def test_skill_context_is_available_to_planner(self):
        skill = Skill(
            name="email",
            description="",
            triggers=[],
            instructions="WRITE A SHORT EMAIL",
            path="",
        )
        plan = self.plan("write an email", skills=[skill])

        self.assertFalse(plan.use_tools)
        self.assertIn("WRITE A SHORT EMAIL", plan.skill_context or "")

    def test_tool_skill_is_filtered_from_plain_chat(self):
        skill = Skill(
            name="extract",
            description="",
            triggers=[],
            instructions="USE THE BROWSER TOOL",
            path="",
            mode="tools",
        )
        plan = self.plan("summarize this text", skills=[skill])

        self.assertFalse(plan.use_tools)
        self.assertEqual(plan.skills, ())
        self.assertIsNone(plan.skill_context)

    def test_chat_skill_is_kept_for_plain_chat(self):
        skill = Skill(
            name="email",
            description="",
            triggers=[],
            instructions="WRITE A SHORT EMAIL",
            path="",
            mode="chat",
        )
        plan = self.plan("write an email", skills=[skill])

        self.assertFalse(plan.use_tools)
        self.assertEqual(plan.skills, (skill,))
        self.assertIn("WRITE A SHORT EMAIL", plan.skill_context or "")

    def test_skill_context_respects_budget(self):
        skill = Skill(
            name="email",
            description="",
            triggers=[],
            instructions="X" * 2000,
            path="",
            mode="chat",
        )
        plan = build_plan(
            "write an email",
            browser_control_enabled=True,
            extension_connected=True,
            github_token="token",
            notion_token="token",
            skill_selector=lambda _prompt: [skill],
            skill_context_max_chars=300,
        )

        self.assertIsNotNone(plan.skill_context)
        self.assertLessEqual(len(plan.skill_context), 300)

    def test_plain_writing_and_summaries_do_not_enable_computer_tools(self):
        for prompt, expected_skill in (
            ("write a short poem", "profile_writing"),
            ("summarize this text", "master_agent"),
        ):
            with self.subTest(prompt=prompt):
                plan = self.plan(prompt, computer=True)

                self.assertIsNone(plan.early_message)
                self.assertFalse(plan.use_tools)
                self.assertFalse(plan.include_browser)
                self.assertFalse(plan.include_computer)
                self.assertIn(
                    expected_skill, [skill.name for skill in plan.skills]
                )
                self.assertNotIn(
                    "computer_control", [skill.name for skill in plan.skills]
                )

    def test_broad_tool_skill_triggers_never_expose_tools_alone(self):
        computer_skill = Skill(
            name="computer_control",
            description="",
            triggers=["write"],
            instructions="COMPUTER",
            path="",
            mode="tools",
        )
        plan = self.plan(
            "write a short poem",
            computer=True,
            skills=[browser_skill(), computer_skill],
        )

        self.assertFalse(plan.use_tools)
        self.assertFalse(plan.include_browser)
        self.assertFalse(plan.include_computer)
        self.assertEqual(plan.skills, ())
        self.assertIsNone(plan.skill_context)

    def test_chatgpt_web_requests_route_to_browser_tools_only(self):
        for prompt in (
            "open ChatGPT, write a prompt and send it",
            "Open ChatGPT and ask it to write a short poem",
            "open chatgpt in chrome",
            "type hello in chatgpt",
            "press enter in chatgpt",
        ):
            with self.subTest(prompt=prompt):
                plan = self.plan(prompt, computer=True)

                self.assertIsNone(plan.early_message)
                self.assertTrue(plan.use_tools)
                self.assertTrue(plan.include_browser)
                self.assertFalse(plan.include_computer)
                self.assertIn(
                    "browser_navigation", [skill.name for skill in plan.skills]
                )

    def test_generic_desktop_ui_actions_route_to_computer_tools(self):
        for prompt in (
            "click the File menu",
            "drag the file to the folder",
            "copy the selected text",
            "select all and copy",
            "press enter",
        ):
            with self.subTest(prompt=prompt):
                plan = self.plan(prompt, computer=True)

                self.assertIsNone(plan.early_message)
                self.assertTrue(plan.use_tools)
                self.assertTrue(plan.include_computer)
                self.assertFalse(plan.include_browser)
                self.assertIn(
                    "computer_control", [skill.name for skill in plan.skills]
                )

    def test_empty_prompt_is_ignored(self):
        plan = self.plan("   ")

        self.assertEqual(plan.prompt, "")
        self.assertIsNone(plan.early_message)
        self.assertFalse(plan.use_tools)


if __name__ == "__main__":
    unittest.main()
