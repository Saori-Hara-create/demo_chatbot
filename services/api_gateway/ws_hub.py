"""
Microservice 1 — WebSocket Hub đặt tại API Gateway để phát sự kiện thời gian thực tới trình duyệt.
"""
from typing import Any, Dict, Set
from fastapi import WebSocket


class WebSocketHub:
    def __init__(self):
        self.active_connections: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active_connections.add(ws)

    def disconnect(self, ws: WebSocket):
        self.active_connections.discard(ws)

    async def broadcast(self, event_type: str, data: Dict[str, Any]):
        dead = []
        payload = {"event": event_type, "data": data}
        for ws in list(self.active_connections):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.active_connections.discard(ws)
