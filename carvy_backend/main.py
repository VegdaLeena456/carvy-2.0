import asyncio
import base64
import json
import os
import re
import tempfile
import time
import traceback
from datetime import datetime
from fastapi import Body, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from browser_extension import extension_manager
from card_core import (
    ask_ollama_with_tools,
    clean_for_speech,
    generate_speech,
    get_memory_store,
    get_whisper,
    reset_speech_style,
    set_speech_style,
    shutdown_browser_mcp,
)
from carvy.core import audit, automation, events
from carvy.core.approval import ApprovalManager
from carvy.core.emotion import Activity, emotion_metadata
from carvy.core.auth import authorize_connection
from carvy.core.client_history import (
    clear_client_messages,
    load_client_messages,
    normalize_client_id,
    save_client_messages,
)
from carvy.core.config import get_settings
from carvy.core.conversation import Conversation, build_system_prompt
from carvy.core.session import SessionState
from carvy.llm.base import LLMError, LLMTimeoutError
from carvy.memory import MAX_TEXT_CHARS, VALID_KINDS, normalize_kind
from carvy.mission import InvalidTransition, get_mission_manager
from carvy.personality import PersonalityConfig, get_engine
from carvy.tools.computer import (
    ComputerControlError,
    request_computer_stop,
    reset_computer_stop,
    run_routine as run_saved_routine,
)
from carvy.tools.mcp import configured_mcp_server_names
from context_reader import (
    format_context_for_prompt,
    get_active_context,
    load_permissions,
    save_permissions,
)

app = FastAPI(title="Carvy Assistant API")

# Abort a stuck/unreachable model call instead of hanging forever.
# Multi-step tool tasks (Notion/GitHub/browser) can legitimately take several
# minutes, so allow 10 minutes by default.
_settings = get_settings()
LLM_TIMEOUT_SECONDS = _settings.llm.timeout_seconds
try:
    TTS_TIMEOUT_SECONDS = max(1.0, float(os.getenv("CARVY_TTS_TIMEOUT", "20")))
except ValueError:
    TTS_TIMEOUT_SECONDS = 20.0
mission_manager = get_mission_manager()
_mission_retry_tasks: set[asyncio.Task] = set()
_active_mission_stops: dict[str, object] = {}
_resumable_missions: set[str] = set()
_scheduler_task: asyncio.Task | None = None
_started_at = time.time()


@app.on_event("startup")
async def start_automation_scheduler():
    global _scheduler_task
    if _scheduler_task is None or _scheduler_task.done():
        _scheduler_task = asyncio.create_task(automation.scheduler_loop())


@app.on_event("shutdown")
async def close_browser_mcp():
    global _scheduler_task
    if _scheduler_task is not None:
        _scheduler_task.cancel()
        try:
            await _scheduler_task
        except (asyncio.CancelledError, Exception):
            pass
        _scheduler_task = None
    await shutdown_browser_mcp()


