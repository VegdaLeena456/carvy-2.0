import asyncio
import json
import unittest

import httpx

from carvy.core.config import (
    DEFAULT_OPENROUTER_MODELS,
    LLMSettings,
)
from carvy.llm.base import (
    LLMConnectionError,
    LLMProvider,
    LLMResponse,
)
from carvy.llm.fallback import FallbackProvider
from carvy.llm.openrouter import OpenRouterProvider


def make_settings(**overrides):
    values = {
        "host": "http://ollama.test",
        "model": "ollama-model",
        "num_ctx": 2048,
        "retries": 1,
        "timeout_seconds": 10.0,
        "tool_result_max_chars": 2000,
        "provider_order": ("openrouter", "ollama"),
        "openrouter_api_key": "or-test-key",
        "openrouter_base_url": "https://openrouter.test/api/v1",
        "openrouter_models": ("model-a", "model-b"),
        "openrouter_site_url": "http://carvy.test",
        "openrouter_app_name": "Carvy Test",
    }
    values.update(overrides)
    return LLMSettings(**values)


def mock_client(handler):
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


class OpenRouterProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_sends_openai_payload_and_normalises_tool_calls(self):
        captured = {}

        def handler(request):
            captured["url"] = str(request.url)
            captured["auth"] = request.headers.get("authorization")
            captured["title"] = request.headers.get("x-title")
            captured["payload"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "chrome_click",
                                            "arguments": '{"selector": "#play"}',
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
            )

        provider = OpenRouterProvider(
            make_settings(), "model-a", client_factory=mock_client(handler)
        )
        response = await provider.chat(
            [{"role": "user", "content": "click play"}],
            tools=[{"type": "function", "function": {"name": "chrome_click"}}],
        )

        self.assertEqual(captured["url"], "https://openrouter.test/api/v1/chat/completions")
        self.assertEqual(captured["auth"], "Bearer or-test-key")
        self.assertEqual(captured["title"], "Carvy Test")
        self.assertEqual(captured["payload"]["model"], "model-a")
        self.assertFalse(captured["payload"]["stream"])
        self.assertEqual(captured["payload"]["tools"][0]["function"]["name"], "chrome_click")
        self.assertEqual(len(response.tool_calls), 1)
        self.assertEqual(response.tool_calls[0].name, "chrome_click")
        self.assertEqual(response.tool_calls[0].arguments, {"selector": "#play"})
        self.assertEqual(response.tool_calls[0].id, "call_1")

    async def test_chat_converts_tool_results_to_openai_format(self):
        captured = {}

        def handler(request):
            captured["payload"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={"choices": [{"message": {"role": "assistant", "content": "Done."}}]},
            )

        provider = OpenRouterProvider(
            make_settings(), "model-a", client_factory=mock_client(handler)
        )
        messages = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "click"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_abc",
                        "type": "function",
                        "function": "ignored",
                    }
                ],
            },
            {"role": "tool", "tool_name": "chrome_click", "content": "clicked"},
        ]
        # Use a well-formed assistant tool call to verify id matching.
        messages[2] = {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_abc",
                    "type": "function",
                    "function": {"name": "chrome_click", "arguments": {"selector": "x"}},
                }
            ],
        }
        response = await provider.chat(messages)

        sent = captured["payload"]["messages"]
        self.assertEqual(sent[2]["tool_calls"][0]["function"]["arguments"], '{"selector": "x"}')
        self.assertEqual(sent[3], {"role": "tool", "tool_call_id": "call_abc", "content": "clicked"})
        self.assertEqual(response.content, "Done.")

    async def test_stream_forwards_text_deltas(self):
        events = (
            'data: {"choices":[{"delta":{"content":"Hel"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"lo"}}]}\n\n'
            "data: [DONE]\n\n"
        )

        def handler(request):
            payload = json.loads(request.content)
            self.assertTrue(payload["stream"])
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=events.encode(),
            )

        provider = OpenRouterProvider(
            make_settings(), "model-a", client_factory=mock_client(handler)
        )
        pieces = []
        reply = await provider.stream(
            [{"role": "user", "content": "hi"}], on_text=pieces.append
        )

        self.assertEqual(reply, "Hello")
        self.assertEqual(pieces, ["Hel", "lo"])

    async def test_rate_limit_is_classified_as_connection_error(self):
        def handler(request):
            return httpx.Response(429, json={"error": {"message": "rate limit"}})

        provider = OpenRouterProvider(
            make_settings(), "model-a", client_factory=mock_client(handler)
        )
        with self.assertRaises(LLMConnectionError):
            await provider.chat([{"role": "user", "content": "hi"}])

    async def test_missing_api_key_fails_clearly(self):
        provider = OpenRouterProvider(
            make_settings(openrouter_api_key=""), "model-a"
        )
        with self.assertRaises(LLMConnectionError) as caught:
            await provider.chat([{"role": "user", "content": "hi"}])
        self.assertIn("OPENROUTER_API_KEY", str(caught.exception))


