import unittest

from carvy.brain.intent import IntentKind, classify_intent


class IntentTests(unittest.TestCase):
    def test_no_tools_is_chat(self):
        intent = classify_intent("hello", use_tools=False, include_browser=True)

        self.assertIs(intent.kind, IntentKind.CHAT)
        self.assertEqual(intent.domains, ())
        self.assertFalse(intent.requires_tools)
        self.assertFalse(intent.multi_step)

    def test_no_domains_is_chat_even_when_tools_requested(self):
        intent = classify_intent("do something", use_tools=True)

        self.assertIs(intent.kind, IntentKind.CHAT)
        self.assertEqual(intent.domains, ())

    def test_single_domain_is_action(self):
        intent = classify_intent(
            "open example.com", use_tools=True, include_browser=True
        )

        self.assertIs(intent.kind, IntentKind.ACTION)
        self.assertEqual(intent.domains, ("browser",))
        self.assertTrue(intent.requires_tools)
        self.assertFalse(intent.multi_step)

    def test_multiple_domains_is_multi_step(self):
        intent = classify_intent(
            "update notion and create github issue",
            use_tools=True,
            include_github=True,
            include_notion=True,
        )

        self.assertIs(intent.kind, IntentKind.MULTI_STEP)
        self.assertIn("multiple tool domains", intent.reasons)

    def test_sequencing_cue_promotes_multi_step(self):
        intent = classify_intent(
            "open example.com and then summarize it",
            use_tools=True,
            include_browser=True,
        )

        self.assertIs(intent.kind, IntentKind.MULTI_STEP)
        self.assertIn("sequencing cue", intent.reasons)

    def test_multi_action_cue_promotes_multi_step(self):
        intent = classify_intent(
            "search google for cats and read the first page",
            use_tools=True,
            include_browser=True,
        )

        self.assertIs(intent.kind, IntentKind.MULTI_STEP)
        self.assertIn("multiple actions", intent.reasons)

    def test_domains_only_include_enabled_flags(self):
        intent = classify_intent(
            "github",
            use_tools=True,
            include_browser=False,
            include_github=True,
            include_notion=False,
        )

        self.assertEqual(intent.domains, ("github",))

    def test_empty_prompt_is_chat(self):
        intent = classify_intent(
            "   ", use_tools=True, include_browser=True
        )

        self.assertIs(intent.kind, IntentKind.ACTION)


if __name__ == "__main__":
    unittest.main()