app.add_middleware(
    CORSMiddleware,
    allow_origins=list(_settings.allowed_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


def _authorize_websocket(
    websocket: WebSocket, auth_token: str, *, allow_extension_origins: bool = False
):
    client_host = websocket.client.host if websocket.client else ""
    return authorize_connection(
        headers=websocket.headers,
        query_params=websocket.query_params,
        client_host=client_host,
        auth_token=auth_token,
        allowed_origins=_settings.allowed_origins,
        allow_extension_origins=allow_extension_origins,
    )


async def _reject_websocket(websocket: WebSocket, endpoint: str) -> None:
    audit.record("auth_rejected", endpoint=endpoint)
    await websocket.close(code=1008, reason="Unauthorized")


def _authorize_http(request: Request, endpoint: str) -> None:
    client_host = request.client.host if request.client else ""
    decision = authorize_connection(
        headers=request.headers,
        query_params=request.query_params,
        client_host=client_host,
        auth_token=_settings.auth_token,
        allowed_origins=_settings.allowed_origins,
    )
    if not decision.allowed:
        audit.record("auth_rejected", endpoint=endpoint)
        raise HTTPException(status_code=403, detail="Unauthorized")


def _reason_from_payload(payload: dict | None, default: str) -> str:
    value = str((payload or {}).get("reason") or "").strip()
    return value[:300] or default


def _register_mission_stop(mission_id: str, callback) -> None:
    if mission_id:
        _active_mission_stops[mission_id] = callback


def _unregister_mission_stop(mission_id: str, callback) -> None:
    if mission_id and _active_mission_stops.get(mission_id) is callback:
        _active_mission_stops.pop(mission_id, None)


def _stop_active_mission_work(mission_id: str, reason: str) -> bool:
    callback = _active_mission_stops.pop(mission_id, None)
    if callback is None:
        return False
    try:
        callback(reason)
    except Exception:
        traceback.print_exc()
        return False
    return True


@app.get("/health")
async def health():
    return {"status": "ok", "service": "carvy-backend"}


@app.get("/mission/overview")
async def mission_overview(request: Request, limit: int = 60):
    _authorize_http(request, "/mission/overview")
    bounded = max(1, min(int(limit), 200))
    return mission_manager.snapshot(limit=bounded)


@app.get("/mission/tasks")
async def mission_tasks(request: Request, limit: int = 100, status: str | None = None):
    _authorize_http(request, "/mission/tasks")
    bounded = max(1, min(int(limit), 500))
    return {"tasks": mission_manager.list_tasks(limit=bounded, status=status)}


@app.get("/mission/tasks/{task_id}")
async def mission_task_detail(task_id: str, request: Request):
    _authorize_http(request, f"/mission/tasks/{task_id}")
    task = mission_manager.get_task(task_id, include_events=True)
    if task is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    return task


def _mission_action_response(task: dict, action: str) -> dict:
    return {
        "ok": True,
        "action": action,
        "task": task,
        "stats": mission_manager.stats(),
        "agents": mission_manager.agents(),
    }


def _run_mission_action(task_id: str, action: str, reason: str) -> dict:
    if mission_manager.get_task(task_id, include_events=False) is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    try:
        if action == "pause":
            task = mission_manager.pause_task(task_id, reason)
            if task.get("status") == "paused" and _stop_active_mission_work(
                task_id, reason
            ):
                _resumable_missions.add(task_id)
        elif action == "resume":
            task = mission_manager.resume_task(task_id, reason)
            if task.get("status") == "executing" and task_id in _resumable_missions:
                _resumable_missions.discard(task_id)
                _queue_mission_resume(task_id)
        elif action == "cancel":
            task = mission_manager.cancel_task(task_id, reason)
            _resumable_missions.discard(task_id)
            _stop_active_mission_work(task_id, reason)
        else:
            raise HTTPException(status_code=400, detail="Unknown mission action")
    except InvalidTransition as exc:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot {action} mission while it is {exc.current}.",
        ) from exc
    audit.record(f"mission_{action}", task_id=task_id, reason=reason)
    return _mission_action_response(task, action)


@app.post("/mission/tasks/{task_id}/pause")
async def mission_pause(task_id: str, request: Request, payload: dict | None = Body(default=None)):
    _authorize_http(request, f"/mission/tasks/{task_id}/pause")
    reason = _reason_from_payload(payload, "paused by user")
    return _run_mission_action(task_id, "pause", reason)


@app.post("/mission/tasks/{task_id}/resume")
async def mission_resume(task_id: str, request: Request, payload: dict | None = Body(default=None)):
    _authorize_http(request, f"/mission/tasks/{task_id}/resume")
    reason = _reason_from_payload(payload, "resumed by user")
    return _run_mission_action(task_id, "resume", reason)


@app.post("/mission/tasks/{task_id}/cancel")
async def mission_cancel(task_id: str, request: Request, payload: dict | None = Body(default=None)):
    _authorize_http(request, f"/mission/tasks/{task_id}/cancel")
    reason = _reason_from_payload(payload, "cancelled by user")
    return _run_mission_action(task_id, "cancel", reason)


@app.post("/mission/approvals/{approval_id}/cancel")
async def mission_approval_cancel(
    approval_id: str, request: Request, payload: dict | None = Body(default=None)
):
    _authorize_http(request, f"/mission/approvals/{approval_id}/cancel")
    reason = _reason_from_payload(payload, "Cancelled by user")
    cancelled = mission_manager.cancel_approval(approval_id, reason)
    if not cancelled:
        raise HTTPException(
            status_code=404, detail="Pending approval not found or already resolved"
        )
    audit.record("approval_cancelled", approval_id=approval_id, reason=reason)
    return {"ok": True, "approvalId": approval_id, "stats": mission_manager.stats()}


@app.post("/mission/tasks/{task_id}/retry")
async def mission_retry_source(task_id: str, request: Request):
    _authorize_http(request, f"/mission/tasks/{task_id}/retry")
    source = mission_manager.get_task(task_id, include_events=False)
    if source is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    if mission_manager.is_active(task_id):
        raise HTTPException(
            status_code=409, detail="Mission is still active and cannot be retried yet."
        )
    _queue_mission_retry(task_id)
    audit.record("mission_retry_requested", task_id=task_id)
    return {"ok": True, "taskId": task_id, "queued": True}


def _memory_stats(entries: list[dict]) -> dict:
    counts = {"preference": 0, "fact": 0, "note": 0}
    for entry in entries:
        kind = entry.get("kind") or "note"
        counts[kind] = counts.get(kind, 0) + 1
    return {
        "total": len(entries),
        "preferences": counts.get("preference", 0),
        "facts": counts.get("fact", 0),
        "notes": counts.get("note", 0),
        "maxEntries": get_memory_store().max_entries,
        "enabled": bool(_settings.memory_enabled),
    }


@app.get("/memory")
async def memory_list(request: Request):
    _authorize_http(request, "/memory")
    entries = get_memory_store().snapshot()
    return {"entries": entries, "stats": _memory_stats(entries)}


@app.post("/memory")
async def memory_add(request: Request, payload: dict = Body(...)):
    _authorize_http(request, "/memory")
    text = str(payload.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Memory text must not be empty")
    if len(text) > MAX_TEXT_CHARS:
        raise HTTPException(
            status_code=400, detail=f"Memory text must be {MAX_TEXT_CHARS} characters or fewer"
        )
    kind = str(payload.get("kind") or "note").strip().lower()
    if kind not in VALID_KINDS:
        raise HTTPException(
            status_code=400, detail=f"Kind must be one of: {', '.join(VALID_KINDS)}"
        )
    try:
        entry, created = get_memory_store().add(text, normalize_kind(kind))
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit.record("memory_added", memory_id=entry.id, kind=entry.kind, created=created)
    entries = get_memory_store().snapshot()
    return {
        "entry": entry.to_dict(),
        "created": created,
        "entries": entries,
        "stats": _memory_stats(entries),
    }


@app.delete("/memory/{entry_id}")
async def memory_remove(entry_id: str, request: Request):
    _authorize_http(request, f"/memory/{entry_id}")
    store = get_memory_store()
    if store.get(entry_id) is None:
        raise HTTPException(status_code=404, detail="Memory entry not found")
    try:
        removed = store.remove(entry_id)
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Could not update memory file") from exc
    if removed is None:
        raise HTTPException(status_code=404, detail="Memory entry not found")
    audit.record("memory_deleted", memory_id=removed.id, kind=removed.kind)
    entries = store.snapshot()
    return {
        "removed": removed.to_dict(),
        "entries": entries,
        "stats": _memory_stats(entries),
    }


@app.post("/memory/clear")
async def memory_clear(request: Request, payload: dict | None = Body(default=None)):
    _authorize_http(request, "/memory/clear")
    if not (payload or {}).get("confirm"):
        raise HTTPException(status_code=400, detail="Confirmation is required to clear memory")
    try:
        cleared = get_memory_store().clear()
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Could not update memory file") from exc
    audit.record("memory_cleared", count=cleared)
    return {"cleared": cleared, "entries": [], "stats": _memory_stats([])}


def _sanitized_runtime_settings() -> dict:
    llm = _settings.llm
    return {
        "llm": {
            "host": llm.host,
            "model": llm.model,
            "numCtx": llm.num_ctx,
            "retries": llm.retries,
            "timeoutSeconds": llm.timeout_seconds,
            "providerOrder": list(llm.provider_order),
            "openrouterConfigured": bool(llm.openrouter_api_key),
            "openrouterBaseUrl": llm.openrouter_base_url,
            "openrouterModels": list(llm.openrouter_models),
        },
        "maxTextChars": _settings.max_text_chars,
        "maxAudioBytes": _settings.max_audio_bytes,
        "approvalTimeoutSeconds": _settings.approval_timeout_seconds,
        "toolTimeoutSeconds": _settings.tool_timeout_seconds,
        "toolRetries": _settings.tool_retries,
        "allowedOrigins": list(_settings.allowed_origins),
        "authRequired": bool(_settings.auth_token),
        "extensionAuthConfigured": bool(_settings.extension_token or _settings.auth_token),
        "memory": {
            "enabled": bool(_settings.memory_enabled),
            "maxEntries": _settings.memory_max_entries,
            "contextMaxChars": _settings.memory_context_max_chars,
        },
    }


def _configured_mcp_indicator(aliases: tuple[str, ...]) -> tuple[bool, str]:
    names = configured_mcp_server_names()
    for name in names:
        normalized = name.lower().replace("_", "-")
        if normalized in aliases:
            return True, f"Connected via CARVY_MCP_SERVERS server '{name}' (starts on demand)."
    return False, ""


def _integration_status() -> list[dict]:
    gmail_mcp, gmail_detail = _configured_mcp_indicator(
        ("gmail", "google-mail", "googlemail")
    )
    calendar_mcp, calendar_detail = _configured_mcp_indicator(
        ("google-calendar", "googlecalendar", "calendar")
    )
    linkedin_mcp, linkedin_detail = _configured_mcp_indicator(("linkedin",))
    return [
        {
            "id": "openrouter",
            "name": "OpenRouter LLM",
            "configured": bool(_settings.llm.openrouter_api_key),
            "detail": (
                f"{len(_settings.llm.openrouter_models)} free models configured "
                f"(order: {', '.join(_settings.llm.provider_order)})"
                if _settings.llm.openrouter_api_key
                else "OPENROUTER_API_KEY not configured"
            ),
        },
        {
            "id": "ollama",
            "name": "Ollama LLM",
            "configured": bool(_settings.llm.host),
            "detail": f"{_settings.llm.model} @ {_settings.llm.host}",
        },
        {
            "id": "notion",
            "name": "Notion",
            "configured": bool(os.getenv("NOTION_TOKEN", "").strip()),
            "detail": "Connected token available" if os.getenv("NOTION_TOKEN", "").strip() else "Token not configured",
        },
        {
            "id": "github",
            "name": "GitHub",
            "configured": bool(os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN", "").strip()),
            "detail": "Connected token available" if os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN", "").strip() else "Token not configured",
        },
        {
            "id": "gmail",
            "name": "Gmail",
            "configured": bool(gmail_mcp),
            "connected": bool(gmail_mcp),
            "detail": gmail_detail
            or "Not connected â€” add a Gmail MCP server to CARVY_MCP_SERVERS. Without it, Carvy can only use Gmail through browser automation in a signed-in Chrome session.",
        },
        {
            "id": "google_calendar",
            "name": "Google Calendar",
            "configured": bool(calendar_mcp),
            "connected": bool(calendar_mcp),
            "detail": calendar_detail
            or "Not connected â€” add a Google Calendar MCP server to CARVY_MCP_SERVERS. Without it, Carvy can only use Calendar through browser automation in a signed-in Chrome session.",
        },
        {
            "id": "linkedin",
            "name": "LinkedIn",
            "configured": bool(linkedin_mcp),
            "connected": bool(linkedin_mcp),
            "detail": linkedin_detail
            or "Not connected â€” add a LinkedIn MCP server to CARVY_MCP_SERVERS. Without it, Carvy can only interact through browser automation in a signed-in Chrome session.",
        },
        {
            "id": "tts",
            "name": "Voice TTS",
            "configured": bool(os.getenv("TTS_URL", "").strip()),
            "detail": "TTS endpoint configured" if os.getenv("TTS_URL", "").strip() else "Using default voice synthesis",
        },
    ]


@app.get("/system/overview")
async def system_overview(request: Request):
    _authorize_http(request, "/system/overview")
    memory_entries = get_memory_store().snapshot()
    try:
        personality = get_engine().describe()
    except Exception:
        personality = PersonalityConfig.from_env().to_dict()
    return {
        "service": "carvy-backend",
        "uptimeSeconds": round(time.time() - _started_at, 1),
        "serverTime": time.time(),
        "settings": _sanitized_runtime_settings(),
        "integrations": _integration_status(),
        "mission": mission_manager.stats(),
        "memory": _memory_stats(memory_entries),
        "personality": personality,
        "warnings": list(_settings.warnings),
        "auditLogPath": str(audit.audit_log_path().name),
    }


@app.get("/system/permissions")
async def system_permissions(request: Request):
    _authorize_http(request, "/system/permissions")
    return {"permissions": load_permissions()}


@app.put("/system/permissions")
async def system_update_permissions(request: Request, payload: dict = Body(...)):
    _authorize_http(request, "/system/permissions")
    incoming = payload.get("permissions") if isinstance(payload.get("permissions"), dict) else payload
    before = load_permissions()
    saved = save_permissions(incoming)
    if saved == before:
        changed = []
    else:
        changed = [key for key in saved if saved.get(key) != before.get(key)]
    audit.record("permissions_updated", changed=changed, source="system_control")
    return {"permissions": saved, "changed": changed}


def _require_automation_permission() -> dict:
    permissions = load_permissions()
    if permissions.get("computerControl") is not True:
        raise HTTPException(
            status_code=403,
            detail="Computer control and automation is turned off in Settings.",
        )
    if permissions.get("reminders") is not True:
        raise HTTPException(
            status_code=403,
            detail="Reminders and routines are turned off in Settings.",
        )
    return permissions


def _automation_timestamp(value) -> int:
    if value is None or isinstance(value, bool):
        raise ValueError("A reminder time is required.")
    if isinstance(value, (int, float)):
        number = float(value)
        timestamp = int(number if number > 10_000_000_000 else number * 1000)
        if timestamp <= 0:
            raise ValueError("A reminder time must be in the future.")
        return timestamp
    text = str(value).strip()
    if not text:
        raise ValueError("A reminder time is required.")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        number = float(text)
        return int(number if number > 10_000_000_000 else number * 1000)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        parsed = None
    if parsed is not None:
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()
        return int(parsed.timestamp() * 1000)
    parsed_when = automation.parse_when(text)
    if parsed_when is None:
        raise ValueError(f"Could not understand reminder time: {text!r}")
    return int(parsed_when["at"])


def _automation_recurrence(value) -> str | None:
    if value in (None, ""):
        return None
    recurrence = str(value).strip().lower()
    if recurrence not in {"none", "once", "daily", "weekdays"}:
        raise ValueError("Recurrence must be none, daily, or weekdays.")
    return "none" if recurrence == "once" else recurrence


def _routine_steps_from_payload(steps) -> list[dict]:
    if not isinstance(steps, list) or not steps:
        raise ValueError("A routine needs at least one step.")
    if len(steps) > automation.MAX_STEPS:
        raise ValueError(f"A routine can have at most {automation.MAX_STEPS} steps.")
    cleaned: list[dict] = []
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            raise ValueError(f"Step {index} must be an object.")
        tool = str(step.get("tool") or "").strip()
        if tool not in automation.ROUTINE_ALLOWED_TOOLS:
            raise ValueError(f"Step {index} uses unsupported tool {tool!r}.")
        arguments = step.get("arguments")
        if arguments is None:
            arguments = step.get("args")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise ValueError(f"Step {index} arguments must be an object.")
        cleaned.append({"tool": tool, "arguments": arguments})
    return cleaned


@app.get("/automation")
async def automation_overview(request: Request):
    _authorize_http(request, "/automation")
    permissions = load_permissions()
    return {
        "reminders": automation.list_reminders(),
        "routines": automation.list_routines(),
        "enabled": bool(
            permissions.get("computerControl") is True
            and permissions.get("reminders") is True
        ),
        "serverTime": int(time.time() * 1000),
    }


@app.post("/automation/reminders")
async def automation_create_reminder(request: Request, payload: dict = Body(...)):
    _authorize_http(request, "/automation/reminders")
    _require_automation_permission()
    try:
        timestamp = _automation_timestamp(payload.get("at") or payload.get("when"))
        recurrence = _automation_recurrence(payload.get("recurrence"))
        item = automation.create_reminder(
            str(payload.get("title") or ""),
            timestamp,
            kind=str(payload.get("kind") or "reminder"),
            recurrence=recurrence,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit.record("automation_reminder_created", id=item["id"], kind=item["kind"])
    return {"reminder": item}


@app.put("/automation/reminders/{reminder_id}")
async def automation_update_reminder(
    reminder_id: str, request: Request, payload: dict = Body(...)
):
    _authorize_http(request, "/automation/reminders")
    _require_automation_permission()
    patch: dict = {}
    try:
        if "title" in payload:
            patch["title"] = str(payload.get("title") or "")
        if "at" in payload or "when" in payload:
            patch["at"] = _automation_timestamp(
                payload.get("at") if "at" in payload else payload.get("when")
            )
        if "kind" in payload:
            patch["kind"] = str(payload.get("kind") or "reminder")
        if "recurrence" in payload:
            recurrence = _automation_recurrence(payload.get("recurrence"))
            patch["recurrence"] = recurrence or "none"
        if "enabled" in payload:
            if not isinstance(payload.get("enabled"), bool):
                raise ValueError("enabled must be true or false.")
            patch["enabled"] = payload["enabled"]
        item = automation.update_reminder(reminder_id, patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="Reminder not found.")
    audit.record("automation_reminder_updated", id=item["id"])
    return {"reminder": item}


@app.delete("/automation/reminders/{reminder_id}")
async def automation_delete_reminder(reminder_id: str, request: Request):
    _authorize_http(request, "/automation/reminders")
    _require_automation_permission()
    if not automation.delete_reminder(reminder_id):
        raise HTTPException(status_code=404, detail="Reminder not found.")
    audit.record("automation_reminder_deleted", id=reminder_id)
    return {"deleted": True, "id": reminder_id}


@app.post("/automation/reminders/{reminder_id}/snooze")
async def automation_snooze_reminder(
    reminder_id: str, request: Request, payload: dict | None = Body(default=None)
):
    _authorize_http(request, "/automation/reminders")
    _require_automation_permission()
    minutes = (payload or {}).get("minutes", 5)
    item = automation.snooze_reminder(reminder_id, minutes)
    if item is None:
        raise HTTPException(status_code=404, detail="Reminder not found.")
    audit.record("automation_reminder_snoozed", id=item["id"], minutes=minutes)
    return {"reminder": item}


@app.post("/automation/routines")
async def automation_create_routine(request: Request, payload: dict = Body(...)):
    _authorize_http(request, "/automation/routines")
    _require_automation_permission()
    try:
        item = automation.create_routine(
            str(payload.get("name") or ""),
            _routine_steps_from_payload(payload.get("steps")),
            description=str(payload.get("description") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit.record("automation_routine_created", id=item["id"], steps=len(item["steps"]))
    return {"routine": item}


@app.put("/automation/routines/{routine_id}")
async def automation_update_routine(
    routine_id: str, request: Request, payload: dict = Body(...)
):
    _authorize_http(request, "/automation/routines")
    _require_automation_permission()
    patch: dict = {}
    try:
        if "name" in payload:
            patch["name"] = str(payload.get("name") or "")
        if "description" in payload:
            patch["description"] = str(payload.get("description") or "")
        if "steps" in payload:
            patch["steps"] = _routine_steps_from_payload(payload.get("steps"))
        item = automation.update_routine(routine_id, patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="Routine not found.")
    audit.record("automation_routine_updated", id=item["id"])
    return {"routine": item}


@app.delete("/automation/routines/{routine_id}")
async def automation_delete_routine(routine_id: str, request: Request):
    _authorize_http(request, "/automation/routines")
    _require_automation_permission()
    if not automation.delete_routine(routine_id):
        raise HTTPException(status_code=404, detail="Routine not found.")
    audit.record("automation_routine_deleted", id=routine_id)
    return {"deleted": True, "id": routine_id}


@app.post("/automation/routines/{routine_id}/run")
async def automation_run_routine(
    routine_id: str, request: Request, payload: dict | None = Body(default=None)
):
    _authorize_http(request, "/automation/routines")
    permissions = _require_automation_permission()
    routine = automation.get_routine(routine_id)
    if routine is None:
        raise HTTPException(status_code=404, detail="Routine not found.")
    confirm = (payload or {}).get("confirm") is True
    try:
        result = await asyncio.to_thread(
            run_saved_routine,
            routine["name"],
            confirm,
            permissions=permissions,
        )
    except ComputerControlError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit.record(
        "automation_routine_run",
        id=routine["id"],
        ok=bool(result.get("ok")),
        completedSteps=result.get("completedSteps", 0),
        totalSteps=result.get("totalSteps", 0),
    )
    return result


@app.get("/system/audit")
async def system_audit(request: Request, limit: int = 100):
    _authorize_http(request, "/system/audit")
    bounded = max(1, min(int(limit), 500))
    path = audit.audit_log_path()
    entries: list[dict] = []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError:
        lines = []
    for line in reversed(lines[-bounded * 2 :]):
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except (ValueError, TypeError):
            continue
        if isinstance(item, dict):
            entries.append(item)
        if len(entries) >= bounded:
            break
    return {"entries": entries, "count": len(entries)}


@app.patch("/system/personality")
async def system_update_personality(request: Request, payload: dict = Body(...)):
    _authorize_http(request, "/system/personality")
    engine = get_engine()
    current = engine.describe()
    merged = {section: dict(values) for section, values in current.items()}
    allowed = {
        "identity": {"name", "role", "character", "creator", "user_name"},
        "communication": {"default_tone", "formality", "humor", "verbosity"},
        "behavior": {"greetings", "errors", "success", "technical_help", "serious_topics"},
        "voice": {"voice", "rate", "pitch", "volume", "min_chars"},
    }
    updated_sections: list[str] = []
    for section, keys in allowed.items():
        incoming = payload.get(section)
        if not isinstance(incoming, dict):
            continue
        changed = False
        for key in keys:
            if key in incoming and incoming[key] is not None:
                merged[section][key] = incoming[key]
                changed = True
        if changed:
            updated_sections.append(section)
    if not updated_sections:
        raise HTTPException(status_code=400, detail="No supported personality settings provided")
    try:
        config = PersonalityConfig.from_dict(merged)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid settings: {exc}") from exc
    engine.config = config
    audit.record("personality_updated", sections=updated_sections, source="system_control")
    return {"personality": engine.describe(), "updated": updated_sections}


async def _run_mission_execution(mission_id: str, objective: str) -> None:
    conversation = Conversation(
        build_system_prompt(), max_messages=_settings.history_max_messages
    )

    async def background_send(_payload: dict) -> None:
        return None

    def on_background_approval_request(request_id: str, payload: dict):
        mission_manager.approval_requested(
            mission_id,
            request_id,
            tool=payload.get("tool", ""),
            source=payload.get("source", "local"),
            summary=payload.get("summary", ""),
            arguments=payload.get("arguments") or {},
            expires_in=payload.get("expiresInSeconds")
            or _settings.approval_timeout_seconds,
            resolver=background_approval,
        )

    def on_background_approval_result(request_id: str, decision):
        mission_manager.approval_resolved(
            None,
            request_id,
            approved=decision.approved,
            reason=decision.reason,
        )

    background_approval = ApprovalManager(
        send=background_send,
        timeout_seconds=_settings.approval_timeout_seconds,
        on_request=on_background_approval_request,
        on_result=on_background_approval_result,
    )

    async def background_approval_callback(tool, arguments):
        result = await background_approval.as_callback(tool, arguments)
        audit.record(
            "tool_approval",
            tool=getattr(tool, "name", ""),
            source=getattr(tool, "source", ""),
            approved=result.approved,
            reason=result.reason,
        )
        return result

    current_task = asyncio.current_task()

    def stop_background_mission(_reason: str) -> None:
        if current_task is not None and not current_task.done():
            current_task.cancel()

    _register_mission_stop(mission_id, stop_background_mission)
    reset_computer_stop()
    try:
        reply = await asyncio.wait_for(
            ask_ollama_with_tools(
                objective,
                lambda _piece: None,
                conversation=conversation,
                approval_callback=background_approval_callback,
                mission_id=mission_id,
            ),
            timeout=LLM_TIMEOUT_SECONDS,
        )
        if not (reply or "").strip():
            mission_manager.fail_task(
                mission_id,
                "The AI model returned an empty response",
                category="empty_response",
                retryable=True,
            )
    except asyncio.CancelledError:
        try:
            current = mission_manager.get_task(mission_id, include_events=False)
            status = (current or {}).get("status")
            if status not in {"paused", "cancelled", "failed", "completed"}:
                mission_manager.cancel_task(
                    mission_id, "Stopped because mission execution was interrupted"
                )
        except Exception:
            pass
        raise
    except asyncio.TimeoutError:
        mission_manager.fail_task(
            mission_id,
            f"Mission timed out after {int(LLM_TIMEOUT_SECONDS)} seconds",
            category="timeout",
            retryable=True,
        )
    except LLMError as exc:
        mission_manager.fail_task(
            mission_id,
            str(exc),
            category="timeout" if isinstance(exc, LLMTimeoutError) else "provider_error",
            retryable=True,
        )
    except Exception:
        traceback.print_exc()
        mission_manager.fail_task(
            mission_id,
            "Backend error while running mission",
            category="backend_error",
            retryable=True,
        )
    finally:
        _unregister_mission_stop(mission_id, stop_background_mission)
        background_approval.cancel_all("mission execution finished")


async def _run_mission_retry(source_task_id: str) -> None:
    source = mission_manager.get_task(source_task_id, include_events=False)
    if source is None or mission_manager.is_active(source_task_id):
        return
    objective = source.get("objective") or ""
    if not objective.strip():
        return
    retry_task = mission_manager.create_task(
        objective,
        intent=source.get("intent") or "",
        source="retry",
        retry_of=source_task_id,
        metadata={"channel": "mission_control"},
    )
    mission_id = retry_task["id"]
    mission_manager.record_retry_requested(source_task_id, mission_id)
    await _run_mission_execution(mission_id, objective)


async def _run_mission_resume(task_id: str) -> None:
    task = mission_manager.get_task(task_id, include_events=False)
    if task is None or task.get("status") != "executing":
        return
    objective = (task.get("objective") or "").strip()
    if not objective:
        mission_manager.fail_task(
            task_id,
            "Mission has no objective to resume",
            category="validation",
            retryable=False,
        )
        return
    await _run_mission_execution(task_id, objective)


def _track_background_mission(task: asyncio.Task) -> None:
    _mission_retry_tasks.add(task)
    task.add_done_callback(_mission_retry_tasks.discard)


def _queue_mission_retry(source_task_id: str) -> None:
    _track_background_mission(asyncio.create_task(_run_mission_retry(source_task_id)))


def _queue_mission_resume(task_id: str) -> None:
    _track_background_mission(asyncio.create_task(_run_mission_resume(task_id)))


def _cancel_background_retries() -> None:
    for task in list(_mission_retry_tasks):
        if not task.done():
            task.cancel()


@app.websocket("/mission")
async def mission_endpoint(websocket: WebSocket):
    decision = _authorize_websocket(websocket, _settings.auth_token)
    if not decision.allowed:
        await _reject_websocket(websocket, "/mission")
        return
    await websocket.accept()
    subscription, queue = mission_manager.subscribe()
    send_lock = asyncio.Lock()

    async def send(payload: dict):
        async with send_lock:
            await websocket.send_json(payload)

    async def sender():
        while True:
            await send(await queue.get())

    async def receiver():
        while True:
            try:
                data = await websocket.receive_json()
            except WebSocketDisconnect:
                return
            except (ValueError, json.JSONDecodeError) as exc:
                await send(
                    {"type": "mission_error", "message": f"Invalid JSON payload: {exc}"}
                )
                continue
            if not isinstance(data, dict):
                await send(
                    {
                        "type": "mission_error",
                        "message": "Invalid message format: expected JSON object.",
                    }
                )
                continue
            msg_type = data.get("type")
            if msg_type == "ping":
                await send({"type": "pong", "time": time.time()})
            elif msg_type == "request_snapshot":
                await send(
                    {"type": "mission_snapshot", "data": mission_manager.snapshot()}
                )
            elif msg_type == "approval_decision":
                resolved = mission_manager.resolve_approval(
                    str(data.get("id") or ""), bool(data.get("approved"))
                )
                if not resolved:
                    await send(
                        {
                            "type": "mission_error",
                            "message": "Approval request is no longer active.",
                        }
                    )
            elif msg_type in {"pause_task", "resume_task", "cancel_task"}:
                action = msg_type.split("_", 1)[0]
                task_id = str(data.get("taskId") or data.get("id") or "")
                reason = str(data.get("reason") or "").strip()[:300] or f"{action} by user"
                try:
                    response = _run_mission_action(task_id, action, reason)
                    await send({"type": "mission_control_result", **response})
                except HTTPException as exc:
                    await send({"type": "mission_error", "message": str(exc.detail)})
            elif msg_type == "cancel_approval":
                approval_id = str(data.get("approvalId") or data.get("id") or "")
                reason = str(data.get("reason") or "").strip()[:300] or "Cancelled by user"
                if mission_manager.cancel_approval(approval_id, reason):
                    audit.record("approval_cancelled", approval_id=approval_id, reason=reason)
                    await send(
                        {
                            "type": "mission_control_result",
                            "ok": True,
                            "action": "cancel_approval",
                            "approvalId": approval_id,
                            "stats": mission_manager.stats(),
                            "agents": mission_manager.agents(),
                        }
                    )
                else:
                    await send(
                        {
                            "type": "mission_error",
                            "message": "Pending approval not found or already resolved.",
                        }
                    )
            elif msg_type == "retry_task":
                source_id = str(data.get("taskId") or data.get("id") or "")
                source = mission_manager.get_task(source_id, include_events=False)
                if source is None:
                    await send(
                        {"type": "mission_error", "message": "Mission not found."}
                    )
                elif mission_manager.is_active(source_id):
                    await send(
                        {
                            "type": "mission_error",
                            "message": "Mission is still active and cannot be retried yet.",
                        }
                    )
                else:
                    _queue_mission_retry(source_id)
                    await send({"type": "mission_retry_queued", "taskId": source_id})
            else:
                await send(
                    {
                        "type": "mission_error",
                        "message": f"Unknown mission message type: {msg_type}",
                    }
                )

    sender_task = asyncio.create_task(sender())
    try:
        await send({"type": "mission_snapshot", "data": mission_manager.snapshot()})
        await receiver()
    except WebSocketDisconnect:
        pass
    except asyncio.CancelledError:
        raise
    finally:
        sender_task.cancel()
        try:
            await sender_task
        except (asyncio.CancelledError, WebSocketDisconnect):
            pass
        mission_manager.unsubscribe(subscription)


class _StreamingSpeech:
    """Speak reply chunks while the reply is still being generated.

    Text is chopped into sentence/clause chunks as tokens arrive, each chunk is
    synthesized in order, and the chunk's text is sent together with its audio
    so the frontend can reveal text exactly when that voice segment starts.
    """

    _BOUNDARY_RE = re.compile(r"(?:[.!?]+[\"\')\]]*|[;:])\s+|\n+")
    _MAX_CHUNK_CHARS = 280

    def __init__(self, send, user_prompt: str = ""):
        self._send = send
        self._queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._buffer = ""
        self._pending = ""
        self._spoken_text = ""
        self._user_prompt = user_prompt or ""
        self._cancelled = False
        self._finished = False
        self.sent_audio = False
        voice = get_engine().config.voice
        self._min_chars = max(20, min(int(voice.min_chars or 60), 160))
        self._task = asyncio.create_task(self._worker())

    def _chunk_metadata(self, text: str) -> dict | None:
        if not self._user_prompt:
            return None
        self._spoken_text += text
        return emotion_metadata(
            self._user_prompt,
            self._spoken_text,
            activity=Activity.SPEAKING.value,
        )

    def _preview_metadata(self, text: str) -> dict | None:
        if not self._user_prompt:
            return None
        return emotion_metadata(
            self._user_prompt,
            self._spoken_text + text,
            activity=Activity.SPEAKING.value,
        )

    def feed(self, piece: str) -> None:
        if self._cancelled or self._finished or not piece:
            return
        self._buffer += piece
        self._drain(final=False)

    def _drain(self, *, final: bool) -> None:
        text = self._buffer
        start = 0
        for match in self._BOUNDARY_RE.finditer(text):
            self._pending += text[start : match.end()]
            start = match.end()
            self._flush_pending(final=False)
        self._buffer = text[start:]
        if final:
            self._pending += self._buffer
            self._buffer = ""
            self._flush_pending(final=True)

    def _flush_pending(self, *, final: bool) -> None:
        if not self._pending:
            return
        while len(self._pending) > self._MAX_CHUNK_CHARS:
            cut = self._pending.rfind(" ", 0, self._MAX_CHUNK_CHARS + 1)
            if cut <= 0:
                cut = self._MAX_CHUNK_CHARS
            chunk, self._pending = self._pending[:cut], self._pending[cut:]
            if chunk:
                self._queue.put_nowait(chunk)
        if final or len(self._pending.strip()) >= self._min_chars:
            chunk, self._pending = self._pending, ""
            if chunk:
                self._queue.put_nowait(chunk)

    async def finish(self) -> None:
        if self._cancelled or self._finished:
            return
        self._finished = True
        self._drain(final=True)
        self._queue.put_nowait(None)
        try:
            await self._task
        except asyncio.CancelledError:
            pass

    async def cancel(self) -> None:
        self._cancelled = True
        self._finished = True
        self._buffer = ""
        self._pending = ""
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
        self._queue.put_nowait(None)
        if not self._task.done():
            self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass

    async def _worker(self) -> None:
        while True:
            text = await self._queue.get()
            if text is None or self._cancelled:
                return
            path: str | None = None
            try:
                preview = self._preview_metadata(text) or {}
                style_token = set_speech_style(
                    preview.get("emotion"), preview.get("intensity")
                )
                try:
                    path = await asyncio.wait_for(
                        generate_speech(text), timeout=TTS_TIMEOUT_SECONDS
                    )
                except asyncio.CancelledError:
                    raise
                except asyncio.TimeoutError:
                    print(
                        "TTS timed out after "
                        f"{TTS_TIMEOUT_SECONDS:.1f}s; sending text only."
                    )
                    path = None
                except Exception:
                    traceback.print_exc()
                    path = None
                finally:
                    reset_speech_style(style_token)
                if self._cancelled:
                    continue
                if path and os.path.exists(path):
                    try:
                        with open(path, "rb") as f:
                            audio_b64 = base64.b64encode(f.read()).decode("utf-8")
                    except OSError:
                        traceback.print_exc()
                        audio_b64 = None
                    if audio_b64 and not self._cancelled:
                        self.sent_audio = True
                        metadata = self._chunk_metadata(text)
                        await self._send(
                            events.audio(audio_b64, text=text, metadata=metadata)
                        )
                        continue
                # Text must still appear when synthesis fails.
                metadata = self._chunk_metadata(text)
                await self._send(events.token(text, metadata=metadata))
            except asyncio.CancelledError:
                raise
            finally:
                if path:
                    try:
                        os.unlink(path)
                    except OSError:
                        pass


def transcribe_audio_bytes(audio_bytes: bytes, suffix: str = ".webm") -> str:
    if not audio_bytes or len(audio_bytes) < 128:
        return ""
    if suffix == ".wav":
        if audio_bytes[:4] != b"RIFF" or audio_bytes[8:12] != b"WAVE":
            print(f"[voice] Ignoring invalid WAV upload ({len(audio_bytes)} bytes)")
            return ""
    elif suffix == ".webm" and not audio_bytes.startswith(b"\x1a\x45\xdf\xa3"):
        print(f"[voice] Ignoring invalid WebM upload ({len(audio_bytes)} bytes)")
        return ""

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(audio_bytes)
        temp_path = f.name

    try:
        segments, _ = get_whisper().transcribe(temp_path, language="en")
        text = " ".join(seg.text for seg in segments).strip()
        if not text:
            print(f"[voice] Empty transcription for {suffix} audio ({len(audio_bytes)} bytes)")
        return text
    except Exception as exc:
        print(f"[voice] Could not transcribe {suffix} audio ({len(audio_bytes)} bytes): {exc}")
        return ""
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass


@app.websocket("/extension")
async def extension_endpoint(websocket: WebSocket):
    auth_token = _settings.extension_token or _settings.auth_token
    decision = _authorize_websocket(
        websocket, auth_token, allow_extension_origins=True
    )
    if not decision.allowed:
        await _reject_websocket(websocket, "/extension")
        return
    await websocket.accept()
    await extension_manager.handle_connection(websocket)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    decision = _authorize_websocket(websocket, _settings.auth_token)
    if not decision.allowed:
        await _reject_websocket(websocket, "/ws")
        return
    await websocket.accept()
    loop = asyncio.get_running_loop()
    session = SessionState(
        conversation=Conversation(
            build_system_prompt(), max_messages=_settings.history_max_messages
        )
    )
    client_id = normalize_client_id(websocket.query_params.get("client_id"))
    restored_messages = load_client_messages(client_id) if client_id else []
    if restored_messages:
        session.conversation.restore(restored_messages)

    # Serialize sends because the receive loop (approval decisions) and the
    # request loop (tokens/status) can write at the same time.
    send_lock = asyncio.Lock()

    async def send(payload: dict):
        async with send_lock:
            await websocket.send_json(payload)

    async def forward_automation_event(payload: dict):
        await send(payload)

    automation.register_broadcaster(forward_automation_event)

    def visual_error(message: str) -> dict:
        return events.error(
            message,
            metadata=emotion_metadata(
                outcome="error",
                activity=Activity.ERROR.value,
                message=message,
                speech_text="",
            ),
        )

    def persist_history() -> None:
        if not client_id:
            return
        try:
            save_client_messages(client_id, session.conversation.export())
        except Exception:
            traceback.print_exc()

    active_mission = {"id": None}
    active_turn = {
        "task": None,
        "speech": None,
        "stop_reason": None,
    }
    stop_generation = {"value": 0}

    def cancel_active_turn(reason: str) -> bool:
        active_turn["stop_reason"] = reason
        task = active_turn.get("task")
        if task is not None and not task.done():
            task.cancel()
            return True
        return False

    def on_approval_request(request_id: str, payload: dict):
        mission_manager.approval_requested(
            active_mission["id"],
            request_id,
            tool=payload.get("tool", ""),
            source=payload.get("source", "local"),
            summary=payload.get("summary", ""),
            arguments=payload.get("arguments") or {},
            expires_in=payload.get("expiresInSeconds")
            or _settings.approval_timeout_seconds,
            resolver=approval_manager,
        )

    def on_approval_result(request_id: str, decision):
        mission_manager.approval_resolved(
            None,
            request_id,
            approved=decision.approved,
            reason=decision.reason,
        )

    approval_manager = ApprovalManager(
        send=send,
        timeout_seconds=_settings.approval_timeout_seconds,
        on_request=on_approval_request,
        on_result=on_approval_result,
    )

    async def approval_callback(tool, arguments):
        result = await approval_manager.as_callback(tool, arguments)
        audit.record(
            "tool_approval",
            tool=getattr(tool, "name", ""),
            source=getattr(tool, "source", ""),
            approved=result.approved,
            reason=result.reason,
        )
        return result

    # Send saved permissions on connect
    await send(events.settings(load_permissions()))
    await send(events.extension_status(extension_manager.connected))
    if client_id:
        await send(events.history(session.conversation.export()))

    incoming: asyncio.Queue = asyncio.Queue()

    async def receiver():
        """Read continuously so approval decisions can arrive mid-turn."""
        try:
            while True:
                try:
                    data = await websocket.receive_json()
                except WebSocketDisconnect:
                    request_computer_stop()
                    cancel_active_turn("client disconnected")
                    _cancel_background_retries()
                    approval_manager.cancel_all("client disconnected")
                    await incoming.put(None)
                    return
                except (ValueError, json.JSONDecodeError) as exc:
                    await send(visual_error(f"Invalid JSON payload: {exc}"))
                    await send(events.status(events.STATUS_IDLE))
                    continue

                if not isinstance(data, dict):
                    await send(
                        visual_error(
                            "Invalid message format: expected JSON object."
                        )
                    )
                    await send(events.status(events.STATUS_IDLE))
                    continue

                if data.get("type") == events.CLIENT_APPROVAL:
                    approval_manager.resolve(
                        str(data.get("id") or ""), bool(data.get("approved"))
                    )
                    continue

                if data.get("type") == events.CLIENT_COMPUTER_STOP:
                    request_computer_stop()
                    audit.record("computer_stop", source="client")
                    await send(
                        events.computer_cursor({"visible": False, "stopped": True})
                    )
                    continue

                if data.get("type") == events.CLIENT_STOP:
                    stop_generation["value"] += 1
                    request_computer_stop()
                    cancel_active_turn("stopped by user")
                    _cancel_background_retries()
                    approval_manager.cancel_all("stopped by user")
                    speech = active_turn.get("speech")
                    if speech is not None:
                        try:
                            await speech.cancel()
                        except Exception:
                            pass
                    audit.record("turn_stopped", source="client")
                    try:
                        await send(events.status(events.STATUS_IDLE))
                    except Exception:
                        pass
                    continue

                await incoming.put(data)
        except asyncio.CancelledError:
            raise
        except Exception:
            traceback.print_exc()
            approval_manager.cancel_all("receiver failed")
            await incoming.put(None)

    receiver_task = asyncio.create_task(receiver())

    try:
        while True:
            data = await incoming.get()
            if data is None:
                break

            msg_type = data.get("type")

            if msg_type == events.CLIENT_SETTINGS:
                saved = save_permissions(data.get("permissions") or {})
                audit.record(
                    "permissions_updated",
                    contextEnabled=saved["contextEnabled"],
                    readVisibleText=saved["readVisibleText"],
                    browserControl=saved["browserControl"],
                    apps=saved["apps"],
                    customAppCount=len(saved["customApps"]),
                )
                await send(events.settings(saved))
                continue

            if msg_type in (events.CLIENT_CLEAR, "clear_history"):
                session.clear()
                if client_id:
                    clear_client_messages(client_id)
                await send(events.history_cleared())
                await send(events.status(events.STATUS_IDLE))
                continue

            if msg_type == events.CLIENT_PREVIEW_CONTEXT:
                ctx = await asyncio.to_thread(get_active_context)
                await send(events.context_preview(ctx))
                continue

            prompt = ""
            retry_of = None
            mission_source = "chat"

            if msg_type == events.CLIENT_MISSION_RETRY:
                source_id = str(data.get("taskId") or data.get("id") or "")
                previous = mission_manager.get_task(source_id, include_events=False)
                if previous is None:
                    await send(visual_error("Mission not found."))
                    await send(events.status(events.STATUS_IDLE))
                    continue
                if mission_manager.is_active(source_id):
                    await send(
                        visual_error(
                            "That mission is still active and cannot be retried yet."
                        )
                    )
                    await send(events.status(events.STATUS_IDLE))
                    continue
                prompt = (previous.get("objective") or "").strip()
                retry_of = source_id
                mission_source = "retry"
            elif msg_type == events.CLIENT_TEXT:
                prompt = (data.get("text") or "").strip()
                if len(prompt) > _settings.max_text_chars:
                    await send(
                        visual_error(
                            f"Message is too long (limit {_settings.max_text_chars} characters)."
                        )
                    )
                    await send(events.status(events.STATUS_IDLE))
                    continue
            elif msg_type == events.CLIENT_AUDIO:
                mission_source = "voice"
                audio_stop_generation = stop_generation["value"]
                b64 = data.get("data") or ""
                mime = data.get("mimeType") or "audio/webm"
                suffix = ".wav" if "wav" in mime else ".webm"
                fallback_transcript = str(data.get("transcript") or "").strip()
                if len(fallback_transcript) > _settings.max_text_chars:
                    fallback_transcript = fallback_transcript[: _settings.max_text_chars]
                if b64:
                    # Reject oversized payloads before decoding them.
                    if len(b64) > (_settings.max_audio_bytes * 4 // 3) + 8:
                        await send(
                            visual_error("Audio clip is too large.")
                        )
                        await send(events.status(events.STATUS_IDLE))
                        continue
                    try:
                        audio_bytes = base64.b64decode(b64, validate=True)
                        if len(audio_bytes) > _settings.max_audio_bytes:
                            await send(
                                visual_error("Audio clip is too large.")
                            )
                            await send(events.status(events.STATUS_IDLE))
                            continue
                        prompt = await asyncio.to_thread(
                            transcribe_audio_bytes, audio_bytes, suffix
                        )
                    except Exception:
                        traceback.print_exc()
                        prompt = ""
                    if not prompt:
                        prompt = fallback_transcript
                    if stop_generation["value"] != audio_stop_generation:
                        await send(events.status(events.STATUS_IDLE))
                        continue
                    if prompt:
                        await send(events.transcript(prompt))

            if not prompt:
                await send(
                    visual_error("I didn't catch that. Please try again.")
                )
                await send(events.status(events.STATUS_IDLE))
                continue

            mission = mission_manager.create_task(
                prompt,
                source=mission_source,
                retry_of=retry_of,
                metadata={
                    "channel": "text"
                    if msg_type == events.CLIENT_TEXT
                    else ("voice" if msg_type == events.CLIENT_AUDIO else "retry")
                },
            )
            mission_id = mission["id"]
            if retry_of:
                mission_manager.record_retry_requested(retry_of, mission_id)
            active_mission["id"] = mission_id
            active_turn["task"] = None
            active_turn["speech"] = None
            active_turn["stop_reason"] = None

            def stop_turn_for_mission(reason: str) -> None:
                cancel_active_turn(reason)

            _register_mission_stop(mission_id, stop_turn_for_mission)
            reset_computer_stop()
            await send(
                events.status(
                    events.STATUS_THINKING,
                    metadata=emotion_metadata(
                        prompt,
                        "",
                        emotion="thinking",
                        activity=Activity.THINKING.value,
                        message="Thinking...",
                        speech_text="",
                    ),
                )
            )

            async def on_computer_event(payload: dict):
                await send(events.computer_cursor(payload))

            speech: _StreamingSpeech | None = None
            try:
                # Read permitted desktop application context from saved Settings.
                active_ctx = await asyncio.to_thread(
                    get_active_context, None, prompt
                )
                print(
                    f"[Context] permitted={active_ctx.get('permitted')} "
                    f"app={active_ctx.get('app')} "
                    f"file={active_ctx.get('activeFile') or active_ctx.get('title')}"
                )
                desktop_context = format_context_for_prompt(active_ctx)
                if active_turn.get("stop_reason"):
                    raise asyncio.CancelledError()

                speech = _StreamingSpeech(send, prompt)
                active_turn["speech"] = speech
                token_queue: asyncio.Queue[str | None] = asyncio.Queue()

                def on_text(piece: str):
                    if active_turn.get("stop_reason"):
                        return
                    loop.call_soon_threadsafe(token_queue.put_nowait, piece)

                async def forward_tokens():
                    while True:
                        piece = await token_queue.get()
                        if piece is None:
                            break
                        if active_turn.get("stop_reason"):
                            continue
                        speech.feed(piece)

                forward_task = asyncio.create_task(forward_tokens())
                request_task = asyncio.create_task(
                    asyncio.wait_for(
                        ask_ollama_with_tools(
                            prompt,
                            on_text,
                            desktop_context=desktop_context,
                            conversation=session.conversation,
                            approval_callback=approval_callback,
                            computer_event_callback=on_computer_event,
                            mission_id=mission_id,
                        ),
                        timeout=LLM_TIMEOUT_SECONDS,
                    )
                )
                active_turn["task"] = request_task
                try:
                    reply = await request_task
                finally:
                    active_turn["task"] = None
                    if not request_task.done():
                        request_task.cancel()
                    # on_text() schedules its queue puts with
                    # loop.call_soon_threadsafe; queue the sentinel the same way
                    # so it always runs *after* the final token. Putting it
                    # directly here can enqueue None first and drop the reply.
                    loop.call_soon_threadsafe(token_queue.put_nowait, None)
                    try:
                        await forward_task
                    except asyncio.CancelledError:
                        forward_task.cancel()
                        raise
                    active_mission["id"] = None

                if not (reply or "").strip():
                    await speech.cancel()
                    mission_manager.fail_task(
                        mission_id,
                        "The AI model returned an empty response",
                        category="empty_response",
                        retryable=True,
                    )
                    await send(
                        visual_error(
                    "The AI model returned an empty response. "
                    "Please check your configured AI providers and endpoints."
                        )
                    )
                    await send(events.status(events.STATUS_IDLE))
                    continue

                persist_history()
                mission_manager.complete_task(mission_id, summary=reply[:500])

                await speech.finish()
                if active_turn.get("stop_reason"):
                    raise asyncio.CancelledError()
                final_metadata = emotion_metadata(
                    prompt,
                    reply,
                    activity=(
                        Activity.SPEAKING.value
                        if speech.sent_audio
                        else Activity.IDLE.value
                    ),
                )
                await send(events.done(reply, metadata=final_metadata))
                if not speech.sent_audio:
                    await send(events.status(events.STATUS_IDLE))
            except asyncio.CancelledError:
                if speech is not None:
                    await speech.cancel()
                session.conversation.remove_last("user")
                active_mission["id"] = None
                request_computer_stop()
                reason = active_turn.get("stop_reason") or "stopped"
                try:
                    current = mission_manager.get_task(
                        mission_id, include_events=False
                    )
                    status = (current or {}).get("status")
                    if status not in {
                        "paused",
                        "cancelled",
                        "failed",
                        "completed",
                    }:
                        mission_manager.cancel_task(mission_id, reason)
                except Exception:
                    pass
                if reason != "client disconnected":
                    try:
                        await send(events.status(events.STATUS_IDLE))
                    except Exception:
                        pass
            except asyncio.TimeoutError:
                if speech is not None:
                    await speech.cancel()
                # The request was cancelled mid-flight; forget its unanswered
                # user turn so the next message starts from a clean state.
                session.conversation.remove_last("user")
                active_mission["id"] = None
                mission_manager.fail_task(
                    mission_id,
                    f"The AI endpoint did not respond within {int(LLM_TIMEOUT_SECONDS)} seconds",
                    category="timeout",
                    retryable=True,
                )
                await send(
                    visual_error(
                        "The AI endpoint did not respond within "
                        f"{int(LLM_TIMEOUT_SECONDS)} seconds. Please check the model server."
                    )
                )
                await send(events.status(events.STATUS_IDLE))
            except LLMError as exc:
                if speech is not None:
                    await speech.cancel()
                session.conversation.remove_last("user")
                active_mission["id"] = None
                mission_manager.fail_task(
                    mission_id,
                    str(exc),
                    category="timeout" if isinstance(exc, LLMTimeoutError) else "provider_error",
                    retryable=True,
                )
                await send(visual_error(str(exc)))
                await send(events.status(events.STATUS_IDLE))
            except Exception:
                traceback.print_exc()
                if speech is not None:
                    await speech.cancel()
                active_mission["id"] = None
                mission_manager.fail_task(
                    mission_id,
                    "Backend error while processing the mission",
                    category="backend_error",
                    retryable=True,
                )
                await send(
                    visual_error("Backend error. Please check the backend logs.")
                )
                await send(events.status(events.STATUS_IDLE))
            finally:
                _unregister_mission_stop(mission_id, stop_turn_for_mission)
                active_turn["task"] = None
                active_turn["speech"] = None
                active_turn["stop_reason"] = None

    except WebSocketDisconnect:
        pass
    finally:
        automation.unregister_broadcaster(forward_automation_event)
        request_computer_stop()
        cancel_active_turn("connection closed")
        _cancel_background_retries()
        persist_history()
        if active_mission["id"]:
            _active_mission_stops.pop(active_mission["id"], None)
            mission_manager.fail_task(
                active_mission["id"],
                "Connection closed before mission completed",
                category="disconnected",
                retryable=True,
            )
        approval_manager.cancel_all("connection closed")
        receiver_task.cancel()
        try:
            await receiver_task
        except (asyncio.CancelledError, WebSocketDisconnect):
            pass
