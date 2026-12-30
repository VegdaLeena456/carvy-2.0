"""Pure request planning: decide whether a turn needs tools or plain chat."""

from __future__ import annotations

import re
from dataclasses import dataclass

from carvy.skills import (
    DEFAULT_SKILL_CONTEXT_MAX_CHARS,
    Skill,
    default_skill_registry,
    format_skill_context,
)

BROWSER_SKILLS = {
    "browser_navigation",
    "form_filling",
    "data_extraction",
    "web_search",
    "advanced_workflows",
    "best_content_research",
}

COMPUTER_SKILLS = {"computer_control"}

COMPUTER_DISABLED_MESSAGE = (
    "Computer control is turned off in Settings. Enable 'Computer Control & "
    "Automation' to let me control apps, mouse, and keyboard on your desktop."
)

BROWSER_MODE_EMPTY_MESSAGE = (
    "Browser mode is on. Tell me what to do with your current Chrome tab."
)
BROWSER_DISABLED_MESSAGE = (
    "Browser control is turned off in Settings. Enable 'Browser Control & "
    "Automation' to let me read or control your browser."
)
EXTENSION_DISCONNECTED_MESSAGE = (
    "The Carvy Chrome extension isn't connected, so I can't see your current "
    "Chrome tab. Open Chrome, go to chrome://extensions, enable the "
    "'Carvy Browser Bridge' extension (Load unpacked from the "
    "carvy-browser-extension folder if it isn't listed), then try again."
)
GITHUB_TOKEN_MISSING_MESSAGE = "GitHub token is missing. Please check your .env file."
NOTION_TOKEN_MISSING_MESSAGE = (
    "Notion token is missing. Please add NOTION_TOKEN=ntn_... to carvy_backend/.env."
)

_WEB_APP_NAMES = (
    r"chatgpt|chat\s*gpt|claude|gemini|perplexity|copilot|openai|"
    r"twitter|facebook|instagram|reddit|tiktok|amazon|netflix|"
    r"google\s+docs|google\s+sheets|google\s+drive|github|linkedin|gmail|"
    r"youtube|figma|canva|notion|bing|duckduckgo"
)

_MEDIA_APP_NAMES = (
    r"spotify|vlc|windows\s+media\s+player|media\s+player|itunes|music\s+app"
)

BROWSER_APP_OPEN_RE = re.compile(
    r"\b(?:open|launch|start|show|bring\s+up)\s+(?:the\s+|my\s+|a\s+)?"
    r"(?:google\s+chrome|chrome|browser|web\s+browser)\b",
    re.IGNORECASE,
)

MEDIA_APP_PLAY_RE = re.compile(
    r"\b(?:play|pause|resume|unpause|stop|next|skip|previous|prev|mute|unmute)\b"
    r".{0,80}\b(?:on|in|with|using)\s+(?:the\s+)?(?:"
    + _MEDIA_APP_NAMES
    + r")\b",
    re.IGNORECASE,
)

TITLED_PLAY_RE = re.compile(
    r"^\s*(?:(?:please|carvy|hey|can\s+you|could\s+you)\s+)*"
    r"(?:play|watch)\s+(?P<title>.+?)(?:\s+for\s+me)?[\s.!?]*$",
    re.IGNORECASE,
)

TITLED_PLAY_EXCLUDE_RE = re.compile(
    r"\b(?:on|in|with|using|via)\s+(?:the\s+|my\s+|a\s+)?(?:"
    + _MEDIA_APP_NAMES
    + r"|computer|desktop|laptop|pc|paint|notepad)\b",
    re.IGNORECASE,
)

_BROWSER_PROCESS_NAMES = (
    r"chrome|google\s+chrome|edge|microsoft\s+edge|firefox|brave|opera|(?:web\s+)?browser"
)

