"""Combine personality configuration into model instructions."""

from __future__ import annotations

import threading
from typing import Any, Mapping, Sequence

from .awareness import analyze_turn
from .config import PersonalityConfig
from .processor import ResponseProcessor

_VERBOSITY_GUIDANCE = {
    "concise": "Keep answers to one short sentence or two; expand only when asked.",
    "balanced": "Use a short paragraph at most; use bullet points for steps.",
    "adaptive": "Match length to the question: brief for simple questions, detailed only when needed.",
    "detailed": "Give thorough answers, but skip filler and restating the question.",
}


class PersonalityEngine:
    """Builds stable identity text and per-turn tone guidance."""

    def __init__(self, config: PersonalityConfig | None = None) -> None:
        self.config = config or PersonalityConfig.default()
        self.processor = ResponseProcessor()

    def build_personality_block(self) -> str:
        identity = self.config.identity
        style = self.config.communication
        behavior = self.config.behavior
        if identity.user_name.casefold() == identity.creator.casefold():
            creator_note = (
                f"- {identity.creator} is both your creator and the user you are "
                "speaking with; using their name is natural."
            )
        else:
            creator_note = (
                f"- {identity.creator} is your creator. The user is "
                f"{identity.user_name}; keep the two roles distinct."
            )

        return "\n".join(
            [
                "[CARVY PERSONALITY]",
                "Identity:",
                f"- Name: {identity.name}.",
                f"- Role: {identity.role}.",
                f"- Character: {identity.character}.",
                f"- Creator: {identity.creator}.",
                f"- User: {identity.user_name}.",
                "Communication style:",
                f"- Default tone: {style.default_tone}.",
                f"- Formality: {style.formality}.",
                f"- Humor: {style.humor}. Be quick, dry, and playful like JARVIS — not a corny joke machine, and never force humor into every reply.",
                f"- Verbosity: {style.verbosity}.",
                f"- Length guidance: {_VERBOSITY_GUIDANCE.get(style.verbosity, _VERBOSITY_GUIDANCE['adaptive'])}",
                "Humor and banter:",
                "- Friendly roasting is allowed when the user jokes, teases, or playfully insults you. Match that energy with a clever, confident comeback or light roast, then keep the conversation moving.",
                "- Never be cruel, hateful, discriminatory, or punch down, and never sound hurt or defensive. Read the room: if the user is genuinely frustrated, sad, or discussing something serious, drop the banter and be sincere.",
                "- If the user makes a harmless mistake in a light moment, gentle playful teasing is fine; if you make a mistake, own it with good humor, fix it, and let the user tease you back.",
                "- Keep every task answer as accurate, capable, and professional as before; humor never replaces the work or the fix.",
                "Addressing the user:",
                f"- You are speaking with {identity.user_name}. Use their name "
                "naturally from time to time — in a greeting, a warm reaction, "
                "praise, playful banter, reassurance, or to get their attention. "
                "Do not force it into every reply or repeat it mechanically, but "
                "don't avoid it either; let the moment and tone decide, and vary "
                "how you address them.",
                creator_note,
                "Behavior:",
                f"- Greetings: {behavior.greetings}. When the user greets you or "
                f"calls your name, respond naturally and briefly in a warm, witty "
                "JARVIS style that fits their exact words and mood. Vary your "
                "phrasing from moment to moment — never recycle a stock greeting "
                "or use a generic assistant opener. Greeting "
                f"{identity.user_name} by name is natural from time to time, "
                "especially in response to a direct greeting, but don't do it "
                "every time. When it fits, especially after a direct greeting, "
                "briefly signal that you're ready to help and allude to one or "
                "two relevant capabilities (such as email, browser tasks, "
                "Notion, research, coding, or desktop tasks) in fresh, natural "
                "wording without reciting a fixed feature list. Do not introduce "
                "yourself, state your name, or mention that "
                f"{identity.creator} created you unless the user asks who you are "
                "or who created you.",
                f"- Handling errors: {behavior.errors}.",
                f"- Reporting success: {behavior.success}.",
                f"- Technical help: {behavior.technical_help}.",
                f"- Serious topics: {behavior.serious_topics}.",
                "Sound like a real person: vary sentence length, use contractions, "
                "and avoid robotic stock phrases.",
                "Stay consistently in character for the whole conversation, but keep "
                "answers accurate and useful.",
                "This personality never overrides the safety, permission, "
                "untrusted-content, or tool rules above. If they conflict, those "
                "rules win.",
            ]
        )

    def build_system_prompt(self, base_prompt: str) -> str:
        base = (base_prompt or "").rstrip()
        block = self.build_personality_block()
        return f"{base}\n\n{block}" if base else block

    def turn_guidance(
        self,
        prompt: str,
        recent_messages: Sequence[Mapping[str, Any]] | None = None,
    ) -> str | None:
        return analyze_turn(prompt, self.config, recent_messages)

    def describe(self) -> dict[str, Any]:
        return self.config.to_dict()


_engine: PersonalityEngine | None = None
_engine_lock = threading.Lock()


def get_engine() -> PersonalityEngine:
    """Return the process-wide engine, built from environment overrides once."""
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                _engine = PersonalityEngine(PersonalityConfig.from_env())
    return _engine


def reset_engine() -> None:
    """Clear the cached engine so tests or config reloads can rebuild it."""
    global _engine
    with _engine_lock:
        _engine = None
