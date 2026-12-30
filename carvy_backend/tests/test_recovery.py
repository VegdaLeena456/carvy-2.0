import unittest

from carvy.brain.recovery import (
    RetryPolicy,
    augment_final_reply,
    final_status_note,
    is_retryable,
    reply_acknowledges_failure,
    retry_category,
)
from carvy.brain.task_state import TaskState
from carvy.brain.verifier import VerificationResult
from carvy.tools.base import ToolResult


def result(
    *,
    ok=True,
    content="ok",
    error=None,
    timed_out=False,
):
    return ToolResult(
        tool="echo",
        ok=ok,
        content=content,
        error=error,
        timed_out=timed_out,
    )


def failed_task():
    task = TaskState(objective="objective", intent="action")
    step = task.start_step("echo", {})
    task.finish_step(step, error="TOOL ERROR: boom")
    return task


class RetryPolicyTests(unittest.TestCase):
    def test_defaults_are_conservative(self):
        policy = RetryPolicy()

        self.assertEqual(policy.max_retries, 1)
        self.assertEqual(policy.delay_seconds, 0.5)
        self.assertEqual(policy.max_failure_streak, 3)

    def test_values_are_clamped(self):
        policy = RetryPolicy(
            max_retries=99,
            delay_seconds=99.0,
            max_failure_streak=99,
        )

        self.assertEqual(policy.max_retries, 3)
        self.assertEqual(policy.delay_seconds, 5.0)
        self.assertEqual(policy.max_failure_streak, 10)

    def test_delay_uses_backoff_and_is_capped(self):
        policy = RetryPolicy(delay_seconds=0.5)

        self.assertEqual(policy.delay_for(1), 0.5)
        self.assertEqual(policy.delay_for(2), 1.0)
        self.assertEqual(policy.delay_for(4), 4.0)
        self.assertEqual(policy.delay_for(5), 5.0)


class RetryableTests(unittest.TestCase):
    def test_timeout_is_retryable(self):
        self.assertTrue(
            is_retryable(
                result(ok=False, content="TOOL ERROR: timed out", error="timeout", timed_out=True),
                VerificationResult.failed("timeout"),
                "echo",
                policy=RetryPolicy(delay_seconds=0),
            )
        )

    def test_transient_error_is_retryable(self):
        self.assertTrue(
            is_retryable(
                result(ok=False, content="TOOL ERROR: refused", error="ConnectionError: connection refused"),
                VerificationResult.failed("connection refused"),
                "echo",
            )
        )

    def test_non_transient_error_is_not_retryable(self):
        self.assertFalse(
            is_retryable(
                result(ok=False, content="TOOL ERROR: bad", error="ValueError: bad"),
                VerificationResult.failed("ValueError: bad"),
                "echo",
            )
        )

    def test_destructive_tool_is_not_retryable(self):
        self.assertFalse(
            is_retryable(
                result(ok=False, content="TOOL ERROR: timeout", error="timeout", timed_out=True),
                VerificationResult.failed("timeout"),
                "delete_file",
            )
        )
        self.assertFalse(
            is_retryable(
                result(ok=False, content="TOOL ERROR: timeout", error="timeout", timed_out=True),
                VerificationResult.failed("timeout"),
                "safe_tool",
                requires_approval=True,
            )
        )

    def test_approval_and_validation_failures_are_not_retryable(self):
        for error in ("approval denied", "approval unavailable", "unknown tool", "repeated call"):
            self.assertFalse(
                is_retryable(
                    result(ok=False, content=f"TOOL ERROR: {error}", error=error),
                    VerificationResult.failed(error),
                    "echo",
                )
            )

    def test_retryable_verification_failure_is_retried(self):
        self.assertTrue(
            is_retryable(
                result(ok=True, content=" "),
                VerificationResult.failed("empty", retryable=True),
                "echo",
            )
        )

    def test_non_retryable_verification_failure_is_not_retried(self):
        self.assertFalse(
            is_retryable(
                result(ok=True, content="wrong"),
                VerificationResult.failed("looks wrong"),
                "echo",
            )
        )

    def test_zero_retries_disables_retry(self):
        self.assertFalse(
            is_retryable(
                result(ok=False, error="timeout", timed_out=True),
                VerificationResult.failed("timeout"),
                "echo",
                policy=RetryPolicy(max_retries=0),
            )
        )

    def test_retry_category(self):
        self.assertEqual(
            retry_category(
                result(ok=False, error="timeout", timed_out=True),
                VerificationResult.failed("timeout"),
            ),
            "timeout",
        )
        self.assertEqual(
            retry_category(
                result(ok=False, error="ConnectionError: reset"),
                VerificationResult.failed("reset"),
            ),
            "transient_error",
        )
        self.assertEqual(
            retry_category(
                result(ok=True, content=""),
                VerificationResult.failed("empty result", retryable=True),
            ),
            "empty_result",
        )
        self.assertEqual(
            retry_category(result(), VerificationResult.passed()),
            "none",
        )


