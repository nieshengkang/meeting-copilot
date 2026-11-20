"""WebSocket event gateway (/ws/events) aligned with Contract 01 Section 4."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.api.schemas import (
    WSControlPayload,
    WSEventType,
    WSIncomingFrame,
    WSOutgoingFrame,
    WSPingPayload,
)
from app.core.security import WS_CLOSE_UNAUTHORIZED, authenticate_websocket
from app.domain.session_state import (
    ControlAction,
    InvalidStateTransitionError,
    SessionSnapshot,
    SessionStateMachine,
)

router = APIRouter(tags=["ws"])


def _now_ms() -> int:
    return int(time.time() * 1000)


def _status_payload(snapshot: SessionSnapshot) -> dict[str, Any]:
    return {
        "state": snapshot.state.value,
        "backend_ready": True,
        "ws_connected": True,
        "audio_levels": {
            "loopback": snapshot.loopback_level,
            "mic": snapshot.mic_level,
        },
        "error": snapshot.error,
    }


class _WSClient:
    """Single WebSocket connection with monotonic sequence numbering."""

    def __init__(self, websocket: WebSocket) -> None:
        self.websocket = websocket
        self._seq = 0
        self._send_lock = asyncio.Lock()

    async def send_event(self, event_type: WSEventType | str, payload: dict[str, Any]) -> None:
        type_str = event_type.value if isinstance(event_type, WSEventType) else str(event_type)
        async with self._send_lock:
            self._seq += 1
            frame = WSOutgoingFrame(
                type=type_str,
                ts_ms=_now_ms(),
                seq=self._seq,
                payload=payload,
            )
            await self.websocket.send_json(frame.model_dump())


class WSConnectionManager:
    """Tracks active WebSocket clients for status broadcasts."""

    def __init__(self) -> None:
        self._clients: set[_WSClient] = set()

    def register(self, client: _WSClient) -> None:
        self._clients.add(client)

    def unregister(self, client: _WSClient) -> None:
        self._clients.discard(client)

    async def broadcast_status(self, snapshot: SessionSnapshot) -> None:
        payload = _status_payload(snapshot)
        dead: list[_WSClient] = []
        for client in list(self._clients):
            try:
                await client.send_event(WSEventType.STATUS, payload)
            except Exception:
                dead.append(client)
        for client in dead:
            self._clients.discard(client)


@router.websocket("/ws/events")
async def ws_events(websocket: WebSocket) -> None:
    expected_token: str = websocket.app.state.config.auth_token
    is_authorized, selected_subprotocol = authenticate_websocket(websocket, expected_token)

    if not is_authorized:
        # Accept and immediately close with 4401 so clients reliably observe Close Code 4401
        await websocket.accept()
        await websocket.close(code=WS_CLOSE_UNAUTHORIZED, reason="Invalid or missing auth token")
        return

    if selected_subprotocol is not None:
        await websocket.accept(subprotocol=selected_subprotocol)
    else:
        await websocket.accept()

    manager: WSConnectionManager = websocket.app.state.ws_manager
    session: SessionStateMachine = websocket.app.state.session_state
    client = _WSClient(websocket)
    manager.register(client)

    try:
        # Contract 4.1: push `status` immediately after connection is established
        await client.send_event(WSEventType.STATUS, _status_payload(session.snapshot()))

        while True:
            raw_text = await websocket.receive_text()
            try:
                raw_data = json.loads(raw_text)
            except json.JSONDecodeError:
                await client.send_event(
                    WSEventType.ERROR,
                    {
                        "code": "INVALID_JSON",
                        "message": "WebSocket frame must be valid JSON",
                    },
                )
                continue

            if not isinstance(raw_data, dict):
                await client.send_event(
                    WSEventType.ERROR,
                    {
                        "code": "VALIDATION_ERROR",
                        "message": "WebSocket frame must be a JSON object",
                    },
                )
                continue

            try:
                frame = WSIncomingFrame.model_validate(raw_data)
            except ValidationError:
                await client.send_event(
                    WSEventType.ERROR,
                    {
                        "code": "VALIDATION_ERROR",
                        "message": "Invalid WebSocket event envelope",
                    },
                )
                continue

            if frame.type == WSEventType.PING.value:
                try:
                    ping_payload = WSPingPayload.model_validate(frame.payload)
                except ValidationError:
                    await client.send_event(
                        WSEventType.ERROR,
                        {
                            "code": "VALIDATION_ERROR",
                            "message": "Invalid ping payload",
                        },
                    )
                    continue
                await client.send_event(
                    WSEventType.PONG,
                    {"client_ts_ms": ping_payload.client_ts_ms},
                )
            elif frame.type == WSEventType.CONTROL.value:
                try:
                    control_payload = WSControlPayload.model_validate(frame.payload)
                except ValidationError:
                    await client.send_event(
                        WSEventType.ERROR,
                        {
                            "code": "VALIDATION_ERROR",
                            "message": "Invalid control payload; action must be start|pause|stop|explain_now",
                        },
                    )
                    continue
                try:
                    snapshot = session.apply_control(
                        ControlAction(control_payload.action),
                        meeting_title=control_payload.meeting_title,
                    )
                except InvalidStateTransitionError as exc:
                    await client.send_event(
                        WSEventType.ERROR,
                        {
                            "code": "INVALID_STATE_TRANSITION",
                            "message": str(exc),
                        },
                    )
                    continue
                await manager.broadcast_status(snapshot)
            else:
                await client.send_event(
                    WSEventType.ERROR,
                    {
                        "code": "UNSUPPORTED_EVENT",
                        "message": f"Unsupported event type: {frame.type}",
                    },
                )
    except WebSocketDisconnect:
        pass
    finally:
        manager.unregister(client)
