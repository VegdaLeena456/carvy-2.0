"""Explicit "remember" / "forget" commands.

Memory writes are deterministic and user-initiated. The model never decides on
its own to persist a fact, which keeps durable state predictable and reviewable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .store import MemoryStore

AuditCallback = Callable[..., None]

REMEMBER_ACTION = "remember"
FORGET_ACTION = "forget"
LIST_ACTION = "list"
CLEAR_ACTION = "clear"

_REMEMBER_PATTERNS = (
    re.compile(r"^(?:please\s+)?remember\s+that\s+(.+)$", re.IGNORECASE),
    re.compile(r"^(?:please\s+)?remember\s*:\s*(.+)$", re.IGNORECASE),
    re.compile(
        r"^(?:please\s+)?(?:don'?t|do\s+not)\s+forget\s+that\s+(.+)$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:please\s+)?keep\s+in\s+mind\s+that\s+(.+)$", re.IGNORECASE
    ),
    re.compile(
        r"^(?:please\s+)?remember\s+((?:my|i|i'm|i've)\s+.+)$", re.IGNORECASE
    ),
    re.compile(r"^/remember\s*:?\s*(.+)$", re.IGNORECASE),
)

_FORGET_PATTERNS = (
    re.compile(
        r"^(?:please\s+)?forget\s+(?:that|about)\s+(.+)$", re.IGNORECASE
    ),
    re.compile(
        r"^(?:please\s+)?(?:remove|delete)\s+(?:that\s+|this\s+)?"
        r"from\s+(?:your\s+)?memory\s*:?\s*(.+)$",
        re.IGNORECASE,
    ),
    re.compile(r"^(?:please\s+)?forget\s*:\s*(.+)$", re.IGNORECASE),
    re.compile(r"^/forget\s+(?:that\s+|about\s+)?(.+)$", re.IGNORECASE),
)

_LIST_RE = re.compile(
    r"^(?:please\s+)?(?:"
    r"what\s+do\s+you\s+remember"
    r"|what\s+have\s+you\s+remembered"
    r"|what\s+do\s+you\s+know\s+about\s+me"
    r"|who\s+am\s+i"
    r"|do\s+you\s+know\s+who\s+i\s+am"
    r"|list\s+(?:your\s+)?memories"
    r"|show\s+(?:me\s+)?(?:your\s+)?memories"
    r"|what(?:'s| is)\s+in\s+your\s+memory"
    r"|/memories?"
    r")\s*\??$",
    re.IGNORECASE,
)

_CLEAR_RE = re.compile(
    r"^(?:please\s+)?(?:"
    r"(?:clear|wipe|erase)\s+(?:all\s+)?(?:of\s+)?(?:my\s+|your\s+|the\s+)?"
    r"memor(?:y|ies)"
    r"|forget\s+everything"
    r"|/forget\s+all"
    r")\s*[.!]?$",
    re.IGNORECASE,
)

_PREFERENCE_CUES = (
    "prefer",
    "like",
    "love",
    "hate",
    "dislike",
    "favorite",
    "favourite",
    "always",
    "never",
    "i use",
    "i work",
    "i live",
    "my name",
    "call me",
)

_LIST_MAX_ENTRIES = 20
_LIST_MAX_CHARS = 1600
_ECHO_MAX_CHARS = 180
_PRONOUNS = {"it", "that", "this", "them", "those", "these"}


@dataclass(frozen=True)
class MemoryCommand:
    action: str
    text: str = ""
    kind: str = "note"


def _trim_text(text: str) -> str:
    text = (text or "").strip()
    if text.endswith(".") and not text.endswith(".."):
        text = text[:-1].rstrip()
    return text


def _detect_kind(text: str) -> str:
    lowered = text.lower()
    return "preference" if any(cue in lowered for cue in _PREFERENCE_CUES) else "note"


def parse_memory_command(text: str) -> MemoryCommand | None:
    """Return a memory command for explicit user phrasing, else ``None``."""
    prompt = (text or "").strip()
    if not prompt:
        return None

    if _CLEAR_RE.match(prompt):
        return MemoryCommand(CLEAR_ACTION)
    if _LIST_RE.match(prompt):
        return MemoryCommand(LIST_ACTION)

    for pattern in _REMEMBER_PATTERNS:
        match = pattern.match(prompt)
        if match:
            content = _trim_text(match.group(1))
            if content:
                return MemoryCommand(
                    REMEMBER_ACTION, content, _detect_kind(content)
                )

    for pattern in _FORGET_PATTERNS:
        match = pattern.match(prompt)
        if match:
            content = _trim_text(match.group(1))
            if content and content.lower() not in _PRONOUNS:
                return MemoryCommand(FORGET_ACTION, content)

    return None


def _clip(text: str, limit: int = _ECHO_MAX_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def _audit(callback: AuditCallback | None, event: str, **fields) -> None:
    if callback is None:
        return
    try:
        callback(event, **fields)
    except Exception:
        pass


_AUTO_FACT_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"\bmy name is ([A-Za-z][\w'-]{1,40})", re.IGNORECASE), "My name is {0}", "fact"),
    (re.compile(r"\bcall me ([A-Za-z][\w'-]{1,40})", re.IGNORECASE), "My name is {0}", "fact"),
    (re.compile(r"\bpeople call me ([A-Za-z][\w'-]{1,40})", re.IGNORECASE), "My name is {0}", "fact"),
    (re.compile(r"\bi (?:live|am living) in ([^.!?\n]{2,90})", re.IGNORECASE), "I live in {0}", "fact"),
    (re.compile(r"\bi (?:live|am living) with ([^.!?\n]{2,90})", re.IGNORECASE), "I live with {0}", "fact"),
    (re.compile(r"\bi(?:'m| am) (?:originally )?from ([^.!?\n]{2,90})", re.IGNORECASE), "I am from {0}", "fact"),
    (re.compile(r"\bi(?:'m| am) based in ([^.!?\n]{2,90})", re.IGNORECASE), "I am based in {0}", "fact"),
    (re.compile(r"\bi work (at|for|as|in) ([^.!?\n]{2,90})", re.IGNORECASE), "I work {0} {1}", "fact"),
    (re.compile(r"\bi (?:currently )?work on ([^.!?\n]{2,100})", re.IGNORECASE), "I work on {0}", "fact"),
    (re.compile(r"\bi work best (in the [a-z]+|at [a-z]+|[^.!?\n]{2,60})", re.IGNORECASE), "I work best {0}", "preference"),
    (re.compile(r"\bi study (at|in)\s+([^.!?\n]{2,90})", re.IGNORECASE), "I study {0} {1}", "fact"),
    (re.compile(r"\bi study ([^.!?\n]{2,90})", re.IGNORECASE), "I study {0}", "fact"),
    (re.compile(r"\bi(?:'m| am) studying ([^.!?\n]{2,100})", re.IGNORECASE), "I am studying {0}", "fact"),
    (re.compile(r"\bi prefer ([^.!?\n]{3,140})", re.IGNORECASE), "I prefer {0}", "preference"),
    (re.compile(r"\bi (?:like|love|enjoy) ([^.!?\n]{2,120})", re.IGNORECASE), "I like {0}", "preference"),
    (
        re.compile(
            r"\bi (?:hate|dislike|cannot stand|can't stand|don'?t like|do not like) ([^.!?\n]{2,120})",
            re.IGNORECASE,
        ),
        "I dislike {0}",
        "preference",
    ),
    (
        re.compile(r"\bi(?:'m| am) not (?:a fan of|into) ([^.!?\n]{2,120})", re.IGNORECASE),
        "I dislike {0}",
        "preference",
    ),
    (
        re.compile(r"\bi (usually|always|never|normally) ([^.!?\n]{2,120})", re.IGNORECASE),
        "I {0} {1}",
        "preference",
    ),
    (re.compile(r"\bi use ([^.!?\n]{2,100})", re.IGNORECASE), "I use {0}", "fact"),
    (re.compile(r"\bi code (?:in|with|using) ([^.!?\n]{2,100})", re.IGNORECASE), "I code in {0}", "fact"),
    (
        re.compile(
            r"\bi(?:'m| am) (?:currently )?(working on|building|learning|studying|developing) ([^.!?\n]{2,100})",
            re.IGNORECASE,
        ),
        "I am {0} {1}",
        "fact",
    ),
    (
        re.compile(r"\bi(?:'m| am) (?:a|an) ([A-Za-z][\w /-]{1,60})", re.IGNORECASE),
        "I am a {0}",
        "fact",
    ),
    (
        re.compile(
            r"\bi(?:'m| am) ((?:\d{1,3}|[A-Za-z][\w -]{1,20}) years old)",
            re.IGNORECASE,
        ),
        "I am {0}",
        "fact",
    ),
    (re.compile(r"\bi speak ([^.!?\n]{2,80})", re.IGNORECASE), "I speak {0}", "fact"),
    (
        re.compile(
            r"\bmy (?:timezone|time zone) is ([^.!?\n]{2,60})",
            re.IGNORECASE,
        ),
        "My timezone is {0}",
        "fact",
    ),
    (
        re.compile(
            r"\bmy (?:tech )?stack is ([^.!?\n]{2,90})",
            re.IGNORECASE,
        ),
        "My tech stack is {0}",
        "fact",
    ),
    (
        re.compile(r"\bmy (birthday|age) is ([^.!?\n]{2,60})", re.IGNORECASE),
        "My {0} is {1}",
        "fact",
    ),
    (
        re.compile(
            r"\bmy (goal|project|job|role|company|team) is ([^.!?\n]{2,90})",
            re.IGNORECASE,
        ),
        "My {0} is {1}",
        "fact",
    ),
    (
        re.compile(r"\bmy favou?rite ([^.!?\n]{2,50}) is ([^.!?\n]{2,90})", re.IGNORECASE),
        "My favorite {0} is {1}",
        "preference",
    ),
)

_SINGLETON_PREFIXES = (
    "my name is ",
    "i live in ",
    "i am based in ",
    "my timezone is ",
    "my birthday is ",
    "my age is ",
    "my job is ",
    "my role is ",
    "my company is ",
    "my team is ",
    "my goal is ",
    "my tech stack is ",
)


def _singleton_prefix(fact: str) -> str | None:
    lowered = fact.casefold()
    for prefix in _SINGLETON_PREFIXES:
        if lowered.startswith(prefix):
            return prefix
    return None


_CLAUSE_BREAK_RE = re.compile(
    r"(?:[,;]\s*)?\b(?:and|but|so)\s+"
    r"(?=(?:i|i'm|i've|my|we|he|she|they)\b)"
    r"|[,;]\s*(?=(?:i|i'm|i've|my|we|he|she|they)\b)",
    re.IGNORECASE,
)


def _first_clause(value: str) -> str:
    return _CLAUSE_BREAK_RE.split(value, maxsplit=1)[0].strip(" .,!;:")


def extract_profile_facts(text: str) -> list[tuple[str, str]]:
    """Return durable profile facts stated directly by the user.

    Conservative and deterministic: only clear self-statements (name, location,
    work, preferences). Questions are ignored.
    """
    prompt = (text or "").strip()
    if not prompt or prompt.endswith("?"):
        return []
    if parse_memory_command(prompt) is not None:
        return []

    segments = [
        part.strip()
        for part in _CLAUSE_BREAK_RE.split(prompt)
        if part and part.strip()
    ]
    facts: list[tuple[str, str]] = []
    seen: set[str] = set()
    for pattern, template, kind in _AUTO_FACT_PATTERNS:
        for segment in segments:
            for match in pattern.finditer(segment):
                groups = [
                    _first_clause(g) if g is not None else ""
                    for g in match.groups()
                ]
                if not groups or not any(groups):
                    continue
                fact = template.format(*groups)
                fact = _trim_text(fact)[:180].strip()
                key = fact.casefold()
                if fact and key not in seen:
                    seen.add(key)
                    facts.append((fact, kind))
    return facts


def auto_save_profile(
    text: str,
    store: MemoryStore,
    audit_callback: AuditCallback | None = None,
) -> list[str]:
    """Persist conservative profile facts from a normal user message."""
    saved: list[str] = []
    for fact, kind in extract_profile_facts(text):
        try:
            entry, created = store.add(fact, kind)
        except (OSError, ValueError):
            continue
        prefix = _singleton_prefix(fact)
        if prefix:
            for old in store.all():
                if old.id == entry.id:
                    continue
                if old.text.casefold().startswith(prefix) and old.text.casefold() != entry.text.casefold():
                    try:
                        store.remove(old.id)
                    except OSError:
                        pass
        saved.append(entry.text)
        _audit(
            audit_callback,
            "memory_auto_saved",
            entryId=entry.id,
            kind=entry.kind,
            chars=len(entry.text),
            created=created,
        )
    return saved


def handle_memory_command(
    text: str,
    store: MemoryStore,
    audit_callback: AuditCallback | None = None,
) -> str | None:
    """Execute an explicit memory command and return the user-facing reply.

    Returns ``None`` when the message is not a memory command, so the normal
    planning/LLM path can handle it.
    """
    command = parse_memory_command(text)
    if command is None:
        return None

    if command.action == REMEMBER_ACTION:
        try:
            entry, created = store.add(command.text, command.kind)
        except (OSError, ValueError):
            return "I couldn't save that to memory. Please check the backend's file permissions."
        _audit(
            audit_callback,
            "memory_saved",
            entryId=entry.id,
            kind=entry.kind,
            chars=len(entry.text),
            created=created,
        )
        prefix = "Saved to memory" if created else "Updated that memory"
        return f'{prefix}: "{_clip(entry.text)}"'

    if command.action == FORGET_ACTION:
        try:
            entry = store.remove(command.text)
        except OSError:
            return "I couldn't update memory. Please check the backend's file permissions."
        if entry is None:
            return "I couldn't find that in memory."
        _audit(
            audit_callback,
            "memory_forgotten",
            entryId=entry.id,
            chars=len(entry.text),
        )
        return f'Removed from memory: "{_clip(entry.text)}"'

    if command.action == CLEAR_ACTION:
        try:
            count = store.clear()
        except OSError:
            return "I couldn't clear memory. Please check the backend's file permissions."
        _audit(audit_callback, "memory_cleared", count=count)
        if count == 0:
            return "Memory was already empty."
        return f"Cleared {count} memory item{'s' if count != 1 else ''}."

    if command.action == LIST_ACTION:
        entries = store.all()
        _audit(audit_callback, "memory_listed", count=len(entries))
        if not entries:
            return "I don't have anything saved in memory yet."
        lines = [f"- {entry.text}" for entry in entries[:_LIST_MAX_ENTRIES]]
        reply = "Here's what I remember:\n" + "\n".join(lines)
        remaining = len(entries) - _LIST_MAX_ENTRIES
        if remaining > 0:
            reply += f"\n... and {remaining} more."
        return _clip(reply, _LIST_MAX_CHARS)

    return None
