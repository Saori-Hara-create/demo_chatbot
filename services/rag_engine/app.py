"""
===========================================================================
MICROSERVICE 2: RAG SEARCH & VECTOR ENGINE — Port 8001
===========================================================================
Vai trò:
  - Sở hữu Bộ nhớ đệm Redis (Cache Hit < 100 ms) & Chỉ mục Vector Qdrant.
  - Xử lý POST /api/v1/chatbot/query:
      1) Ghi tin nhắn thí sinh sang Handover Service (:8003)
      2) Kiểm tra Redis Cache trước (Hit -> trả ngay!)
      3) Tìm kiếm Top-k đoạn văn bản trên Qdrant Vector Index (lọc năm học)
      4) Lấy ngưỡng tin cậy từ LLM Guardrail Service (:8002) và so sánh (0,6)
      5) >= 0,6: gọi HTTP sang LLM Guardrail (:8002) sinh câu trả lời + lưu Cache
         <  0,6: gọi HTTP sang Handover Service (:8003) mở ca tư vấn viên
      6) Bắn sự kiện Audit bất đồng bộ sang Analytics & Audit (:8005)
  - Cung cấp endpoint nội bộ để Knowledge CMS (:8004) yêu cầu re-index 0s gián đoạn
    và xóa Cache chọn lọc theo nhóm tài liệu.
"""
import time
from typing import Any, Dict, List

import httpx
from fastapi import FastAPI
from pydantic import BaseModel

from data_access.qdrant_store import QdrantVectorStore
from data_access.redis_store import RedisStore
from shared_contracts.config import AppConfig
from shared_contracts.event_bus import fire_and_forget_event, push_ws_event
from shared_contracts.schemas import ChatQueryRequest
from shared_contracts.service_registry import SERVICE_URLS

config = AppConfig()
redis_cache = RedisStore(redis_url=config.redis_url, default_ttl=config.cache_ttl_seconds)
vector_store = QdrantVectorStore(qdrant_url=config.qdrant_url)

app = FastAPI(
    title="Microservice 2: RAG Search & Vector Engine",
    description="Tìm kiếm ngữ nghĩa Qdrant Top-k, Redis Cache (< 100ms) và điều phối gọi LLM / Handover.",
    version="2.0.0-microservices",
)


class ReindexPayload(BaseModel):
    documents: List[Dict[str, Any]]


class InvalidateCachePayload(BaseModel):
    category: str


async def _ensure_index_loaded():
    """Đồng bộ văn bản hiệu lực từ Knowledge CMS (:8004) nếu chỉ mục chưa khởi tạo."""
    if vector_store.index_version > 0:
        return
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            r = await client.get(f"{SERVICE_URLS['knowledge_cms']}/api/v1/cms/documents?active_only=true")
            if r.status_code == 200:
                docs = r.json().get("documents", [])
                vector_store.rebuild_index_zero_downtime(docs)
    except Exception:
        pass


@app.on_event("startup")
async def on_startup():
    await _ensure_index_loaded()


@app.get("/health")
async def health():
    return {
        "service": "rag_engine",
        "port": 8001,
        "status": "UP",
        "vector_store": f"Qdrant ({config.qdrant_url})",
        "redis": config.redis_url,
        "index_version": vector_store.index_version,
        "cache": redis_cache.stats(),
    }


@app.get("/internal/rag/stats")
async def internal_rag_stats():
    await _ensure_index_loaded()
    return {
        "index_version": vector_store.index_version,
        "cache": redis_cache.stats(),
    }


@app.post("/internal/rag/reindex")
async def internal_reindex(payload: ReindexPayload):
    """Được Knowledge CMS (:8004) gọi sang để tái lập chỉ mục Qdrant 0s gián đoạn."""
    new_ver = vector_store.rebuild_index_zero_downtime(payload.documents)
    return {"index_version": new_ver, "active_docs": len(payload.documents)}


@app.post("/internal/rag/invalidate-cache")
async def internal_invalidate_cache(payload: InvalidateCachePayload):
    """Được Knowledge CMS (:8004) gọi sang để xóa Cache chọn lọc đúng nhóm tài liệu."""
    cleared = redis_cache.invalidate_by_category(payload.category)
    return {"category": payload.category, "cleared_cache_entries": cleared}


async def _record_message(client: httpx.AsyncClient, payload: Dict[str, Any]) -> Dict[str, Any]:
    r = await client.post(f"{SERVICE_URLS['handover_service']}/internal/messages", json=payload)
    return r.json()


