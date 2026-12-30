import asyncio
import unittest

from carvy.tools.mcp import (
    MCPClient,
    MCPToolInfo,
    github_server_spec,
    mcp_tool_specs,
    notion_server_spec,
)


class FakeTool:
    def __init__(self, name, description="", schema=None):
        self.name = name
        self.description = description
        self.inputSchema = schema or {"type": "object", "properties": {}}


class FakeSession:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))

        class Result:
            content = [type("Item", (), {"text": f"{name}:{arguments}"})()]

        return Result()


class SlowSession(FakeSession):
    async def call_tool(self, name, arguments):
        await asyncio.sleep(0.2)
        return await super().call_tool(name, arguments)


class MCPTests(unittest.IsolatedAsyncioTestCase):
    def test_github_spec_includes_token(self):
        name, params = github_server_spec("gh-token")

        self.assertEqual(name, "github")
        self.assertEqual(params.env["GITHUB_PERSONAL_ACCESS_TOKEN"], "gh-token")

    def test_notion_spec_includes_headers(self):
        name, params = notion_server_spec("ntn-token")

        self.assertEqual(name, "notion")
        self.assertEqual(params.env["NOTION_TOKEN"], "ntn-token")
        self.assertIn("Bearer ntn-token", params.env["OPENAPI_MCP_HEADERS"])

    def test_allowlist_excludes_other_tools(self):
        specs = mcp_tool_specs(
            FakeSession(),
            [FakeTool("allowed"), FakeTool("blocked")],
            allowlist={"allowed"},
        )

        self.assertEqual([spec.name for spec in specs], ["allowed"])

    def test_exclude_removes_tools(self):
        specs = mcp_tool_specs(
            FakeSession(),
            [FakeTool("keep"), FakeTool("shutdown_browser")],
            exclude={"shutdown_browser"},
        )

        self.assertEqual([spec.name for spec in specs], ["keep"])

    async def test_tool_spec_calls_session(self):
        session = FakeSession()
        spec = mcp_tool_specs(session, [FakeTool("demo")])[0]

        result = await spec.handler({"value": 1})

        self.assertEqual(result, "demo:{'value': 1}")
        self.assertEqual(session.calls, [("demo", {"value": 1})])

    def test_tool_info_normalizes_schema(self):
        info = MCPToolInfo.from_tool(
            FakeTool("demo", "does things", {"type": "object", "properties": {}})
        )

        self.assertEqual(info.name, "demo")
        self.assertEqual(info.description, "does things")
        self.assertEqual(info.parameters["type"], "object")

    def test_client_specs_carry_server_name_and_timeout(self):
        client = MCPClient(
            FakeSession(),
            [FakeTool("demo")],
            name="notion",
            timeout_seconds=2.5,
        )

        specs = client.specs()

        self.assertEqual(specs[0].source, "notion")
        self.assertEqual(specs[0].timeout_seconds, 2.5)

    async def test_client_call_returns_text(self):
        client = MCPClient(FakeSession(), [FakeTool("demo")])

        result = await client.call("demo", {"value": 1})

        self.assertEqual(result, "demo:{'value': 1}")

    async def test_client_call_enforces_timeout(self):
        client = MCPClient(SlowSession(), [FakeTool("demo")], timeout_seconds=0.01)

        with self.assertRaises(asyncio.TimeoutError):
            await client.call("demo", {})


if __name__ == "__main__":
    unittest.main()
