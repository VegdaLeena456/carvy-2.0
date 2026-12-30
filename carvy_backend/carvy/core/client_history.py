"""Persistent per-client conversation history.

WebSocket clients may pass a stable ``client_id`` so Carvy remembers the
conversation across reconnects and backend restarts. Without a valid id each
connection keeps the original isolated in-memory session behavior.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from carvy.core.config import BACKEND_ROOT

DEFAULT_CONVERSATION_DIR = BACKEND_ROOT / "data" / "conversations"
MAX_PERSISTED_MESSAGES = 60
_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,80}$")


def normalize_client_id(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text or not _CLIENT_ID_RE.match(text):
        return None
    return text


def _path_for(client_id: str, directory: Path) -> Path:
    digest = hashlib.sha256(client_id.encode("utf-8")).hexdigest()[:32]
    return directory / f"{digest}.json"


def load_client_messages(
    client_id: str,
    *,
    directory: str | Path | None = None,
) -> list[dict[str, str]]:
    normalized = normalize_client_id(client_id)
    if not normalized:
        return []
    base = Path(directory) if directory else DEFAULT_CONVERSATION_DIR
    path = _path_for(normalized, base)
    if not path.exists():
        return []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, TypeError):
        return []
    raw = data.get("messages") if isinstance(data, dict) else data
    if not isinstance(raw, list):
        return []
    messages: list[dict[str, str]] = []
    for item in raw[-MAX_PERSISTED_MESSAGES:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = str(item.get("content") or "")
        if role in {"user", "assistant"} and content.strip():
            messages.append({"role": role, "content": content})
    return messages


def save_client_messages(
    client_id: str,
    messages: list[dict[str, Any]],
    *,
    directory: str | Path | None = None,
) -> bool:
    normalized = normalize_client_id(client_id)
    if not normalized:
        return False
    base = Path(directory) if directory else DEFAULT_CONVERSATION_DIR
    base.mkdir(parents=True, exist_ok=True)
    cleaned = [
        {"role": str(item.get("role")), "content": str(item.get("content") or "")}
        for item in (messages or [])
        if isinstance(item, dict)
        and item.get("role") in {"user", "assistant"}
        and str(item.get("content") or "").strip()
    ][-MAX_PERSISTED_MESSAGES:]
    path = _path_for(normalized, base)
    temp_path = path.with_name(path.name + ".tmp")
    try:
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(
                {"version": 1, "messages": cleaned},
                handle,
                ensure_ascii=False,
                indent=2,
            )
            handle.write("\n")
        os.replace(temp_path, path)
        return True
    except OSError:
        try:
            temp_path.unlink()
        except OSError:
            pass
        return False


def clear_client_messages(
    client_id: str,
    *,
    directory: str | Path | None = None,
) -> None:
    normalized = normalize_client_id(client_id)
    if not normalized:
        return
    base = Path(directory) if directory else DEFAULT_CONVERSATION_DIR
    try:
        _path_for(normalized, base).unlink()
    except OSError:
        pass