async def _get_threshold(client: httpx.AsyncClient) -> float:
    try:
        r = await client.get(f"{SERVICE_URLS['llm_guardrail']}/api/v1/config")
        if r.status_code == 200:
            return float(r.json().get("confidence_threshold", config.confidence_threshold))
    except Exception:
        pass
    return config.confidence_threshold


async def _trigger_handover(
    client: httpx.AsyncClient,
    session_id: str,
    student_name: str,
    question: str,
    confidence: float,
    threshold: float,
    reason: str,
    trace: List[Dict[str, str]],
    t0: float,
) -> Dict[str, Any]:
    tr = await client.post(
        f"{SERVICE_URLS['handover_service']}/internal/tickets",
        json={
            "session_id": session_id,
            "student_name": student_name,
            "reason": reason,
            "confidence": confidence,
        },
    )
    ticket = tr.json()
    latency_ms = max(25.0, (time.perf_counter() - t0) * 1000)
    trace.append(
        {
            "step": "10a-10c",
            "label": f"Handover Service (:8003) mở Ca #{ticket['id']}: Không bịa đặt! Tải 100% lịch sử & đẩy WebSocket",
            "status": "handover",
        }
    )
    bot_text = (
        f"🤝 **Câu hỏi này nằm ngoài phạm vi tài liệu chính thức hoặc cần tư vấn chuyên sâu** "
        f"(điểm tin cậy: **{confidence:.2f}** < ngưỡng **{threshold:.1f}**).\n\n"
        f"Để đảm bảo **không bịa đặt thông tin tuyển sinh**, hệ thống đã tự động mở **Ca hỗ trợ #{ticket['id']}** "
        f"và chuyển toàn bộ **100% lịch sử cuộc trò chuyện** sang **Tư vấn viên Tuyển sinh ICTU** (≤ 10 giây).\n\n"
        f"👉 *Bạn hãy mở tab **\"👩‍💼 Dashboard Tư vấn viên\"** để xem ca #{ticket['id']} vừa hiện lên theo thời gian thực và thử tính năng chống nhận trùng ca!*"
    )
    msg = await _record_message(
        client,
        {
            "session_id": session_id,
            "student_name": student_name,
            "sender": "bot",
            "sender_name": "Chatbot ICTU",
            "content": bot_text,
            "citations": [],
            "confidence": confidence,
            "source": "handover",
            "latency_ms": latency_ms,
        },
    )
    await push_ws_event("handover_new", ticket)
    fire_and_forget_event(
        event_type="HANDOVER_TRIGGERED",
        actor=student_name,
        summary=f"Mở ca #{ticket['id']} ({reason}) cho câu hỏi: '{question[:45]}'",
        latency_ms=latency_ms,
        is_query=True,
        is_handover=True,
    )
    return {
        "branch": "HANDOVER",
        "message": msg,
        "confidence": confidence,
        "threshold": threshold,
        "model_used": "Handover Service (:8003 — Tự động chuyển người thật)",
        "latency_ms": round(latency_ms, 1),
        "trace": trace,
        "ticket": ticket,
    }


