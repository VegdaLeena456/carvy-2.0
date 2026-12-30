import json
import tempfile
import unittest
from pathlib import Path

from carvy.memory import (
    MemoryStore,
    auto_save_profile,
    extract_profile_facts,
    handle_memory_command,
    parse_memory_command,
)


class MemoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "memory.json"
        self.store = MemoryStore(path=self.path, max_entries=5)

    def tearDown(self):
        self.temp.cleanup()

    def test_missing_file_is_empty(self):
        self.assertEqual(len(self.store), 0)
        self.assertEqual(self.store.all(), [])

    def test_add_persists_and_reloads(self):
        entry, created = self.store.add(
            "The user prefers tea.", "preference", now=10
        )

        self.assertTrue(created)
        self.assertEqual(entry.kind, "preference")
        self.assertEqual(entry.created_at, 10)
        self.assertEqual(entry.updated_at, 10)
        self.assertEqual(len(self.store), 1)

        reloaded = MemoryStore(path=self.path)
        entries = reloaded.all()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].text, "The user prefers tea.")
        self.assertEqual(entries[0].kind, "preference")
        self.assertEqual(entries[0].id, entry.id)

    def test_duplicate_updates_instead_of_creating(self):
        first, _ = self.store.add("I like tea", "note", now=10)
        second, created = self.store.add("i like TEA", "preference", now=20)

        self.assertFalse(created)
        self.assertEqual(first.id, second.id)
        self.assertEqual(len(self.store), 1)
        self.assertEqual(second.kind, "preference")
        self.assertEqual(second.created_at, 10)
        self.assertEqual(second.updated_at, 20)

    def test_empty_text_is_rejected(self):
        with self.assertRaises(ValueError):
            self.store.add("   ")

    def test_max_entries_keeps_newest(self):
        store = MemoryStore(path=self.path, max_entries=2)
        store.add("one", now=1)
        store.add("two", now=2)
        store.add("three", now=3)

        self.assertEqual(
            [entry.text for entry in store.all()], ["three", "two"]
        )

    def test_remove_by_id_text_and_fuzzy_match(self):
        first, _ = self.store.add("I like tea", now=1)
        self.store.add("The user's favorite editor is VS Code", now=2)

        removed = self.store.remove(first.id)
        self.assertIsNotNone(removed)
        self.assertEqual(len(self.store), 1)

        removed = self.store.remove("The user's favorite editor is VS Code")
        self.assertIsNotNone(removed)
        self.assertEqual(len(self.store), 0)

        self.store.add("The user's favorite editor is VS Code", now=3)
        removed = self.store.remove("my favorite editor")
        self.assertIsNotNone(removed)
        self.assertEqual(len(self.store), 0)

    def test_remove_unknown_returns_none(self):
        self.store.add("I like tea", now=1)
        self.assertIsNone(self.store.remove("quantum physics"))
        self.assertEqual(len(self.store), 1)

    def test_clear(self):
        self.store.add("one", now=1)
        self.store.add("two", now=2)

        self.assertEqual(self.store.clear(), 2)
        self.assertEqual(self.store.clear(), 0)
        self.assertEqual(len(MemoryStore(path=self.path)), 0)

    def test_snapshot_is_a_copy(self):
        self.store.add("I like tea", now=1)
        snapshot = self.store.snapshot()
        snapshot[0]["text"] = "mutated"

        self.assertEqual(self.store.all()[0].text, "I like tea")

    def test_render_includes_relevant_memories(self):
        self.store.add("I prefer Python", "preference", now=1)
        self.store.add("I visited Paris last year", "note", now=2)

        block = self.store.render(
            "Which language do I prefer for Python work?", max_chars=400
        )

        self.assertIsNotNone(block)
        self.assertIn("[CARVY MEMORY", block)
        self.assertIn("I prefer Python", block)
        self.assertIn("reference data", block)
        self.assertLessEqual(len(block), 400)

    def test_render_is_bounded(self):
        for index in range(20):
            self.store.add(f"memory number {index} " + ("x" * 80), now=index)

        block = self.store.render("", max_chars=200)

        self.assertIsNotNone(block)
        self.assertLessEqual(len(block), 200)

    def test_render_empty_or_tiny_budget_returns_none(self):
        self.assertIsNone(self.store.render(""))
        self.store.add("I like tea", now=1)
        self.assertIsNone(self.store.render("", max_chars=50))

    def test_corrupt_file_is_tolerated(self):
        self.path.write_text("{not valid json", encoding="utf-8")

        store = MemoryStore(path=self.path)

        self.assertEqual(len(store), 0)
        store.add("I like tea", now=1)
        self.assertEqual(len(MemoryStore(path=self.path)), 1)

    def test_write_is_atomic_and_leaves_no_temp_file(self):
        self.store.add("I like tea", now=1)

        temp_path = self.path.with_name(self.path.name + ".tmp")
        self.assertFalse(temp_path.exists())
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(payload["version"], 1)
        self.assertEqual(payload["entries"][0]["text"], "I like tea")