BROWSER_INTENT_RE = re.compile(
    r"\b("
    r"open\s+(?:the\s+|this\s+|my\s+|a\s+|an\s+)?(?:website|url|page|site|browser|google|youtube|gmail|linkedin|new\s+tab|[a-z0-9-]+\.[a-z]{2,}|"
    + _WEB_APP_NAMES
    + r")"
    r"|(?:open|launch|visit|use|ask|message|prompt)\s+(?:the\s+|my\s+|a\s+|an\s+)?(?:"
    + _WEB_APP_NAMES
    + r")\b"
    r"|go\s+to\s+(?:https?://|[a-z0-9-]+\.[a-z]{2,}|(?:the\s+|my\s+|a\s+)?(?:"
    + _WEB_APP_NAMES
    + r"))"
    r"|(?:in|with|using|on)\s+(?:the\s+|my\s+)?(?:chrome|browser)\b"
    r"|search\s+(?:google|youtube|the\s+web|online|for)\b"
    r"|google\s+\S+"
    r"|youtube|gmail|linkedin"
    r"|find\s+.+\s+(?:videos?|emails?|websites?|articles?|online)"
    r"|across\s+multiple\s+(?:websites|sites|pages)"
    r"|(?:summarize|explain|describe|analy[sz]e|read)\s+(?:this|the\s+current|my\s+current|current|my)\s+(?:chrome\s+)?(?:website|page|site|article|tab)"
    r"|summarize\s+(?:this|the)\s+(?:website|page|site|article)"
    r"|read\s+(?:the\s+|this\s+|my\s+)?(?:current\s+)?(?:chrome\s+)?(?:page|tab|website|site|article)"
    r"|what(?:'s| is)\s+on\s+(?:this|my|the)\s+(?:page|tab)"
    r"|play\s+.+\s+(?:on\s+youtube|video|song|music)"
    r"|(?:pause|resume|unpause|stop|mute|unmute|seek|rewind|fast[- ]forward|fullscreen)\s+"
    r"(?:(?:the|this|that|current|my|some)\s+)?(?:video|song|music|media|audio|playback)"
    r"|(?:pause|resume|unpause|stop|mute|unmute|fullscreen|rewind|fast[- ]forward)\s+(?:it|that)\b"
    r"|(?:make|turn)\s+(?:the\s+|this\s+|that\s+|my\s+)?(?:video|song|music|media|audio|playback)\s+(?:louder|quieter|up|down)\b"
    r"|click\s+(?:on\s+|the\s+)?\S+"
    r"|scroll\s+(?:up|down)"
    r"|(?:switch|go)\s+to\s+(?:the\s+|my\s+)?(?:next|previous|prev|first|second|third|fourth|fifth|last|\d+(?:st|nd|rd|th)?)\s+tab"
    r"|close\s+(?:this|the|current)\s+tab"
    r"|reload\s+(?:the\s+)?(?:page|tab)"
    r"|type\s+.+\s+(?:in|into)\b"
    r"|fill\s+(?:in\s+|out\s+|the\s+)?\S+"
    r"|(?:type|press|click|tap|fill|submit|send|scroll|select|check|uncheck|choose|pick|copy|paste|drag|drop)\b"
    r".{0,80}\b(?:in|into|on|inside|within)\s+(?:the\s+|my\s+|a\s+)?(?:"
    + _WEB_APP_NAMES
    + r")\b"
    r"|close\s+(?:(?:the\s+)?(?:browser|chrome|edge)|it\b)"
    r"|browse(?:r)?\b"
    r")\b",
    re.IGNORECASE,
)

# Requests that specifically mean the user's own, currently-open Chrome. If the
# extension is not connected we must not silently fall back to a separate
# Playwright browser (it would read the wrong page).
CURRENT_BROWSER_RE = re.compile(
    r"("
    r"\b(?:current|this|my|active|the\s+open)\s+(?:chrome\s+)?(?:tab|page|window|website|site)\b"
    r"|\b(?:pause|resume|unpause|stop|mute|unmute|seek|rewind|fast[- ]forward|fullscreen)\s+(?:(?:the|this|that|current|my|some)\s+)?(?:video|song|music|media|audio|playback)\b"
    r"|\b(?:the|this|that|current|my|some)\s+(?:playing\s+)?(?:video|song|music|media|audio|playback)\b"
    r"|\bmy\s+chrome\b"
    r"|\bchrome\b"
    r"|\byoutube\b"
    r")",
    re.IGNORECASE,
)

