"""Unified outbound network policy for LLM, Embedding, and DashScope ASR.

The policy intentionally never relies on ambient ``HTTP_PROXY`` / ``HTTPS_PROXY`` /
``ALL_PROXY`` variables. Proxies are selected only from this machine's persisted
network settings or from Electron's explicit Windows system-proxy resolution.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
import hashlib
import ipaddress
import json
import logging
import socket
import ssl
from typing import Any, Literal
from urllib.parse import quote, urlparse, urlunparse
import weakref

import httpx

from app.core.errors import AppError, ErrorCode
from app.core.logging import redact_text

logger = logging.getLogger(__name__)

NetworkMode = Literal["auto", "direct", "system", "custom"]
SystemProxyState = Literal["unavailable", "direct", "proxy"]
NetworkAttemptKind = Literal["direct", "proxy"]

VALID_NETWORK_MODES = frozenset({"auto", "direct", "system", "custom"})
VALID_SYSTEM_PROXY_STATES = frozenset({"unavailable", "direct", "proxy"})
PROXY_SCHEMES = frozenset({"http", "https", "socks5", "socks5h"})
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_AUTO_RETRY_CODES = frozenset(
    {
        ErrorCode.NETWORK_DNS_FAILED,
        ErrorCode.NETWORK_TLS_FAILED,
        ErrorCode.PROVIDER_UNREACHABLE,
    }
)

ADVICE_BY_CODE: dict[ErrorCode, str] = {
    ErrorCode.NETWORK_DNS_FAILED: "检查本机网络与 DNS；若仅代理可用，请切换系统代理或自定义代理",
    ErrorCode.NETWORK_PROXY_FAILED: "检查代理程序是否运行、地址端口与凭据是否正确；也可先切换直连",
    ErrorCode.NETWORK_TLS_FAILED: "检查系统时间、证书链、企业网络拦截或代理的 TLS 设置",
    ErrorCode.PROVIDER_TIMEOUT: "检查网络质量与服务商状态，或适当增大超时时间",
    ErrorCode.PROVIDER_AUTH_FAILED: "检查 API Key 是否有效、是否属于当前服务商与环境",
    ErrorCode.PROVIDER_UNREACHABLE: "检查目标地址、DNS、代理与网络连通性后重试",
    ErrorCode.PROVIDER_NOT_CONFIGURED: "请先在系统设置中补全服务商地址、模型与 API Key",
}


@dataclass(frozen=True)
class NetworkAttempt:
    """One outbound attempt in a policy-defined chain."""

    kind: NetworkAttemptKind
    source: Literal["direct", "system", "custom"]
    proxy_url: str | None = None

    @property
    def label(self) -> str:
        return "direct" if self.kind == "direct" else f"proxy:{self.source}"


def normalize_no_proxy(raw: str | None) -> tuple[str, ...]:
    """Normalize no_proxy entries and always protect local loopback."""

    seen: set[str] = set()
    entries: list[str] = []
    for item in str(raw or "").split(","):
        value = item.strip()
        if not value:
            continue
        key = value.lower()
        if key in seen:
            continue
        seen.add(key)
        entries.append(key)
    for loopback in ("127.0.0.1", "localhost", "::1"):
        if loopback not in seen:
            seen.add(loopback)
            entries.append(loopback)
    return tuple(entries)


def normalize_proxy_url(raw: str | None) -> str | None:
    """Validate a proxy URL and strip credentials/path; credentials use a separate secret field."""

    cleaned = str(raw or "").strip()
    if not cleaned:
        return None
    try:
        parsed = urlparse(cleaned)
        scheme = parsed.scheme.lower()
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise AppError(
            code=ErrorCode.NETWORK_PROXY_FAILED,
            status_code=400,
            message="代理地址格式无效，请检查协议、主机与端口",
            details={
                "network": {
                    "stage": "config",
                    "advice": ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                }
            },
        ) from exc
    if scheme not in PROXY_SCHEMES or not host:
        raise AppError(
            code=ErrorCode.NETWORK_PROXY_FAILED,
            status_code=400,
            message="代理地址必须是有效的 http://、https://、socks5:// 或 socks5h:// URL",
            details={
                "network": {
                    "stage": "config",
                    "advice": ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                }
            },
        )
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise AppError(
            code=ErrorCode.NETWORK_PROXY_FAILED,
            status_code=400,
            message="代理 URL 不得内嵌用户名或密码；请使用独立的代理用户名与加密密码字段",
            details={
                "network": {
                    "stage": "config",
                    "advice": ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                }
            },
        )

    host_part = f"[{host}]" if ":" in host and not host.startswith("[") else host
    netloc = f"{host_part}:{port}" if port is not None else host_part
    return urlunparse((scheme, netloc, "", "", "", ""))


def redact_proxy_url(raw: str | None) -> str:
    """Return a credential-free proxy URL suitable for status/diagnostic payloads."""

    cleaned = str(raw or "").strip()
    if not cleaned:
        return ""
    try:
        parsed = urlparse(cleaned)
        if not parsed.scheme or not parsed.hostname:
            return ""
        host_part = (
            f"[{parsed.hostname}]"
            if ":" in parsed.hostname and not parsed.hostname.startswith("[")
            else parsed.hostname
        )
        netloc = f"{host_part}:{parsed.port}" if parsed.port is not None else host_part
        return urlunparse((parsed.scheme.lower(), netloc, "", "", "", ""))
    except ValueError:
        return ""


def proxy_host_port(raw: str | None) -> tuple[str, int] | None:
    cleaned = str(raw or "").strip()
    if not cleaned:
        return None
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return None
    if not parsed.hostname:
        return None
    default_port = 443 if parsed.scheme.lower() == "https" else 1080 if parsed.scheme.startswith("socks") else 80
    return parsed.hostname, int(parsed.port or default_port)


def is_loopback_host(host: str | None) -> bool:
    cleaned = str(host or "").strip().lower()
    if cleaned in _LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


def _host_matches_no_proxy(host: str, no_proxy: tuple[str, ...]) -> bool:
    lowered = host.lower().strip(".")
    for entry in no_proxy:
        token = entry.strip().lower().lstrip("*").lstrip(".")
        if not token:
            continue
        if lowered == token or lowered.endswith(f".{token}"):
            return True
        try:
            if ipaddress.ip_address(lowered) in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return False


def _exception_chain(exc: BaseException) -> list[BaseException]:
    chain: list[BaseException] = []
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        next_exc = current.__cause__ or current.__context__
        current = next_exc if isinstance(next_exc, BaseException) else None
    return chain


def _classify_exception(exc: BaseException) -> str:
    chain = _exception_chain(exc)
    type_names = {type(item).__name__.lower() for item in chain}

    if isinstance(exc, httpx.ProxyError) or any("proxy" in name for name in type_names):
        return "proxy"
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException)) or any(
        isinstance(item, (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException))
        for item in chain
    ):
        return "timeout"
    if any(isinstance(item, socket.gaierror) for item in chain):
        return "dns"
    if any(isinstance(item, ssl.SSLError) for item in chain):
        return "tls"
    if "getaddrinfo" in str(exc).lower() or "name or service not known" in str(exc).lower():
        return "dns"
    if isinstance(exc, httpx.ConnectError):
        return "connect"
    return "unknown"


def is_pre_connect_exception(exc: BaseException) -> bool:
    """Return True only for pre-send connection establishment failures.

    ConnectError / ConnectTimeout / PoolTimeout happen before request bytes are sent to the
    model endpoint, so pool rebuild or `auto` proxy fallback cannot double-bill the model.
    ReadTimeout / ReadError / WriteError / RemoteProtocolError are deliberately excluded.
    """
    if isinstance(exc, httpx.ProxyError):
        return False
    return isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout))


def _exception_type_name(exc: BaseException) -> str:
    chain = _exception_chain(exc)
    for item in chain:
        if isinstance(item, (socket.gaierror, ssl.SSLError)):
            return type(item).__name__
    return type(exc).__name__


class SharedHttpClientPool:
    """Bounded per-event-loop httpx.AsyncClient pool for TLS/HTTP keep-alive reuse."""

    def __init__(
        self,
        *,
        max_clients: int = 8,
        keepalive_expiry: float = 45.0,
        max_connections: int = 20,
        max_keepalive_connections: int = 10,
    ) -> None:
        self._max_clients = max(1, int(max_clients))
        self._limits = httpx.Limits(
            max_connections=max(1, int(max_connections)),
            max_keepalive_connections=max(0, int(max_keepalive_connections)),
            keepalive_expiry=max(0.0, float(keepalive_expiry)),
        )
        self._entries: OrderedDict[
            tuple[int, str, str, str, str],
            tuple[weakref.ref[asyncio.AbstractEventLoop], httpx.AsyncClient],
        ] = OrderedDict()

    @staticmethod
    def _build_key(
        loop: asyncio.AbstractEventLoop,
        policy: NetworkPolicy,
        attempt: NetworkAttempt,
    ) -> tuple[int, str, str, str, str]:
        auth_digest = ""
        if attempt.kind == "proxy" and attempt.source == "custom" and (
            policy.proxy_username or policy.proxy_password
        ):
            payload = f"{policy.proxy_username}\x00{policy.proxy_password or ''}".encode("utf-8")
            auth_digest = hashlib.sha256(payload).hexdigest()
        return (id(loop), attempt.kind, attempt.source, attempt.proxy_url or "", auth_digest)

    def _prune_dead_loops(self) -> None:
        stale_keys: list[tuple[int, str, str, str, str]] = []
        for key, (loop_ref, client) in self._entries.items():
            loop = loop_ref()
            if loop is None or loop.is_closed() or client.is_closed:
                stale_keys.append(key)
        for key in stale_keys:
            self._entries.pop(key, None)

    async def get_client(
        self,
        policy: NetworkPolicy,
        attempt: NetworkAttempt,
        *,
        timeout_sec: float,
    ) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        self._prune_dead_loops()
        key = self._build_key(loop, policy, attempt)
        existing = self._entries.get(key)
        if existing is not None:
            loop_ref, client = existing
            if loop_ref() is loop and not client.is_closed:
                self._entries.move_to_end(key)
                return client
            self._entries.pop(key, None)

        client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_sec),
            trust_env=False,
            proxy=policy.httpx_proxy(attempt),
            limits=self._limits,
        )
        self._entries[key] = (weakref.ref(loop), client)
        self._entries.move_to_end(key)

        evicted_to_close: list[httpx.AsyncClient] = []
        while len(self._entries) > self._max_clients:
            _old_key, (old_loop_ref, old_client) = self._entries.popitem(last=False)
            old_loop = old_loop_ref()
            if old_loop is loop and not old_client.is_closed:
                evicted_to_close.append(old_client)
        for old_client in evicted_to_close:
            try:
                await old_client.aclose()
            except Exception:
                pass
        return client

    async def discard_client(self, policy: NetworkPolicy, attempt: NetworkAttempt) -> None:
        loop = asyncio.get_running_loop()
        key = self._build_key(loop, policy, attempt)
        entry = self._entries.pop(key, None)
        if entry is None:
            return
        loop_ref, client = entry
        if loop_ref() is loop and not client.is_closed:
            try:
                await client.aclose()
            except Exception:
                pass

    async def aclose(self) -> None:
        current_loop = asyncio.get_running_loop()
        entries = list(self._entries.values())
        self._entries.clear()
        for loop_ref, client in entries:
            loop = loop_ref()
            if loop is current_loop and not client.is_closed:
                try:
                    await client.aclose()
                except Exception:
                    pass

    def cached_count(self) -> int:
        self._prune_dead_loops()
        return len(self._entries)


class NetworkPolicy:
    """Immutable per-resolution network policy shared by all outbound providers."""

    def __init__(
        self,
        *,
        mode: NetworkMode = "auto",
        proxy_url: str | None = None,
        proxy_username: str = "",
        proxy_password: str | None = None,
        no_proxy: tuple[str, ...] | None = None,
        system_proxy_state: SystemProxyState = "unavailable",
        system_proxy_url: str | None = None,
        secret_values_provider: Callable[[], Iterable[str]] | None = None,
        http_client_pool: SharedHttpClientPool | None = None,
    ) -> None:
        self.mode = mode if mode in VALID_NETWORK_MODES else "auto"
        self.proxy_url = (
            normalize_proxy_url(proxy_url)
            if self.mode == "custom"
            else str(proxy_url or "").strip() or None
        )
        self.proxy_username = str(proxy_username or "").strip()
        self.proxy_password = str(proxy_password or "").strip() or None
        self.no_proxy = normalize_no_proxy(",".join(no_proxy or ()))
        self.system_proxy_state = (
            system_proxy_state
            if system_proxy_state in VALID_SYSTEM_PROXY_STATES
            else "unavailable"
        )
        self.system_proxy_url = (
            normalize_proxy_url(system_proxy_url)
            if self.system_proxy_state == "proxy"
            else None
        )
        # Runtime secret values (API keys, proxy password) used to redact upstream error text
        # before it reaches the API response. Injected by the provider registry; never persisted.
        self._secret_values_provider = secret_values_provider
        self._http_client_pool = http_client_pool

    @property
    def has_http_client_pool(self) -> bool:
        return self._http_client_pool is not None

    def _runtime_secrets(self) -> list[str] | None:
        """Runtime secret values for redaction, or `None` when clean redaction is impossible.

        Upstream error text is only passed through when every runtime secret can be scrubbed:
        a missing provider, a raising provider, or a secret shorter than the 4 characters
        `redact_text` requires all fail closed (no upstream detail at all).
        """
        provider = self._secret_values_provider
        if provider is None:
            return None
        try:
            values = list(provider())
        except Exception:
            return None
        secrets: list[str] = []
        for value in values:
            if not isinstance(value, str) or not value:
                continue
            if len(value) < 4:
                return None
            secrets.append(value)
            # Upstream text is whitespace-folded before the second redaction pass, so a secret that
            # contains whitespace must also be scrubbed in its folded form; otherwise an echo with a
            # different amount of whitespace would survive both passes.
            folded = " ".join(value.split())
            if folded != value and len(folded) >= 4:
                secrets.append(folded)
        return secrets

    @classmethod
    def from_settings(
        cls,
        settings: dict[str, Any],
        *,
        system_proxy_state: SystemProxyState = "unavailable",
        system_proxy_url: str | None = None,
        proxy_password: str | None = None,
        secret_values_provider: Callable[[], Iterable[str]] | None = None,
        http_client_pool: SharedHttpClientPool | None = None,
    ) -> NetworkPolicy:
        raw = settings.get("network") if isinstance(settings.get("network"), dict) else {}
        raw_mode = str((raw or {}).get("mode", "auto")).strip().lower()
        mode: NetworkMode = (
            raw_mode if raw_mode in VALID_NETWORK_MODES else "auto"  # type: ignore[assignment]
        )
        raw_no_proxy = str((raw or {}).get("no_proxy", "localhost,127.0.0.1"))
        return cls(
            mode=mode,
            proxy_url=str((raw or {}).get("proxy_url", "")),
            proxy_username=str((raw or {}).get("proxy_username", "")),
            proxy_password=proxy_password,
            no_proxy=tuple(part.strip() for part in raw_no_proxy.split(",") if part.strip()),
            system_proxy_state=system_proxy_state,
            system_proxy_url=system_proxy_url,
            secret_values_provider=secret_values_provider,
            http_client_pool=http_client_pool,
        )

    @property
    def proxy_configured(self) -> bool:
        if self.mode == "custom":
            return bool(self.proxy_url)
        if self.mode in {"system", "auto"}:
            return self.system_proxy_state == "proxy" and bool(self.system_proxy_url)
        return False

    @property
    def active_proxy_url(self) -> str | None:
        if self.mode == "custom":
            return self.proxy_url
        if self.mode in {"system", "auto"} and self.system_proxy_state == "proxy":
            return self.system_proxy_url
        return None

    @property
    def proxy_source(self) -> str:
        if self.mode == "custom":
            return "custom"
        if self.mode == "system":
            return "system" if self.system_proxy_state == "proxy" else self.system_proxy_state
        if self.mode == "auto":
            return "system" if self.system_proxy_state == "proxy" else "none"
        return "none"

    def public_proxy_info(self) -> dict[str, Any]:
        return {
            "configured": self.proxy_configured,
            "source": self.proxy_source,
            "url": redact_proxy_url(self.active_proxy_url),
            "has_credentials": bool(self.proxy_username or self.proxy_password),
        }

    def _proxy_auth(self) -> tuple[str, str] | None:
        if not self.proxy_username and not self.proxy_password:
            return None
        return (self.proxy_username, self.proxy_password or "")

    def httpx_proxy(self, attempt: NetworkAttempt) -> httpx.Proxy | None:
        if attempt.kind != "proxy" or not attempt.proxy_url:
            return None
        auth = self._proxy_auth() if attempt.source == "custom" else None
        return httpx.Proxy(attempt.proxy_url, auth=auth)

    def websocket_proxy_url(self, attempt: NetworkAttempt) -> str | None:
        if attempt.kind != "proxy" or not attempt.proxy_url:
            return None
        if attempt.source != "custom" or not (self.proxy_username or self.proxy_password):
            return attempt.proxy_url
        parsed = urlparse(attempt.proxy_url)
        username = quote(self.proxy_username, safe="")
        password = quote(self.proxy_password or "", safe="")
        auth = f"{username}:{password}@" if password else f"{username}@"
        return urlunparse(
            (
                parsed.scheme,
                f"{auth}{parsed.netloc}",
                parsed.path,
                parsed.params,
                parsed.query,
                parsed.fragment,
            )
        )

    def iter_attempts(self, target_url: str) -> list[NetworkAttempt]:
        """Return the ordered direct/proxy attempts for a target URL."""

        parsed = urlparse(target_url)
        host = parsed.hostname or ""
        if is_loopback_host(host) or _host_matches_no_proxy(host, self.no_proxy):
            return [NetworkAttempt(kind="direct", source="direct")]

        if self.mode == "direct":
            return [NetworkAttempt(kind="direct", source="direct")]

        if self.mode == "system":
            if self.system_proxy_state == "unavailable":
                raise self._system_proxy_unavailable()
            if self.system_proxy_state == "direct" or not self.system_proxy_url:
                return [NetworkAttempt(kind="direct", source="direct")]
            return [
                NetworkAttempt(
                    kind="proxy",
                    source="system",
                    proxy_url=self.system_proxy_url,
                )
            ]

        if self.mode == "custom":
            if not self.proxy_url:
                raise AppError(
                    code=ErrorCode.NETWORK_PROXY_FAILED,
                    status_code=502,
                    message="自定义代理模式已启用，但尚未配置代理地址",
                    details={
                        "network": {
                            "mode": self.mode,
                            "proxy_used": False,
                            "proxy_source": "custom",
                            "stage": "config",
                            "advice": ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                        }
                    },
                )
            return [
                NetworkAttempt(
                    kind="proxy",
                    source="custom",
                    proxy_url=self.proxy_url,
                )
            ]

        # auto: always try direct first; append the resolved system proxy only as fallback.
        attempts = [NetworkAttempt(kind="direct", source="direct")]
        if self.system_proxy_state == "proxy" and self.system_proxy_url:
            attempts.append(
                NetworkAttempt(
                    kind="proxy",
                    source="system",
                    proxy_url=self.system_proxy_url,
                )
            )
        return attempts

    def _system_proxy_unavailable(self) -> AppError:
        return AppError(
            code=ErrorCode.NETWORK_PROXY_FAILED,
            status_code=502,
            message=(
                "已选择系统代理，但 Electron 未能解析 Windows 系统代理。"
                "请检查 Windows 代理/PAC 设置，或改用直连/自定义代理"
            ),
            details={
                "network": {
                    "mode": self.mode,
                    "proxy_used": False,
                    "proxy_source": "system",
                    "stage": "config",
                    "advice": ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                }
            },
        )

    def should_retry(self, attempt: NetworkAttempt, attempts: list[NetworkAttempt], error: AppError) -> bool:
        if self.mode != "auto" or attempt.kind != "direct":
            return False
        if attempts[-1] is attempt:
            return False
        if error.code not in _AUTO_RETRY_CODES:
            return False
        network = error.details.get("network", {}) if isinstance(error.details, dict) else {}
        stage = str(network.get("stage", ""))
        return stage in {"dns", "tls", "connect", "websocket_handshake"}

    def async_client(
        self,
        attempt: NetworkAttempt,
        *,
        timeout_sec: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> httpx.AsyncClient:
        try:
            return httpx.AsyncClient(
                timeout=httpx.Timeout(timeout_sec),
                transport=transport,
                trust_env=False,
                # Injected transports (tests/offline adapters) own their full routing.
                proxy=self.httpx_proxy(attempt) if transport is None else None,
            )
        except ImportError as exc:
            raise AppError(
                code=ErrorCode.NETWORK_PROXY_FAILED,
                status_code=502,
                message="当前代理类型缺少可选依赖（SOCKS 需要 socksio），请安装依赖或改用 HTTP 代理",
                details={
                    "network": {
                        "mode": self.mode,
                        "attempt": attempt.label,
                        "proxy_used": attempt.kind == "proxy",
                        "proxy_source": attempt.source,
                        "stage": "config",
                        "exception_type": type(exc).__name__,
                        "advice": ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                    }
                },
            ) from exc
        except ValueError as exc:
            raise AppError(
                code=ErrorCode.NETWORK_PROXY_FAILED,
                status_code=502,
                message="代理或 HTTP 客户端配置无效，请检查代理地址",
                details={
                    "network": {
                        "mode": self.mode,
                        "attempt": attempt.label,
                        "proxy_used": attempt.kind == "proxy",
                        "proxy_source": attempt.source,
                        "stage": "config",
                        "exception_type": type(exc).__name__,
                        "advice": ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                    }
                },
            ) from exc

    @asynccontextmanager
    async def acquire_async_client(
        self,
        attempt: NetworkAttempt,
        *,
        timeout_sec: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> AsyncIterator[httpx.AsyncClient]:
        """Borrow a pooled AsyncClient when no custom transport is injected, else create one."""
        if transport is None and self._http_client_pool is not None:
            try:
                client = await self._http_client_pool.get_client(
                    self, attempt, timeout_sec=timeout_sec
                )
            except ImportError as exc:
                raise AppError(
                    code=ErrorCode.NETWORK_PROXY_FAILED,
                    status_code=502,
                    message="当前代理类型缺少可选依赖（SOCKS 需要 socksio），请安装依赖或改用 HTTP 代理",
                    details={
                        "network": {
                            "mode": self.mode,
                            "attempt": attempt.label,
                            "proxy_used": attempt.kind == "proxy",
                            "proxy_source": attempt.source,
                            "stage": "config",
                            "exception_type": type(exc).__name__,
                            "advice": ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                        }
                    },
                ) from exc
            except ValueError as exc:
                raise AppError(
                    code=ErrorCode.NETWORK_PROXY_FAILED,
                    status_code=502,
                    message="代理或 HTTP 客户端配置无效，请检查代理地址",
                    details={
                        "network": {
                            "mode": self.mode,
                            "attempt": attempt.label,
                            "proxy_used": attempt.kind == "proxy",
                            "proxy_source": attempt.source,
                            "stage": "config",
                            "exception_type": type(exc).__name__,
                            "advice": ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                        }
                    },
                ) from exc
            yield client
            return
        async with self.async_client(
            attempt,
            timeout_sec=timeout_sec,
            transport=transport,
        ) as client:
            yield client

    async def discard_pooled_client(self, attempt: NetworkAttempt) -> None:
        if self._http_client_pool is not None:
            await self._http_client_pool.discard_client(self, attempt)

    def map_http_exception(
        self,
        exc: BaseException,
        *,
        target_label: str,
        attempt: NetworkAttempt,
        timeout_ms: int,
    ) -> AppError:
        stage = _classify_exception(exc)
        code = ErrorCode.PROVIDER_UNREACHABLE
        if stage == "tls":
            code = ErrorCode.NETWORK_TLS_FAILED
        elif attempt.kind == "proxy" and stage in {"dns", "connect", "timeout", "proxy"}:
            code = ErrorCode.NETWORK_PROXY_FAILED
        elif stage == "dns":
            code = ErrorCode.NETWORK_DNS_FAILED
        elif stage == "timeout":
            code = ErrorCode.PROVIDER_TIMEOUT
        elif stage == "proxy":
            code = ErrorCode.NETWORK_PROXY_FAILED

        if code == ErrorCode.NETWORK_DNS_FAILED:
            message = f"{target_label} 域名解析失败"
        elif code == ErrorCode.NETWORK_PROXY_FAILED:
            message = (
                f"{target_label} 代理连接或转发超时"
                if stage == "timeout"
                else f"{target_label} 代理连接失败"
            )
        elif code == ErrorCode.NETWORK_TLS_FAILED:
            message = f"{target_label} TLS 握手失败"
        elif code == ErrorCode.PROVIDER_TIMEOUT:
            message = f"{target_label} 网络请求超时（{timeout_ms}ms）"
        else:
            message = f"{target_label} 无法建立网络连接"

        status_code = 504 if code == ErrorCode.PROVIDER_TIMEOUT else 502
        return AppError(
            code=code,
            status_code=status_code,
            message=message,
            details={
                "network": {
                    "mode": self.mode,
                    "attempt": attempt.label,
                    "proxy_used": attempt.kind == "proxy",
                    "proxy_source": attempt.source,
                    "stage": stage,
                    "exception_type": _exception_type_name(exc),
                    "advice": ADVICE_BY_CODE[code],
                }
            },
        )

    def map_http_status(
        self,
        status_code: int,
        *,
        target_label: str,
        attempt: NetworkAttempt,
        response_text: str | None = None,
    ) -> AppError:
        # Fail closed: without a usable runtime-secret provider nothing from the provider body is
        # passed through, so a non-`sk-` key or the proxy password can never reach the response.
        secrets = self._runtime_secrets()
        upstream_code: str | None = None
        upstream_message: str | None = None
        # `suppressed` means redaction could not be guaranteed, so nothing was passed through.
        upstream_state = "suppressed"
        if secrets is not None:
            upstream_code, upstream_message = _extract_upstream_error(
                response_text,
                secrets=secrets,
            )
            upstream_state = "extracted" if (upstream_code or upstream_message) else "none"
        if status_code in (401, 403):
            code = ErrorCode.PROVIDER_AUTH_FAILED
            message = f"{target_label} 服务商拒绝凭据（HTTP {status_code}）"
            mapped_status = 502
        elif status_code == 407:
            code = ErrorCode.NETWORK_PROXY_FAILED
            message = f"{target_label} 代理要求认证或凭据无效（HTTP 407）"
            mapped_status = 502
        else:
            code = ErrorCode.PROVIDER_UNREACHABLE
            message = f"{target_label} 服务商返回异常状态 HTTP {status_code}"
            mapped_status = 502

        # The upstream detail stays in `details.network` only. `message` is rendered by the UI and
        # is also what downstream `logger.warning("... %s", exc)` writes, and providers may echo
        # the offending request text (content inspection), which must never reach the UI, the
        # persisted `error_message`, or the diagnostics bundle (SSOT §4.5).
        advice = _resolve_http_status_advice(
            status_code=status_code,
            code=code,
            upstream_code=upstream_code,
            upstream_message=upstream_message,
        )
        network_details: dict[str, Any] = {
            "mode": self.mode,
            "attempt": attempt.label,
            "proxy_used": attempt.kind == "proxy",
            "proxy_source": attempt.source,
            "stage": "http_status",
            "http_status": status_code,
            "advice": advice,
        }
        if upstream_code:
            network_details["upstream_code"] = upstream_code
        if upstream_message:
            network_details["upstream_message"] = upstream_message

        # `upstream_message` is deliberately NOT logged: providers may echo the offending request
        # text (content-inspection errors quote the input), and log files are exported in the
        # diagnostics bundle, which must never contain transcript or knowledge-base text
        # (SSOT §4.5). Only the short, redacted `upstream_code` and the state
        # (`extracted` / `none` / `suppressed`) are safe to persist.
        logger.warning(
            "provider_http_status_error target=%s code=%s http_status=%s mode=%s attempt=%s "
            "upstream_code=%s upstream_detail=%s",
            target_label,
            code.value,
            status_code,
            self.mode,
            attempt.label,
            upstream_code or "",
            upstream_state,
        )
        return AppError(
            code=code,
            status_code=mapped_status,
            message=message,
            details={"network": network_details},
        )

    def map_websocket_exception(
        self,
        exc: BaseException,
        *,
        target_label: str,
        attempt: NetworkAttempt,
        timeout_ms: int,
    ) -> AppError:
        if attempt.kind == "proxy" and (
            isinstance(exc, ImportError)
            or "python-socks" in str(exc).lower()
            or "socksio" in str(exc).lower()
        ):
            return AppError(
                code=ErrorCode.NETWORK_PROXY_FAILED,
                status_code=502,
                message=(
                    f"{target_label} 代理依赖缺失或不兼容，"
                    "请安装 python-socks/socksio 或改用 HTTP 代理"
                ),
                details={
                    "network": {
                        "mode": self.mode,
                        "attempt": attempt.label,
                        "proxy_used": True,
                        "proxy_source": attempt.source,
                        "stage": "config",
                        "exception_type": type(exc).__name__,
                        "advice": ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                    }
                },
            )
        status_code = _extract_status_code(exc)
        if status_code in (401, 403):
            return AppError(
                code=ErrorCode.PROVIDER_AUTH_FAILED,
                status_code=502,
                message=f"{target_label} 服务商拒绝凭据（HTTP {status_code}）",
                details={
                    "network": {
                        "mode": self.mode,
                        "attempt": attempt.label,
                        "proxy_used": attempt.kind == "proxy",
                        "proxy_source": attempt.source,
                        "stage": "websocket_handshake",
                        "http_status": status_code,
                        "advice": ADVICE_BY_CODE[ErrorCode.PROVIDER_AUTH_FAILED],
                    }
                },
            )
        if status_code == 407:
            return AppError(
                code=ErrorCode.NETWORK_PROXY_FAILED,
                status_code=502,
                message=f"{target_label} 代理要求认证或凭据无效（HTTP 407）",
                details={
                    "network": {
                        "mode": self.mode,
                        "attempt": attempt.label,
                        "proxy_used": True,
                        "proxy_source": attempt.source,
                        "stage": "websocket_handshake",
                        "http_status": 407,
                        "advice": ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                    }
                },
            )
        return self.map_http_exception(
            exc,
            target_label=target_label,
            attempt=attempt,
            timeout_ms=timeout_ms,
        )

    def log_network_failure(self, error: AppError, *, target_label: str) -> None:
        network = error.details.get("network", {}) if isinstance(error.details, dict) else {}
        logger.warning(
            "provider_network_failure target=%s code=%s mode=%s attempt=%s proxy_used=%s "
            "proxy_source=%s stage=%s exception=%s",
            target_label,
            error.code.value,
            network.get("mode", self.mode),
            network.get("attempt", ""),
            network.get("proxy_used", False),
            network.get("proxy_source", ""),
            network.get("stage", ""),
            network.get("exception_type", ""),
        )


def _extract_status_code(exc: BaseException) -> int | None:
    response = getattr(exc, "response", None)
    if response is not None:
        status = getattr(response, "status_code", None)
        if isinstance(status, int):
            return status
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    return None


UPSTREAM_CODE_MAX_CHARS = 80
UPSTREAM_MESSAGE_MAX_CHARS = 240
# Bound how much of a provider error body is parsed; huge HTML/text error pages are never useful.
MAX_UPSTREAM_ERROR_BODY_BYTES = 8 * 1024
# Dynamic advice is limited to status codes where providers return actionable business errors
# (arrears / free-tier exhaustion / content inspection / rate limiting). Every other status keeps
# the static per-code advice so a heuristic can never mislabel a server or gateway failure.
DYNAMIC_ADVICE_STATUS_CODES = frozenset({400, 401, 403, 429})


def _clean_upstream_snippet(
    raw: Any,
    *,
    max_len: int,
    secrets: Iterable[str] = (),
) -> str | None:
    """Normalize one whitelisted upstream field: scalars only, redacted, length-capped.

    Redaction runs twice on purpose: once on the raw value, so a runtime secret that itself
    contains whitespace (e.g. a proxy password like `ab  cd`) is scrubbed before folding can
    change it, and once after folding, so patterns that only match the normalized text are
    caught as well.
    """
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
        return None
    text = redact_text(str(raw), secrets)
    text = " ".join(text.split()).strip()
    if not text:
        return None
    text = redact_text(text, secrets)
    if len(text) > max_len:
        text = text[: max_len - 3].rstrip() + "..."
    return text


def _extract_upstream_error(
    response_text: str | None,
    *,
    secrets: Iterable[str] = (),
) -> tuple[str | None, str | None]:
    """Extract sanitized (upstream_code, upstream_message) from a JSON error body.

    Only whitelisted structured fields are read: `error.code` / `error.type` / `code` /
    `error_code` for the code and `error.message` / `message` / `error_message` / `detail`
    for the message. A string `error`, non-JSON, HTML, or non-object bodies yield no upstream
    detail at all, so arbitrary provider text never reaches the API response or the logs.
    """
    if not response_text or not response_text.strip():
        return None, None
    try:
        parsed = json.loads(response_text.strip())
    except (json.JSONDecodeError, ValueError):
        return None, None
    if not isinstance(parsed, dict):
        return None, None

    err_obj = parsed.get("error")
    code_raw: Any = None
    msg_raw: Any = None
    if isinstance(err_obj, dict):
        code_raw = err_obj.get("code") or err_obj.get("type")
        msg_raw = err_obj.get("message")
    if not code_raw:
        code_raw = parsed.get("code") or parsed.get("error_code")
    if not msg_raw:
        msg_raw = parsed.get("message") or parsed.get("error_message") or parsed.get("detail")

    code = _clean_upstream_snippet(
        code_raw,
        max_len=UPSTREAM_CODE_MAX_CHARS,
        secrets=secrets,
    )
    message = _clean_upstream_snippet(
        msg_raw,
        max_len=UPSTREAM_MESSAGE_MAX_CHARS,
        secrets=secrets,
    )
    return code, message


def _resolve_http_status_advice(
    *,
    status_code: int,
    code: ErrorCode,
    upstream_code: str | None,
    upstream_message: str | None,
) -> str:
    if status_code not in DYNAMIC_ADVICE_STATUS_CODES:
        return ADVICE_BY_CODE[code]
    combined = f"{upstream_code or ''} {upstream_message or ''}".lower()
    if "arrearage" in combined or "good standing" in combined or "insufficient_balance" in combined:
        return "服务商账户可能已欠费或余额不足，请检查账户费用状态或核对当前 API Key 是否已更新"
    if "freetier" in combined or "free tier" in combined or "allocationquota" in combined:
        return "该模型免费额度可能已用尽或过期，请在服务商控制台关闭「仅使用免费额度」或检查配额"
    if "datainspection" in combined or "inappropriate" in combined or "content_filter" in combined:
        return "部分输入内容触发了服务商内容安全审核，请检查或精简对应文本后重试"
    if status_code == 400:
        return "服务商拒绝了本次请求参数（HTTP 400），请检查模型名称、API Key 所属账户配额/余额及输入长度"
    if status_code == 429:
        return "服务商触发频率或额度限流（HTTP 429），请稍后重试或检查配额上限"
    return ADVICE_BY_CODE[code]