class MemoryCommandParsingTests(unittest.TestCase):
    def test_remember_variants(self):
        cases = {
            "remember that I like tea": "I like tea",
            "Please remember: I like tea": "I like tea",
            "remember I use VS Code": "I use VS Code",
            "remember my name is Sam": "my name is Sam",
            "don't forget that I have a meeting": "I have a meeting",
            "/remember I prefer dark mode": "I prefer dark mode",
        }
        for text, expected in cases.items():
            command = parse_memory_command(text)
            self.assertIsNotNone(command, text)
            self.assertEqual(command.action, "remember", text)
            self.assertEqual(command.text, expected, text)

    def test_non_memory_phrasing_is_ignored(self):
        for text in (
            "remember when we met",
            "remember to buy milk",
            "forget my keys",
            "forget about it",
            "what is the weather",
        ):
            self.assertIsNone(parse_memory_command(text), text)

    def test_forget_variants(self):
        for text in (
            "forget that I like tea",
            "forget about my editor",
            "remove this from memory: I like tea",
            "please forget: I like tea",
            "/forget I like tea",
        ):
            command = parse_memory_command(text)
            self.assertIsNotNone(command, text)
            self.assertEqual(command.action, "forget", text)
            self.assertTrue(command.text, text)

    def test_list_and_clear_variants(self):
        for text in (
            "what do you remember?",
            "What have you remembered",
            "/memories",
            "show me your memories",
        ):
            self.assertEqual(parse_memory_command(text).action, "list", text)

        for text in (
            "clear your memory",
            "clear my memory",
            "forget everything",
            "/forget all",
        ):
            self.assertEqual(parse_memory_command(text).action, "clear", text)


class MemoryCommandHandlerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "memory.json"
        self.store = MemoryStore(path=self.path)
        self.audit_events = []

    def tearDown(self):
        self.temp.cleanup()

    def audit(self, event, **fields):
        self.audit_events.append((event, fields))

    def test_remember_saves_and_audits(self):
        reply = handle_memory_command(
            "remember that I prefer dark mode", self.store, self.audit
        )

        self.assertIn("Saved to memory", reply)
        self.assertEqual(len(self.store), 1)
        entry = self.store.all()[0]
        self.assertEqual(entry.kind, "preference")
        self.assertEqual(self.audit_events[0][0], "memory_saved")
        self.assertEqual(self.audit_events[0][1]["entryId"], entry.id)

    def test_duplicate_reports_updated(self):
        handle_memory_command("remember that I like tea", self.store)
        reply = handle_memory_command("remember that I like tea", self.store)

        self.assertIn("Updated that memory", reply)
        self.assertEqual(len(self.store), 1)

    def test_forget_known_and_unknown(self):
        handle_memory_command("remember that I like tea", self.store)

        reply = handle_memory_command("forget that I like tea", self.store)
        self.assertIn("Removed from memory", reply)
        self.assertEqual(len(self.store), 0)

        reply = handle_memory_command("forget that I like tea", self.store)
        self.assertIn("couldn't find", reply)

    def test_list_empty_and_populated(self):
        reply = handle_memory_command("what do you remember?", self.store)
        self.assertIn("anything saved", reply)

        handle_memory_command("remember that I like tea", self.store)
        reply = handle_memory_command("what do you remember?", self.store)
        self.assertIn("I like tea", reply)

    def test_clear(self):
        handle_memory_command("remember that I like tea", self.store)

        reply = handle_memory_command("clear your memory", self.store, self.audit)
        self.assertIn("Cleared 1", reply)
        self.assertEqual(len(self.store), 0)
        self.assertEqual(self.audit_events[-1][0], "memory_cleared")

    def test_non_command_returns_none(self):
        self.assertIsNone(
            handle_memory_command("what is the weather?", self.store)
        )
        self.assertEqual(len(self.store), 0)
        self.assertEqual(self.audit_events, [])

    def test_audit_failure_does_not_break_command(self):
        def broken(event, **fields):
            raise RuntimeError("audit failed")

        reply = handle_memory_command(
            "remember that I like tea", self.store, broken
        )

        self.assertIn("Saved to memory", reply)
        self.assertEqual(len(self.store), 1)

    def test_write_failure_returns_friendly_error(self):
        blocker = Path(self.temp.name) / "blocker"
        blocker.write_text("x", encoding="utf-8")
        store = MemoryStore(path=blocker / "memory.json")

        reply = handle_memory_command("remember that I like tea", store)

        self.assertIn("couldn't save", reply)


class ProfileAutoSaveTests(unittest.TestCase):
    def test_extracts_name_location_work_and_preferences(self):
        text = (
            "Hey Carvy, my name is Sunil, I live in Pune, "
            "I work on the Carvy assistant, and I usually code in the evening."
        )
        facts = dict(
            (fact, kind) for fact, kind in extract_profile_facts(text)
        )

        self.assertEqual(facts.get("My name is Sunil"), "fact")
        self.assertEqual(facts.get("I live in Pune"), "fact")
        self.assertEqual(facts.get("I work on the Carvy assistant"), "fact")
        self.assertEqual(facts.get("I usually code in the evening"), "preference")

    def test_questions_and_memory_commands_are_not_auto_saved(self):
        self.assertEqual(extract_profile_facts("Do I like Python?"), [])
        self.assertEqual(
            extract_profile_facts("remember that I like tea"), []
        )

    def test_auto_save_profile_persists_facts(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(path=Path(tmp) / "memory.json")
            saved = auto_save_profile(
                "I use VS Code and I am learning Rust", store
            )
            self.assertIn("I use VS Code", saved)
            self.assertIn("I am learning Rust", saved)
            self.assertEqual(len(store), 2)

    def test_extracts_extended_profile_facts(self):
        text = (
            "I am from Delhi, I study at MIT and I work best in the morning. "
            "I code in Python, I do not like coffee, and I am 24 years old."
        )
        facts = dict(extract_profile_facts(text))

        self.assertEqual(facts.get("I am from Delhi"), "fact")
        self.assertEqual(facts.get("I study at MIT"), "fact")
        self.assertEqual(facts.get("I work best in the morning"), "preference")
        self.assertEqual(facts.get("I code in Python"), "fact")
        self.assertEqual(facts.get("I dislike coffee"), "preference")
        self.assertEqual(facts.get("I am 24 years old"), "fact")

    def test_auto_save_replaces_single_valued_profile_slot(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(path=Path(tmp) / "memory.json")
            auto_save_profile("My name is Sunil", store)
            auto_save_profile("Call me Sam", store)

            texts = [entry.text for entry in store.all()]
            self.assertEqual(texts, ["My name is Sam"])

    def test_auto_save_keeps_multiple_preferences(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(path=Path(tmp) / "memory.json")
            auto_save_profile("I like tea and I like coffee", store)
            texts = [entry.text for entry in store.all()]
            self.assertIn("I like tea", texts)
            self.assertIn("I like coffee", texts)


if __name__ == "__main__":
    unittest.main()
