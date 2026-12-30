"""Execute validated tool steps with retries, verification, and failure limits."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable, Iterable

from carvy.brain.planner import ValidationResult, validate_tool_call
from carvy.brain.recovery import (
    RetryPolicy,
    is_retryable,
    retry_category,
)
from carvy.brain.task_state import StepLimitExceeded, StepStatus, TaskState
from carvy.brain.verifier import DefaultVerifier, VerificationResult, Verifier
from carvy.tools.base import ToolRegistry, ToolResult

CallValidator = Callable[[str, Any, ToolRegistry], ValidationResult]
AuditCallback = Callable[..., None]
SleepCallback = Callable[[float], Awaitable[None]]


class TaskExecutor:
    """One executor per task/registry pair."""

    def __init__(
        self,
        registry: ToolRegistry,
        task: TaskState,
        *,
        verifier: Verifier | None = None,
        validator: CallValidator = validate_tool_call,
        retry_policy: RetryPolicy | None = None,
        audit_callback: AuditCallback | None = None,
        sleep: SleepCallback | None = None,
        mission_id: str | None = None,
    ) -> None:
        self.registry = registry
        self.task = task
        self.verifier = verifier or DefaultVerifier()
        self.validator = validator
        self.retry_policy = retry_policy or RetryPolicy()
        self.audit_callback = audit_callback
        self.mission_id = mission_id
        self._sleep = sleep or asyncio.sleep
        self._failure_streak = 0

    @property
    def failure_streak(self) -> int:
        return self._failure_streak

    @property
    def should_stop(self) -> bool:
        return self._failure_streak >= self.retry_policy.max_failure_streak

    async def execute_tool(self, name: str, arguments: Any) -> str:
        step_started = time.perf_counter()
        try:
            step = self.task.start_step(
                name, arguments if isinstance(arguments, dict) else {}
            )
        except StepLimitExceeded as exc:
            self.task.fail(str(exc))
            self._register_failure()
            return f"TOOL ERROR: {exc}"

        step_id = self._mission(
            "step_started",
            self.mission_id,
            step.index,
            name,
            argument_keys=list(step.argument_keys),
        )

        validation = self.validator(name, arguments, self.registry)
        if not validation.ok:
            duration_ms = round((time.perf_counter() - step_started) * 1000, 2)
            self.task.finish_step(step, error=validation.reason)
            self._mission(
                "step_finished",
                self.mission_id,
                step_id,
                status="failed",
                error=f"TOOL ERROR: {validation.reason}",
                attempts=1,
                duration_ms=duration_ms,
                tool=name,
                category="validation",
                retryable=False,
            )
            self._register_failure()
            return f"TOOL ERROR: {validation.reason}"

        spec = self.registry.spec(name)
        source = spec.source if spec else "local"
        requires_approval = bool(spec and spec.requires_approval)
        tool_call_id = self._mission(
            "tool_started",
            self.mission_id,
            step_id,
            name,
            source=source,
            arguments=arguments if isinstance(arguments, dict) else {},
            requires_approval=requires_approval,
        )
        max_attempts = 1 + self.retry_policy.max_retries
        attempts = 0

        while True:
            attempts += 1
            result = await self.registry.execute_result(
                name, arguments, count_attempt=(attempts == 1)
            )
            verification = self._verify(name, arguments, result)

            if result.ok and verification.ok:
                self._failure_streak = 0
                duration_ms = round((time.perf_counter() - step_started) * 1000, 2)
                self.task.finish_step(
                    step,
                    result_chars=len(result.content),
                    verification_ok=True,
                    verification_reason=verification.reason,
                    attempts=attempts,
                )
                self._mission(
                    "tool_finished",
                    self.mission_id,
                    tool_call_id,
                    status="completed",
                    tool=name,
                    result_summary=result.content,
                    attempts=attempts,
                    duration_ms=duration_ms,
                )
                self._mission(
                    "step_finished",
                    self.mission_id,
                    step_id,
                    status="completed",
                    result_chars=len(result.content),
                    verification_ok=True,
                    verification_reason=verification.reason,
                    attempts=attempts,
                    duration_ms=duration_ms,
                    tool=name,
                )
                if attempts > 1:
                    self._audit(
                        "tool_recovered", tool=name, attempts=attempts
                    )
                return result.content

            if attempts < max_attempts and is_retryable(
                result,
                verification,
                name,
                requires_approval=requires_approval,
                policy=self.retry_policy,
            ):
                reason = retry_category(result, verification)
                self.task.record_retry()
                self._audit(
                    "tool_retry",
                    tool=name,
                    attempt=attempts,
                    reason=reason,
                )
                self._mission(
                    "record_retry",
                    self.mission_id,
                    step_index=step.index,
                    tool=name,
                    attempt=attempts + 1,
                    reason=reason,
                )
                delay = self.retry_policy.delay_for(attempts)
                if delay > 0:
                    await self._sleep(delay)
                continue

            self._register_failure()
            failure_reason = self._failure_reason(result, verification)
            duration_ms = round((time.perf_counter() - step_started) * 1000, 2)
            category = (
                "timeout"
                if getattr(result, "timed_out", False)
                else ("verification" if result.ok else "tool_error")
            )
            can_retry = is_retryable(
                result,
                verification,
                name,
                requires_approval=requires_approval,
                policy=self.retry_policy,
            )
            self.task.finish_step(
                step,
                result_chars=len(result.content),
                error=failure_reason,
                verification_ok=verification.ok,
                verification_reason=verification.reason,
                attempts=attempts,
            )
            self._mission(
                "tool_finished",
                self.mission_id,
                tool_call_id,
                status="failed",
                tool=name,
                result_summary=result.content,
                error=failure_reason,
                attempts=attempts,
                duration_ms=duration_ms,
            )
            self._mission(
                "step_finished",
                self.mission_id,
                step_id,
                status="failed",
                result_chars=len(result.content),
                error=failure_reason,
                verification_ok=verification.ok,
                verification_reason=verification.reason,
                attempts=attempts,
                duration_ms=duration_ms,
                tool=name,
                category=category,
                retryable=can_retry,
            )
            return self._failed_content(result, verification)

    async def execute_steps(
        self,
        steps: Iterable[tuple[str, dict[str, Any]]],
        *,
        stop_on_error: bool = True,
    ) -> list[str]:
        """Execute a pre-validated sequence with retries and a failure limit."""
        results: list[str] = []
        for name, arguments in steps:
            content = await self.execute_tool(name, arguments)
            results.append(content)

            step = self.task.steps[-1] if self.task.steps else None
            failed = step is not None and step.status is StepStatus.FAILED

            if self.should_stop:
                self.task.fail("too many consecutive tool failures")
                break
            if stop_on_error and failed:
                self.task.fail("tool step failed")
                break
        else:
            self.task.complete()
        return results

    def _verify(
        self, name: str, arguments: dict[str, Any], result: ToolResult
    ) -> VerificationResult:
        if not result.ok:
            return VerificationResult.failed(result.error or "tool failed")
        return self.verifier.verify(name, arguments, result.content)

    def _failure_reason(
        self, result: ToolResult, verification: VerificationResult
    ) -> str:
        if not result.ok:
            return result.content or result.error or "tool failed"
        return verification.reason or "verification failed"

    def _failed_content(
        self, result: ToolResult, verification: VerificationResult
    ) -> str:
        if not result.ok:
            return result.content
        reason = (verification.reason or "verification failed")[:300]
        return (
            f"TOOL ERROR: verification failed: {reason}. "
            f"Result may be incomplete:\n{result.content}"
        )

    def _register_failure(self) -> None:
        self._failure_streak += 1

    def _audit(self, event: str, **fields: Any) -> None:
        if self.audit_callback is None:
            return
        try:
            self.audit_callback(event, **fields)
        except Exception:
            pass

    def _mission(self, method: str, *args: Any, **kwargs: Any) -> Any:
        if not self.mission_id:
            return None
        try:
            from carvy.mission import get_mission_manager

            manager = get_mission_manager()
            return getattr(manager, method)(*args, **kwargs)
        except Exception:
            return None
