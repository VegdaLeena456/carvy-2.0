"""Specialist workers that run delegated subtasks and report back to Carvy."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Callable

from carvy.brain import TaskExecutor, TaskState
from carvy.core.tool_loop import run_tool_loop
from carvy.llm.base import LLMProvider
from carvy.tools.base import ToolRegistry, ToolSpec

WORKER_REPORT_MAX_CHARS = 8000


@dataclass(frozen=True)
class WorkerAgent:
    id: str
    name: str
    description: str
    system_prompt: str
    max_rounds: int = 4
    tool_mode: str = "none"  # none | browser | github | notion


WORKER_AGENTS: tuple[WorkerAgent, ...] = (
    WorkerAgent(
        id="researcher",
        name="Research Worker",
        description="Searches and reads web pages, then returns concise verified findings with URLs.",
        system_prompt=(
            "You are Carvy's Research Worker. Investigate the delegated task using "
            "the web/browser tools available to you. Prefer reading pages over "
            "guessing. Return a concise report with the key facts and source URLs. "
            "Do not claim anything you did not observe. Do not close the browser."
        ),
        max_rounds=6,
        tool_mode="browser",
    ),
    WorkerAgent(
        id="browser",
        name="Browser Worker",
        description="Operates the user's Chrome/browser to navigate, search, type, click, and verify results.",
        system_prompt=(
            "You are Carvy's Browser Worker. Carry out the delegated browser task "
            "step by step with the browser tools available to you (Chrome "
            "extension or the controlled Playwright profile). Verify each action "
            "by reading the page before reporting. Keep the current page unless a "
            "new tab is explicitly requested, and never claim access to a tab you "
            "cannot observe. Return a clear report of what you did and what the "
            "page now shows."
        ),
        max_rounds=8,
        tool_mode="browser",
    ),
    WorkerAgent(
        id="computer",
        name="Computer Worker",
        description="Controls desktop apps, windows, mouse, keyboard, clipboard, and screenshots when explicitly permitted.",
        system_prompt=(
            "You are Carvy's Computer Worker. Carry out the delegated desktop "
            "task with the computer tools. Inspect open windows first, stay "
            "within the user's explicit task, never perform destructive or "
            "sensitive actions without approval, and verify the result with a "
            "screenshot or window check before reporting."
        ),
        max_rounds=8,
        tool_mode="computer",
    ),
    WorkerAgent(
        id="github",
        name="GitHub Worker",
        description="Handles delegated GitHub operations with the available GitHub tools.",
        system_prompt=(
            "You are Carvy's GitHub Worker. Complete the delegated GitHub task "
            "with the available tools, verify results, and report exactly what "
            "changed. Ask for approval before destructive actions."
        ),
        max_rounds=6,
        tool_mode="github",
    ),
    WorkerAgent(
        id="notion",
        name="Notion Worker",
        description="Handles delegated Notion search, reading, and updates.",
        system_prompt=(
            "You are Carvy's Notion Worker. Complete the delegated Notion task "
            "with the available tools, verify the result, and report what you "
            "found or changed. Ask for approval before destructive actions."
        ),
        max_rounds=6,
        tool_mode="notion",
    ),
    WorkerAgent(
        id="coder",
        name="Coding Worker",
        description="Analyzes code, designs fixes, and drafts implementation plans without external tools.",
        system_prompt=(
            "You are Carvy's Coding Worker. Analyze the delegated engineering "
            "task carefully and return concrete, accurate guidance or code. "
            "Be concise, state assumptions, and do not use tools."
        ),
        max_rounds=1,
        tool_mode="none",
    ),
    WorkerAgent(
        id="writer",
        name="Writing Worker",
        description="Drafts and edits text, summaries, emails, and responses.",
        system_prompt=(
            "You are Carvy's Writing Worker. Produce polished text for the "
            "delegated task in a clear, concise style. Return only the useful "
            "result and notes the coordinator needs."
        ),
        max_rounds=1,
        tool_mode="none",
    ),
)
WORKERS_BY_ID = {agent.id: agent for agent in WORKER_AGENTS}


def _browser_tool_allowed(name: str, spec: ToolSpec) -> bool:
    if name in {
        "close_browser",
        "shutdown_browser",
        "upload_file",
        "chrome_close_tab",
    }:
        return False
    if name.startswith("chrome_"):
        return True
    return spec.source == "browser"


def _tool_matches(agent: WorkerAgent, name: str, spec: ToolSpec) -> bool:
    if name.startswith("delegate_"):
        return False
    if agent.tool_mode == "browser":
        return _browser_tool_allowed(name, spec)
    if agent.tool_mode == "github":
        return spec.source == "github" or name.startswith("github")
    if agent.tool_mode == "notion":
        return spec.source == "notion" or "notion" in name
    if agent.tool_mode == "computer":
        return spec.source == "computer" or name.startswith("computer_")
    return False


def _record_report(
    worker: WorkerAgent,
    status: str,
    summary: str,
    details: dict[str, Any] | None = None,
    mission_id: str | None = None,
) -> None:
    if not mission_id:
        return
    try:
        from carvy.mission import get_mission_manager

        get_mission_manager().record_worker_report(
            mission_id,
            worker.id,
            summary,
            status=status,
            details=details or {},
        )
    except Exception:
        pass


async def _complete_plain(
    provider: LLMProvider, messages: list[dict[str, Any]]
) -> str:
    try:
        response = await provider.chat(messages=messages, tools=None)
        return response.content or ""
    except NotImplementedError:
        return await provider.stream(messages=messages, on_text=lambda _piece: None)


async def run_worker_agent(
    worker_id: str,
    task: str,
    *,
    registry: ToolRegistry,
    provider: LLMProvider,
    context: str = "",
    mission_id: str | None = None,
    audit_callback: Callable[..., None] | None = None,
) -> str:
    """Run one specialist worker on a self-contained task and report back."""
    agent = WORKERS_BY_ID.get(str(worker_id or "").strip().lower())
    if agent is None:
        return (
            "TOOL ERROR: unknown worker '"
            f"{worker_id}'. Available workers: {', '.join(WORKERS_BY_ID)}."
        )
    clean_task = str(task or "").strip()
    if not clean_task:
        return "TOOL ERROR: a worker task description is required."

    scoped = (
        registry.subset(lambda name, spec: _tool_matches(agent, name, spec))
        if agent.tool_mode != "none"
        else ToolRegistry()
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": agent.system_prompt},
        {
            "role": "user",
            "content": f"Delegated task:\n{clean_task}"
            + (f"\n\nContext from coordinator:\n{context.strip()}" if context.strip() else ""),
        },
    ]

    try:
        if len(scoped) > 0:
            task_state = TaskState(
                objective=clean_task[:500], intent="worker", max_steps=max(2, agent.max_rounds)
            )
            executor = TaskExecutor(
                scoped,
                task_state,
                audit_callback=audit_callback,
                mission_id=mission_id,
            )
            result = await run_tool_loop(
                provider,
                scoped,
                messages,
                lambda _piece: None,
                max_rounds=agent.max_rounds,
                max_tool_result_chars=6000,
                executor=executor,
                audit_callback=audit_callback,
            )
        else:
            result = await _complete_plain(provider, messages)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        message = f"TOOL ERROR: worker '{agent.id}' failed: {type(exc).__name__}: {exc}"
        _record_report(
            agent,
            "failed",
            message[:500],
            {"toolsAvailable": len(scoped)},
            mission_id,
        )
        return message

    cleaned = (result or "").strip()
    if not cleaned:
        cleaned = f"TOOL ERROR: worker '{agent.id}' returned an empty report."
    cleaned = cleaned[:WORKER_REPORT_MAX_CHARS]
    _record_report(
        agent,
        "completed",
        cleaned[:500],
        {"toolsAvailable": len(scoped), "reportChars": len(cleaned)},
        mission_id,
    )
    return f"[Worker report — {agent.name}]\n{cleaned}"


def available_workers(registry: ToolRegistry) -> list[str]:
    names: list[str] = []
    for agent in WORKER_AGENTS:
        if agent.tool_mode == "none":
            names.append(agent.id)
            continue
        if any(_tool_matches(agent, name, spec) for name, spec in _registry_items(registry)):
            names.append(agent.id)
    return names


def _registry_items(registry: ToolRegistry) -> list[tuple[str, ToolSpec]]:
    items: list[tuple[str, ToolSpec]] = []
    for name in registry.names:
        spec = registry.spec(name)
        if spec is not None:
            items.append((name, spec))
    return items


def delegate_worker_tool(
    registry: ToolRegistry,
    *,
    provider: LLMProvider,
    mission_id: str | None = None,
    audit_callback: Callable[..., None] | None = None,
) -> ToolSpec | None:
    """Build the coordinator tool that delegates to independent workers."""
    workers = available_workers(registry)
    if not workers:
        return None
    descriptions = "; ".join(
        f"{worker_id}: {WORKERS_BY_ID[worker_id].description}"
        for worker_id in workers
    )

    async def handler(arguments: dict[str, Any]) -> str:
        return await run_worker_agent(
            str(arguments.get("worker") or ""),
            str(arguments.get("task") or ""),
            registry=registry,
            provider=provider,
            context=str(arguments.get("context") or ""),
            mission_id=mission_id,
            audit_callback=audit_callback,
        )

    return ToolSpec(
        name="delegate_to_worker",
        description=(
            "Delegate a self-contained subtask to an independent specialist "
            "worker agent and get its report back. Use for complex tasks or "
            "work that benefits from a specialist focusing on one part. "
            f"Workers: {descriptions}"
        ),
        parameters={
            "type": "object",
            "properties": {
                "worker": {
                    "type": "string",
                    "enum": workers,
                    "description": "Which specialist worker to delegate to.",
                },
                "task": {
                    "type": "string",
                    "description": "Clear, self-contained task for the worker.",
                },
                "context": {
                    "type": "string",
                    "description": "Optional context the worker needs.",
                },
            },
            "required": ["worker", "task"],
        },
        handler=handler,
        source="local",
    )
