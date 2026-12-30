"""Mission Control service: lifecycle, persistence, events, and approvals."""

from __future__ import annotations

import asyncio
import threading
import uuid
from pathlib import Path
from typing import Any

from carvy.core.approval import preview_arguments

from .models import (
    ACTIVE_STATUSES,
    LIFECYCLE,
    MissionNotFound,
    MissionRegion,
    MissionStatus,
    InvalidTransition,
    can_transition,
    is_terminal,
    now,
    region_for,
)
from .store import MissionStore

STATUS_EVENT_TYPES: dict[str, tuple[str, str, str]] = {
    MissionStatus.CREATED.value: (
        "mission_created",
        MissionRegion.REASONING.value,
        "Mission created",
    ),
    MissionStatus.UNDERSTANDING.value: (
        "understanding_started",
        MissionRegion.REASONING.value,
        "Understanding the request",
    ),
    MissionStatus.PLANNING.value: (
        "planning_started",
        MissionRegion.PLANNING.value,
        "Building an execution plan",
    ),
    MissionStatus.WAITING_FOR_APPROVAL.value: (
        "approval_waiting",
        MissionRegion.EXECUTION.value,
        "Waiting for approval",
    ),
    MissionStatus.EXECUTING.value: (
        "execution_started",
        MissionRegion.EXECUTION.value,
        "Executing the plan",
    ),
    MissionStatus.COMPLETED.value: (
        "task_completed",
        MissionRegion.EXECUTION.value,
        "Mission completed",
    ),
    MissionStatus.FAILED.value: (
        "task_failed",
        MissionRegion.EXECUTION.value,
        "Mission failed",
    ),
    MissionStatus.PAUSED.value: (
        "task_paused",
        MissionRegion.EXECUTION.value,
        "Mission paused",
    ),
    MissionStatus.CANCELLED.value: (
        "task_cancelled",
        MissionRegion.EXECUTION.value,
        "Mission cancelled",
    ),
}

STEP_STATUSES = frozenset({"running", "completed", "failed", "skipped"})

AGENT_DEFINITIONS: tuple[dict[str, str], ...] = (
    {
        "id": "reasoning",
        "name": "Reasoning Agent",
        "region": MissionRegion.REASONING.value,
        "role": "Interprets intent, evaluates context, and checks safety.",
    },
    {
        "id": "planning",
        "name": "Planning Agent",
        "region": MissionRegion.PLANNING.value,
        "role": "Selects skills, tools, and execution strategy.",
    },
    {
        "id": "memory",
        "name": "Memory Agent",
        "region": MissionRegion.MEMORY.value,
        "role": "Recalls saved facts and preferences for context.",
    },
    {
        "id": "personality",
        "name": "Personality Agent",
        "region": MissionRegion.PERSONALITY.value,
        "role": "Adapts tone and communication style safely.",
    },
    {
        "id": "execution",
        "name": "Execution Agent",
        "region": MissionRegion.EXECUTION.value,
        "role": "Runs tools, approvals, retries, and verification.",
    },
)

AGENT_BY_REGION = {agent["region"]: agent["id"] for agent in AGENT_DEFINITIONS}

AGENT_BY_STATUS = {
    MissionStatus.CREATED.value: "reasoning",
    MissionStatus.UNDERSTANDING.value: "reasoning",
    MissionStatus.PLANNING.value: "planning",
    MissionStatus.WAITING_FOR_APPROVAL.value: "execution",
    MissionStatus.EXECUTING.value: "execution",
}


def failure_recovery(
    category: str, message: str, retryable: bool
) -> tuple[str, str]:
    """Return a plain-language root cause and safe recovery suggestion."""
    category_l = (category or "error").lower()
    text = (message or "unknown error").lower()
    if category_l == "timeout" or "timed out" in text:
        return (
            "The operation exceeded its time limit before returning a result.",
            "Retry with a narrower request or verify the service is reachable before trying again.",
        )
    if category_l in {"validation", "invalid_arguments"}:
        return (
            "The tool rejected the supplied arguments before execution.",
            "Review the required fields and adjust the request before retrying.",
        )
    if category_l == "verification" or "verification" in text:
        return (
            "The tool returned a result that did not pass verification.",
            "Inspect the result and retry only after confirming the intended change.",
        )
    if category_l in {"approval_denied", "denied", "approval"}:
        return (
            "The action was not authorized by the user.",
            "Ask for explicit approval or choose a non-destructive alternative.",
        )
    if category_l == "interrupted":
        return (
            "The backend restarted before the mission finished.",
            "Retry the mission; completed work and history remain available.",
        )
    if category_l in {"backend_error", "empty_response", "task_failure"}:
        return (
            "The assistant could not complete the task reliably.",
            "Check the model connection or backend logs, then retry the mission.",
        )
    if category_l == "disconnected":
        return (
            "The client connection closed while the mission was running.",
            "Reconnect and retry the mission to finish the remaining work.",
        )
    if any(word in text for word in ("network", "connection", "unreachable")):
        return (
            "A required service could not be reached.",
            "Check connectivity and service credentials, then retry.",
        )
    return (
        "The tool reported an error while executing the step.",
        "Inspect the error details, adjust inputs if needed, and retry when safe."
        if retryable
        else "Review the error details before deciding on a manual retry.",
    )


