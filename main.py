"""
ICTU Admission Chatbot Demo — Entrypoint FastAPI
Kiến trúc phân tầng 3 lớp (Layered Architecture):
  Tầng 1: presentation/  (API Routers & WebSocket Hub)
  Tầng 2: business/      (RAG, Handover, CMS, Monitor Services)
  Tầng 3: data_access/   (SQLite DB, Qdrant Vector Sim, Redis Cache/Lock Sim, LLM Client)
"""
import os
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from business.cms_service import CMSService
from business.config import AppConfig
from business.handover_service import HandoverService
from business.monitor_service import MonitorService
from business.rag_service import RAGService
from data_access.cache_lock import RedisSimulator
from data_access.llm_client import LLMClient
from data_access.sqlite_db import SQLiteDatabase
from data_access.vector_store import VectorStoreSimulator
from presentation.chatbot_router import create_chatbot_router
from presentation.cms_router import create_cms_router
from presentation.handover_router import create_handover_router
from presentation.monitor_router import create_monitor_router
from presentation.ws_hub import WebSocketHub


# --- Khởi tạo Tầng 3 (Data Access / Integration) ---
config = AppConfig()
db = SQLiteDatabase(config.db_path)
redis_sim = RedisSimulator(default_ttl=config.cache_ttl_seconds)
vector_store = VectorStoreSimulator()
llm_client = LLMClient(gemini_api_key=config.gemini_api_key)

# --- Khởi tạo Tầng 2 (Business Logic / Services) ---
monitor_service = MonitorService(db=db, redis_sim=redis_sim, vector_store=vector_store)
handover_service = HandoverService(config=config, db=db, redis_sim=redis_sim, monitor_service=monitor_service)
cms_service = CMSService(db=db, redis_sim=redis_sim, vector_store=vector_store)
rag_service = RAGService(
    config=config,
    db=db,
    redis_sim=redis_sim,
    vector_store=vector_store,
    llm_client=llm_client,
    handover_service=handover_service,
    monitor_service=monitor_service,
)

# --- Khởi tạo Tầng 1 (Presentation / API & WebSocket) ---
app = FastAPI(
    title="ICTU Admission Chatbot Demo",
    description="Demo Hệ thống Chatbot Tư vấn Tuyển sinh Tự động ICTU — Đủ 5 kịch bản UC-01..UC-05",
    version="1.0.0",
)
ws_hub = WebSocketHub()

app.include_router(create_chatbot_router(rag_service, db, config, ws_hub))
app.include_router(create_handover_router(handover_service, ws_hub))
app.include_router(create_cms_router(cms_service, db))
app.include_router(create_monitor_router(monitor_service, db))

WEB_INDEX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "index.html")


@app.get("/")
async def serve_ui():
    return FileResponse(WEB_INDEX)


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws_hub.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        ws_hub.disconnect(ws)


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    host = os.getenv("HOST", "0.0.0.0" if os.getenv("PORT") else "127.0.0.1")
    uvicorn.run("main:app", host=host, port=port, reload=False)
