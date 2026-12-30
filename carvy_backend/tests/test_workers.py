import unittest
from unittest.mock import patch

from carvy.agents import (
    available_workers,
    delegate_worker_tool,
    run_worker_agent,
)
from carvy.llm.base import LLMProvider, LLMResponse, ToolCall
from carvy.tools.base import ToolRegistry, ToolSpec


class ScriptedProvider(LLMProvider):
    def __init__(self, responses):
        self.responses = list(responses)
        self.chat_messages = []

    async def chat(self, messages, tools=None, options=None):
        self.chat_messages.append(list(messages))
        return self.responses.pop(0)

    async def stream(self, messages, tools=None, options=None, on_text=None):
        return "streamed fallback"


async def read_handler(arguments):
    return "page says hello"


def make_registry():
    registry = ToolRegistry()
    registry.add(
        ToolSpec(
            name="chrome_read_page",
            description="read active tab",
            parameters={"type": "object", "properties": {}},
            handler=read_handler,
        )
    )
    registry.add(
        ToolSpec(
            name="close_browser",
            description="close browser",
            parameters={"type": "object", "properties": {}},
            handler=read_handler,
        )
    )
    return registry


class FakeMissionManager:
    def __init__(self):
        self.reports = []

    def record_worker_report(self, task_id, worker, summary, *, status="info", details=None):
        self.reports.append((task_id, worker, status, summary, details or {}))


class WorkerAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_coder_worker_returns_plain_analysis(self):
        provider = ScriptedProvider([LLMResponse(content="Use a loop and test it.")])
        report = await run_worker_agent(
            "coder",
            "How should I fix this loop?",
            registry=ToolRegistry(),
            provider=provider,
        )
        self.assertIn("Use a loop and test it.", report)
        self.assertIn("Coding Worker", report)
        self.assertEqual(provider.chat_messages[0][0]["role"], "system")

    async def test_browser_worker_uses_scoped_tools_and_skips_destructive(self):
        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("chrome_read_page", {})],
                    raw={"role": "assistant", "content": "", "tool_calls": ["chrome_read_page"]},
                ),
                LLMResponse(content="The page says hello."),
            ]
        )
        manager = FakeMissionManager()
        with patch(
            "carvy.mission.get_mission_manager", return_value=manager
        ):
            report = await run_worker_agent(
                "researcher",
                "Read the active page",
                registry=make_registry(),
                provider=provider,
                mission_id="mission-1",
            )

        self.assertIn("The page says hello.", report)
        schemas = provider.chat_messages[0]
        self.assertEqual(provider.chat_messages[0][0]["role"], "system")
        tool_outputs = [
            message["content"]
            for message in provider.chat_messages[1]
            if message.get("role") == "tool"
        ]
        self.assertTrue(any("page says hello" in content for content in tool_outputs))
        self.assertEqual(len(manager.reports), 1)
        self.assertEqual(manager.reports[0][0], "mission-1")
        self.assertEqual(manager.reports[0][1], "researcher")
        self.assertEqual(manager.reports[0][2], "completed")

    async def test_worker_registry_excludes_delegate_and_close_tools(self):
        registry = make_registry()
        tool = delegate_worker_tool(registry, provider=ScriptedProvider([]))
        self.assertIsNotNone(tool)
        self.assertEqual(tool.name, "delegate_to_worker")
        workers = available_workers(registry)
        self.assertIn("browser", workers)
        self.assertIn("researcher", workers)
        self.assertIn("coder", workers)
        self.assertNotIn("github", workers)

    async def test_delegate_tool_handler_runs_worker(self):
        provider = ScriptedProvider([LLMResponse(content="done analysis")])
        tool = delegate_worker_tool(make_registry(), provider=provider)

        result = await tool.handler({"worker": "coder", "task": "analyze this"})

        self.assertIn("done analysis", result)
        self.assertIn("Coding Worker", result)

    async def test_unknown_worker_returns_tool_error(self):
        report = await run_worker_agent(
            "no-such-worker",
            "x",
            registry=ToolRegistry(),
            provider=ScriptedProvider([]),
        )
        self.assertTrue(report.startswith("TOOL ERROR:"))


if __name__ == "__main__":
    unittest.main()
