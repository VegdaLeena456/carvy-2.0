import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from carvy.agents import CarvyOrchestrator, WORKER_SPECS
from carvy.memory import MemoryStore
from carvy.mission import MissionControlManager


class OrchestratorTests(unittest.TestCase):
    def test_worker_roster_covers_core_agents(self):
        self.assertEqual(
            [spec.id for spec in WORKER_SPECS],
            ["reasoning", "planning", "memory", "personality", "execution"],
        )

    def test_recall_and_learn_delegates_and_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(path=Path(tmp) / "memory.json")
            orchestrator = CarvyOrchestrator()
            context, saved = orchestrator.recall_and_learn(
                "my name is Sunil and I prefer dark mode",
                store,
                max_chars=500,
            )
            self.assertIn("My name is Sunil", saved)
            self.assertIn("CARVY MEMORY", context or "")
            self.assertEqual(orchestrator.reports[-1].worker, "memory")
            self.assertIn("learned", orchestrator.reports[-1].summary)

    def test_worker_report_is_recorded_on_mission(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = MissionControlManager(Path(tmp) / "mission.db")
            task = manager.create_task("play a video on youtube", source="chat")
            with patch(
                "carvy.mission.get_mission_manager", return_value=manager
            ):
                orchestrator = CarvyOrchestrator(mission_id=task["id"])
                orchestrator.on_plan(
                    prompt="play a video on youtube",
                    use_tools=True,
                    intent="action",
                    domains=["browser"],
                    skills=["browser_navigation"],
                    include_browser=True,
                    include_github=False,
                    include_notion=False,
                )
                orchestrator.report_completion("Playing it now.", task_status="completed")

            detail = manager.get_task(task["id"], include_events=True)
            reports = [
                event for event in detail["events"]
                if event["type"] == "worker_report"
            ]
            workers = [event["payload"]["worker"] for event in reports]
            self.assertIn("reasoning", workers)
            self.assertIn("planning", workers)
            self.assertIn("execution", workers)


if __name__ == "__main__":
    unittest.main()
