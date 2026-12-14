"""
Tầng 1 (Presentation): Router tiếp nhận yêu cầu Hỏi đáp Chatbot (POST /api/v1/chatbot/query) & Xem tài liệu gốc.
Chỉ gọi xuống Tầng 2 (Business Logic), không truy vấn thẳng Database.
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field


class ChatQueryRequest(BaseModel):
    session_id: str = Field(..., min_length=2, max_length=64)
    student_name: str = Field(default="Thí sinh ICTU", max_length=80)
    question: str = Field(..., min_length=1, max_length=1000)
    force_handover: bool = False


class ThresholdUpdateRequest(BaseModel):
    confidence_threshold: float = Field(..., ge=0.1, le=0.95)


def create_chatbot_router(rag_service, db, config, ws_hub) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["Chatbot RAG"])

    @router.post("/chatbot/query")
    async def query_chatbot(req: ChatQueryRequest):
        result = rag_service.handle_query(
            session_id=req.session_id,
            student_name=req.student_name,
            question=req.question,
            force_handover=req.force_handover,
        )
        if result.get("ticket"):
            await ws_hub.broadcast("handover_new", result["ticket"])
        return result

    @router.get("/chatbot/history/{session_id}")
    async def get_history(session_id: str):
        return {"session_id": session_id, "messages": db.get_session_messages(session_id)}

    @router.get("/documents/{doc_id}")
    async def get_document_source(doc_id: int):
        doc = db.get_document(doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Không tìm thấy văn bản nguồn")
        return doc

    @router.get("/config")
    async def get_config():
        return config.to_dict()

    @router.post("/config/threshold")
    async def update_threshold(req: ThresholdUpdateRequest):
        config.confidence_threshold = round(req.confidence_threshold, 2)
        db.add_audit_log(
            "CONFIG_UPDATED",
            "Quản trị viên",
            f"Cập nhật động ngưỡng điểm tin cậy = {config.confidence_threshold} (không sửa mã nguồn)",
        )
        return config.to_dict()

    return router
