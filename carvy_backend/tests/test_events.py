import unittest

from carvy.core import events


class EventTests(unittest.TestCase):
    def test_status(self):
        self.assertEqual(events.status(events.STATUS_THINKING), {
            "type": "status",
            "status": "thinking",
        })

    def test_token_and_done(self):
        self.assertEqual(events.token("abc"), {"type": "token", "content": "abc"})
        self.assertEqual(events.done("full"), {"type": "done", "text": "full"})

    def test_error(self):
        self.assertEqual(events.error("bad"), {"type": "error", "message": "bad"})

    def test_audio_and_transcript(self):
        self.assertEqual(
            events.audio("abc", "audio/mp3"),
            {"type": "audio", "data": "abc", "mimeType": "audio/mp3"},
        )
        self.assertEqual(
            events.transcript("hello"),
            {"type": "transcript", "text": "hello"},
        )

    def test_settings_and_context(self):
        perms = {"browserControl": False}
        self.assertEqual(
            events.settings(perms),
            {"type": "settings", "permissions": perms},
        )
        context = {"permitted": True}
        self.assertEqual(
            events.context_preview(context),
            {"type": "context_preview", "context": context},
        )
        self.assertEqual(
            events.extension_status(True),
            {"type": "extension_status", "connected": True},
        )

    def test_approval_events(self):
        request = {"id": "r1", "tool": "chrome_click", "summary": "click"}
        self.assertEqual(
            events.approval_request(request),
            {"type": "approval_request", **request},
        )
        self.assertEqual(
            events.approval_result("r1", False, "user denied"),
            {
                "type": "approval_result",
                "id": "r1",
                "approved": False,
                "reason": "user denied",
            },
        )


if __name__ == "__main__":
    unittest.main()
