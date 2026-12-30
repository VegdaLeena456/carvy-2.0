"""Carvy's situational behavior rules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .validation import choice

GREETINGS = {"warm", "friendly", "brief", "formal"}
ERRORS = {"reassuring", "brief", "neutral", "detailed"}
SUCCESS = {"enthusiastic", "warm", "brief", "calm"}
TECHNICAL_HELP = {"patient", "concise", "detailed", "neutral"}
SERIOUS_TOPICS = {"respectful", "direct", "calm", "gentle"}


@dataclass(frozen=True)
class BehaviorRules:
    greetings: str = "warm"
    errors: str = "reassuring"
    success: str = "enthusiastic"
    technical_help: str = "patient"
    serious_topics: str = "respectful"

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None) -> "BehaviorRules":
        data = data or {}
        return cls(
            greetings=choice(data.get("greetings"), "warm", GREETINGS),
            errors=choice(data.get("errors"), "reassuring", ERRORS),
            success=choice(data.get("success"), "enthusiastic", SUCCESS),
            technical_help=choice(
                data.get("technical_help"), "patient", TECHNICAL_HELP
            ),
            serious_topics=choice(
                data.get("serious_topics"), "respectful", SERIOUS_TOPICS
            ),
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "greetings": self.greetings,
            "errors": self.errors,
            "success": self.success,
            "technical_help": self.technical_help,
            "serious_topics": self.serious_topics,
        }
