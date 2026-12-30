import asyncio
import base64
import tempfile
import threading
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import main


class MainPermissionTests(unittest.TestCase):
    def setUp(self):
        settings = replace(
            main._settings,
            auth_token="secret",
            extension_token="",
            allowed_origins=("http://testserver",),
        )
        self.settings_patch = patch.object(main, "_settings", settings)
        self.settings_patch.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.settings_patch.stop()

    def connect(self):
        context = self.client.websocket_connect("/ws?token=secret")
        ws = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.assertEqual(ws.receive_json()["type"], "settings")
        self.assertEqual(ws.receive_json()["type"], "extension_status")
        return ws

    def test_text_frame_ignores_client_supplied_permissions(self):
        ws = self.connect()
        active_context = {"permitted": False}

        with (
            patch.object(
                main, "get_active_context", return_value=active_context
            ) as get_context,
            patch.object(
                main, "ask_ollama_with_tools", new=AsyncMock(return_value="hello")
            ),
            patch.object(main, "generate_speech", new=AsyncMock(return_value=None)),
            patch.object(main, "save_permissions") as save_permissions,
        ):
            ws.send_json(
                {
                    "type": "text",
                    "text": "hello",
                    "permissions": {
                        "contextEnabled": True,
                        "readVisibleText": True,
                        "browserControl": True,
                    },
                }
            )
            self.assertEqual(ws.receive_json()["type"], "status")
            self.assertEqual(ws.receive_json()["type"], "done")
            self.assertEqual(ws.receive_json()["type"], "status")

        save_permissions.assert_not_called()
        get_context.assert_called_once_with(None, "hello")

    def test_stop_cancels_in_flight_turn(self):
        ws = self.connect()
        started = threading.Event()
        cancelled = threading.Event()

        async def slow_ask(*_args, **_kwargs):
            started.set()
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                cancelled.set()
                raise
            return "late reply"

        with (
            patch.object(
                main, "get_active_context", return_value={"permitted": False}
            ),
            patch.object(main, "ask_ollama_with_tools", new=slow_ask),
            patch.object(main, "generate_speech", new=AsyncMock(return_value=None)),
        ):
            ws.send_json({"type": "text", "text": "do a long task"})
            self.assertEqual(ws.receive_json()["type"], "status")
            self.assertTrue(started.wait(2))
            ws.send_json({"type": "stop"})
            self.assertEqual(ws.receive_json()["type"], "status")
            self.assertTrue(cancelled.wait(2))

    def test_audio_falls_back_to_client_transcript_when_asr_returns_empty(self):
        ws = self.connect()
        ask = AsyncMock(return_value="hello")

        with (
            patch.object(main, "transcribe_audio_bytes", return_value=""),
            patch.object(
                main, "get_active_context", return_value={"permitted": False}
            ),
            patch.object(main, "ask_ollama_with_tools", new=ask),
            patch.object(main, "generate_speech", new=AsyncMock(return_value=None)),
        ):
            ws.send_json(
                {
                    "type": "audio",
                    "data": base64.b64encode(b"audio-bytes").decode(),
                    "mimeType": "audio/webm",
                    "transcript": "  increase brightness to 80  ",
                }
            )
            messages = [ws.receive_json() for _ in range(4)]

        self.assertEqual(
            messages[0],
            {"type": "transcript", "text": "increase brightness to 80"},
        )
        self.assertEqual(messages[1]["type"], "status")
        self.assertEqual(messages[2]["type"], "done")
        self.assertEqual(messages[3]["type"], "status")
        self.assertEqual(ask.await_args.args[0], "increase brightness to 80")

    def test_audio_falls_back_to_client_transcript_when_asr_raises(self):
        ws = self.connect()
        ask = AsyncMock(return_value="hello")

        with (
            patch.object(
                main,
                "transcribe_audio_bytes",
                side_effect=RuntimeError("asr unavailable"),
            ),
            patch.object(
                main, "get_active_context", return_value={"permitted": False}
            ),
            patch.object(main, "ask_ollama_with_tools", new=ask),
            patch.object(main, "generate_speech", new=AsyncMock(return_value=None)),
        ):
            ws.send_json(
                {
                    "type": "audio",
                    "data": base64.b64encode(b"audio-bytes").decode(),
                    "mimeType": "audio/webm",
                    "transcript": "mute the computer",
                }
            )
            messages = [ws.receive_json() for _ in range(4)]

        self.assertEqual(
            messages[0],
            {"type": "transcript", "text": "mute the computer"},
        )
        self.assertEqual(ask.await_args.args[0], "mute the computer")

    def test_preview_uses_saved_permissions_only(self):
        ws = self.connect()

        with patch.object(
            main, "get_active_context", return_value={"permitted": False}
        ) as get_context:
            ws.send_json(
                {
                    "type": "preview_context",
                    "permissions": {"contextEnabled": True},
                }
            )
            self.assertEqual(ws.receive_json()["type"], "context_preview")

        get_context.assert_called_once_with()


class StreamingSpeechTests(unittest.IsolatedAsyncioTestCase):
    async def test_finish_speaks_the_whole_reply(self):
        sent = []
        spoken = []

        async def send(payload):
            sent.append(payload)

        async def fake_generate_speech(text):
            spoken.append(text)
            handle = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
            handle.write(b"mp3")
            handle.close()
            return handle.name

        with patch.object(main, "generate_speech", new=fake_generate_speech):
            speech = main._StreamingSpeech(send)
            speech.feed("Ah, hello again! I'm Carvy, created by Leena. ")
            speech.feed(
                "Just here to make sure you don't miss a thing. "
                "What can I do for you today?"
            )
            await speech.finish()

        reply = (
            "Ah, hello again! I'm Carvy, created by Leena. "
            "Just here to make sure you don't miss a thing. "
            "What can I do for you today?"
        )
        self.assertGreaterEqual(len(spoken), 1)
        self.assertEqual("".join(spoken), reply)
        audio_messages = [p for p in sent if p.get("type") == "audio"]
        self.assertEqual(len(audio_messages), len(spoken))
        self.assertEqual([p.get("text") for p in audio_messages], spoken)
        self.assertFalse([p for p in sent if p.get("type") == "token"])

    async def test_failed_synthesis_still_streams_text(self):
        sent = []

        async def send(payload):
            sent.append(payload)

        with patch.object(main, "generate_speech", new=AsyncMock(return_value=None)):
            speech = main._StreamingSpeech(send)
            speech.feed("This answer has no audio.")
            await speech.finish()

        tokens = [p for p in sent if p.get("type") == "token"]
        self.assertEqual("".join(p["content"] for p in tokens), "This answer has no audio.")
        self.assertFalse([p for p in sent if p.get("type") == "audio"])

    async def test_synthesis_timeout_falls_back_to_text(self):
        sent = []

        async def send(payload):
            sent.append(payload)

        async def stalled_generate_speech(text):
            await asyncio.sleep(60)
            return None

        with (
            patch.object(main, "generate_speech", new=stalled_generate_speech),
            patch.object(main, "TTS_TIMEOUT_SECONDS", 0.01),
        ):
            speech = main._StreamingSpeech(send)
            speech.feed("This synthesis call never finishes.")
            await asyncio.wait_for(speech.finish(), timeout=1)

        tokens = [p for p in sent if p.get("type") == "token"]
        self.assertEqual(
            "".join(p["content"] for p in tokens),
            "This synthesis call never finishes.",
        )
        self.assertFalse([p for p in sent if p.get("type") == "audio"])


if __name__ == "__main__":
    unittest.main()
