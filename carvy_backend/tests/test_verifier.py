import unittest

from carvy.brain.verifier import DefaultVerifier, VerificationResult


class VerifierTests(unittest.TestCase):
    def test_tool_error_prefix_fails(self):
        result = DefaultVerifier().verify("echo", {}, "TOOL ERROR: bad")

        self.assertFalse(result.ok)
        self.assertFalse(result.retryable)
        self.assertIn("TOOL ERROR", result.reason)

    def test_empty_result_fails_and_is_retryable(self):
        result = DefaultVerifier().verify("echo", {}, "   ")

        self.assertFalse(result.ok)
        self.assertTrue(result.retryable)

    def test_plain_result_passes(self):
        result = DefaultVerifier().verify("echo", {}, "ok")

        self.assertTrue(result.ok)

    def test_registered_callback_runs(self):
        verifier = DefaultVerifier()
        verifier.register(
            "echo",
            lambda name, arguments, text: VerificationResult.failed("nope"),
        )

        result = verifier.verify("echo", {}, "ok")

        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "nope")

    def test_callback_exception_fails_closed(self):
        verifier = DefaultVerifier()

        def boom(*_args):
            raise ValueError("kaput")

        verifier.register("echo", boom)

        result = verifier.verify("echo", {}, "ok")

        self.assertFalse(result.ok)
        self.assertIn("kaput", result.reason)


if __name__ == "__main__":
    unittest.main()
