"""Ordered provider fallback: try each model/provider until one replies."""

from __future__ import annotations

import asyncio
from typing import Any

from .base import (
    LLMConnectionError,
    LLMError,
    LLMProvider,
    LLMResponse,
    LLMTimeoutError,
    TextCallback,
)
from .ollama import classify_llm_error


class FallbackProvider(LLMProvider):
    """Route requests through ordered providers/models with automatic fallback."""

    def __init__(
        self,
        providers: list[tuple[str, LLMProvider]],
        *,
        provider_timeout_seconds: float = 60.0,
        stream_first_token_timeout_seconds: float = 20.0,
    ) -> None:
        self.providers = list(providers)
        self.provider_timeout_seconds = max(
            0.0, float(provider_timeout_seconds or 0.0)
        )
        self.stream_first_token_timeout_seconds = max(
            0.0, float(stream_first_token_timeout_seconds or 0.0)
        )

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
    ) -> LLMResponse:
        last_error: LLMError | None = None
        for name, provider in self.providers:
            try:
                request = provider.chat(messages, tools=tools, options=options)
                if self.provider_timeout_seconds > 0:
                    response = await asyncio.wait_for(
                        request, timeout=self.provider_timeout_seconds
                    )
                else:
                    response = await request
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if isinstance(exc, asyncio.TimeoutError):
                    error: LLMError = LLMTimeoutError(
                        f"{name} did not respond in time."
                    )
                else:
                    error = classify_llm_error(exc)
                last_error = error
                print(f"-> Provider {name} failed: {error}; trying next")
                continue
            if (response.content or "").strip() or response.tool_calls:
                return response
            last_error = LLMError("The AI model returned an empty response.")
            print(f"-> Provider {name} returned empty response; trying next")
        if last_error is not None:
            raise last_error
        raise LLMConnectionError("No AI provider is configured.")

    async def stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
        on_text: TextCallback | None = None,
    ) -> str:
        last_error: LLMError | None = None
        for name, provider in self.providers:
            emitted = False
            first_token = asyncio.Event()

            def relay(piece: str):
                nonlocal emitted
                if piece:
                    emitted = True
                    first_token.set()
                if on_text is not None:
                    return on_text(piece)
                return None

            task: asyncio.Task[str] | None = None
            try:
                task = asyncio.create_task(
                    provider.stream(
                        messages,
                        tools=tools,
                        options=options,
                        on_text=relay if on_text is not None else None,
                    )
                )
                if self.stream_first_token_timeout_seconds > 0:
                    token_wait = asyncio.create_task(first_token.wait())
                    try:
                        done, _pending = await asyncio.wait(
                            {task, token_wait},
                            timeout=self.stream_first_token_timeout_seconds,
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                    finally:
                        token_wait.cancel()
                        try:
                            await token_wait
                        except (asyncio.CancelledError, Exception):
                            pass
                    if not done:
                        raise LLMTimeoutError(
                            f"{name} did not start responding within "
                            f"{self.stream_first_token_timeout_seconds:g} seconds."
                        )
                    if task in done:
                        reply = task.result()
                    elif self.provider_timeout_seconds > 0:
                        reply = await asyncio.wait_for(
                            task, timeout=self.provider_timeout_seconds
                        )
                    else:
                        reply = await task
                elif self.provider_timeout_seconds > 0:
                    reply = await asyncio.wait_for(
                        task, timeout=self.provider_timeout_seconds
                    )
                else:
                    reply = await task
            except asyncio.CancelledError:
                if task is not None and not task.done():
                    task.cancel()
                raise
            except Exception as exc:
                if task is not None and not task.done():
                    task.cancel()
                if emitted:
                    raise
                if isinstance(exc, asyncio.TimeoutError):
                    error: LLMError = LLMTimeoutError(
                        f"{name} did not respond in time."
                    )
                else:
                    error = classify_llm_error(exc)
                last_error = error
                print(f"-> Provider {name} failed: {error}; trying next")
                continue
            if (reply or "").strip() or emitted:
                return reply
            last_error = LLMError("The AI model returned an empty response.")
            print(f"-> Provider {name} returned empty response; trying next")
        if last_error is not None:
            raise last_error
        raise LLMConnectionError("No AI provider is configured.")
