"""Reusable multi-step tool loop for any LLM provider and tool registry."""

from __future__ import annotations

import json
from typing import Any, Callable

from carvy.brain.executor import TaskExecutor
from carvy.brain.recovery import augment_final_reply, final_status_note
from carvy.core.tool_text import extract_leaked_tool_calls, looks_like_action_json
from carvy.core.untrusted import wrap_tool_output
from carvy.llm.base import LLMProvider, ToolCall
from carvy.llm.errors import is_context_error
from carvy.tools.base import ToolRegistry
from carvy.tools.messages import (
    compact_tool_messages,
    prepare_tool_arguments,
    truncate_tool_text,
)

STOP_TOOL_MESSAGE = (
    "Stop calling tools. Report what you found and did, and state clearly "
    "whether the user's request was completed. If it was not, say exactly "
    "what blocked it."
)
NO_TOOL_NUDGE = (
    "TRUSTED EXECUTION CHECK: You replied without calling a tool, so nothing "
    "was executed. Use the provided tool-calling interface now to perform the "
    "user's request. Never print JSON or pseudo-tool syntax as the action."
)
MALFORMED_ACTION_NUDGE = (
    "TRUSTED EXECUTION CHECK: Your previous message contained a tool action as "
    "plain JSON text. Plain JSON is not executed. Call the matching tool "
    "through the tool-calling interface with the correct arguments now."
)
HONEST_UNEXECUTED_REPLY = (
    "I couldn't execute that action because no tool was called, so nothing "
    "was changed."
)


async def run_tool_loop(
    provider: LLMProvider,
    registry: ToolRegistry,
    messages: list[Any],
    on_text: Callable[[str], None],
    *,
    max_rounds: int = 10,
    max_tool_result_chars: int = 12000,
    result_hint: Callable[[str], str | None] | None = None,
    executor: TaskExecutor | None = None,
    audit_callback: Callable[..., None] | None = None,
) -> str:
    """Run model/tool rounds until the model answers without a tool call."""
    schemas = registry.schemas()
    nudged = False
    recovered_count = 0

    for _ in range(max_rounds):
        try:
            response = await provider.chat(messages=messages, tools=schemas)
        except Exception as exc:
            if not is_context_error(exc):
                raise
            print("-> Prompt overflowed the context; compacting tool results and retrying")
            compact_tool_messages(messages, max_chars=max_tool_result_chars)
            response = await provider.chat(messages=messages, tools=schemas)

        if not response.tool_calls:
            reply = response.content or ""
            recovered = extract_leaked_tool_calls(reply, registry)
            if recovered:
                recovered_count += 1
                for offset, call in enumerate(recovered):
                    call.id = f"textcall_{recovered_count}_{offset + 1}"
                print(
                    "-> Recovered text action(s):",
                    [call.name for call in recovered],
                )
                await _execute_calls(
                    recovered,
                    messages,
                    registry,
                    max_tool_result_chars=max_tool_result_chars,
                    result_hint=result_hint,
                    executor=executor,
                    recovered=True,
                )
                if executor is not None and executor.should_stop:
                    executor.task.fail("too many consecutive tool failures")
                    return await _force_final(
                        provider,
                        messages,
                        on_text,
                        executor,
                        audit_callback,
                    )
                continue

            if (
                executor is not None
                and executor.task.requires_tool_execution
                and not executor.task.steps
            ):
                malformed = looks_like_action_json(reply)
                if not nudged:
                    if reply.strip():
                        messages.append({"role": "assistant", "content": reply})
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                MALFORMED_ACTION_NUDGE
                                if malformed
                                else NO_TOOL_NUDGE
                            ),
                        }
                    )
                    nudged = True
                    continue
                if malformed:
                    reply = HONEST_UNEXECUTED_REPLY
                    if executor.task.failure_reason is None:
                        executor.task.fail(
                            "assistant returned unexecuted action JSON"
                        )

            if executor is not None:
                reply, _suffix = _finalize_reply(
                    reply, executor, audit_callback
                )
            if reply:
                on_text(reply)
            return reply

        if response.raw is not None:
            messages.append(response.raw)

        await _execute_calls(
            response.tool_calls,
            messages,
            registry,
            max_tool_result_chars=max_tool_result_chars,
            result_hint=result_hint,
            executor=executor,
        )

        if executor is not None and executor.should_stop:
            executor.task.fail("too many consecutive tool failures")
            return await _force_final(
                provider,
                messages,
                on_text,
                executor,
                audit_callback,
            )

    if executor is not None:
        executor.task.fail("tool round limit reached")
    return await _force_final(
        provider, messages, on_text, executor, audit_callback
    )


