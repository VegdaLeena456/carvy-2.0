import os
import unittest
from unittest.mock import patch

from carvy.core.config import get_settings


class ConfigTests(unittest.TestCase):
    def test_reads_valid_environment_values(self):
        env = {
            "OLLAMA_HOST": "http://127.0.0.1:11434",
            "OLLAMA_MODEL": "test-model",
            "CARVY_NUM_CTX": "2048",
            "OLLAMA_RETRIES": "2",
            "CARVY_LLM_TIMEOUT": "30",
            "CARVY_TOOL_RESULT_MAX_CHARS": "2000",
            "CARVY_HISTORY_MAX_MESSAGES": "5",
            "CARVY_MAX_AUDIO_BYTES": "4096",
            "CARVY_MAX_TEXT_CHARS": "100",
            "CARVY_SKILL_CONTEXT_MAX_CHARS": "700",
            "CARVY_CONTEXT_MAX_CHARS": "3000",
            "CARVY_AUTH_TOKEN": "test-token",
            "CARVY_EXTENSION_TOKEN": "extension-token",
            "CARVY_ALLOWED_ORIGINS": "http://localhost:5173, file://",
            "CARVY_UPLOAD_ROOTS": f"C:\\Allowed{os.pathsep}D:\\Uploads",
            "CARVY_MAX_UPLOAD_BYTES": "12345",
            "CARVY_TOOL_TIMEOUT": "45",
            "CARVY_APPROVAL_TIMEOUT": "90",
            "CARVY_TOOL_RETRIES": "2",
            "CARVY_TOOL_RETRY_DELAY": "1.5",
            "CARVY_TASK_MAX_FAILURE_STREAK": "4",
            "CARVY_MEMORY_ENABLED": "true",
            "CARVY_MEMORY_PATH": "memory-test.json",
            "CARVY_MEMORY_MAX_ENTRIES": "50",
            "CARVY_MEMORY_CONTEXT_MAX_CHARS": "1500",
        }
        with patch.dict(os.environ, env, clear=False):
            settings = get_settings()

        self.assertEqual(settings.llm.host, "http://127.0.0.1:11434")
        self.assertEqual(settings.llm.model, "test-model")
        self.assertEqual(settings.llm.num_ctx, 2048)
        self.assertEqual(settings.llm.retries, 2)
        self.assertEqual(settings.llm.timeout_seconds, 30.0)
        self.assertEqual(settings.llm.tool_result_max_chars, 2000)
        self.assertEqual(settings.history_max_messages, 5)
        self.assertEqual(settings.max_audio_bytes, 4096)
        self.assertEqual(settings.max_text_chars, 100)
        self.assertEqual(settings.skill_context_max_chars, 700)
        self.assertEqual(settings.context_max_chars, 3000)
        self.assertEqual(settings.auth_token, "test-token")
        self.assertEqual(settings.extension_token, "extension-token")
        self.assertEqual(
            settings.allowed_origins, ("http://localhost:5173", "file://")
        )
        self.assertEqual(settings.upload_roots, ("C:\\Allowed", "D:\\Uploads"))
        self.assertEqual(settings.max_upload_bytes, 12345)
        self.assertEqual(settings.tool_timeout_seconds, 45.0)
        self.assertEqual(settings.approval_timeout_seconds, 90.0)
        self.assertEqual(settings.tool_retries, 2)
        self.assertEqual(settings.tool_retry_delay_seconds, 1.5)
        self.assertEqual(settings.task_max_failure_streak, 4)
        self.assertTrue(settings.memory_enabled)
        self.assertEqual(settings.memory_path, "memory-test.json")
        self.assertEqual(settings.memory_max_entries, 50)
        self.assertEqual(settings.memory_context_max_chars, 1500)
        self.assertEqual(settings.warnings, ())

    def test_openrouter_and_provider_order_settings(self):
        env = {
            "OPENROUTER_API_KEY": "or-key",
            "OPENROUTER_BASE_URL": "https://openrouter.ai/api/v1/",
            "OPENROUTER_MODELS": '["model-one:free", "openrouter/free"]',
            "CARVY_PROVIDER_ORDER": '["ollama", "openrouter"]',
        }
        with patch.dict(os.environ, env, clear=False):
            settings = get_settings()

        self.assertEqual(settings.llm.openrouter_api_key, "or-key")
        self.assertEqual(
            settings.llm.openrouter_base_url, "https://openrouter.ai/api/v1"
        )
        self.assertEqual(
            settings.llm.openrouter_models, ("model-one:free", "openrouter/free")
        )
        self.assertEqual(settings.llm.provider_order, ("ollama", "openrouter"))

    def test_provider_order_accepts_comma_list_and_ignores_unknown(self):
        env = {
            "CARVY_PROVIDER_ORDER": "ollama, bogus, openrouter, ollama",
        }
        with patch.dict(os.environ, env, clear=False):
            settings = get_settings()

        self.assertEqual(settings.llm.provider_order, ("ollama", "openrouter"))
        self.assertTrue(
            any("bogus" in warning for warning in settings.warnings)
        )

    def test_missing_token_warns_and_keeps_loopback_mode(self):
        with patch.dict(
            os.environ,
            {"CARVY_AUTH_TOKEN": "", "CARVY_EXTENSION_TOKEN": ""},
            clear=False,
        ):
            settings = get_settings()

        self.assertEqual(settings.auth_token, "")
        self.assertTrue(
            any("loopback" in warning.lower() for warning in settings.warnings)
        )

    def test_provider_timeout_settings(self):
        env = {
            "CARVY_LLM_PROVIDER_TIMEOUT": "45",
            "CARVY_LLM_FIRST_TOKEN_TIMEOUT": "12",
        }
        with patch.dict(os.environ, env, clear=False):
            settings = get_settings()

        self.assertEqual(settings.llm.provider_timeout_seconds, 45.0)
        self.assertEqual(settings.llm.stream_first_token_timeout_seconds, 12.0)

    def test_invalid_allowed_origins_falls_back(self):
        with patch.dict(os.environ, {"CARVY_ALLOWED_ORIGINS": " , "}, clear=False):
            settings = get_settings()

        self.assertTrue(settings.allowed_origins)
        self.assertTrue(
            any("CARVY_ALLOWED_ORIGINS" in warning for warning in settings.warnings)
        )

    def test_invalid_values_fall_back_safely(self):
        env = {
            "CARVY_NUM_CTX": "not-a-number",
            "OLLAMA_RETRIES": "0",
            "CARVY_LLM_TIMEOUT": "nope",
            "CARVY_TOOL_TIMEOUT": "-5",
        }
        with patch.dict(os.environ, env, clear=False):
            settings = get_settings()

        self.assertEqual(settings.llm.num_ctx, 65536)
        self.assertEqual(settings.llm.retries, 1)
        self.assertEqual(settings.llm.timeout_seconds, 600.0)
        self.assertEqual(settings.tool_timeout_seconds, 0.0)
        self.assertGreaterEqual(len(settings.warnings), 4)

    def test_invalid_memory_values_fall_back_safely(self):
        env = {
            "CARVY_MEMORY_ENABLED": "sometimes",
            "CARVY_MEMORY_MAX_ENTRIES": "0",
            "CARVY_MEMORY_CONTEXT_MAX_CHARS": "10",
        }
        with patch.dict(os.environ, env, clear=False):
            settings = get_settings()

        self.assertTrue(settings.memory_enabled)
        self.assertEqual(settings.memory_max_entries, 1)
        self.assertEqual(settings.memory_context_max_chars, 200)
        self.assertTrue(
            any("CARVY_MEMORY_ENABLED" in warning for warning in settings.warnings)
        )
        self.assertTrue(
            any("CARVY_MEMORY_MAX_ENTRIES" in warning for warning in settings.warnings)
        )
        self.assertTrue(
            any(
                "CARVY_MEMORY_CONTEXT_MAX_CHARS" in warning
                for warning in settings.warnings
            )
        )

    def test_invalid_retry_values_are_clamped(self):
        env = {
            "CARVY_TOOL_RETRIES": "99",
            "CARVY_TOOL_RETRY_DELAY": "99",
            "CARVY_TASK_MAX_FAILURE_STREAK": "0",
        }
        with patch.dict(os.environ, env, clear=False):
            settings = get_settings()

        self.assertEqual(settings.tool_retries, 3)
        self.assertEqual(settings.tool_retry_delay_seconds, 5.0)
        self.assertEqual(settings.task_max_failure_streak, 1)
        self.assertTrue(
            any("CARVY_TOOL_RETRIES" in warning for warning in settings.warnings)
        )
        self.assertTrue(
            any("CARVY_TOOL_RETRY_DELAY" in warning for warning in settings.warnings)
        )
        self.assertTrue(
            any(
                "CARVY_TASK_MAX_FAILURE_STREAK" in warning
                for warning in settings.warnings
            )
        )


if __name__ == "__main__":
    unittest.main()
