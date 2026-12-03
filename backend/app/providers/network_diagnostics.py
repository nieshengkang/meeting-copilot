"""Read-only network diagnostics for settings UI."""

from __future__ import annotations

import asyncio
import socket
import time
from typing import Any, Literal
from urllib.parse import urlparse

from app.core.errors import AppError, ErrorCode
from app.core.network import (
    ADVICE_BY_CODE,
    NetworkPolicy,
    proxy_host_port,
    redact_proxy_url,
)
from app.core.secrets import InMemorySecretStore
from app.providers.dashscope_asr import DEFAULT_DASHSCOPE_ASR_WS_URL
from app.providers.registry import ProviderRegistry
from app.providers.volcengine_asr import DEFAULT_VOLCENGINE_ASR_WS_URL

DEFAULT_DASHSCOPE_REALTIME_WS_URL = (
    "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime"
)
DEFAULT_TENCENT_DIAG_WS_URL = "wss://asr.cloud.tencent.com/asr/v2/"

DiagnosticService = Literal["llm", "embedding", "asr", "proxy"]
DiagnosticStage = Literal["config", "dns", "tcp", "https", "websocket"]
DiagnosticStatus = Literal["ok", "failed", "skipped"]


def _check(
    *,
    check_id: str,
    service: DiagnosticService,
    stage: DiagnosticStage,
    status: DiagnosticStatus,
    latency_ms: int = 0,
    code: str | None = None,
    message: str,
    advice: str = "",
    via: Literal["direct", "proxy", "none"] = "direct",
) -> dict[str, Any]:
    return {
        "id": check_id,
        "service": service,
        "stage": stage,
        "status": status,
        "latency_ms": max(0, int(latency_ms)),
        "code": code,
        "message": message,
        "advice": advice,
        "via": via,
    }


def _default_port(url: str) -> int:
    parsed = urlparse(url)
    if parsed.port:
        return int(parsed.port)
    return 443 if parsed.scheme.lower() in {"https", "wss"} else 80


async def _dns_lookup(host: str, port: int, timeout_s: float) -> None:
    loop = asyncio.get_running_loop()
    await asyncio.wait_for(
        loop.getaddrinfo(host, port, type=socket.SOCK_STREAM),
        timeout=timeout_s,
    )


async def _tcp_connect(host: str, port: int, timeout_s: float) -> None:
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(host, port),
        timeout=timeout_s,
    )
    _ = reader
    writer.close()
    try:
        await writer.wait_closed()
    except Exception:
        pass


async def _direct_network_checks(
    *,
    service: DiagnosticService,
    url: str,
    timeout_ms: int,
) -> list[dict[str, Any]]:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if not host:
        return [
            _check(
                check_id=f"{service}_config",
                service=service,
                stage="config",
                status="failed",
                code=ErrorCode.PROVIDER_NOT_CONFIGURED.value,
                message=f"{service.upper()} 未配置有效地址",
                advice=ADVICE_BY_CODE[ErrorCode.PROVIDER_NOT_CONFIGURED],
            )
        ]
    port = _default_port(url)
    timeout_s = max(0.1, timeout_ms / 1000.0)
    checks: list[dict[str, Any]] = []

    start = time.perf_counter()
    try:
        await _dns_lookup(host, port, timeout_s)
        checks.append(
            _check(
                check_id=f"{service}_dns",
                service=service,
                stage="dns",
                status="ok",
                latency_ms=int((time.perf_counter() - start) * 1000),
                message=f"{host} 域名解析成功",
            )
        )
    except Exception as exc:
        checks.append(
            _check(
                check_id=f"{service}_dns",
                service=service,
                stage="dns",
                status="failed",
                latency_ms=int((time.perf_counter() - start) * 1000),
                code=ErrorCode.NETWORK_DNS_FAILED.value,
                message=f"{host} 域名解析失败",
                advice=ADVICE_BY_CODE[ErrorCode.NETWORK_DNS_FAILED],
            )
        )
        _ = exc

    start = time.perf_counter()
    try:
        await _tcp_connect(host, port, timeout_s)
        checks.append(
            _check(
                check_id=f"{service}_tcp",
                service=service,
                stage="tcp",
                status="ok",
                latency_ms=int((time.perf_counter() - start) * 1000),
                message=f"{host}:{port} TCP 连接成功",
            )
        )
    except Exception:
        checks.append(
            _check(
                check_id=f"{service}_tcp",
                service=service,
                stage="tcp",
                status="failed",
                latency_ms=int((time.perf_counter() - start) * 1000),
                code=ErrorCode.PROVIDER_UNREACHABLE.value,
                message=f"{host}:{port} TCP 连接失败",
                advice=ADVICE_BY_CODE[ErrorCode.PROVIDER_UNREACHABLE],
            )
        )
    return checks


