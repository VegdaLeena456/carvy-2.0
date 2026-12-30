"""Carvy's communication style knobs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .validation import choice

TONES = {"friendly", "warm", "professional", "calm", "casual"}
FORMALITY = {"casual", "balanced", "formal"}
HUMOR = {"none", "light", "moderate"}
VERBOSITY = {"concise", "balanced", "adaptive", "detailed"}


@dataclass(frozen=True)
class CommunicationStyle:
    default_tone: str = "friendly"
    formality: str = "balanced"
    humor: str = "light"
    verbosity: str = "adaptive"

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None) -> "CommunicationStyle":
        data = data or {}
        return cls(
            default_tone=choice(data.get("default_tone"), "friendly", TONES),
            formality=choice(data.get("formality"), "balanced", FORMALITY),
            humor=choice(data.get("humor"), "light", HUMOR),
            verbosity=choice(data.get("verbosity"), "adaptive", VERBOSITY),
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "default_tone": self.default_tone,
            "formality": self.formality,
            "humor": self.humor,
            "verbosity": self.verbosity,
        }
