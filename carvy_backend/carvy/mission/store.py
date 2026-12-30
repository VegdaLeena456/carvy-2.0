"""SQLite persistence and migrations for Mission Control."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any

MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS mission_tasks (
            id TEXT PRIMARY KEY,
            objective TEXT NOT NULL,
            intent TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'chat',
            status TEXT NOT NULL,
            retry_of TEXT,
            result_summary TEXT,
            failure_reason TEXT,
            retries INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            started_at REAL,
            finished_at REAL,
            metadata TEXT NOT NULL DEFAULT '{}'
        );

        CREATE TABLE IF NOT EXISTS mission_steps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mission_id TEXT NOT NULL REFERENCES mission_tasks(id) ON DELETE CASCADE,
            sequence INTEGER NOT NULL,
            title TEXT NOT NULL,
            tool TEXT NOT NULL DEFAULT '',
            region TEXT NOT NULL DEFAULT 'execution',
            status TEXT NOT NULL,
            detail TEXT,
            error TEXT,
            started_at REAL NOT NULL,
            finished_at REAL,
            duration_ms REAL,
            attempt INTEGER NOT NULL DEFAULT 1,
            verification_ok INTEGER,
            verification_reason TEXT,
            result_chars INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS mission_tool_calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mission_id TEXT NOT NULL REFERENCES mission_tasks(id) ON DELETE CASCADE,
            step_id INTEGER,
            tool_name TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'local',
            status TEXT NOT NULL,
            arguments_preview TEXT NOT NULL DEFAULT '{}',
            result_summary TEXT,
            error TEXT,
            approval_required INTEGER NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 1,
            duration_ms REAL,
            started_at REAL NOT NULL,
            finished_at REAL
        );

        CREATE TABLE IF NOT EXISTS mission_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mission_id TEXT,
            type TEXT NOT NULL,
            region TEXT NOT NULL DEFAULT 'reasoning',
            message TEXT NOT NULL DEFAULT '',
            payload TEXT NOT NULL DEFAULT '{}',
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS mission_failures (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mission_id TEXT NOT NULL REFERENCES mission_tasks(id) ON DELETE CASCADE,
            step_id INTEGER,
            category TEXT NOT NULL DEFAULT 'error',
            message TEXT NOT NULL,
            retryable INTEGER NOT NULL DEFAULT 0,
            resolved INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL,
            resolved_at REAL
        );

        CREATE TABLE IF NOT EXISTS mission_approvals (
            id TEXT PRIMARY KEY,
            mission_id TEXT,
            tool_name TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'local',
            summary TEXT NOT NULL DEFAULT '',
            arguments_preview TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'pending',
            reason TEXT NOT NULL DEFAULT '',
            requested_at REAL NOT NULL,
            expires_at REAL,
            resolved_at REAL
        );

        CREATE INDEX IF NOT EXISTS idx_mission_steps_task
            ON mission_steps(mission_id, sequence);
        CREATE INDEX IF NOT EXISTS idx_mission_tool_calls_task
            ON mission_tool_calls(mission_id, id);
        CREATE INDEX IF NOT EXISTS idx_mission_events_task
            ON mission_events(mission_id, id);
        CREATE INDEX IF NOT EXISTS idx_mission_events_created
            ON mission_events(created_at);
        CREATE INDEX IF NOT EXISTS idx_mission_failures_task
            ON mission_failures(mission_id, id);
        CREATE INDEX IF NOT EXISTS idx_mission_approvals_task
            ON mission_approvals(mission_id, requested_at);
        CREATE INDEX IF NOT EXISTS idx_mission_tasks_updated
            ON mission_tasks(updated_at DESC);
        """,
    ),
    (
        2,
        """
        ALTER TABLE mission_tasks ADD COLUMN assigned_agent TEXT NOT NULL DEFAULT 'reasoning';
        ALTER TABLE mission_tasks ADD COLUMN current_action TEXT NOT NULL DEFAULT '';

        ALTER TABLE mission_failures ADD COLUMN tool_name TEXT NOT NULL DEFAULT '';
        ALTER TABLE mission_failures ADD COLUMN root_cause TEXT NOT NULL DEFAULT '';
        ALTER TABLE mission_failures ADD COLUMN recovery_suggestion TEXT NOT NULL DEFAULT '';
        ALTER TABLE mission_failures ADD COLUMN attempts INTEGER NOT NULL DEFAULT 1;

        ALTER TABLE mission_approvals ADD COLUMN request_reason TEXT NOT NULL DEFAULT '';
        ALTER TABLE mission_approvals ADD COLUMN scope TEXT NOT NULL DEFAULT '[]';

        CREATE TABLE IF NOT EXISTS mission_artifacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mission_id TEXT NOT NULL REFERENCES mission_tasks(id) ON DELETE CASCADE,
            step_id INTEGER,
            kind TEXT NOT NULL DEFAULT 'file',
            title TEXT NOT NULL,
            path TEXT,
            url TEXT,
            preview TEXT,
            created_at REAL NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_mission_artifacts_task
            ON mission_artifacts(mission_id, id);
        """,
    ),
]