class _ScriptedProvider(LLMProvider):
    def __init__(self, *, response=None, stream_text="", error=None, emit_before_error=False):
        self.response = response
        self.stream_text = stream_text
        self.error = error
        self.emit_before_error = emit_before_error
        self.calls = 0

    async def chat(self, messages, tools=None, options=None):
        self.calls += 1
        if self.error:
            raise self.error
        return self.response or LLMResponse()

    async def stream(self, messages, tools=None, options=None, on_text=None):
        self.calls += 1
        if self.emit_before_error and on_text:
            on_text("partial")
        if self.error:
            raise self.error
        if self.stream_text and on_text:
            on_text(self.stream_text)
        return self.stream_text


class _HangingProvider(LLMProvider):
    def __init__(self):
        self.calls = 0

    async def chat(self, messages, tools=None, options=None):
        self.calls += 1
        await asyncio.sleep(10)
        return LLMResponse(content="late")

    async def stream(self, messages, tools=None, options=None, on_text=None):
        self.calls += 1
        await asyncio.sleep(10)
        return "late"


class FallbackProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_falls_back_after_provider_timeout(self):
        first = _HangingProvider()
        second = _ScriptedProvider(response=LLMResponse(content="local reply"))
        provider = FallbackProvider(
            [("openrouter:a", first), ("openrouter:b", second)],
            provider_timeout_seconds=0.05,
        )

        response = await provider.chat([{"role": "user", "content": "hi"}])

        self.assertEqual(response.content, "local reply")
        self.assertEqual(first.calls, 1)
        self.assertEqual(second.calls, 1)

    async def test_stream_falls_back_after_first_token_timeout(self):
        first = _HangingProvider()
        second = _ScriptedProvider(stream_text="local")
        provider = FallbackProvider(
            [("openrouter:a", first), ("openrouter:b", second)],
            provider_timeout_seconds=1.0,
            stream_first_token_timeout_seconds=0.05,
        )
        pieces = []

        reply = await provider.stream(
            [{"role": "user", "content": "hi"}], on_text=pieces.append
        )

        self.assertEqual(reply, "local")
        self.assertEqual(pieces, ["local"])
        self.assertEqual(first.calls, 1)
        self.assertEqual(second.calls, 1)

    async def test_chat_falls_back_in_order_to_next_provider(self):
        first = _ScriptedProvider(error=LLMConnectionError("openrouter down"))
        second = _ScriptedProvider(response=LLMResponse(content="local reply"))
        provider = FallbackProvider([("openrouter", first), ("ollama", second)])

        response = await provider.chat([{"role": "user", "content": "hi"}])

        self.assertEqual(response.content, "local reply")
        self.assertEqual(first.calls, 1)
        self.assertEqual(second.calls, 1)

    async def test_chat_falls_back_when_model_returns_empty(self):
        first = _ScriptedProvider(response=LLMResponse(content=""))
        second = _ScriptedProvider(response=LLMResponse(content="ok"))
        provider = FallbackProvider([("openrouter:a", first), ("openrouter:b", second)])

        response = await provider.chat([{"role": "user", "content": "hi"}])

        self.assertEqual(response.content, "ok")
        self.assertEqual(first.calls, 1)
        self.assertEqual(second.calls, 1)

    async def test_stream_falls_back_before_any_text_is_emitted(self):
        first = _ScriptedProvider(error=LLMConnectionError("openrouter down"))
        second = _ScriptedProvider(stream_text="local")
        provider = FallbackProvider([("openrouter", first), ("ollama", second)])
        pieces = []

        reply = await provider.stream(
            [{"role": "user", "content": "hi"}], on_text=pieces.append
        )

        self.assertEqual(reply, "local")
        self.assertEqual(pieces, ["local"])
        self.assertEqual(first.calls, 1)
        self.assertEqual(second.calls, 1)

    async def test_stream_does_not_duplicate_after_partial_output(self):
        first = _ScriptedProvider(
            error=LLMConnectionError("dropped"),
            emit_before_error=True,
        )
        second = _ScriptedProvider(stream_text="local")
        provider = FallbackProvider([("openrouter", first), ("ollama", second)])
        pieces = []

        with self.assertRaises(LLMConnectionError):
            await provider.stream(
                [{"role": "user", "content": "hi"}], on_text=pieces.append
            )

        self.assertEqual(pieces, ["partial"])
        self.assertEqual(second.calls, 0)

    async def test_build_provider_respects_manual_order_and_models(self):
        from card_core import build_provider

        chain = build_provider(
            make_settings(provider_order=("ollama", "openrouter"))
        )
        self.assertIsInstance(chain, FallbackProvider)
        self.assertEqual(
            [name for name, _provider in chain.providers],
            ["ollama", "openrouter:model-a", "openrouter:model-b"],
        )

        chain = build_provider(
            make_settings(provider_order=("openrouter", "ollama"))
        )
        self.assertEqual(
            [name for name, _provider in chain.providers],
            [
                "openrouter:model-a",
                "openrouter:model-b",
                "ollama",
            ],
        )

        without_key = build_provider(
            make_settings(openrouter_api_key="", provider_order=("openrouter", "ollama"))
        )
        self.assertEqual(without_key.__class__.__name__, "OllamaProvider")


if __name__ == "__main__":
    unittest.main()
