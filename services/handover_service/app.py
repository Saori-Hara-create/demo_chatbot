"""
===========================================================================
MICROSERVICE 4: HANDOVER & ROUTING SERVICE — Port 8003
===========================================================================
Vai trò:
  - Database per Service: sở hữu riêng data/handover_service.db (bảng chat_sessions,
    chat_messages, handover_tickets).
  - Quản lý ca chuyển tiếp Tư vấn viên, tải 100% lịch sử hội thoại.
  - Chống nhận trùng ca 2 lớp:
      (1) Khóa tạm thời trên Redis (15 giây) -> HTTP 409
      (2) Kiểm tra giao dịch DB (WHERE status='PENDING') -> HTTP 409
  - Phát sự kiện WebSocket sang API Gateway (:8000) và bắn sự kiện Audit sang (:8005).
"""
import concurrent.futures
import time
from typing import Any, Dict, Tuple

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from data_access.postgres_db import PostgresDatabase
from data_access.redis_store import RedisStore
from shared_contracts.config import AppConfig
from shared_contracts.event_bus import fire_and_forget_event, push_ws_event
from shared_contracts.schemas import (
    AgentReplyRequest,
    ClaimRequest,
    CreateTicketRequest,
    RecordMessageRequest,
)

config = AppConfig()
db = PostgresDatabase(config.database_url, schema="handover_svc")
redis_lock = RedisStore(redis_url=config.redis_url, default_ttl=config.handover_lock_ttl_seconds)

app = FastAPI(
    title="Microservice 4: Handover & Routing Service",
    description="Quản lý phiên hội thoại, ca chuyển tiếp TVV, khóa 2 lớp chống trùng ca (200/409) & chat trực tiếp.",
    version="2.0.0-microservices",
)


@app.get("/health")
async def health():
    return {
        "service": "handover_service",
        "port": 8003,
        "status": "UP",
        "database": "PostgreSQL (schema: handover_svc)",
        "redis_lock": config.redis_url,
    }


@app.post("/internal/messages")
async def internal_record_message(req: RecordMessageRequest):
    db.ensure_session(req.session_id, req.student_name)
    msg = db.add_message(
        session_id=req.session_id,
        sender=req.sender,
        sender_name=req.sender_name,
        content=req.content,
        citations=req.citations,
        confidence=req.confidence,
        source=req.source,
        latency_ms=req.latency_ms,
    )
    await push_ws_event("chat_updated", {"session_id": req.session_id, "message": msg})
    return msg


@app.post("/internal/tickets")
async def internal_create_ticket(req: CreateTicketRequest):
    ticket = db.create_or_get_open_ticket(req.session_id, req.student_name, req.reason, req.confidence)
    ticket["messages"] = db.get_session_messages(ticket["session_id"])
    return ticket


@app.get("/api/v1/chatbot/sessions")
async def list_sessions():
    return {"sessions": db.list_sessions()}


@app.get("/api/v1/chatbot/history/{session_id}")
async def get_history(session_id: str):
    return {"session_id": session_id, "messages": db.get_session_messages(session_id)}


@app.get("/api/v1/handover/tickets")
async def list_tickets():
    tickets = db.list_tickets()
    for t in tickets:
        t["messages"] = db.get_session_messages(t["session_id"])
    return {"tickets": tickets}


def _claim_ticket_sync(ticket_id: int, agent_name: str) -> Tuple[int, Dict[str, Any], Dict[str, Any]]:
    t0 = time.perf_counter()
    existing = db.get_ticket(ticket_id)
    if not existing:
        return 404, {"detail": f"Không tìm thấy ca hỗ trợ #{ticket_id}"}, {}

    # Lớp 1: Khóa tạm thời trên Redis (tự hết hạn sau 15 giây)
    lock_key = f"lock:handover:{ticket_id}"
    acquired, holder = redis_lock.acquire_temp_lock(
        lock_key, agent_name, ttl_seconds=config.handover_lock_ttl_seconds
    )
    if not acquired:
        latency_ms = (time.perf_counter() - t0) * 1000
        audit = {
            "event_type": "HANDOVER_409_REDIS_LOCK",
            "actor": agent_name,
            "summary": f"Bị chặn ở Lớp 1 (Redis Lock): Ca #{ticket_id} đang được '{holder}' tiếp nhận",
            "latency_ms": latency_ms,
            "status_code": 409,
            "is_409": True,
        }
        return 409, {
            "status_code": 409,
            "blocked_by": "Lớp 1 — Khóa tạm thời Redis",
            "agent": agent_name,
            "detail": f"409 Conflict: Ca #{ticket_id} đã có cán bộ ({holder}) bấm nhận trước!",
        }, audit

    # Lớp 2: Kiểm tra giao dịch DB (WHERE status = 'PENDING')
    updated = db.claim_ticket_transaction(ticket_id, agent_name)
    latency_ms = (time.perf_counter() - t0) * 1000
    if not updated:
        cur = db.get_ticket(ticket_id)
        winner = cur["assigned_agent"] if cur else "cán bộ khác"
        audit = {
            "event_type": "HANDOVER_409_DB_TX",
            "actor": agent_name,
            "summary": f"Bị chặn ở Lớp 2 (DB Transaction): Ca #{ticket_id} đã giao cho '{winner}'",
            "latency_ms": latency_ms,
            "status_code": 409,
            "is_409": True,
        }
        return 409, {
            "status_code": 409,
            "blocked_by": "Lớp 2 — Kiểm tra giao dịch Database",
            "agent": agent_name,
            "detail": f"409 Conflict: Ca #{ticket_id} đã có cán bộ ({winner}) tiếp nhận!",
        }, audit

    updated["messages"] = db.get_session_messages(updated["session_id"])
    audit = {
        "event_type": "HANDOVER_CLAIMED_OK",
        "actor": agent_name,
        "summary": f"Nhận ca #{ticket_id} thành công (qua cả 2 lớp khóa Redis + DB Transaction)",
        "latency_ms": latency_ms,
        "status_code": 200,
    }
    return 200, {
        "status_code": 200,
        "agent": agent_name,
        "detail": f"200 OK: {agent_name} đã tiếp nhận thành công ca #{ticket_id}!",
        "ticket": updated,
    }, audit


