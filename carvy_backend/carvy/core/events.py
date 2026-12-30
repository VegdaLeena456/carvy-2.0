"""Consistent WebSocket event payload builders.

Keeping the wire contract in one place prevents the frontend and backend from
drifting apart as the assistant grows.
"""

from __future__ import annotations

from typing import Any

from .emotion import clamp_intensity, normalize_activity, normalize_emotion

# Client -> server message types.
CLIENT_TEXT = "text"
CLIENT_AUDIO = "audio"
CLIENT_SETTINGS = "settings"
CLIENT_CLEAR = "clear"
CLIENT_PREVIEW_CONTEXT = "preview_context"
CLIENT_APPROVAL = "approval"
CLIENT_MISSION_RETRY = "mission_retry"
CLIENT_COMPUTER_STOP = "computer_stop"
CLIENT_STOP = "stop"

# Server -> client message types.
SERVER_STATUS = "status"
SERVER_TOKEN = "token"
SERVER_DONE = "done"
SERVER_ERROR = "error"
SERVER_TRANSCRIPT = "transcript"
SERVER_AUDIO = "audio"
SERVER_SETTINGS = "settings"
SERVER_EXTENSION_STATUS = "extension_status"
SERVER_CONTEXT_PREVIEW = "context_preview"
SERVER_HISTORY_CLEARED = "history_cleared"
SERVER_APPROVAL_REQUEST = "approval_request"
SERVER_APPROVAL_RESULT = "approval_result"
SERVER_COMPUTER_CURSOR = "computer_cursor"
SERVER_HISTORY = "history"
SERVER_EMOTION = "emotion"

STATUS_IDLE = "idle"
STATUS_LISTENING = "listening"
STATUS_THINKING = "thinking"
STATUS_SPEAKING = "speaking"


def _metadata_fields(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Validate optional visual-companion metadata attached to events."""
    if not isinstance(metadata, dict):
        return {}
    fields: dict[str, Any] = {}
    if "emotion" in metadata:
        fields["emotion"] = normalize_emotion(metadata.get("emotion"))
    if "intensity" in metadata:
        fields["intensity"] = clamp_intensity(metadata.get("intensity"))
    if "activity" in metadata:
        fields["activity"] = normalize_activity(metadata.get("activity"))
    if "message" in metadata:
        fields["message"] = str(metadata.get("message") or "")
    if "speech_text" in metadata:
        fields["speech_text"] = str(metadata.get("speech_text") or "")
    return fields


def status(value: str, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"type": SERVER_STATUS, "status": value}
    payload.update(_metadata_fields(metadata))
    return payload


def token(
    content: str, metadata: dict[str, Any] | None = None
) -> dict[str, Any]:
    payload: dict[str, Any] = {"type": SERVER_TOKEN, "content": content}
    payload.update(_metadata_fields(metadata))
    return payload


def done(text: str, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"type": SERVER_DONE, "text": text}
    payload.update(_metadata_fields(metadata))
    return payload


def error(
    message: str, metadata: dict[str, Any] | None = None
) -> dict[str, Any]:
    payload: dict[str, Any] = {"type": SERVER_ERROR, "message": message}
    payload.update(_metadata_fields(metadata))
    return payload


def emotion_event(metadata: dict[str, Any] | None) -> dict[str, Any]:
    payload: dict[str, Any] = {"type": SERVER_EMOTION}
    payload.update(_metadata_fields(metadata))
    return payload


def transcript(text: str) -> dict[str, Any]:
    return {"type": SERVER_TRANSCRIPT, "text": text}


def audio(
    data: str,
    mime_type: str = "audio/mp3",
    text: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": SERVER_AUDIO,
        "data": data,
        "mimeType": mime_type,
    }
    if text is not None:
        payload["text"] = text
    payload.update(_metadata_fields(metadata))
    return payload


def settings(permissions: dict[str, Any]) -> dict[str, Any]:
    return {"type": SERVER_SETTINGS, "permissions": permissions}


def extension_status(connected: bool) -> dict[str, Any]:
    return {"type": SERVER_EXTENSION_STATUS, "connected": connected}


def context_preview(context: dict[str, Any] | None) -> dict[str, Any]:
    return {"type": SERVER_CONTEXT_PREVIEW, "context": context}


def history_cleared() -> dict[str, Any]:
    return {"type": SERVER_HISTORY_CLEARED}


def history(messages: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": SERVER_HISTORY, "messages": messages}


def approval_request(payload: dict[str, Any]) -> dict[str, Any]:
    return {"type": SERVER_APPROVAL_REQUEST, **payload}


def approval_result(
    request_id: str, approved: bool, reason: str = ""
) -> dict[str, Any]:
    return {
        "type": SERVER_APPROVAL_RESULT,
        "id": request_id,
        "approved": bool(approved),
        "reason": reason,
    }


def computer_cursor(payload: dict[str, Any]) -> dict[str, Any]:
    return {"type": SERVER_COMPUTER_CURSOR, **payload}