GITHUB_INTENT_RE = re.compile(
    r"\b("
    r"github"
    r"|repo(?:sitory|sitories)?"
    r"|create\s+(?:a\s+)?repo"
    r"|pull\s+request"
    r"|(?:create|open|list|close|check)\s+(?:an?\s+|my\s+)?issues?"
    r"|push\s+to\s+(?:github|repo)"
    r"|commit\s+(?:to\s+)?(?:github|repo)"
    r")\b",
    re.IGNORECASE,
)

NOTION_INTENT_RE = re.compile(
    r"\b("
    r"notion"
    r"|notion\s+(?:page|database|workspace|notes?)"
    r")\b",
    re.IGNORECASE,
)

_DESKTOP_APP_NAMES = (
    r"notepad|wordpad|calculator|calc|paint|mspaint|explorer|file\s+explorer|"
    r"settings|windows\s+settings|vscode|vs\s+code|visual\s+studio\s+code|"
    r"spotify|word|excel|powerpoint|outlook|terminal|cmd|command\s+prompt|"
    r"powershell|task\s+manager|control\s+panel|snipping\s+tool|discord|"
    r"telegram|whatsapp|slack|teams|microsoft\s+teams|zoom|steam|vlc|"
    r"start\s+menu|file\s+manager|app|application|program|window"
)

_ALL_DESKTOP_APP_NAMES = _DESKTOP_APP_NAMES + r"|" + _BROWSER_PROCESS_NAMES

_EXPLICIT_DESKTOP_TARGET_NAMES = (
    r"computer|desktop|laptop|pc|screen|display|mouse|cursor|keyboard|hotkey|clipboard|"
    r"volume|brightness|sound|audio|speakers?|night\s+light|dark\s+mode|"
    r"canvas|drawing\s+(?:area|canvas)|notepad|wordpad|calculator|calc|paint|"
    r"mspaint|explorer|file\s+explorer|vscode|vs\s+code|visual\s+studio\s+code|"
    r"spotify|word|excel|powerpoint|outlook|terminal|cmd|command\s+prompt|"
    r"powershell|task\s+manager|control\s+panel|snipping\s+tool|discord|"
    r"telegram|whatsapp|slack|teams|microsoft\s+teams|zoom|steam|vlc|"
    r"start\s+menu|file\s+manager"
)

AUTOMATION_INTENT_RE = re.compile(
    r"\b("
    r"remind\s+me"
    r"|(?:set|create|add|schedule)\s+(?:a\s+|an\s+|the\s+)?(?:reminder|alarm)"
    r"|wake\s+me\s+up"
    r"|(?:run|start|execute|launch|play|do)\s+(?:my\s+|the\s+)?[\w' -]{1,60}?\s+routine"
    r"|(?:create|add|save|edit|update|delete|remove)\s+(?:a\s+|my\s+|the\s+)?(?:\w+\s+){0,4}routine"
    r")\b",
    re.IGNORECASE,
)

CLOSE_APP_DESKTOP_RE = re.compile(
    r"\b(?:close|quit|exit|kill|terminate)\s+(?:the\s+|my\s+|a\s+)?"
    r"(?:" + _ALL_DESKTOP_APP_NAMES + r")(?!\s+(?:tab|page)\b)\b",
    re.IGNORECASE,
)

LOCAL_MEDIA_RE = re.compile(
    r"\b(?:"
    r"(?:play|pause|resume|unpause|stop|next|skip|previous|prev|mute|unmute)"
    r"(?:\s+\S+){0,3}"
    r"|(?:turn|put)\s+on(?:\s+\S+){0,3}"
    r")\s+(?:music|song|songs|media|playback|playlist|track)\b",
    re.IGNORECASE,
)

