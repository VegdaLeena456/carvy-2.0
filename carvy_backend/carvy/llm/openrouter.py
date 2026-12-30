"""OpenRouter implementation of the LLM provider interface."""

from __future__ import annotations

import inspect
import json
from typing import Any

import httpx

from carvy.core.config import LLMSettings

from .base import (
    LLMConnectionError,
    LLMContextError,
    LLMError,
    LLMProvider,
    LLMResponse,
    LLMTimeoutError,
    TextCallback,
    ToolCall,
)

_CONTEXT_MARKERS = (
    "context length",
    "context window",
    "maximum context",
    "too many tokens",
    "too large",
)

_RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}


def _content_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if item.get("type") in {"text", "output_text"} or "text" in item:
                    parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return str(value)


def _parse_arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _normalise_tool_calls(
    raw_calls: Any,
) -> tuple[list[ToolCall], list[dict[str, Any]]]:
    calls: list[ToolCall] = []
    raw_messages: list[dict[str, Any]] = []
    for index, raw_call in enumerate(raw_calls or []):
        if not isinstance(raw_call, dict):
            continue
        function = raw_call.get("function") or {}
        name = str(function.get("name") or raw_call.get("name") or "")
        arguments = _parse_arguments(function.get("arguments"))
        call_id = raw_call.get("id") or f"call_{index + 1}"
        calls.append(
            ToolCall(
                name=name,
                arguments=arguments,
                raw=raw_call,
                id=str(call_id),
            )
        )
        raw_messages.append(
            {
                "id": str(call_id),
                "type": "function",
                "function": {"name": name, "arguments": arguments},
            }
        )
    return calls, raw_messages


def _normalise_messages(messages: list[Any]) -> list[dict[str, Any]]:
    """Convert Carvy's mixed provider message shapes to OpenAI chat format."""
    converted: list[dict[str, Any]] = []
    pending_calls: dict[str, list[str]] = {}

    for raw in messages:
        if not isinstance(raw, dict):
            raw = {
                "role": getattr(raw, "role", "user"),
                "content": getattr(raw, "content", ""),
                "tool_calls": getattr(raw, "tool_calls", None),
            }
        role = str(raw.get("role") or "user")
        if role == "assistant":
            content = _content_text(raw.get("content"))
            message: dict[str, Any] = {"role": "assistant", "content": content}
            tool_calls = raw.get("tool_calls") or []
            normalised_calls: list[dict[str, Any]] = []
            for index, call in enumerate(tool_calls):
                if isinstance(call, dict):
                    function = call.get("function") or {}
                    if isinstance(function, dict):
                        name = str(function.get("name") or call.get("name") or "")
                        arguments = function.get("arguments")
                    else:
                        name = str(
                            getattr(function, "name", None)
                            or call.get("name")
                            or ""
                        )
                        arguments = getattr(function, "arguments", None)
                    call_id = call.get("id")
                else:
                    function = getattr(call, "function", None)
                    name = str(
                        getattr(function, "name", None)
                        or getattr(call, "name", "")
                        or ""
                    )
                    arguments = getattr(function, "arguments", None)
                    if arguments is None:
                        arguments = getattr(call, "arguments", None)
                    call_id = getattr(call, "id", None)
                if isinstance(arguments, str):
                    serialised = arguments
                else:
                    serialised = json.dumps(arguments or {}, ensure_ascii=False)
                call_id = str(call_id or f"call_{len(converted)}_{index + 1}")
                normalised_calls.append(
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {"name": name, "arguments": serialised},
                    }
                )
                pending_calls.setdefault(name, []).append(call_id)
            if normalised_calls:
                message["tool_calls"] = normalised_calls
            converted.append(message)
            continue

        if role == "tool":
            tool_name = str(raw.get("tool_name") or raw.get("name") or "")
            call_id = raw.get("tool_call_id")
            if not call_id:
                queue = pending_calls.get(tool_name) or []
                call_id = queue.pop(0) if queue else tool_name
            converted.append(
                {
                    "role": "tool",
                    "tool_call_id": str(call_id),
                    "content": _content_text(raw.get("content")),
                }
            )
            continue

        if role not in {"system", "user"}:
            role = "user"
        converted.append(
            {"role": role, "content": _content_text(raw.get("content"))}
        )

    return converted


def _classify_http_status(status_code: int, body: str) -> LLMError:
    lowered = (body or "").lower()
    if any(marker in lowered for marker in _CONTEXT_MARKERS) or status_code == 413:
        return LLMContextError("The request exceeded the model's context window.")
    if status_code in {401, 403}:
        return LLMError(
            "OpenRouter authentication failed. Check OPENROUTER_API_KEY."
        )
    if status_code == 404:
        return LLMError("The selected OpenRouter model is unavailable.")
    if status_code in {408, 504}:
        return LLMTimeoutError("OpenRouter did not respond in time.")
    if status_code == 429:
        return LLMConnectionError("OpenRouter is rate-limiting requests.")
    if status_code >= 500:
        return LLMConnectionError("OpenRouter is temporarily unavailable.")
    if status_code in _RETRYABLE_STATUS:
        return LLMConnectionError("OpenRouter is temporarily unavailable.")
    return LLMError(f"OpenRouter request failed (HTTP {status_code}).")


