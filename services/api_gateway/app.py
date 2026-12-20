"""
===========================================================================
MICROSERVICE 1: API GATEWAY & AUTH (Nginx + Auth) — Port 8000
===========================================================================
Vai trò:
  - Điểm tiếp nhận duy nhất (Single Entry Point) cho Web UI, Zalo OA, Facebook.
  - Kiểm tra giới hạn tần suất chống spam (Rate Limiting) & gắn tiêu đề truy vết.
  - Định tuyến yêu cầu (Reverse Proxy) tới 5 Microservices nghiệp vụ phía sau:
      * /api/v1/chatbot/query           -> Service 2: rag_engine       (:8001)
      * /api/v1/config*                 -> Service 3: llm_guardrail    (:8002)
      * /api/v1/handover/* & history/*  -> Service 4: handover_service (:8003)
      * /api/v1/cms/* & documents/*     -> Service 5: knowledge_cms    (:8004)
      * /api/v1/monitor/*               -> Service 6: analytics_audit  (:8005)
  - Quản lý kết nối WebSocket (/ws) phát sự kiện thời gian thực tới giao diện.
"""
import os
import time
from collections import defaultdict, deque
from typing import Dict

import httpx
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response

from services.api_gateway.ws_hub import WebSocketHub
from shared_contracts.config import AppConfig, BASE_DIR
from shared_contracts.schemas import WSBroadcastPayload
from shared_contracts.service_registry import SERVICE_META, SERVICE_URLS

config = AppConfig()
ws_hub = WebSocketHub()
_rate_buckets: Dict[str, deque] = defaultdict(deque)

app = FastAPI(
    title="Microservice 1: API Gateway & Auth (ICTU Chatbot)",
    description="Cổng tiếp nhận duy nhất, chống spam (Rate Limit) & định tuyến tới 5 dịch vụ phía sau.",
    version="2.0.0-microservices",
)

WEB_INDEX = os.path.join(BASE_DIR, "web", "index.html")


def _check_rate_limit(client_ip: str) -> bool:
    now = time.time()
    q = _rate_buckets[client_ip]
    while q and now - q[0] > 60.0:
        q.popleft()
    if len(q) >= config.rate_limit_per_min:
        return False
    q.append(now)
    return True


async def _proxy(request: Request, target_base: str, target_service: str, forward_path: str) -> Response:
    client_ip = request.client.host if request.client else "unknown"
    if not _check_rate_limit(client_ip):
        return JSONResponse(
            status_code=429,
            content={"detail": "429 Too Many Requests: Vượt giới hạn tần suất tại API Gateway!"},
        )

    url = f"{target_base}{forward_path}"
    if request.url.query:
        url = f"{url}?{request.url.query}"

    body = await request.body()
    headers = {"X-Forwarded-By": "ictu-api-gateway"}
    if "content-type" in request.headers:
        headers["content-type"] = request.headers["content-type"]
    if "authorization" in request.headers:
        headers["authorization"] = request.headers["authorization"]

    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.request(
                method=request.method,
                url=url,
                content=body if body else None,
                headers=headers,
            )
    except httpx.RequestError as exc:
        return JSONResponse(
            status_code=503,
            content={"detail": f"Microservice '{target_service}' tạm không phản hồi: {exc}"},
        )

    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type=resp.headers.get("content-type", "application/json"),
        headers={
            "X-Microservice-Handled-By": target_service,
            "X-API-Gateway": "ictu-api-gateway:8000",
        },
    )


@app.get("/")
async def serve_ui():
    return FileResponse(WEB_INDEX)


@app.get("/health")
async def health():
    return {"service": "api_gateway", "port": 8000, "status": "UP"}


@app.get("/api/v1/services/health")
async def cluster_health():
    """Kiểm tra trạng thái hoạt động trực tiếp của cả 6 Microservices."""
    results = []
    async with httpx.AsyncClient(timeout=1.5) as client:
        for meta in SERVICE_META:
            key = meta["key"]
            url = SERVICE_URLS[key]
            if key == "api_gateway":
                results.append({**meta, "url": url, "status": "UP"})
                continue
            try:
                r = await client.get(f"{url}/health")
                st = "UP" if r.status_code == 200 else f"DEGRADED ({r.status_code})"
            except Exception:
                st = "DOWN"
            results.append({**meta, "url": url, "status": st})
    return {"architecture": "Microservices (6 dịch vụ độc lập)", "services": results}


# --- Kênh WebSocket thời gian thực ---
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws_hub.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        ws_hub.disconnect(ws)


@app.post("/internal/ws/broadcast")
async def internal_ws_broadcast(payload: WSBroadcastPayload):
    """Nhận sự kiện đẩy từ RAG Service / Handover Service để broadcast qua WebSocket."""
    await ws_hub.broadcast(payload.event_type, payload.data)
    return {"broadcasted": True, "clients": len(ws_hub.active_connections)}


# --- Định tuyến sang Microservice 2: RAG Search & Vector Engine (:8001) ---
@app.api_route("/api/v1/chatbot/query", methods=["POST"])
async def route_rag_query(request: Request):
    return await _proxy(request, SERVICE_URLS["rag_engine"], "rag_engine:8001", "/api/v1/chatbot/query")


# --- Định tuyến sang Microservice 3: LLM Guardrail (:8002) ---
@app.api_route("/api/v1/config", methods=["GET"])
async def route_get_config(request: Request):
    return await _proxy(request, SERVICE_URLS["llm_guardrail"], "llm_guardrail:8002", "/api/v1/config")


@app.api_route("/api/v1/config/threshold", methods=["POST"])
async def route_update_threshold(request: Request):
    return await _proxy(request, SERVICE_URLS["llm_guardrail"], "llm_guardrail:8002", "/api/v1/config/threshold")


# --- Định tuyến sang Microservice 4: Handover & Routing (:8003) ---
@app.api_route("/api/v1/chatbot/history/{session_id}", methods=["GET"])
async def route_history(session_id: str, request: Request):
    return await _proxy(request, SERVICE_URLS["handover_service"], "handover_service:8003", f"/api/v1/chatbot/history/{session_id}")


@app.api_route("/api/v1/handover/{path:path}", methods=["GET", "POST"])
async def route_handover(path: str, request: Request):
    return await _proxy(request, SERVICE_URLS["handover_service"], "handover_service:8003", f"/api/v1/handover/{path}")


# --- Định tuyến sang Microservice 5: Knowledge CMS (:8004) ---
@app.api_route("/api/v1/documents/{doc_id}", methods=["GET"])
async def route_doc_source(doc_id: int, request: Request):
    return await _proxy(request, SERVICE_URLS["knowledge_cms"], "knowledge_cms:8004", f"/api/v1/documents/{doc_id}")


@app.api_route("/api/v1/cms/{path:path}", methods=["GET", "POST"])
async def route_cms(path: str, request: Request):
    return await _proxy(request, SERVICE_URLS["knowledge_cms"], "knowledge_cms:8004", f"/api/v1/cms/{path}")


# --- Định tuyến sang Microservice 6: Analytics & Audit (:8005) ---
@app.api_route("/api/v1/monitor/{path:path}", methods=["GET", "POST"])
async def route_monitor(path: str, request: Request):
    return await _proxy(request, SERVICE_URLS["analytics_audit"], "analytics_audit:8005", f"/api/v1/monitor/{path}")