BROWSER_MEDIA_CONTROL_RE = re.compile(
    r"\b(?:"
    r"(?:pause|resume|unpause|stop|mute|unmute|seek|rewind|fast[- ]forward|fullscreen)"
    r"\s+(?:(?:the|this|that|current|my|some)\s+)?(?:video|song|music|media|audio|playback)\b"
    r"|(?:make|turn)\s+(?:(?:the|this|that|current|my)\s+)?"
    r"(?:video|song|music|media|audio|playback)\s+(?:louder|quieter|up|down)\b"
    r")",
    re.IGNORECASE,
)

SYSTEM_CONTROL_RE = re.compile(
    r"\b("
    r"(?:screen|display|monitor)\s+brightness"
    r"|bright(?:en|er)|dimmer"
    r"|(?:set|change|adjust|increase|decrease|raise|lower|reduce|boost|drop|turn|put|dial)\s+"
    r"(?:(?:up|down|higher|lower)\s+)?(?:the\s+|my\s+)?"
    r"(?:volume|sound|audio|brightness|speakers?)\b"
    r"|(?:turn|put)\s+(?:the\s+)?(?:volume|sound|audio)\s+(?:up|down)\b"
    r"|(?:volume|sound|brightness)\s+(?:up|down|to|at|by|level|[0-9]+)\b"
    r"|(?:make\s+(?:it|the\s+(?:volume|sound|screen|display))\s+"
    r"(?:louder|quieter|brighter|dimmer))\b"
    r"|(?:what(?:'s| is)|check|read|show|tell\s+me)\s+(?:the\s+|my\s+)?"
    r"(?:current\s+)?(?:volume|sound\s+level|brightness)\b(?!\s+(?:of|in)\b)"
    r"|(?:volume|brightness)\s+(?:is\s+)?(?:too\s+)?(?:high|low|quiet|loud|bright|dim)\b"
    r"|(?:mute|unmute)\b(?!\s+(?:(?:the|this|that|current|my|some)\s+)?"
    r"(?:video|song|music|media|audio|playback)\b)"
    r"|night\s+light|dark\s+mode|light\s+mode|system\s+theme"
    r"|lock\s+(?:the\s+|my\s+)?(?:computer|desktop|laptop|pc|workstation|screen|windows)"
    r"|(?:put\s+)?(?:the\s+|my\s+)?(?:computer|desktop|laptop|pc|windows)\s+"
    r"(?:to\s+)?(?:sleep|hibernate|restart|shut\s*down|power\s+off)"
    r"|(?:sleep|hibernate|restart|shut\s*down|power\s+off)\s+"
    r"(?:the\s+|my\s+)?(?:computer|desktop|laptop|pc|windows)"
    r")\b",
    re.IGNORECASE,
)

