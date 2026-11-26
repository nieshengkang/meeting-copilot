"""AC-3 & AC-4 tests: SQLite settings persistence, in-memory secrets, and disk zero-plaintext scan."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import RuntimeConfig
from app.storage.database import Database
from app.storage.settings_repo import SettingsRepository, default_settings_dict


def test_get_default_settings(client: TestClient, auth_headers: dict[str, str]) -> None:
    resp = client.get("/api/v1/settings", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["audio"] == {
        "output_device_id": "default",
        "input_device_id": "default",
        "mic_enabled": True,
        "remote_diarization_enabled": True,
        "diarization_match_threshold": 0.54,
        "asr_max_sentence_silence_ms": 500,
    }
    assert body["asr"] == {
        "provider": "mock",
        "app_id": "",
        "engine": "16k_zh",
        "hotwords_enabled": False,
        "has_credentials": False,
    }
    assert body["llm"]["primary_profile_id"] == "default-mock"
    assert body["llm"]["fallback_profile_id"] is None
    assert len(body["llm"]["profiles"]) == 1
    assert body["llm"]["profiles"][0]["has_api_key"] is False
    assert body["embedding"]["has_api_key"] is False
    assert body["explain"]["verbosity"] == "standard"
    assert body["network"] == {
        "mode": "auto",
        "proxy_url": "",
        "proxy_username": "",
        "no_proxy": "localhost,127.0.0.1",
        "has_proxy_password": False,
    }


def test_put_settings_persists_across_restart_and_ignores_has_flags(
    app_factory: Callable[..., FastAPI],
    runtime_config: RuntimeConfig,
    auth_headers: dict[str, str],
) -> None:
    payload = {
        "audio": {
            "output_device_id": "speakers-01",
            "input_device_id": "mic-02",
            "mic_enabled": False,
        },
        "asr": {
            "provider": "tencent",
            "engine": "16k_zh_large",
            "hotwords_enabled": True,
            "has_credentials": True,  # must be ignored
            "secret_id": "SHOULD_NEVER_PERSIST_SID",  # must be ignored
            "secret_key": "SHOULD_NEVER_PERSIST_SKEY",  # must be ignored
        },
        "llm": {
            "primary_profile_id": "openai-main",
            "fallback_profile_id": "default-mock",
            "profiles": [
                {
                    "id": "default-mock",
                    "name": "Mock LLM",
                    "provider": "mock",
                    "base_url": "",
                    "model": "mock-gpt",
                    "has_api_key": True,  # must be ignored
                },
                {
                    "id": "openai-main",
                    "name": "OpenAI Primary",
                    "provider": "openai",
                    "base_url": "https://api.example.com/v1",
                    "model": "gpt-4o-mini",
                    "has_api_key": True,  # must be ignored
                    "api_key": "sk-should-never-be-saved-in-settings",  # must be ignored
                },
            ],
        },
        "embedding": {
            "provider": "openai",
            "base_url": "https://api.example.com/v1",
            "model": "text-embedding-3-small",
            "has_api_key": True,  # must be ignored
            "api_key": "sk-embed-should-never-be-saved",  # must be ignored
        },
        "explain": {
            "verbosity": "detailed",
            "explain_self": True,
            "pause_seconds": 3.5,
            "max_chars": 240,
            "max_seconds": 60,
        },
        "network": {
            "mode": "custom",
            "proxy_url": "http://127.0.0.1:7890",
            "proxy_username": "proxy-user",
            "no_proxy": "localhost,127.0.0.1,.corp.internal",
            "has_proxy_password": True,  # must be ignored
            "proxy_password": "SHOULD_NEVER_PERSIST_PROXY_PASS",  # must be ignored
        },
    }

    # First process lifetime: save settings + sync runtime secrets
    app1 = app_factory(config=runtime_config)
    with TestClient(app1) as client1:
        put_resp = client1.put("/api/v1/settings", headers=auth_headers, json=payload)
        assert put_resp.status_code == 200
        saved = put_resp.json()
        # Client-supplied has_* flags must be ignored; no runtime secrets synced yet
        assert saved["asr"]["has_credentials"] is False
        assert all(p["has_api_key"] is False for p in saved["llm"]["profiles"])
        assert saved["embedding"]["has_api_key"] is False

        # Sync runtime secrets into process memory
        secret_payload = {
            "asr": {
                "secret_id": "AKID_MEMORY_ONLY_88888",
                "secret_key": "SKEY_MEMORY_ONLY_99999",
            },
            "llm_keys": {
                "openai-main": "sk-live-memory-only-llm-key-1234567890",
            },
            "embedding_api_key": "sk-live-memory-only-embed-key-abcdefgh",
            "proxy_password": "proxy-memory-only-pass-xyz",
        }
        sec_resp = client1.put("/api/v1/runtime/secrets", headers=auth_headers, json=secret_payload)
        assert sec_resp.status_code == 200
        assert sec_resp.json() == {
            "synced": True,
            "asr_configured": True,
            "llm_key_count": 1,
            "embedding_configured": True,
            "proxy_configured": True,
        }

        get_resp = client1.get("/api/v1/settings", headers=auth_headers)
        assert get_resp.status_code == 200
        loaded = get_resp.json()
        assert loaded["asr"]["has_credentials"] is True
        profiles_by_id = {p["id"]: p for p in loaded["llm"]["profiles"]}
        assert profiles_by_id["default-mock"]["has_api_key"] is False
        assert profiles_by_id["openai-main"]["has_api_key"] is True
        assert loaded["embedding"]["has_api_key"] is True
        assert loaded["network"]["mode"] == "custom"
        assert loaded["network"]["proxy_url"] == "http://127.0.0.1:7890"
        assert loaded["network"]["proxy_username"] == "proxy-user"
        assert loaded["network"]["has_proxy_password"] is True

        # Response must never include plaintext secret values
        resp_text = get_resp.text
        for secret_val in [
            "AKID_MEMORY_ONLY_88888",
            "SKEY_MEMORY_ONLY_99999",
            "sk-live-memory-only-llm-key-1234567890",
            "sk-live-memory-only-embed-key-abcdefgh",
            "SHOULD_NEVER_PERSIST_SID",
            "SHOULD_NEVER_PERSIST_SKEY",
            "sk-should-never-be-saved-in-settings",
            "sk-embed-should-never-be-saved",
            "SHOULD_NEVER_PERSIST_PROXY_PASS",
            "proxy-memory-only-pass-xyz",
        ]:
            assert secret_val not in resp_text

    # Simulated backend restart: new app instance pointing at the same SQLite data_dir
    app2 = app_factory(config=runtime_config)
    with TestClient(app2) as client2:
        reloaded = client2.get("/api/v1/settings", headers=auth_headers).json()
        assert reloaded["audio"]["output_device_id"] == "speakers-01"
        assert reloaded["audio"]["mic_enabled"] is False
        assert reloaded["asr"]["provider"] == "tencent"
        assert reloaded["llm"]["primary_profile_id"] == "openai-main"
        assert reloaded["explain"]["verbosity"] == "detailed"
        # After restart, memory secrets must be empty again (zero disk persistence!)
        assert reloaded["asr"]["has_credentials"] is False
        assert all(p["has_api_key"] is False for p in reloaded["llm"]["profiles"])
        assert reloaded["embedding"]["has_api_key"] is False
        assert reloaded["network"]["mode"] == "custom"
        assert reloaded["network"]["proxy_url"] == "http://127.0.0.1:7890"
        assert reloaded["network"]["has_proxy_password"] is False

    # Disk zero-plaintext secret scan across EVERY file in MC_DATA_DIR
    forbidden_plaintexts = [
        runtime_config.auth_token,
        "AKID_MEMORY_ONLY_88888",
        "SKEY_MEMORY_ONLY_99999",
        "sk-live-memory-only-llm-key-1234567890",
        "sk-live-memory-only-embed-key-abcdefgh",
        "SHOULD_NEVER_PERSIST_SID",
        "SHOULD_NEVER_PERSIST_SKEY",
        "sk-should-never-be-saved-in-settings",
        "sk-embed-should-never-be-saved",
        "SHOULD_NEVER_PERSIST_PROXY_PASS",
        "proxy-memory-only-pass-xyz",
    ]
    files_scanned = [p for p in runtime_config.data_dir.rglob("*") if p.is_file()]
    assert len(files_scanned) >= 1, "Expected SQLite DB file to exist in MC_DATA_DIR"
    for disk_file in files_scanned:
        raw_bytes = disk_file.read_bytes()
        for secret_str in forbidden_plaintexts:
            assert secret_str.encode("utf-8") not in raw_bytes, (
                f"Plaintext secret {secret_str!r} leaked to disk file {disk_file}"
            )


def test_settings_validation_errors_return_422(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    bad_settings = default_settings_dict()
    bad_settings["llm"]["primary_profile_id"] = "non-existent-id"

    resp = client.put("/api/v1/settings", headers=auth_headers, json=bad_settings)
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert isinstance(body["error"]["details"]["errors"], list)

    bad_verbosity = default_settings_dict()
    bad_verbosity["explain"]["verbosity"] = "brief"
    resp2 = client.put("/api/v1/settings", headers=auth_headers, json=bad_verbosity)
    assert resp2.status_code == 422
    assert resp2.json()["error"]["code"] == "VALIDATION_ERROR"


def test_settings_repository_rejects_secret_keys_directly(tmp_path: Path) -> None:
    db = Database(tmp_path / "repo-guard.db")
    db.initialize()
    repo = SettingsRepository(db)

    bad = default_settings_dict()
    bad["llm"]["profiles"][0]["api_key"] = "sk-forbidden-key"
    with pytest.raises(ValueError, match="Refusing to persist sensitive key"):
        repo.save_settings(bad)

    bad_proxy = default_settings_dict()
    bad_proxy["network"]["proxy_password"] = "proxy-pass-must-not-persist"
    with pytest.raises(ValueError, match="Refusing to persist sensitive key"):
        repo.save_settings(bad_proxy)


def test_put_settings_without_network_preserves_target_machine_network(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    current = client.get("/api/v1/settings", headers=auth_headers).json()
    current["network"] = {
        "mode": "custom",
        "proxy_url": "http://127.0.0.1:7891",
        "proxy_username": "local-user",
        "no_proxy": "localhost,127.0.0.1,.corp.internal",
    }
    assert client.put("/api/v1/settings", headers=auth_headers, json=current).status_code == 200

    without_network = {
        "audio": current["audio"],
        "asr": {
            "provider": current["asr"]["provider"],
            "app_id": current["asr"]["app_id"],
            "engine": current["asr"]["engine"],
            "hotwords_enabled": current["asr"]["hotwords_enabled"],
        },
        "llm": {
            "primary_profile_id": current["llm"]["primary_profile_id"],
            "fallback_profile_id": current["llm"]["fallback_profile_id"],
            "profiles": [
                {
                    "id": profile["id"],
                    "name": profile["name"],
                    "provider": profile["provider"],
                    "base_url": profile["base_url"],
                    "model": profile["model"],
                }
                for profile in current["llm"]["profiles"]
            ],
        },
        "embedding": {
            "provider": current["embedding"]["provider"],
            "base_url": current["embedding"]["base_url"],
            "model": current["embedding"]["model"],
        },
        "explain": current["explain"],
    }
    saved = client.put("/api/v1/settings", headers=auth_headers, json=without_network)
    assert saved.status_code == 200
    assert saved.json()["network"]["mode"] == "custom"
    assert saved.json()["network"]["proxy_url"] == "http://127.0.0.1:7891"
    assert saved.json()["network"]["proxy_username"] == "local-user"


def test_network_settings_reject_embedded_proxy_credentials(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    payload = default_settings_dict()
    payload["network"]["mode"] = "custom"
    payload["network"]["proxy_url"] = "http://user:pass@127.0.0.1:7890"
    resp = client.put("/api/v1/settings", headers=auth_headers, json=payload)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"

    payload["network"]["proxy_url"] = "http://127.0.0.1:99999"
    resp2 = client.put("/api/v1/settings", headers=auth_headers, json=payload)
    assert resp2.status_code == 422
    assert resp2.json()["error"]["code"] == "VALIDATION_ERROR"
