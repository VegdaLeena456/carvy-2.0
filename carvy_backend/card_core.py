import sounddevice as sd
import numpy as np
from faster_whisper import WhisperModel
import asyncio
from contextlib import AsyncExitStack
from contextvars import ContextVar
import json
import os
import re
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from scipy.io.wavfile import write
import edge_tts

from browser_extension import extension_manager
from carvy.agents import CarvyOrchestrator, delegate_worker_tool
from carvy.brain import TaskExecutor, TaskState, build_task
from carvy.brain.recovery import RetryPolicy
from carvy.core import audit, automation
from carvy.core.assistant import Assistant
from carvy.core.config import AppSettings, LLMSettings, get_settings
from carvy.core.context import build_context, current_time_context, runtime_context
from carvy.core.conversation import Conversation, build_system_prompt
from carvy.core.emotion import infer_emotion
from carvy.core.planner import (
    BROWSER_INTENT_RE as _BROWSER_INTENT_RE,
    CURRENT_BROWSER_RE as _CURRENT_BROWSER_RE,
    GITHUB_INTENT_RE as _GITHUB_INTENT_RE,
    NOTION_INTENT_RE as _NOTION_INTENT_RE,
    build_plan,
)
from carvy.core.tool_loop import run_tool_loop
from carvy.llm.errors import (
    exception_text as _exception_text,
    is_context_error as _is_context_error,
    is_offline_error as _is_offline_error,
)
from carvy.llm.base import LLMProvider
from carvy.llm.fallback import FallbackProvider
from carvy.llm.ollama import OllamaProvider
from carvy.llm.openrouter import OpenRouterProvider
from carvy.memory import MemoryStore, auto_save_profile, handle_memory_command
from carvy.tools.base import ToolRegistry
from carvy.tools.computer import computer_tool_specs, run_routine
from carvy.tools.extension import (
    EXTENSION_ACTIONS as _EXTENSION_ACTIONS,
    EXTENSION_TOOL_SPECS as _EXTENSION_TOOL_SPECS,
    call_extension_tool as _call_extension_tool,
    extension_tool_specs,
)
from carvy.tools.mcp import (
    MCPManager,
    configured_mcp_server_names,
    configured_mcp_server_specs,
    get_browser_mcp,
    github_server_spec,
    mcp_tool_specs,
    notion_server_spec,
    shutdown_browser_mcp,
)
from carvy.tools.messages import (
    clean_tool_arguments,
    compact_tool_messages as _compact_tool_messages,
    extract_tool_text as _extract_tool_text,
    truncate_tool_text as _truncate_tool_text,
)
from context_reader import load_permissions
from carvy.tools.notion import (
    NOTION_MUTATION_TOOLS,
    NOTION_TOOL_ALLOWLIST,
    normalize_notion_arguments as _normalize_notion_arguments,
    verification_hint as _notion_verification_hint,
)
from carvy.personality import get_engine

# Windows consoles often default to cp1252, which cannot encode characters such
# as the arrow glyphs printed below and would crash the backend at import time.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ====================== SETTINGS ======================
SAMPLE_RATE = 16000
RECORD_SECONDS = 6
WHISPER_MODEL_SIZE = "base"

_settings: AppSettings = get_settings()
_engine = get_engine()
OLLAMA_HOST = _settings.llm.host
OLLAMA_MODEL = _settings.llm.model
OLLAMA_RETRIES = _settings.llm.retries

# Context / tool limits.
# Large MCP tool schemas (Notion's 24 OpenAPI tools are ~20k tokens) plus big
# tool results can overflow num_ctx. When that happens Ollama truncates the
# oldest messages (including the user query) and the Qwen3.5 chat template
# raises "No user query found in messages". Give the model more room and cap
# how much of each tool result we echo back.
OLLAMA_NUM_CTX = _settings.llm.num_ctx
TOOL_RESULT_MAX_CHARS = _settings.llm.tool_result_max_chars

# The persistent browser MCP client now lives in carvy/tools/mcp.py.

# ===== edge-tts settings (driven by the personality voice profile) =====
VOICE = _engine.config.voice.voice
TTS_MIN_CHARS = _engine.config.voice.min_chars
# ======================================================================

# Conversation Memory
# The CLI uses this default conversation. Each WebSocket client creates its own
# Conversation and passes it explicitly, so sessions never share history.
_default_conversation = Conversation(
    build_system_prompt(), max_messages=_settings.history_max_messages
)

_memory_store: MemoryStore | None = None


def get_memory_store() -> MemoryStore:
    """Return the process-wide store shared by every session and the CLI."""
    global _memory_store
    if _memory_store is None:
        _memory_store = MemoryStore(
            path=_settings.memory_path or None,
            max_entries=_settings.memory_max_entries,
        )
    return _memory_store


