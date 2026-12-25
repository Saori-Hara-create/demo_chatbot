"""
===========================================================================
MICROSERVICE 5: KNOWLEDGE MANAGEMENT CMS — Port 8004
===========================================================================
Vai trò:
  - Database per Service: sở hữu riêng data/cms_service.db (bảng knowledge_documents).
  - Tách rời hoàn toàn khỏi lõi RAG: khi cán bộ BA ban hành hoặc bật/tắt văn bản PDF mới:
      1) Lưu vào data/cms_service.db
      2) Gửi HTTP sang RAG Engine (:8001) để tái lập chỉ mục Qdrant 0s gián đoạn
      3) Gửi HTTP sang RAG Engine (:8001) để xóa riêng Redis Cache nhóm tài liệu cũ
      4) Bắn sự kiện Audit bất đồng bộ sang Analytics & Audit (:8005)
"""
import time

import httpx
from fastapi import FastAPI, HTTPException

from data_access.postgres_db import PostgresDatabase
from shared_contracts.config import AppConfig
from shared_contracts.event_bus import fire_and_forget_event
from shared_contracts.schemas import PublishDocRequest
from shared_contracts.service_registry import SERVICE_URLS

config = AppConfig()
db = PostgresDatabase(config.database_url, schema="cms_svc", seed_docs=True)

app = FastAPI(
    title="Microservice 5: Knowledge Management CMS",
    description="Quản trị kho tri thức PDF tuyển sinh, tách biệt khỏi luồng chat và gọi re-index 0s gián đoạn.",
    version="2.0.0-microservices",
)


@app.get("/health")
async def health():
    return {
        "service": "knowledge_cms",
        "port": 8004,
        "status": "UP",
        "database": "PostgreSQL (schema: cms_svc)",
        "active_documents": len(db.list_documents(only_active=True)),
    }


async def _sync_rag_engine(category: str):
    """Gọi HTTP sang RAG Engine (:8001) để tái lập chỉ mục 0s gián đoạn & xóa Cache nhóm."""
    active_docs = db.list_documents(only_active=True)
    index_ver = 1
    cleared_cache = 0
    async with httpx.AsyncClient(timeout=8.0) as client:
        r1 = await client.post(
            f"{SERVICE_URLS['rag_engine']}/internal/rag/reindex",
            json={"documents": active_docs},
        )
        if r1.status_code == 200:
            index_ver = r1.json().get("index_version", 1)
        r2 = await client.post(
            f"{SERVICE_URLS['rag_engine']}/internal/rag/invalidate-cache",
            json={"category": category},
        )
        if r2.status_code == 200:
            cleared_cache = r2.json().get("cleared_cache_entries", 0)
    return index_ver, cleared_cache


@app.get("/api/v1/documents/{doc_id}")
async def get_document_source(doc_id: int):
    doc = db.get_document(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Không tìm thấy văn bản nguồn")
    return doc


@app.get("/api/v1/cms/documents")
async def list_cms_documents(active_only: bool = False):
    docs = db.list_documents(only_active=active_only)
    index_version = 1
    if not active_only:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                r = await client.get(f"{SERVICE_URLS['rag_engine']}/internal/rag/stats")
                if r.status_code == 200:
                    index_version = r.json().get("index_version", 1)
        except Exception:
            pass
    return {"documents": docs, "index_version": index_version}


@app.post("/api/v1/cms/documents")
async def publish_document(req: PublishDocRequest):
    t0 = time.perf_counter()
    new_doc = db.add_document(
        doc_code=req.doc_code,
        title=req.title,
        category=req.category,
        year=req.year,
        article=req.article,
        page_num=req.page_num,
        content=req.content,
        deactivate_old_category=req.replace_category,
    )
    index_ver, cleared_cache = await _sync_rag_engine(req.category)
    latency_ms = (time.perf_counter() - t0) * 1000
    fire_and_forget_event(
        event_type="CMS_PUBLISH_ZERO_DOWNTIME",
        actor="Quản trị viên BA",
        summary=f"Cập nhật {req.doc_code} (nhóm '{req.category}'), tái lập chỉ mục v{index_ver} trên RAG (:8001), xóa {cleared_cache} mục Cache cũ",
        latency_ms=latency_ms,
    )
    return {
        "document": new_doc,
        "index_version": index_ver,
        "cleared_cache_entries": cleared_cache,
        "latency_ms": round(latency_ms, 1),
    }


@app.post("/api/v1/cms/documents/{doc_id}/toggle")
async def toggle_document(doc_id: int):
    t0 = time.perf_counter()
    doc = db.toggle_document(doc_id)
    if not doc:
        return {"error": "Không tìm thấy tài liệu"}
    index_ver, cleared = await _sync_rag_engine(doc["category"])
    latency_ms = (time.perf_counter() - t0) * 1000
    state_str = "Kích hoạt" if doc["is_active"] else "Vô hiệu hóa"
    fire_and_forget_event(
        event_type="CMS_TOGGLE_DOC",
        actor="Quản trị viên BA",
        summary=f"{state_str} tài liệu {doc['doc_code']}, chỉ mục v{index_ver}, xóa {cleared} mục Cache",
        latency_ms=latency_ms,
    )
    return {
        "document": doc,
        "index_version": index_ver,
        "cleared_cache_entries": cleared,
    }
