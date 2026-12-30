import unittest

from carvy.brain.task_state import (
    MAX_ERROR_CHARS,
    StepLimitExceeded,
    StepStatus,
    TaskState,
    TaskStatus,
)


class TaskStateTests(unittest.TestCase):
    def make_task(self, **kwargs):
        return TaskState(objective="objective", intent="action", **kwargs)

    def test_start_step_transitions_to_running(self):
        task = self.make_task()
        step = task.start_step("echo", {"b": 1, "a": 2})

        self.assertIs(task.status, TaskStatus.RUNNING)
        self.assertEqual(step.index, 1)
        self.assertEqual(step.argument_keys, ("a", "b"))
        self.assertIs(step.status, StepStatus.RUNNING)

    def test_finish_step_success(self):
        task = self.make_task()
        step = task.start_step("echo", {})
        task.finish_step(step, result_chars=5)

        self.assertIs(step.status, StepStatus.COMPLETED)
        self.assertIsNone(step.error)
        self.assertEqual(task.completed_steps, 1)

    def test_finish_step_error_truncates_and_counts(self):
        task = self.make_task()
        step = task.start_step("echo", {})
        task.finish_step(step, error="x" * (MAX_ERROR_CHARS + 100))

        self.assertIs(step.status, StepStatus.FAILED)
        self.assertEqual(len(step.error), MAX_ERROR_CHARS)
        self.assertEqual(task.failed_steps, 1)

    def test_step_limit_raises(self):
        task = self.make_task(max_steps=1)
        task.start_step("first", {})

        with self.assertRaises(StepLimitExceeded):
            task.start_step("second", {})

    def test_complete_transitions(self):
        task = TaskState(objective="objective", intent="question")
        task.complete()

        self.assertIs(task.status, TaskStatus.COMPLETED)
        self.assertIsNotNone(task.finished_at)

    def test_complete_fails_action_task_without_completed_steps(self):
        task = self.make_task()
        task.complete()

        self.assertIs(task.status, TaskStatus.FAILED)
        self.assertIn("no tool action was completed", task.failure_reason)

    def test_complete_fails_multi_step_task_without_completed_steps(self):
        task = TaskState(objective="objective", intent="multi_step")
        task.complete()

        self.assertIs(task.status, TaskStatus.FAILED)

    def test_complete_allows_action_task_after_completed_step(self):
        task = self.make_task()
        step = task.start_step("echo", {})
        task.finish_step(step, result_chars=2)
        task.complete()

        self.assertIs(task.status, TaskStatus.COMPLETED)

    def test_complete_does_not_override_failure(self):
        task = self.make_task()
        task.fail("boom")
        task.complete()

        self.assertIs(task.status, TaskStatus.FAILED)

    def test_complete_marks_failed_when_tool_step_failed(self):
        task = self.make_task()
        step = task.start_step("echo", {})
        task.finish_step(step, error="TOOL ERROR: boom")
        task.complete()

        self.assertIs(task.status, TaskStatus.FAILED)
        self.assertEqual(task.failed_tool_steps, 1)
        self.assertIn("tool steps failed", task.failure_reason)

    def test_record_retry_and_attempts_in_snapshot(self):
        task = self.make_task()
        step = task.start_step("echo", {})
        task.finish_step(step, result_chars=2, attempts=2)
        task.record_retry()

        snapshot = task.snapshot()

        self.assertEqual(task.retries, 1)
        self.assertEqual(snapshot["retries"], 1)
        self.assertEqual(snapshot["steps"][0]["attempts"], 2)

    def test_fail_records_task_step(self):
        task = self.make_task()
        task.fail("boom")

        self.assertIs(task.status, TaskStatus.FAILED)
        self.assertEqual(task.failed_steps, 1)
        self.assertEqual(task.steps[-1].tool, "task")

    def test_cancel_skips_running_steps(self):
        task = self.make_task()
        step = task.start_step("echo", {})
        task.cancel("stop")

        self.assertIs(task.status, TaskStatus.CANCELLED)
        self.assertIs(step.status, StepStatus.SKIPPED)

    def test_cancel_keeps_completed_task(self):
        task = self.make_task()
        step = task.start_step("echo", {})
        task.finish_step(step, result_chars=2)
        task.complete()
        task.cancel("stop")

        self.assertIs(task.status, TaskStatus.COMPLETED)

    def test_snapshot_shape(self):
        task = self.make_task()
        step = task.start_step("echo", {"a": 1})
        task.finish_step(step, result_chars=3, verification_ok=True, verification_reason="ok")

        snapshot = task.snapshot()

        self.assertEqual(snapshot["objective"], "objective")
        self.assertEqual(snapshot["intent"], "action")
        self.assertEqual(snapshot["status"], "running")
        self.assertEqual(len(snapshot["steps"]), 1)
        recorded = snapshot["steps"][0]
        self.assertEqual(recorded["tool"], "echo")
        self.assertEqual(recorded["argumentKeys"], ["a"])
        self.assertEqual(recorded["resultChars"], 3)
        self.assertTrue(recorded["verificationOk"])
        self.assertEqual(recorded["verificationReason"], "ok")


if __name__ == "__main__":
    unittest.main()
