"""Bounded task state and execution tracking for one assistant turn."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

DEFAULT_MAX_TASK_STEPS = 50
MAX_ERROR_CHARS = 500


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StepStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class StepLimitExceeded(RuntimeError):
    """Raised when a task tries to record more than its configured steps."""


@dataclass
class TaskStep:
    index: int
    tool: str
    argument_keys: tuple[str, ...]
    status: StepStatus = StepStatus.RUNNING
    result_chars: int = 0
    error: str | None = None
    verification_ok: bool | None = None
    verification_reason: str | None = None
    attempts: int = 1
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None


@dataclass
class TaskState:
    """Per-turn state; never shared between sessions."""

    objective: str
    intent: str
    max_steps: int = DEFAULT_MAX_TASK_STEPS
    status: TaskStatus = TaskStatus.PENDING
    steps: list[TaskStep] = field(default_factory=list)
    retries: int = 0
    failure_reason: str | None = None
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    def start(self) -> None:
        if self.status is TaskStatus.PENDING:
            self.status = TaskStatus.RUNNING

    def start_step(self, tool: str, arguments: dict[str, Any]) -> TaskStep:
        if len(self.steps) >= self.max_steps:
            raise StepLimitExceeded(
                f"task step limit reached ({self.max_steps})"
            )
        self.start()
        step = TaskStep(
            index=len(self.steps) + 1,
            tool=str(tool),
            argument_keys=tuple(sorted(str(key) for key in arguments)),
        )
        self.steps.append(step)
        return step

    def finish_step(
        self,
        step: TaskStep,
        *,
        result_chars: int = 0,
        error: str | None = None,
        verification_ok: bool | None = None,
        verification_reason: str | None = None,
        attempts: int = 1,
    ) -> None:
        step.result_chars = max(0, int(result_chars))
        step.error = _short(error)
        step.verification_ok = verification_ok
        step.verification_reason = _short(verification_reason)
        step.attempts = max(1, int(attempts))
        step.status = StepStatus.FAILED if error else StepStatus.COMPLETED
        step.finished_at = time.time()

    def record_retry(self) -> None:
        self.retries += 1

    @property
    def requires_tool_execution(self) -> bool:
        return str(self.intent).strip().lower() in {"action", "multi_step"}

    def complete(self) -> None:
        if self.status in {TaskStatus.FAILED, TaskStatus.CANCELLED}:
            return
        if self.failed_tool_steps:
            self.failure_reason = self.failure_reason or _short(
                "one or more tool steps failed"
            )
            self.status = TaskStatus.FAILED
            self.finished_at = time.time()
            return
        if self.requires_tool_execution and self.completed_steps == 0:
            self.failure_reason = _short("no tool action was completed")
            self.status = TaskStatus.FAILED
            self.finished_at = time.time()
            return
        self.status = TaskStatus.COMPLETED
        self.finished_at = time.time()

    def fail(self, reason: str) -> None:
        if self.status in {TaskStatus.FAILED, TaskStatus.CANCELLED}:
            return
        self.failure_reason = _short(reason) or self.failure_reason
        self.status = TaskStatus.FAILED
        self.finished_at = time.time()
        self.steps.append(
            TaskStep(
                index=len(self.steps) + 1,
                tool="task",
                argument_keys=(),
                status=StepStatus.FAILED,
                error=_short(reason),
                finished_at=self.finished_at,
            )
        )

    def cancel(self, reason: str = "cancelled") -> None:
        if self.status is TaskStatus.COMPLETED:
            return
        self.status = TaskStatus.CANCELLED
        self.finished_at = time.time()
        for step in self.steps:
            if step.status is StepStatus.RUNNING:
                step.status = StepStatus.SKIPPED
                step.error = _short(reason)
                step.finished_at = self.finished_at

    @property
    def failed_steps(self) -> int:
        return sum(1 for step in self.steps if step.status is StepStatus.FAILED)

    @property
    def failed_tool_steps(self) -> int:
        return sum(
            1
            for step in self.steps
            if step.status is StepStatus.FAILED and step.tool != "task"
        )

    @property
    def verification_failures(self) -> int:
        return sum(1 for step in self.steps if step.verification_ok is False)

    @property
    def completed_steps(self) -> int:
        return sum(
            1 for step in self.steps if step.status is StepStatus.COMPLETED
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "objective": self.objective,
            "intent": self.intent,
            "status": self.status.value,
            "retries": self.retries,
            "failureReason": self.failure_reason,
            "createdAt": self.created_at,
            "finishedAt": self.finished_at,
            "steps": [
                {
                    "index": step.index,
                    "tool": step.tool,
                    "argumentKeys": list(step.argument_keys),
                    "status": step.status.value,
                    "resultChars": step.result_chars,
                    "error": step.error,
                    "verificationOk": step.verification_ok,
                    "verificationReason": step.verification_reason,
                    "attempts": step.attempts,
                    "startedAt": step.started_at,
                    "finishedAt": step.finished_at,
                }
                for step in self.steps
            ],
        }


def _short(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text[:MAX_ERROR_CHARS]
