"""
===========================================================================
MICROSERVICE 3: LLM RESPONSE & GUARDRAIL — Port 8002
===========================================================================
Vai trò:
  - Sở hữu cấu hình ngưỡng tin cậy an toàn (CONFIDENCE_THRESHOLD = 0,6 từ .env).
  - Gọi Google Gemini 1.5 Flash với prompt cấm bịa đặt, gắn kèm trích dẫn PDF.
  - Áp dụng Strategy Pattern + Circuit Breaker: khi Gemini API lỗi hoặc chưa cấu hình khóa,
    tự động chuyển sang chế độ dự phòng trả nguyên văn trích dẫn quy chế gốc.
"""
from fastapi import FastAPI

from data_access.llm_client import LLMClient
from shared_contracts.config import AppConfig
from shared_contracts.event_bus import fire_and_forget_event
from shared_contracts.schemas import LLMGenerateRequest, ThresholdUpdateRequest

config = AppConfig()
llm_client = LLMClient(gemini_api_key=config.gemini_api_key)

app = FastAPI(
    title="Microservice 3: LLM Response & Guardrail",
    description="Kiểm duyệt chống bịa đặt, gọi Gemini 1.5 Flash + Strategy Fallback & quản lý ngưỡng tin cậy 0,6.",
    version="2.0.0-microservices",
)


@app.get("/health")
async def health():
    return {
        "service": "llm_guardrail",
        "port": 8002,
        "status": "UP",
        "confidence_threshold": config.confidence_threshold,
        "llm_mode": config.to_dict()["llm_mode"],
    }


@app.get("/api/v1/config")
async def get_config():
    return config.to_dict()


@app.post("/api/v1/config/threshold")
async def update_threshold(req: ThresholdUpdateRequest):
    """Cập nhật động ngưỡng điểm tin cậy không cần sửa mã nguồn (Defer Binding)."""
    config.confidence_threshold = round(req.confidence_threshold, 2)
    fire_and_forget_event(
        event_type="CONFIG_UPDATED",
        actor="Quản trị viên",
        summary=f"Cập nhật động ngưỡng điểm tin cậy = {config.confidence_threshold} tại LLM Guardrail (:8002)",
    )
    return config.to_dict()


@app.post("/internal/llm/generate")
async def generate_answer(req: LLMGenerateRequest):
    answer_text, model_used = llm_client.generate_grounded_answer(req.question, req.chunks)
    citations = [
        {
            "doc_id": c["id"],
            "doc_code": c["doc_code"],
            "title": c["title"],
            "article": c["article"],
            "page_num": c["page_num"],
            "year": c["year"],
            "score": c["score"],
        }
        for c in req.chunks[:2]
    ]
    return {
        "answer": answer_text,
        "model_used": model_used,
        "citations": citations,
    }