@app.post("/api/v1/handover/tickets/{ticket_id}/claim")
async def claim_ticket(ticket_id: int, req: ClaimRequest):
    status_code, payload, audit = _claim_ticket_sync(ticket_id, req.agent_name)
    if audit:
        fire_and_forget_event(**audit)
    if status_code == 200:
        await push_ws_event("handover_claimed", payload["ticket"])
    return JSONResponse(status_code=status_code, content=payload)


@app.post("/api/v1/handover/tickets/{ticket_id}/simulate-race")
async def simulate_race(ticket_id: int):
    agent_a = "TVV Nguyễn Thị Lan"
    agent_b = "TVV Trần Quang Minh"
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_claim_ticket_sync, ticket_id, agent_a)
        f2 = pool.submit(_claim_ticket_sync, ticket_id, agent_b)
        res_a = f1.result()
        res_b = f2.result()

    out_results = []
    for agent, (code, payload, audit) in [(agent_a, res_a), (agent_b, res_b)]:
        if audit:
            fire_and_forget_event(**audit)
        if code == 200 and payload.get("ticket"):
            await push_ws_event("handover_claimed", payload["ticket"])
        out_results.append({"agent": agent, "status_code": code, **payload})

    return {"ticket_id": ticket_id, "results": out_results}


@app.post("/api/v1/handover/tickets/{ticket_id}/reply")
async def agent_reply(ticket_id: int, req: AgentReplyRequest):
    ticket = db.get_ticket(ticket_id)
    if not ticket:
        return JSONResponse(status_code=404, content={"detail": "Không tìm thấy ca hỗ trợ"})
    msg = db.add_message(
        session_id=ticket["session_id"],
        sender="agent",
        sender_name=req.agent_name,
        content=req.content,
        source="agent",
        latency_ms=12.0,
    )
    payload = {"ticket_id": ticket_id, "session_id": ticket["session_id"], "message": msg}
    fire_and_forget_event(
        event_type="AGENT_REPLY",
        actor=req.agent_name,
        summary=f"Trả lời trực tiếp thí sinh ca #{ticket_id}: '{req.content[:45]}'",
        latency_ms=12.0,
    )
    await push_ws_event("agent_message", payload)
    return JSONResponse(status_code=200, content=payload)


@app.post("/api/v1/handover/tickets/{ticket_id}/close")
async def close_ticket(ticket_id: int, req: ClaimRequest):
    closed = db.close_ticket_transaction(ticket_id)
    if not closed:
        return JSONResponse(status_code=400, content={"detail": f"Ca hỗ trợ #{ticket_id} không tồn tại hoặc đã kết thúc trước đó."})
    agent_name = req.agent_name or closed.get("assigned_agent") or "Tư vấn viên"
    closing_text = f"✅ Tư vấn viên ({agent_name}) đã kết thúc ca hỗ trợ #{ticket_id}. Nếu bạn còn câu hỏi khác, hãy tiếp tục nhắn tin nhé!"
    msg = db.add_message(
        session_id=closed["session_id"],
        sender="agent",
        sender_name=agent_name,
        content=closing_text,
        source="agent",
        latency_ms=8.0,
    )
    closed["messages"] = db.get_session_messages(closed["session_id"])
    fire_and_forget_event(
        event_type="HANDOVER_RESOLVED",
        actor=agent_name,
        summary=f"Đã kết thúc ca hỗ trợ #{ticket_id} (RESOLVED)",
        latency_ms=8.0,
        status_code=200,
    )
    await push_ws_event("agent_message", {"ticket_id": ticket_id, "session_id": closed["session_id"], "message": msg})
    await push_ws_event("handover_closed", closed)
    return JSONResponse(
        status_code=200,
        content={"status_code": 200, "detail": f"Đã kết thúc ca hỗ trợ #{ticket_id}!", "ticket": closed},
    )