class FinalAnswerTests(unittest.TestCase):
    def test_final_status_note_is_empty_without_failure(self):
        task = TaskState(objective="objective", intent="action")
        step = task.start_step("echo", {})
        task.finish_step(step, result_chars=2)

        self.assertEqual(final_status_note(task), "")
        self.assertEqual(final_status_note(None), "")

    def test_final_status_note_reports_failure_counts(self):
        task = failed_task()
        task.record_retry()

        note = final_status_note(task)

        self.assertIn("TRUSTED TASK STATUS", note)
        self.assertIn("1 failed", note)
        self.assertIn("1 retried", note)
        self.assertIn("Do not claim failed actions succeeded", note)

    def test_augment_adds_note_for_false_success_claim(self):
        task = failed_task()

        reply, changed = augment_final_reply("Done, everything worked.", task)

        self.assertTrue(changed)
        self.assertTrue(reply.startswith("Done, everything worked."))
        self.assertIn("1 tool step did not complete successfully", reply)

    def test_augment_leaves_honest_reply_unchanged(self):
        task = failed_task()

        reply, changed = augment_final_reply("I couldn't finish because the tool failed.", task)

        self.assertFalse(changed)
        self.assertEqual(reply, "I couldn't finish because the tool failed.")

    def test_augment_handles_empty_reply(self):
        task = failed_task()

        reply, changed = augment_final_reply("", task)

        self.assertTrue(changed)
        self.assertIn("1 tool step did not complete successfully", reply)

    def test_augment_without_failed_tool_steps_is_noop(self):
        task = TaskState(objective="objective", intent="action")
        task.fail("empty final reply")

        reply, changed = augment_final_reply("", task)

        self.assertFalse(changed)
        self.assertEqual(reply, "")

    def test_augment_notes_task_failure_without_failed_tool_step(self):
        task = TaskState(objective="objective", intent="action")
        task.fail("task step limit reached")

        reply, changed = augment_final_reply("Done.", task)

        self.assertTrue(changed)
        self.assertTrue(reply.startswith("Done."))
        self.assertIn("task did not complete successfully", reply)

    def test_augment_task_failure_honest_reply_is_unchanged(self):
        task = TaskState(objective="objective", intent="action")
        task.fail("task step limit reached")

        reply, changed = augment_final_reply("I couldn't finish the task.", task)

        self.assertFalse(changed)
        self.assertEqual(reply, "I couldn't finish the task.")

    def test_reply_acknowledgement_detection(self):
        self.assertTrue(reply_acknowledges_failure("The request failed."))
        self.assertTrue(reply_acknowledges_failure("I was unable to do that."))
        self.assertFalse(reply_acknowledges_failure("All done successfully."))


if __name__ == "__main__":
    unittest.main()