def _resolve_memory(memory: MemoryStore | None) -> MemoryStore | None:
    if memory is not None:
        return memory
    if not _settings.memory_enabled:
        return None
    return get_memory_store()


def clear_history():
    """Reset the CLI/default conversation while preserving the system prompt."""
    _default_conversation.clear()


def add_to_history(role: str, content: str):
    """Add one message to the default conversation."""
    _default_conversation.add(role, content)


def trim_history(max_messages=12):
    """Keep the system prompt + only the last N messages."""
    _default_conversation.trim(max_messages)


_whisper_model: WhisperModel | None = None
_whisper_lock = threading.Lock()
_provider: LLMProvider | None = None


def get_whisper() -> WhisperModel:
    """Load the local STT model lazily so the API can start without it."""
    global _whisper_model
    if _whisper_model is None:
        with _whisper_lock:
            if _whisper_model is None:
                _whisper_model = WhisperModel(
                    WHISPER_MODEL_SIZE, device="cpu", compute_type="int8"
                )
    return _whisper_model


def build_provider(llm_settings: LLMSettings) -> LLMProvider:
    """Build the ordered provider chain (OpenRouter models, then Ollama)."""
    chain: list[tuple[str, LLMProvider]] = []
    for provider_name in llm_settings.provider_order:
        if provider_name == "openrouter":
            if not llm_settings.openrouter_api_key:
                continue
            for model in llm_settings.openrouter_models:
                chain.append(
                    (
                        f"openrouter:{model}",
                        OpenRouterProvider(llm_settings, model),
                    )
                )
        elif provider_name == "ollama":
            chain.append(("ollama", OllamaProvider(llm_settings)))
    if not chain:
        chain.append(("ollama", OllamaProvider(llm_settings)))
    if len(chain) == 1:
        return chain[0][1]
    return FallbackProvider(
        chain,
        provider_timeout_seconds=llm_settings.provider_timeout_seconds,
        stream_first_token_timeout_seconds=llm_settings.stream_first_token_timeout_seconds,
    )


def get_provider() -> LLMProvider:
    """Return the process-wide provider (clients are per event loop inside)."""
    global _provider
    if _provider is None:
        _provider = build_provider(_settings.llm)
    return _provider

# ====================== TTS CONNECTION ======================

# tts_client = None       # the Gradio client, created once
# tts_api_name = None     # the endpoint we will call
# tts_n_inputs = 4        # how many inputs that endpoint takes


# def _find_tts_endpoint(client):
#     """Look at the Gradio app and pick the endpoint that generates speech."""
#     if TTS_API_NAME:
#         return TTS_API_NAME, 4

#     info = client.view_api(return_format="dict", print_info=False)
#     endpoints = info.get("named_endpoints", {})

#     # Prefer an endpoint that takes text + language + speaker (+ optional instruct)
#     for name, spec in endpoints.items():
#         params = [p.get("parameter_name", "").lower() for p in spec.get("parameters", [])]
#         if len(params) >= 3 and any("text" in p for p in params):
#             return name, len(params)

#     # Fallback: first endpoint with 3 or more inputs
#     for name, spec in endpoints.items():
#         if len(spec.get("parameters", [])) >= 3:
#             return name, len(spec["parameters"])

#     raise RuntimeError(f"No suitable endpoint found. Available: {list(endpoints)}")


# def init_tts():
#     """Connect to the local Gradio TTS demo. Returns True when ready."""
#     global tts_client, tts_api_name, tts_n_inputs
#     try:
#         tts_client = Client(TTS_URL, verbose=False)
#         tts_api_name, tts_n_inputs = _find_tts_endpoint(tts_client)
#         print(f"Qwen3-TTS connected! Using endpoint {tts_api_name} ({tts_n_inputs} inputs)")
#         return True
#     except Exception as e:
#         print("Warning: Could not connect to the Qwen3-TTS demo →", e)
#         print(f"         Is qwen-tts-demo running at {TTS_URL}?")
#         return False


def record_audio(duration=RECORD_SECONDS):
    print("Listening... (speak now)")
    audio = sd.rec(
        int(duration * SAMPLE_RATE),
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype='float32'
    )
    sd.wait()
    return audio.flatten()


def transcribe(audio):
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        temp_path = f.name

    write(temp_path, SAMPLE_RATE, (audio * 32767).astype(np.int16))

    try:
        segments, _ = get_whisper().transcribe(temp_path, language="en")
        text = " ".join([seg.text for seg in segments]).strip()
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
    return text


# ====================== TEXT-TO-SPEECH(qwen tts) ======================

# def fetch_audio(text: str):
#     """Call the local Gradio demo. Returns (samples, sample_rate) or None."""
#     try:
#         args = [text, TTS_LANGUAGE, TTS_SPEAKER, ""][:tts_n_inputs]
#         result = tts_client.predict(*args, api_name=tts_api_name)

