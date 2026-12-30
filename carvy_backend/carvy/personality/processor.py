"""Turn model text into clean, natural speech for Edge-TTS."""

from __future__ import annotations

import re

_MARKDOWN = re.compile(r"[*`#>~]+")
_EMOJI = re.compile(r"[\U00010000-\U0010ffff]")
# Keep combining/skin-tone and common emoji ranges that live in the BMP.
_EMOJI_BMP = re.compile(r"[\u2600-\u27BF\uFE0F]")
_LIST_PREFIX = re.compile(r"(?m)^\s*[-+*]\s+")
_MARKDOWN_LINK = re.compile(
    r"\[([^\]]+)\]\((https?://[^)\s]+)\)", re.IGNORECASE
)
_URL = re.compile(r"<?(?:https?://|www\.)[^\s<>]+>?", re.IGNORECASE)
_DUPLICATE_LINK_PHRASE = re.compile(
    r"(?i)\b(here(?:'s| is)\s+(?:the|your)?\s*"
    r"(?:[A-Za-z0-9&.'-]+\s+)?link)\s*[:,-]\s*"
    r"the(?:\s+[A-Za-z0-9&.'-]+)?\s+link\b"
)
_LABELED_LINK_PHRASE = re.compile(
    r"(?i)\b(link)\s*[:,-]\s*the(?:\s+[A-Za-z0-9&.'-]+)?\s+link\b"
)
_ONLY_LINK_PHRASE = re.compile(
    r"(?i)^the(?:\s+[A-Za-z0-9&.'-]+)?\s+link[.!?;:]*$"
)
_MULTISPACE = re.compile(r"\s+")


def _link_label(url: str) -> str:
    host_match = re.match(r"^(?:https?://)?(?:www\.)?([^/:?#]+)", url, re.I)
    host = (host_match.group(1) if host_match else "").lower()
    if host == "youtu.be" or host.endswith("youtube.com"):
        return "YouTube"
    if host.endswith("github.com"):
        return "GitHub"
    if host.endswith("linkedin.com"):
        return "LinkedIn"
    if host.endswith("notion.so") or host.endswith("notion.site"):
        return "Notion"
    if host.endswith("google.com"):
        return "Google"
    return ""


def _link_phrase(url: str) -> str:
    label = _link_label(url)
    return f"the {label} link" if label else "the link"


def _clean_url_match(match: re.Match[str]) -> str:
    raw = match.group(0).strip("<>")
    trailing = ""
    while raw and raw[-1] in ".,;:!?)]}":
        trailing = raw[-1] + trailing
        raw = raw[:-1]
    return _link_phrase(raw) + trailing


def _clean_markdown_link(match: re.Match[str]) -> str:
    label = match.group(1).strip()
    if not label or _URL.search(label) or label.lower() in {"link", "here", "url"}:
        return _link_phrase(match.group(2))
    return label
_REPLACEMENTS = (
    ("e.g.", "for example"),
    ("i.e.", "that is"),
    ("vs.", "versus"),
    ("&", " and "),
)


class ResponseProcessor:
    """Cleans formatting so the spoken reply sounds natural."""

    def clean_for_speech(self, text: str) -> str:
        cleaned = "" if text is None else str(text)
        cleaned = _MARKDOWN_LINK.sub(_clean_markdown_link, cleaned)
        cleaned = _URL.sub(_clean_url_match, cleaned)
        cleaned = _LIST_PREFIX.sub("", cleaned)
        cleaned = _MARKDOWN.sub("", cleaned)
        cleaned = _EMOJI.sub("", cleaned)
        cleaned = _EMOJI_BMP.sub("", cleaned)
        for source, replacement in _REPLACEMENTS:
            cleaned = cleaned.replace(source, replacement)
        cleaned = _DUPLICATE_LINK_PHRASE.sub(r"\1", cleaned)
        cleaned = _LABELED_LINK_PHRASE.sub(r"\1", cleaned)
        cleaned = _MULTISPACE.sub(" ", cleaned).strip()
        if _ONLY_LINK_PHRASE.match(cleaned):
            cleaned = f"Here is {cleaned.rstrip('.!?;:')}."
        return cleaned

    def process(self, text: str) -> str:
        """Clean text and give it a speakable sentence ending."""
        cleaned = self.clean_for_speech(text)
        if cleaned and cleaned[-1] not in ".!?;:":
            cleaned += "."
        return cleaned

    def split_sentences(self, text: str) -> list[str]:
        """Split text on sentence boundaries, keeping the terminators."""
        parts = re.split(r"(?<=[.!?])\s+|\n+", text or "")
        return [part.strip() for part in parts if part.strip()]
