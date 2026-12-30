import unittest

from carvy.brain.executor import TaskExecutor
from carvy.brain.recovery import RetryPolicy
from carvy.brain.task_state import TaskState, TaskStatus
from carvy.core.tool_loop import STOP_TOOL_MESSAGE, run_tool_loop
from carvy.core.untrusted import UNTRUSTED_TOOL_END, UNTRUSTED_TOOL_START
from carvy.llm.base import LLMContextError, LLMProvider, LLMResponse, ToolCall
from carvy.tools.base import ToolRegistry, ToolSpec


class ScriptedProvider(LLMProvider):
    def __init__(self, responses):
        self.responses = list(responses)
        self.chat_messages = []
        self.stream_messages = []

    async def chat(self, messages, tools=None, options=None):
        self.chat_messages.append(list(messages))
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response

    async def stream(self, messages, tools=None, options=None, on_text=None):
        self.stream_messages.append(list(messages))
        if on_text is not None:
            on_text("final answer")
        return "final answer"


async def echo_handler(arguments):
    return "echo:" + str(arguments.get("value"))


def registry():
    result = ToolRegistry()
    result.add(
        ToolSpec(
            name="echo",
            description="",
            parameters={"type": "object", "properties": {}},
            handler=echo_handler,
        )
    )
    return result


class ToolLoopTests(unittest.IsolatedAsyncioTestCase):
    async def test_executes_tool_then_returns_model_answer(self):
        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("echo", {"value": "1"})],
                    raw={"role": "assistant", "content": "", "tool_calls": ["echo"]},
                ),
                LLMResponse(content="done", raw={"role": "assistant", "content": "done"}),
            ]
        )
        pieces = []
        messages = [{"role": "user", "content": "use echo"}]

        reply = await run_tool_loop(provider, registry(), messages, pieces.append)

        self.assertEqual(reply, "done")
        self.assertEqual(pieces, ["done"])
        self.assertIn(
            {
                "role": "tool",
                "tool_name": "echo",
                "content": f"{UNTRUSTED_TOOL_START}\necho:1\n{UNTRUSTED_TOOL_END}",
            },
            messages,
        )

    async def test_successful_result_includes_hint(self):
        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("echo", {"value": "1"})],
                    raw={"role": "assistant"},
                ),
                LLMResponse(content="done"),
            ]
        )
        messages = [{"role": "user", "content": "use echo"}]

        await run_tool_loop(
            provider,
            registry(),
            messages,
            lambda _piece: None,
            result_hint=lambda _name: "\nHINT",
        )

        self.assertEqual(
            messages[-1]["content"],
            f"{UNTRUSTED_TOOL_START}\necho:1\n{UNTRUSTED_TOOL_END}\nHINT",
        )

    async def test_context_overflow_compacts_and_retries(self):
        provider = ScriptedProvider(
            [
                LLMContextError("context length exceeded"),
                LLMResponse(content="after retry"),
            ]
        )
        messages = [{"role": "user", "content": "hi"}]
        pieces = []

        reply = await run_tool_loop(provider, registry(), messages, pieces.append)

        self.assertEqual(reply, "after retry")
        self.assertEqual(pieces, ["after retry"])
        self.assertEqual(len(provider.chat_messages), 2)

    async def test_round_limit_forces_final_answer(self):
        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("echo", {"value": "x"})],
                    raw={"role": "assistant"},
                )
            ]
        )
        messages = [{"role": "user", "content": "loop"}]

        reply = await run_tool_loop(
            provider, registry(), messages, lambda _piece: None, max_rounds=1
        )

        self.assertEqual(reply, "final answer")
        self.assertEqual(messages[-1], {"role": "user", "content": STOP_TOOL_MESSAGE})

    async def test_failure_streak_forces_honest_final_answer(self):
        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("missing", {})],
                    raw={"role": "assistant"},
                )
            ]
        )
        task = TaskState(objective="objective", intent="action")
        executor = TaskExecutor(
            registry(),
            task,
            retry_policy=RetryPolicy(max_retries=0, max_failure_streak=1),
        )
        pieces = []
        events = []
        messages = [{"role": "user", "content": "do it"}]

        reply = await run_tool_loop(
            provider,
            registry(),
            messages,
            pieces.append,
            executor=executor,
            audit_callback=lambda event, **fields: events.append((event, fields)),
        )

        self.assertTrue(reply.startswith("final answer"))
        self.assertIn("1 tool step did not complete successfully", reply)
        self.assertIn("final answer", pieces[0])
        self.assertIn("1 tool step did not complete successfully", "".join(pieces))
        self.assertIs(task.status, TaskStatus.FAILED)
        self.assertIn("consecutive", task.failure_reason)
        self.assertEqual(len(provider.chat_messages), 1)
        self.assertEqual(len(provider.stream_messages), 1)
        self.assertEqual(provider.stream_messages[0][-1]["content"], STOP_TOOL_MESSAGE)
        self.assertIn(
            "TRUSTED TASK STATUS", provider.stream_messages[0][-2]["content"]
        )
        self.assertEqual(events[-1][0], "final_claim_mismatch")

    async def test_false_success_claim_is_annotated(self):
        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("missing", {})],
                    raw={"role": "assistant"},
                ),
                LLMResponse(content="Everything worked!"),
            ]
        )
        task = TaskState(objective="objective", intent="action")
        executor = TaskExecutor(registry(), task)
        pieces = []

        reply = await run_tool_loop(
            provider,
            registry(),
            [{"role": "user", "content": "do it"}],
            pieces.append,
            executor=executor,
        )

        self.assertTrue(reply.startswith("Everything worked!"))
        self.assertIn("Note: 1 tool step did not complete successfully", reply)
        self.assertEqual(pieces, [reply])
        self.assertIs(task.status, TaskStatus.FAILED)

    async def test_honest_failure_reply_is_not_annotated(self):
        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("missing", {})],
                    raw={"role": "assistant"},
                ),
                LLMResponse(content="I couldn't complete it because the tool failed."),
            ]
        )
        task = TaskState(objective="objective", intent="action")
        executor = TaskExecutor(registry(), task)

        reply = await run_tool_loop(
            provider,
            registry(),
            [{"role": "user", "content": "do it"}],
            lambda _piece: None,
            executor=executor,
        )

        self.assertEqual(reply, "I couldn't complete it because the tool failed.")
        self.assertNotIn("Note:", reply)
        self.assertIs(task.status, TaskStatus.FAILED)


if __name__ == "__main__":
    unittest.main()