_TASK_COLUMNS = frozenset(
    {
        "status",
        "intent",
        "result_summary",
        "failure_reason",
        "retries",
        "updated_at",
        "started_at",
        "finished_at",
        "metadata",
        "assigned_agent",
        "current_action",
    }
)

_STEP_COLUMNS = frozenset(
    {
        "status",
        "detail",
        "error",
        "finished_at",
        "duration_ms",
        "attempt",
        "verification_ok",
        "verification_reason",
        "result_chars",
    }
)

_TOOL_CALL_COLUMNS = frozenset(
    {
        "status",
        "result_summary",
        "error",
        "attempts",
        "duration_ms",
        "finished_at",
    }
)

_APPROVAL_COLUMNS = frozenset({"status", "reason", "resolved_at"})
_FAILURE_COLUMNS = frozenset(
    {
        "resolved",
        "resolved_at",
        "category",
        "message",
        "retryable",
        "tool_name",
        "root_cause",
        "recovery_suggestion",
        "attempts",
    }
)


class MissionStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def _connection(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _initialize(self) -> None:
        with self._lock:
            with self._connection() as conn:
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                for number, script in MIGRATIONS:
                    if number <= version:
                        continue
                    conn.executescript(script)
                    conn.execute(f"PRAGMA user_version = {number}")

    def create_task(self, task: dict[str, Any]) -> None:
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                INSERT INTO mission_tasks (
                    id, objective, intent, source, status, retry_of,
                    created_at, updated_at, started_at, finished_at, metadata
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task["id"],
                    task["objective"],
                    task.get("intent", ""),
                    task.get("source", "chat"),
                    task["status"],
                    task.get("retry_of"),
                    task["created_at"],
                    task["updated_at"],
                    task.get("started_at"),
                    task.get("finished_at"),
                    json.dumps(task.get("metadata") or {}, default=str),
                ),
            )

    def get_task_row(self, task_id: str) -> dict[str, Any] | None:
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT * FROM mission_tasks WHERE id = ?", (task_id,)
            ).fetchone()
        return _task_row(row) if row else None

    def update_task(self, task_id: str, **fields: Any) -> None:
        cleaned = {key: value for key, value in fields.items() if key in _TASK_COLUMNS}
        if not cleaned:
            return
        if "metadata" in cleaned and not isinstance(cleaned["metadata"], str):
            cleaned["metadata"] = json.dumps(cleaned["metadata"], default=str)
        assignments = ", ".join(f"{key} = ?" for key in cleaned)
        values = [*cleaned.values(), task_id]
        with self._lock, self._connection() as conn:
            conn.execute(
                f"UPDATE mission_tasks SET {assignments} WHERE id = ?", values
            )

    def list_task_rows(
        self, *, limit: int = 100, status: str | None = None
    ) -> list[dict[str, Any]]:
        limited = max(1, min(int(limit), 500))
        query = """
            SELECT t.*,
                (SELECT COUNT(*) FROM mission_steps s WHERE s.mission_id = t.id)
                    AS step_count,
                (SELECT COUNT(*) FROM mission_steps s
                    WHERE s.mission_id = t.id AND s.status = 'completed')
                    AS completed_step_count,
                (SELECT COUNT(*) FROM mission_steps s
                    WHERE s.mission_id = t.id AND s.status = 'failed')
                    AS failed_step_count,
                (SELECT COUNT(*) FROM mission_approvals a
                    WHERE a.mission_id = t.id AND a.status = 'pending')
                    AS pending_approval_count
            FROM mission_tasks t
        """
        params: list[Any] = []
        if status:
            query += " WHERE t.status = ?"
            params.append(status)
        query += " ORDER BY t.updated_at DESC, t.created_at DESC LIMIT ?"
        params.append(limited)
        with self._lock, self._connection() as conn:
            rows = conn.execute(query, params).fetchall()
        return [_task_row(row) for row in rows]

    def status_counts(self) -> dict[str, int]:
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS count FROM mission_tasks GROUP BY status"
            ).fetchall()
        return {row["status"]: int(row["count"]) for row in rows}

    def aggregate_stats(self) -> dict[str, Any]:
        with self._lock, self._connection() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END), 0)
                        AS completed,
                    COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0)
                        AS failed,
                    COALESCE(SUM(CASE WHEN status NOT IN
                        ('completed', 'failed', 'cancelled') THEN 1 ELSE 0 END), 0)
                        AS active,
                    COALESCE(SUM(retries), 0) AS retries,
                    COALESCE(AVG(CASE WHEN status = 'completed' AND finished_at IS NOT NULL
                        THEN (finished_at - created_at) * 1000 END), 0) AS average_ms
                FROM mission_tasks
                """
            ).fetchone()
            pending_approvals = conn.execute(
                "SELECT COUNT(*) FROM mission_approvals WHERE status = 'pending'"
            ).fetchone()[0]
            unresolved_failures = conn.execute(
                "SELECT COUNT(*) FROM mission_failures WHERE resolved = 0"
            ).fetchone()[0]
            paused = conn.execute(
                "SELECT COUNT(*) FROM mission_tasks WHERE status = 'paused'"
            ).fetchone()[0]
            executing = conn.execute(
                "SELECT COUNT(*) FROM mission_tasks WHERE status = 'executing'"
            ).fetchone()[0]
        completed = int(row["completed"])
        failed = int(row["failed"])
        finished = completed + failed
        return {
            "totalTasks": int(row["total"]),
            "activeTasks": int(row["active"]),
            "pausedTasks": int(paused),
            "executingTasks": int(executing),
            "completedTasks": completed,
            "failedTasks": failed,
            "pendingApprovals": int(pending_approvals),
            "unresolvedFailures": int(unresolved_failures),
            "totalRetries": int(row["retries"]),
            "successRate": round(completed / finished, 4) if finished else 0,
            "averageDurationMs": round(float(row["average_ms"] or 0), 1),
        }

    def add_step(self, step: dict[str, Any]) -> int:
        with self._lock, self._connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO mission_steps (
                    mission_id, sequence, title, tool, region, status, detail,
                    started_at, attempt
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    step["mission_id"],
                    step["sequence"],
                    step["title"],
                    step.get("tool", ""),
                    step.get("region", "execution"),
                    step["status"],
                    step.get("detail"),
                    step["started_at"],
                    step.get("attempt", 1),
                ),
            )
            return int(cursor.lastrowid)

    def update_step(self, step_id: int, **fields: Any) -> None:
        cleaned = {key: value for key, value in fields.items() if key in _STEP_COLUMNS}
        if not cleaned:
            return
        assignments = ", ".join(f"{key} = ?" for key in cleaned)
        values = [*cleaned.values(), int(step_id)]
        with self._lock, self._connection() as conn:
            conn.execute(
                f"UPDATE mission_steps SET {assignments} WHERE id = ?", values
            )

    def add_tool_call(self, call: dict[str, Any]) -> int:
        with self._lock, self._connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO mission_tool_calls (
                    mission_id, step_id, tool_name, source, status,
                    arguments_preview, approval_required, started_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    call["mission_id"],
                    call.get("step_id"),
                    call["tool_name"],
                    call.get("source", "local"),
                    call["status"],
                    json.dumps(call.get("arguments_preview") or {}, default=str),
                    int(bool(call.get("approval_required"))),
                    call["started_at"],
                ),
            )
            return int(cursor.lastrowid)

    def update_tool_call(self, call_id: int, **fields: Any) -> None:
        cleaned = {
            key: value for key, value in fields.items() if key in _TOOL_CALL_COLUMNS
        }
        if not cleaned:
            return
        assignments = ", ".join(f"{key} = ?" for key in cleaned)
        values = [*cleaned.values(), int(call_id)]
        with self._lock, self._connection() as conn:
            conn.execute(
                f"UPDATE mission_tool_calls SET {assignments} WHERE id = ?", values
            )

    def add_event(self, event: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO mission_events (
                    mission_id, type, region, message, payload, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event.get("mission_id"),
                    event["type"],
                    event.get("region", "reasoning"),
                    event.get("message", ""),
                    json.dumps(event.get("payload") or {}, default=str),
                    event["created_at"],
                ),
            )
            event_id = int(cursor.lastrowid)
        return {
            "id": event_id,
            "taskId": event.get("mission_id"),
            "type": event["type"],
            "region": event.get("region", "reasoning"),
            "message": event.get("message", ""),
            "payload": event.get("payload") or {},
            "createdAt": event["created_at"],
        }

    def list_events(
        self, *, mission_id: str | None = None, limit: int = 60
    ) -> list[dict[str, Any]]:
        limited = max(1, min(int(limit), 500))
        query = "SELECT * FROM mission_events"
        params: list[Any] = []
        if mission_id is not None:
            query += " WHERE mission_id = ?"
            params.append(mission_id)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limited)
        with self._lock, self._connection() as conn:
            rows = conn.execute(query, params).fetchall()
        return [_event_row(row) for row in reversed(rows)]

    def has_unresolved_failure(self, mission_id: str) -> bool:
        with self._lock, self._connection() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM mission_failures
                WHERE mission_id = ? AND resolved = 0 LIMIT 1
                """,
                (mission_id,),
            ).fetchone()
        return row is not None

    def add_failure(self, failure: dict[str, Any]) -> int:
        with self._lock, self._connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO mission_failures (
                    mission_id, step_id, category, message, retryable,
                    resolved, created_at, tool_name, root_cause,
                    recovery_suggestion, attempts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    failure["mission_id"],
                    failure.get("step_id"),
                    failure.get("category", "error"),
                    failure["message"],
                    int(bool(failure.get("retryable"))),
                    int(bool(failure.get("resolved"))),
                    failure["created_at"],
                    failure.get("tool_name", ""),
                    failure.get("root_cause", ""),
                    failure.get("recovery_suggestion", ""),
                    max(1, int(failure.get("attempts") or 1)),
                ),
            )
            return int(cursor.lastrowid)

    def update_failure(self, failure_id: int, **fields: Any) -> None:
        cleaned = {
            key: value for key, value in fields.items() if key in _FAILURE_COLUMNS
        }
        if not cleaned:
            return
        assignments = ", ".join(f"{key} = ?" for key in cleaned)
        values = [*cleaned.values(), int(failure_id)]
        with self._lock, self._connection() as conn:
            conn.execute(
                f"UPDATE mission_failures SET {assignments} WHERE id = ?", values
            )

    def resolve_task_failures(self, mission_id: str, resolved_at: float) -> None:
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                UPDATE mission_failures
                SET resolved = 1, resolved_at = ?
                WHERE mission_id = ? AND resolved = 0
                """,
                (resolved_at, mission_id),
            )

    def add_artifact(self, artifact: dict[str, Any]) -> int:
        with self._lock, self._connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO mission_artifacts (
                    mission_id, step_id, kind, title, path, url, preview, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    artifact["mission_id"],
                    artifact.get("step_id"),
                    artifact.get("kind", "file"),
                    artifact["title"],
                    artifact.get("path"),
                    artifact.get("url"),
                    artifact.get("preview"),
                    artifact["created_at"],
                ),
            )
            return int(cursor.lastrowid)

    def add_approval(self, approval: dict[str, Any]) -> None:
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                INSERT INTO mission_approvals (
                    id, mission_id, tool_name, source, summary,
                    arguments_preview, status, reason, requested_at,
                    expires_at, resolved_at, request_reason, scope
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    mission_id = excluded.mission_id,
                    tool_name = excluded.tool_name,
                    source = excluded.source,
                    summary = excluded.summary,
                    arguments_preview = excluded.arguments_preview,
                    status = excluded.status,
                    reason = excluded.reason,
                    requested_at = excluded.requested_at,
                    expires_at = excluded.expires_at,
                    resolved_at = excluded.resolved_at,
                    request_reason = excluded.request_reason,
                    scope = excluded.scope
                """,
                (
                    approval["id"],
                    approval.get("mission_id"),
                    approval["tool_name"],
                    approval.get("source", "local"),
                    approval.get("summary", ""),
                    json.dumps(approval.get("arguments_preview") or {}, default=str),
                    approval.get("status", "pending"),
                    approval.get("reason", ""),
                    approval["requested_at"],
                    approval.get("expires_at"),
                    approval.get("resolved_at"),
                    approval.get("request_reason", ""),
                    json.dumps(approval.get("scope") or [], default=str),
                ),
            )

    def update_approval(self, approval_id: str, **fields: Any) -> None:
        cleaned = {
            key: value for key, value in fields.items() if key in _APPROVAL_COLUMNS
        }
        if not cleaned:
            return
        assignments = ", ".join(f"{key} = ?" for key in cleaned)
        values = [*cleaned.values(), approval_id]
        with self._lock, self._connection() as conn:
            conn.execute(
                f"UPDATE mission_approvals SET {assignments} WHERE id = ?", values
            )

    def get_approval_row(self, approval_id: str) -> dict[str, Any] | None:
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT * FROM mission_approvals WHERE id = ?", (approval_id,)
            ).fetchone()
        return _approval_row(row) if row else None

    def list_pending_approval_rows(self) -> list[dict[str, Any]]:
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM mission_approvals WHERE status = 'pending' ORDER BY requested_at"
            ).fetchall()
        return [_approval_row(row) for row in rows]

    def list_stale_active_rows(self) -> list[dict[str, Any]]:
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM mission_tasks
                WHERE status NOT IN ('completed', 'failed', 'cancelled', 'paused')
                """
            ).fetchall()
        return [_task_row(row) for row in rows]

    def get_task(self, task_id: str, *, include_events: bool = True) -> dict[str, Any] | None:
        task = self.get_task_row(task_id)
        if task is None:
            return None
        with self._lock, self._connection() as conn:
            steps = conn.execute(
                "SELECT * FROM mission_steps WHERE mission_id = ? ORDER BY sequence, id",
                (task_id,),
            ).fetchall()
            calls = conn.execute(
                "SELECT * FROM mission_tool_calls WHERE mission_id = ? ORDER BY id",
                (task_id,),
            ).fetchall()
            failures = conn.execute(
                "SELECT * FROM mission_failures WHERE mission_id = ? ORDER BY id",
                (task_id,),
            ).fetchall()
            approvals = conn.execute(
                "SELECT * FROM mission_approvals WHERE mission_id = ? ORDER BY requested_at",
                (task_id,),
            ).fetchall()
            artifacts = conn.execute(
                "SELECT * FROM mission_artifacts WHERE mission_id = ? ORDER BY id",
                (task_id,),
            ).fetchall()
            events = (
                conn.execute(
                    "SELECT * FROM mission_events WHERE mission_id = ? ORDER BY id",
                    (task_id,),
                ).fetchall()
                if include_events
                else []
            )
        task["steps"] = [_step_row(row) for row in steps]
        task["toolCalls"] = [_tool_call_row(row) for row in calls]
        task["failures"] = [_failure_row(row) for row in failures]
        task["approvals"] = [_approval_row(row) for row in approvals]
        task["artifacts"] = [_artifact_row(row) for row in artifacts]
        if include_events:
            task["events"] = [_event_row(row) for row in events]
        return task


def _load_json(value: Any, fallback: Any) -> Any:
    if value in (None, ""):
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def _task_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    result = {
        "id": data["id"],
        "objective": data["objective"],
        "intent": data.get("intent") or "",
        "source": data.get("source") or "chat",
        "status": data["status"],
        "retryOf": data.get("retry_of"),
        "resultSummary": data.get("result_summary"),
        "failureReason": data.get("failure_reason"),
        "retries": int(data.get("retries") or 0),
        "createdAt": data["created_at"],
        "updatedAt": data["updated_at"],
        "startedAt": data.get("started_at"),
        "finishedAt": data.get("finished_at"),
        "assignedAgent": data.get("assigned_agent") or "reasoning",
        "currentAction": data.get("current_action") or "",
        "metadata": _load_json(data.get("metadata"), {}),
    }
    for source_key, target_key in (
        ("step_count", "stepCount"),
        ("completed_step_count", "completedStepCount"),
        ("failed_step_count", "failedStepCount"),
        ("pending_approval_count", "pendingApprovalCount"),
    ):
        if source_key in data:
            result[target_key] = int(data[source_key] or 0)
    return result


def _step_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    verification_ok = data.get("verification_ok")
    return {
        "id": data["id"],
        "taskId": data["mission_id"],
        "sequence": data["sequence"],
        "title": data["title"],
        "tool": data["tool"],
        "region": data["region"],
        "status": data["status"],
        "detail": data.get("detail"),
        "error": data.get("error"),
        "startedAt": data["started_at"],
        "finishedAt": data.get("finished_at"),
        "durationMs": data.get("duration_ms"),
        "attempt": int(data.get("attempt") or 1),
        "verificationOk": None if verification_ok is None else bool(verification_ok),
        "verificationReason": data.get("verification_reason"),
        "resultChars": int(data.get("result_chars") or 0),
    }


def _tool_call_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    return {
        "id": data["id"],
        "taskId": data["mission_id"],
        "stepId": data.get("step_id"),
        "tool": data["tool_name"],
        "source": data["source"],
        "status": data["status"],
        "arguments": _load_json(data.get("arguments_preview"), {}),
        "resultSummary": data.get("result_summary"),
        "error": data.get("error"),
        "approvalRequired": bool(data.get("approval_required")),
        "attempts": int(data.get("attempts") or 1),
        "durationMs": data.get("duration_ms"),
        "startedAt": data["started_at"],
        "finishedAt": data.get("finished_at"),
    }


def _event_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    return {
        "id": data["id"],
        "taskId": data.get("mission_id"),
        "type": data["type"],
        "region": data["region"],
        "message": data.get("message") or "",
        "payload": _load_json(data.get("payload"), {}),
        "createdAt": data["created_at"],
    }


def _failure_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    return {
        "id": data["id"],
        "taskId": data["mission_id"],
        "stepId": data.get("step_id"),
        "category": data["category"],
        "message": data["message"],
        "retryable": bool(data.get("retryable")),
        "resolved": bool(data.get("resolved")),
        "tool": data.get("tool_name") or "",
        "rootCause": data.get("root_cause") or "",
        "recoverySuggestion": data.get("recovery_suggestion") or "",
        "attempts": int(data.get("attempts") or 1),
        "createdAt": data["created_at"],
        "resolvedAt": data.get("resolved_at"),
    }


def _artifact_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    return {
        "id": data["id"],
        "taskId": data["mission_id"],
        "stepId": data.get("step_id"),
        "kind": data.get("kind") or "file",
        "title": data["title"],
        "path": data.get("path"),
        "url": data.get("url"),
        "preview": data.get("preview"),
        "createdAt": data["created_at"],
    }


def _approval_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    return {
        "id": data["id"],
        "taskId": data.get("mission_id"),
        "tool": data["tool_name"],
        "source": data["source"],
        "summary": data.get("summary") or "",
        "arguments": _load_json(data.get("arguments_preview"), {}),
        "status": data["status"],
        "reason": data.get("reason") or "",
        "requestReason": data.get("request_reason") or "",
        "permissions": _load_json(data.get("scope"), []),
        "requestedAt": data["requested_at"],
        "expiresAt": data.get("expires_at"),
        "resolvedAt": data.get("resolved_at"),
    }
