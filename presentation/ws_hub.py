"""
Tầng 1 (Presentation): WebSocket Hub phát sự kiện thời gian thực cho Thí sinh và Dashboard Tư vấn viên.
"""
from typing import Any, Dict, List
from fastapi import WebSocket


class WebSocketHub:
    def __init__(self):
        self.connections: List[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.connections.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.connections:
            self.connections.remove(ws)

    async def broadcast(self, event_type: str, data: Dict[str, Any]):
        dead = []
        payload = {"event": event_type, "data": data}
        for ws in list(self.connections):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)
