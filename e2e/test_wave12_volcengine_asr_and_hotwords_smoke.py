"""Cross-process Wave 12 Volcengine Seed-ASR v3, Qwen3-Realtime & dynamic hotwords smoke tests (M12-QA-001).

Anti-Fake scope note:
- Starts a real Python backend subprocess (127.0.0.1, ephemeral port, isolated MC_DATA_DIR).
- Starts real local loopback WebSocket servers speaking authentic Volcengine SAUC v3 binary framing
  and DashScope Qwen3 `/api-ws/v1/realtime` JSON framing to verify wire-level headers, Gzip JSON
  `corpus.context` hotword injection, strict exclusion of KB body paragraphs, two-pass `partial -> final`
  with word timestamps, and zero plaintext secret / zero raw `.wav/.pcm` persistence on disk.
- Real remote cloud API keys (Volcengine / DashScope) and live Windows WASAPI hardware microphone/loopback
  are NOT invoked in automated CI.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
import gzip
import io
import json
import os
from pathlib import Path
import queue
import secrets
import struct
import subprocess
import sys
import threading
import time
from typing import Any
import wave

import httpx
import pytest
import websockets
import websockets.sync.client

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"


def _make_16k_wav_bytes(duration_ms: int = 320) -> bytes:
    num_samples = int(16 * duration_ms)
    # Non-zero 16-bit PCM sine-like square samples so RMS > 0
    pcm = (b"\x40\x08" * (num_samples // 2)) + (b"\xc0\xf7" * (num_samples - num_samples // 2))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(pcm)
    return buf.getvalue()


def _pack_volc_server_response(payload: dict[str, Any], *, seq: int = 1, is_last: bool = False) -> bytes:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    gz = gzip.compress(raw)
    flags = 0x1 | (0x2 if is_last else 0x0)
    header = bytes((0x11, (0x9 << 4) | flags, 0x11, 0x00))
    return header + struct.pack(">iI", -abs(seq) if is_last else seq, len(gz)) + gz


class _LocalFakeASRServers:
    """Runs local loopback Volcengine v3 binary WS + Qwen3 Realtime WS servers on background thread."""

    def __init__(self) -> None:
        self.volc_port = 0
        self.qwen_port = 0
        self.volc_headers: list[dict[str, str]] = []
        self.volc_full_requests: list[dict[str, Any]] = []
        self.qwen_session_updates: list[dict[str, Any]] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop_event: asyncio.Event | None = None

    @property
    def volc_ws_url(self) -> str:
        return f"ws://127.0.0.1:{self.volc_port}/api/v3/sauc/bigmodel_async"

    @property
    def qwen_ws_url(self) -> str:
        return f"ws://127.0.0.1:{self.qwen_port}/api-ws/v1/realtime?model=qwen3-asr-flash-realtime"

    async def _volc_handler(self, ws: Any) -> None:
        req_headers = getattr(ws, "request", None)
        if req_headers is not None and hasattr(req_headers, "headers"):
            hdrs = {k.lower(): v for k, v in req_headers.headers.items()}
        else:
            raw_hdrs = getattr(ws, "request_headers", {})
            hdrs = {str(k).lower(): str(v) for k, v in raw_hdrs.items()}
        self.volc_headers.append(hdrs)

        audio_chunks = 0
        is_probe = False
        try:
            async for msg in ws:
                if not isinstance(msg, (bytes, bytearray)) or len(msg) < 8:
                    continue
                msg_type = (msg[1] >> 4) & 0x0F
                flags = msg[1] & 0x0F
                comp = msg[2] & 0x0F
                size = struct.unpack_from(">I", msg, 4)[0]
                body = bytes(msg[8 : 8 + size])
                if comp == 0x1 and body:
                    body = gzip.decompress(body)

                if msg_type == 0x1:
                    parsed = json.loads(body.decode("utf-8"))
                    self.volc_full_requests.append(parsed)
                    uid = str(parsed.get("user", {}).get("uid", ""))
                    is_probe = "probe" in uid
                elif msg_type == 0x2:
                    audio_chunks += 1
                    if not is_probe and audio_chunks == 2:
                        await ws.send(
                            _pack_volc_server_response(
                                {
                                    "result": {
                                        "utterances": [
                                            {
                                                "text": "正在评审轧差清算",
                                                "definite": False,
                                                "start_time": 0,
                                                "end_time": 120,
                                            }
                                        ]
                                    }
                                },
                                seq=1,
                            )
                        )
                        await ws.send(
                            _pack_volc_server_response(
                                {
                                    "result": {
                                        "utterances": [
                                            {
                                                "text": "正在评审轧差清算引擎与T+1对账规则。",
                                                "definite": True,
                                                "start_time": 0,
                                                "end_time": 280,
                                                "words": [
                                                    {"text": "正在评审", "start_time": 0, "end_time": 80},
                                                    {"text": "轧差清算引擎", "start_time": 80, "end_time": 180},
                                                    {
                                                        "text": "与T+1对账规则",
                                                        "start_time": 180,
                                                        "end_time": 280,
                                                        "punctuation": "。",
                                                    },
                                                ],
                                            }
                                        ]
                                    }
                                },
                                seq=2,
                            )
                        )
                    if flags & 0x2:
                        await ws.send(
                            _pack_volc_server_response(
                                {"result": {"utterances": []}},
                                seq=3,
                                is_last=True,
                            )
                        )
                        break
        except Exception:
            pass

    async def _qwen_handler(self, ws: Any) -> None:
        audio_appends = 0
        try:
            async for raw in ws:
                data = json.loads(raw if isinstance(raw, str) else raw.decode("utf-8"))
                ev_type = data.get("type")
                if ev_type == "session.update":
                    self.qwen_session_updates.append(data)
                    await ws.send(json.dumps({"type": "session.updated"}))
                elif ev_type == "input_audio_buffer.append":
                    audio_appends += 1
                    if audio_appends == 2:
                        await ws.send(
                            json.dumps(
                                {
                                    "type": "conversation.item.input_audio_transcription.completed",
                                    "transcript": "千问实时流式识别验证通过。",
                                    "begin_time": 0,
                                    "end_time": 240,
                                }
                            )
                        )
                elif ev_type == "input_audio_buffer.commit":
                    break
        except Exception:
            pass

    def start(self) -> _LocalFakeASRServers:
        def _runner() -> None:
            loop = asyncio.new_event_loop()
            self._loop = loop
            asyncio.set_event_loop(loop)

            async def _serve() -> None:
                self._stop_event = asyncio.Event()
                async with (
                    websockets.serve(self._volc_handler, "127.0.0.1", 0) as volc_srv,
                    websockets.serve(self._qwen_handler, "127.0.0.1", 0) as qwen_srv,
                ):
                    self.volc_port = volc_srv.sockets[0].getsockname()[1]
                    self.qwen_port = qwen_srv.sockets[0].getsockname()[1]
                    self._ready.set()
                    await self._stop_event.wait()

            loop.run_until_complete(_serve())
            loop.close()

        self._thread = threading.Thread(target=_runner, daemon=True)
        self._thread.start()
        assert self._ready.wait(timeout=10.0), "Local Fake ASR servers failed to start"
        return self

    def stop(self) -> None:
        if self._loop is not None and self._stop_event is not None:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        if self._thread is not None:
            self._thread.join(timeout=5.0)


class _BackendSubprocess:
    def __init__(self, data_dir: Path, extra_env: dict[str, str]) -> None:
        self.data_dir = data_dir
        self.extra_env = extra_env
        self.token = secrets.token_hex(32)
        self.proc: subprocess.Popen[str] | None = None
        self.host = ""
        self.port = 0
        self._stdout_q: queue.Queue[str | None] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._threads: list[threading.Thread] = []

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> _BackendSubprocess:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        pypath = env.get("PYTHONPATH", "")
        env.update(
            {
                "MC_HOST": "127.0.0.1",
                "MC_PORT": "0",
                "MC_AUTH_TOKEN": self.token,
                "MC_DATA_DIR": str(self.data_dir),
                "MC_LOG_LEVEL": "INFO",
                "PYTHONUNBUFFERED": "1",
                "PYTHONPATH": f"{BACKEND_DIR}{os.pathsep}{pypath}" if pypath else str(BACKEND_DIR),
                **self.extra_env,
            }
        )
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "app.main"],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert self.proc.stdout is not None and self.proc.stderr is not None

        def _drain_out() -> None:
            assert self.proc is not None and self.proc.stdout is not None
            try:
                for ln in self.proc.stdout:
                    self._stdout_q.put(ln)
            finally:
                self._stdout_q.put(None)

        def _drain_err() -> None:
            assert self.proc is not None and self.proc.stderr is not None
            for ln in self.proc.stderr:
                self._stderr_lines.append(ln)

        t1 = threading.Thread(target=_drain_out, daemon=True)
        t2 = threading.Thread(target=_drain_err, daemon=True)
        t1.start()
        t2.start()
        self._threads = [t1, t2]

        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            try:
                line = self._stdout_q.get(timeout=0.25)
            except queue.Empty:
                if self.proc.poll() is not None:
                    break
                continue
            if line is None:
                break
            stripped = line.strip()
            if stripped.startswith("{"):
                try:
                    obj = json.loads(stripped)
                    if obj.get("event") == "server.ready":
                        self.host = str(obj["host"])
                        self.port = int(obj["port"])
                        return self
                except json.JSONDecodeError:
                    pass
        self.stop()
        raise AssertionError("Backend failed to emit server.ready:\n" + "".join(self._stderr_lines))

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5.0)
        for t in self._threads:
            t.join(timeout=1.0)


@pytest.fixture(scope="module")
def w12_env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[_BackendSubprocess, _LocalFakeASRServers]]:
    fake_asr = _LocalFakeASRServers().start()
    data_dir = tmp_path_factory.mktemp("wave12_asr_smoke_data")
    backend = _BackendSubprocess(
        data_dir,
        extra_env={
            "MC_VOLCENGINE_ASR_WS_URL": fake_asr.volc_ws_url,
            "MC_DASHSCOPE_REALTIME_ASR_WS_URL": fake_asr.qwen_ws_url,
        },
    ).start()
    try:
        yield backend, fake_asr
    finally:
        backend.stop()
        fake_asr.stop()


def test_wave12_volcengine_v3_streaming_hotwords_privacy_and_qwen3_smoke(
    w12_env: tuple[_BackendSubprocess, _LocalFakeASRServers],
) -> None:
    backend, fake_asr = w12_env
    headers = {"X-MC-Token": backend.token}
    secret_volc_token = "VOLC_SECRET_TOKEN_E2E_889900"
    secret_kb_body = "CONFIDENTIAL_KB_BODY_PARAGRAPH_NEVER_SEND_TO_ASR_7766"

    with httpx.Client(base_url=backend.base_url, trust_env=False, timeout=15.0) as client:
        # 1. Upload KB Markdown with structured headings + confidential body, and add 1 glossary term
        md_bytes = (
            f"# 轧差清算引擎\n\n## Webhook幂等对账\n\n{secret_kb_body} 这里是绝密结算费率正文段落。\n"
        ).encode("utf-8")
        r_doc = client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=headers,
            files={"file": ("清结算架构规范_V2.0.md", md_bytes, "text/markdown")},
        )
        assert r_doc.status_code in (200, 201), r_doc.text

        r_term = client.post(
            "/api/v1/kbs/default/terms",
            headers=headers,
            json={"term": "T+1对账", "definition": "次日对账机制"},
        )
        assert r_term.status_code in (200, 201), r_term.text

        # 2. Configure Volcengine Seed-ASR (seedasr_twopass + hotwords_enabled=True) & sync secret
        cur_cfg = client.get("/api/v1/settings", headers=headers).json()
        cur_cfg["asr"] = {
            "provider": "volcengine",
            "app_id": "2489990001",
            "engine": "seedasr_twopass",
            "hotwords_enabled": True,
        }
        cur_cfg["audio"]["mic_enabled"] = False
        r_put = client.put("/api/v1/settings", headers=headers, json=cur_cfg)
        assert r_put.status_code == 200, r_put.text
        assert r_put.json()["asr"]["provider"] == "volcengine"
        assert r_put.json()["asr"]["engine"] == "seedasr_twopass"

        r_sec = client.put(
            "/api/v1/runtime/secrets",
            headers=headers,
            json={
                "asr": {
                    "secret_id": "2489990001",
                    "secret_key": secret_volc_token,
                }
            },
        )
        assert r_sec.status_code == 200 and r_sec.json()["asr_configured"] is True

        # 3. Real cross-process connectivity test & network diagnostics over binary v3 WS
        r_conn = client.post(
            "/api/v1/connectivity/test",
            headers=headers,
            json={"target": "asr", "timeout_ms": 5000},
        )
        assert r_conn.status_code == 200, r_conn.text
        assert r_conn.json()["ok"] is True
        assert r_conn.json()["is_mock"] is False
        assert fake_asr.volc_headers[-1]["x-api-app-key"] == "2489990001"
        assert fake_asr.volc_headers[-1]["x-api-access-key"] == secret_volc_token
        assert fake_asr.volc_headers[-1]["x-api-resource-id"] == "volc.seedasr.sauc.duration"

        # 3b. Also verify New Doubao Speech Console single-key X-Api-Key mode (empty app_id)
        cur_cfg["asr"]["app_id"] = ""
        r_put_new = client.put("/api/v1/settings", headers=headers, json=cur_cfg)
        assert r_put_new.status_code == 200, r_put_new.text
        r_conn_new = client.post(
            "/api/v1/connectivity/test",
            headers=headers,
            json={"target": "asr", "timeout_ms": 5000},
        )
        assert r_conn_new.status_code == 200, r_conn_new.text
        assert r_conn_new.json()["ok"] is True
        assert fake_asr.volc_headers[-1]["x-api-key"] == secret_volc_token
        assert "x-api-app-key" not in fake_asr.volc_headers[-1]
        assert fake_asr.volc_headers[-1]["x-api-resource-id"] == "volc.seedasr.sauc.duration"
        assert fake_asr.volc_headers[-1].get("x-api-request-id")

        r_diag = client.post("/api/v1/network/diagnose", headers=headers, json={"timeout_ms": 5000})
        assert r_diag.status_code == 200, r_diag.text
        asr_ws_chk = next(
            c for c in r_diag.json()["checks"] if c["service"] == "asr" and c["stage"] == "websocket"
        )
        assert asr_ws_chk["status"] == "ok"

        # 4. Stream real .wav replay through Volcengine v3 & verify WS events + wire hotwords privacy
        ws_events_url = f"ws://{backend.host}:{backend.port}/ws/events?token={backend.token}"
        received_finals: list[dict[str, Any]] = []
        received_partials: list[dict[str, Any]] = []

        with websockets.sync.client.connect(ws_events_url, open_timeout=10) as ws_events:
            first_status = json.loads(ws_events.recv(timeout=5))
            assert first_status["type"] == "status"
            assert first_status["payload"]["asr_provider"] == "volcengine"

            wav_bytes = _make_16k_wav_bytes(320)
            r_rep = client.post(
                "/api/v1/meetings/replay",
                headers=headers,
                files={"file": ("volc_smoke.wav", wav_bytes, "audio/wav")},
                data={"meeting_title": "PayCore网关评审", "speed": "10.0"},
            )
            assert r_rep.status_code == 202, r_rep.text
            mtg_id = r_rep.json()["meeting_id"]
            assert r_rep.json()["is_mock"] is False

            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline and not received_finals:
                try:
                    ev = json.loads(ws_events.recv(timeout=0.5))
                except TimeoutError:
                    continue
                if ev.get("type") == "transcript.partial":
                    received_partials.append(ev["payload"])
                elif ev.get("type") == "transcript.final":
                    received_finals.append(ev["payload"])

        assert received_partials, "Expected Volcengine partial transcript over /ws/events"
        assert received_finals, "Expected Volcengine two-pass final transcript over /ws/events"
        assert "轧差清算引擎" in received_finals[0]["text"]

        # Wait briefly for short WAV replay to finish closing cleanly
        time.sleep(0.3)

        # Wire-level verification of 3-tier dynamic hotwords & strict KB body exclusion!
        stream_req = fake_asr.volc_full_requests[-1]
        assert stream_req["request"]["enable_nonstream"] is True
        raw_ctx = stream_req["request"]["corpus"]["context"]
        ctx_words = [item["word"] for item in json.loads(raw_ctx)["hotwords"]]
        assert "T+1对账" in ctx_words
        assert any("PayCore" in w for w in ctx_words)
        assert "轧差清算引擎" in ctx_words
        assert "Webhook幂等对账" in ctx_words
        assert secret_kb_body not in raw_ctx
        assert "绝密结算费率正文段落" not in raw_ctx

        r_utts = client.get(f"/api/v1/meetings/{mtg_id}/utterances", headers=headers)
        assert r_utts.status_code == 200
        assert any("轧差清算引擎" in u["text"] for u in r_utts.json()["items"])

        # 5. Switch to DashScope `qwen3-asr-flash-realtime` and verify connectivity + streaming
        qwen_secret = "SK_QWEN3_REALTIME_SECRET_665544"
        cur_cfg = client.get("/api/v1/settings", headers=headers).json()
        cur_cfg["asr"] = {
            "provider": "dashscope",
            "app_id": "",
            "engine": "qwen3-asr-flash-realtime",
            "hotwords_enabled": True,
        }
        assert client.put("/api/v1/settings", headers=headers, json=cur_cfg).status_code == 200
        assert (
            client.put(
                "/api/v1/runtime/secrets",
                headers=headers,
                json={"asr": {"secret_id": "__dashscope_api_key__", "secret_key": qwen_secret}},
            ).status_code
            == 200
        )

        r_qwen_conn = client.post(
            "/api/v1/connectivity/test",
            headers=headers,
            json={"target": "asr", "timeout_ms": 5000},
        )
        assert r_qwen_conn.status_code == 200 and r_qwen_conn.json()["ok"] is True

        qwen_finals: list[dict[str, Any]] = []
        with websockets.sync.client.connect(ws_events_url, open_timeout=10) as ws_events:
            r_qrep = client.post(
                "/api/v1/meetings/replay",
                headers=headers,
                files={"file": ("qwen_smoke.wav", _make_16k_wav_bytes(320), "audio/wav")},
                data={"meeting_title": "Qwen3联调验证", "speed": "10.0"},
            )
            assert r_qrep.status_code == 202, r_qrep.text
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline and not qwen_finals:
                try:
                    ev = json.loads(ws_events.recv(timeout=0.5))
                except TimeoutError:
                    continue
                if ev.get("type") == "transcript.final":
                    qwen_finals.append(ev["payload"])

        assert qwen_finals and "千问实时流式识别验证通过" in qwen_finals[0]["text"]
        latest_qwen_upd = fake_asr.qwen_session_updates[-1]
        qwen_corpus = latest_qwen_upd["session"]["input_audio_transcription"]["corpus"]["text"]
        assert "T+1对账" in qwen_corpus
        assert secret_kb_body not in qwen_corpus

    # 6. Disk security & privacy audit: zero plaintext secrets and zero .wav/.pcm residue
    for p in backend.data_dir.rglob("*"):
        if not p.is_file():
            continue
        assert p.suffix.lower() not in {".wav", ".pcm"}, f"Unexpected raw audio residue: {p}"
        raw_bytes = p.read_bytes()
        assert secret_volc_token.encode("utf-8") not in raw_bytes, f"Plaintext Volcengine token leaked in {p}"
        assert qwen_secret.encode("utf-8") not in raw_bytes, f"Plaintext Qwen secret leaked in {p}"
