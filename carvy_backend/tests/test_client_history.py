import tempfile
import unittest
from pathlib import Path

from carvy.core.client_history import (
    clear_client_messages,
    load_client_messages,
    normalize_client_id,
    save_client_messages,
)
from carvy.core.conversation import Conversation


class ClientHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_roundtrip_save_load_and_clear(self):
        client_id = "client-abc-123"
        messages = [
            {"role": "system", "content": "ignored"},
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi there"},
            {"role": "tool", "content": "ignored too"},
        ]

        self.assertTrue(
            save_client_messages(client_id, messages, directory=self.dir)
        )
        loaded = load_client_messages(client_id, directory=self.dir)
        self.assertEqual(
            loaded,
            [
                {"role": "user", "content": "hello"},
                {"role": "assistant", "content": "hi there"},
            ],
        )

        clear_client_messages(client_id, directory=self.dir)
        self.assertEqual(load_client_messages(client_id, directory=self.dir), [])

    def test_invalid_client_ids_are_rejected(self):
        for value in ("", "../evil", "short", "bad id with spaces", None):
            self.assertIsNone(normalize_client_id(value))
        self.assertTrue(
            save_client_messages("../evil", [{"role": "user", "content": "x"}], directory=self.dir)
            is False
        )
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_conversation_restore_and_export(self):
        conversation = Conversation(max_messages=4)
        conversation.restore(
            [
                {"role": "system", "content": "sneaky"},
                {"role": "user", "content": "one"},
                {"role": "assistant", "content": "two"},
                {"role": "user", "content": "three"},
                {"role": "assistant", "content": "four"},
            ]
        )
        exported = conversation.export()
        self.assertEqual([m["role"] for m in exported], ["user", "assistant", "user", "assistant"])
        self.assertNotIn("sneaky", [m["content"] for m in conversation.snapshot()])


if __name__ == "__main__":
    unittest.main()
