"""In-memory runtime secret store. Secrets are never persisted to disk or logged."""

from __future__ import annotations

from dataclasses import dataclass
from threading import RLock


@dataclass(frozen=True)
class SecretSyncSummary:
    """Non-sensitive summary returned after syncing runtime secrets."""

    synced: bool
    asr_configured: bool
    llm_key_count: int
    embedding_configured: bool
    proxy_configured: bool


class InMemorySecretStore:
    """Thread-safe, memory-only secret container."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._asr_secret_id: str | None = None
        self._asr_secret_key: str | None = None
        self._llm_keys: dict[str, str] = {}
        self._embedding_api_key: str | None = None
        self._proxy_password: str | None = None

    def __repr__(self) -> str:
        with self._lock:
            return (
                "InMemorySecretStore("
                f"asr_configured={self._has_asr_locked()}, "
                f"llm_key_count={len(self._llm_keys)}, "
                f"embedding_configured={bool(self._embedding_api_key)}, "
                f"proxy_configured={bool(self._proxy_password)})"
            )

    __str__ = __repr__

    def _has_asr_locked(self) -> bool:
        return bool(self._asr_secret_id and self._asr_secret_key)

    def sync(
        self,
        *,
        update_asr: bool = False,
        asr_secret_id: str | None = None,
        asr_secret_key: str | None = None,
        update_llm_keys: bool = False,
        llm_keys: dict[str, str] | None = None,
        update_embedding_key: bool = False,
        embedding_api_key: str | None = None,
        update_proxy_password: bool = False,
        proxy_password: str | None = None,
    ) -> SecretSyncSummary:
        """Replace specified secret groups in memory and return non-sensitive counts."""
        with self._lock:
            if update_asr:
                sid = (asr_secret_id or "").strip() or None
                skey = (asr_secret_key or "").strip() or None
                self._asr_secret_id = sid
                self._asr_secret_key = skey

            if update_llm_keys:
                cleaned: dict[str, str] = {}
                if llm_keys:
                    for profile_id, api_key in llm_keys.items():
                        pid = profile_id.strip()
                        key_val = (api_key or "").strip()
                        if pid and key_val:
                            cleaned[pid] = key_val
                self._llm_keys = cleaned

            if update_embedding_key:
                ekey = (embedding_api_key or "").strip() or None
                self._embedding_api_key = ekey

            if update_proxy_password:
                proxy_value = (proxy_password or "").strip() or None
                self._proxy_password = proxy_value

            return SecretSyncSummary(
                synced=True,
                asr_configured=self._has_asr_locked(),
                llm_key_count=len(self._llm_keys),
                embedding_configured=bool(self._embedding_api_key),
                proxy_configured=bool(self._proxy_password),
            )

    def has_asr_credentials(self) -> bool:
        with self._lock:
            return self._has_asr_locked()

    def get_asr_credentials(self) -> tuple[str | None, str | None]:
        with self._lock:
            return (self._asr_secret_id, self._asr_secret_key)

    def has_llm_key(self, profile_id: str) -> bool:
        with self._lock:
            return bool(self._llm_keys.get(profile_id))

    def get_llm_key(self, profile_id: str) -> str | None:
        with self._lock:
            return self._llm_keys.get(profile_id)

    def has_embedding_key(self) -> bool:
        with self._lock:
            return bool(self._embedding_api_key)

    def get_embedding_key(self) -> str | None:
        with self._lock:
            return self._embedding_api_key

    def has_proxy_password(self) -> bool:
        with self._lock:
            return bool(self._proxy_password)

    def get_proxy_password(self) -> str | None:
        with self._lock:
            return self._proxy_password

    def iter_secret_values(self) -> list[str]:
        """Return all active secret values strictly for log redaction."""
        with self._lock:
            values: list[str] = []
            if self._asr_secret_id and self._asr_secret_id not in {
                "__dashscope_api_key__",
                "__volcengine_access_token__",
                "dashscope",
                "volcengine",
            }:
                values.append(self._asr_secret_id)
            if self._asr_secret_key:
                values.append(self._asr_secret_key)
            values.extend(self._llm_keys.values())
            if self._embedding_api_key:
                values.append(self._embedding_api_key)
            if self._proxy_password:
                values.append(self._proxy_password)
            return values

    def clear(self) -> None:
        with self._lock:
            self._asr_secret_id = None
            self._asr_secret_key = None
            self._llm_keys.clear()
            self._embedding_api_key = None
            self._proxy_password = None
