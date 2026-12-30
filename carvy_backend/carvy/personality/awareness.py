"""Deterministic, per-turn tone guidance.

Conversation awareness must never let a single message redefine Carvy's
identity. This module only produces a short advisory hint that is appended as
trusted context for one turn; the stable personality lives in the system
prompt.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from .config import PersonalityConfig

GREETING_RE = re.compile(
    r"^\s*(?:(?:hi|hello|hey|yo|greetings|good\s+(?:morning|afternoon|evening))\b|"
    r"(?:wake\s*up)(?:[,\s]+(?:carvy|carvie))?\b)",
    re.IGNORECASE,
)
TECHNICAL_RE = re.compile(
    r"\b(code|coding|bug|error|traceback|exception|function|api|python|"
    r"javascript|typescript|compile|debug|stack\s?trace|syntax|refactor)\b",
    re.IGNORECASE,
)
SERIOUS_RE = re.compile(
    r"\b(cancer|diagnosis|died|death|funeral|grief|legal|lawsuit|divorce|"
    r"emergency|suicide|depressed|medical|health scare|terminal illness)\b",
    re.IGNORECASE,
)
DISTRESS_RE = re.compile(
    r"\b(frustrated|annoyed|angry|upset|stuck|broken|not working|"
    r"doesn['’]t work|confused|overwhelmed|help me|please help)\b",
    re.IGNORECASE,
)
SUCCESS_RE = re.compile(
    r"\b(thanks|thank you|worked|fixed|solved|perfect|great|awesome|nice)\b",
    re.IGNORECASE,
)
BANTER_RE = re.compile(
    r"(?:\byou(?:'re|\s+are)?\s+(?:such\s+|so\s+|a\s+|an\s+)?"
    r"(?:dumb|stupid|idiot|idiotic|useless|trash|garbage|clown|joke|"
    r"annoying|boring|worthless|dumbest|worst)\b|"
    r"\b(?:roast|insult)\s+me\b|\bmake\s+me\s+laugh\b|"
    r"\b(?:tell|give)\s+me\s+a\s+joke\b|\bbe\s+funny\b|"
    r"\bsay\s+something\s+funny\b|\b(?:you\s+)?suck\b|\bshut\s+up\b)",
    re.IGNORECASE,
)

_LONG_PROMPT_CHARS = 400


def analyze_turn(
    prompt: str,
    config: PersonalityConfig,
    recent_messages: Sequence[Mapping[str, Any]] | None = None,
) -> str | None:
    """Return one short tone instruction for this turn, or ``None``."""
    text = (prompt or "").strip()
    if not text:
        return None

    behavior = config.behavior

    if SERIOUS_RE.search(text):
        return _hint(
            f"The user is discussing something serious. Be {behavior.serious_topics} "
            "and genuine, skip humor, and do not minimize their situation."
        )

    if DISTRESS_RE.search(text):
        return _hint(
            f"The user may be frustrated. Be {behavior.errors}, calm, and concise: "
            "acknowledge the difficulty briefly, then focus on the fix. Keep humor "
            "to a minimum."
        )

    if BANTER_RE.search(text):
        if config.communication.humor == "none":
            return _hint(
                "The user is teasing or trying to bait you. Stay warm, calm, and "
                "good-natured; do not roast back. Answer lightly and stay useful."
            )
        identity = config.identity
        return _hint(
            "The user is teasing or playfully roasting you. Stay confident and in "
            "character: throw back a light, clever, friendly roast or witty "
            "comeback without being cruel, hateful, or defensive. Using their "
            f"name ({identity.user_name}) can land naturally if it adds warmth or "
            "punch, but don't force it. If they also asked for something real, "
            "answer it right after the banter."
        )

    if TECHNICAL_RE.search(text):
        return _hint(
            f"The user needs technical help. Be {behavior.technical_help}, precise, "
            "and step-by-step. Keep humor to a minimum unless the user is only "
            "joking around."
        )

    if SUCCESS_RE.search(text) and _previous_reply_was_success(recent_messages):
        identity = config.identity
        return _hint(
            f"Acknowledge the win in a {behavior.success} but brief way, then "
            f"stop. Using their name ({identity.user_name}) can feel warm and "
            "natural if it fits, but don't force it."
        )

    if GREETING_RE.search(text) and len(text) <= 60:
        identity = config.identity
        return _hint(
            f"Greet {identity.user_name} back in a {behavior.greetings} way with "
            "natural, spontaneous, warm, witty JARVIS-style charm. Respond to "
            "their exact greeting and mood, and vary your wording — never output "
            "a canned or repeated stock phrase. Using their name "
            f"({identity.user_name}) in a greeting is natural from time to time, "
            "but don't force it every time. When it fits, especially after a "
            "direct greeting, briefly let them know you're ready to help and "
            "allude to one or two relevant capabilities (email, browser tasks, "
            "Notion, research, coding, desktop tasks) in your own fresh wording "
            "rather than a fixed feature menu. Stay in character "
            f"as Carvy. Do not introduce yourself, state your name, or mention "
            f"that {identity.creator} created you unless the user asks who you "
            "are or who created you. Never answer a greeting with a generic "
            "assistant opener."
        )

    if len(text) > _LONG_PROMPT_CHARS:
        return _hint(
            "The request is dense. Lead with the direct answer, then add only the "
            "detail that matters."
        )

    return None


def _previous_reply_was_success(
    recent_messages: Sequence[Mapping[str, Any]] | None,
) -> bool:
    if not recent_messages:
        return False
    for message in reversed(recent_messages):
        if message.get("role") == "assistant":
            content = str(message.get("content") or "")
            return content.strip().endswith(("!", ".")) and len(content) > 0
    return False


def _hint(instruction: str) -> str:
    return (
        "[PERSONALITY TONE FOR THIS TURN]\n"
        f"{instruction} Stay in character as Carvy and do not mention this "
        "guidance."
    )
