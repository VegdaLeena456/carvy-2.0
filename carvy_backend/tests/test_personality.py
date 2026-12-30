import unittest

from carvy.core.conversation import (
    DEFAULT_SYSTEM_PROMPT,
    Conversation,
    build_system_prompt,
)
from carvy.personality import (
    CARVY_PERSONALITY,
    PersonalityConfig,
    PersonalityEngine,
    ResponseProcessor,
    VoiceProfile,
    analyze_turn,
)
from carvy.personality.validation import hertz, percent


class PersonalityConfigTests(unittest.TestCase):
    def test_default_matches_canonical_personality(self):
        config = PersonalityConfig.default()

        self.assertEqual(config.identity.name, "Carvy")
        self.assertEqual(config.identity.role, "Personal AI Assistant")
        self.assertEqual(
            config.identity.character, "Intelligent, witty, warm and dependable"
        )
        self.assertEqual(config.identity.user_name, "Leena")
        self.assertEqual(config.communication.default_tone, "friendly")
        self.assertEqual(config.communication.formality, "balanced")
        self.assertEqual(config.communication.humor, "light")
        self.assertEqual(config.communication.verbosity, "adaptive")
        self.assertEqual(config.behavior.greetings, "warm")
        self.assertEqual(config.behavior.errors, "reassuring")
        self.assertEqual(config.behavior.success, "enthusiastic")
        self.assertEqual(config.behavior.technical_help, "patient")
        self.assertEqual(config.behavior.serious_topics, "respectful")
        self.assertEqual(config.voice.voice, "en-US-AvaNeural")

    def test_canonical_dict_is_used_as_source(self):
        config = PersonalityConfig.from_dict(CARVY_PERSONALITY)

        self.assertEqual(config.to_dict()["identity"], CARVY_PERSONALITY["identity"])

    def test_invalid_values_fall_back_safely(self):
        config = PersonalityConfig.from_dict(
            {
                "identity": {"name": "  "},
                "communication": {"default_tone": "angry", "humor": "loud"},
                "behavior": {"errors": "sarcastic"},
                "voice": {"rate": "fast", "pitch": "high"},
            }
        )

        self.assertEqual(config.identity.name, "Carvy")
        self.assertEqual(config.communication.default_tone, "friendly")
        self.assertEqual(config.communication.humor, "light")
        self.assertEqual(config.behavior.errors, "reassuring")
        self.assertEqual(config.voice.rate, "+5%")
        self.assertEqual(config.voice.pitch, "+18Hz")

    def test_environment_overrides(self):
        config = PersonalityConfig.from_env(
            {
                "CARVY_PERSONALITY_NAME": "Jarvis",
                "CARVY_PERSONALITY_USER_NAME": "Maya",
                "CARVY_PERSONALITY_TONE": "calm",
                "CARVY_PERSONALITY_VERBOSITY": "concise",
                "CARVY_VOICE": "en-US-GuyNeural",
                "CARVY_VOICE_RATE": "+10%",
                "CARVY_VOICE_PITCH": "-5Hz",
                "CARVY_TTS_MIN_CHARS": "120",
            }
        )

        self.assertEqual(config.identity.name, "Jarvis")
        self.assertEqual(config.identity.user_name, "Maya")
        self.assertEqual(config.communication.default_tone, "calm")
        self.assertEqual(config.communication.verbosity, "concise")
        self.assertEqual(config.voice.voice, "en-US-GuyNeural")
        self.assertEqual(config.voice.rate, "+10%")
        self.assertEqual(config.voice.pitch, "-5Hz")
        self.assertEqual(config.voice.min_chars, 120)

    def test_to_dict_round_trips(self):
        config = PersonalityConfig.default()
        rebuilt = PersonalityConfig.from_dict(config.to_dict())

        self.assertEqual(config, rebuilt)


