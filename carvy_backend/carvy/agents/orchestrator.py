"""Multi-worker orchestration for Carvy.

Carvy acts as the coordinator. Each turn is handled by specialist workers
(reasoning, planning, memory, personality, execution) that do their own work
and report results back. Reports are recorded in Mission Control so the HUD
can show which worker contributed what.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from carvy.memory import MemoryStore, auto_save_profile, handle_memory_command


@dataclass(frozen=True)
class WorkerSpec:
    id: str
    name: str
    role: str
    region: str


WORKER_SPECS: tuple[WorkerSpec, ...] = (
    WorkerSpec(
        "reasoning",
        "Reasoning Worker",
        "Interprets the request and checks safety.",
        "reasoning",
    ),
    WorkerSpec(
        "planning",
        "Planning Worker",
        "Chooses skills, tools, and the execution strategy.",
        "planning",
    ),
    WorkerSpec(
        "memory",
        "Memory Worker",
        "Recalls saved facts and learns durable profile details.",
        "memory",
    ),
    WorkerSpec(
        "personality",
        "Personality Worker",
        "Adapts tone and voice to the user.",
        "personality",
    ),
    WorkerSpec(
        "execution",
        "Execution Worker",
        "Runs tools, approvals, retries, and verification.",
        "execution",
    ),
)
WORKERS_BY_ID = {spec.id: spec for spec in WORKER_SPECS}


@dataclass
class WorkerReport:
    worker: str
    status: str
    summary: str
    data: dict[str, Any] = field(default_factory=dict)


class CarvyOrchestrator:
    """Coordinator that delegates turn work to specialist workers."""

    def __init__(self, mission_id: str | None = None) -> None:
        self.mission_id = mission_id
        self.reports: list[WorkerReport] = []

    def _record(
        self,
        worker: str,
        status: str,
        summary: str,
        data: dict[str, Any] | None = None,
    ) -> WorkerReport:
        report = WorkerReport(
            worker=worker, status=status, summary=summary, data=data or {}
        )
        self.reports.append(report)
        if self.mission_id:
            try:
                from carvy.mission import get_mission_manager

                get_mission_manager().record_worker_report(
                    self.mission_id,
                    worker,
                    summary,
                    status=status,
                    details=data or {},
                )
            except Exception:
                pass
        return report

    def handle_memory_command(
        self,
        prompt: str,
        store: MemoryStore | None,
        audit_callback: Callable[..., None] | None = None,
    ) -> str | None:
        if store is None:
            return None
        reply = handle_memory_command(prompt, store, audit_callback=audit_callback)
        if reply is not None:
            self._record(
                "memory",
                "completed",
                "Processed an explicit memory command.",
                {"replyChars": len(reply)},
            )
        return reply

    def recall_and_learn(
        self,
        prompt: str,
        store: MemoryStore | None,
        *,
        max_chars: int,
        audit_callback: Callable[..., None] | None = None,
    ) -> tuple[str | None, list[str]]:
        """Delegate profile learning and memory recall to the Memory Worker."""
        if store is None:
            self._record("memory", "skipped", "Memory is disabled.")
            return None, []

        saved = auto_save_profile(prompt, store, audit_callback=audit_callback)
        context = store.render(prompt, max_chars=max_chars)
        summary_parts = []
        if saved:
            summary_parts.append(f"learned {len(saved)} profile detail(s)")
        if context:
            summary_parts.append(f"recalled {len(context)} chars of relevant memory")
        summary = "; ".join(summary_parts) or "No relevant memories found"
        self._record(
            "memory",
            "completed",
            summary,
            {"saved": saved, "contextChars": len(context or "")},
        )
        return context, saved

    def on_plan(
        self,
        *,
        prompt: str,
        use_tools: bool,
        intent: str,
        domains: list[str],
        skills: list[str],
        include_browser: bool,
        include_github: bool,
        include_notion: bool,
        include_computer: bool = False,
    ) -> None:
        assignment = []
        if include_browser:
            assignment.append("browser")
        if include_github:
            assignment.append("github")
        if include_notion:
            assignment.append("notion")
        if include_computer:
            assignment.append("computer")
        if not assignment:
            assignment = [intent or "chat"]
        self._record(
            "reasoning",
            "completed",
            f"Understood intent '{intent or 'chat'}'"
            + (f" for {', '.join(domains)}" if domains else ""),
            {"objectiveChars": len(prompt or "")},
        )
        self._record(
            "planning",
            "completed",
            ("Tool plan" if use_tools else "Direct reply")
            + (f" using {', '.join(assignment)}" if use_tools else ""),
            {"skills": list(skills or []), "workers": assignment},
        )

    def report_completion(
        self,
        reply: str,
        *,
        failed: bool = False,
        task_status: str | None = None,
    ) -> None:
        status = "failed" if failed else "completed"
        summary = (
            f"Finished ({task_status or status}) after {len(reply or '')} reply chars."
            if not failed
            else "Execution failed; see failure details."
        )
        self._record(
            "execution",
            status,
            summary,
            {"taskStatus": task_status or status},
        )
