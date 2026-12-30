"""Tool discovery: collect tool specs from independent sources.

Sources are anything with a ``name`` and an async ``discover()`` returning tool
specs. This lets local tools, the Chrome extension, MCP servers, and future
integrations register uniformly without the core knowing their details.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Iterable, Protocol

from .base import AuditCallback, ToolRegistry, ToolSpec

logger = logging.getLogger("carvy.tools")


class ToolSource(Protocol):
    name: str

    async def discover(self) -> Iterable[ToolSpec]:
        ...


@dataclass
class StaticToolSource:
    """A source that always returns a fixed set of specs."""

    name: str
    tools: list[ToolSpec]

    async def discover(self) -> Iterable[ToolSpec]:
        return list(self.tools)


@dataclass
class CallableToolSource:
    """A source backed by a sync/async factory."""

    name: str
    factory: Callable[[], Iterable[ToolSpec] | Awaitable[Iterable[ToolSpec]]]

    async def discover(self) -> Iterable[ToolSpec]:
        produced = self.factory()
        if hasattr(produced, "__await__"):
            produced = await produced  # type: ignore[assignment]
        return list(produced)  # type: ignore[arg-type]


@dataclass
class DiscoveryResult:
    tools: list[ToolSpec] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class ToolDiscovery:
    """Aggregate specs from several sources with duplicate detection."""

    def __init__(self, sources: Iterable[ToolSource] | None = None) -> None:
        self._sources: list[ToolSource] = list(sources or [])

    def add_source(self, source: ToolSource) -> ToolSource:
        self._sources.append(source)
        return source

    @property
    def sources(self) -> list[ToolSource]:
        return list(self._sources)

    async def discover(self) -> DiscoveryResult:
        result = DiscoveryResult()
        seen: dict[str, ToolSpec] = {}

        for source in self._sources:
            source_name = getattr(source, "name", type(source).__name__)
            try:
                tools = list(await source.discover())
            except Exception as exc:
                warning = (
                    f"tool source '{source_name}' failed: {type(exc).__name__}: {exc}"
                )
                result.warnings.append(warning)
                logger.warning("tool_source_failed source=%s error=%s", source_name, exc)
                continue

            for tool in tools:
                if not isinstance(tool, ToolSpec) or not tool.name:
                    result.warnings.append(
                        f"tool source '{source_name}' returned an invalid tool spec"
                    )
                    continue
                if tool.name in seen:
                    previous = seen[tool.name].source
                    result.warnings.append(
                        f"duplicate tool '{tool.name}' from '{source_name}' "
                        f"overrides '{previous}'; last one wins"
                    )
                    logger.warning(
                        "tool_duplicate name=%s source=%s previous=%s",
                        tool.name,
                        source_name,
                        previous,
                    )
                seen[tool.name] = tool

        result.tools = list(seen.values())
        logger.info(
            "tool_discovery sources=%d tools=%d warnings=%d",
            len(self._sources),
            len(result.tools),
            len(result.warnings),
        )
        return result

    async def build_registry(
        self,
        *,
        audit_callback: AuditCallback | None = None,
        default_timeout: float | None = None,
        max_repeats: int = 2,
    ) -> tuple[ToolRegistry, list[str]]:
        result = await self.discover()
        registry = ToolRegistry(
            max_repeats=max_repeats,
            audit_callback=audit_callback,
            default_timeout=default_timeout,
        )
        registry.extend(result.tools)
        return registry, result.warnings


def specs_from_sources(*sources: ToolSource) -> ToolDiscovery:
    """Convenience constructor for a discovery over the given sources."""
    return ToolDiscovery(sources)


def named_specs(tools: Iterable[ToolSpec]) -> dict[str, ToolSpec]:
    """Index specs by name (last wins), useful for debugging/auditing."""
    return {tool.name: tool for tool in tools}


def source_summary(discovery: ToolDiscovery) -> list[dict[str, Any]]:
    """Describe configured sources without running them (for diagnostics)."""
    return [
        {"name": getattr(source, "name", type(source).__name__)}
        for source in discovery.sources
    ]
