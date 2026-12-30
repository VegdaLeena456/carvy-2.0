import asyncio
import unittest

from carvy.core.approval import (
    REDACTED,
    ApprovalManager,
    describe_tool,
    preview_arguments,
)
from carvy.tools.policy import is_destructive_tool


async def _wait_until(predicate, timeout=2.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition was not met in time")
        await asyncio.sleep(0.005)


class ApprovalManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_approve_round_trip(self):
        sent = []

        async def send(payload):
            sent.append(payload)

        manager = ApprovalManager(send, timeout_seconds=5, id_factory=lambda: "req-1")
        task = asyncio.create_task(
            manager.request(
                "chrome_click", {"selector": "#go"}, source="chrome_extension"
            )
        )
        await _wait_until(lambda: bool(sent))

        self.assertEqual(manager.pending_count, 1)
        self.assertEqual(sent[0]["type"], "approval_request")
        self.assertEqual(sent[0]["id"], "req-1")
        self.assertEqual(sent[0]["tool"], "chrome_click")

        self.assertTrue(manager.resolve("req-1", True))
        decision = await task

        self.assertTrue(decision.approved)
        self.assertEqual(decision.request_id, "req-1")
        self.assertEqual(decision.reason, "approved")
        self.assertEqual(
            [payload["type"] for payload in sent],
            ["approval_request", "approval_result"],
        )
        self.assertTrue(sent[-1]["approved"])
        self.assertEqual(manager.pending_count, 0)

    async def test_deny_round_trip(self):
        sent = []

        async def send(payload):
            sent.append(payload)

        manager = ApprovalManager(send, timeout_seconds=5, id_factory=lambda: "req-2")
        task = asyncio.create_task(manager.request("chrome_type", {}))
        await _wait_until(lambda: bool(sent))

        self.assertTrue(manager.resolve("req-2", False))
        decision = await task

        self.assertFalse(decision.approved)
        self.assertEqual(decision.reason, "user denied")
        self.assertFalse(manager.resolve("req-2", True))

    async def test_timeout_fails_closed(self):
        sent = []

        async def send(payload):
            sent.append(payload)

        manager = ApprovalManager(send, timeout_seconds=0.05, id_factory=lambda: "t")

        decision = await manager.request("chrome_click", {})

        self.assertFalse(decision.approved)
        self.assertEqual(decision.reason, "approval timed out")
        self.assertEqual(manager.pending_count, 0)
        self.assertFalse(sent[-1]["approved"])

    async def test_no_channel_fails_closed(self):
        decision = await ApprovalManager().request("chrome_click", {})

        self.assertFalse(decision.approved)
        self.assertEqual(decision.reason, "no approval channel")

    async def test_cancel_all_denies_pending(self):
        sent = []

        async def send(payload):
            sent.append(payload)

        manager = ApprovalManager(send, timeout_seconds=5, id_factory=lambda: "c")
        task = asyncio.create_task(manager.request("chrome_click", {}))
        await _wait_until(lambda: manager.pending_count == 1)

        manager.cancel_all("test")

        decision = await task
        self.assertFalse(decision.approved)
        self.assertEqual(manager.pending_count, 0)

    async def test_as_callback_uses_spec_metadata(self):
        sent = []

        async def send(payload):
            sent.append(payload)

        manager = ApprovalManager(send, timeout_seconds=5, id_factory=lambda: "s")

        class Spec:
            name = "chrome_click"
            source = "chrome_extension"

        task = asyncio.create_task(manager.as_callback(Spec(), {}))
        await _wait_until(lambda: bool(sent))
        manager.resolve("s", True)
        decision = await task

        self.assertTrue(decision.approved)
        self.assertEqual(sent[0]["tool"], "chrome_click")
        self.assertEqual(sent[0]["source"], "chrome_extension")


class ApprovalIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_registry_waits_for_manager_decision(self):
        from carvy.tools.base import ToolRegistry, ToolSpec

        sent = []

        async def send(payload):
            sent.append(payload)

        manager = ApprovalManager(send, timeout_seconds=5, id_factory=lambda: "i")
        calls = []

        async def handler(arguments):
            calls.append(arguments)
            return "ran"

        registry = ToolRegistry(approval_callback=manager.as_callback)
        registry.add(
            ToolSpec(
                name="chrome_click",
                description="click",
                parameters={"type": "object", "properties": {}},
                handler=handler,
            )
        )

        task = asyncio.create_task(registry.execute("chrome_click", {"selector": "#x"}))
        await _wait_until(lambda: bool(sent))
        manager.resolve("i", True)

        result = await task

        self.assertEqual(result, "ran")
        self.assertEqual(calls, [{"selector": "#x"}])


class ApprovalContentTests(unittest.TestCase):
    def test_preview_redacts_sensitive_keys(self):
        preview = preview_arguments(
            {
                "token": "super-secret",
                "Authorization": "Bearer abc",
                "nested": {"password": "hunter2", "title": "Hello"},
                "page_size": 10,
            }
        )

        self.assertEqual(preview["token"], REDACTED)
        self.assertEqual(preview["Authorization"], REDACTED)
        self.assertEqual(preview["nested"]["password"], REDACTED)
        self.assertEqual(preview["nested"]["title"], "Hello")
        self.assertEqual(preview["page_size"], 10)

    def test_preview_truncates_long_values_and_lists(self):
        preview = preview_arguments(
            {"body": "x" * 500, "items": list(range(20))}
        )

        self.assertLessEqual(len(preview["body"]), 300)
        self.assertTrue(preview["body"].endswith("..."))
        self.assertEqual(len(preview["items"]), 12)

    def test_describe_notion_and_browser_actions(self):
        self.assertIn(
            "delete",
            describe_tool("API-delete-a-block", "notion", {}).lower(),
        )
        self.assertIn(
            "Notion",
            describe_tool("API-post-page", "notion", {}),
        )
        self.assertIn(
            "submit",
            describe_tool("chrome_type", "chrome_extension", {"submit": True}),
        )
        self.assertIn(
            "GitHub",
            describe_tool("create_issue", "github", {}),
        )
        self.assertIn(
            "unknown_tool",
            describe_tool("unknown_tool", "local", {}),
        )


class DestructivePolicyTests(unittest.TestCase):
    def test_mutating_tools_need_approval(self):
        for name in (
            "chrome_click",
            "chrome_type",
            "chrome_press_key",
            "chrome_close_tab",
            "browser_press_key",
            "browser_file_upload",
            "browser_handle_dialog",
            "API-patch-page",
            "API-delete-a-block",
            "API-post-page",
            "API-update-page-markdown",
            "github_create_issue",
            "github_push_files",
            "transfer_funds",
        ):
            with self.subTest(name=name):
                self.assertTrue(is_destructive_tool(name))

    def test_read_only_tools_do_not_need_approval(self):
        for name in (
            "chrome_get_active_tab",
            "chrome_list_tabs",
            "chrome_open_url",
            "chrome_scroll",
            "chrome_go_back",
            "chrome_switch_tab",
            "chrome_search_web",
            "API-post-search",
            "API-retrieve-page-markdown",
            "API-get-block-children",
            "API-query-data-source",
            "browser_navigate",
            "browser_take_screenshot",
            "echo",
        ):
            with self.subTest(name=name):
                self.assertFalse(is_destructive_tool(name))


if __name__ == "__main__":
    unittest.main()