#         # Result is usually (audio, status). Audio may be a path or a dict.
#         audio = result[0] if isinstance(result, (list, tuple)) else result
#         if isinstance(audio, dict):
#             audio = audio.get("path") or audio.get("value")

#         if audio and os.path.exists(audio):
#             data, fs = sf.read(audio)
#             return data, fs

#         print("Qwen3-TTS returned no audio file:", result)
#         return None
#     except Exception as e:
#         print("Qwen3-TTS request failed:", e)
#         return None


# def play_audio(data, fs):
#     sd.play(data, fs)
#     sd.wait()


# def clean_for_speech(text: str) -> str:
#     """Remove things that sound strange when read aloud (markdown symbols, emojis)."""
#     text = re.sub(r'[*`#>~]+', '', text)
#     text = re.sub(r'[\U00010000-\U0010ffff]', '', text)   # emojis
#     text = re.sub(r'\s+', ' ', text)
#     return text.strip()

# ====================== TEXT-TO-SPEECH (edge-tts) ======================

def clean_for_speech(text: str) -> str:
    """Remove markdown and emojis so the voice sounds natural."""
    return _engine.processor.clean_for_speech(text)


def _audio_duration_seconds(path: str) -> float:
    """Return decoded container duration in seconds, or 0.0 when unreadable."""
    try:
        import av

        container = av.open(path)
        try:
            if container.duration:
                return max(0.0, float(container.duration) / float(av.time_base))
            for stream in container.streams:
                if stream.type == "audio" and stream.duration and stream.time_base:
                    return max(0.0, float(stream.duration * stream.time_base))
        finally:
            container.close()
    except Exception:
        return 0.0
    return 0.0


def _speech_rate_factor(rate: str) -> float:
    match = re.search(r"([+-]?\d+(?:\.\d+)?)\s*%", str(rate or ""))
    percent = float(match.group(1)) if match else 0.0
    return max(0.6, min(2.0, 1.0 + percent / 100.0))


def _minimum_expected_speech_seconds(text: str, rate: str) -> float:
    """Conservative lower bound used to spot an abruptly truncated MP3."""
    words = len(re.findall(r"[A-Za-z0-9']+", text))
    chars = len(re.sub(r"\s+", "", text))
    if not words or not chars:
        return 0.0
    normal_seconds = max(words / 2.7, chars / 12.0) / _speech_rate_factor(rate)
    return max(0.4, normal_seconds * 0.72)


_speech_style: ContextVar[tuple[str | None, float | None] | None] = ContextVar(
    "carvy_speech_style", default=None
)


def set_speech_style(emotion: str | None = None, intensity: float | None = None):
    return _speech_style.set((emotion, intensity) if emotion else None)


def reset_speech_style(token) -> None:
    _speech_style.reset(token)


async def generate_speech(text: str) -> str | None:
    """Generate a complete MP3 file with edge-tts and return the temporary path.

    edge-tts can end its websocket stream cleanly when the service closes it
    early, producing a valid-looking but truncated MP3. We check the decoded
    duration against the text length, retry suspicious files, and keep the
    longest result if every attempt looks short.
    """
    profile = _engine.config.voice
    text = _engine.processor.process(text)
    if not text:
        return None

    emotion, intensity = _speech_style.get() or infer_emotion("", text)
    kwargs = profile.speech_kwargs(emotion=emotion, intensity=intensity)
    voice_name = kwargs.pop("voice")
    rate = kwargs["rate"]
    required_seconds = _minimum_expected_speech_seconds(text, rate)
    best_path: str | None = None
    best_duration = 0.0
    last_error: Exception | None = None

    for attempt in range(3):
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            temp_path = f.name
        try:
            communicate = edge_tts.Communicate(text, voice_name, **kwargs)
            await communicate.save(temp_path)
            if os.path.getsize(temp_path) <= 0:
                raise RuntimeError("edge-tts returned an empty audio file")
            duration = _audio_duration_seconds(temp_path)
            if duration <= 0:
                raise RuntimeError("edge-tts returned unreadable audio")
            if duration > best_duration:
                if best_path:
                    try:
                        os.unlink(best_path)
                    except OSError:
                        pass
                best_path = temp_path
                best_duration = duration
            else:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
            if required_seconds:
                if best_duration >= required_seconds:
                    return best_path
                last_error = RuntimeError(
                    "edge-tts audio may be truncated "
                    f"({best_duration:.2f}s < {required_seconds:.2f}s)"
                )
            else:
                return best_path
        except asyncio.CancelledError:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            if best_path:
                try:
                    os.unlink(best_path)
                except OSError:
                    pass
            raise
        except Exception as e:
            last_error = e
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        if attempt < 2:
            await asyncio.sleep(0.35 * (attempt + 1))

    if best_path:
        if required_seconds and best_duration < required_seconds:
            print(
                "edge-tts: using longest available audio after retries "
                f"({best_duration:.2f}s < {required_seconds:.2f}s)"
            )
        return best_path
    print("edge-tts failed:", last_error)
    return None


