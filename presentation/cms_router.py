"""
Tầng 1 (Presentation): Router Quản trị Tri thức CMS (UC-04 — Cập nhật văn bản & tái lập chỉ mục 0s downtime).
"""
from fastapi import APIRouter
from pydantic import BaseModel, Field


class PublishDocRequest(BaseModel):
    doc_code: str = Field(..., min_length=2, max_length=60)
    title: str = Field(..., min_length=3, max_length=200)
    category: str = Field(..., min_length=2, max_length=40)
    year: int = Field(default=2026, ge=2020, le=2035)
    article: str = Field(default="Điều 1", max_length=120)
    page_num: int = Field(default=1, ge=1, le=500)
    content: str = Field(..., min_length=10, max_length=4000)
    replace_category: bool = False


def create_cms_router(cms_service, db) -> APIRouter:
    router = APIRouter(prefix="/api/v1/cms", tags=["Knowledge CMS"])

    @router.get("/documents")
    async def list_cms_documents():
        return {
            "documents": db.list_documents(only_active=False),
            "index_version": cms_service.vector_store.index_version,
        }

    @router.post("/documents")
    async def publish_document(req: PublishDocRequest):
        return cms_service.publish_document(
            doc_code=req.doc_code,
            title=req.title,
            category=req.category,
            year=req.year,
            article=req.article,
            page_num=req.page_num,
            content=req.content,
            replace_category=req.replace_category,
        )

    @router.post("/documents/{doc_id}/toggle")
    async def toggle_document(doc_id: int):
        return cms_service.toggle_document_status(doc_id)

    return router
