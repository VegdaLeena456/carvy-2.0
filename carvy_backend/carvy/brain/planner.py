"""Task construction and independent validation of model-proposed tool calls."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from carvy.brain.intent import Intent, classify_intent
from carvy.brain.task_state import DEFAULT_MAX_TASK_STEPS, TaskState
from carvy.tools.base import ToolRegistry

MAX_OBJECTIVE_CHARS = 500


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    reason: str = ""


def build_task(
    prompt: str,
    *,
    use_tools: bool,
    include_browser: bool = False,
    include_github: bool = False,
    include_notion: bool = False,
    include_computer: bool = False,
    max_steps: int = DEFAULT_MAX_TASK_STEPS,
) -> tuple[TaskState, Intent]:
    intent = classify_intent(
        prompt,
        use_tools=use_tools,
        include_browser=include_browser,
        include_github=include_github,
        include_notion=include_notion,
        include_computer=include_computer,
    )
    task = TaskState(
        objective=(prompt or "").strip()[:MAX_OBJECTIVE_CHARS],
        intent=intent.kind.value,
        max_steps=max(1, int(max_steps)),
    )
    return task, intent


def validate_tool_call(
    name: str, arguments: Any, registry: ToolRegistry
) -> ValidationResult:
    """Validate a model-proposed call before execution.

    The model may choose a tool, but it cannot bypass registry membership,
    required-argument checks, or the simple type checks declared by the tool
    schema (see :meth:`ToolSpec.validate_arguments`).
    """
    if not isinstance(name, str) or not name.strip():
        return ValidationResult(False, "tool name is missing")

    spec = registry.spec(name)
    if spec is None:
        return ValidationResult(
            False, f"tool '{name}' is not available in this request"
        )

    ok, reason = spec.validate_arguments(arguments)
    if not ok:
        return ValidationResult(False, reason)

    return ValidationResult(True)