async def play_mp3(path: str):
    """Play an MP3 file using Windows MediaPlayer via PowerShell."""
    safe_path = path.replace("\\", "/")

    ps_command = f'''
    Add-Type -AssemblyName presentationCore
    $player = New-Object System.Windows.Media.MediaPlayer
    $player.Open([uri]"{safe_path}")
    $player.Play()
    Start-Sleep -Milliseconds 600
    while ($player.NaturalDuration.HasTimeSpan -eq $false) {{
        Start-Sleep -Milliseconds 150
    }}
    while ($player.Position -lt $player.NaturalDuration.TimeSpan) {{
        Start-Sleep -Milliseconds 150
    }}
    $player.Close()
    '''

    process = await asyncio.create_subprocess_exec(
        "powershell",
        "-Command",
        ps_command,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL
    )
    await process.wait()


_DONE = object()


class SpeechStreamer:
    """Speaks text while it is still being generated (sentence by sentence)."""

    def __init__(self):
        self.buffer = ""
        self.pending = ""
        self.text_queue = asyncio.Queue()
        self.audio_queue = asyncio.Queue()
        self.tasks = []

    def start(self):
        self.tasks = [
            asyncio.create_task(self._fetch_worker()),
            asyncio.create_task(self._play_worker()),
        ]

    def feed(self, piece: str):
        self.buffer += piece
        parts = re.split(r'(?<=[.!?])\s+|\n+', self.buffer)
        self.buffer = parts.pop()          # keep unfinished part
        for sentence in parts:
            self._add_sentence(sentence)

    def _add_sentence(self, sentence: str):
        sentence = clean_for_speech(sentence)
        if not sentence:
            return
        self.pending = f"{self.pending} {sentence}".strip()
        if len(self.pending) >= TTS_MIN_CHARS:
            self._send_pending()

    def _send_pending(self):
        if self.pending:
            self.text_queue.put_nowait(self.pending)
            self.pending = ""

    async def finish(self):
        self._add_sentence(self.buffer)
        self.buffer = ""
        self._send_pending()
        self.text_queue.put_nowait(_DONE)
        await asyncio.gather(*self.tasks)

    async def _fetch_worker(self):
        """text → edge-tts → audio path"""
        while True:
            text = await self.text_queue.get()
            if text is _DONE:
                await self.audio_queue.put(_DONE)
                return

            path = await generate_speech(text)
            await self.audio_queue.put((text, path))

    async def _play_worker(self):
        """Show text + play audio"""
        first = True
        while True:
            item = await self.audio_queue.get()
            if item is _DONE:
                return

            text, path = item
            prefix = "Carvy: " if first else ""
            print(f"{prefix}{text} ", end="", flush=True)
            first = False

            if path:
                try:
                    await play_mp3(path)
                finally:
                    try:
                        os.unlink(path)
                    except OSError:
                        pass



# class SpeechStreamer:
#     """Speaks text WHILE it is still being written.

#     feed(piece) -> call for every piece of text the model produces
#     finish()    -> call once at the end; waits until everything is spoken
#     """

#     def __init__(self):
#         self.buffer = ""                      # received text; last sentence may be unfinished
#         self.pending = ""                     # finished sentences waiting to reach TTS_MIN_CHARS
#         self.text_queue = asyncio.Queue()     # text chunks waiting for the TTS server
#         self.audio_queue = asyncio.Queue()    # audio chunks waiting for the speakers
#         self.stats = []                       # debug lines, printed at the end
#         self.tasks = []

#     def start(self):
#         """Start the two background workers."""
#         self.tasks = [
#             asyncio.create_task(self._fetch_worker()),
#             asyncio.create_task(self._play_worker()),
#         ]

#     def feed(self, piece: str):
#         """Receive a piece of text and cut off every finished sentence."""
#         self.buffer += piece
#         parts = re.split(r'(?<=[.!?])\s+|\n+', self.buffer)
#         self.buffer = parts.pop()             # last part may be unfinished, keep it
#         for sentence in parts:
#             self._add_sentence(sentence)

#     def _add_sentence(self, sentence: str):
#         sentence = clean_for_speech(sentence)
#         if not sentence:
#             return
#         self.pending = f"{self.pending} {sentence}".strip()
#         if len(self.pending) >= TTS_MIN_CHARS:
#             self._send_pending()

#     def _send_pending(self):
#         if self.pending:
#             self.text_queue.put_nowait(self.pending)
#             self.pending = ""

#     async def finish(self):
#         """The model is done: flush leftover text, then wait until all audio has played."""
#         self._add_sentence(self.buffer)       # the last sentence has no space after it
#         self.buffer = ""
#         self._send_pending()
#         self.text_queue.put_nowait(_DONE)
#         await asyncio.gather(*self.tasks)
#         for line in self.stats:
#             print(line)

