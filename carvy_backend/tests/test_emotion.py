import unittest

from carvy.core import events
from carvy.core.emotion import (
    Activity,
    Emotion,
    emotion_metadata,
    infer_emotion,
    normalize_activity,
    normalize_emotion,
)


class EmotionInferenceTests(unittest.TestCase):
    def test_greeting_is_happy(self):
        emotion, intensity = infer_emotion("Hey Carvy, good morning!")
        self.assertEqual(emotion, Emotion.HAPPY.value)
        self.assertGreater(intensity, 0.5)

    def test_success_is_happy_or_excited(self):
        emotion, _ = infer_emotion(
            "Can you finish the task?", "Your task has been completed!"
        )
        self.assertIn(emotion, {Emotion.HAPPY.value, Emotion.EXCITED.value})

    def test_celebration_is_excited(self):
        emotion, intensity = infer_emotion(
            "Great job, Carvy!", "Thank you so much, that's awesome!"
        )
        self.assertEqual(emotion, Emotion.EXCITED.value)
        self.assertGreater(intensity, 0.8)

    def test_user_frustration_is_empathetic(self):
        emotion, _ = infer_emotion(
            "I am so frustrated, nothing works!",
            "I'm sorry to hear that. Let's take it step by step.",
        )
        self.assertEqual(emotion, Emotion.SAD.value)

    def test_complex_request_is_thinking(self):
        emotion, _ = infer_emotion(
            "Analyze and debug this complex architecture step by step",
            "I will walk through the design and explain each component.",
        )
        self.assertEqual(emotion, Emotion.THINKING.value)

    def test_unclear_request_is_confused(self):
        emotion, _ = infer_emotion(
            "Do the thing",
            "I'm not sure what you mean. Which one did you mean?",
        )
        self.assertEqual(emotion, Emotion.CONFUSED.value)

    def test_unexpected_is_surprised(self):
        emotion, _ = infer_emotion(
            "Guess what happened!", "Wow, that is unexpected!"
        )
        self.assertEqual(emotion, Emotion.SURPRISED.value)

    def test_error_outcome_is_error(self):
        emotion, intensity = infer_emotion("hello", "ok", outcome="error")
        self.assertEqual(emotion, Emotion.ERROR.value)
        self.assertEqual(intensity, 0.9)

    def test_waiting_approval(self):
        emotion, intensity = infer_emotion("", "", waiting_approval=True)
        self.assertEqual(emotion, Emotion.WAITING_FOR_APPROVAL.value)
        self.assertGreater(intensity, 0.5)

    def test_unknown_emotion_falls_back_to_neutral(self):
        self.assertEqual(normalize_emotion("banana"), Emotion.NEUTRAL.value)
        self.assertEqual(normalize_activity("banana"), Activity.IDLE.value)

    def test_metadata_shape_is_validated(self):
        meta = emotion_metadata(
            "hello",
            "Hi there!",
            intensity=4.5,
            activity="speaking",
            message="Hi there!",
        )
        self.assertEqual(meta["emotion"], Emotion.HAPPY.value)
        self.assertEqual(meta["intensity"], 1.0)
        self.assertEqual(meta["activity"], Activity.SPEAKING.value)
        self.assertEqual(meta["speech_text"], "Hi there!")

    def test_events_metadata_is_optional_and_validated(self):
        self.assertEqual(events.done("full"), {"type": "done", "text": "full"})
        payload = events.done(
            "full",
            metadata={"emotion": "not-real", "intensity": 2, "activity": "speaking"},
        )
        self.assertEqual(payload["type"], "done")
        self.assertEqual(payload["emotion"], Emotion.NEUTRAL.value)
        self.assertEqual(payload["intensity"], 1.0)
        self.assertEqual(payload["activity"], Activity.SPEAKING.value)


if __name__ == "__main__":
    unittest.main()
