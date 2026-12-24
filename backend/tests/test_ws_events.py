"""AC-6 tests: WebSocket /ws/events auth (4401), status push, ping/pong, control, and errors."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.schemas import WSEventType


@pytest.mark.parametrize("url", ["/ws/events", "/ws/events?token=invalid-token"])
def test_ws_rejects_unauthorized_with_4401(client: TestClient, url: str) -> None:
    with client.websocket_connect(url) as ws:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
        assert exc_info.value.code == 4401


def test_ws_subprotocol_auth_and_initial_status(
    client: TestClient, auth_token: str
) -> None:
    with client.websocket_connect(
        "/ws/events",
        subprotocols=[f"mc-token.{auth_token}"],
    ) as ws:
        first = ws.receive_json()
        assert first["type"] == "status"
        assert first["seq"] == 1
        assert isinstance(first["ts_ms"], int)
        payload = dict(first["payload"])
        assert payload.pop("audio_backend") in {"wasapi", "mock"}
        assert payload.pop("diarization_backend") in {
            "sherpa_onnx",
            "disabled",
            "unavailable",
        }
        output_dev_name = payload.pop("output_device_name")
        assert isinstance(output_dev_name, str) and len(output_dev_name) > 0
        assert payload == {
            "state": "idle",
            "backend_ready": True,
            "ws_connected": True,
            "runtime_profile": "development",
            "real_audio_capture": False,
            "asr_provider": "mock",
            "output_device_id": "default",
            "meeting_id": None,
            "meeting_title": None,
            "elapsed_ms": 0,
            "source_mode": "mock",
            "is_mock": True,
            "mic_enabled": True,
            "silence_warning": False,
            "audio_levels": {"loopback": 0.0, "mic": 0.0},
            "asr_status": {"loopback": "idle", "mic": "idle"},
            "error": None,
        }


def test_ws_ping_pong_and_control_state_transitions(
    client: TestClient, auth_token: str
) -> None:
    with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
        init_status = ws.receive_json()
        assert init_status["type"] == "status"
        assert init_status["payload"]["state"] == "idle"
        assert init_status["seq"] == 1

        # ping -> pong
        ws.send_json(
            {
                "type": "ping",
                "ts_ms": 1763620000100,
                "seq": 1,
                "payload": {"client_ts_ms": 1763620000100},
            }
        )
        pong = ws.receive_json()
        assert pong["type"] == "pong"
        assert pong["seq"] == 2
        assert pong["payload"] == {"client_ts_ms": 1763620000100}

        # pause while idle -> error
        ws.send_json({"type": "control", "payload": {"action": "pause"}})
        err = ws.receive_json()
        assert err["type"] == "error"
        assert err["seq"] == 3
        assert err["payload"]["code"] == "INVALID_STATE_TRANSITION"

        # start -> listening
        ws.send_json(
            {
                "type": "control",
                "payload": {"action": "start", "meeting_title": "M1 Review"},
            }
        )
        listening = ws.receive_json()
        assert listening["type"] == "status"
        assert listening["seq"] == 4
        assert listening["payload"]["state"] == "listening"

        # explain_now while listening -> status ack + NO_UTTERANCE_TO_EXPLAIN notice (CCR-023)
        ws.send_json({"type": "control", "payload": {"action": "explain_now"}})
        explain_ack = ws.receive_json()
        assert explain_ack["type"] == "status"
        assert explain_ack["seq"] == 5
        assert explain_ack["payload"]["state"] == "listening"

        explain_empty = ws.receive_json()
        assert explain_empty["type"] == "error"
        assert explain_empty["seq"] == 6
        assert explain_empty["payload"]["code"] == "NO_UTTERANCE_TO_EXPLAIN"

        # pause -> paused
        ws.send_json({"type": "control", "payload": {"action": "pause"}})
        paused = ws.receive_json()
        assert paused["type"] == "status"
        assert paused["seq"] == 7
        assert paused["payload"]["state"] == "paused"

        # resume via start -> listening
        ws.send_json({"type": "control", "payload": {"action": "start"}})
        resumed = ws.receive_json()
        assert resumed["type"] == "status"
        assert resumed["seq"] == 8
        assert resumed["payload"]["state"] == "listening"

        # stop -> idle
        ws.send_json({"type": "control", "payload": {"action": "stop"}})
        stopped = ws.receive_json()
        assert stopped["type"] == "status"
        assert stopped["seq"] == 9
        assert stopped["payload"]["state"] == "idle"


def test_ws_invalid_payloads_emit_error_and_keep_connection_open(
    client: TestClient, auth_token: str
) -> None:
    with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
        assert ws.receive_json()["type"] == "status"

        # 1. Invalid JSON
        ws.send_text("{not-json")
        err1 = ws.receive_json()
        assert err1["type"] == "error"
        assert err1["payload"]["code"] == "INVALID_JSON"

        # 2. Non-object JSON
        ws.send_text("[1, 2, 3]")
        err2 = ws.receive_json()
        assert err2["type"] == "error"
        assert err2["payload"]["code"] == "VALIDATION_ERROR"

        # 3. Missing type
        ws.send_json({"payload": {}})
        err3 = ws.receive_json()
        assert err3["type"] == "error"
        assert err3["payload"]["code"] == "VALIDATION_ERROR"

        # 4. Unknown event type
        ws.send_json({"type": "nonexistent.event", "payload": {}})
        err4 = ws.receive_json()
        assert err4["type"] == "error"
        assert err4["payload"]["code"] == "UNSUPPORTED_EVENT"

        # 5. Invalid control action
        ws.send_json({"type": "control", "payload": {"action": "destroy"}})
        err5 = ws.receive_json()
        assert err5["type"] == "error"
        assert err5["payload"]["code"] == "VALIDATION_ERROR"

        # Connection must still be alive for valid messages
        ws.send_json({"type": "ping", "payload": {"client_ts_ms": 42}})
        pong = ws.receive_json()
        assert pong["type"] == "pong"
        assert pong["payload"]["client_ts_ms"] == 42


def test_reserved_future_ws_event_types_declared() -> None:
    declared = {item.value for item in WSEventType}
    for reserved in (
        "transcript.partial",
        "transcript.final",
        "segment.created",
        "explain.delta",
        "explain.done",
        "ask.delta",
        "ask.done",
    ):
        assert reserved in declared
