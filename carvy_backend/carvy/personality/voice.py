"""Edge-TTS voice profile that carries Carvy's personality."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .validation import bounded_int, hertz, percent, text

DEFAULT_VOICE = "en-US-AvaNeural"
DEFAULT_RATE = "+5%"
DEFAULT_PITCH = "+18Hz"
DEFAULT_VOLUME = "+0%"
DEFAULT_MIN_CHARS = 60

# Emotion prosody is applied as a delta from the configured base profile so
# user/environment overrides remain the source of truth.
EMOTION_PROSODY: dict[str, tuple[int, int, int]] = {
    "neutral": (0, 0, 0),
    "happy": (4, 4, 2),
    "excited": (10, 10, 5),
    "sad": (-10, -10, -4),
    "thinking": (-6, -4, -2),
    "listening": (-2, 0, 0),
    "confused": (0, 6, 0),
    "surprised": (8, 10, 4),
    "angry": (2, -6, 2),
    "error": (-4, -4, -2),
    "sleeping": (-16, -8, -8),
    "waiting_for_approval": (-2, 0, 0),
}


@dataclass(frozen=True)
class VoiceProfile:
    voice: str = DEFAULT_VOICE
    rate: str = DEFAULT_RATE
    pitch: str = DEFAULT_PITCH
    volume: str = DEFAULT_VOLUME
    min_chars: int = DEFAULT_MIN_CHARS

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None) -> "VoiceProfile":
        data = data or {}
        return cls(
            voice=text(data.get("voice"), DEFAULT_VOICE, max_chars=60),
            rate=percent(data.get("rate"), DEFAULT_RATE),
            pitch=hertz(data.get("pitch"), DEFAULT_PITCH),
            volume=percent(data.get("volume"), DEFAULT_VOLUME),
            min_chars=bounded_int(
                data.get("min_chars"), DEFAULT_MIN_CHARS, minimum=20, maximum=600
            ),
        )

    def speech_kwargs(
        self, emotion: str | None = None, intensity: float | None = None
    ) -> dict[str, str]:
        key = str(emotion or "neutral").strip().lower().replace("-", "_").replace(" ", "_")
        rate_delta, pitch_delta, volume_delta = EMOTION_PROSODY.get(
            key, EMOTION_PROSODY["neutral"]
        )
        try:
            strength = float(intensity if intensity is not None else 0.7)
        except (TypeError, ValueError):
            strength = 0.7
        strength = min(1.0, max(0.0, strength))
        scale = 0.6 + 0.4 * strength
        return {
            "voice": self.voice,
            "rate": _signed_value(
                _parse_signed(self.rate) + round(rate_delta * scale), "%", -50, 100
            ),
            "pitch": _signed_value(
                _parse_signed(self.pitch) + round(pitch_delta * scale), "Hz", -100, 100
            ),
            "volume": _signed_value(
                _parse_signed(self.volume) + round(volume_delta * scale),
                "%",
                -50,
                50,
            ),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "voice": self.voice,
            "rate": self.rate,
            "pitch": self.pitch,
            "volume": self.volume,
            "min_chars": self.min_chars,
        }


def _parse_signed(value: str) -> int:
    cleaned = str(value or "").strip().replace(" ", "")
    sign = -1 if cleaned.startswith("-") else 1
    digits = "".join(char for char in cleaned if char.isdigit())
    return sign * int(digits or 0)


def _signed_value(number: int, unit: str, minimum: int, maximum: int) -> str:
    clamped = max(minimum, min(maximum, int(number)))
    return f"{clamped:+d}{unit}"
