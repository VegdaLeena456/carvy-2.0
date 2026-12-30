import asyncio
import unittest
from unittest.mock import AsyncMock

from carvy.brain.executor import TaskExecutor
from carvy.brain.recovery import RetryPolicy
from carvy.brain.task_state import StepStatus, TaskState, TaskStatus
from carvy.brain.verifier import DefaultVerifier, VerificationResult
from carvy.tools.base import ToolRegistry, ToolSpec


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


def make_task(**kwargs):
    return TaskState(objective="objective", intent="action", **kwargs)


def registry_with(
    name, handler, *, timeout_seconds=None, approval_callback=None
):
    registry = ToolRegistry(approval_callback=approval_callback)
    registry.add(
        ToolSpec(
            name=name,
            description="",
            parameters={"type": "object", "properties": {}},
            handler=handler,
            timeout_seconds=timeout_seconds,
        )
    )
    return registry


class ExecutorTests(unittest.IsolatedAsyncioTestCase):
    async def test_successful_step_is_recorded(self):
        task = make_task()
        executor = TaskExecutor(make_registry(), task)

        content = await executor.execute_tool("echo", {"value": "1"})

        self.assertEqual(content, "echo:1")
        self.assertEqual(task.completed_steps, 1)
        self.assertIs(task.steps[0].status, StepStatus.COMPLETED)
        self.assertTrue(task.steps[0].verification_ok)

    async def test_unknown_tool_is_rejected_without_execution(self):
        task = make_task()
        executor = TaskExecutor(make_registry(), task)

        content = await executor.execute_tool("missing", {})

        self.assertTrue(content.startswith("TOOL ERROR:"))
        self.assertIn("not available", content)
        self.assertEqual(task.failed_steps, 1)

    async def test_missing_required_argument_is_rejected(self):
        task = make_task()
        executor = TaskExecutor(make_registry(), task)

        content = await executor.execute_tool("echo", {})

        self.assertTrue(content.startswith("TOOL ERROR:"))
        self.assertIn("value", content)
        self.assertEqual(task.failed_steps, 1)

    async def test_non_object_arguments_are_rejected(self):
        task = make_task()
        executor = TaskExecutor(make_registry(), task)

        content = await executor.execute_tool("echo", ["not", "a", "dict"])

        self.assertTrue(content.startswith("TOOL ERROR:"))
        self.assertIn("object", content)

    async def test_verification_failure_is_recorded(self):
        task = make_task()
        verifier = DefaultVerifier()
        verifier.register(
            "echo",
            lambda name, arguments, text: VerificationResult.failed("looks wrong"),
        )
        executor = TaskExecutor(make_registry(), task, verifier=verifier)

        content = await executor.execute_tool("echo", {"value": "1"})

        self.assertIn("verification failed: looks wrong", content)
        self.assertIn("echo:1", content)
        self.assertIs(task.steps[0].status, StepStatus.FAILED)
        self.assertFalse(task.steps[0].verification_ok)
        self.assertEqual(task.steps[0].verification_reason, "looks wrong")

    async def test_step_limit_fails_task(self):
        task = make_task(max_steps=1)
        executor = TaskExecutor(make_registry(), task)

        await executor.execute_tool("echo", {"value": "1"})
        content = await executor.execute_tool("echo", {"value": "2"})

        self.assertTrue(content.startswith("TOOL ERROR:"))
        self.assertIn("step limit", content)
        self.assertIs(task.status, TaskStatus.FAILED)

    async def test_execute_steps_completes_task(self):
        task = make_task()
        executor = TaskExecutor(make_registry(), task)

        results = await executor.execute_steps([("echo", {"value": "1"})])

        self.assertEqual(results, ["echo:1"])
        self.assertIs(task.status, TaskStatus.COMPLETED)

    async def test_execute_steps_stops_on_error(self):
        task = make_task()
        executor = TaskExecutor(make_registry(), task)

        results = await executor.execute_steps(
            [("echo", {"value": "1"}), ("missing", {}), ("echo", {"value": "3"})]
        )

        self.assertEqual(len(results), 2)
        self.assertIs(task.status, TaskStatus.FAILED)

    async def test_execute_steps_can_continue_on_error(self):
        task = make_task()
        executor = TaskExecutor(make_registry(), task)

        results = await executor.execute_steps(
            [("missing", {}), ("echo", {"value": "3"})],
            stop_on_error=False,
        )

        self.assertEqual(len(results), 2)
        self.assertEqual(results[1], "echo:3")

    async def test_transient_failure_is_retried_and_recovers(self):
        calls = []

        async def flaky(arguments):
            calls.append(arguments)
            if len(calls) == 1:
                raise ConnectionError("connection refused")
            return "recovered"

        task = make_task()
        sleep = AsyncMock()
        events = []
        executor = TaskExecutor(
            registry_with("flaky", flaky),
            task,
            retry_policy=RetryPolicy(max_retries=1, delay_seconds=0.5),
            audit_callback=lambda event, **fields: events.append((event, fields)),
            sleep=sleep,
        )

        content = await executor.execute_tool("flaky", {})

        self.assertEqual(content, "recovered")
        self.assertEqual(len(calls), 2)
        self.assertEqual(task.retries, 1)
        self.assertEqual(task.steps[0].attempts, 2)
        self.assertIs(task.steps[0].status, StepStatus.COMPLETED)
        sleep.assert_awaited_once_with(0.5)
        self.assertEqual(
            [event for event, _fields in events],
            ["tool_retry", "tool_recovered"],
        )

    async def test_timeout_is_retried_then_recorded_as_failure(self):
        calls = []

        async def slow(arguments):
            calls.append(arguments)
            await asyncio.sleep(0.2)
            return "too late"

        task = make_task()
        executor = TaskExecutor(
            registry_with("slow", slow, timeout_seconds=0.01),
            task,
            retry_policy=RetryPolicy(max_retries=1, delay_seconds=0),
            sleep=AsyncMock(),
        )

        content = await executor.execute_tool("slow", {})

        self.assertTrue(content.startswith("TOOL ERROR:"))
        self.assertIn("timed out", content)
        self.assertEqual(len(calls), 2)
        self.assertEqual(task.retries, 1)
        self.assertEqual(task.failed_tool_steps, 1)
        self.assertEqual(task.steps[0].attempts, 2)
        self.assertIs(task.steps[0].status, StepStatus.FAILED)

    async def test_destructive_tool_is_not_retried(self):
        calls = []

        async def boom(arguments):
            calls.append(arguments)
            raise ConnectionError("connection refused")

        async def approve(_tool, _arguments):
            return True

        task = make_task()
        executor = TaskExecutor(
            registry_with(
                "delete_file", boom, approval_callback=approve
            ),
            task,
            retry_policy=RetryPolicy(max_retries=1, delay_seconds=0),
            sleep=AsyncMock(),
        )

        content = await executor.execute_tool("delete_file", {})

        self.assertTrue(content.startswith("TOOL ERROR:"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(task.retries, 0)
        self.assertEqual(task.failed_tool_steps, 1)

    async def test_retryable_verification_failure_is_retried(self):
        verifier = DefaultVerifier()
        decisions = iter(
            [
                VerificationResult.failed("empty result", retryable=True),
                VerificationResult.passed(),
            ]
        )
        verifier.register("echo", lambda *_args: next(decisions))
        task = make_task()
        executor = TaskExecutor(
            make_registry(),
            task,
            verifier=verifier,
            retry_policy=RetryPolicy(max_retries=1, delay_seconds=0),
            sleep=AsyncMock(),
        )

        content = await executor.execute_tool("echo", {"value": "1"})

        self.assertEqual(content, "echo:1")
        self.assertEqual(task.retries, 1)
        self.assertEqual(task.steps[0].attempts, 2)
        self.assertIs(task.steps[0].status, StepStatus.COMPLETED)

    async def test_failure_streak_stops_execution(self):
        task = make_task()
        executor = TaskExecutor(
            make_registry(),
            task,
            retry_policy=RetryPolicy(
                max_retries=0, max_failure_streak=2
            ),
        )

        results = await executor.execute_steps(
            [("missing", {}), ("missing", {}), ("echo", {"value": "3"})],
            stop_on_error=False,
        )

        self.assertEqual(len(results), 2)
        self.assertTrue(executor.should_stop)
        self.assertIs(task.status, TaskStatus.FAILED)
        self.assertIn("consecutive", task.failure_reason)


if __name__ == "__main__":
    unittest.main()
