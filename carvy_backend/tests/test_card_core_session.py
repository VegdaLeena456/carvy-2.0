import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import card_core
from carvy.core.conversation import Conversation
from carvy.core.planner import BROWSER_DISABLED_MESSAGE, Plan
from carvy.llm.base import LLMProvider, LLMResponse, ToolCall
from carvy.memory import MemoryStore


class FakeProvider(LLMProvider):
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen_messages = []

    async def chat(self, messages, tools=None, options=None):
        raise NotImplementedError

    async def stream(self, messages, tools=None, options=None, on_text=None):
        self.seen_messages.append([dict(message) for message in messages])
        reply = self.replies.pop(0)
        if on_text is not None:
            on_text(reply)
        return reply


class ToolProvider(LLMProvider):
    def __init__(self, responses):
        self.responses = list(responses)
        self.seen_messages = []

    async def chat(self, messages, tools=None, options=None):
        self.seen_messages.append(list(messages))
        return self.responses.pop(0)

    async def stream(self, messages, tools=None, options=None, on_text=None):
        reply = "The active tab is Example"
        if on_text is not None:
            on_text(reply)
        return reply


class CardCoreSessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.audit_patch = patch.object(card_core.audit, "record")
        self.audit_patch.start()
        self.memory_patch = patch.object(
            card_core,
            "_settings",
            dataclasses.replace(card_core._settings, memory_enabled=False),
        )
        self.memory_patch.start()

    def tearDown(self):
        self.memory_patch.stop()
        self.audit_patch.stop()

    async def test_websocket_conversations_are_isolated(self):
        provider = FakeProvider(["first-reply", "second-reply"])
        first = Conversation()
        second = Conversation()
        first_pieces = []
        second_pieces = []

        with patch.object(card_core, "get_provider", lambda: provider):
            first_reply = await card_core.ask_ollama_with_tools(
                "hello", first_pieces.append, conversation=first
            )
            second_reply = await card_core.ask_ollama_with_tools(
                "hello again", second_pieces.append, conversation=second
            )

        self.assertEqual(first_reply, "first-reply")
        self.assertEqual(second_reply, "second-reply")
        self.assertEqual(first_pieces, ["first-reply"])
        self.assertEqual(second_pieces, ["second-reply"])

        first_history = [m["content"] for m in first.snapshot()]
        second_history = [m["content"] for m in second.snapshot()]
        self.assertIn("hello", first_history)
        self.assertIn("first-reply", first_history)
        self.assertNotIn("hello again", first_history)
        self.assertIn("hello again", second_history)
        self.assertIn("second-reply", second_history)
        self.assertNotIn("first-reply", second_history)
        self.assertEqual(len(provider.seen_messages), 2)

    async def test_browser_tool_path_uses_extension_registry(self):
        provider = ToolProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("chrome_get_active_tab", {})],
                    raw={"role": "assistant"},
                ),
                LLMResponse(content="The active tab is Example"),
            ]
        )
        conversation = Conversation()
        pieces = []
        command = AsyncMock(return_value={"title": "Example", "url": "https://example.com"})

        with (
            patch.object(card_core, "get_provider", lambda: provider),
            patch.object(card_core, "_browser_control_enabled", lambda: True),
            patch.object(card_core.extension_manager, "_ws", object()),
            patch.object(card_core.extension_manager, "command", command),
        ):
            reply = await card_core.ask_ollama_with_tools(
                "what is on this page", pieces.append, conversation=conversation
            )

        self.assertEqual(reply, "The active tab is Example")
        self.assertEqual(pieces, ["The active tab is Example"])
        command.assert_awaited_once_with("get_active_tab", {})
        history = conversation.snapshot()
        self.assertEqual([m["role"] for m in history], ["system", "user", "assistant"])
        self.assertEqual(history[-1]["content"], "The active tab is Example")

    async def test_browser_fallback_uses_playwright_mcp_when_extension_disconnected(self):
        provider = ToolProvider(
            [
                LLMResponse(
                    tool_calls=[
                        ToolCall("open_website", {"url": "https://chatgpt.com"})
                    ],
                    raw={"role": "assistant"},
                ),
                LLMResponse(content="Opened ChatGPT in the fallback browser."),
            ]
        )
        conversation = Conversation()
        pieces = []
        browser_tool = type(
            "FakeTool",
            (),
            {
                "name": "open_website",
                "description": "Open a website.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"url": {"type": "string"}},
                    "required": ["url"],
                },
            },
        )()
        browser_session = MagicMock()
        browser_session.call_tool = AsyncMock(
            return_value=type(
                "Result",
                (),
                {"content": [type("Item", (), {"text": "Opened https://chatgpt.com"})()]},
            )()
        )
        browser_mcp = AsyncMock(return_value=(browser_session, [browser_tool]))

        with (
            patch.object(card_core, "get_provider", lambda: provider),
            patch.object(card_core, "_browser_control_enabled", lambda: True),
            patch.object(card_core.extension_manager, "_ws", None),
            patch.object(card_core, "get_browser_mcp", browser_mcp),
        ):
            reply = await card_core.ask_ollama_with_tools(
                "open chatgpt and write a poem",
                pieces.append,
                conversation=conversation,
            )

        self.assertEqual(reply, "Opened ChatGPT in the fallback browser.")
        self.assertEqual(pieces, ["Opened ChatGPT in the fallback browser."])
        browser_mcp.assert_awaited_once()
        browser_session.call_tool.assert_awaited_once_with(
            "open_website", {"url": "https://chatgpt.com"}
        )
        system_prompt = provider.seen_messages[0][0]["content"]
        self.assertIn("Playwright Chrome profile", system_prompt)
        self.assertEqual(
            [message["role"] for message in conversation.snapshot()],
            ["system", "user", "assistant"],
        )

    async def test_empty_plain_reply_fails_mission(self):
        provider = FakeProvider([""])
        conversation = Conversation()
        manager = MagicMock()

        with (
            patch.object(card_core, "get_provider", lambda: provider),
            patch("carvy.mission.get_mission_manager", return_value=manager),
        ):
            reply = await card_core.ask_ollama_with_tools(
                "hello",
                lambda _piece: None,
                conversation=conversation,
                mission_id="mission-empty",
            )

        self.assertEqual(reply, "")
        self.assertNotIn("user", [m["role"] for m in conversation.snapshot()])
        manager.complete_task.assert_not_called()
        manager.fail_task.assert_called_once()
        self.assertEqual(manager.fail_task.call_args.kwargs["category"], "empty_response")

    async def test_plain_chat_injects_skill_context(self):
        provider = FakeProvider(["Hello!"])
        conversation = Conversation()
        plan = Plan(
            prompt="hello",
            use_tools=False,
            skill_context="ACTIVE-SKILL-MARKER",
        )

        with (
            patch.object(card_core, "get_provider", lambda: provider),
            patch.object(card_core, "build_plan", return_value=plan),
        ):
            await card_core.ask_ollama_with_tools(
                "hello", lambda _chunk: None, conversation=conversation
            )

        system_prompt = provider.seen_messages[0][0]["content"]
        self.assertIn("ACTIVE-SKILL-MARKER", system_prompt)

    async def test_planner_preflight_message_does_not_touch_history(self):
        conversation = Conversation()
        pieces = []

        with patch.object(card_core, "_browser_control_enabled", lambda: False):
            reply = await card_core.ask_ollama_with_tools(
                "open example.com", pieces.append, conversation=conversation
            )

        self.assertEqual(reply, BROWSER_DISABLED_MESSAGE)
        self.assertEqual(pieces, [BROWSER_DISABLED_MESSAGE])
        self.assertEqual(len(conversation.snapshot()), 1)

    async def test_memory_command_bypasses_the_model(self):
        provider = FakeProvider([])
        conversation = Conversation()
        pieces = []

        with tempfile.TemporaryDirectory() as temp:
            store = MemoryStore(path=Path(temp) / "memory.json")
            with patch.object(card_core, "get_provider", lambda: provider):
                reply = await card_core.ask_ollama_with_tools(
                    "remember that I like tea",
                    pieces.append,
                    conversation=conversation,
                    memory=store,
                )

        self.assertIn("Saved to memory", reply)
        self.assertEqual(pieces, [reply])
        self.assertEqual(provider.seen_messages, [])
        self.assertEqual(len(store), 1)
        self.assertEqual(
            [message["role"] for message in conversation.snapshot()],
            ["system", "user", "assistant"],
        )

    async def test_memory_context_reaches_plain_chat(self):
        provider = FakeProvider(["Hello!"])
        conversation = Conversation()
        plan = Plan(prompt="which language do I prefer?", use_tools=False)

        with tempfile.TemporaryDirectory() as temp:
            store = MemoryStore(path=Path(temp) / "memory.json")
            store.add("I prefer Python", "preference")
            with (
                patch.object(card_core, "get_provider", lambda: provider),
                patch.object(card_core, "build_plan", return_value=plan),
            ):
                await card_core.ask_ollama_with_tools(
                    "which language do I prefer?",
                    lambda _chunk: None,
                    conversation=conversation,
                    memory=store,
                )

        system_prompt = provider.seen_messages[0][0]["content"]
        self.assertIn("CARVY MEMORY", system_prompt)
        self.assertIn("I prefer Python", system_prompt)

    def test_retry_policy_uses_settings(self):
        settings = dataclasses.replace(
            card_core._settings,
            tool_retries=2,
            tool_retry_delay_seconds=1.25,
            task_max_failure_streak=4,
        )

        with patch.object(card_core, "_settings", settings):
            policy = card_core._retry_policy()

        self.assertEqual(policy.max_retries, 2)
        self.assertEqual(policy.delay_seconds, 1.25)
        self.assertEqual(policy.max_failure_streak, 4)


if __name__ == "__main__":
    unittest.main()