def approval_scope(tool: str, source: str) -> list[str]:
    """Describe the permission surface a tool approval would grant."""
    name = (tool or "").lower()
    src = (source or "local").lower()
    scopes: list[str] = []
    if src in {"browser", "chrome"} or name.startswith("chrome_") or "browser" in name:
        scopes.append("browser:control")
    if src == "computer" or name.startswith("computer_"):
        scopes.append("computer:control")
    if src == "notion" or "notion" in name:
        scopes.append("notion:write" if any(w in name for w in ("create", "update", "delete", "append", "patch", "archive")) else "notion:read")
    if src == "github" or "github" in name:
        scopes.append("github:write" if any(w in name for w in ("create", "update", "delete", "merge", "push", "comment", "issue")) else "github:read")
    if any(word in name for word in ("delete", "remove", "write", "create", "update", "send", "post")):
        scopes.append("data:modify")
    if not scopes:
        scopes.append("tool:execute")
    return scopes


class MissionControlManager:
    def __init__(self, store: MissionStore | str | Path) -> None:
        self.store = store if isinstance(store, MissionStore) else MissionStore(store)
        self._lock = threading.RLock()
        self._subscribers_lock = threading.Lock()
        self._subscribers: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = {}
        self._approval_resolvers: dict[str, Any] = {}
        self._approval_tasks: dict[str, str] = {}

    @property
    def subscriber_count(self) -> int:
        with self._subscribers_lock:
            return len(self._subscribers)

    def subscribe(self, loop: asyncio.AbstractEventLoop | None = None) -> tuple[str, asyncio.Queue]:
        token = uuid.uuid4().hex
        queue: asyncio.Queue = asyncio.Queue(maxsize=500)
        active_loop = loop or asyncio.get_running_loop()
        with self._subscribers_lock:
            self._subscribers[token] = (active_loop, queue)
        return token, queue

    def unsubscribe(self, token: str) -> None:
        with self._subscribers_lock:
            self._subscribers.pop(token, None)

    def _publish(self, message: dict[str, Any]) -> None:
        with self._subscribers_lock:
            subscribers = list(self._subscribers.values())
        for loop, queue in subscribers:
            try:
                loop.call_soon_threadsafe(self._offer, loop, queue, message)
            except RuntimeError:
                continue

    @staticmethod
    def _offer(loop: asyncio.AbstractEventLoop, queue: asyncio.Queue, message: dict[str, Any]) -> None:
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(message)
        except asyncio.QueueFull:
            pass

    def _event(
        self,
        task_id: str | None,
        event_type: str,
        region: str,
        message: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        timestamp = now()
        event = self.store.add_event(
            {
                "mission_id": task_id,
                "type": event_type,
                "region": region,
                "message": message,
                "payload": payload or {},
                "created_at": timestamp,
            }
        )
        if task_id:
            task_row = self.store.get_task_row(task_id)
            if task_row is not None:
                self.store.update_task(
                    task_id,
                    current_action=(message or event_type)[:240],
                    assigned_agent=AGENT_BY_REGION.get(
                        region, task_row.get("assignedAgent") or "reasoning"
                    ),
                    updated_at=timestamp,
                )
        if self.subscriber_count:
            message_payload: dict[str, Any] = {
                "type": "mission_event",
                "event": event,
                "stats": self.stats(),
                "agents": self.agents(),
            }
            if task_id:
                message_payload["task"] = self.store.get_task(task_id, include_events=False)
            self._publish(message_payload)
        return event

    def create_task(
        self,
        objective: str,
        *,
        intent: str = "",
        source: str = "chat",
        retry_of: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        clean_objective = (objective or "").strip()
        if not clean_objective:
            raise ValueError("objective is required")
        task_id = uuid.uuid4().hex
        timestamp = now()
        with self._lock:
            self.store.create_task(
                {
                    "id": task_id,
                    "objective": clean_objective,
                    "intent": intent,
                    "source": source,
                    "status": MissionStatus.CREATED.value,
                    "retry_of": retry_of,
                    "created_at": timestamp,
                    "updated_at": timestamp,
                    "metadata": metadata or {},
                }
            )
            self._event(
                task_id,
                "mission_created",
                MissionRegion.REASONING.value,
                f"Mission created: {clean_objective[:80]}",
                {"source": source, "retryOf": retry_of, "intent": intent},
            )
            return self.store.get_task(task_id, include_events=False) or {}

    def get_task(self, task_id: str, *, include_events: bool = True) -> dict[str, Any] | None:
        return self.store.get_task(task_id, include_events=include_events)

    def require_task(self, task_id: str, *, include_events: bool = False) -> dict[str, Any]:
        task = self.store.get_task(task_id, include_events=include_events)
        if task is None:
            raise MissionNotFound(task_id)
        return task

    def list_tasks(self, *, limit: int = 100, status: str | None = None) -> list[dict[str, Any]]:
        return self.store.list_task_rows(limit=limit, status=status)

    def stats(self) -> dict[str, Any]:
        return self.store.aggregate_stats()

    def agents(self) -> list[dict[str, Any]]:
        """Build per-agent activity from persisted tasks and recent events."""
        tasks = self.store.list_task_rows(limit=200)
        events = self.store.list_events(limit=160)
        timestamp = now()
        result: list[dict[str, Any]] = []
        for definition in AGENT_DEFINITIONS:
            agent_id = definition["id"]
            region = definition["region"]
            assigned = [
                task for task in tasks if task.get("assignedAgent") == agent_id
            ]
            active = [task for task in assigned if not is_terminal(task["status"])]
            paused = [
                task for task in active if task["status"] == MissionStatus.PAUSED.value
            ]
            running = [
                task for task in active if task["status"] != MissionStatus.PAUSED.value
            ]
            waiting = [
                task
                for task in running
                if task["status"] == MissionStatus.WAITING_FOR_APPROVAL.value
            ]
            latest_event = next(
                (event for event in reversed(events) if event.get("region") == region),
                None,
            )
            latest_failure = None
            for event in reversed(events):
                if event.get("region") != region:
                    continue
                if event.get("type") in {"step_failed", "failure_recorded", "task_failed"}:
                    latest_failure = event
                    break
            if waiting:
                status = "waiting"
            elif running:
                status = "active"
            elif paused:
                status = "paused"
            elif (
                latest_failure
                and timestamp - float(latest_failure.get("createdAt") or 0) <= 120
            ):
                status = "attention"
            else:
                status = "idle"
            focus = active[0] if active else (assigned[0] if assigned else None)
            result.append(
                {
                    **definition,
                    "status": status,
                    "activeTasks": len(active),
                    "runningTasks": len(running),
                    "pausedTasks": len(paused),
                    "totalTasks": len(assigned),
                    "currentTaskId": focus["id"] if focus else None,
                    "currentTask": focus["objective"] if focus else "",
                    "currentAction": focus.get("currentAction", "") if focus else "",
                    "lastActiveAt": latest_event.get("createdAt") if latest_event else None,
                }
            )
        return result

    def snapshot(self, *, limit: int = 60) -> dict[str, Any]:
        rows = self.store.list_task_rows(limit=limit)
        tasks = [
            self.store.get_task(row["id"], include_events=False) or row
            for row in rows
        ]
        return {
            "stats": self.stats(),
            "tasks": tasks,
            "recentEvents": self.store.list_events(limit=80),
            "statusCounts": self.store.status_counts(),
            "agents": self.agents(),
            "serverTime": now(),
        }

    def transition(
        self,
        task_id: str,
        target: MissionStatus | str,
        *,
        message: str | None = None,
        event_type: str | None = None,
        region: str | None = None,
        payload: dict[str, Any] | None = None,
        summary: str | None = None,
        failure_reason: str | None = None,
    ) -> dict[str, Any]:
        target_value = MissionStatus(target).value
        with self._lock:
            task = self.require_task(task_id)
            current = task["status"]
            if current == target_value:
                return task
            if not can_transition(current, target_value):
                raise InvalidTransition(current, target_value, task_id)
            timestamp = now()
            fields: dict[str, Any] = {
                "status": target_value,
                "updated_at": timestamp,
            }
            if target_value == MissionStatus.EXECUTING.value and not task.get("startedAt"):
                fields["started_at"] = timestamp
            if is_terminal(target_value):
                fields["finished_at"] = timestamp
            if summary is not None:
                fields["result_summary"] = summary
            if failure_reason is not None:
                fields["failure_reason"] = failure_reason
            self.store.update_task(task_id, **fields)
            default_type, default_region, default_message = STATUS_EVENT_TYPES[target_value]
            event_region = region or region_for(
                event_type or default_type, default_region
            )
            if failure_reason and target_value == MissionStatus.FAILED.value:
                event_region = MissionRegion.EXECUTION.value
            self._event(
                task_id,
                event_type or default_type,
                event_region,
                message or failure_reason or default_message,
                {"from": current, "to": target_value, **(payload or {})},
            )
            return self.store.get_task(task_id, include_events=False) or {}

    def _advance(self, task_id: str, target: MissionStatus, **kwargs: Any) -> dict[str, Any]:
        with self._lock:
            task = self.require_task(task_id)
            current = task["status"]
            target_value = target.value
            if current == target_value or is_terminal(current):
                return task
            if not can_transition(current, target_value):
                return task
            return self.transition(task_id, target, **kwargs)

    def set_understanding(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            task = self.require_task(task_id)
            if task["status"] == MissionStatus.CREATED.value:
                return self.transition(
                    task_id,
                    MissionStatus.UNDERSTANDING,
                    event_type="understanding_started",
                    region=MissionRegion.REASONING.value,
                    message="Interpreting the request and available context",
                )
            return task

    def set_planning(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            task = self.set_understanding(task_id)
            if task["status"] == MissionStatus.UNDERSTANDING.value:
                return self.transition(
                    task_id,
                    MissionStatus.PLANNING,
                    event_type="planning_started",
                    region=MissionRegion.PLANNING.value,
                    message="Building an execution plan",
                )
            return task

    def record_plan(
        self,
        task_id: str,
        *,
        use_tools: bool,
        intent: str = "",
        domains: list[str] | tuple[str, ...] | None = None,
        skills: list[str] | None = None,
        include_browser: bool = False,
        include_github: bool = False,
        include_notion: bool = False,
        include_computer: bool = False,
    ) -> dict[str, Any] | None:
        with self._lock:
            task = self.store.get_task_row(task_id)
            if task is None or is_terminal(task["status"]):
                return None
            self.set_planning(task_id)
            current = self.store.get_task_row(task_id)
            if current and current["status"] != MissionStatus.PLANNING.value:
                return current
            domains_list = [str(item) for item in (domains or [])]
            skills_list = [str(item) for item in (skills or [])]
            mode = "tool execution" if use_tools else "direct response"
            self._event(
                task_id,
                "plan_created",
                MissionRegion.PLANNING.value,
                f"Planned {mode}"
                + (f" with {', '.join(skills_list)}" if skills_list else ""),
                {
                    "useTools": bool(use_tools),
                    "intent": intent,
                    "domains": domains_list,
                    "skills": skills_list,
                    "includeBrowser": bool(include_browser),
                    "includeGithub": bool(include_github),
                    "includeNotion": bool(include_notion),
                    "includeComputer": bool(include_computer),
                },
            )
            self.store.update_task(
                task_id,
                intent=intent or task.get("intent") or "",
                updated_at=now(),
            )
            return self.store.get_task(task_id, include_events=False)

    def record_memory(
        self,
        task_id: str,
        *,
        message: str = "Memory context loaded",
        chars: int = 0,
        count: int | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            task = self.store.get_task_row(task_id)
            if task is None or is_terminal(task["status"]):
                return None
            payload: dict[str, Any] = {"chars": max(0, int(chars))}
            if count is not None:
                payload["count"] = max(0, int(count))
            return self._event(
                task_id,
                "memory_used",
                MissionRegion.MEMORY.value,
                message,
                payload,
            )

    def record_worker_report(
        self,
        task_id: str,
        worker: str,
        summary: str,
        *,
        status: str = "completed",
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Record a specialist worker's report for the coordinator."""
        with self._lock:
            task = self.store.get_task_row(task_id)
            if task is None or is_terminal(task["status"]):
                return None
            worker_id = str(worker or "").strip().lower() or "execution"
            definition = next(
                (
                    agent
                    for agent in AGENT_DEFINITIONS
                    if agent["id"] == worker_id
                ),
                None,
            )
            region = (
                definition["region"]
                if definition is not None
                else MissionRegion.EXECUTION.value
            )
            name = definition["name"] if definition is not None else worker_id
            clean_summary = str(summary or "")[:500]
            return self._event(
                task_id,
                "worker_report",
                region,
                f"{name}: {clean_summary[:160]}",
                {
                    "worker": worker_id,
                    "status": str(status or "completed")[:40],
                    "summary": clean_summary,
                    "details": details or {},
                },
            )

    def record_personality(
        self,
        task_id: str,
        *,
        message: str = "Tone adapted for this turn",
    ) -> dict[str, Any] | None:
        with self._lock:
            task = self.store.get_task_row(task_id)
            if task is None or is_terminal(task["status"]):
                return None
            return self._event(
                task_id,
                "personality_applied",
                MissionRegion.PERSONALITY.value,
                message,
                {},
            )

    def _ensure_executing(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            task = self.require_task(task_id)
            current = task["status"]
            if is_terminal(current) or current in {
                MissionStatus.EXECUTING.value,
                MissionStatus.WAITING_FOR_APPROVAL.value,
            }:
                return task
            if current == MissionStatus.CREATED.value:
                task = self.transition(task_id, MissionStatus.UNDERSTANDING)
                current = task["status"]
            if current == MissionStatus.UNDERSTANDING.value:
                task = self.transition(task_id, MissionStatus.PLANNING)
                current = task["status"]
            if current == MissionStatus.PLANNING.value:
                task = self.transition(task_id, MissionStatus.EXECUTING)
            return task

    def mark_executing(self, task_id: str) -> dict[str, Any]:
        return self._ensure_executing(task_id)

    def mark_waiting_for_approval(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            task = self._ensure_executing(task_id)
            if task["status"] == MissionStatus.EXECUTING.value:
                return self.transition(task_id, MissionStatus.WAITING_FOR_APPROVAL)
            return task

    def resume_execution(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            task = self.require_task(task_id)
            if task["status"] == MissionStatus.WAITING_FOR_APPROVAL.value:
                return self.transition(
                    task_id,
                    MissionStatus.EXECUTING,
                    event_type="execution_resumed",
                    region=MissionRegion.EXECUTION.value,
                    message="Execution resumed after approval decision",
                )
            return task

    def step_started(
        self,
        task_id: str,
        sequence: int,
        tool: str,
        *,
        argument_keys: list[str] | tuple[str, ...] | None = None,
        region: str = MissionRegion.EXECUTION.value,
    ) -> int | None:
        with self._lock:
            task = self.require_task(task_id)
            if is_terminal(task["status"]):
                return None
            self._ensure_executing(task_id)
            timestamp = now()
            step_id = self.store.add_step(
                {
                    "mission_id": task_id,
                    "sequence": int(sequence),
                    "title": str(tool).replace("_", " ").title(),
                    "tool": str(tool),
                    "region": region,
                    "status": "running",
                    "detail": None,
                    "started_at": timestamp,
                }
            )
            self._event(
                task_id,
                "step_started",
                region,
                f"Step {sequence}: {tool}",
                {
                    "stepId": step_id,
                    "sequence": int(sequence),
                    "tool": str(tool),
                    "argumentKeys": list(argument_keys or []),
                },
            )
            return step_id

    def tool_started(
        self,
        task_id: str,
        step_id: int | None,
        tool: str,
        *,
        source: str = "local",
        arguments: dict[str, Any] | None = None,
        requires_approval: bool = False,
    ) -> int | None:
        with self._lock:
            task = self.store.get_task_row(task_id)
            if task is None or is_terminal(task["status"]):
                return None
            preview = preview_arguments(arguments or {})
            call_id = self.store.add_tool_call(
                {
                    "mission_id": task_id,
                    "step_id": step_id,
                    "tool_name": str(tool),
                    "source": str(source or "local"),
                    "status": "running",
                    "arguments_preview": preview,
                    "approval_required": bool(requires_approval),
                    "started_at": now(),
                }
            )
            self._event(
                task_id,
                "tool_started",
                MissionRegion.EXECUTION.value,
                f"Calling {tool}",
                {
                    "toolCallId": call_id,
                    "stepId": step_id,
                    "tool": str(tool),
                    "source": str(source or "local"),
                    "requiresApproval": bool(requires_approval),
                    "arguments": preview,
                },
            )
            return call_id

    def record_retry(
        self,
        task_id: str,
        *,
        step_index: int | None = None,
        tool: str = "",
        attempt: int = 1,
        reason: str = "",
    ) -> dict[str, Any] | None:
        with self._lock:
            task = self.store.get_task_row(task_id)
            if task is None or is_terminal(task["status"]):
                return None
            timestamp = now()
            retries = int(task.get("retries") or 0) + 1
            self.store.update_task(
                task_id,
                retries=retries,
                updated_at=timestamp,
            )
            return self._event(
                task_id,
                "tool_retry",
                MissionRegion.EXECUTION.value,
                f"Retrying {tool or 'tool'} (attempt {attempt})"
                + (f": {reason}" if reason else ""),
                {
                    "stepIndex": step_index,
                    "tool": str(tool),
                    "attempt": int(attempt),
                    "reason": str(reason or ""),
                    "retries": retries,
                },
            )

    def tool_finished(
        self,
        task_id: str,
        tool_call_id: int | None,
        *,
        status: str,
        tool: str = "",
        result_summary: str = "",
        error: str | None = None,
        attempts: int = 1,
        duration_ms: float | None = None,
    ) -> None:
        if tool_call_id is None:
            return
        with self._lock:
            if self.store.get_task_row(task_id) is None:
                return
            self.store.update_tool_call(
                tool_call_id,
                status=status,
                result_summary=(result_summary or "")[:500] or None,
                error=(error or None),
                attempts=max(1, int(attempts)),
                duration_ms=duration_ms,
                finished_at=now(),
            )
            succeeded = status == "completed"
            self._event(
                task_id,
                "tool_completed" if succeeded else "tool_failed",
                MissionRegion.EXECUTION.value,
                (
                    f"{tool or 'Tool'} completed"
                    if succeeded
                    else f"{tool or 'Tool'} failed: {(error or 'unknown error')[:160]}"
                ),
                {
                    "toolCallId": tool_call_id,
                    "tool": str(tool),
                    "status": status,
                    "attempts": max(1, int(attempts)),
                    "durationMs": duration_ms,
                },
            )

    def step_finished(
        self,
        task_id: str,
        step_id: int | None,
        *,
        status: str = "completed",
        result_chars: int = 0,
        error: str | None = None,
        verification_ok: bool | None = None,
        verification_reason: str | None = None,
        attempts: int = 1,
        duration_ms: float | None = None,
        tool: str = "",
        category: str = "tool_error",
        retryable: bool = False,
    ) -> None:
        if step_id is None:
            return
        clean_status = status if status in STEP_STATUSES else "completed"
        if error and clean_status == "completed":
            clean_status = "failed"
        with self._lock:
            task = self.store.get_task_row(task_id)
            if task is None or is_terminal(task["status"]):
                return
            timestamp = now()
            self.store.update_step(
                step_id,
                status=clean_status,
                error=(error or None),
                verification_ok=(
                    None if verification_ok is None else int(bool(verification_ok))
                ),
                verification_reason=verification_reason,
                attempts=max(1, int(attempts)),
                result_chars=max(0, int(result_chars)),
                duration_ms=duration_ms,
                finished_at=timestamp,
            )
            payload: dict[str, Any] = {
                "stepId": step_id,
                "tool": str(tool),
                "status": clean_status,
                "attempts": max(1, int(attempts)),
                "durationMs": duration_ms,
            }
            if clean_status == "failed":
                failure_message = (error or "step failed")[:500]
                root_cause, suggestion = failure_recovery(
                    category, failure_message, bool(retryable)
                )
                failure_id = self.store.add_failure(
                    {
                        "mission_id": task_id,
                        "step_id": step_id,
                        "category": category,
                        "message": failure_message,
                        "retryable": bool(retryable),
                        "resolved": False,
                        "created_at": timestamp,
                        "tool_name": str(tool or ""),
                        "root_cause": root_cause,
                        "recovery_suggestion": suggestion,
                        "attempts": max(1, int(attempts)),
                    }
                )
                payload["failureId"] = failure_id
                payload["retryable"] = bool(retryable)
                self._event(
                    task_id,
                    "step_failed",
                    MissionRegion.EXECUTION.value,
                    f"{tool or 'Step'} failed: {(error or 'unknown error')[:160]}",
                    payload,
                )
            else:
                self._event(
                    task_id,
                    "step_completed",
                    MissionRegion.EXECUTION.value,
                    f"{tool or 'Step'} completed",
                    payload,
                )

    def record_retry_requested(self, task_id: str, retry_task_id: str) -> None:
        with self._lock:
            if self.store.get_task_row(task_id) is None:
                return
            self._event(
                task_id,
                "task_retry_requested",
                MissionRegion.PLANNING.value,
                f"Retry started as mission {retry_task_id[:8]}",
                {"retryTaskId": retry_task_id},
            )

    def record_failure(
        self,
        task_id: str,
        message: str,
        *,
        step_id: int | None = None,
        category: str = "error",
        retryable: bool = False,
        tool: str = "",
        attempts: int = 1,
    ) -> int:
        with self._lock:
            self.require_task(task_id)
            failure_message = (message or "unknown error")[:500]
            root_cause, suggestion = failure_recovery(
                category, failure_message, bool(retryable)
            )
            failure_id = self.store.add_failure(
                {
                    "mission_id": task_id,
                    "step_id": step_id,
                    "category": category,
                    "message": failure_message,
                    "retryable": bool(retryable),
                    "resolved": False,
                    "created_at": now(),
                    "tool_name": tool,
                    "root_cause": root_cause,
                    "recovery_suggestion": suggestion,
                    "attempts": max(1, int(attempts)),
                }
            )
            self._event(
                task_id,
                "failure_recorded",
                MissionRegion.EXECUTION.value,
                (message or "unknown error")[:200],
                {
                    "failureId": failure_id,
                    "category": category,
                    "retryable": bool(retryable),
                },
            )
            return failure_id

    def complete_task(self, task_id: str, *, summary: str = "") -> dict[str, Any]:
        with self._lock:
            task = self.store.get_task_row(task_id)
            if task is None:
                raise MissionNotFound(task_id)
            current = task["status"]
            if current == MissionStatus.COMPLETED.value or is_terminal(current):
                return self.store.get_task(task_id, include_events=False) or {}
            if current == MissionStatus.PAUSED.value:
                self.transition(task_id, MissionStatus.EXECUTING)
                current = MissionStatus.EXECUTING.value
            if current == MissionStatus.CREATED.value:
                self.transition(task_id, MissionStatus.UNDERSTANDING)
                current = MissionStatus.UNDERSTANDING.value
            if current == MissionStatus.UNDERSTANDING.value:
                self.transition(task_id, MissionStatus.PLANNING)
                current = MissionStatus.PLANNING.value
            completed = self.transition(
                task_id,
                MissionStatus.COMPLETED,
                summary=summary[:1000] if summary else "",
            )
            self.store.resolve_task_failures(task_id, now())
            return completed

    def fail_task(
        self,
        task_id: str,
        reason: str,
        *,
        category: str = "error",
        retryable: bool = False,
    ) -> dict[str, Any]:
        clean_reason = (reason or "mission failed")[:500]
        with self._lock:
            task = self.store.get_task_row(task_id)
            if task is None:
                raise MissionNotFound(task_id)
            if is_terminal(task["status"]):
                return self.store.get_task(task_id, include_events=False) or {}
            failure_id = None
            if not self.store.has_unresolved_failure(task_id):
                root_cause, suggestion = failure_recovery(
                    category, clean_reason, bool(retryable)
                )
                failure_id = self.store.add_failure(
                    {
                        "mission_id": task_id,
                        "step_id": None,
                        "category": category,
                        "message": clean_reason,
                        "retryable": bool(retryable),
                        "resolved": False,
                        "created_at": now(),
                        "root_cause": root_cause,
                        "recovery_suggestion": suggestion,
                        "attempts": 1,
                    }
                )
            payload = {"category": category, "retryable": retryable}
            if failure_id is not None:
                payload["failureId"] = failure_id
            return self.transition(
                task_id,
                MissionStatus.FAILED,
                failure_reason=clean_reason,
                message=clean_reason,
                payload=payload,
            )

    def record_artifact(
        self,
        task_id: str,
        *,
        title: str,
        kind: str = "file",
        step_id: int | None = None,
        path: str | None = None,
        url: str | None = None,
        preview: str | None = None,
    ) -> int | None:
        with self._lock:
            if self.store.get_task_row(task_id) is None:
                return None
            timestamp = now()
            artifact_id = self.store.add_artifact(
                {
                    "mission_id": task_id,
                    "step_id": step_id,
                    "kind": kind or "file",
                    "title": str(title or "Output")[:240],
                    "path": str(path)[:1000] if path else None,
                    "url": str(url)[:1000] if url else None,
                    "preview": str(preview)[:1000] if preview else None,
                    "created_at": timestamp,
                }
            )
            self._event(
                task_id,
                "artifact_created",
                MissionRegion.EXECUTION.value,
                f"Output ready: {str(title or 'Output')[:160]}",
                {"artifactId": artifact_id, "kind": kind or "file"},
            )
            return artifact_id

    def cancel_task(self, task_id: str, reason: str = "cancelled by user") -> dict[str, Any]:
        with self._lock:
            task = self.require_task(task_id)
            if is_terminal(task["status"]):
                return task
            pending_ids = [
                approval["id"]
                for approval in self.store.list_pending_approval_rows()
                if approval["taskId"] == task_id
            ]
            cancelled_approvals = 0
            for approval_id in pending_ids:
                if self.cancel_approval(approval_id, "Mission cancelled"):
                    cancelled_approvals += 1
            return self.transition(
                task_id,
                MissionStatus.CANCELLED,
                message=reason,
                payload={"reason": reason, "cancelledApprovals": cancelled_approvals},
            )

    def pause_task(self, task_id: str, reason: str = "paused by user") -> dict[str, Any]:
        with self._lock:
            task = self.require_task(task_id)
            if is_terminal(task["status"]) or task["status"] == MissionStatus.PAUSED.value:
                return task
            if task["status"] == MissionStatus.CREATED.value:
                task = self.set_understanding(task_id)
            if can_transition(task["status"], MissionStatus.PAUSED.value):
                paused = self.transition(
                    task_id,
                    MissionStatus.PAUSED,
                    message=reason or "paused by user",
                    payload={"reason": reason or "paused by user"},
                )
                cancelled_approvals = 0
                for approval in self.store.list_pending_approval_rows():
                    if approval["taskId"] == task_id and self.cancel_approval(
                        approval["id"], "Mission paused"
                    ):
                        cancelled_approvals += 1
                if cancelled_approvals:
                    return self.store.get_task(task_id, include_events=False) or paused
                return paused
            return task

    def resume_task(self, task_id: str, reason: str = "resumed by user") -> dict[str, Any]:
        with self._lock:
            task = self.require_task(task_id)
            if task["status"] != MissionStatus.PAUSED.value:
                return task
            return self.transition(
                task_id,
                MissionStatus.EXECUTING,
                event_type="task_resumed",
                region=MissionRegion.EXECUTION.value,
                message=reason or "Mission resumed",
                payload={"reason": reason or "resumed by user"},
            )

    def sync_task_state(
        self,
        task_id: str,
        *,
        status: str,
        failure_reason: str | None = None,
        summary: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            task = self.store.get_task_row(task_id)
            if task is None:
                return None
            if status == "completed":
                return self.complete_task(task_id, summary=summary or "")
            if status == "failed":
                return self.fail_task(
                    task_id,
                    failure_reason or "task failed",
                    category="task_failure",
                    retryable=True,
                )
            if status == "cancelled":
                return self.cancel_task(task_id, failure_reason or "cancelled")
            if status == "running":
                return self._ensure_executing(task_id)
            return task

    def approval_requested(
        self,
        task_id: str | None,
        approval_id: str,
        *,
        tool: str,
        source: str = "local",
        summary: str = "",
        arguments: dict[str, Any] | None = None,
        expires_in: float = 60.0,
        resolver: Any | None = None,
        reason: str = "",
        permissions: list[str] | None = None,
    ) -> None:
        timestamp = now()
        with self._lock:
            task_exists = bool(task_id and self.store.get_task_row(task_id))
            if not task_exists:
                task_id = None
            preview = preview_arguments(arguments or {})
            request_reason = str(
                reason
                or f"{tool} can change data or interact with an external service and needs explicit approval."
            )
            scope = list(permissions or approval_scope(str(tool), str(source or "local")))
            self.store.add_approval(
                {
                    "id": approval_id,
                    "mission_id": task_id,
                    "tool_name": str(tool),
                    "source": str(source or "local"),
                    "summary": str(summary or f"Approve {tool}"),
                    "arguments_preview": preview,
                    "status": "pending",
                    "reason": "",
                    "request_reason": request_reason,
                    "scope": scope,
                    "requested_at": timestamp,
                    "expires_at": timestamp + max(0.1, float(expires_in)),
                }
            )
            if resolver is not None:
                self._approval_resolvers[approval_id] = resolver
            if task_id:
                self._approval_tasks[approval_id] = task_id
                self.mark_waiting_for_approval(task_id)
            self._event(
                task_id,
                "approval_requested",
                MissionRegion.EXECUTION.value,
                str(summary or f"Approval requested for {tool}"),
                {
                    "approvalId": approval_id,
                    "tool": str(tool),
                    "source": str(source or "local"),
                    "summary": str(summary or ""),
                    "reason": request_reason,
                    "permissions": scope,
                    "arguments": preview,
                    "expiresInSeconds": float(expires_in),
                },
            )

    def approval_resolved(
        self,
        task_id: str | None,
        approval_id: str,
        *,
        approved: bool,
        reason: str = "",
    ) -> None:
        with self._lock:
            resolver = self._approval_resolvers.pop(approval_id, None)
            stored_task = self._approval_tasks.pop(approval_id, None)
            row = self.store.get_approval_row(approval_id)
            resolved_task = task_id or stored_task or (row or {}).get("taskId")
            if row and row["status"] != "pending":
                return
            if approved:
                status = "approved"
            elif "timed out" in (reason or "").lower():
                status = "expired"
            elif "cancel" in (reason or "").lower() or "disconnect" in (reason or "").lower():
                status = "cancelled"
            else:
                status = "denied"
            self.store.update_approval(
                approval_id,
                status=status,
                reason=reason or "",
                resolved_at=now(),
            )
            if resolved_task:
                task = self.store.get_task_row(resolved_task)
                if task and task["status"] == MissionStatus.WAITING_FOR_APPROVAL.value:
                    self.resume_execution(resolved_task)
                elif task and not is_terminal(task["status"]):
                    self._ensure_executing(resolved_task)
            self._event(
                resolved_task,
                "approval_resolved",
                MissionRegion.EXECUTION.value,
                f"Approval {status}"
                + (f": {reason}" if reason else ""),
                {
                    "approvalId": approval_id,
                    "approved": bool(approved),
                    "status": status,
                    "reason": reason or "",
                },
            )
            del resolver

    def resolve_approval(self, approval_id: str, approved: bool) -> bool:
        with self._lock:
            resolver = self._approval_resolvers.get(approval_id)
        if resolver is None:
            return False
        try:
            return bool(resolver.resolve(approval_id, bool(approved)))
        except Exception:
            return False

    def cancel_approval(self, approval_id: str, reason: str = "Cancelled by user") -> bool:
        """Cancel a pending approval without granting or denying the action."""
        with self._lock:
            row = self.store.get_approval_row(approval_id)
            if row is None or row["status"] != "pending":
                return False
            self.resolve_approval(approval_id, False)
            self.approval_resolved(
                row.get("taskId"),
                approval_id,
                approved=False,
                reason=f"Cancelled: {reason}",
            )
            return True

    def recover_interrupted(self) -> int:
        recovered = 0
        with self._lock:
            for task in self.store.list_stale_active_rows():
                try:
                    self.fail_task(
                        task["id"],
                        "Backend restarted before mission completed",
                        category="interrupted",
                        retryable=True,
                    )
                    recovered += 1
                except Exception:
                    continue
            timestamp = now()
            for approval in self.store.list_pending_approval_rows():
                self.store.update_approval(
                    approval["id"],
                    status="cancelled",
                    reason="Backend restarted",
                    resolved_at=timestamp,
                )
        return recovered

    def pending_approvals(self) -> list[dict[str, Any]]:
        return self.store.list_pending_approval_rows()

    def is_active(self, task_id: str) -> bool:
        task = self.store.get_task_row(task_id)
        return bool(task and task["status"] in ACTIVE_STATUSES)