#     async def _fetch_worker(self):
#         """text_queue -> TTS server -> audio_queue"""
#         while True:
#             text = await self.text_queue.get()
#             if text is _DONE:
#                 await self.audio_queue.put(_DONE)
#                 return

#             audio = None
#             if tts_ready:
#                 started = time.time()
#                 audio = await asyncio.to_thread(fetch_audio, text)
#                 if audio is not None:
#                     data, fs = audio
#                     self.stats.append(
#                         f"[tts] {len(text)} chars: {time.time() - started:.1f}s to generate, "
#                         f"{len(data) / fs:.1f}s of audio"
#                     )
#             await self.audio_queue.put((text, audio))

#     async def _play_worker(self):
#         """audio_queue -> screen + speakers (text appears exactly when its voice starts)"""
#         first = True
#         while True:
#             item = await self.audio_queue.get()
#             if item is _DONE:
#                 return
#             text, audio = item

#             # show the text now, right as its audio begins
#             prefix = "Carvy: " if first else ""
#             print(f"{prefix}{text} ", end="", flush=True)
#             first = False

#             if audio is None:
#                 continue                      # no audio for this chunk, text was still shown
#             data, fs = audio
#             try:
#                 await asyncio.to_thread(play_audio, data, fs)
#             except Exception as e:
#                 print("\nAudio playback failed:", e)


async def speak(text: str):
    """Speak a short fixed message (e.g. Goodbye)."""
    streamer = SpeechStreamer()
    streamer.start()
    streamer.feed(text)
    await streamer.finish()
    print()

_DONE = object()   # a unique "no more items" marker for the queues


# ====================== TOOLS + LLM ======================

# Argument cleaning, MCP text extraction, and truncation live in
# carvy/tools/messages.py and are imported above for compatibility.


# Notion allowlists and argument repair live in carvy/tools/notion.py.

# Chrome extension schemas and adapters live in carvy/tools/extension.py.

_BROWSER_FALLBACK_NOTE = (
    "Browser fallback: the Carvy Chrome extension is not connected, so the "
    "exposed browser tools control a separate Playwright Chrome profile, not "
    "the user's current Chrome tabs. Use those tools directly, verify the "
    "result by reading the page, and never claim access to the user's current "
    "tab."
)

# Compatibility aliases for callers that imported these helpers from card_core.
_get_browser_mcp = get_browser_mcp
_EXTENSION_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": parameters,
        },
    }
    for name, description, parameters in _EXTENSION_TOOL_SPECS
]


def _browser_control_enabled() -> bool:
    """Browser tools stay off unless Settings explicitly grants control."""
    try:
        return load_permissions().get("browserControl") is True
    except Exception:
        return False


def _computer_control_enabled() -> bool:
    """Desktop tools stay off unless Settings explicitly grants control."""
    try:
        return load_permissions().get("computerControl") is True
    except Exception:
        return False


def _automation_commands_enabled() -> bool:
    try:
        permissions = load_permissions()
        return (
            permissions.get("computerControl") is True
            and permissions.get("reminders") is True
        )
    except Exception:
        return False


def _format_reminder_time(timestamp_ms: int) -> str:
    try:
        return time.strftime(
            "%a %b %d, %I:%M %p", time.localtime(int(timestamp_ms) / 1000.0)
        ).replace(" 0", " ")
    except Exception:
        return ""


async def _handle_automation_command(
    prompt: str, approval_callback=None
) -> str | None:
    if not _automation_commands_enabled():
        return None
    reminder_spec = automation.parse_reminder_command(prompt)
    if reminder_spec is not None:
        try:
            item = automation.create_reminder(
                reminder_spec["title"],
                reminder_spec["at"],
                kind=reminder_spec["kind"],
                recurrence=reminder_spec["recurrence"],
            )
        except ValueError as exc:
            return f"I couldn't save that reminder: {exc}"
        display = _format_reminder_time(item["at"])
        if item["kind"] == "alarm":
            recurrence_note = {
                "daily": " every day",
                "weekdays": " on weekdays",
            }.get(item["recurrence"], " once")
            return f"Alarm set for {display}{recurrence_note}."
        return f"Okay, I'll remind you to {item['title']} on {display}."
    routine_name = automation.parse_routine_command(prompt)
    if routine_name is None:
        return None
    routine = automation.get_routine(routine_name)
    if routine is None:
        return f"I couldn't find a routine named {routine_name!r}."
    confirmed = False
    if automation.has_dangerous_steps(routine):
        if approval_callback is None:
            return (
                f"Routine {routine['name']!r} includes sensitive steps and needs "
                "confirmation, but approval is not available right now."
            )
        tool_ref = SimpleNamespace(name="computer_run_routine", source="computer")
        try:
            decision = await approval_callback(
                tool_ref,
                {
                    "name": routine["name"],
                    "steps": [step.get("tool") for step in routine.get("steps", [])],
                },
            )
        except Exception:
            return (
                f"I couldn't ask for approval to run {routine['name']!r}. "
                "It was not run."
            )
        if not getattr(decision, "approved", False):
            return f"I didn't run {routine['name']!r} because it wasn't approved."
        confirmed = True
    try:
        result = await asyncio.to_thread(
            run_routine,
            routine["name"],
            confirmed,
            permissions=load_permissions(),
        )
    except Exception as exc:
        return f"I couldn't run {routine['name']!r}: {exc}"
    summary = result.get("summary") or ""
    if result.get("ok"):
        return f"Done. {routine['name']} finished. {summary}".strip()
    return f"{routine['name']} could not finish. {summary}".strip()


