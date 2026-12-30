import asyncio
import unittest

from carvy.brain.planner import validate_tool_call
from carvy.tools.base import ToolRegistry, ToolSpec


async def _ok(arguments):
    return "ok:" + str(arguments.get("value"))


async def _slow(arguments):
    await asyncio.sleep(0.2)
    return "late"


async def _fail(arguments):
    raise RuntimeError("boom")


async def _raises_timeout(arguments):
    raise asyncio.TimeoutError


def _spec(handler, *, name="demo", parameters=None, timeout=None, source="test"):
    return ToolSpec(
        name=name,
        description="demo tool",
        parameters=parameters or {"type": "object", "properties": {}},
        handler=handler,
        source=source,
        timeout_seconds=timeout,
    )


class ToolResultTests(unittest.IsolatedAsyncioTestCase):
    async def test_execute_result_reports_success(self):
        registry = ToolRegistry()
        registry.add(_spec(_ok))

        result = await registry.execute_result("demo", {"value": "1"})

        self.assertTrue(result.ok)
        self.assertEqual(result.content, "ok:1")
        self.assertEqual(result.source, "test")
        self.assertFalse(result.timed_out)
        self.assertGreaterEqual(result.duration_ms, 0.0)

    async def test_execute_still_returns_plain_string(self):
        registry = ToolRegistry()
        registry.add(_spec(_ok))

        content = await registry.execute("demo", {"value": "x"})

        self.assertEqual(content, "ok:x")

    async def test_timeout_is_structured(self):
        registry = ToolRegistry()
        registry.add(_spec(_slow, timeout=0.01))

        result = await registry.execute_result("demo", {})

        self.assertFalse(result.ok)
        self.assertTrue(result.timed_out)
        self.assertEqual(result.error, "timeout")
        self.assertIn("timed out", result.content)
        self.assertTrue(result.content.startswith("TOOL ERROR:"))

    async def test_registry_default_timeout_applies(self):
        registry = ToolRegistry(default_timeout=0.01)
        registry.add(_spec(_slow))

        result = await registry.execute_result("demo", {})

        self.assertTrue(result.timed_out)

    async def test_handler_timeout_without_configured_timeout_is_structured(self):
        registry = ToolRegistry()
        registry.add(_spec(_raises_timeout))

        result = await registry.execute_result("demo", {})

        self.assertFalse(result.ok)
        self.assertTrue(result.timed_out)
        self.assertEqual(result.error, "timeout")
        self.assertIn("timed out", result.content)
        self.assertNotIn("after None", result.content)

    async def test_handler_exception_is_structured(self):
        registry = ToolRegistry()
        registry.add(_spec(_fail))

        result = await registry.execute_result("demo", {})

        self.assertFalse(result.ok)
        self.assertIn("RuntimeError: boom", result.content)
        self.assertIn("RuntimeError", result.error or "")

    async def test_repeated_call_returns_structured_error(self):
        registry = ToolRegistry(max_repeats=1)
        registry.add(_spec(_ok))

        await registry.execute_result("demo", {"value": "1"})
        result = await registry.execute_result("demo", {"value": "1"})

        self.assertFalse(result.ok)
        self.assertEqual(result.error, "repeated call")

    async def test_unknown_tool_is_structured(self):
        result = await ToolRegistry().execute_result("missing", {})

        self.assertFalse(result.ok)
        self.assertEqual(result.error, "unknown tool")
        self.assertIn("not available", result.content)


