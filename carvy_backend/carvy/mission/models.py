"""Mission Control lifecycle, regions, and validation rules."""

from __future__ import annotations

import time
from enum import Enum


class MissionStatus(str, Enum):
    CREATED = "created"
    UNDERSTANDING = "understanding"
    PLANNING = "planning"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    PAUSED = "paused"
    CANCELLED = "cancelled"


class MissionRegion(str, Enum):
    REASONING = "reasoning"
    PLANNING = "planning"
    MEMORY = "memory"
    PERSONALITY = "personality"
    EXECUTION = "execution"


TERMINAL_STATUSES = frozenset(
    {
        MissionStatus.COMPLETED.value,
        MissionStatus.FAILED.value,
        MissionStatus.CANCELLED.value,
    }
)

ACTIVE_STATUSES = frozenset(status.value for status in MissionStatus) - TERMINAL_STATUSES

LIFECYCLE: dict[str, frozenset[str]] = {
    MissionStatus.CREATED.value: frozenset(
        {
            MissionStatus.UNDERSTANDING.value,
            MissionStatus.FAILED.value,
            MissionStatus.CANCELLED.value,
        }
    ),
    MissionStatus.UNDERSTANDING.value: frozenset(
        {
            MissionStatus.PLANNING.value,
            MissionStatus.WAITING_FOR_APPROVAL.value,
            MissionStatus.COMPLETED.value,
            MissionStatus.FAILED.value,
            MissionStatus.PAUSED.value,
            MissionStatus.CANCELLED.value,
        }
    ),
    MissionStatus.PLANNING.value: frozenset(
        {
            MissionStatus.WAITING_FOR_APPROVAL.value,
            MissionStatus.EXECUTING.value,
            MissionStatus.COMPLETED.value,
            MissionStatus.FAILED.value,
            MissionStatus.PAUSED.value,
            MissionStatus.CANCELLED.value,
        }
    ),
    MissionStatus.WAITING_FOR_APPROVAL.value: frozenset(
        {
            MissionStatus.EXECUTING.value,
            MissionStatus.PAUSED.value,
            MissionStatus.FAILED.value,
            MissionStatus.CANCELLED.value,
        }
    ),
    MissionStatus.EXECUTING.value: frozenset(
        {
            MissionStatus.WAITING_FOR_APPROVAL.value,
            MissionStatus.COMPLETED.value,
            MissionStatus.FAILED.value,
            MissionStatus.PAUSED.value,
            MissionStatus.CANCELLED.value,
        }
    ),
    MissionStatus.PAUSED.value: frozenset(
        {
            MissionStatus.EXECUTING.value,
            MissionStatus.CANCELLED.value,
            MissionStatus.FAILED.value,
        }
    ),
    MissionStatus.COMPLETED.value: frozenset(),
    MissionStatus.FAILED.value: frozenset(),
    MissionStatus.CANCELLED.value: frozenset(),
}

REGION_BY_EVENT: dict[str, str] = {
    "mission_created": MissionRegion.REASONING.value,
    "understanding_started": MissionRegion.REASONING.value,
    "planning_started": MissionRegion.PLANNING.value,
    "plan_created": MissionRegion.PLANNING.value,
    "execution_started": MissionRegion.EXECUTION.value,
    "execution_resumed": MissionRegion.EXECUTION.value,
    "approval_waiting": MissionRegion.EXECUTION.value,
    "status_changed": MissionRegion.REASONING.value,
    "memory_used": MissionRegion.MEMORY.value,
    "personality_applied": MissionRegion.PERSONALITY.value,
    "step_started": MissionRegion.EXECUTION.value,
    "step_completed": MissionRegion.EXECUTION.value,
    "step_failed": MissionRegion.EXECUTION.value,
    "tool_started": MissionRegion.EXECUTION.value,
    "tool_retry": MissionRegion.EXECUTION.value,
    "tool_completed": MissionRegion.EXECUTION.value,
    "tool_failed": MissionRegion.EXECUTION.value,
    "approval_requested": MissionRegion.EXECUTION.value,
    "approval_resolved": MissionRegion.EXECUTION.value,
    "task_completed": MissionRegion.EXECUTION.value,
    "task_failed": MissionRegion.EXECUTION.value,
    "task_paused": MissionRegion.EXECUTION.value,
    "task_resumed": MissionRegion.EXECUTION.value,
    "task_cancelled": MissionRegion.EXECUTION.value,
    "task_retry_requested": MissionRegion.PLANNING.value,
    "worker_report": MissionRegion.EXECUTION.value,
    "failure_recorded": MissionRegion.EXECUTION.value,
}


class InvalidTransition(ValueError):
    def __init__(self, current: str, target: str, task_id: str = "") -> None:
        suffix = f" for task {task_id}" if task_id else ""
        super().__init__(f"invalid mission transition {current} -> {target}{suffix}")
        self.current = current
        self.target = target


class MissionNotFound(KeyError):
    def __init__(self, task_id: str) -> None:
        super().__init__(task_id)
        self.task_id = task_id


def now() -> float:
    return time.time()


def is_active(status: str) -> bool:
    return status in ACTIVE_STATUSES


def is_terminal(status: str) -> bool:
    return status in TERMINAL_STATUSES


def can_transition(current: str, target: str) -> bool:
    return target in LIFECYCLE.get(current, frozenset())


def region_for(event_type: str, fallback: str = MissionRegion.REASONING.value) -> str:
    return REGION_BY_EVENT.get(event_type, fallback)
