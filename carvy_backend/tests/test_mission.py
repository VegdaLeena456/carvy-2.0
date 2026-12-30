import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from carvy.mission import (
    InvalidTransition,
    MissionControlManager,
    MissionNotFound,
    MissionStatus,
    create_manager,
)


class FakeResolver:
    def __init__(self, result=True):
        self.result = result
        self.calls = []

    def resolve(self, approval_id, approved):
        self.calls.append((approval_id, approved))
        return self.result


class MissionManagerTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.path = Path(self.tempdir.name) / "mission.db"
        self.manager = MissionControlManager(self.path)

    def tearDown(self):
        self.tempdir.cleanup()

    def make_task(self, objective="Check the latest news"):
        return self.manager.create_task(objective, source="chat")

    def test_create_and_lifecycle_transitions(self):
        task = self.make_task()
        task_id = task["id"]

        self.assertEqual(task["status"], MissionStatus.CREATED.value)
        self.assertEqual(self.manager.get_task(task_id)["events"][0]["type"], "mission_created")

        self.manager.transition(task_id, MissionStatus.UNDERSTANDING)
        self.manager.transition(task_id, MissionStatus.PLANNING)
        self.manager.transition(task_id, MissionStatus.EXECUTING)
        done = self.manager.transition(task_id, MissionStatus.COMPLETED, summary="done")

        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["resultSummary"], "done")
        self.assertIsNotNone(done["finishedAt"])
        self.assertEqual(self.manager.stats()["completedTasks"], 1)

        with self.assertRaises(InvalidTransition):
            self.manager.transition(task_id, MissionStatus.EXECUTING)

    def test_complete_from_created_and_terminal_is_sticky(self):
        task = self.make_task()
        done = self.manager.complete_task(task["id"], summary="early")
        self.assertEqual(done["status"], "completed")

        failed = self.manager.fail_task(task["id"], "late failure")
        self.assertEqual(failed["status"], "completed")
        self.assertIsNone(failed["failureReason"])

    def test_missing_task_raises(self):
        with self.assertRaises(MissionNotFound):
            self.manager.transition("missing", MissionStatus.PLANNING)

    def test_step_tool_preview_and_completion(self):
        task = self.make_task("Use a tool")
        task_id = task["id"]
        step_id = self.manager.step_started(
            task_id, 1, "create_page", argument_keys=["title", "token"]
        )
        self.assertEqual(self.manager.get_task(task_id)["status"], "executing")
        call_id = self.manager.tool_started(
            task_id,
            step_id,
            "create_page",
            source="notion",
            arguments={"title": "Hello", "token": "secret-value"},
            requires_approval=True,
        )
        self.manager.tool_finished(
            task_id,
            call_id,
            status="completed",
            tool="create_page",
            result_summary="created",
            attempts=1,
            duration_ms=12.5,
        )
        self.manager.step_finished(
            task_id,
            step_id,
            status="completed",
            result_chars=7,
            verification_ok=True,
            verification_reason="found",
            attempts=1,
            duration_ms=12.5,
            tool="create_page",
        )
        self.manager.complete_task(task_id, summary="All done")

        detail = self.manager.get_task(task_id)
        self.assertEqual(detail["status"], "completed")
        self.assertEqual(len(detail["steps"]), 1)
        self.assertTrue(detail["steps"][0]["verificationOk"])
        self.assertEqual(len(detail["toolCalls"]), 1)
        call = detail["toolCalls"][0]
        self.assertEqual(call["status"], "completed")
        self.assertEqual(call["arguments"]["title"], "Hello")
        self.assertEqual(call["arguments"]["token"], "[redacted]")
        types = [event["type"] for event in detail["events"]]
        self.assertIn("step_started", types)
        self.assertIn("tool_started", types)
        self.assertIn("tool_completed", types)
        self.assertIn("step_completed", types)
        self.assertIn("task_completed", types)

    def test_failure_retry_and_pause_resume_cancel(self):
        task = self.make_task("Fail then retry")
        task_id = task["id"]
        step_id = self.manager.step_started(task_id, 1, "delete_file")
        self.manager.record_retry(
            task_id, step_index=1, tool="delete_file", attempt=2, reason="timeout"
        )
        self.manager.step_finished(
            task_id,
            step_id,
            status="failed",
            error="timeout",
            attempts=2,
            tool="delete_file",
            category="timeout",
            retryable=True,
        )
        self.manager.sync_task_state(
            task_id, status="failed", failure_reason="tool step failed"
        )

        detail = self.manager.get_task(task_id)
        self.assertEqual(detail["status"], "failed")
        self.assertEqual(detail["retries"], 1)
        self.assertEqual(detail["failureReason"], "tool step failed")
        self.assertEqual(detail["failures"][0]["category"], "timeout")
        self.assertTrue(detail["failures"][0]["retryable"])
        self.assertEqual(self.manager.stats()["unresolvedFailures"], 1)

        second = self.make_task("Pause me")
        self.manager.set_understanding(second["id"])
        self.manager.pause_task(second["id"])
        self.assertEqual(self.manager.get_task(second["id"])["status"], "paused")
        self.manager.resume_task(second["id"])
        self.assertEqual(self.manager.get_task(second["id"])["status"], "executing")
        self.manager.cancel_task(second["id"], "stop")
        self.assertEqual(self.manager.get_task(second["id"])["status"], "cancelled")

    def test_approval_cycle_updates_task_and_resolver(self):
        task = self.make_task("Click the button")
        task_id = task["id"]
        self.manager.step_started(task_id, 1, "chrome_click")
        resolver = FakeResolver()
        self.manager.approval_requested(
            task_id,
            "approval-1",
            tool="chrome_click",
            source="browser",
            summary="Click the button",
            arguments={"selector": "#go", "api_key": "abc"},
            expires_in=60,
            resolver=resolver,
        )

        waiting = self.manager.get_task(task_id)
        self.assertEqual(waiting["status"], "waiting_for_approval")
        self.assertEqual(waiting["approvals"][0]["status"], "pending")
        self.assertEqual(waiting["approvals"][0]["arguments"]["api_key"], "[redacted]")
        self.assertEqual(self.manager.stats()["pendingApprovals"], 1)

        self.assertTrue(self.manager.resolve_approval("approval-1", True))
        self.assertEqual(resolver.calls, [("approval-1", True)])
        self.manager.approval_resolved(
            None, "approval-1", approved=True, reason="approved"
        )

        resolved = self.manager.get_task(task_id)
        self.assertEqual(resolved["status"], "executing")
        self.assertEqual(resolved["approvals"][0]["status"], "approved")
        self.assertEqual(self.manager.stats()["pendingApprovals"], 0)
        self.assertFalse(self.manager.resolve_approval("approval-1", True))

    def test_denied_and_expired_approval_statuses(self):
        task = self.make_task("Click")
        task_id = task["id"]
        self.manager.mark_executing(task_id)
        self.manager.approval_requested(
            task_id, "approval-2", tool="chrome_click", summary="click"
        )
        self.manager.approval_resolved(
            None, "approval-2", approved=False, reason="user denied"
        )
        approvals = {
            approval["id"]: approval
            for approval in self.manager.get_task(task_id)["approvals"]
        }
        self.assertEqual(approvals["approval-2"]["status"], "denied")

        self.manager.approval_requested(
            task_id, "approval-3", tool="chrome_click", summary="click"
        )
        self.manager.approval_resolved(
            None, "approval-3", approved=False, reason="approval timed out"
        )
        approvals = {
            approval["id"]: approval
            for approval in self.manager.get_task(task_id)["approvals"]
        }
        self.assertEqual(approvals["approval-3"]["status"], "expired")

    def test_snapshot_contains_stats_tasks_and_events(self):
        task = self.make_task("Snapshot me")
        self.manager.record_plan(
            task["id"], use_tools=False, intent="chat", skills=["general_assistant"]
        )
        snapshot = self.manager.snapshot()

        self.assertEqual(snapshot["stats"]["totalTasks"], 1)
        self.assertEqual(snapshot["stats"]["activeTasks"], 1)
        self.assertEqual(snapshot["tasks"][0]["id"], task["id"])
        self.assertTrue(
            any(event["type"] == "plan_created" for event in snapshot["recentEvents"])
        )

    def test_persistence_across_manager_instances(self):
        task = self.make_task("Persist me")
        self.manager.mark_executing(task["id"])
        self.manager.complete_task(task["id"], summary="saved")

        reopened = MissionControlManager(self.path)
        loaded = reopened.get_task(task["id"])
        self.assertEqual(loaded["status"], "completed")
        self.assertEqual(loaded["resultSummary"], "saved")
        self.assertTrue(any(event["type"] == "task_completed" for event in loaded["events"]))

    def test_recover_interrupted_fails_active_tasks_and_cancels_approvals(self):
        task = self.make_task("Interrupted")
        self.manager.mark_executing(task["id"])
        self.manager.approval_requested(
            task["id"], "approval-stale", tool="chrome_click", summary="click"
        )

        recovered = create_manager(self.path, recover=True)

        self.assertEqual(recovered.get_task(task["id"])["status"], "failed")
        self.assertEqual(recovered.get_task(task["id"])["failureReason"], "Backend restarted before mission completed")
        self.assertEqual(recovered.pending_approvals(), [])

    def test_plan_memory_personality_and_retry_events(self):
        task = self.make_task("Brain signals")
        task_id = task["id"]
        self.manager.record_plan(
            task_id,
            use_tools=True,
            intent="action",
            domains=["browser"],
            skills=["browser_navigation"],
            include_browser=True,
        )
        self.manager.record_memory(task_id, chars=120)
        self.manager.record_personality(task_id)
        self.manager.record_retry(task_id, tool="chrome_click", attempt=2, reason="timeout")
        self.manager.record_retry_requested(task_id, "new-task")

        events = self.manager.get_task(task_id)["events"]
        regions = {event["type"]: event["region"] for event in events}
        self.assertEqual(regions["plan_created"], "planning")
        self.assertEqual(regions["memory_used"], "memory")
        self.assertEqual(regions["personality_applied"], "personality")
        self.assertEqual(regions["tool_retry"], "execution")
        self.assertEqual(self.manager.get_task(task_id)["retries"], 1)

    def test_agents_current_action_artifacts_and_failure_recovery(self):
        task = self.make_task("Build a report")
        task_id = task["id"]
        step_id = self.manager.step_started(task_id, 1, "write_report")
        self.manager.step_finished(
            task_id,
            step_id,
            status="failed",
            tool="write_report",
            error="request timed out",
            category="timeout",
            retryable=True,
            attempts=2,
        )
        self.manager.fail_task(
            task_id, "timed out", category="timeout", retryable=True
        )
        detail = self.manager.get_task(task_id)
        failure = detail["failures"][0]
        self.assertEqual(failure["tool"], "write_report")
        self.assertEqual(failure["attempts"], 2)
        self.assertIn("time limit", failure["rootCause"])
        self.assertIn("Retry", failure["recoverySuggestion"])
        self.assertEqual(detail["assignedAgent"], "execution")
        self.assertIn("timed out", detail["currentAction"])
        self.assertEqual(
            self.manager.record_artifact(
                task_id,
                title="report.md",
                kind="file",
                path="C:/tmp/report.md",
                preview="Summary",
            ),
            1,
        )
        artifacts = self.manager.get_task(task_id)["artifacts"]
        self.assertEqual(artifacts[0]["title"], "report.md")
        self.assertEqual(artifacts[0]["kind"], "file")
        self.assertEqual(self.manager.stats()["unresolvedFailures"], 1)
        snapshot = self.manager.snapshot()
        self.assertEqual(len(snapshot["agents"]), 5)
        execution = next(a for a in snapshot["agents"] if a["id"] == "execution")
        self.assertGreaterEqual(execution["totalTasks"], 1)

    def test_success_resolves_failures_and_paused_survives_recovery(self):
        task = self.make_task("Recover me")
        task_id = task["id"]
        self.manager.mark_executing(task_id)
        self.manager.record_failure(
            task_id, "temporary outage", category="backend_error", retryable=True
        )
        self.manager.complete_task(task_id, summary="fixed")
        self.assertEqual(self.manager.stats()["unresolvedFailures"], 0)
        self.assertTrue(self.manager.get_task(task_id)["failures"][0]["resolved"])

        paused = self.make_task("Stay paused")
        self.manager.mark_executing(paused["id"])
        self.manager.pause_task(paused["id"], "user break")
        self.assertEqual(self.manager.stats()["pausedTasks"], 1)
        reopened = create_manager(self.path, recover=True)
        self.assertEqual(reopened.get_task(paused["id"])["status"], "paused")

    def test_approval_metadata_and_cancel(self):
        task = self.make_task("Update Notion")
        task_id = task["id"]
        self.manager.mark_executing(task_id)
        resolver = FakeResolver()
        self.manager.approval_requested(
            task_id,
            "approval-meta",
            tool="notion_update_page",
            source="notion",
            summary="Update page",
            reason="This edits a live Notion page.",
            resolver=resolver,
        )
        approval = self.manager.get_task(task_id)["approvals"][0]
        self.assertEqual(approval["requestReason"], "This edits a live Notion page.")
        self.assertIn("notion:write", approval["permissions"])

        self.assertTrue(self.manager.cancel_approval("approval-meta", "changed mind"))
        approval = self.manager.get_task(task_id)["approvals"][0]
        self.assertEqual(approval["status"], "cancelled")
        self.assertEqual(self.manager.stats()["pendingApprovals"], 0)
        self.assertFalse(self.manager.cancel_approval("approval-meta"))

        self.manager.approval_requested(
            task_id, "approval-cancel-task", tool="chrome_click", source="browser"
        )
        self.manager.cancel_task(task_id, "never mind")
        approval = next(
            a for a in self.manager.get_task(task_id)["approvals"]
            if a["id"] == "approval-cancel-task"
        )
        self.assertEqual(approval["status"], "cancelled")


