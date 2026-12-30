"""Personality configuration: defaults, env overrides, and serialisation."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Mapping

from .behavior import BehaviorRules
from .communication import CommunicationStyle
from .identity import Identity
from .validation import bounded_int
from .voice import VoiceProfile

# The canonical Carvy personality. Everything else is derived from this shape,
# so changing a default here changes the assistant's baseline character.
CARVY_PERSONALITY: dict[str, dict[str, Any]] = {
    "identity": {
        "name": "Carvy",
        "role": "Personal AI Assistant",
        "character": "Intelligent, witty, warm and dependable",
        "creator": "Leena",
        "user_name": "Leena",
    },
    "communication": {
        "default_tone": "friendly",
        "formality": "balanced",
        "humor": "light",
        "verbosity": "adaptive",
    },
    "behavior": {
        "greetings": "warm",
        "errors": "reassuring",
        "success": "enthusiastic",
        "technical_help": "patient",
        "serious_topics": "respectful",
    },
}


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


@dataclass(frozen=True)
class PersonalityConfig:
    identity: Identity
    communication: CommunicationStyle
    behavior: BehaviorRules
    voice: VoiceProfile

    @classmethod
    def default(cls) -> "PersonalityConfig":
        return cls.from_dict(CARVY_PERSONALITY)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "PersonalityConfig":
        data = _mapping(data)
        return cls(
            identity=Identity.from_mapping(_mapping(data.get("identity"))),
            communication=CommunicationStyle.from_mapping(
                _mapping(data.get("communication"))
            ),
            behavior=BehaviorRules.from_mapping(_mapping(data.get("behavior"))),
            voice=VoiceProfile.from_mapping(_mapping(data.get("voice"))),
        )

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "PersonalityConfig":
        """Start from defaults and apply any ``CARVY_*`` overrides present."""
        env = os.environ if environ is None else environ
        data = cls.default().to_dict()

        _override(env, data["identity"], "name", "CARVY_PERSONALITY_NAME")
        _override(env, data["identity"], "role", "CARVY_PERSONALITY_ROLE")
        _override(env, data["identity"], "character", "CARVY_PERSONALITY_CHARACTER")
        _override(env, data["identity"], "creator", "CARVY_PERSONALITY_CREATOR")
        _override(env, data["identity"], "user_name", "CARVY_PERSONALITY_USER_NAME")
        _override(env, data["communication"], "default_tone", "CARVY_PERSONALITY_TONE")
        _override(env, data["communication"], "formality", "CARVY_PERSONALITY_FORMALITY")
        _override(env, data["communication"], "humor", "CARVY_PERSONALITY_HUMOR")
        _override(env, data["communication"], "verbosity", "CARVY_PERSONALITY_VERBOSITY")
        _override(env, data["behavior"], "greetings", "CARVY_PERSONALITY_GREETINGS")
        _override(env, data["behavior"], "errors", "CARVY_PERSONALITY_ERRORS")
        _override(env, data["behavior"], "success", "CARVY_PERSONALITY_SUCCESS")
        _override(
            env, data["behavior"], "technical_help", "CARVY_PERSONALITY_TECHNICAL_HELP"
        )
        _override(
            env, data["behavior"], "serious_topics", "CARVY_PERSONALITY_SERIOUS_TOPICS"
        )
        _override(env, data["voice"], "voice", "CARVY_VOICE")
        _override(env, data["voice"], "rate", "CARVY_VOICE_RATE")
        _override(env, data["voice"], "pitch", "CARVY_VOICE_PITCH")
        _override(env, data["voice"], "volume", "CARVY_VOICE_VOLUME")
        if env.get("CARVY_TTS_MIN_CHARS"):
            data["voice"]["min_chars"] = bounded_int(
                env.get("CARVY_TTS_MIN_CHARS"), data["voice"]["min_chars"], 20, 600
            )

        return cls.from_dict(data)

    def to_dict(self) -> dict[str, Any]:
        return {
            "identity": self.identity.to_dict(),
            "communication": self.communication.to_dict(),
            "behavior": self.behavior.to_dict(),
            "voice": self.voice.to_dict(),
        }


def _override(env: Mapping[str, str], target: dict[str, Any], key: str, name: str) -> None:
    value = env.get(name)
    if value is not None and str(value).strip():
        target[key] = str(value).strip()
