"""Persistent reminders, alarms, and routines for Carvy."""

from __future__ import annotations

import asyncio
import calendar
import json
import os
import re
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable

AUTOMATION_FILE = Path(__file__).resolve().parents[2] / "data" / "automation.json"
MAX_REMINDERS = 200
MAX_ROUTINES = 100
MAX_STEPS = 30
MAX_TITLE = 160
MAX_ROUTINE_NAME = 80
MAX_STEP_ARG_CHARS = 4000

ROUTINE_ALLOWED_TOOLS = {
    "computer_set_volume",
    "computer_media_control",
    "computer_set_brightness",
    "computer_set_night_light",
    "computer_set_dark_mode",
    "computer_open_app",
    "computer_close_app",
    "computer_focus_window",
    "computer_lock",
    "computer_power",
    "computer_screenshot",
    "computer_file_read",
    "computer_file_write",
    "computer_schedule_reminder",
}

ROUTINE_DANGEROUS_TOOLS = {
    "computer_lock",
    "computer_power",
    "computer_file_write",
}

_lock = threading.RLock()
_broadcasters: list[Callable[[dict[str, Any]], Any]] = []


def _empty_data() -> dict[str, Any]:
    return {"reminders": [], "routines": []}


def _path() -> Path:
    return Path(AUTOMATION_FILE)


def _clean_text(value: Any, limit: int, default: str = "") -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return (text or default)[:limit]


def _clean_recurrence(value: Any, default: str = "none") -> str:
    text = str(value or default).strip().lower()
    if text in {"none", "once", "daily", "weekdays"}:
        return "none" if text == "once" else text
    return default


def _clean_kind(value: Any) -> str:
    return "alarm" if str(value or "").strip().lower() == "alarm" else "reminder"