def _connectivity_failure_check(
    *,
    check_id: str,
    service: DiagnosticService,
    stage: DiagnosticStage,
    exc: AppError,
) -> dict[str, Any]:
    network = exc.details.get("network", {}) if isinstance(exc.details, dict) else {}
    attempt = str(network.get("attempt", ""))
    via: Literal["direct", "proxy", "none"] = (
        "proxy" if attempt.startswith("proxy") or network.get("proxy_used") else "direct"
    )
    advice = str(network.get("advice") or ADVICE_BY_CODE.get(exc.code, ""))
    return _check(
        check_id=check_id,
        service=service,
        stage=stage,
        status="failed",
        code=exc.code.value,
        message=exc.message,
        advice=advice,
        via=via,
    )


async def _service_connectivity_check(
    *,
    service: DiagnosticService,
    stage: DiagnosticStage,
    provider: Any,
    timeout_ms: int,
) -> dict[str, Any]:
    if getattr(provider, "is_mock", False):
        return _check(
            check_id=f"{service}_{stage}",
            service=service,
            stage=stage,
            status="skipped",
            message="当前为 Mock 模拟服务，未发起真实网络请求",
            via="none",
        )
    try:
        result = await asyncio.wait_for(
            provider.test_connectivity(timeout_ms=timeout_ms),
            timeout=max(0.5, timeout_ms / 1000.0 + 1.0),
        )
        return _check(
            check_id=f"{service}_{stage}",
            service=service,
            stage=stage,
            status="ok",
            latency_ms=result.latency_ms,
            message=result.message,
        )
    except asyncio.TimeoutError:
        error = AppError(
            code=ErrorCode.PROVIDER_TIMEOUT,
            status_code=504,
            message=f"{service.upper()} 网络诊断超时（{timeout_ms}ms）",
            details={
                "network": {
                    "advice": ADVICE_BY_CODE[ErrorCode.PROVIDER_TIMEOUT],
                }
            },
        )
        return _connectivity_failure_check(
            check_id=f"{service}_{stage}",
            service=service,
            stage=stage,
            exc=error,
        )
    except AppError as exc:
        return _connectivity_failure_check(
            check_id=f"{service}_{stage}",
            service=service,
            stage=stage,
            exc=exc,
        )


def _proxy_url_for_service(policy: NetworkPolicy, url: str) -> str | None:
    try:
        attempts = policy.iter_attempts(url)
    except AppError:
        return None
    for attempt in attempts:
        if attempt.kind == "proxy":
            return attempt.proxy_url
    return None