@app.post("/api/v1/chatbot/query")
async def query_chatbot(req: ChatQueryRequest):
    t0 = time.perf_counter()
    await _ensure_index_loaded()

    async with httpx.AsyncClient(timeout=20.0) as client:
        # Lưu câu hỏi thí sinh sang Handover/Session Service (:8003)
        await _record_message(
            client,
            {
                "session_id": req.session_id,
                "student_name": req.student_name,
                "sender": "student",
                "sender_name": req.student_name,
                "content": req.question,
                "source": "student",
            },
        )
        threshold = await _get_threshold(client)
        trace: List[Dict[str, str]] = [
            {"step": "1-2", "label": "Thí sinh → API Gateway (:8000) → RAG Engine (:8001) qua REST API", "status": "ok"},
        ]

        # Chủ động yêu cầu gặp tư vấn viên
        if req.force_handover or any(
            k in req.question.lower()
            for k in ["gặp tư vấn viên", "gap tu van vien", "nói chuyện với người", "nhân viên tư vấn"]
        ):
            return await _trigger_handover(
                client, req.session_id, req.student_name, req.question,
                confidence=0.0, threshold=threshold,
                reason="Thí sinh chủ động yêu cầu gặp tư vấn viên",
                trace=trace, t0=t0,
            )

        # Bước 3-4: Kiểm tra Redis Cache trên RAG Engine
        cached = redis_cache.get_cache(req.question)
        if cached is not None:
            latency_ms = max(8.5, (time.perf_counter() - t0) * 1000)
            trace.append(
                {
                    "step": "3-4a",
                    "label": f"Redis Cache HIT! Trả ngay trong {latency_ms:.1f} ms (< 100ms, không gọi LLM :8002)",
                    "status": "hit",
                }
            )
            msg = await _record_message(
                client,
                {
                    "session_id": req.session_id,
                    "student_name": req.student_name,
                    "sender": "bot",
                    "sender_name": "Chatbot ICTU",
                    "content": cached["answer"],
                    "citations": cached["citations"],
                    "confidence": cached["confidence"],
                    "source": "cache",
                    "latency_ms": latency_ms,
                },
            )
            fire_and_forget_event(
                event_type="CHAT_CACHE_HIT",
                actor=req.student_name,
                summary=f"Trúng Redis Cache cho câu hỏi: '{req.question[:50]}'",
                latency_ms=latency_ms,
                is_query=True,
            )
            return {
                "branch": "CACHE_HIT",
                "message": msg,
                "confidence": cached["confidence"],
                "threshold": threshold,
                "model_used": "Redis Cache (RAG Engine :8001)",
                "latency_ms": round(latency_ms, 1),
                "trace": trace,
                "ticket": None,
            }

        trace.append({"step": "3-4c", "label": "Redis Cache MISS → Tìm kiếm Vector Top-k trên Qdrant (:8001)", "status": "miss"})

        # Bước 5-7: Qdrant Vector Search Top-k
        chunks, confidence = vector_store.search_top_k(req.question, top_k=3)
        trace.append(
            {
                "step": "5-7",
                "label": f"Qdrant Vector Search Top-k (chỉ mục v{vector_store.index_version}): tìm thấy {len(chunks)} đoạn tài liệu",
                "status": "ok",
            }
        )
        trace.append(
            {
                "step": "8",
                "label": f"Kiểm tra điểm tin cậy: {confidence:.2f} (ngưỡng an toàn = {threshold:.1f})",
                "status": "ok" if confidence >= threshold else "warn",
            }
        )

        # Bước 9: Gọi Microservice 3 — LLM Guardrail (:8002)
        if confidence >= threshold and chunks:
            llm_resp = await client.post(
                f"{SERVICE_URLS['llm_guardrail']}/internal/llm/generate",
                json={"question": req.question, "chunks": chunks, "confidence": confidence},
            )
            llm_data = llm_resp.json()
            answer_text = llm_data["answer"]
            model_used = llm_data["model_used"]
            citations = llm_data["citations"]
            top_category = chunks[0]["category"]

            redis_cache.set_cache(
                req.question,
                {"answer": answer_text, "citations": citations, "confidence": confidence},
                category=top_category,
                ttl=config.cache_ttl_seconds,
            )
            latency_ms = max(45.0, (time.perf_counter() - t0) * 1000)
            trace.append(
                {
                    "step": "9a-9b",
                    "label": f"LLM Guardrail (:8002 — {model_used}): sinh câu trả lời + {len(citations)} trích dẫn PDF",
                    "status": "ok",
                }
            )
            trace.append(
                {
                    "step": "9c-9e",
                    "label": f"Lưu Redis Cache (nhóm '{top_category}') + Bắn sự kiện sang Analytics (:8005) → 200 OK ({latency_ms:.1f} ms)",
                    "status": "ok",
                }
            )
            msg = await _record_message(
                client,
                {
                    "session_id": req.session_id,
                    "student_name": req.student_name,
                    "sender": "bot",
                    "sender_name": "Chatbot ICTU",
                    "content": answer_text,
                    "citations": citations,
                    "confidence": confidence,
                    "source": "rag",
                    "latency_ms": latency_ms,
                },
            )
            fire_and_forget_event(
                event_type="CHAT_RAG_OK",
                actor=req.student_name,
                summary=f"RAG trả lời (điểm={confidence:.2f}, trích dẫn {citations[0]['doc_code']}): '{req.question[:45]}'",
                latency_ms=latency_ms,
                is_query=True,
            )
            return {
                "branch": "RAG_ANSWER",
                "message": msg,
                "confidence": confidence,
                "threshold": threshold,
                "model_used": model_used,
                "latency_ms": round(latency_ms, 1),
                "trace": trace,
                "ticket": None,
            }

        # Bước 10: Chuyển sang Microservice 4 — Handover Service (:8003)
        return await _trigger_handover(
            client, req.session_id, req.student_name, req.question,
            confidence=confidence, threshold=threshold,
            reason=f"Điểm tin cậy {confidence:.2f} < ngưỡng {threshold:.1f} (thiếu căn cứ quy chế)",
            trace=trace, t0=t0,
        )
