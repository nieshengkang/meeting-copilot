"""Repository for persisting non-sensitive application settings in SQLite."""

from __future__ import annotations

import copy
import json
from typing import Any

from app.storage.database import Database

SETTINGS_KEY = "app_settings_v1"

FORBIDDEN_SECRET_KEYS = frozenset(
    {
        "api_key",
        "secret_id",
        "secret_key",
        "embedding_api_key",
        "llm_keys",
        "password",
        "proxy_password",
        "auth_token",
        "token",
    }
)

TRANSIENT_STATUS_KEYS = frozenset({"has_credentials", "has_api_key", "has_proxy_password"})
_DASHSCOPE_PROVIDER_ALIASES = frozenset({"dashscope", "aliyun", "alibaba"})
_SUPPORTED_DASHSCOPE_ENGINES = frozenset(
    {"paraformer-realtime-v2", "fun-asr-realtime", "qwen3-asr-flash-realtime"}
)
_DEFAULT_DASHSCOPE_ENGINE = "paraformer-realtime-v2"

_VOLCENGINE_PROVIDER_ALIASES = frozenset({"volcengine", "doubao", "bytedance"})
_SUPPORTED_VOLCENGINE_ENGINES = frozenset(
    {"seedasr_twopass", "seedasr_streaming", "bigmodel_twopass"}
)
_DEFAULT_VOLCENGINE_ENGINE = "seedasr_twopass"


def _normalize_asr_section_in_place(settings: dict[str, Any]) -> None:
    asr = settings.get("asr")
    if not isinstance(asr, dict):
        return
    provider = str(asr.get("provider", "")).strip().lower()
    if provider in _VOLCENGINE_PROVIDER_ALIASES:
        asr["provider"] = "volcengine"
        engine = str(asr.get("engine", "")).strip().lower()
        if engine not in _SUPPORTED_VOLCENGINE_ENGINES:
            asr["engine"] = _DEFAULT_VOLCENGINE_ENGINE
    elif provider in _DASHSCOPE_PROVIDER_ALIASES:
        engine = str(asr.get("engine", "")).strip()
        if engine not in _SUPPORTED_DASHSCOPE_ENGINES:
            asr["engine"] = _DEFAULT_DASHSCOPE_ENGINE


def default_settings_dict() -> dict[str, Any]:
    """Return a fresh copy of Contract 01 default non-sensitive settings."""
    return copy.deepcopy(
        {
            "audio": {
                "output_device_id": "default",
                "input_device_id": "default",
                "mic_enabled": True,
                "remote_diarization_enabled": True,
                "diarization_match_threshold": 0.54,
                "asr_max_sentence_silence_ms": 500,
            },
            "asr": {
                "provider": "mock",
                "app_id": "",
                "engine": "16k_zh",
                "hotwords_enabled": False,
            },
            "llm": {
                "primary_profile_id": "default-mock",
                "fallback_profile_id": None,
                "profiles": [
                    {
                        "id": "default-mock",
                        "name": "Mock LLM (本地演示)",
                        "provider": "mock",
                        "base_url": "",
                        "model": "mock-gpt",
                    }
                ],
            },
            "embedding": {
                "provider": "mock",
                "base_url": "",
                "model": "mock-embed",
            },
            "explain": {
                "auto_explain": False,
                "verbosity": "standard",
                "explain_self": False,
                "pause_seconds": 2.0,
                "max_chars": 150,
                "max_seconds": 45,
            },
            "network": {
                "mode": "auto",
                "proxy_url": "",
                "proxy_username": "",
                "no_proxy": "localhost,127.0.0.1",
            },
        }
    )


def _assert_no_secrets_and_strip_transient(obj: Any) -> Any:
    """Recursively reject forbidden secret keys and strip transient `has_*` flags."""
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for key, value in obj.items():
            lower_key = str(key).lower()
            if lower_key in FORBIDDEN_SECRET_KEYS:
                raise ValueError(f"Refusing to persist sensitive key {key!r} into SQLite")
            if lower_key in TRANSIENT_STATUS_KEYS:
                continue
            cleaned[key] = _assert_no_secrets_and_strip_transient(value)
        return cleaned
    if isinstance(obj, list):
        return [_assert_no_secrets_and_strip_transient(item) for item in obj]
    return obj


class SettingsRepository:
    """Persists and loads non-sensitive settings via Database."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def get_settings(self) -> dict[str, Any]:
        raw_json = self._db.get_kv(SETTINGS_KEY)
        if not raw_json:
            return default_settings_dict()
        loaded = json.loads(raw_json)
        if not isinstance(loaded, dict):
            return default_settings_dict()
        # Merge with defaults for forward-compatibility of nested sections
        merged = default_settings_dict()
        for section, value in loaded.items():
            if section in merged and isinstance(merged[section], dict) and isinstance(value, dict):
                merged[section].update(value)
            else:
                merged[section] = value
        _normalize_asr_section_in_place(merged)
        return merged

    def save_settings(self, settings: dict[str, Any]) -> dict[str, Any]:
        sanitized = _assert_no_secrets_and_strip_transient(settings)
        if isinstance(sanitized, dict):
            _normalize_asr_section_in_place(sanitized)
        serialized = json.dumps(sanitized, ensure_ascii=False, separators=(",", ":"))
        self._db.set_kv(SETTINGS_KEY, serialized)
        return copy.deepcopy(sanitized)
