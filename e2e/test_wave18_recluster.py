"""Cross-process Wave 18 re-clustering smoke tests (M18-BE-002 / M18-BE-003 / CCR-018).

Anti-Fake scope note:
- Spawns a real Python backend subprocess (127.0.0.1, ephemeral port, isolated MC_DATA_DIR).
- Verifies real HTTP auth (401), 404 / 409 / 422 envelopes, Schema v7 persistence read-back,
  read-only + idempotent suggestions, apply (utterances / derived segments / centroids /
  created + removed speakers / WS broadcasts), voiceprint cleanup coverage, meeting-delete
  cascade, and the 409 gate against a real WebSocket-controlled listening session.
- Voiceprint vectors are synthetic fixtures seeded straight into SQLite; the real
  sherpa-onnx CAM++ model is NOT executed here (see unit tests for the same boundary).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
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
from typing import Any

import httpx
import numpy as np
import pytest
import websockets.sync.client

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"

MEETING_ID = "mtg_e2e_w18"
CASCADE_MEETING_ID = "mtg_e2e_w18_cascade"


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
                for line in self.proc.stdout:
                    self._stdout_q.put(line)
            finally:
                self._stdout_q.put(None)

        def _drain_err() -> None:
            assert self.proc is not None and self.proc.stderr is not None
            for line in self.proc.stderr:
                self._stderr_lines.append(line)

        t1 = threading.Thread(target=_drain_out, daemon=True)
        t2 = threading.Thread(target=_drain_err, daemon=True)
        t1.start()
        t2.start()
        self._threads = [t1, t2]

        deadline = time.monotonic() + 30.0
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
                except json.JSONDecodeError:
                    continue
                if obj.get("event") == "server.ready":
                    self.host = str(obj["host"])
                    self.port = int(obj["port"])
                    return self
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
        for thread in self._threads:
            thread.join(timeout=1.0)


@pytest.fixture(scope="module")
def w18_backend(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_BackendSubprocess]:
    data_dir = tmp_path_factory.mktemp("wave18_recluster_smoke_data")
    backend = _BackendSubprocess(data_dir).start()
    try:
        yield backend
    finally:
        backend.stop()


# ---------------------------------------------------------------------------
# Fixtures seeded directly into the subprocess SQLite database
# ---------------------------------------------------------------------------


def _basis(index: int) -> np.ndarray:
    vector = np.zeros(192, dtype=np.float32)
    vector[index] = 1.0
    return vector


def _unit(vector: np.ndarray) -> np.ndarray:
    arr = np.asarray(vector, dtype=np.float32)
    return (arr / np.linalg.norm(arr)).astype(np.float32)


def _blob(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype="<f4").tobytes()


GROUP_A = [_unit(_basis(0) + 0.05 * _basis(index + 2)) for index in range(3)]
GROUP_B = [_unit(_basis(1) + 0.05 * _basis(index + 5)) for index in range(3)]
VEC_PERSIST = _unit(_basis(2) + 0.05 * _basis(9))
VEC_TEMP = _unit(_basis(5) + 0.05 * _basis(6))
VEC_NAMED = _unit(_basis(7) + 0.05 * _basis(8))
STALE_CENTROID = _unit(_basis(0) + 0.2 * _basis(1) + _basis(10))


def _seed(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        now = "2026-12-14T02:00:00Z"
        conn.executemany(
            """
            INSERT INTO meetings (id, title, kb_ids_json, status, source_mode, started_at, ended_at, duration_s, created_at)
            VALUES (?, ?, '[]', ?, 'live', ?, ?, 600, ?)
            """,
            [
                (MEETING_ID, "Wave18 重聚类冒烟", "ended", now, now, now),
                ("mtg_e2e_w18_paused", "Wave18 暂停会议", "paused", now, None, now),
                (CASCADE_MEETING_ID, "Wave18 级联会议", "ended", now, now, now),
            ],
        )
        conn.executemany(
            """
            INSERT INTO speakers (id, name, role, color, meeting_id, is_persistent, embedding_blob, sample_duration_ms, created_at, updated_at)
            VALUES (?, ?, 'other', ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("spk_e2e_a", "他人 1", "#E5484D", MEETING_ID, 0, _blob(STALE_CENTROID), 999, now, now),
                ("spk_e2e_b", "他人 2", "#8E4EC6", MEETING_ID, 0, None, 0, now, now),
                ("spk_e2e_persist", "产品-周云", "#0EA5E9", None, 1, _blob(_basis(2)), 5000, now, now),
                ("spk_e2e_temp", "他人 3", "#10B981", MEETING_ID, 0, _blob(_basis(5)), 1200, now, now),
                # Renamed by the user: must survive even when it becomes empty (fail-safe).
                ("spk_e2e_named", "开发-李工", "#14B8A6", MEETING_ID, 0, None, 0, now, now),
            ],
        )
        utterances = [
            ("utt_e2e_a0", "spk_e2e_a", "loopback", GROUP_A[0], 0),
            ("utt_e2e_a1", "spk_e2e_a", "loopback", GROUP_A[1], 1500),
            ("utt_e2e_a2", "spk_e2e_a", "loopback", GROUP_A[2], 3000),
            ("utt_e2e_b0", "spk_e2e_a", "loopback", GROUP_B[0], 5000),
            ("utt_e2e_b1", "spk_e2e_a", "loopback", GROUP_B[1], 6500),
            ("utt_e2e_b2", "spk_e2e_a", "loopback", GROUP_B[2], 8000),
            ("utt_e2e_persist", "spk_e2e_persist", "loopback", VEC_PERSIST, 10000),
            ("utt_e2e_temp", "spk_e2e_temp", "loopback", VEC_TEMP, 11500),
            ("utt_e2e_named", "spk_e2e_named", "loopback", VEC_NAMED, 14500),
        ]
        conn.executemany(
            """
            INSERT INTO utterances (id, meeting_id, speaker_id, channel, text, start_ms, end_ms, speaker_confidence, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0.6, ?)
            """,
            [
                (uid, MEETING_ID, speaker_id, channel, f"第 {uid} 句转写文本", start, start + 1200, now)
                for uid, speaker_id, channel, _vector, start in utterances
            ],
        )
        conn.execute(
            """
            INSERT INTO utterances (id, meeting_id, speaker_id, channel, text, start_ms, end_ms, speaker_confidence, created_at)
            VALUES ('utt_e2e_novec', ?, 'spk_self', 'mic', '没有声纹的句子', 16000, 17000, 1.0, ?)
            """,
            (MEETING_ID, now),
        )
        conn.executemany(
            """
            INSERT INTO utterance_voiceprints (utterance_id, meeting_id, speaker_id, embedding_blob, duration_ms, created_at_ms)
            VALUES (?, ?, ?, ?, 1200, 1794525600000)
            """,
            [
                (uid, MEETING_ID, speaker_id, _blob(vector))
                for uid, speaker_id, _channel, vector, _start in utterances
            ],
        )
        conn.executemany(
            """
            INSERT INTO segments (id, meeting_id, seq_num, speaker_id, speaker_name, speaker_color, start_ms, end_ms, raw_text, utterance_ids_json, is_merged, status, created_at)
            VALUES (?, ?, ?, 'spk_e2e_a', '他人 1', '#E5484D', ?, ?, ?, ?, 0, 'done', ?)
            """,
            [
                ("seg_e2e_a", MEETING_ID, 1, 0, 4200, "第一段", json.dumps(["utt_e2e_a0", "utt_e2e_a1", "utt_e2e_a2"]), now),
                ("seg_e2e_b", MEETING_ID, 2, 5000, 9200, "第二段", json.dumps(["utt_e2e_b0", "utt_e2e_b1", "utt_e2e_b2"]), now),
            ],
        )
        # Cascade fixture meeting with two vector-bearing sentences
        for index in range(2):
            uid = f"utt_e2e_cascade{index}"
            conn.execute(
                """
                INSERT INTO utterances (id, meeting_id, speaker_id, channel, text, start_ms, end_ms, speaker_confidence, created_at)
                VALUES (?, ?, 'spk_other', 'loopback', '级联句', ?, ?, 1.0, ?)
                """,
                (uid, CASCADE_MEETING_ID, index * 1500, index * 1500 + 1200, now),
            )
            conn.execute(
                """
                INSERT INTO utterance_voiceprints (utterance_id, meeting_id, speaker_id, embedding_blob, duration_ms, created_at_ms)
                VALUES (?, ?, 'spk_other', ?, 1200, 1794525600000)
                """,
                (uid, CASCADE_MEETING_ID, _blob(_basis(20 + index))),
            )
        conn.commit()
    finally:
        conn.close()