def _audit_tool_call(
    name: str, arguments: dict, source: str
) -> None:
    audit.record(
        "tool_call",
        tool=name,
        source=source,
        argumentKeys=sorted(arguments),
    )


def _audit_task_event(event: str, **fields) -> None:
    audit.record(event, **fields)


def _retry_policy() -> RetryPolicy:
    return RetryPolicy(
        max_retries=_settings.tool_retries,
        delay_seconds=_settings.tool_retry_delay_seconds,
        max_failure_streak=_settings.task_max_failure_streak,
    )


async def chat_with_retry(messages: list, tools=None):
    """Non-streaming chat; the provider owns retries and error mapping."""
    return await get_provider().chat(messages, tools=tools)


async def stream_reply(messages: list, on_text) -> str:
    """Ask the model for an answer and receive it piece by piece."""
    return await get_provider().stream(messages, on_text=on_text)


async def ask_with_tools(
    on_text,
    desktop_context: str | None = None,
    include_github: bool = False,
    include_notion: bool = False,
    include_browser: bool = True,
    include_computer: bool = False,
    computer_event_callback=None,
    skill_context: str | None = None,
    conversation: Conversation | None = None,
    context_max_chars: int | None = None,
    tone_context: str | None = None,
    memory_context: str | None = None,
    task: TaskState | None = None,
    approval_callback=None,
    mission_id: str | None = None,
) -> str:
    """Tool path: expose only the requested tools, then run the shared loop."""
    if include_browser and not _browser_control_enabled():
        include_browser = False
    if include_computer and not _computer_control_enabled():
        include_computer = False

    server_specs = []
    if include_github:
        token = os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN")
        if token:
            server_specs.append(github_server_spec(token))
    if include_notion:
        token = os.getenv("NOTION_TOKEN") or os.getenv("NOTION_API_KEY")
        if token:
            server_specs.append(notion_server_spec(token))
    configured_names = {name for name, _params in server_specs}
    for server_name, params in configured_mcp_server_specs():
        if server_name in configured_names:
            continue
        if server_name == "browser":
            continue
        configured_names.add(server_name)
        server_specs.append((server_name, params))

    async with AsyncExitStack() as stack:
        registry = ToolRegistry(
            audit_callback=_audit_tool_call,
            default_timeout=_settings.tool_timeout_seconds or None,
            approval_callback=approval_callback,
        )
        mcp_manager = MCPManager()
        browser_fallback_active = False

        if include_browser:
            if extension_manager.connected:
                print("→ Browser backend: Chrome extension")
                registry.extend(extension_tool_specs())
            else:
                print("→ Browser backend: Playwright MCP fallback")
                try:
                    browser_session, browser_tools = await get_browser_mcp()
                    registry.extend(
                        mcp_tool_specs(
                            browser_session,
                            browser_tools,
                            exclude={"shutdown_browser"},
                            timeout_seconds=_settings.tool_timeout_seconds or None,
                            source="browser",
                        )
                    )
                    browser_fallback_active = True
                except Exception as exc:
                    print(f"→ Browser fallback unavailable: {exc}")
                    registry.extend(extension_tool_specs())

        if include_computer:
            print("→ Computer control: enabled (virtual cursor)")
            registry.extend(
                computer_tool_specs(
                    on_event=computer_event_callback,
                    permissions=load_permissions(),
                )
            )

        for server_name, params in server_specs:
            client = await mcp_manager.open(stack, server_name, params)
            allowlist = NOTION_TOOL_ALLOWLIST if server_name == "notion" else None
            registry.extend(client.specs(allowlist=allowlist))

        provider = get_provider()
        delegate_tool = delegate_worker_tool(
            registry,
            provider=provider,
            mission_id=mission_id,
            audit_callback=_audit_task_event,
        )
        if delegate_tool is not None:
            registry.add(delegate_tool)

        print("Tools found:", registry.names)

        executor = (
            TaskExecutor(
                registry,
                task,
                retry_policy=_retry_policy(),
                audit_callback=_audit_task_event,
                mission_id=mission_id,
            )
            if task is not None
            else None
        )

        conv = conversation or _default_conversation
        messages = conv.snapshot()
        extra_context = build_context(
            tone_context,
            current_time_context(),
            runtime_context(),
            skill_context,
            memory_context,
            desktop_context,
            max_chars=context_max_chars or _settings.context_max_chars,
        )
        if browser_fallback_active:
            extra_context = (
                f"{extra_context}\n\n{_BROWSER_FALLBACK_NOTE}"
                if extra_context
                else _BROWSER_FALLBACK_NOTE
            )
        if extra_context and messages:
            messages[0]["content"] = messages[0]["content"] + "\n\n" + extra_context

        return await run_tool_loop(
            provider,
            registry,
            messages,
            on_text,
            max_tool_result_chars=TOOL_RESULT_MAX_CHARS,
            result_hint=_notion_verification_hint,
            executor=executor,
            audit_callback=_audit_task_event,
        )



