"""Durable memory records.

A memory entry is a short, user-saved fact or preference. Entries are plain
data: they are injected into prompts as reference context and are never
executed as instructions.
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

MAX_TEXT_CHARS = 1000
VALID_KINDS = ("preference", "fact", "note")
DEFAULT_KIND = "note"

_WHITESPACE_RE = re.compile(r"\s+")


def clean_text(text: Any, max_chars: int = MAX_TEXT_CHARS) -> str:
    """Collapse whitespace, trim, and cap a memory string."""
    cleaned = _WHITESPACE_RE.sub(" ", str(text or "")).strip()
    if max_chars > 0 and len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip()
    return cleaned


def normalize_kind(kind: Any) -> str:
    value = str(kind or "").strip().lower()
    return value if value in VALID_KINDS else DEFAULT_KIND


@dataclass
class MemoryEntry:
    text: str
    kind: str = DEFAULT_KIND
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        self.text = clean_text(self.text)
        self.kind = normalize_kind(self.kind)
        self.id = str(self.id or uuid.uuid4().hex[:12])
        self.created_at = float(self.created_at)
        self.updated_at = float(self.updated_at)

    def touch(self, now: float | None = None) -> None:
        self.updated_at = time.time() if now is None else float(now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "kind": self.kind,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "MemoryEntry | None":
        if not isinstance(data, dict):
            return None
        text = clean_text(data.get("text"))
        if not text:
            return None
        try:
            created_at = float(data.get("created_at") or time.time())
        except (TypeError, ValueError):
            created_at = time.time()
        try:
            updated_at = float(data.get("updated_at") or created_at)
        except (TypeError, ValueError):
            updated_at = created_at
        return cls(
            text=text,
            kind=normalize_kind(data.get("kind")),
            id=str(data.get("id") or uuid.uuid4().hex[:12]),
            created_at=created_at,
            updated_at=updated_at,
        )
