import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import context_reader
import main
from carvy.memory import MemoryStore
from carvy.personality import PersonalityEngine


class MemoryAndSystemApiTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        root = Path(self.tempdir.name)
        self.headers = {"Authorization": "Bearer secret"}
        self.memory_store = MemoryStore(path=root / "memory.json")
        settings = replace(
            main._settings,
            auth_token="secret",
            extension_token="",
            allowed_origins=("http://testserver",),
        )
        self.patches = [
            patch.object(main, "_settings", settings),
            patch.object(main, "get_memory_store", lambda: self.memory_store),
            patch.object(
                context_reader, "PERMISSIONS_FILE", str(root / "permissions.json")
            ),
            patch.dict(
                os.environ,
                {
                    "CARVY_AUDIT_LOG": str(root / "audit.log"),
                    "NOTION_TOKEN": "super-secret-notion-value",
                },
            ),
        ]
        for item in self.patches:
            item.start()
        self.engine = PersonalityEngine()
        self.personality_patch = patch.object(main, "get_engine", lambda: self.engine)
        self.personality_patch.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.personality_patch.stop()
        for item in reversed(self.patches):
            item.stop()
        self.tempdir.cleanup()

    def test_memory_crud_requires_auth_and_validates(self):
        self.assertEqual(self.client.get("/memory").status_code, 403)
        listed = self.client.get("/memory", headers=self.headers)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["stats"]["total"], 0)

        self.assertEqual(
            self.client.post("/memory", headers=self.headers, json={"text": ""}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/memory", headers=self.headers, json={"text": "x", "kind": "bogus"}
            ).status_code,
            400,
        )
        created = self.client.post(
            "/memory",
            headers=self.headers,
            json={"text": "Prefers dark mode", "kind": "preference"},
        )
        self.assertEqual(created.status_code, 200)
        entry = created.json()["entry"]
        self.assertTrue(created.json()["created"])
        self.assertEqual(created.json()["stats"]["preferences"], 1)

        updated = self.client.post(
            "/memory",
            headers=self.headers,
            json={"text": "Prefers dark mode", "kind": "fact"},
        )
        self.assertFalse(updated.json()["created"])
        self.assertEqual(updated.json()["stats"]["facts"], 1)

        deleted = self.client.delete(f"/memory/{entry['id']}", headers=self.headers)
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json()["stats"]["total"], 0)
        self.assertEqual(
            self.client.delete(f"/memory/{entry['id']}", headers=self.headers).status_code,
            404,
        )

        self.client.post(
            "/memory", headers=self.headers, json={"text": "Temporary note"}
        )
        self.assertEqual(
            self.client.post("/memory/clear", headers=self.headers, json={}).status_code,
            400,
        )
        cleared = self.client.post(
            "/memory/clear", headers=self.headers, json={"confirm": True}
        )
        self.assertEqual(cleared.json()["cleared"], 1)
        self.assertEqual(self.memory_store.snapshot(), [])

    def test_system_overview_permissions_personality_and_audit(self):
        overview = self.client.get("/system/overview", headers=self.headers)
        self.assertEqual(overview.status_code, 200)
        body = overview.json()
        self.assertEqual(body["service"], "carvy-backend")
        self.assertTrue(body["settings"]["authRequired"])
        self.assertNotIn("super-secret-notion-value", overview.text)
        notion = next(i for i in body["integrations"] if i["id"] == "notion")
        self.assertTrue(notion["configured"])
        self.assertNotIn("secret", notion["detail"].lower())

        self.assertEqual(self.client.get("/system/permissions").status_code, 403)
        permissions = {
            "contextEnabled": True,
            "readVisibleText": False,
            "browserControl": False,
            "apps": {"vscode": True, "browser": False, "terminal": False},
            "customApps": ["Notepad"],
        }
        updated = self.client.put(
            "/system/permissions",
            headers=self.headers,
            json={"permissions": permissions},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertTrue(updated.json()["permissions"]["contextEnabled"])
        self.assertEqual(updated.json()["permissions"]["customApps"], ["notepad"])
        self.assertIn("contextEnabled", updated.json()["changed"])

        rejected = self.client.patch(
            "/system/personality", headers=self.headers, json={"unknown": {}}
        )
        self.assertEqual(rejected.status_code, 400)
        changed = self.client.patch(
            "/system/personality",
            headers=self.headers,
            json={
                "communication": {"default_tone": "calm", "verbosity": "concise"},
                "voice": {"volume": "+10%", "min_chars": 80},
            },
        )
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(
            changed.json()["personality"]["communication"]["default_tone"], "calm"
        )
        self.assertEqual(changed.json()["personality"]["voice"]["min_chars"], 80)
        self.assertEqual(self.engine.config.communication.default_tone, "calm")

        audit_response = self.client.get(
            "/system/audit?limit=50", headers=self.headers
        )
        self.assertEqual(audit_response.status_code, 200)
        events = [entry["event"] for entry in audit_response.json()["entries"]]
        self.assertIn("permissions_updated", events)
        self.assertIn("personality_updated", events)
        self.assertIn("auth_rejected", events)


if __name__ == "__main__":
    unittest.main()