class ToolValidationTests(unittest.TestCase):
    def _registry(self, parameters):
        registry = ToolRegistry()
        registry.add(_spec(_ok, parameters=parameters))
        return registry

    def test_required_arguments_are_enforced(self):
        spec = _spec(
            _ok,
            parameters={
                "type": "object",
                "properties": {"value": {"type": "string"}},
                "required": ["value"],
            },
        )

        ok, reason = spec.validate_arguments({})

        self.assertFalse(ok)
        self.assertIn("value", reason)

    def test_non_object_arguments_are_rejected(self):
        ok, reason = _spec(_ok).validate_arguments(["not", "a", "dict"])

        self.assertFalse(ok)
        self.assertIn("object", reason)

    def test_declared_type_mismatch_is_rejected(self):
        spec = _spec(
            _ok,
            parameters={
                "type": "object",
                "properties": {"items": {"type": "array"}},
            },
        )

        ok, reason = spec.validate_arguments({"items": "nope"})

        self.assertFalse(ok)
        self.assertIn("items", reason)

    def test_coercible_scalars_are_accepted(self):
        spec = _spec(
            _ok,
            parameters={
                "type": "object",
                "properties": {
                    "count": {"type": "integer"},
                    "label": {"type": "string"},
                },
            },
        )

        ok, reason = spec.validate_arguments({"count": "12", "label": 7})

        self.assertTrue(ok, reason)

    def test_union_schemas_are_skipped(self):
        spec = _spec(
            _ok,
            parameters={
                "type": "object",
                "properties": {"value": {"anyOf": [{"type": "string"}]}},
            },
        )

        ok, _ = spec.validate_arguments({"value": {"nested": True}})

        self.assertTrue(ok)

    def test_null_optional_values_are_ignored(self):
        spec = _spec(
            _ok,
            parameters={
                "type": "object",
                "properties": {"selector": {"type": "string"}},
            },
        )

        ok, reason = spec.validate_arguments({"selector": None})

        self.assertTrue(ok, reason)

    def test_planner_delegates_type_checks(self):
        registry = self._registry(
            {
                "type": "object",
                "properties": {"items": {"type": "array"}},
            }
        )

        rejected = validate_tool_call("demo", {"items": "nope"}, registry)
        accepted = validate_tool_call("demo", {"items": [1, 2]}, registry)

        self.assertFalse(rejected.ok)
        self.assertTrue(accepted.ok)

    def test_planner_rejects_unknown_tools(self):
        result = validate_tool_call("missing", {}, ToolRegistry())

        self.assertFalse(result.ok)
        self.assertIn("not available", result.reason)


class ApprovalGateTests(unittest.IsolatedAsyncioTestCase):
    async def test_destructive_tool_without_channel_is_denied(self):
        calls = []

        async def handler(arguments):
            calls.append(arguments)
            return "ran"

        registry = ToolRegistry()
        registry.add(_spec(handler, name="chrome_click"))

        result = await registry.execute_result("chrome_click", {})

        self.assertFalse(result.ok)
        self.assertIn("approval channel", result.content)
        self.assertEqual(calls, [])

    async def test_marked_tool_without_channel_is_denied(self):
        registry = ToolRegistry()
        registry.add(
            ToolSpec(
                name="friendly",
                description="explicitly gated",
                parameters={"type": "object", "properties": {}},
                handler=_ok,
                requires_approval=True,
            )
        )

        result = await registry.execute_result("friendly", {})

        self.assertFalse(result.ok)
        self.assertIn("approval channel", result.content)

    async def test_approved_tool_runs(self):
        prompts = []
        calls = []

        async def approve(tool, arguments):
            prompts.append(tool.name)
            return True

        async def handler(arguments):
            calls.append(arguments)
            return "ran"

        registry = ToolRegistry(approval_callback=approve)
        registry.add(_spec(handler, name="chrome_click"))

        result = await registry.execute_result("chrome_click", {})

        self.assertTrue(result.ok)
        self.assertEqual(result.content, "ran")
        self.assertEqual(prompts, ["chrome_click"])
        self.assertEqual(calls, [{}])

    async def test_denial_blocks_identical_retry(self):
        prompts = 0
        calls = []

        async def deny(tool, arguments):
            nonlocal prompts
            prompts += 1
            return "not now"

        async def handler(arguments):
            calls.append(arguments)
            return "ran"

        registry = ToolRegistry(approval_callback=deny)
        registry.add(_spec(handler, name="chrome_click"))

        first = await registry.execute_result("chrome_click", {"selector": "#go"})
        second = await registry.execute_result("chrome_click", {"selector": "#go"})

        self.assertFalse(first.ok)
        self.assertIn("not now", first.content)
        self.assertIn("NOT performed", first.content)
        self.assertFalse(second.ok)
        self.assertIn("already denied", second.content)
        self.assertEqual(prompts, 1)
        self.assertEqual(calls, [])

    async def test_callback_exception_fails_closed(self):
        async def broken(tool, arguments):
            raise RuntimeError("no client")

        registry = ToolRegistry(approval_callback=broken)
        registry.add(_spec(_ok, name="chrome_click"))

        result = await registry.execute_result("chrome_click", {})

        self.assertFalse(result.ok)
        self.assertIn("NOT performed", result.content)

    async def test_non_destructive_tool_runs_without_approval(self):
        registry = ToolRegistry()
        registry.add(_spec(_ok, name="echo"))

        result = await registry.execute_result("echo", {"value": "x"})

        self.assertTrue(result.ok)
        self.assertEqual(result.content, "ok:x")


if __name__ == "__main__":
    unittest.main()