async def _execute_calls(
    tool_calls: list[ToolCall],
    messages: list[Any],
    registry: ToolRegistry,
    *,
    max_tool_result_chars: int,
    result_hint: Callable[[str], str | None] | None,
    executor: TaskExecutor | None,
    recovered: bool = False,
) -> None:
    if recovered:
        raw_calls = []
        for call in tool_calls:
            raw_calls.append(
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(
                            call.arguments, ensure_ascii=False
                        ),
                    },
                }
            )
        messages.append(
            {"role": "assistant", "content": "", "tool_calls": raw_calls}
        )

    for tool_call in tool_calls:
        tool_name = tool_call.name
        spec = registry.spec(tool_name)
        arguments = prepare_tool_arguments(
            tool_name,
            tool_call.arguments,
            schema=spec.parameters if spec is not None else None,
        )
        print(f"-> Using tool: {tool_name} | {arguments}")

        if executor is not None:
            content_text = await executor.execute_tool(tool_name, arguments)
        else:
            content_text = await registry.execute(tool_name, arguments)
        content_text = truncate_tool_text(content_text, max_tool_result_chars)
        is_error = content_text.startswith("TOOL ERROR:")
        content_text = wrap_tool_output(content_text)
        if result_hint is not None and not is_error:
            hint = result_hint(tool_name)
            if hint:
                content_text += hint

        tool_message = {
            "role": "tool",
            "tool_name": tool_name,
            "content": content_text,
        }
        if tool_call.id:
            tool_message["tool_call_id"] = tool_call.id
        messages.append(tool_message)

        if executor is not None and executor.should_stop:
            break


def _finalize_reply(
    reply: str,
    executor: TaskExecutor | None,
    audit_callback: Callable[..., None] | None,
) -> tuple[str, str]:
    """Update task status and append a truthful note if needed.

    Returns ``(final_reply, streamed_suffix)``. The suffix is what still needs
    to reach ``on_text`` when the reply was already streamed by the provider.
    """
    if executor is None:
        return reply, ""
    task = executor.task
    if reply.strip():
        task.complete()
    else:
        task.fail("empty final reply")

    augmented, changed = augment_final_reply(reply, task)
    if changed:
        _audit_event(
            audit_callback,
            "final_claim_mismatch",
            failedToolSteps=task.failed_tool_steps,
            retries=task.retries,
        )
    return augmented, augmented[len(reply) :]


async def _force_final(
    provider: LLMProvider,
    messages: list[Any],
    on_text: Callable[[str], None],
    executor: TaskExecutor | None,
    audit_callback: Callable[..., None] | None,
) -> str:
    if executor is not None:
        note = final_status_note(executor.task)
        if note:
            messages.append({"role": "user", "content": note})
    messages.append({"role": "user", "content": STOP_TOOL_MESSAGE})
    reply = await provider.stream(messages=messages, on_text=on_text)
    reply, suffix = _finalize_reply(reply or "", executor, audit_callback)
    if suffix:
        on_text(suffix)
    return reply


def _audit_event(
    audit_callback: Callable[..., None] | None, event: str, **fields: Any
) -> None:
    if audit_callback is None:
        return
    try:
        audit_callback(event, **fields)
    except Exception:
        pass
