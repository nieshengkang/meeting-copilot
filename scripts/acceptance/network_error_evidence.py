"""Real local/remote error-mapping evidence for NetworkPolicy.

Uses no real API keys. The DashScope probe intentionally sends a dummy invalid key
to prove 401 is mapped to PROVIDER_AUTH_FAILED after a successful TLS exchange.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.errors import AppError
from app.core.network import NetworkPolicy
from app.providers.openai_compat import OpenAICompatLLMProvider


def _with_secret_provider(policy: NetworkPolicy, api_key: str) -> NetworkPolicy:
    return NetworkPolicy(
        mode=policy.mode,
        proxy_url=policy.proxy_url,
        proxy_username=policy.proxy_username,
        proxy_password=policy.proxy_password,
        no_proxy=policy.no_proxy,
        system_proxy_state=policy.system_proxy_state,
        system_proxy_url=policy.system_proxy_url,
        secret_values_provider=lambda: (api_key,),
    )


def _provider(policy: NetworkPolicy, base_url: str, api_key: str = "sk-dummy") -> OpenAICompatLLMProvider:
    return OpenAICompatLLMProvider(
        provider="qwen",
        base_url=base_url,
        model="qwen-plus",
        api_key=api_key,
        network_policy=_with_secret_provider(policy, api_key),
    )


async def _capture(coro: Any) -> dict[str, Any]:
    try:
        result = await coro
        return {"ok": bool(result.ok), "latency_ms": int(result.latency_ms)}
    except AppError as exc:
        network = exc.details.get("network", {}) if isinstance(exc.details, dict) else {}
        entry: dict[str, Any] = {
            "ok": False,
            "code": exc.code.value,
            "message": exc.message,
            "stage": network.get("stage"),
            "proxy_used": bool(network.get("proxy_used")),
            "advice": network.get("advice"),
        }
        for key in ("http_status", "upstream_code", "upstream_message"):
            if key in network:
                entry[key] = network[key]
        return entry


class _HangingHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        threading.Event().wait(5)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


async def main(out_path: str | None = None) -> None:
    direct = NetworkPolicy(mode="direct", no_proxy=("localhost", "127.0.0.1"))
    custom = NetworkPolicy(
        mode="custom",
        proxy_url="http://127.0.0.1:1",
        no_proxy=("localhost", "127.0.0.1"),
    )

    server = ThreadingHTTPServer(("127.0.0.1", 0), _HangingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    hang_port = int(server.server_address[1])

    try:
        dns_failure = await _capture(
            _provider(
                direct,
                "https://meeting-copilot-dns-does-not-exist.invalid/v1",
            ).test_connectivity(timeout_ms=4000)
        )
        proxy_failure = await _capture(
            _provider(
                custom,
                "https://dashscope.aliyuncs.com/compatible-mode/v1",
            ).test_connectivity(timeout_ms=2000)
        )
        timeout_failure = await _capture(
            _provider(
                direct,
                f"http://127.0.0.1:{hang_port}/v1",
            ).test_connectivity(timeout_ms=500)
        )
        auth_failure = await _capture(
            _provider(
                direct,
                "https://dashscope.aliyuncs.com/compatible-mode/v1",
                api_key="sk-invalid-acceptance-key",
            ).test_connectivity(timeout_ms=5000)
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    payload = {
        "dns_failure": dns_failure,
        "proxy_failure": proxy_failure,
        "timeout_failure": timeout_failure,
        "dashscope_auth_failure": auth_failure,
    }
    today = datetime.now().strftime("%Y-%m-%d")
    out_file = (
        pathlib.Path(out_path).resolve()
        if out_path
        else (
            pathlib.Path(__file__).resolve().parents[2]
            / "planning"
            / "progress"
            / today
            / "ccr-019-upstream-error-detail"
            / "real-network-error-evidence.json"
        )
    )
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"[INFO] Wrote evidence: {out_file}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=str,
        default=None,
        help="Output JSON path (defaults to planning/progress/<today>/ccr-019-upstream-error-detail/real-network-error-evidence.json).",
    )
    args = parser.parse_args()
    asyncio.run(main(out_path=args.out))