class MissionWebSocketTests(unittest.TestCase):
    def setUp(self):
        import main

        self.main = main
        self.tempdir = tempfile.TemporaryDirectory()
        self.manager = MissionControlManager(
            Path(self.tempdir.name) / "mission_ws.db"
        )
        self.original_manager = main.mission_manager
        main.mission_manager = self.manager
        settings = replace(
            main._settings,
            auth_token="secret",
            extension_token="",
            allowed_origins=("http://testserver",),
        )
        self.settings_patch = patch.object(main, "_settings", settings)
        self.settings_patch.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.settings_patch.stop()
        self.main.mission_manager = self.original_manager
        self.tempdir.cleanup()

    def test_mission_ws_requires_auth(self):
        with self.assertRaises(Exception):
            with self.client.websocket_connect("/mission"):
                pass

    def test_snapshot_ping_and_command_errors(self):
        with self.client.websocket_connect("/mission?token=secret") as ws:
            snapshot = ws.receive_json()
            self.assertEqual(snapshot["type"], "mission_snapshot")
            self.assertIn("stats", snapshot["data"])
            self.assertEqual(snapshot["data"]["stats"]["totalTasks"], 0)

            ws.send_json({"type": "ping"})
            self.assertEqual(ws.receive_json()["type"], "pong")

            ws.send_json({"type": "request_snapshot"})
            self.assertEqual(ws.receive_json()["type"], "mission_snapshot")

            ws.send_json({"type": "approval_decision", "id": "missing", "approved": True})
            error = ws.receive_json()
            self.assertEqual(error["type"], "mission_error")
            self.assertIn("no longer active", error["message"])

            ws.send_json({"type": "retry_task", "taskId": "missing"})
            self.assertIn("not found", ws.receive_json()["message"].lower())

    def test_rest_endpoints(self):
        task = self.manager.create_task("REST mission")
        headers = {"Authorization": "Bearer secret"}
        self.assertEqual(self.client.get("/mission/overview").status_code, 403)
        self.assertEqual(self.client.get("/mission/tasks").status_code, 403)
        self.assertEqual(
            self.client.get(f"/mission/tasks/{task['id']}").status_code, 403
        )
        overview = self.client.get("/mission/overview", headers=headers)
        self.assertEqual(overview.status_code, 200)
        self.assertEqual(overview.json()["stats"]["totalTasks"], 1)
        self.assertEqual(
            self.client.get("/mission/tasks", headers=headers).json()["tasks"][0]["id"],
            task["id"],
        )
        self.assertEqual(
            self.client.get(
                f"/mission/tasks/{task['id']}", headers=headers
            ).json()["id"],
            task["id"],
        )
        self.assertEqual(
            self.client.get("/mission/tasks/missing", headers=headers).status_code,
            404,
        )

    def test_rest_mutation_controls_require_auth_and_work(self):
        task = self.manager.create_task("Control me")
        task_id = task["id"]
        headers = {"Authorization": "Bearer secret"}

        self.assertEqual(
            self.client.post(f"/mission/tasks/{task_id}/pause").status_code, 403
        )
        paused = self.client.post(
            f"/mission/tasks/{task_id}/pause",
            headers=headers,
            json={"reason": "break time"},
        )
        self.assertEqual(paused.status_code, 200)
        self.assertEqual(paused.json()["task"]["status"], "paused")
        self.assertIn("agents", paused.json())

        resumed = self.client.post(
            f"/mission/tasks/{task_id}/resume", headers=headers, json={}
        )
        self.assertEqual(resumed.json()["task"]["status"], "executing")
        self.assertEqual(
            self.client.post(
                f"/mission/tasks/{task_id}/retry", headers=headers
            ).status_code,
            409,
        )
        cancelled = self.client.post(
            f"/mission/tasks/{task_id}/cancel",
            headers=headers,
            json={"reason": "stop now"},
        )
        self.assertEqual(cancelled.json()["task"]["status"], "cancelled")

        self.manager.create_task("Approval task")
        approval_task = self.manager.list_tasks()[0]
        self.manager.mark_executing(approval_task["id"])
        self.manager.approval_requested(
            approval_task["id"], "approval-rest", tool="chrome_click"
        )
        cancelled_approval = self.client.post(
            "/mission/approvals/approval-rest/cancel",
            headers=headers,
            json={"reason": "no thanks"},
        )
        self.assertEqual(cancelled_approval.status_code, 200)
        self.assertTrue(cancelled_approval.json()["ok"])
        self.assertEqual(
            self.client.post(
                "/mission/approvals/approval-rest/cancel", headers=headers
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                "/mission/tasks/missing/pause", headers=headers
            ).status_code,
            404,
        )


class MissionApprovalCancellationTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.manager = MissionControlManager(Path(self.tempdir.name) / "mission.db")

    def tearDown(self):
        self.tempdir.cleanup()

    def test_cancel_approval_resolves_pending_resolver(self):
        task = self.manager.create_task("Click something", source="chat")
        self.manager.mark_executing(task["id"])
        resolver = FakeResolver()
        self.manager.approval_requested(
            task["id"], "approval-cancel", tool="chrome_click", resolver=resolver
        )

        self.assertTrue(self.manager.cancel_approval("approval-cancel", "changed mind"))

        self.assertEqual(resolver.calls, [("approval-cancel", False)])

    def test_cancel_task_resolves_pending_resolvers(self):
        task = self.manager.create_task("Click something", source="chat")
        self.manager.mark_executing(task["id"])
        resolver = FakeResolver()
        self.manager.approval_requested(
            task["id"], "approval-task", tool="chrome_click", resolver=resolver
        )

        self.manager.cancel_task(task["id"], "stop")

        self.assertEqual(resolver.calls, [("approval-task", False)])
        self.assertEqual(self.manager.get_task(task["id"])["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