def _fetch(db_path: Path, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def _recv_until(
    ws: Any,
    predicate: Callable[[list[dict[str, Any]]], bool],
    *,
    timeout_s: float = 8.0,
) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        frames.append(json.loads(ws.recv(timeout=5)))
        if predicate(frames):
            return frames
    raise AssertionError(f"condition not met; received: {[f.get('type') for f in frames]}")


def _wait_state(ws: Any, state: str) -> dict[str, Any]:
    frames = _recv_until(
        ws,
        lambda items: any(
            frame.get("type") == "status" and frame.get("payload", {}).get("state") == state
            for frame in items
        ),
    )
    return next(
        frame["payload"]
        for frame in reversed(frames)
        if frame.get("type") == "status" and frame.get("payload", {}).get("state") == state
    )


def test_wave18_recluster_end_to_end_smoke(w18_backend: _BackendSubprocess) -> None:
    headers = {"X-MC-Token": w18_backend.token}
    _seed(w18_backend.db_path)
    suggest_url = f"/api/v1/meetings/{MEETING_ID}/speakers/recluster"
    apply_url = f"{suggest_url}/apply"

    with httpx.Client(base_url=w18_backend.base_url, timeout=15.0, trust_env=False) as client:
        # 1) Schema v7 exists in the real subprocess database
        assert _fetch(w18_backend.db_path, "SELECT COUNT(*) FROM utterance_voiceprints")[0][0] == 11

        # 2) Auth gate
        assert client.post(suggest_url).status_code == 401
        assert (
            client.post(
                apply_url,
                json={"assignments": [{"utterance_id": "utt_e2e_b0", "speaker_id": "spk_e2e_b"}]},
            ).status_code
            == 401
        )

        # 3) 404 for unknown meeting
        missing = client.post("/api/v1/meetings/mtg_missing/speakers/recluster", headers=headers)
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "MEETING_NOT_FOUND"

        with websockets.sync.client.connect(w18_backend.ws_url, open_timeout=10) as ws:
            ws.recv(timeout=5)  # initial idle status

            # 4) 409 against a real listening session (both endpoints)
            ws.send(
                json.dumps(
                    {
                        "type": "control",
                        "payload": {
                            "action": "start",
                            "meeting_title": "Wave18 进行中会议",
                            "source_mode": "mock",
                            "mic_enabled": True,
                        },
                    }
                )
            )
            listening = _wait_state(ws, "listening")
            live_meeting_id = str(listening["meeting_id"])
            assert live_meeting_id
            live_suggest = client.post(
                f"/api/v1/meetings/{live_meeting_id}/speakers/recluster", headers=headers
            )
            assert live_suggest.status_code == 409
            assert live_suggest.json()["error"]["code"] == "MEETING_ALREADY_ACTIVE"
            live_apply = client.post(
                f"/api/v1/meetings/{live_meeting_id}/speakers/recluster/apply",
                headers=headers,
                json={"assignments": [{"utterance_id": "utt_e2e_b0", "speaker_id": "spk_e2e_b"}]},
            )
            assert live_apply.status_code == 409
            assert live_apply.json()["error"]["code"] == "MEETING_ALREADY_ACTIVE"

            # 5) Paused / ended meetings are allowed (paused one has no vectors -> empty)
            paused = client.post(
                "/api/v1/meetings/mtg_e2e_w18_paused/speakers/recluster", headers=headers
            )
            assert paused.status_code == 200
            assert paused.json()["suggestions"] == []
            assert paused.json()["utterance_count"] == 0

            ws.send(json.dumps({"type": "control", "payload": {"action": "stop"}}))
            _wait_state(ws, "idle")

            # 6) Suggestions: read-only + idempotent, structure per CCR-018
            before = _fetch(
                w18_backend.db_path,
                "SELECT id, speaker_id, speaker_confidence FROM utterances ORDER BY id",
            )
            first = client.post(suggest_url, headers=headers)
            assert first.status_code == 200, first.text
            body = first.json()
            assert body["meeting_id"] == MEETING_ID
            assert body["cluster_count"] == 5
            assert body["utterance_count"] == 9
            assert len(body["suggestions"]) == 9
            by_id = {item["utterance_id"]: item for item in body["suggestions"]}
            assert "utt_e2e_novec" not in by_id
            for index in range(3):
                assert by_id[f"utt_e2e_a{index}"]["suggested_speaker_id"] == "spk_e2e_a"
                assert by_id[f"utt_e2e_a{index}"]["current_speaker_name"] == "他人 1"
                assert by_id[f"utt_e2e_b{index}"]["is_new_speaker"] is True
                assert 0.0 <= by_id[f"utt_e2e_b{index}"]["confidence"] <= 1.0
                assert by_id[f"utt_e2e_b{index}"]["text_snippet"]
            new_key = by_id["utt_e2e_b0"]["suggested_speaker_id"]
            assert new_key.startswith("new_")
            assert by_id["utt_e2e_persist"]["suggested_speaker_id"] == "spk_e2e_persist"
            assert by_id["utt_e2e_persist"]["suggested_speaker_name"] == "产品-周云"
            assert by_id["utt_e2e_temp"]["suggested_speaker_id"] == "spk_e2e_temp"
            # The renamed speaker owns no voiceprint, so its cluster is a new-speaker suggestion.
            assert by_id["utt_e2e_named"]["current_speaker_name"] == "开发-李工"
            assert by_id["utt_e2e_named"]["is_new_speaker"] is True
            assert by_id["utt_e2e_named"]["suggested_speaker_id"].startswith("new_")
            second = client.post(suggest_url, headers=headers)
            assert second.status_code == 200
            assert second.json() == body
            after = _fetch(
                w18_backend.db_path,
                "SELECT id, speaker_id, speaker_confidence FROM utterances ORDER BY id",
            )
            assert after == before

            # 7) 422 for illegal assignments
            for payload in (
                {"assignments": []},
                {"assignments": [{"utterance_id": "utt_e2e_b0", "speaker_id": "spk_unknown"}]},
                {"assignments": [{"utterance_id": "utt_unknown", "speaker_id": "spk_e2e_b"}]},
                {
                    "assignments": [
                        {"utterance_id": "utt_e2e_b0", "speaker_id": "spk_e2e_b"},
                        {"utterance_id": "utt_e2e_b0", "speaker_id": "spk_e2e_b"},
                    ]
                },
                {"assignments": [{"utterance_id": "utt_e2e_b0", "speaker_id": None}]},
            ):
                rejected = client.post(apply_url, headers=headers, json=payload)
                assert rejected.status_code == 422, (payload, rejected.text)
                assert rejected.json()["error"]["code"] == "VALIDATION_ERROR"

            # 8) Apply: new speaker, reassignment, empty-speaker removal (fail-safe)
            applied = client.post(
                apply_url,
                headers=headers,
                json={
                    "assignments": [
                        *[{"utterance_id": f"utt_e2e_b{i}", "speaker_id": new_key} for i in range(3)],
                        {"utterance_id": "utt_e2e_temp", "speaker_id": "spk_e2e_b"},
                        {"utterance_id": "utt_e2e_named", "speaker_id": "spk_e2e_b"},
                    ]
                },
            )
            assert applied.status_code == 200, applied.text
            applied_body = applied.json()
            assert applied_body["applied"] is True
            assert applied_body["updated_count"] == 5
            assert len(applied_body["created_speakers"]) == 1
            new_speaker = applied_body["created_speakers"][0]
            new_speaker_id = new_speaker["id"]
            assert new_speaker["name"] == "他人 4"
            assert new_speaker["has_voiceprint"] is True
            assert new_speaker["meeting_id"] == MEETING_ID
            # Unrenamed temporary speaker is removed; the user-renamed one survives.
            assert applied_body["removed_speaker_ids"] == ["spk_e2e_temp"]

            # WS broadcasts for the apply
            frames = _recv_until(
                ws,
                lambda items: sum(1 for f in items if f.get("type") == "utterance.speaker_updated") >= 5
                and any(
                    f.get("type") == "speaker.updated" and f.get("payload", {}).get("removed") is True
                    for f in items
                ),
            )
            utterance_events = [f["payload"] for f in frames if f.get("type") == "utterance.speaker_updated"]
            assert {p["utterance_id"] for p in utterance_events} == {
                "utt_e2e_b0",
                "utt_e2e_b1",
                "utt_e2e_b2",
                "utt_e2e_temp",
                "utt_e2e_named",
            }
            speaker_events = [f["payload"] for f in frames if f.get("type") == "speaker.updated"]
            assert {p["speaker_id"] for p in speaker_events} >= {
                new_speaker_id,
                "spk_e2e_a",
                "spk_e2e_b",
                "spk_e2e_temp",
            }
            removed_events = [p for p in speaker_events if p.get("removed") is True]
            assert [p["speaker_id"] for p in removed_events] == ["spk_e2e_temp"]

        # 9) Read back through the real REST API
        listed = client.get(f"/api/v1/meetings/{MEETING_ID}/utterances", headers=headers).json()["items"]
        owner = {item["utterance_id"]: item["speaker_id"] for item in listed}
        assert owner["utt_e2e_b0"] == owner["utt_e2e_b1"] == owner["utt_e2e_b2"] == new_speaker_id
        assert owner["utt_e2e_temp"] == "spk_e2e_b"
        assert owner["utt_e2e_named"] == "spk_e2e_b"
        assert owner["utt_e2e_a0"] == "spk_e2e_a"
        assert owner["utt_e2e_novec"] == "spk_self"
        speakers = client.get(
            "/api/v1/speakers", headers=headers, params={"scope": "meeting", "meeting_id": MEETING_ID}
        ).json()["items"]
        speaker_ids = {item["id"] for item in speakers}
        assert "spk_e2e_temp" not in speaker_ids
        assert {new_speaker_id, "spk_e2e_a", "spk_e2e_b", "spk_e2e_persist", "spk_e2e_named"} <= speaker_ids
        segments = client.get(f"/api/v1/meetings/{MEETING_ID}/segments", headers=headers).json()["items"]
        segment_speakers = {item["segment_id"]: item["speaker_id"] for item in segments}
        assert segment_speakers["seg_e2e_a"] == "spk_e2e_a"
        assert segment_speakers["seg_e2e_b"] == new_speaker_id
        assert set(owner.values()) <= speaker_ids | {"spk_self"}
        assert set(segment_speakers.values()) <= speaker_ids

        # 10) Centroids equal the normalized mean of member vectors; no dangling ids
        conn = sqlite3.connect(str(w18_backend.db_path))
        try:
            stored = {
                row[0]: np.frombuffer(row[1], dtype="<f4")
                for row in conn.execute("SELECT id, embedding_blob FROM speakers WHERE embedding_blob IS NOT NULL")
            }
            members: dict[str, list[np.ndarray]] = {}
            for speaker_id, blob in conn.execute(
                """
                SELECT u.speaker_id, v.embedding_blob
                FROM utterance_voiceprints v JOIN utterances u ON u.id = v.utterance_id
                WHERE u.meeting_id = ?
                """,
                (MEETING_ID,),
            ):
                members.setdefault(str(speaker_id), []).append(np.frombuffer(blob, dtype="<f4"))
            dangling = conn.execute(
                """
                SELECT COUNT(*) FROM utterances u
                LEFT JOIN speakers s ON s.id = u.speaker_id
                WHERE u.meeting_id = ? AND s.id IS NULL
                """,
                (MEETING_ID,),
            ).fetchone()[0]
            dangling_segments = conn.execute(
                """
                SELECT COUNT(*) FROM segments g
                LEFT JOIN speakers s ON s.id = g.speaker_id
                WHERE g.meeting_id = ? AND s.id IS NULL
                """,
                (MEETING_ID,),
            ).fetchone()[0]
            synced = conn.execute(
                """
                SELECT COUNT(*) FROM utterance_voiceprints v
                JOIN utterances u ON u.id = v.utterance_id
                WHERE v.speaker_id IS NOT u.speaker_id
                """
            ).fetchone()[0]
        finally:
            conn.close()
        assert dangling == 0 and dangling_segments == 0 and synced == 0
        for speaker_id in (new_speaker_id, "spk_e2e_a", "spk_e2e_b"):
            expected = _unit(np.mean(np.stack(members[speaker_id]), axis=0))
            assert np.allclose(stored[speaker_id], expected, atol=1e-5), speaker_id

        # 11) Meeting delete cascades the new table
        assert _fetch(
            w18_backend.db_path,
            "SELECT COUNT(*) FROM utterance_voiceprints WHERE meeting_id = ?",
            (CASCADE_MEETING_ID,),
        )[0][0] == 2
        deleted = client.delete(f"/api/v1/meetings/{CASCADE_MEETING_ID}", headers=headers)
        assert deleted.status_code == 200, deleted.text
        assert _fetch(
            w18_backend.db_path,
            "SELECT COUNT(*) FROM utterance_voiceprints WHERE meeting_id = ?",
            (CASCADE_MEETING_ID,),
        )[0][0] == 0

        # 12) Voiceprint cleanup covers the new table (single speaker, then all)
        single = client.delete("/api/v1/speakers/spk_e2e_a/voiceprint", headers=headers)
        assert single.status_code == 200, single.text
        assert single.json()["utterance_voiceprint_count"] == 3
        assert _fetch(
            w18_backend.db_path,
            "SELECT COUNT(*) FROM utterance_voiceprints WHERE meeting_id = ?",
            (MEETING_ID,),
        )[0][0] == 6
        partial = client.post(suggest_url, headers=headers).json()
        assert partial["utterance_count"] == 6

        cleared = client.delete("/api/v1/speakers/voiceprints", headers=headers)
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["utterance_voiceprint_count"] == 6
        assert cleared.json()["cleared_count"] >= 1
        assert _fetch(w18_backend.db_path, "SELECT COUNT(*) FROM utterance_voiceprints")[0][0] == 0
        empty = client.post(suggest_url, headers=headers).json()
        assert empty["utterance_count"] == 0
        assert empty["cluster_count"] == 0
        assert empty["suggestions"] == []
