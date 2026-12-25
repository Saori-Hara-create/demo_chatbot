"""
===========================================================================
MICROSERVICE 1: API GATEWAY & AUTH (Nginx + Auth) — Port 8000
===========================================================================
Vai trò:
  - Điểm tiếp nhận duy nhất (Single Entry Point) cho Web UI, Zalo OA, Facebook.
  - Quản lý Tài khoản (bảng users trong data/auth_users.db), xác thực JWT (HS256)
    và phân quyền theo vai trò RBAC (Thí sinh, Tư vấn viên, Quản trị viên BA, Admin).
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
from typing import Any, Dict, List, Optional

import httpx
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from services.api_gateway.auth import (
    AuthDatabase,
    ROLE_LABELS,
    create_jwt,
    verify_jwt,
)
from services.api_gateway.ws_hub import WebSocketHub
from shared_contracts.config import AppConfig, BASE_DIR
from shared_contracts.event_bus import fire_and_forget_event
from shared_contracts.schemas import WSBroadcastPayload
from shared_contracts.service_registry import SERVICE_META, SERVICE_URLS

config = AppConfig()
auth_db = AuthDatabase(config.database_url, schema="auth_svc")
ws_hub = WebSocketHub()
_rate_buckets: Dict[str, deque] = defaultdict(deque)

app = FastAPI(
    title="Microservice 1: API Gateway & Auth (ICTU Chatbot)",
    description="Cổng tiếp nhận duy nhất, xác thực JWT, phân quyền RBAC 4 vai trò, Rate Limit & định tuyến tới 5 dịch vụ phía sau.",
    version="2.1.0-microservices-auth",
)

WEB_INDEX = os.path.join(BASE_DIR, "web", "index.html")


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=50)
    password: str = Field(..., min_length=3, max_length=100)


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=40)
    password: str = Field(..., min_length=4, max_length=100)
    full_name: str = Field(..., min_length=2, max_length=100)


class CreateUserRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=40)
    password: str = Field(..., min_length=4, max_length=100)
    full_name: str = Field(..., min_length=2, max_length=100)
    role: str = Field(..., pattern="^(student|agent|ba|admin)$")


def _extract_claims(request: Request) -> Optional[Dict[str, Any]]:
    auth_hdr = request.headers.get("authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        token = auth_hdr[7:].strip()
        return verify_jwt(token)
    return None


def _require_roles(request: Request, allowed_roles: List[str], resource_label: str) -> Optional[JSONResponse]:
    """Kiểm tra chặt xác thực JWT (401) và phân quyền RBAC (403) tại API Gateway."""
    auth_hdr = request.headers.get("authorization", "")
    if not auth_hdr.lower().startswith("bearer "):
        fire_and_forget_event(
            event_type="AUTH_401_REQUIRED",
            actor="Khách (Chưa đăng nhập)",
            summary=f"Chặn yêu cầu chưa đăng nhập vào '{resource_label}'",
            status_code=401,
        )
        return JSONResponse(
            status_code=401,
            content={
                "status_code": 401,
                "detail": f"401 Unauthorized: Vui lòng đăng nhập tài khoản được phân quyền để truy cập '{resource_label}'.",
            },
        )
    claims = _extract_claims(request)
    if not claims:
        return JSONResponse(status_code=401, content={"detail": "401 Unauthorized: Token JWT không hợp lệ hoặc đã hết hạn."})
    role = claims.get("role", "")
    if role not in allowed_roles:
        role_vn = ROLE_LABELS.get(role, role)
        actor = f"{claims.get('full_name', '')} ({role_vn})"
        fire_and_forget_event(
            event_type="RBAC_403_DENIED",
            actor=actor,
            summary=f"Chặn truy cập trái quyền vào '{resource_label}' (vai trò '{role_vn}' không được phép)",
            status_code=403,
        )
        return JSONResponse(
            status_code=403,
            content={
                "status_code": 403,
                "role": role,
                "role_label": role_vn,
                "detail": f"403 Forbidden: Vai trò '{role_vn}' không có quyền truy cập chức năng '{resource_label}'.",
            },
        )
    return None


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
    return {
        "service": "api_gateway",
        "port": 8000,
        "status": "UP",
        "database": "PostgreSQL (schema: auth_svc)",
    }


@app.get("/api/v1/services/health")
async def cluster_health():
    results = []
    async with httpx.AsyncClient(timeout=1.5) as client:
        for meta in SERVICE_META:
            key = meta["key"]
            url = SERVICE_URLS[key]
            if key == "api_gateway":
                results.append(
                    {
                        **meta,
                        "url": url,
                        "status": "UP",
                        "details": {"database": "PostgreSQL (schema: auth_svc)"},
                    }
                )
                continue
            details: Dict[str, Any] = {}
            try:
                r = await client.get(f"{url}/health")
                st = "UP" if r.status_code == 200 else f"DEGRADED ({r.status_code})"
                if r.status_code == 200:
                    data = r.json()
                    details = {k: v for k, v in data.items() if k not in ("service", "port", "status")}
            except Exception:
                st = "DOWN"
            results.append({**meta, "url": url, "status": st, "details": details})
    return {
        "architecture": "Microservices (6 dịch vụ độc lập)",
        "infrastructure": {
            "postgresql": config.database_url,
            "qdrant": config.qdrant_url,
            "redis": config.redis_url,
        },
        "services": results,
    }


# =========================================================================
# FR-06: ĐĂNG NHẬP JWT, ĐĂNG KÝ, QUẢN LÝ TÀI KHOẢN & PHÂN QUYỀN RBAC
# =========================================================================
@app.post("/api/v1/auth/login")
async def login(req: LoginRequest):
    user, err = auth_db.authenticate(req.username, req.password)
    if not user:
        fire_and_forget_event(
            event_type="AUTH_LOGIN_FAIL",
            actor=req.username,
            summary=f"Đăng nhập thất bại cho tài khoản '{req.username}': {err}",
            status_code=401,
        )
        return JSONResponse(status_code=401, content={"detail": err})
    token = create_jwt(user)
    fire_and_forget_event(
        event_type="AUTH_LOGIN_OK",
        actor=f"{user['full_name']} ({user['role_label']})",
        summary=f"Đăng nhập JWT thành công tài khoản '{user['username']}' — vai trò {user['role_label']}",
        status_code=200,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user,
    }


@app.post("/api/v1/auth/register")
async def register_student(req: RegisterRequest):
    user, err = auth_db.create_user(req.username, req.password, req.full_name, "student")
    if not user:
        return JSONResponse(status_code=400, content={"detail": err})
    token = create_jwt(user)
    fire_and_forget_event(
        event_type="AUTH_REGISTER_OK",
        actor=user["full_name"],
        summary=f"Đăng ký mới tài khoản Thí sinh '{user['username']}'",
        status_code=201,
    )
    return JSONResponse(status_code=201, content={"access_token": token, "token_type": "bearer", "user": user})


@app.get("/api/v1/auth/me")
async def auth_me(request: Request):
    claims = _extract_claims(request)
    if not claims:
        return JSONResponse(status_code=401, content={"detail": "Chưa đăng nhập hoặc JWT không hợp lệ."})
    user = auth_db.get_user_by_id(int(claims["sub"]))
    if not user or not user["is_active"]:
        return JSONResponse(status_code=401, content={"detail": "Tài khoản không tồn tại hoặc đã bị khóa."})
    return {"user": user, "claims": claims}


@app.get("/api/v1/auth/users")
async def list_users(request: Request):
    denied = _require_roles(request, ["admin"], "Quản lý danh sách tài khoản")
    if denied:
        return denied
    return {"users": auth_db.list_users()}


@app.post("/api/v1/auth/users")
async def admin_create_user(req: CreateUserRequest, request: Request):
    denied = _require_roles(request, ["admin"], "Tạo tài khoản mới")
    if denied:
        return denied
    user, err = auth_db.create_user(req.username, req.password, req.full_name, req.role)
    if not user:
        return JSONResponse(status_code=400, content={"detail": err})
    fire_and_forget_event(
        event_type="USER_CREATED",
        actor="Quản trị hệ thống",
        summary=f"Tạo tài khoản '{user['username']}' với vai trò {user['role_label']}",
        status_code=201,
    )
    return JSONResponse(status_code=201, content={"user": user})


@app.post("/api/v1/auth/users/{user_id}/toggle")
async def admin_toggle_user(user_id: int, request: Request):
    denied = _require_roles(request, ["admin"], "Khóa / Mở khóa tài khoản")
    if denied:
        return denied
    user, err = auth_db.toggle_user(user_id)
    if not user:
        return JSONResponse(status_code=400, content={"detail": err})
    st_txt = "Mở khóa" if user["is_active"] else "Khóa"
    fire_and_forget_event(
        event_type="USER_TOGGLED",
        actor="Quản trị hệ thống",
        summary=f"{st_txt} tài khoản '{user['username']}' ({user['role_label']})",
        status_code=200,
    )
    return {"user": user}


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
    denied = _require_roles(request, ["ba", "admin"], "Cấu hình ngưỡng điểm tin cậy")
    if denied:
        return denied
    return await _proxy(request, SERVICE_URLS["llm_guardrail"], "llm_guardrail:8002", "/api/v1/config/threshold")


# --- Định tuyến sang Microservice 4: Handover & Routing (:8003) ---
@app.api_route("/api/v1/chatbot/sessions", methods=["GET"])
async def route_sessions(request: Request):
    """Lọc phạm vi lịch sử hội thoại theo vai trò: Khách/Thí sinh chỉ thấy phiên của mình; TVV/BA/Admin thấy toàn bộ."""
    claims = _extract_claims(request)
    role = claims.get("role") if claims else "guest"
    own_sid = request.query_params.get("session_id", "")
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{SERVICE_URLS['handover_service']}/api/v1/chatbot/sessions")
            sessions = r.json().get("sessions", []) if r.status_code == 200 else []
    except Exception:
        sessions = []
    if role in ("agent", "ba", "admin"):
        return {"sessions": sessions, "scope": "all"}
    if role == "student" and claims:
        fname = (claims.get("full_name") or "").strip().lower()
        filtered = [s for s in sessions if s.get("session_id") == own_sid or (s.get("student_name") or "").strip().lower() == fname]
        return {"sessions": filtered, "scope": "own"}
    # Khách vãng lai: chỉ xem được đúng phiên hiện tại của chính trình duyệt
    filtered = [s for s in sessions if own_sid and s.get("session_id") == own_sid]
    return {"sessions": filtered, "scope": "guest_session"}


@app.api_route("/api/v1/chatbot/history/{session_id}", methods=["GET"])
async def route_history(session_id: str, request: Request):
    return await _proxy(request, SERVICE_URLS["handover_service"], "handover_service:8003", f"/api/v1/chatbot/history/{session_id}")


@app.api_route("/api/v1/handover/{path:path}", methods=["GET", "POST"])
async def route_handover(path: str, request: Request):
    denied = _require_roles(request, ["agent", "admin"], "Dashboard Tư vấn viên (Handover)")
    if denied:
        return denied
    return await _proxy(request, SERVICE_URLS["handover_service"], "handover_service:8003", f"/api/v1/handover/{path}")


# --- Định tuyến sang Microservice 5: Knowledge CMS (:8004) ---
@app.api_route("/api/v1/documents/{doc_id}", methods=["GET"])
async def route_doc_source(doc_id: int, request: Request):
    return await _proxy(request, SERVICE_URLS["knowledge_cms"], "knowledge_cms:8004", f"/api/v1/documents/{doc_id}")


@app.api_route("/api/v1/cms/{path:path}", methods=["GET", "POST"])
async def route_cms(path: str, request: Request):
    denied = _require_roles(request, ["ba", "admin"], "Quản trị Tri thức (CMS)")
    if denied:
        return denied
    return await _proxy(request, SERVICE_URLS["knowledge_cms"], "knowledge_cms:8004", f"/api/v1/cms/{path}")


# --- Định tuyến sang Microservice 6: Analytics & Audit (:8005) ---
@app.api_route("/api/v1/monitor/{path:path}", methods=["GET", "POST"])
async def route_monitor(path: str, request: Request):
    denied = _require_roles(request, ["admin"], "Giám sát Hiệu năng & Nhật ký kiểm toán")
    if denied:
        return denied
    return await _proxy(request, SERVICE_URLS["analytics_audit"], "analytics_audit:8005", f"/api/v1/monitor/{path}")
