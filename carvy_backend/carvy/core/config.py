"""Central configuration loaded from environment variables.

Secrets are read here but never logged or returned to clients.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_OLLAMA_HOST = "https://juncture-prelaunch-gigabyte.ngrok-free.dev"
DEFAULT_OLLAMA_MODEL = "hf.co/unsloth/Qwen3.5-9B-GGUF:UD-Q4_K_XL"

DEFAULT_PROVIDER_ORDER = ("openrouter", "ollama")
SUPPORTED_PROVIDERS = ("openrouter", "ollama")
DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODELS = (
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "openrouter/free",
)

DEFAULT_MAX_UPLOAD_BYTES = 25 * 1024 * 1024

DEFAULT_ALLOWED_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:8001",
    "http://127.0.0.1:8001",
    "file://",
    "null",
)

_ENV_LOADED = False


def load_environment() -> None:
    """Load carvy_backend/.env exactly once. Existing env vars win."""
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    load_dotenv(BACKEND_ROOT / ".env")
    _ENV_LOADED = True


def _env_str(name: str, default: str) -> str:
    value = os.getenv(name)
    if value is None:
        return default
    value = value.strip()
    return value or default


def _env_int(
    name: str,
    default: int,
    warnings: list[str],
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        warnings.append(f"{name} must be an integer; using {default}.")
        return default
    if minimum is not None and value < minimum:
        warnings.append(f"{name} must be >= {minimum}; using {minimum}.")
        return minimum
    if maximum is not None and value > maximum:
        warnings.append(f"{name} must be <= {maximum}; using {maximum}.")
        return maximum
    return value


def _env_csv(
    name: str,
    default: tuple[str, ...],
    warnings: list[str],
) -> tuple[str, ...]:
    raw = os.getenv(name)
    if raw is None:
        return default
    values = tuple(item.strip() for item in raw.split(",") if item.strip())
    if not values:
        warnings.append(f"{name} must contain at least one value; using defaults.")
        return default
    return values


def _env_str_list(
    name: str,
    default: tuple[str, ...],
    warnings: list[str],
) -> tuple[str, ...]:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    text = raw.strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            warnings.append(f"{name} must be a JSON array or comma-separated list; using defaults.")
            return default
        if not isinstance(parsed, list):
            warnings.append(f"{name} must be a JSON array or comma-separated list; using defaults.")
            return default
        values = tuple(str(item).strip() for item in parsed if str(item).strip())
    else:
        values = tuple(item.strip() for item in text.split(",") if item.strip())
    if not values:
        warnings.append(f"{name} must contain at least one value; using defaults.")
        return default
    return values


def _env_paths(
    name: str,
    default: tuple[str, ...],
    warnings: list[str],
) -> tuple[str, ...]:
    raw = os.getenv(name)
    if raw is None:
        return default
    values = tuple(
        item.strip() for item in raw.split(os.pathsep) if item.strip()
    )
    if not values:
        warnings.append(f"{name} must contain at least one path; using defaults.")
        return default
    return values


def _env_float(
    name: str,
    default: float,
    warnings: list[str],
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        warnings.append(f"{name} must be a number; using {default}.")
        return default
    if minimum is not None and value < minimum:
        warnings.append(f"{name} must be >= {minimum}; using {minimum}.")
        return minimum
    if maximum is not None and value > maximum:
        warnings.append(f"{name} must be <= {maximum}; using {maximum}.")
        return maximum
    return value


def _env_bool(
    name: str,
    default: bool,
    warnings: list[str],
) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    warnings.append(f"{name} must be a boolean; using {default}.")
    return default


@dataclass(frozen=True)
class LLMSettings:
    host: str
    model: str
    num_ctx: int
    retries: int
    timeout_seconds: float
    tool_result_max_chars: int
    provider_order: tuple[str, ...] = DEFAULT_PROVIDER_ORDER
    openrouter_api_key: str = ""
    openrouter_base_url: str = DEFAULT_OPENROUTER_BASE_URL
    openrouter_models: tuple[str, ...] = DEFAULT_OPENROUTER_MODELS
    openrouter_site_url: str = ""
    openrouter_app_name: str = "Carvy"
    provider_timeout_seconds: float = 60.0
    stream_first_token_timeout_seconds: float = 20.0


@dataclass(frozen=True)
class AppSettings:
    llm: LLMSettings
    history_max_messages: int = 12
    max_audio_bytes: int = 10 * 1024 * 1024
    max_text_chars: int = 8000
    skill_context_max_chars: int = 16000
    context_max_chars: int = 20000
    auth_token: str = ""
    extension_token: str = ""
    allowed_origins: tuple[str, ...] = DEFAULT_ALLOWED_ORIGINS
    upload_roots: tuple[str, ...] = ()
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES
    tool_timeout_seconds: float = 0.0
    approval_timeout_seconds: float = 60.0
    tool_retries: int = 1
    tool_retry_delay_seconds: float = 0.5
    task_max_failure_streak: int = 3
    memory_enabled: bool = True
    memory_path: str = ""
    memory_max_entries: int = 200
    memory_context_max_chars: int = 2000
    warnings: tuple[str, ...] = field(default_factory=tuple)


def get_settings() -> AppSettings:
    """Build settings from the current environment.

    Invalid values fall back to safe defaults and are reported through
    ``settings.warnings`` instead of crashing at startup.
    """
    load_environment()
    warnings: list[str] = []

    provider_order_raw = _env_str_list(
        "CARVY_PROVIDER_ORDER", DEFAULT_PROVIDER_ORDER, warnings
    )
    provider_order: list[str] = []
    for item in provider_order_raw:
        name = item.strip().lower()
        if name not in SUPPORTED_PROVIDERS:
            warnings.append(
                f"CARVY_PROVIDER_ORDER contains unknown provider '{item}'; ignoring it."
            )
            continue
        if name not in provider_order:
            provider_order.append(name)
    if not provider_order:
        warnings.append(
            "CARVY_PROVIDER_ORDER has no supported providers; using defaults."
        )
        provider_order = list(DEFAULT_PROVIDER_ORDER)

    openrouter_models = tuple(
        model.strip()
        for model in _env_str_list(
            "OPENROUTER_MODELS", DEFAULT_OPENROUTER_MODELS, warnings
        )
        if model.strip()
    )

    llm = LLMSettings(
        host=_env_str("OLLAMA_HOST", DEFAULT_OLLAMA_HOST),
        model=_env_str("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL),
        num_ctx=_env_int("CARVY_NUM_CTX", 65536, warnings, minimum=512),
        retries=_env_int("OLLAMA_RETRIES", 3, warnings, minimum=1, maximum=10),
        timeout_seconds=_env_float(
            "CARVY_LLM_TIMEOUT", 600.0, warnings, minimum=1.0, maximum=3600.0
        ),
        tool_result_max_chars=_env_int(
            "CARVY_TOOL_RESULT_MAX_CHARS", 12000, warnings, minimum=500
        ),
        provider_order=tuple(provider_order),
        openrouter_api_key=_env_str(
            "OPENROUTER_API_KEY", _env_str("CARVY_OPENROUTER_API_KEY", "")
        ),
        openrouter_base_url=_env_str(
            "OPENROUTER_BASE_URL", DEFAULT_OPENROUTER_BASE_URL
        ).rstrip("/"),
        openrouter_models=openrouter_models,
        openrouter_site_url=_env_str("OPENROUTER_SITE_URL", ""),
        openrouter_app_name=_env_str("OPENROUTER_APP_NAME", "Carvy"),
        provider_timeout_seconds=_env_float(
            "CARVY_LLM_PROVIDER_TIMEOUT",
            60.0,
            warnings,
            minimum=1.0,
            maximum=3600.0,
        ),
        stream_first_token_timeout_seconds=_env_float(
            "CARVY_LLM_FIRST_TOKEN_TIMEOUT",
            20.0,
            warnings,
            minimum=1.0,
            maximum=600.0,
        ),
    )

    auth_token = _env_str("CARVY_AUTH_TOKEN", "")
    extension_token = _env_str("CARVY_EXTENSION_TOKEN", "")
    if not auth_token and not extension_token:
        warnings.append(
            "CARVY_AUTH_TOKEN is not set; only loopback clients can connect."
        )

    return AppSettings(
        llm=llm,
        history_max_messages=_env_int(
            "CARVY_HISTORY_MAX_MESSAGES", 12, warnings, minimum=1, maximum=100
        ),
        max_audio_bytes=_env_int(
            "CARVY_MAX_AUDIO_BYTES", 10 * 1024 * 1024, warnings, minimum=1024
        ),
        max_text_chars=_env_int(
            "CARVY_MAX_TEXT_CHARS", 8000, warnings, minimum=1
        ),
        skill_context_max_chars=_env_int(
            "CARVY_SKILL_CONTEXT_MAX_CHARS", 16000, warnings, minimum=500
        ),
        context_max_chars=_env_int(
            "CARVY_CONTEXT_MAX_CHARS", 20000, warnings, minimum=1000
        ),
        auth_token=auth_token,
        extension_token=extension_token,
        allowed_origins=_env_csv(
            "CARVY_ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS, warnings
        ),
        upload_roots=_env_paths("CARVY_UPLOAD_ROOTS", (), warnings),
        max_upload_bytes=_env_int(
            "CARVY_MAX_UPLOAD_BYTES", DEFAULT_MAX_UPLOAD_BYTES, warnings, minimum=1
        ),
        tool_timeout_seconds=_env_float(
            "CARVY_TOOL_TIMEOUT", 0.0, warnings, minimum=0.0, maximum=3600.0
        ),
        approval_timeout_seconds=_env_float(
            "CARVY_APPROVAL_TIMEOUT", 60.0, warnings, minimum=5.0, maximum=600.0
        ),
        tool_retries=_env_int(
            "CARVY_TOOL_RETRIES", 1, warnings, minimum=0, maximum=3
        ),
        tool_retry_delay_seconds=_env_float(
            "CARVY_TOOL_RETRY_DELAY",
            0.5,
            warnings,
            minimum=0.0,
            maximum=5.0,
        ),
        task_max_failure_streak=_env_int(
            "CARVY_TASK_MAX_FAILURE_STREAK", 3, warnings, minimum=1, maximum=10
        ),
        memory_enabled=_env_bool("CARVY_MEMORY_ENABLED", True, warnings),
        memory_path=_env_str("CARVY_MEMORY_PATH", ""),
        memory_max_entries=_env_int(
            "CARVY_MEMORY_MAX_ENTRIES", 200, warnings, minimum=1, maximum=5000
        ),
        memory_context_max_chars=_env_int(
            "CARVY_MEMORY_CONTEXT_MAX_CHARS",
            2000,
            warnings,
            minimum=200,
            maximum=20000,
        ),
        warnings=tuple(warnings),
    )
