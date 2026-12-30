"""Retry policy, failure classification, and honest final-answer recovery.

Recovery is deliberately conservative:

- only non-destructive calls are retried automatically;
- only transient failures (timeouts, connection/service errors) and retryable
  verification failures (for example an empty result) are retried;
- approval denials, unknown tools, validation errors, and repeated-call guards
  are never retried;
- when a task still fails, the final answer is annotated so the model cannot
  silently claim success.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from carvy.brain.task_state import TaskState, TaskStatus
from carvy.brain.verifier import VerificationResult
from carvy.tools.base import ToolResult
from carvy.tools.policy import is_destructive_tool

DEFAULT_MAX_RETRIES = 1
DEFAULT_RETRY_DELAY_SECONDS = 0.5
DEFAULT_MAX_FAILURE_STREAK = 3
MAX_RETRY_DELAY_SECONDS = 5.0

_NON_RETRYABLE_MARKERS = (
    "approval",
    "denied",
    "repeated call",
    "unknown tool",
    "validation",
    "not available in this request",
)

_TRANSIENT_RE = re.compile(
    r"("
    r"timeout|timed out|connection|connect(?:ion)?\s+(?:error|refused|reset)"
    r"|network|temporarily|temporary failure|rate limit|too many requests"
    r"|unreachable|reset by peer|broken pipe|service unavailable|try again"
    r"|\b(?:502|503|504)\b"
    r")",
    re.IGNORECASE,
)

_FAILURE_ACK_RE = re.compile(
    r"\b("
    r"fail(?:ed|ure|s)?|error(?:s)?|couldn'?t|could not|unable|not able"
    r"|blocked|didn'?t|did not|cancel(?:l)?ed|unsuccessful|not successful"
    r"|problem|issue"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int = DEFAULT_MAX_RETRIES
    delay_seconds: float = DEFAULT_RETRY_DELAY_SECONDS
    max_failure_streak: int = DEFAULT_MAX_FAILURE_STREAK

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "max_retries", max(0, min(3, int(self.max_retries)))
        )
        object.__setattr__(
            self,
            "delay_seconds",
            max(0.0, min(MAX_RETRY_DELAY_SECONDS, float(self.delay_seconds))),
        )
        object.__setattr__(
            self,
            "max_failure_streak",
            max(1, min(10, int(self.max_failure_streak))),
        )

    def delay_for(self, retry_number: int) -> float:
        """Exponential backoff for a 1-based retry number."""
        exponent = max(0, int(retry_number) - 1)
        return min(self.delay_seconds * (2**exponent), MAX_RETRY_DELAY_SECONDS)


def is_destructive_call(
    tool_name: str, requires_approval: bool = False
) -> bool:
    return bool(requires_approval) or is_destructive_tool(tool_name)


def is_retryable(
    result: ToolResult,
    verification: VerificationResult,
    tool_name: str,
    *,
    requires_approval: bool = False,
    policy: RetryPolicy | None = None,
) -> bool:
    """Return True only for a safe, transient failure worth retrying."""
    policy = policy or RetryPolicy()
    if policy.max_retries <= 0:
        return False
    if is_destructive_call(tool_name, requires_approval):
        # Never replay a call that may have changed external state.
        return False
    if result.ok and verification.ok:
        return False

    if result.timed_out:
        return True

    if not result.ok:
        error = (result.error or "").lower()
        if any(marker in error for marker in _NON_RETRYABLE_MARKERS):
            return False
        blob = f"{result.error or ''} {result.content or ''}"
        return bool(_TRANSIENT_RE.search(blob))

    if not verification.ok:
        return verification.retryable

    return False


def retry_category(
    result: ToolResult, verification: VerificationResult
) -> str:
    """Short, non-sensitive reason for audit logs."""
    if result.timed_out:
        return "timeout"
    if not result.ok:
        blob = f"{result.error or ''} {result.content or ''}"
        return "transient_error" if _TRANSIENT_RE.search(blob) else "tool_error"
    if not verification.ok:
        if "empty" in verification.reason.lower():
            return "empty_result"
        return "verification_failed"
    return "none"


def final_status_note(task: TaskState | None) -> str:
    """Trusted task summary for the model before a forced final answer."""
    if task is None:
        return ""
    if task.failed_tool_steps == 0 and not task.failure_reason:
        return ""
    parts = [
        f"{task.completed_steps} completed",
        f"{task.failed_tool_steps} failed",
    ]
    if task.retries:
        parts.append(f"{task.retries} retried")
    if task.failure_reason:
        parts.append(f"reason: {task.failure_reason}")
    return (
        "TRUSTED TASK STATUS: "
        + ", ".join(parts)
        + ". Do not claim failed actions succeeded; explain what failed and "
        "what the user can do next."
    )


def reply_acknowledges_failure(reply: str) -> bool:
    return bool(_FAILURE_ACK_RE.search(reply or ""))


def augment_final_reply(
    reply: str, task: TaskState | None
) -> tuple[str, bool]:
    """Append a truthful status note when a task did not complete.

    Returns ``(final_reply, changed)``. A reply that already mentions a failure
    is left untouched so the model is not second-guessed unnecessarily.
    """
    text = reply or ""
    if task is None:
        return text, False
    failed = task.failed_tool_steps
    if failed == 0:
        if task.status is not TaskStatus.FAILED:
            return text, False
        if task.failure_reason == "empty final reply":
            return text, False
        if reply_acknowledges_failure(text):
            return text, False
        note = "Note: the task did not complete successfully."
        if not text.strip():
            return note, True
        return text.rstrip() + "\n\n" + note, True
    if reply_acknowledges_failure(text):
        return text, False

    note = (
        f"Note: {failed} tool step{'s' if failed != 1 else ''} did not "
        "complete successfully. Please check the details above."
    )
    if not text.strip():
        return note, True
    return text.rstrip() + "\n\n" + note, True