async def diagnose_network(
    *,
    settings: dict[str, Any],
    secrets: InMemorySecretStore,
    registry: ProviderRegistry,
    timeout_ms: int,
) -> dict[str, Any]:
    policy = registry.build_network_policy(settings, secrets)
    checks: list[dict[str, Any]] = []

    # Proxy configuration and reachability.
    if policy.mode == "system" and policy.system_proxy_state == "unavailable":
        checks.append(
            _check(
                check_id="proxy_config",
                service="proxy",
                stage="config",
                status="failed",
                code=ErrorCode.NETWORK_PROXY_FAILED.value,
                message="系统模式已启用，但 Electron 未解析到 Windows 系统代理",
                advice=ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                via="none",
            )
        )
    elif policy.mode == "custom" and not policy.proxy_url:
        checks.append(
            _check(
                check_id="proxy_config",
                service="proxy",
                stage="config",
                status="failed",
                code=ErrorCode.NETWORK_PROXY_FAILED.value,
                message="自定义代理模式已启用，但代理地址为空",
                advice=ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                via="none",
            )
        )
    else:
        proxy_url = policy.active_proxy_url
        if proxy_url:
            checks.append(
                _check(
                    check_id="proxy_config",
                    service="proxy",
                    stage="config",
                    status="ok",
                    message=f"已启用代理 {redact_proxy_url(proxy_url)}",
                    via="proxy",
                )
            )
            host_port = proxy_host_port(proxy_url)
            if host_port:
                proxy_host, proxy_port = host_port
                timeout_s = max(0.1, timeout_ms / 1000.0)
                start = time.perf_counter()
                try:
                    await _dns_lookup(proxy_host, proxy_port, timeout_s)
                    checks.append(
                        _check(
                            check_id="proxy_dns",
                            service="proxy",
                            stage="dns",
                            status="ok",
                            latency_ms=int((time.perf_counter() - start) * 1000),
                            message=f"代理主机 {proxy_host} 域名解析成功",
                            via="proxy",
                        )
                    )
                except Exception:
                    checks.append(
                        _check(
                            check_id="proxy_dns",
                            service="proxy",
                            stage="dns",
                            status="failed",
                            latency_ms=int((time.perf_counter() - start) * 1000),
                            code=ErrorCode.NETWORK_PROXY_FAILED.value,
                            message=f"代理主机 {proxy_host} 域名解析失败",
                            advice=ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                            via="proxy",
                        )
                    )
                start = time.perf_counter()
                try:
                    await _tcp_connect(proxy_host, proxy_port, timeout_s)
                    checks.append(
                        _check(
                            check_id="proxy_tcp",
                            service="proxy",
                            stage="tcp",
                            status="ok",
                            latency_ms=int((time.perf_counter() - start) * 1000),
                            message=f"代理 {proxy_host}:{proxy_port} TCP 连接成功",
                            via="proxy",
                        )
                    )
                except Exception:
                    checks.append(
                        _check(
                            check_id="proxy_tcp",
                            service="proxy",
                            stage="tcp",
                            status="failed",
                            latency_ms=int((time.perf_counter() - start) * 1000),
                            code=ErrorCode.NETWORK_PROXY_FAILED.value,
                            message=f"代理 {proxy_host}:{proxy_port} TCP 连接失败",
                            advice=ADVICE_BY_CODE[ErrorCode.NETWORK_PROXY_FAILED],
                            via="proxy",
                        )
                    )
        else:
            checks.append(
                _check(
                    check_id="proxy_config",
                    service="proxy",
                    stage="config",
                    status="skipped",
                    message="当前策略不使用代理",
                    via="none",
                )
            )

    service_specs: list[tuple[DiagnosticService, str, DiagnosticStage]] = []
    llm_cfg = settings.get("llm", {}) if isinstance(settings.get("llm"), dict) else {}
    profiles = llm_cfg.get("profiles", []) if isinstance(llm_cfg.get("profiles"), list) else []
    primary_id = llm_cfg.get("primary_profile_id")
    primary = next(
        (p for p in profiles if isinstance(p, dict) and p.get("id") == primary_id),
        None,
    )
    if isinstance(primary, dict) and str(primary.get("provider", "")).lower() != "mock":
        base_url = str(primary.get("base_url", "")).strip()
        if base_url:
            service_specs.append(("llm", base_url, "https"))
        else:
            checks.append(
                _check(
                    check_id="llm_config",
                    service="llm",
                    stage="config",
                    status="failed",
                    code=ErrorCode.PROVIDER_NOT_CONFIGURED.value,
                    message="LLM base_url 未配置",
                    advice=ADVICE_BY_CODE[ErrorCode.PROVIDER_NOT_CONFIGURED],
                )
            )
    else:
        checks.append(
            _check(
                check_id="llm_https",
                service="llm",
                stage="https",
                status="skipped",
                message="当前为 Mock 模拟 LLM，未发起真实网络请求",
                via="none",
            )
        )

    embed_cfg = settings.get("embedding", {}) if isinstance(settings.get("embedding"), dict) else {}
    if str(embed_cfg.get("provider", "mock")).lower() != "mock":
        base_url = str(embed_cfg.get("base_url", "")).strip()
        if base_url:
            service_specs.append(("embedding", base_url, "https"))
        else:
            checks.append(
                _check(
                    check_id="embedding_config",
                    service="embedding",
                    stage="config",
                    status="failed",
                    code=ErrorCode.PROVIDER_NOT_CONFIGURED.value,
                    message="Embedding base_url 未配置",
                    advice=ADVICE_BY_CODE[ErrorCode.PROVIDER_NOT_CONFIGURED],
                )
            )
    else:
        checks.append(
            _check(
                check_id="embedding_https",
                service="embedding",
                stage="https",
                status="skipped",
                message="当前为 Mock 模拟向量模型，未发起真实网络请求",
                via="none",
            )
        )

    asr_cfg = settings.get("asr", {}) if isinstance(settings.get("asr"), dict) else {}
    asr_provider = str(asr_cfg.get("provider", "mock")).strip().lower()
    if asr_provider in {"volcengine", "doubao", "bytedance"}:
        service_specs.append(("asr", DEFAULT_VOLCENGINE_ASR_WS_URL, "websocket"))
    elif asr_provider in {"dashscope", "aliyun", "alibaba"}:
        asr_engine = str(asr_cfg.get("engine", "")).strip()
        dashscope_url = (
            DEFAULT_DASHSCOPE_REALTIME_WS_URL
            if asr_engine == "qwen3-asr-flash-realtime"
            else DEFAULT_DASHSCOPE_ASR_WS_URL
        )
        service_specs.append(("asr", dashscope_url, "websocket"))
    elif asr_provider == "tencent":
        service_specs.append(("asr", DEFAULT_TENCENT_DIAG_WS_URL, "websocket"))
    else:
        checks.append(
            _check(
                check_id="asr_websocket",
                service="asr",
                stage="websocket",
                status="skipped",
                message="当前为 Mock 模拟语音识别，未发起真实 WebSocket 握手",
                via="none",
            )
        )

    direct_tasks = [
        _direct_network_checks(service=service, url=url, timeout_ms=timeout_ms)
        for service, url, _stage in service_specs
    ]
    direct_results = await asyncio.gather(*direct_tasks) if direct_tasks else []
    for group in direct_results:
        checks.extend(group)

    connectivity_tasks: list[asyncio.Future[dict[str, Any]]] = []
    try:
        for service, _url, stage in service_specs:
            if service == "llm":
                provider = registry.resolve_llm(settings, secrets)
            elif service == "embedding":
                provider = registry.resolve_embedding(settings, secrets)
            else:
                provider = registry.resolve_asr(settings, secrets)
            connectivity_tasks.append(
                asyncio.ensure_future(
                    _service_connectivity_check(
                        service=service,
                        stage=stage,
                        provider=provider,
                        timeout_ms=timeout_ms,
                    )
                )
            )
        if connectivity_tasks:
            checks.extend(await asyncio.gather(*connectivity_tasks))
    except AppError as exc:
        checks.append(
            _connectivity_failure_check(
                check_id=f"{service}_config",
                service=service,
                stage="config",
                exc=exc,
            )
        )
    finally:
        for task in connectivity_tasks:
            if not task.done():
                task.cancel()

    critical = [
        item
        for item in checks
        if item["stage"] in {"https", "websocket", "config"}
        and item["service"] != "proxy"
    ]
    ok = all(item["status"] != "failed" for item in critical)
    return {
        "mode": policy.mode,
        "proxy": policy.public_proxy_info(),
        "ok": ok,
        "checks": checks,
    }
