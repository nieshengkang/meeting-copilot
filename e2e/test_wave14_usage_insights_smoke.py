"""Cross-process Wave 14 Usage Insights smoke tests (M14-QA-001 / CCR-006 / Decision 17).

Anti-Fake scope note:
- Spawns a real Python backend subprocess (127.0.0.1, ephemeral port, isolated MC_DATA_DIR).
- Verifies real HTTP auth (401), query validation (422), cross-process SQLite aggregation for
  `GET /api/v1/usage/by-provider` & `GET /api/v1/usage/daily`, UTC+8 midnight boundary bucketing,
  empty-day zero-filling, Mock isolation (`include_mock=false` vs `true`), dual-channel ASR
  usage persistence via real WebSocket session control, cascade deletion on `DELETE /api/v1/meetings/{id}`,
  and backward compatibility of `GET /api/v1/usage/summary`.
- Real cloud vendor invoice reconciliation (Volcengine / DashScope console billing) is NOT
  executed in automated CI; estimated CNY amounts use the approved local reference table (2026-12-11).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import queue
import secrets
import sqlite3
import subprocess
import sys
import threading
import time

import httpx
import pytest
import websockets.sync.client

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"


class _BackendSubprocess:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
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

    @property
    def ws_url(self) -> str:
        return f"ws://{self.host}:{self.port}/ws/events?token={self.token}"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "meeting_copilot.db"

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
                "MC_RUNTIME_PROFILE": "development",
                "MC_LOG_LEVEL": "INFO",
                "PYTHONUNBUFFERED": "1",
                "PYTHONPATH": f"{BACKEND_DIR}{os.pathsep}{pypath}" if pypath else str(BACKEND_DIR),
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
def w14_backend(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_BackendSubprocess]:
    data_dir = tmp_path_factory.mktemp("wave14_usage_smoke_data")
    backend = _BackendSubprocess(data_dir).start()
    try:
        yield backend
    finally:
        backend.stop()


def test_wave14_usage_insights_end_to_end_smoke(w14_backend: _BackendSubprocess) -> None:
    headers = {"X-MC-Token": w14_backend.token}

    # trust_env=False: local 127.0.0.1 backend must never go through HTTP_PROXY / NO_PROXY
    # (httpx 0.28 raises InvalidURL when NO_PROXY contains a bracketed IPv6 literal such as `[::1]`).
    with httpx.Client(base_url=w14_backend.base_url, timeout=10.0, trust_env=False) as client:
        # 1. Auth & validation gates
        assert client.get("/api/v1/usage/by-provider").status_code == 401
        assert client.get("/api/v1/usage/daily").status_code == 401
        assert (
            client.get("/api/v1/usage/daily", params={"range": "all"}, headers=headers).status_code
            == 422
        )
        assert (
            client.get(
                "/api/v1/usage/by-provider",
                params={"tz_offset_minutes": -999},
                headers=headers,
            ).status_code
            == 422
        )

        # 2. Real WS dual-channel mock session records 2 ASR usage rows (OD-020)
        with websockets.sync.client.connect(w14_backend.ws_url, open_timeout=10) as ws:
            # Consume initial idle status
            ws.recv(timeout=5)
            ws.send(
                json.dumps(
                    {
                        "type": "control",
                        "payload": {
                            "action": "start",
                            "meeting_title": "Wave14 双路冒烟会议",
                            "source_mode": "mock",
                            "mic_enabled": True,
                        },
                    }
                )
            )
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                msg = json.loads(ws.recv(timeout=5))
                if msg.get("type") == "status" and msg.get("payload", {}).get("state") == "listening":
                    break
            time.sleep(0.12)
            ws.send(json.dumps({"type": "control", "payload": {"action": "stop"}}))
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                msg = json.loads(ws.recv(timeout=5))
                if msg.get("type") == "status" and msg.get("payload", {}).get("state") == "idle":
                    break

        # Verify mock rows are excluded when include_mock=false, included with ¥0 when include_mock=true
        bp_no_mock = client.get(
            "/api/v1/usage/by-provider",
            params={"range": "30d", "tz_offset_minutes": 480, "include_mock": "false"},
            headers=headers,
        )
        assert bp_no_mock.status_code == 200
        assert bp_no_mock.json()["items"] == []

        bp_with_mock = client.get(
            "/api/v1/usage/by-provider",
            params={"range": "30d", "tz_offset_minutes": 480, "include_mock": "true"},
            headers=headers,
        )
        assert bp_with_mock.status_code == 200
        mock_items = bp_with_mock.json()["items"]
        asr_mock = next((i for i in mock_items if i["kind"] == "asr" and i["is_mock"]), None)
        assert asr_mock is not None
        assert asr_mock["record_count"] == 2  # OD-020 dual-channel!
        assert asr_mock["estimated_cost_cny"] == 0.0
        assert asr_mock["unit_price_ref"]["basis"] == "mock"

        # 3. Seed realistic multi-provider non-mock usage records into isolated SQLite DB
        now_utc = datetime.now(timezone.utc)
        tz_cn = timezone(timedelta(minutes=480))
        today_cn = now_utc.astimezone(tz_cn).date()
        # Local 00:30 today in UTC+8 -> crosses UTC midnight when local time is UTC+8
        cn_early_today_utc = datetime(
            today_cn.year, today_cn.month, today_cn.day, 0, 30, 0, tzinfo=tz_cn
        ).astimezone(timezone.utc)
        two_days_ago_utc = (cn_early_today_utc - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        early_today_iso = cn_early_today_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

        conn = sqlite3.connect(w14_backend.db_path)
        try:
            conn.execute(
                """
                INSERT INTO meetings (id, title, status, source_mode, started_at, ended_at, duration_s, kb_ids_json, created_at)
                VALUES (?, ?, 'ended', 'live', ?, ?, 3600, '["default"]', ?)
                """,
                ("mtg_e2e_w14", "Wave14 真实厂商聚合验证", early_today_iso, early_today_iso, early_today_iso),
            )
            conn.executemany(
                """
                INSERT INTO usage_records (
                    id, meeting_id, kind, provider, model, is_mock,
                    audio_ms, input_tokens, output_tokens, estimated_cost_cny, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        "usg_e2e_volc_1",
                        "mtg_e2e_w14",
                        "asr",
                        "volcengine",
                        "seedasr_twopass",
                        0,
                        3_600_000,
                        0,
                        0,
                        1.0,
                        early_today_iso,
                    ),
                    (
                        "usg_e2e_ds_1",
                        "mtg_e2e_w14",
                        "llm",
                        "dashscope",
                        "qwen-plus",
                        0,
                        0,
                        10_000,
                        5_000,
                        0.018,
                        early_today_iso,
                    ),
                    (
                        "usg_e2e_gen_1",
                        "mtg_e2e_w14",
                        "llm",
                        "openai_compat",
                        "deepseek-chat",
                        0,
                        0,
                        2_000,
                        1_000,
                        0.01,
                        two_days_ago_utc,
                    ),
                ],
            )
            conn.commit()
        finally:
            conn.close()

        # 4. Query /usage/by-provider and verify sorting, pricing_updated_at & basis tags
        bp_real = client.get(
            "/api/v1/usage/by-provider",
            params={"range": "30d", "tz_offset_minutes": 480, "include_mock": "false"},
            headers=headers,
        )
        assert bp_real.status_code == 200
        bp_json = bp_real.json()
        assert bp_json["pricing_updated_at"] == "2026-12-11"
        assert [i["provider"] for i in bp_json["items"]] == [
            "volcengine",
            "dashscope",
            "openai_compat",
        ]
        assert bp_json["items"][0]["unit_price_ref"]["basis"] == "provider_table"
        assert bp_json["items"][2]["unit_price_ref"]["basis"] == "generic"
        assert bp_json["total"]["estimated_cost_cny"] == pytest.approx(1.028, rel=1e-4)

        # 5. Query /usage/daily for 7d & 30d with UTC+8 midnight boundary verification
        daily_7 = client.get(
            "/api/v1/usage/daily",
            params={"range": "7d", "tz_offset_minutes": 480, "include_mock": "false"},
            headers=headers,
        )
        assert daily_7.status_code == 200
        d7_days = daily_7.json()["days"]
        assert len(d7_days) == 7
        assert d7_days[-1]["date"] == today_cn.isoformat()
        assert d7_days[-1]["estimated_cost_cny"] == pytest.approx(1.018, rel=1e-4)
        assert d7_days[-2]["estimated_cost_cny"] == 0.0  # Zero-filled empty day!
        assert d7_days[-3]["estimated_cost_cny"] == pytest.approx(0.01, rel=1e-4)

        daily_30 = client.get(
            "/api/v1/usage/daily",
            params={"range": "30d", "tz_offset_minutes": 480, "include_mock": "false"},
            headers=headers,
        )
        assert daily_30.status_code == 200
        assert len(daily_30.json()["days"]) == 30

        # 6. Verify /usage/summary backward compatibility
        summary = client.get(
            "/api/v1/usage/summary",
            params={"meeting_id": "mtg_e2e_w14"},
            headers=headers,
        )
        assert summary.status_code == 200
        s_json = summary.json()
        assert s_json["meeting"]["estimated_cost_cny"] == pytest.approx(1.028, rel=1e-4)

        # 7. Verify cascade deletion removes records from /by-provider (OD-022)
        del_res = client.delete("/api/v1/meetings/mtg_e2e_w14", headers=headers)
        assert del_res.status_code == 200
        bp_after_del = client.get(
            "/api/v1/usage/by-provider",
            params={"range": "all", "include_mock": "false"},
            headers=headers,
        )
        assert bp_after_del.status_code == 200
        assert bp_after_del.json()["items"] == []