class VoiceProfileTests(unittest.TestCase):
    def test_normalises_percent_and_pitch(self):
        self.assertEqual(percent("10%", "+0%"), "+10%")
        self.assertEqual(percent("-5%", "+0%"), "-5%")
        self.assertEqual(percent("nope", "+0%"), "+0%")
        self.assertEqual(hertz("5Hz", "+0Hz"), "+5Hz")
        self.assertEqual(hertz("5", "+0Hz"), "+0Hz")

    def test_min_chars_is_bounded(self):
        self.assertEqual(
            VoiceProfile.from_mapping({"min_chars": 9999}).min_chars, 600
        )
        self.assertEqual(VoiceProfile.from_mapping({"min_chars": 1}).min_chars, 20)

    def test_speech_kwargs(self):
        kwargs = VoiceProfile().speech_kwargs()

        self.assertEqual(
            kwargs,
            {
                "voice": "en-US-AvaNeural",
                "rate": "+5%",
                "pitch": "+18Hz",
                "volume": "+0%",
            },
        )

    def test_emotion_prosody_changes_rate_pitch_and_volume(self):
        profile = VoiceProfile()
        happy = profile.speech_kwargs("happy", 1.0)
        sad = profile.speech_kwargs("sad", 1.0)
        excited = profile.speech_kwargs("excited", 1.0)

        self.assertGreater(int(happy["rate"].rstrip("%")), 5)
        self.assertGreater(int(happy["pitch"].rstrip("Hz")), 18)
        self.assertLess(int(sad["rate"].rstrip("%")), 5)
        self.assertLess(int(sad["pitch"].rstrip("Hz")), 18)
        self.assertGreater(int(excited["pitch"].rstrip("Hz")), int(happy["pitch"].rstrip("Hz")))

    def test_emotion_prosody_is_bounded_and_keeps_custom_voice(self):
        profile = VoiceProfile.from_mapping(
            {"voice": "en-GB-SoniaNeural", "rate": "+95%", "pitch": "+95Hz", "volume": "+48%"}
        )
        styled = profile.speech_kwargs("excited", 1.0)

        self.assertEqual(styled["voice"], "en-GB-SoniaNeural")
        self.assertEqual(styled["rate"], "+100%")
        self.assertEqual(styled["pitch"], "+100Hz")
        self.assertEqual(styled["volume"], "+50%")


class PersonalityEngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = PersonalityEngine(PersonalityConfig.default())

    def test_block_contains_identity_and_safety_precedence(self):
        block = self.engine.build_personality_block()

        self.assertIn("Name: Carvy.", block)
        self.assertIn("Default tone: friendly.", block)
        self.assertIn("Serious topics: respectful.", block)
        self.assertIn("JARVIS", block)
        self.assertIn("Friendly roasting is allowed", block)
        self.assertIn("User: Leena.", block)
        self.assertIn(
            "Leena is both your creator and the user you are speaking with", block
        )
        self.assertIn("Use their name naturally from time to time", block)
        self.assertIn("Greeting Leena by name is natural from time to time", block)
        self.assertIn("one or two relevant capabilities", block)
        self.assertIn("email, browser tasks, Notion", block)
        self.assertIn("Leena created you", block)
        self.assertNotIn("Hey Leena", block)
        self.assertNotIn("Hey — what are we up to today?", block)
        self.assertNotIn("Never address the user as Leena", block)
        self.assertIn("never overrides the safety", block)

    def test_system_prompt_keeps_base_rules_first(self):
        prompt = self.engine.build_system_prompt(DEFAULT_SYSTEM_PROMPT)

        self.assertTrue(prompt.startswith(DEFAULT_SYSTEM_PROMPT))
        self.assertIn("[CARVY PERSONALITY]", prompt)
        self.assertLess(
            prompt.index("Untrusted Content Rules"),
            prompt.index("[CARVY PERSONALITY]"),
        )

    def test_empty_base_prompt_returns_block_only(self):
        self.assertTrue(
            self.engine.build_system_prompt("").startswith("[CARVY PERSONALITY]")
        )

    def test_describe_returns_config(self):
        self.assertEqual(
            self.engine.describe()["identity"]["name"], "Carvy"
        )