def _classify_exception(exc: BaseException) -> LLMError:
    if isinstance(exc, LLMError):
        return exc
    if isinstance(exc, httpx.TimeoutException):
        return LLMTimeoutError("OpenRouter did not respond in time.")
    if isinstance(exc, httpx.RequestError):
        return LLMConnectionError("OpenRouter is offline or unreachable.")
    return LLMError("OpenRouter request failed.")


class OpenRouterProvider(LLMProvider):
    """One OpenRouter model via the OpenAI-compatible chat completions API."""

    def __init__(
        self,
        settings: LLMSettings,
        model: str,
        client_factory: Any | None = None,
    ) -> None:
        self.settings = settings
        self.model = model
        self._client_factory = client_factory or self._default_client

    def _default_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self.settings.timeout_seconds)

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.settings.openrouter_api_key}",
            "Content-Type": "application/json",
        }
        if self.settings.openrouter_site_url:
            headers["HTTP-Referer"] = self.settings.openrouter_site_url
        if self.settings.openrouter_app_name:
            headers["X-Title"] = self.settings.openrouter_app_name
        return headers

    def _url(self) -> str:
        return f"{self.settings.openrouter_base_url.rstrip('/')}/chat/completions"

    def _payload(
        self,
        messages: list[Any],
        tools: list[dict[str, Any]] | None,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": _normalise_messages(messages),
            "stream": stream,
        }
        if tools:
            payload["tools"] = tools
        return payload

    def _require_key(self) -> None:
        if not self.settings.openrouter_api_key:
            raise LLMConnectionError(
                "OpenRouter API key is not configured. Set OPENROUTER_API_KEY."
            )

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
    ) -> LLMResponse:
        self._require_key()
        payload = self._payload(messages, tools, stream=False)
        try:
            async with self._client_factory() as client:
                response = await client.post(
                    self._url(),
                    headers=self._headers(),
                    json=payload,
                )
        except Exception as exc:
            raise _classify_exception(exc) from exc

        if response.status_code >= 400:
            raise _classify_http_status(response.status_code, response.text)

        try:
            data = response.json()
        except (TypeError, ValueError) as exc:
            raise LLMError("OpenRouter returned an invalid response.") from exc

        if isinstance(data, dict) and data.get("error"):
            error = data.get("error")
            text = (
                str(error.get("message") or "")
                if isinstance(error, dict)
                else str(error)
            )
            code = error.get("code") if isinstance(error, dict) else None
            status = code if isinstance(code, int) else 502
            raise _classify_http_status(status, text)

        choices = data.get("choices") if isinstance(data, dict) else None
        if not choices:
            raise LLMError("OpenRouter returned no choices.")
        message = choices[0].get("message") or {}
        content = _content_text(message.get("content"))
        tool_calls, raw_calls = _normalise_tool_calls(message.get("tool_calls"))
        raw = {"role": "assistant", "content": content}
        if raw_calls:
            raw["tool_calls"] = raw_calls
        return LLMResponse(content=content, tool_calls=tool_calls, raw=raw)

    async def stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
        on_text: TextCallback | None = None,
    ) -> str:
        self._require_key()
        payload = self._payload(messages, tools, stream=True)
        full_text = ""
        try:
            async with self._client_factory() as client:
                async with client.stream(
                    "POST",
                    self._url(),
                    headers=self._headers(),
                    json=payload,
                ) as response:
                    if response.status_code >= 400:
                        body = await response.aread()
                        raise _classify_http_status(
                            response.status_code,
                            body.decode("utf-8", "replace"),
                        )
                    async for line in response.aiter_lines():
                        stripped = line.strip()
                        if not stripped or not stripped.startswith("data:"):
                            continue
                        raw_data = stripped[5:].strip()
                        if raw_data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(raw_data)
                        except (TypeError, ValueError):
                            continue
                        if not isinstance(chunk, dict):
                            continue
                        if chunk.get("error"):
                            error = chunk["error"]
                            text = (
                                str(error.get("message") or "")
                                if isinstance(error, dict)
                                else str(error)
                            )
                            code = error.get("code") if isinstance(error, dict) else None
                            status = code if isinstance(code, int) else 502
                            raise _classify_http_status(status, text)
                        choices = chunk.get("choices") or []
                        for choice in choices:
                            if not isinstance(choice, dict):
                                continue
                            delta = choice.get("delta") or {}
                            piece = _content_text(delta.get("content"))
                            if not piece:
                                continue
                            full_text += piece
                            if on_text is not None:
                                result = on_text(piece)
                                if inspect.isawaitable(result):
                                    await result
        except LLMError:
            raise
        except Exception as exc:
            raise _classify_exception(exc) from exc
        return full_text
