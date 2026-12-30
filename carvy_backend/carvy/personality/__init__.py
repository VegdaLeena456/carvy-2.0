"""Carvy's personality engine: identity, tone, response, and voice profile."""

from carvy.personality.awareness import analyze_turn
from carvy.personality.behavior import BehaviorRules
from carvy.personality.communication import CommunicationStyle
from carvy.personality.config import CARVY_PERSONALITY, PersonalityConfig
from carvy.personality.engine import PersonalityEngine, get_engine, reset_engine
from carvy.personality.identity import Identity
from carvy.personality.processor import ResponseProcessor
from carvy.personality.voice import VoiceProfile

__all__ = [
    "BehaviorRules",
    "CARVY_PERSONALITY",
    "CommunicationStyle",
    "Identity",
    "PersonalityConfig",
    "PersonalityEngine",
    "ResponseProcessor",
    "VoiceProfile",
    "analyze_turn",
    "get_engine",
    "reset_engine",
]