class ToneAwarenessTests(unittest.TestCase):
    def setUp(self):
        self.config = PersonalityConfig.default()

    def guidance(self, prompt, history=None):
        return analyze_turn(prompt, self.config, history)

    def test_greeting_is_warm(self):
        hint = self.guidance("hey Carvy")

        self.assertIsNotNone(hint)
        self.assertIn("Greet Leena back", hint)
        self.assertIn("Do not introduce yourself", hint)
        self.assertIn("Carvy", hint)
        self.assertIn("Using their name (Leena)", hint)
        self.assertIn("don't force it every time", hint)
        self.assertIn("ready to help", hint)
        self.assertIn("email, browser tasks, Notion", hint)
        self.assertIn("unless the user asks", hint)
        self.assertIn("generic assistant opener", hint)
        self.assertIn("vary your wording", hint)
        self.assertNotIn("Hey Leena", hint)
        self.assertNotIn("Hey — what are we up to today?", hint)
        self.assertNotIn("Never address the user as Leena", hint)

    def test_wake_up_phrase_is_greeting(self):
        for text in ("wake up Carvy", "wakeup carvy", "wake up"):
            with self.subTest(text=text):
                hint = self.guidance(text)
                self.assertIsNotNone(hint)
                self.assertIn("Greet Leena back", hint)
                self.assertIn("ready to help", hint)

    def test_playful_insult_gets_friendly_roast(self):
        hint = self.guidance("you are dumb")

        self.assertIsNotNone(hint)
        self.assertIn("roasting", hint)
        self.assertIn("friendly roast", hint)
        self.assertIn("not", hint)

    def test_banter_takes_priority_over_greeting(self):
        hint = self.guidance("hey Carvy, you are dumb")

        self.assertIn("roasting", hint)
        self.assertNotIn("Greet the user back", hint)

    def test_serious_topic_skips_banter(self):
        hint = self.guidance("you are dumb and my doctor gave me a cancer diagnosis")

        self.assertIn("something serious", hint)
        self.assertIn("skip humor", hint)

    def test_technical_request_is_patient(self):
        hint = self.guidance("there is a bug in my python function")

        self.assertIn("technical help", hint)
        self.assertIn("patient", hint)

    def test_serious_topic_skips_humor(self):
        hint = self.guidance("my doctor gave me a cancer diagnosis")

        self.assertIn("something serious", hint)
        self.assertIn("skip humor", hint)

    def test_distress_is_reassuring(self):
        hint = self.guidance("this is broken and not working")

        self.assertIn("frustrated", hint)
        self.assertIn("reassuring", hint)

    def test_success_after_good_reply(self):
        hint = self.guidance(
            "thanks!",
            [{"role": "assistant", "content": "Done!"}],
        )

        self.assertIn("win", hint)

    def test_long_prompt_asks_for_direct_answer(self):
        hint = self.guidance("a" * 500)

        self.assertIn("dense", hint)

    def test_plain_question_has_no_hint(self):
        self.assertIsNone(self.guidance("what is the capital of France"))


class ResponseProcessorTests(unittest.TestCase):
    def setUp(self):
        self.processor = ResponseProcessor()

    def test_cleans_markdown_and_emoji(self):
        cleaned = self.processor.clean_for_speech("**Hello** `world` 😀")

        self.assertEqual(cleaned, "Hello world")

    def test_process_adds_sentence_ending(self):
        self.assertEqual(self.processor.process("hello"), "hello.")
        self.assertEqual(self.processor.process("Done!"), "Done!")

    def test_expands_common_abbreviations(self):
        cleaned = self.processor.clean_for_speech("cats & dogs, e.g. pets")

        self.assertIn("and", cleaned)
        self.assertIn("for example", cleaned)

    def test_split_sentences(self):
        self.assertEqual(
            self.processor.split_sentences("One. Two! Three?"),
            ["One.", "Two!", "Three?"],
        )

    def test_urls_are_replaced_with_spoken_link_phrase(self):
        cleaned = self.processor.clean_for_speech(
            "Watch it here: https://www.youtube.com/watch?v=bZxAKA69xqg&t=145s"
        )

        self.assertNotIn("https://", cleaned)
        self.assertNotIn("youtube.com", cleaned)
        self.assertNotIn("bZxAKA69xqg", cleaned)
        self.assertIn("the YouTube link", cleaned)

    def test_url_only_becomes_here_is_the_link(self):
        cleaned = self.processor.clean_for_speech(
            "https://www.youtube.com/watch?v=bZxAKA69xqg&t=145s"
        )

        self.assertEqual(cleaned, "Here is the YouTube link.")

    def test_markdown_link_uses_its_label_for_speech(self):
        cleaned = self.processor.clean_for_speech(
            "[Watch this video](https://www.youtube.com/watch?v=abc123)"
        )

        self.assertEqual(cleaned, "Watch this video")

    def test_url_trailing_punctuation_is_preserved(self):
        cleaned = self.processor.clean_for_speech(
            "Open https://example.com/page, then continue."
        )

        self.assertEqual(cleaned, "Open the link, then continue.")


class ConversationIntegrationTests(unittest.TestCase):
    def test_default_conversation_keeps_bare_prompt(self):
        conversation = Conversation()

        self.assertEqual(
            conversation.snapshot()[0]["content"], DEFAULT_SYSTEM_PROMPT
        )

    def test_build_system_prompt_adds_personality(self):
        prompt = build_system_prompt()

        self.assertIn(DEFAULT_SYSTEM_PROMPT, prompt)
        self.assertIn("Name: Carvy.", prompt)
        self.assertIn("never overrides the safety", prompt)


if __name__ == "__main__":
    unittest.main()
