"""Real-network acceptance runner for NetworkPolicy.

Secrets are accepted only through stdin, never written to disk or printed.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import sqlite3
import sys
from typing import Any

from app.core.errors import AppError
from app.core.network import NetworkPolicy
from app.providers.dashscope_asr import DashScopeASRProvider
from app.providers.openai_compat import (
    OpenAICompatEmbeddingProvider,
    OpenAICompatLLMProvider,
)

TIMEOUT_MS = 8000


def _load_settings(db_path: str) -> dict[str, Any]:
    path = pathlib.Path(db_path)
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "select value_json from app_settings where key = 'app_settings_v1'"
        ).fetchone()
    finally:
        conn.close()
    if not row:
        raise RuntimeError("app_settings_v1 not found")
    parsed = json.loads(str(row[0]))
    if not isinstance(parsed, dict):
        raise RuntimeError("app_settings_v1 is not an object")
    return parsed


def _error_payload(exc: AppError) -> dict[str, Any]:
    network = exc.details.get("network", {}) if isinstance(exc.details, dict) else {}
    return {
        "ok": False,
        "code": exc.code.value,
        "message": exc.message,
        "stage": network.get("stage"),
        "attempt": network.get("attempt"),
        "proxy_used": bool(network.get("proxy_used")),
        "advice": network.get("advice"),
    }


async def _run_target(coro: Any) -> dict[str, Any]:
    try:
        result = await coro
        return {
            "ok": bool(result.ok),
            "latency_ms": int(result.latency_ms),
            "message": result.message,
            "is_mock": bool(result.is_mock),
        }
    except AppError as exc:
        return _error_payload(exc)
    except Exception as exc:
        return {
            "ok": False,
            "code": type(exc).__name__,
            "message": "unexpected local exception",
            "stage": "local",
            "proxy_used": False,
            "advice": "",
        }


async def _run_mode(
    *,
    mode: str,
    settings: dict[str, Any],
    secrets: dict[str, Any],
    system_proxy_state: str,
    system_proxy_url: str | None,
    custom_proxy_url: str | None = None,
) -> dict[str, Any]:
    network = settings.get("network") if isinstance(settings.get("network"), dict) else {}
    no_proxy = str((network or {}).get("no_proxy", "localhost,127.0.0.1"))
    if mode == "custom":
        if not custom_proxy_url:
            return {"mode": mode, "skipped": "no resolved proxy URL"}
        policy = NetworkPolicy(
            mode="custom",
            proxy_url=custom_proxy_url,
            proxy_username=str((network or {}).get("proxy_username", "")),
            proxy_password=secrets.get("proxy_password"),
            no_proxy=tuple(part.strip() for part in no_proxy.split(",") if part.strip()),
        )
    else:
        policy = NetworkPolicy(
            mode=mode,  # type: ignore[arg-type]
            no_proxy=tuple(part.strip() for part in no_proxy.split(",") if part.strip()),
            system_proxy_state=system_proxy_state,  # type: ignore[arg-type]
            system_proxy_url=system_proxy_url,
        )

    llm_cfg = settings.get("llm", {}) if isinstance(settings.get("llm"), dict) else {}
    primary_id = str(llm_cfg.get("primary_profile_id", ""))
    profiles = llm_cfg.get("profiles", []) if isinstance(llm_cfg.get("profiles"), list) else []
    primary = next(
        (
            profile
            for profile in profiles
            if isinstance(profile, dict) and profile.get("id") == primary_id
        ),
        None,
    )
    llm_key = (secrets.get("llm_keys") or {}).get(primary_id)
    embed_cfg = settings.get("embedding", {}) if isinstance(settings.get("embedding"), dict) else {}
    asr_cfg = settings.get("asr", {}) if isinstance(settings.get("asr"), dict) else {}
    asr_secret = secrets.get("asr") or {}

    result: dict[str, Any] = {"mode": mode, "targets": {}}
    if isinstance(primary, dict) and llm_key:
        provider = OpenAICompatLLMProvider(
            provider=str(primary.get("provider", "qwen")),
            base_url=str(primary.get("base_url", "")),
            model=str(primary.get("model", "")),
            api_key=str(llm_key),
            network_policy=policy,
        )
        result["targets"]["llm_models"] = await _run_target(
            provider.test_connectivity(timeout_ms=TIMEOUT_MS)
        )
    else:
        result["targets"]["llm_models"] = {"ok": False, "skipped": "missing LLM key/profile"}

    embedding_key = secrets.get("embedding_api_key")
    if embedding_key:
        embedding = OpenAICompatEmbeddingProvider(
            provider=str(embed_cfg.get("provider", "qwen")),
            base_url=str(embed_cfg.get("base_url", "")),
            model=str(embed_cfg.get("model", "")),
            api_key=str(embedding_key),
            network_policy=policy,
        )
        result["targets"]["embedding_models"] = await _run_target(
            embedding.test_connectivity(timeout_ms=TIMEOUT_MS)
        )
    else:
        result["targets"]["embedding_models"] = {
            "ok": False,
            "skipped": "missing embedding key",
        }

    if asr_secret.get("secret_key"):
        asr = DashScopeASRProvider(
            provider=str(asr_cfg.get("provider", "dashscope")),
            model=str(asr_cfg.get("engine", "paraformer-realtime-v2")),
            api_key=str(asr_secret.get("secret_key")),
            network_policy=policy,
        )
        result["targets"]["dashscope_asr_ws"] = await _run_target(
            asr.test_connectivity(timeout_ms=TIMEOUT_MS)
        )
    else:
        result["targets"]["dashscope_asr_ws"] = {"ok": False, "skipped": "missing ASR key"}
    return result


async def main() -> None:
    payload = json.load(sys.stdin)
    settings = _load_settings(str(payload["db_path"]))
    secrets = payload.get("secrets") or {}
    system_proxy_state = str(payload.get("system_proxy_state", "unavailable"))
    system_proxy_url = payload.get("system_proxy_url")
    custom_proxy_url = payload.get("custom_proxy_url") or system_proxy_url
    modes = payload.get("modes") or ["direct", "auto", "system", "custom"]

    results = []
    for mode in modes:
        results.append(
            await _run_mode(
                mode=str(mode),
                settings=settings,
                secrets=secrets,
                system_proxy_state=system_proxy_state,
                system_proxy_url=system_proxy_url,
                custom_proxy_url=custom_proxy_url,
            )
        )
    print(
        json.dumps(
            {
                "system_proxy_state": system_proxy_state,
                "results": results,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