def _mission_call(mission_id: str | None, method: str, *args, **kwargs):
    if not mission_id:
        return None
    try:
        from carvy.mission import get_mission_manager

        manager = get_mission_manager()
        return getattr(manager, method)(*args, **kwargs)
    except Exception:
        return None


async def ask_ollama_with_tools(
    prompt: str,
    on_text,
    desktop_context: str | None = None,
    conversation: Conversation | None = None,
    approval_callback=None,
    computer_event_callback=None,
    memory: MemoryStore | None = None,
    mission_id: str | None = None,
) -> str:
    """Main brain: plan the turn, then use plain chat or the tool path."""
    conv = conversation or _default_conversation
    store = _resolve_memory(memory)
    orchestrator = CarvyOrchestrator(mission_id=mission_id)
    _mission_call(mission_id, "set_understanding")

    if store is not None:
        memory_reply = orchestrator.handle_memory_command(
            prompt, store, audit_callback=audit.record
        )
        if memory_reply is not None:
            conv.add_user(prompt)
            conv.add_assistant(memory_reply)
            conv.trim()
            _mission_call(
                mission_id,
                "record_memory",
                message="Memory command processed",
                chars=len(memory_reply),
            )
            _mission_call(mission_id, "complete_task", summary=memory_reply[:500])
            on_text(memory_reply)
            return memory_reply

    automation_reply = await _handle_automation_command(
        prompt, approval_callback=approval_callback
    )
    if automation_reply is not None:
        conv.add_user(prompt)
        conv.add_assistant(automation_reply)
        conv.trim()
        _mission_call(mission_id, "complete_task", summary=automation_reply[:500])
        on_text(automation_reply)
        return automation_reply

    plan = build_plan(
        prompt,
        browser_control_enabled=_browser_control_enabled(),
        extension_connected=extension_manager.connected,
        github_token=os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN"),
        notion_token=os.getenv("NOTION_TOKEN") or os.getenv("NOTION_API_KEY"),
        computer_control_enabled=_computer_control_enabled(),
        configured_mcp_servers=tuple(configured_mcp_server_names()),
    )

    if plan.early_message:
        _mission_call(
            mission_id,
            "fail_task",
            plan.early_message[:500],
            category="blocked",
            retryable=False,
        )
        on_text(plan.early_message)
        return plan.early_message
    if not plan.prompt:
        _mission_call(mission_id, "complete_task", summary="")
        return ""

    _mission_call(mission_id, "set_planning")

    if plan.skills:
        print("-> Selected skills:", [skill.name for skill in plan.skills])

    memory_context, _saved_profile = orchestrator.recall_and_learn(
        plan.prompt,
        store,
        max_chars=_settings.memory_context_max_chars,
        audit_callback=audit.record,
    )
    if memory_context:
        _mission_call(
            mission_id,
            "record_memory",
            message="Relevant memory context loaded",
            chars=len(memory_context),
        )

    tone_guidance = _engine.turn_guidance(plan.prompt, conv.snapshot())
    if tone_guidance:
        print("-> Personality tone: adapted for this turn")
        _mission_call(mission_id, "record_personality")

    task: TaskState | None = None
    intent = None
    if plan.use_tools:
        task, intent = build_task(
            plan.prompt,
            use_tools=True,
            include_browser=plan.include_browser,
            include_github=plan.include_github,
            include_notion=plan.include_notion,
            include_computer=plan.include_computer,
        )
        print(
            "-> Task intent:",
            intent.kind.value,
            "| domains:",
            intent.domains or ("none",),
        )

    domains = list(intent.domains) if intent is not None else []
    _mission_call(
        mission_id,
        "record_plan",
        use_tools=plan.use_tools,
        intent=intent.kind.value if intent is not None else "chat",
        domains=domains,
        skills=[skill.name for skill in plan.skills],
        include_browser=plan.include_browser,
        include_github=plan.include_github,
        include_notion=plan.include_notion,
        include_computer=plan.include_computer,
    )
    orchestrator.on_plan(
        prompt=plan.prompt,
        use_tools=plan.use_tools,
        intent=intent.kind.value if intent is not None else "chat",
        domains=domains,
        skills=[skill.name for skill in plan.skills],
        include_browser=plan.include_browser,
        include_github=plan.include_github,
        include_notion=plan.include_notion,
        include_computer=plan.include_computer,
    )

    reply = ""
    mission_failed = False
    try:
        if plan.use_tools:
            conv.add("user", plan.prompt)
            reply = await ask_with_tools(
                on_text,
                desktop_context=desktop_context,
                include_github=plan.include_github,
                include_notion=plan.include_notion,
                include_browser=plan.include_browser,
                include_computer=plan.include_computer,
                computer_event_callback=computer_event_callback,
                skill_context=plan.skill_context,
                conversation=conv,
                context_max_chars=_settings.context_max_chars,
                tone_context=tone_guidance,
                memory_context=memory_context,
                task=task,
                approval_callback=approval_callback,
                mission_id=mission_id,
            )
            if (reply or "").strip():
                conv.add_assistant(reply)
                conv.trim()
            else:
                conv.remove_last("user")
        else:
            # Plain chat: no MCP servers at all, so it starts much faster.
            plain_context = build_context(
                tone_guidance,
                current_time_context(),
                runtime_context(),
                plan.skill_context,
                memory_context,
                desktop_context,
                max_chars=_settings.context_max_chars,
            )
            reply = await Assistant(get_provider(), conv).respond(
                plan.prompt, on_text=on_text, extra_context=plain_context
            )

    except asyncio.CancelledError:
        mission_failed = True
        raise
    except Exception as exc:
        import traceback

        print("\n=== FULL ERROR ===")
        traceback.print_exc()
        print("==================\n")

        # Assistant already rolled back its own user message; this cleans up a
        # failed tool request and is a no-op otherwise.
        conv.remove_last("user")
        if _is_offline_error(exc):
            message = (
                "All configured AI providers are offline or unreachable. "
                "Check OPENROUTER_API_KEY/network and the Ollama tunnel set in "
                "OLLAMA_HOST, then try again."
            )
        elif _is_context_error(exc):
            message = (
                "That request returned too much content for the model's context. "
                "Try asking for something more specific (e.g. a single section or a short summary)."
            )
        else:
            message = "Sorry, I had a problem answering that."
        mission_failed = True
        _mission_call(
            mission_id,
            "fail_task",
            message,
            category="llm_offline" if _is_offline_error(exc) else "error",
            retryable=True,
        )
        on_text(message)
        return message

    finally:
        if task is not None:
            snapshot = task.snapshot()
            audit.record(
                "task_finished",
                status=snapshot["status"],
                intent=snapshot["intent"],
                steps=len(snapshot["steps"]),
                completedSteps=task.completed_steps,
                failedSteps=task.failed_steps,
                retries=task.retries,
                failureReason=task.failure_reason,
                verificationFailures=task.verification_failures,
            )
            if not mission_failed:
                _mission_call(
                    mission_id,
                    "sync_task_state",
                    status=task.status.value,
                    failure_reason=task.failure_reason,
                )
        elif not mission_failed:
            if (reply or "").strip():
                _mission_call(
                    mission_id,
                    "complete_task",
                    summary=reply[:500],
                )
            else:
                _mission_call(
                    mission_id,
                    "fail_task",
                    "The AI model returned an empty response",
                    category="empty_response",
                    retryable=True,
                )
        orchestrator.report_completion(
            reply or "",
            failed=mission_failed or not (reply or "").strip(),
            task_status=task.status.value if task is not None else None,
        )

    return reply or ""



async def main():
    while True:
        try:
            # input() blocks, so run it in a thread to keep asyncio healthy
            user_input = (await asyncio.to_thread(input, "You: ")).strip()

            if user_input.lower() in ["exit", "quit", "goodbye", "stop"]:
                await speak("Goodbye!")
                break

            if user_input == "":
                audio = await asyncio.to_thread(record_audio)
                text = await asyncio.to_thread(transcribe, audio)
                print(f"You said: {text}")
            else:
                text = user_input

            if not text:
                await speak("I didn't catch that. Please try again.")
                continue

            # One SpeechStreamer per reply: it speaks while the text streams in
            streamer = SpeechStreamer()
            streamer.start()

            def on_text(piece: str):
                streamer.feed(piece)               # text is shown later, together with its voice

            print("Carvy is thinking...")
            try:
                await ask_ollama_with_tools(text, on_text)
            finally:
                await streamer.finish()            # prints text + plays voice, chunk by chunk
                print()                            # newline after the reply

        except KeyboardInterrupt:
            print("\nStopped by user.")
            break
        except Exception as e:
            print(f"\nError occurred: {e}")
            print("Please try again.\n")


if __name__ == "__main__":
    asyncio.run(main())
