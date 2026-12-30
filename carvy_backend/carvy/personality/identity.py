"""Carvy's stable identity."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .validation import text

DEFAULT_NAME = "Carvy"
DEFAULT_ROLE = "Personal AI Assistant"
DEFAULT_CHARACTER = "Intelligent, witty, warm and dependable"
DEFAULT_CREATOR = "Leena"
DEFAULT_USER_NAME = "Leena"


@dataclass(frozen=True)
class Identity:
    name: str = DEFAULT_NAME
    role: str = DEFAULT_ROLE
    character: str = DEFAULT_CHARACTER
    creator: str = DEFAULT_CREATOR
    user_name: str = DEFAULT_USER_NAME

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None) -> "Identity":
        data = data or {}
        return cls(
            name=text(data.get("name"), DEFAULT_NAME, max_chars=40),
            role=text(data.get("role"), DEFAULT_ROLE, max_chars=80),
            character=text(data.get("character"), DEFAULT_CHARACTER, max_chars=200),
            creator=text(data.get("creator"), DEFAULT_CREATOR, max_chars=80),
            user_name=text(data.get("user_name"), DEFAULT_USER_NAME, max_chars=80),
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "role": self.role,
            "character": self.character,
            "creator": self.creator,
            "user_name": self.user_name,
        }