COMPUTER_INTENT_RE = re.compile(
    r"\b("
    r"(?:my|the|this)\s+(?:computer|desktop|laptop|pc|screen)"
    r"|computer\s+control|control\s+(?:my\s+|the\s+)?computer"
    r"|(?:move|use)\s+(?:the\s+|my\s+)?(?:mouse|cursor)"
    r"|(?:click|right-click|double-click)\s+(?:on\s+)?(?:the\s+|my\s+)?(?:desktop|computer|mouse|screen)"
    r"|(?:mouse|cursor|keyboard|hotkey|clipboard|screenshot)\b"
    r"|(?:open|launch|start|run|focus|minimize|maximize|restore|switch\s+to|bring\s+up|show|close|quit|go\s+to)\s+"
    r"(?:the\s+|my\s+|a\s+|this\s+|that\s+|current\s+)?(?:" + _ALL_DESKTOP_APP_NAMES + r")\b"
    r"|(?:click|right-click|double-click)\s+(?:on\s+)?(?:the\s+|my\s+)?(?:" + _ALL_DESKTOP_APP_NAMES + r")\b"
    r"|(?:write|type|enter|paste|put|insert|append|save|fill|edit|select|delete|copy|cut|draw|"
    r"click|right-click|double-click|scroll|drag|press|hit|move|open|use|interact\s+with|control)\b"
    r".{0,90}\b(?:in|into|on|to|inside|within|of)\s+(?:the\s+|my\s+|a\s+)?"
    r"(?:" + _DESKTOP_APP_NAMES + r"|desktop|computer|screen)\b"
    r"|(?:menu|button|toolbar|tab|text\s+box|field|dialog|document)\b.{0,60}\b"
    r"(?:in|on|of|inside)\s+(?:the\s+|my\s+)?(?:" + _DESKTOP_APP_NAMES + r")\b"
    r"|(?:type|press|click)\b.{0,50}\b(?:in|on|into)\s+(?:the\s+|my\s+)?"
    r"(?:desktop|computer|app|application|window)\b"
    r"|(?:click|type|write|paste|press|hit|select|scroll|drag)\b.{0,50}\b"
    r"(?:in|into|on|inside)\s+(?:it|that|this|the\s+window)\b"
    r"|(?:computer|desktop)\s+(?:tool|action|automation)"
    r"|\b(?:draw|sketch|doodle)\b"
    r"|paint\s+(?:a\s+|an\s+|the\s+)?(?:line|shape|circle|rectangle|square|picture|image|stroke|canvas)"
    r"|\b(?:on|in|inside)\s+(?:the\s+|a\s+|my\s+)?(?:canvas|drawing\s+(?:area|canvas|app))\b"
    r"|\bcanvas\b"
    r")\b",
    re.IGNORECASE,
)

DESKTOP_ACTION_INTENT_RE = re.compile(
    r"\b("
    r"(?:file|edit|view|format|tools|help|context|application)\s+menu"
    r"|menu\s+bar"
    r"|(?:press|hit)\s+(?:the\s+|a\s+)?(?:enter|return|escape|esc|tab|space(?:bar)?|"
    r"backspace|delete|insert|home|end|page\s+up|page\s+down|f\d{1,2}|"
    r"ctrl|control|alt|shift|win|windows)\b"
    r"|(?:select\s+all|select\s+(?:the\s+|some\s+)?(?:text|file|folder|item|files|folders))\b"
    r"|(?:copy|cut|paste)\s+(?:the\s+|this\s+|that\s+|it\b|selected\b|highlighted\b|"
    r"text\b|content\b|file\b|folder\b|item\b)"
    r"|(?:drag|drop)\s+(?:the\s+|a\s+|this\s+|that\s+|it\b|selected\b|"
    r"file\b|folder\b|icon\b|window\b|item\b|object\b)"
    r"|(?:right[- ]click|double[- ]click)\b"
    r"|(?:click|tap)\s+(?:on\s+)?(?:the\s+)?(?:taskbar|start\s+menu|system\s+tray|"
    r"title\s+bar|window\s+controls?|minimize|maximize)\b"
    r"|(?:scroll|zoom)\s+(?:the\s+)?(?:window|app|desktop|screen)\b"
    r"|(?:move|resize)\s+(?:the\s+|a\s+)?(?:window|file|folder|icon)\b"
    r")\b",
    re.IGNORECASE,
)

BROWSER_NAVIGATION_ACTION_RE = re.compile(
    r"\b(?:open|launch|go\s+to|navigate(?:\s+to)?|visit|browse(?:\s+to)?|"
    r"search|find|play|watch)\b",
    re.IGNORECASE,
)

EXPLICIT_BROWSER_RE = re.compile(
    r"\b("
    r"chrome|browser|web\s+browser|tab|page|website|site|youtube|gmail|linkedin|"
    r"google|url|current\s+tab|this\s+page|my\s+chrome|https?://|"
    r"[a-z0-9-]+\.[a-z]{2,}|" + _WEB_APP_NAMES + r")"
    r"\b",
    re.IGNORECASE,
)

