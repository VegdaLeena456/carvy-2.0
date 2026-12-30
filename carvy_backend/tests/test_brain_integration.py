import unittest

from carvy.brain import (
    TaskExecutor,
    TaskStatus,
    build_task,
)
from carvy.core.tool_loop import STOP_TOOL_MESSAGE, run_tool_loop
from carvy.llm.base import LLMProvider, LLMResponse, ToolCall
from carvy.tools.base import ToolRegistry, ToolSpec


class ScriptedProvider(LLMProvider):
    def __init__(self, responses):
        self.responses = list(responses)
        self.chat_messages = []

    async def chat(self, messages, tools=None, options=None):
        self.chat_messages.append(list(messages))
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response

    async def stream(self, messages, tools=None, options=None, on_text=None):
        if on_text is not None:
            on_text("final answer")
        return "final answer"


async def echo_handler(arguments):
    return "echo:" + str(arguments.get("value"))


def make_registry():
    registry = ToolRegistry()
    registry.add(
        ToolSpec(
            name="echo",
            description="echo the value",
            parameters={
                "type": "object",
                "properties": {"value": {"type": "string"}},
                "required": ["value"],
            },
            handler=echo_handler,
        )
    )
    return registry


class BrainIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_multi_step_turn_completes_task(self):
        task, intent = build_task(
            "open example.com and then read it",
            use_tools=True,
            include_browser=True,
        )
        self.assertEqual(intent.kind.value, "multi_step")

        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("echo", {"value": "1"})],
                    raw={"role": "assistant", "content": ""},
                ),
                LLMResponse(content="done", raw={"role": "assistant", "content": "done"}),
            ]
        )
        registry = make_registry()
        executor = TaskExecutor(registry, task)
        messages = [{"role": "user", "content": "go"}]

        reply = await run_tool_loop(
            provider, registry, messages, lambda _piece: None, executor=executor
        )

        self.assertEqual(reply, "done")
        self.assertIs(task.status, TaskStatus.COMPLETED)
        self.assertEqual(task.completed_steps, 1)
        self.assertEqual(len(task.steps), 1)

    async def test_invalid_tool_call_is_rejected_but_task_can_finish(self):
        task, _ = build_task(
            "use a tool", use_tools=True, include_browser=True
        )
        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("missing", {})],
                    raw={"role": "assistant", "content": ""},
                ),
                LLMResponse(content="recovered", raw={"role": "assistant"}),
            ]
        )
        registry = make_registry()
        executor = TaskExecutor(registry, task)
        messages = [{"role": "user", "content": "go"}]

        reply = await run_tool_loop(
            provider, registry, messages, lambda _piece: None, executor=executor
        )

        self.assertIn("recovered", reply)
        self.assertIn("Note: 1 tool step did not complete successfully", reply)
        self.assertEqual(task.failed_steps, 1)
        self.assertEqual(task.failed_tool_steps, 1)
        self.assertIs(task.status, TaskStatus.FAILED)

    async def test_round_limit_marks_task_failed(self):
        task, _ = build_task("loop", use_tools=True, include_github=True)
        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("echo", {"value": "x"})],
                    raw={"role": "assistant"},
                )
            ]
        )
        registry = make_registry()
        executor = TaskExecutor(registry, task)
        messages = [{"role": "user", "content": "loop"}]

        reply = await run_tool_loop(
            provider,
            registry,
            messages,
            lambda _piece: None,
            max_rounds=1,
            executor=executor,
        )

        self.assertTrue(reply.startswith("final answer"))
        self.assertIn("task did not complete successfully", reply)
        self.assertEqual(messages[-1], {"role": "user", "content": STOP_TOOL_MESSAGE})
        self.assertIs(task.status, TaskStatus.FAILED)


if __name__ == "__main__":
    unittest.main()