def _clean_timestamp(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    return number if number > 10_000_000_000 else number * 1000


def _normalize_reminder(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    at = _clean_timestamp(raw.get("at"))
    if at is None:
        return None
    item_id = _clean_text(raw.get("id"), 64) or uuid.uuid4().hex[:12]
    kind = _clean_kind(raw.get("kind"))
    recurrence = _clean_recurrence(
        raw.get("recurrence"), "daily" if kind == "alarm" else "none"
    )
    return {
        "id": item_id,
        "title": _clean_text(
            raw.get("title"), MAX_TITLE, "Wake up" if kind == "alarm" else "Reminder"
        ),
        "at": at,
        "kind": kind,
        "recurrence": recurrence,
        "enabled": raw.get("enabled") is not False,
        "createdAt": _clean_timestamp(raw.get("createdAt")) or int(time.time() * 1000),
        "lastTriggeredAt": _clean_timestamp(raw.get("lastTriggeredAt")),
    }


def _clean_step(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    tool = str(raw.get("tool") or raw.get("name") or "").strip()
    if tool not in ROUTINE_ALLOWED_TOOLS:
        return None
    arguments = raw.get("arguments")
    if arguments is None:
        arguments = raw.get("args")
    if not isinstance(arguments, dict):
        arguments = {}
    cleaned_args: dict[str, Any] = {}
    for key, value in arguments.items():
        key_text = str(key)[:80]
        if isinstance(value, str):
            if len(value) > MAX_STEP_ARG_CHARS:
                value = value[:MAX_STEP_ARG_CHARS]
        elif isinstance(value, (list, dict)):
            serialized = json.dumps(value, ensure_ascii=False, default=str)
            if len(serialized) > MAX_STEP_ARG_CHARS:
                return None
            value = json.loads(serialized)
        elif not isinstance(value, (bool, int, float)) and value is not None:
            value = str(value)[:MAX_STEP_ARG_CHARS]
        cleaned_args[key_text] = value
    return {"tool": tool, "arguments": cleaned_args}


def _clean_steps(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    steps: list[dict[str, Any]] = []
    for entry in raw[:MAX_STEPS]:
        step = _clean_step(entry)
        if step is not None:
            steps.append(step)
    return steps


def _normalize_routine(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    name = _clean_text(raw.get("name"), MAX_ROUTINE_NAME)
    if not name:
        return None
    now = int(time.time() * 1000)
    return {
        "id": _clean_text(raw.get("id"), 64) or uuid.uuid4().hex[:12],
        "name": name,
        "description": _clean_text(raw.get("description"), 500),
        "steps": _clean_steps(raw.get("steps")),
        "createdAt": _clean_timestamp(raw.get("createdAt")) or now,
        "updatedAt": _clean_timestamp(raw.get("updatedAt")) or now,
        "lastRunAt": _clean_timestamp(raw.get("lastRunAt")),
        "lastRunStatus": _clean_text(raw.get("lastRunStatus"), 40),
        "lastRunSummary": _clean_text(raw.get("lastRunSummary"), 500),
    }


def _load_unlocked() -> dict[str, Any]:
    path = _path()
    if not path.exists():
        return _empty_data()
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return _empty_data()
    if not isinstance(raw, dict):
        return _empty_data()
    reminders = [
        item
        for item in (_normalize_reminder(entry) for entry in raw.get("reminders") or [])
        if item is not None
    ][:MAX_REMINDERS]
    routines = [
        item
        for item in (_normalize_routine(entry) for entry in raw.get("routines") or [])
        if item is not None
    ][:MAX_ROUTINES]
    return {"reminders": reminders, "routines": routines}


def _save_unlocked(data: dict[str, Any]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        suffix=".tmp",
        dir=str(path.parent),
        delete=False,
    )
    try:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
        temp_name = handle.name
    finally:
        handle.close()
    os.replace(temp_name, path)


def list_reminders() -> list[dict[str, Any]]:
    with _lock:
        return [dict(item) for item in _load_unlocked()["reminders"]]


def get_reminder(reminder_id: str) -> dict[str, Any] | None:
    with _lock:
        for item in _load_unlocked()["reminders"]:
            if item["id"] == str(reminder_id):
                return dict(item)
    return None


def create_reminder(
    title: str,
    at: int | float,
    *,
    kind: str = "reminder",
    recurrence: str | None = None,
    enabled: bool = True,
) -> dict[str, Any]:
    timestamp = _clean_timestamp(at)
    if timestamp is None:
        raise ValueError("A valid reminder time is required.")
    clean_kind = _clean_kind(kind)
    item = _normalize_reminder(
        {
            "id": uuid.uuid4().hex[:12],
            "title": title,
            "at": timestamp,
            "kind": clean_kind,
            "recurrence": recurrence
            if recurrence is not None
            else ("daily" if clean_kind == "alarm" else "none"),
            "enabled": enabled,
            "createdAt": int(time.time() * 1000),
        }
    )
    assert item is not None
    with _lock:
        data = _load_unlocked()
        if len(data["reminders"]) >= MAX_REMINDERS:
            raise ValueError("Reminder limit reached.")
        data["reminders"].append(item)
        _save_unlocked(data)
    return dict(item)


def update_reminder(reminder_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(patch, dict):
        raise ValueError("Invalid reminder update.")
    with _lock:
        data = _load_unlocked()
        for index, current in enumerate(data["reminders"]):
            if current["id"] != str(reminder_id):
                continue
            updated = dict(current)
            if "title" in patch:
                updated["title"] = _clean_text(patch.get("title"), MAX_TITLE, current["title"])
            if "at" in patch:
                at = _clean_timestamp(patch.get("at"))
                if at is None:
                    raise ValueError("A valid reminder time is required.")
                updated["at"] = at
            if "kind" in patch:
                updated["kind"] = _clean_kind(patch.get("kind"))
            if "recurrence" in patch:
                updated["recurrence"] = _clean_recurrence(
                    patch.get("recurrence"), current["recurrence"]
                )
            if "enabled" in patch:
                updated["enabled"] = patch.get("enabled") is not False
            normalized = _normalize_reminder(updated)
            if normalized is None:
                raise ValueError("Invalid reminder.")
            data["reminders"][index] = normalized
            _save_unlocked(data)
            return dict(normalized)
    return None


def delete_reminder(reminder_id: str) -> bool:
    with _lock:
        data = _load_unlocked()
        before = len(data["reminders"])
        data["reminders"] = [
            item for item in data["reminders"] if item["id"] != str(reminder_id)
        ]
        if len(data["reminders"]) == before:
            return False
        _save_unlocked(data)
        return True


def snooze_reminder(reminder_id: str, minutes: int = 5) -> dict[str, Any] | None:
    try:
        delay_minutes = max(1, min(int(minutes), 240))
    except (TypeError, ValueError):
        delay_minutes = 5
    target = int(time.time() * 1000) + delay_minutes * 60_000
    return update_reminder(reminder_id, {"at": target, "enabled": True})


def next_occurrence(at_ms: int, recurrence: str, after_ms: int) -> int:
    if recurrence not in {"daily", "weekdays"}:
        return at_ms
    if at_ms > after_ms:
        return at_ms
    base = datetime.fromtimestamp(at_ms / 1000.0)
    current = datetime.fromtimestamp(after_ms / 1000.0)
    candidate = base
    while candidate <= current:
        candidate += timedelta(days=1)
        while recurrence == "weekdays" and candidate.weekday() >= 5:
            candidate += timedelta(days=1)
    return int(candidate.timestamp() * 1000)


def process_due(now_ms: int | None = None) -> list[dict[str, Any]]:
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    due: list[dict[str, Any]] = []
    with _lock:
        data = _load_unlocked()
        changed = False
        for item in data["reminders"]:
            if not item.get("enabled") or int(item.get("at", 0)) > now:
                continue
            event = dict(item)
            event["triggeredAt"] = now
            due.append(event)
            item["lastTriggeredAt"] = now
            if item["recurrence"] == "none":
                item["enabled"] = False
            else:
                item["at"] = next_occurrence(item["at"], item["recurrence"], now)
            changed = True
        if changed:
            _save_unlocked(data)
    return due


def list_routines() -> list[dict[str, Any]]:
    with _lock:
        return [dict(item) for item in _load_unlocked()["routines"]]


def get_routine(identifier: str) -> dict[str, Any] | None:
    key = str(identifier or "").strip().lower()
    if not key:
        return None
    with _lock:
        for item in _load_unlocked()["routines"]:
            if item["id"].lower() == key or item["name"].lower() == key:
                return dict(item)
    return None


def create_routine(
    name: str,
    steps: list[dict[str, Any]],
    *,
    description: str = "",
) -> dict[str, Any]:
    clean_name = _clean_text(name, MAX_ROUTINE_NAME)
    if not clean_name:
        raise ValueError("A routine name is required.")
    clean_steps = _clean_steps(steps)
    if not clean_steps:
        raise ValueError("A routine needs at least one supported step.")
    now = int(time.time() * 1000)
    item = {
        "id": uuid.uuid4().hex[:12],
        "name": clean_name,
        "description": _clean_text(description, 500),
        "steps": clean_steps,
        "createdAt": now,
        "updatedAt": now,
        "lastRunAt": None,
        "lastRunStatus": "",
        "lastRunSummary": "",
    }
    with _lock:
        data = _load_unlocked()
        if len(data["routines"]) >= MAX_ROUTINES:
            raise ValueError("Routine limit reached.")
        if any(r["name"].lower() == clean_name.lower() for r in data["routines"]):
            raise ValueError("A routine with that name already exists.")
        data["routines"].append(item)
        _save_unlocked(data)
    return dict(item)


def update_routine(identifier: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(patch, dict):
        raise ValueError("Invalid routine update.")
    with _lock:
        data = _load_unlocked()
        for index, current in enumerate(data["routines"]):
            if current["id"] != str(identifier) and current["name"].lower() != str(identifier).lower():
                continue
            updated = dict(current)
            if "name" in patch:
                new_name = _clean_text(patch.get("name"), MAX_ROUTINE_NAME)
                if not new_name:
                    raise ValueError("A routine name is required.")
                if any(
                    r["id"] != current["id"]
                    and r["name"].lower() == new_name.lower()
                    for r in data["routines"]
                ):
                    raise ValueError("A routine with that name already exists.")
                updated["name"] = new_name
            if "description" in patch:
                updated["description"] = _clean_text(patch.get("description"), 500)
            if "steps" in patch:
                steps = _clean_steps(patch.get("steps"))
                if not steps:
                    raise ValueError("A routine needs at least one supported step.")
                updated["steps"] = steps
            if "lastRunAt" in patch:
                updated["lastRunAt"] = _clean_timestamp(patch.get("lastRunAt"))
            if "lastRunStatus" in patch:
                updated["lastRunStatus"] = _clean_text(patch.get("lastRunStatus"), 40)
            if "lastRunSummary" in patch:
                updated["lastRunSummary"] = _clean_text(patch.get("lastRunSummary"), 500)
            updated["updatedAt"] = int(time.time() * 1000)
            data["routines"][index] = updated
            _save_unlocked(data)
            return dict(updated)
    return None


def delete_routine(identifier: str) -> bool:
    with _lock:
        data = _load_unlocked()
        before = len(data["routines"])
        data["routines"] = [
            item
            for item in data["routines"]
            if item["id"] != str(identifier)
            and item["name"].lower() != str(identifier).lower()
        ]
        if len(data["routines"]) == before:
            return False
        _save_unlocked(data)
        return True


def record_routine_run(identifier: str, ok: bool, summary: str) -> dict[str, Any] | None:
    return update_routine(
        identifier,
        {
            "lastRunAt": int(time.time() * 1000),
            "lastRunStatus": "success" if ok else "failed",
            "lastRunSummary": summary,
        },
    )


def register_broadcaster(callback: Callable[[dict[str, Any]], Any]) -> None:
    with _lock:
        if callback not in _broadcasters:
            _broadcasters.append(callback)


def unregister_broadcaster(callback: Callable[[dict[str, Any]], Any]) -> None:
    with _lock:
        try:
            _broadcasters.remove(callback)
        except ValueError:
            pass


def has_broadcasters() -> bool:
    with _lock:
        return bool(_broadcasters)


async def _broadcast(payload: dict[str, Any]) -> None:
    with _lock:
        targets = list(_broadcasters)
    for callback in targets:
        try:
            result = callback(payload)
            if isinstance(result, Awaitable):
                await result
        except Exception:
            pass


async def scheduler_loop() -> None:
    while True:
        try:
            if has_broadcasters():
                for reminder in process_due():
                    await _broadcast(
                        {
                            "type": "automation_event",
                            "event": "reminder_due",
                            "reminder": reminder,
                        }
                    )
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        await asyncio.sleep(5)


_TIME_AT_RE = re.compile(
    r"\b(?:(?P<day>tomorrow|today|tonight)\s+)?(?:at|for|by)\s+"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*"
    r"(?P<ampm>a\.?m\.?|p\.?m\.?)?",
    re.IGNORECASE,
)
_TIME_AMPM_RE = re.compile(
    r"\b(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>a\.?m\.?|p\.?m\.?)\b",
    re.IGNORECASE,
)
_IN_DURATION_RE = re.compile(
    r"\bin\s+(?P<amount>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>seconds?|secs?|minutes?|mins?|hours?|hrs?)\b",
    re.IGNORECASE,
)


def _next_clock_time(hour: int, minute: int, ampm: str | None, now: datetime, day: str | None) -> datetime:
    if not 0 <= minute <= 59:
        raise ValueError("Minute must be between 0 and 59.")
    marker = (ampm or "").lower().replace(".", "")
    if marker:
        if hour < 1 or hour > 12:
            raise ValueError("Hour must be between 1 and 12 for AM/PM.")
        hour = hour % 12 + (12 if marker == "pm" else 0)
    elif not 0 <= hour <= 23:
        raise ValueError("Hour must be between 0 and 23.")
    if day == "tonight" and not marker and 1 <= hour < 12:
        hour += 12
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if day == "tomorrow":
        candidate += timedelta(days=1)
    elif day in {"today", "tonight"} and candidate <= now:
        raise ValueError("That time has already passed today.")
    elif candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def parse_when(text: str, now_ms: int | None = None) -> dict[str, Any] | None:
    raw = str(text or "")
    if not raw.strip():
        return None
    now = datetime.fromtimestamp(
        (now_ms if now_ms is not None else time.time() * 1000) / 1000.0
    )
    duration = _IN_DURATION_RE.search(raw)
    if duration:
        amount = float(duration.group("amount"))
        unit = duration.group("unit").lower()
        if unit.startswith("h"):
            delta = timedelta(hours=amount)
        elif unit.startswith("m"):
            delta = timedelta(minutes=amount)
        else:
            delta = timedelta(seconds=amount)
        target = now + delta
        return {
            "at": int(target.timestamp() * 1000),
            "span": duration.span(),
            "display": target.strftime("%a %I:%M %p").replace(" 0", " "),
        }
    match = _TIME_AT_RE.search(raw) or _TIME_AMPM_RE.search(raw)
    if not match:
        return None
    groups = match.groupdict()
    hour = int(groups["hour"])
    minute = int(groups.get("minute") or 0)
    try:
        target = _next_clock_time(
            hour,
            minute,
            groups.get("ampm"),
            now,
            (groups.get("day") or "").lower() or None,
        )
    except ValueError:
        return None
    return {
        "at": int(target.timestamp() * 1000),
        "span": match.span(),
        "display": target.strftime("%a %I:%M %p").replace(" 0", " "),
    }


_REMINDER_RE = re.compile(
    r"^(?:please\s+)?(?:remind\s+me|(?:set|create|add|schedule)\s+(?:a\s+|an\s+|the\s+)?reminder)\b(?P<rest>.*)$",
    re.IGNORECASE,
)
_ALARM_RE = re.compile(
    r"^(?:please\s+)?(?:(?:set|create|add|schedule)\s+(?:a\s+|an\s+|the\s+)?alarm|wake\s+me\s+up|alarm)\b(?P<rest>.*)$",
    re.IGNORECASE,
)


def _clean_reminder_title_fragment(text: str) -> str:
    fragment = str(text or "").strip(" .,:;-")
    fragment = re.sub(r"^(?:to|that|for|about)\s+", "", fragment, flags=re.IGNORECASE)
    fragment = re.sub(
        r"\b(?:tomorrow|today|tonight|every\s+day|every\s+morning|each\s+day|"
        r"daily|on\s+weekdays?|weekdays?|every\s+weekday|one\s+time|once)\b",
        " ",
        fragment,
        flags=re.IGNORECASE,
    )
    return re.sub(r"\s+", " ", fragment).strip(" .,:;-")


def parse_reminder_command(text: str, now_ms: int | None = None) -> dict[str, Any] | None:
    raw = str(text or "").strip()
    reminder_match = _REMINDER_RE.match(raw)
    alarm_match = _ALARM_RE.match(raw) if not reminder_match else None
    match = reminder_match or alarm_match
    if not match:
        return None
    kind = "alarm" if alarm_match else "reminder"
    rest = match.group("rest") or ""
    parsed = parse_when(rest, now_ms=now_ms)
    if parsed is None:
        return None
    lower = raw.lower()
    before_time = _clean_reminder_title_fragment(rest[: parsed["span"][0]])
    after_time = _clean_reminder_title_fragment(rest[parsed["span"][1] :])
    if kind == "alarm":
        default_title = "Wake up"
        recurrence = "daily"
        if any(word in lower for word in ("tomorrow", "once", "one time")):
            recurrence = "none"
    else:
        default_title = "Reminder"
        recurrence = "none"
    if before_time:
        title = before_time
    elif after_time:
        title = after_time
    else:
        title = default_title
    if re.search(r"\b(?:every\s+day|daily|each\s+day|every\s+morning)\b", lower):
        recurrence = "daily"
    elif "weekday" in lower:
        recurrence = "weekdays"
    elif re.search(r"\b(?:one\s+time|once)\b", lower):
        recurrence = "none"
    return {
        "kind": kind,
        "title": _clean_text(title, MAX_TITLE, default_title),
        "at": parsed["at"],
        "recurrence": recurrence,
        "whenText": parsed["display"],
    }


_ROUTINE_RUN_RE = re.compile(
    r"^(?:please\s+)?(?:run|start|execute|launch|play|do)\s+(?:my\s+|the\s+)?(?P<name>.+?)\s+routine[.!?]*$",
    re.IGNORECASE,
)


def parse_routine_command(text: str) -> str | None:
    match = _ROUTINE_RUN_RE.match(str(text or "").strip())
    if not match:
        return None
    return _clean_text(match.group("name"), MAX_ROUTINE_NAME)


def has_dangerous_steps(routine_or_steps: Any) -> bool:
    steps = routine_or_steps.get("steps") if isinstance(routine_or_steps, dict) else routine_or_steps
    if not isinstance(steps, list):
        return False
    return any(
        isinstance(step, dict) and step.get("tool") in ROUTINE_DANGEROUS_TOOLS
        for step in steps
    )