EXPLICIT_DESKTOP_TARGET_RE = re.compile(
    r"\b(?:" + _EXPLICIT_DESKTOP_TARGET_NAMES + r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Plan:
    prompt: str
    use_tools: bool = False
    include_browser: bool = False
    include_github: bool = False
    include_notion: bool = False
    include_computer: bool = False
    force_browser: bool = False
    current_browser_requested: bool = False
    skills: tuple[Skill, ...] = ()
    skill_context: str | None = None
    early_message: str | None = None


def build_plan(
    prompt: str,
    *,
    browser_control_enabled: bool,
    extension_connected: bool,
    github_token: str | None,
    notion_token: str | None,
    computer_control_enabled: bool = False,
    configured_mcp_servers: tuple[str, ...] = (),
    skill_selector=default_skill_registry.select,
    skill_context_max_chars: int = DEFAULT_SKILL_CONTEXT_MAX_CHARS,
) -> Plan:
    """Build a side-effect-free plan for one user turn."""
    prompt = (prompt or "").strip()
    if not prompt:
        return Plan(prompt="")

    force_browser = False
    lower_prompt = prompt.lower()
    for prefix in ("/browser", "/chrome"):
        if lower_prompt == prefix or lower_prompt.startswith(prefix + " "):
            prompt = prompt[len(prefix) :].strip()
            force_browser = True
            break
    if not prompt:
        return Plan(prompt="", early_message=BROWSER_MODE_EMPTY_MESSAGE)

    current_browser_requested = force_browser or bool(
        CURRENT_BROWSER_RE.search(prompt)
    )
    wants_github = bool(GITHUB_INTENT_RE.search(prompt))
    wants_notion = bool(NOTION_INTENT_RE.search(prompt))
    automation_intent = bool(AUTOMATION_INTENT_RE.search(prompt))
    close_app_intent = bool(CLOSE_APP_DESKTOP_RE.search(prompt))
    explicit_browser_target = bool(EXPLICIT_BROWSER_RE.search(prompt))
    explicit_desktop_target = bool(EXPLICIT_DESKTOP_TARGET_RE.search(prompt))
    browser_media_control = bool(BROWSER_MEDIA_CONTROL_RE.search(prompt))
    local_media_intent = (
        bool(LOCAL_MEDIA_RE.search(prompt))
        and not explicit_browser_target
        and not (browser_media_control and not explicit_desktop_target)
    )
    system_control_intent = bool(SYSTEM_CONTROL_RE.search(prompt))
    media_app_play_intent = bool(MEDIA_APP_PLAY_RE.search(prompt))
    titled_play_intent = (
        bool(TITLED_PLAY_RE.match(prompt))
        and not local_media_intent
        and not system_control_intent
        and not media_app_play_intent
        and not automation_intent
        and not TITLED_PLAY_EXCLUDE_RE.search(prompt)
    )
    wants_computer = bool(
        COMPUTER_INTENT_RE.search(prompt)
        or DESKTOP_ACTION_INTENT_RE.search(prompt)
        or automation_intent
        or close_app_intent
        or local_media_intent
        or system_control_intent
        or media_app_play_intent
    )
    wants_browser = (
        force_browser
        or bool(BROWSER_INTENT_RE.search(prompt))
        or titled_play_intent
    )
    if not force_browser:
        if automation_intent or local_media_intent:
            wants_browser = False
        elif system_control_intent and not explicit_browser_target:
            wants_browser = False
        elif close_app_intent and not re.search(
            r"\b(?:tab|page|website|url|search|youtube|gmail|linkedin)\b",
            prompt,
            re.IGNORECASE,
        ):
            wants_browser = False
    # Broad browser verbs (click/type) also describe desktop actions. When a
    # desktop app is clearly named and no browser target is mentioned, keep the
    # turn on computer tools instead of attaching browser tools too.
    if (
        wants_computer
        and not force_browser
        and not explicit_browser_target
        and not wants_github
        and not wants_notion
    ):
        wants_browser = False
    # Conversely, generic keyboard/menu cues belong to the browser when the
    # prompt explicitly names a web app or browser and no desktop app is named.
    if (
        wants_browser
        and wants_computer
        and not force_browser
        and explicit_browser_target
        and not explicit_desktop_target
        and not (
            automation_intent
            or close_app_intent
            or local_media_intent
            or media_app_play_intent
        )
    ):
        wants_computer = False
    if (
        BROWSER_APP_OPEN_RE.search(prompt)
        and browser_control_enabled
        and not computer_control_enabled
        and not explicit_desktop_target
        and not wants_github
        and not wants_notion
    ):
        wants_browser = True
        wants_computer = False
    normalized_servers = {name.lower().replace("_", "-") for name in configured_mcp_servers}
    mcp_aliases = {
        "gmail": ("gmail", "google-mail", "googlemail"),
        "google-calendar": ("google-calendar", "googlecalendar", "calendar"),
        "linkedin": ("linkedin",),
    }
    configured_service_servers: list[str] = []
    for canonical, aliases in mcp_aliases.items():
        if canonical == "google-calendar":
            mentioned = bool(re.search(r"\b(?:google\s+)?calendar\b", lower_prompt))
        else:
            mentioned = bool(re.search(rf"\b{re.escape(canonical)}\b", lower_prompt))
        if mentioned and normalized_servers.intersection(aliases):
            configured_service_servers.append(canonical)
    uses_configured_mcp = bool(configured_service_servers)
    selected_skills = list(skill_selector(prompt))
    include_browser = wants_browser
    include_computer = wants_computer

    if include_browser and not browser_control_enabled:
        if uses_configured_mcp and not force_browser:
            include_browser = False
        else:
            return Plan(prompt=prompt, early_message=BROWSER_DISABLED_MESSAGE)

    if include_computer and not computer_control_enabled:
        return Plan(prompt=prompt, early_message=COMPUTER_DISABLED_MESSAGE)

    # Skill scoring is advisory: a broad trigger like "write" or "open" must
    # never expose tools the planner did not actually route to.
    if not include_browser:
        selected_skills = [
            skill for skill in selected_skills if skill.name not in BROWSER_SKILLS
        ]
    if not include_computer:
        selected_skills = [
            skill for skill in selected_skills if skill.name not in COMPUTER_SKILLS
        ]
    selected_names = {skill.name for skill in selected_skills}
    if include_browser and "browser_navigation" not in selected_names:
        browser_skill = default_skill_registry.get("browser_navigation")
        if browser_skill is not None:
            selected_skills.append(browser_skill)
            selected_names.add(browser_skill.name)
    if include_computer and "computer_control" not in selected_names:
        computer_skill = default_skill_registry.get("computer_control")
        if computer_skill is not None:
            selected_skills.append(computer_skill)
            selected_names.add(computer_skill.name)

    use_tools = (
        wants_github
        or wants_notion
        or include_browser
        or include_computer
        or uses_configured_mcp
    )
    if not use_tools:
        # Tool instructions in a plain-chat turn would tell the model to call
        # tools that are not exposed. Keep only chat-compatible skills.
        selected_skills = [
            skill for skill in selected_skills if skill.mode != "tools"
        ]

    if (
        include_browser
        and current_browser_requested
        and not extension_connected
        and not uses_configured_mcp
        and not BROWSER_NAVIGATION_ACTION_RE.search(prompt)
    ):
        return Plan(
            prompt=prompt,
            current_browser_requested=True,
            early_message=EXTENSION_DISCONNECTED_MESSAGE,
        )

    if wants_github and not github_token:
        return Plan(prompt=prompt, early_message=GITHUB_TOKEN_MISSING_MESSAGE)

    if wants_notion and not notion_token:
        return Plan(prompt=prompt, early_message=NOTION_TOKEN_MISSING_MESSAGE)

    skill_context = format_skill_context(
        selected_skills, max_chars=skill_context_max_chars
    )

    return Plan(
        prompt=prompt,
        use_tools=use_tools,
        include_browser=include_browser,
        include_github=wants_github,
        include_notion=wants_notion,
        include_computer=include_computer,
        force_browser=force_browser,
        current_browser_requested=current_browser_requested,
        skills=tuple(selected_skills),
        skill_context=skill_context,
    )
