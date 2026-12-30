import unittest

from carvy.tools.base import ToolSpec
from carvy.tools.discovery import (
    CallableToolSource,
    StaticToolSource,
    ToolDiscovery,
    named_specs,
    source_summary,
)


async def _handler(arguments):
    return "ok"


def _spec(name, source="local"):
    return ToolSpec(
        name=name,
        description=name,
        parameters={"type": "object", "properties": {}},
        handler=_handler,
        source=source,
    )


class FailingSource:
    name = "broken"

    async def discover(self):
        raise RuntimeError("cannot connect")


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_collects_tools_from_multiple_sources(self):
        discovery = ToolDiscovery(
            [
                StaticToolSource("local", [_spec("alpha")]),
                StaticToolSource("ext", [_spec("beta", source="ext")]),
            ]
        )

        result = await discovery.discover()

        self.assertEqual([tool.name for tool in result.tools], ["alpha", "beta"])
        self.assertEqual(result.warnings, [])

    async def test_duplicate_names_warn_and_last_wins(self):
        discovery = ToolDiscovery(
            [
                StaticToolSource("first", [_spec("same", source="first")]),
                StaticToolSource("second", [_spec("same", source="second")]),
            ]
        )

        result = await discovery.discover()

        self.assertEqual(len(result.tools), 1)
        self.assertEqual(result.tools[0].source, "second")
        self.assertTrue(any("duplicate" in warning for warning in result.warnings))

    async def test_failing_source_is_reported_not_raised(self):
        discovery = ToolDiscovery(
            [FailingSource(), StaticToolSource("local", [_spec("alpha")])]
        )

        result = await discovery.discover()

        self.assertEqual([tool.name for tool in result.tools], ["alpha"])
        self.assertTrue(any("broken" in warning for warning in result.warnings))

    async def test_build_registry_returns_usable_registry(self):
        discovery = ToolDiscovery(
            [StaticToolSource("local", [_spec("alpha")])]
        )

        registry, warnings = await discovery.build_registry(default_timeout=5)

        self.assertEqual(registry.names, ["alpha"])
        self.assertEqual(registry.default_timeout, 5)
        self.assertEqual(warnings, [])
        self.assertEqual(await registry.execute("alpha", {}), "ok")

    async def test_callable_source_supports_sync_factory(self):
        discovery = ToolDiscovery(
            [CallableToolSource("dynamic", lambda: [_spec("alpha")])]
        )

        result = await discovery.discover()

        self.assertEqual([tool.name for tool in result.tools], ["alpha"])

    async def test_helpers_index_and_describe_sources(self):
        discovery = ToolDiscovery([StaticToolSource("local", [])])
        result = await discovery.discover()

        self.assertEqual(named_specs([_spec("alpha")])["alpha"].name, "alpha")
        self.assertEqual(source_summary(discovery), [{"name": "local"}])


if __name__ == "__main__":
    unittest.main()
