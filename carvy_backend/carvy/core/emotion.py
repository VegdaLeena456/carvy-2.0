"""Controlled emotion metadata for Carvy's visual companion.

Emotion is inferred deterministically from the user's request and Carvy's
actual reply/outcome.  It is presentation-only: nothing here grants
permissions, changes settings, or triggers tools.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any


class Emotion(str, Enum):
    NEUTRAL = "neutral"
    HAPPY = "happy"
    EXCITED = "excited"
    SAD = "sad"
    THINKING = "thinking"
    LISTENING = "listening"
    CONFUSED = "confused"
    SURPRISED = "surprised"
    ANGRY = "angry"
    ERROR = "error"
    SLEEPING = "sleeping"
    WAITING_FOR_APPROVAL = "waiting_for_approval"


class Activity(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    EXECUTING = "executing"
    SLEEPING = "sleeping"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    ERROR = "error"


VALID_EMOTIONS = frozenset(item.value for item in Emotion)
VALID_ACTIVITIES = frozenset(item.value for item in Activity)

DEFAULT_INTENSITY = {
    Emotion.NEUTRAL: 0.5,
    Emotion.HAPPY: 0.75,
    Emotion.EXCITED: 0.9,
    Emotion.SAD: 0.65,
    Emotion.THINKING: 0.65,
    Emotion.LISTENING: 0.7,
    Emotion.CONFUSED: 0.65,
    Emotion.SURPRISED: 0.75,
    Emotion.ANGRY: 0.55,
    Emotion.ERROR: 0.9,
    Emotion.SLEEPING: 0.3,
    Emotion.WAITING_FOR_APPROVAL: 0.8,
}

_USER_DISTRESS_RE = re.compile(
    r"\b("
    r"frustrat\w*|annoy\w*|upset|angry|mad|furious|irritat\w*|fed\s+up|"
    r"sick\s+of|nothing\s+works|not\s+working|doesn'?t\s+work|didn'?t\s+work|"
    r"broken|stuck|having\s+(?:trouble|problems?|a\s+hard\s+time)|"
    r"trouble\s+with|problem\s+with|struggling|overwhelmed|exhausted|"
    r"depress\w*|lonely|sad|unhappy|miss\s+\w+|hurt|ugh|come\s+on"
    r")\b",
    re.IGNORECASE,
)
_HOSTILE_RE = re.compile(
    r"\b(useless|stupid|idiot|shut\s+up|hate\s+you|worst|terrible|awful)\b",
    re.IGNORECASE,
)
_CONFUSED_RE = re.compile(
    r"\b("
    r"confus\w*|unclear|ambiguous|not\s+sure\s+what\s+you\s+mean|"
    r"what\s+do\s+you\s+mean|could\s+you\s+clarify|can\s+you\s+clarify|"
    r"which\s+one|did\s+you\s+mean|could\s+you\s+specify|"
    r"can\s+you\s+specify|need\s+more\s+information|"
    r"i\s+don'?t\s+understand|unable\s+to\s+determine"
    r")\b",
    re.IGNORECASE,
)
_SURPRISED_RE = re.compile(
    r"\b("
    r"wow|whoa|unexpected\w*|surpris\w*|unbelievable|incredible|no\s+way|"
    r"guess\s+what|out\s+of\s+nowhere|shocking|really\?"
    r")\b",
    re.IGNORECASE,
)
_EXCITED_RE = re.compile(
    r"\b("
    r"great\s+job|well\s+done|awesome|amazing|fantastic|excellent|woohoo|"
    r"yay|congrats|congratulations|celebrate|love\s+it|perfect|brilliant|"
    r"can'?t\s+wait|excited"
    r")\b",
    re.IGNORECASE,
)
_GREETING_RE = re.compile(
    r"\b(hi|hello|hey|good\s+morning|good\s+afternoon|good\s+evening|"
    r"how\s+are\s+you|nice\s+to\s+see\s+you)\b",
    re.IGNORECASE,
)
_HAPPY_RE = re.compile(
    r"\b("
    r"happy|glad|pleased|great|wonderful|thank(?:s|\s+you)|all\s+set|"
    r"completed|finished|success(?:ful)?|solved|works\s+now|fixed|"
    r"good\s+job|nice\s+work|you\s+did\s+it|done"
    r")\b",
    re.IGNORECASE,
)
_SAD_RE = re.compile(
    r"\b("
    r"sad|unhappy|depress\w*|lonely|sorry\s+to\s+hear|that\s+sounds\s+hard|"
    r"i'?m\s+here(?:\s+for\s+you)?|take\s+your\s+time|feel\s+better|"
    r"that\s+must\s+be|i\s+apologize|unfortunately"
    r")\b",
    re.IGNORECASE,
)
_ANGRY_REPLY_RE = re.compile(
    r"\b("
    r"frustrat\w*|not\s+acceptable|unacceptable|ridiculous|keeps\s+failing|"
    r"failed\s+again|again\s+and\s+again"
    r")\b",
    re.IGNORECASE,
)
_THINKING_RE = re.compile(
    r"\b("
    r"analyz\w*|analyse|compare|plan|design|debug\w*|explain|solve|"
    r"research|investigate|optimize|calculate|complex|step\s+by\s+step|"
    r"architecture|derive|reason\s+through|how\s+does"
    r")\b",
    re.IGNORECASE,
)


def clamp_intensity(value: Any, default: float = 0.5) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = default
    if number != number:  # NaN
        number = default
    return round(min(1.0, max(0.0, number)), 3)


def normalize_emotion(value: Any, default: Emotion | str = Emotion.NEUTRAL) -> str:
    fallback = default.value if isinstance(default, Emotion) else str(default)
    if fallback not in VALID_EMOTIONS:
        fallback = Emotion.NEUTRAL.value
    if isinstance(value, Emotion):
        return value.value
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return text if text in VALID_EMOTIONS else fallback


def normalize_activity(value: Any, default: Activity | str = Activity.IDLE) -> str:
    fallback = default.value if isinstance(default, Activity) else str(default)
    if fallback not in VALID_ACTIVITIES:
        fallback = Activity.IDLE.value
    if isinstance(value, Activity):
        return value.value
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return text if text in VALID_ACTIVITIES else fallback


def infer_emotion(
    user_text: str = "",
    reply_text: str = "",
    *,
    outcome: str = "ok",
    waiting_approval: bool = False,
) -> tuple[str, float]:
    """Pick a controlled emotion from the real request/reply context."""
    normalized_outcome = str(outcome or "ok").strip().lower()
    if normalized_outcome in {"error", "failed", "failure", "timeout", "offline"}:
        return Emotion.ERROR.value, DEFAULT_INTENSITY[Emotion.ERROR]
    if waiting_approval:
        return (
            Emotion.WAITING_FOR_APPROVAL.value,
            DEFAULT_INTENSITY[Emotion.WAITING_FOR_APPROVAL],
        )

    user = str(user_text or "")
    reply = str(reply_text or "")
    both = f"{user}\n{reply}"

    if _HOSTILE_RE.search(user):
        return Emotion.ANGRY.value, DEFAULT_INTENSITY[Emotion.ANGRY]
    if _USER_DISTRESS_RE.search(user) or (
        _SAD_RE.search(user) and not _GREETING_RE.search(user)
    ):
        return Emotion.SAD.value, DEFAULT_INTENSITY[Emotion.SAD]
    if _ANGRY_REPLY_RE.search(reply) and not _HAPPY_RE.search(reply):
        return Emotion.ANGRY.value, DEFAULT_INTENSITY[Emotion.ANGRY]
    if _CONFUSED_RE.search(reply) or _CONFUSED_RE.search(user):
        return Emotion.CONFUSED.value, DEFAULT_INTENSITY[Emotion.CONFUSED]
    if _SURPRISED_RE.search(reply) or _SURPRISED_RE.search(user):
        return Emotion.SURPRISED.value, DEFAULT_INTENSITY[Emotion.SURPRISED]
    if _EXCITED_RE.search(both):
        return Emotion.EXCITED.value, DEFAULT_INTENSITY[Emotion.EXCITED]
    if (
        _GREETING_RE.search(user)
        or _HAPPY_RE.search(reply)
        or _SAD_RE.search(reply)
    ):
        if _SAD_RE.search(reply) and not _HAPPY_RE.search(reply) and not _GREETING_RE.search(user):
            return Emotion.SAD.value, DEFAULT_INTENSITY[Emotion.SAD]
        return Emotion.HAPPY.value, DEFAULT_INTENSITY[Emotion.HAPPY]
    if _THINKING_RE.search(user) or (
        len(reply) > 260 and _THINKING_RE.search(reply)
    ):
        return Emotion.THINKING.value, DEFAULT_INTENSITY[Emotion.THINKING]
    return Emotion.NEUTRAL.value, DEFAULT_INTENSITY[Emotion.NEUTRAL]


@dataclass(frozen=True)
class EmotionMetadata:
    emotion: str
    intensity: float
    activity: str
    message: str = ""
    speech_text: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "emotion": self.emotion,
            "intensity": self.intensity,
            "activity": self.activity,
            "message": self.message,
            "speech_text": self.speech_text,
        }


def emotion_metadata(
    user_text: str = "",
    reply_text: str = "",
    *,
    emotion: Any = None,
    intensity: Any = None,
    activity: Any = None,
    outcome: str = "ok",
    waiting_approval: bool = False,
    model_activity: Any = None,
    message: str | None = None,
    speech_text: str | None = None,
) -> dict[str, Any]:
    """Build a validated metadata dict for the wire protocol."""
    if emotion is None:
        resolved_emotion, default_intensity = infer_emotion(
            user_text,
            reply_text,
            outcome=outcome,
            waiting_approval=waiting_approval,
        )
    else:
        resolved_emotion = normalize_emotion(emotion)
        default_intensity = DEFAULT_INTENSITY.get(
            Emotion(resolved_emotion), 0.5
        )

    resolved_intensity = (
        default_intensity
        if intensity is None
        else clamp_intensity(intensity, default_intensity)
    )

    if waiting_approval:
        resolved_activity = Activity.WAITING_FOR_APPROVAL.value
    elif str(outcome or "").lower() in {"error", "failed", "failure", "timeout", "offline"}:
        resolved_activity = Activity.ERROR.value
    elif activity is not None:
        resolved_activity = normalize_activity(activity)
    elif model_activity is not None:
        resolved_activity = normalize_activity(model_activity)
    else:
        resolved_activity = Activity.IDLE.value

    resolved_message = (
        str(message)
        if message is not None
        else str(reply_text or "")
    )
    resolved_speech = (
        str(speech_text)
        if speech_text is not None
        else str(reply_text or "")
    )

    return EmotionMetadata(
        emotion=resolved_emotion,
        intensity=resolved_intensity,
        activity=resolved_activity,
        message=resolved_message,
        speech_text=resolved_speech,
    ).to_dict()
