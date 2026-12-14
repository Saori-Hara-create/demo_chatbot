"""
Tầng 2 (Business Logic): Quản trị tri thức CMS (UC-04).
Upload/thêm quy chế mới -> Lập chỉ mục chạy ngầm (0 giây gián đoạn) -> Xóa Cache nhóm liên quan.
"""
import time
from typing import Any, Dict


class CMSService:
    def __init__(self, db, redis_sim, vector_store):
        self.db = db
        self.redis = redis_sim
        self.vector_store = vector_store
        # Khởi tạo chỉ mục Vector ngay lúc bật server
        self.reindex_zero_downtime()

    def reindex_zero_downtime(self) -> int:
        active_docs = self.db.list_documents(only_active=True)
        return self.vector_store.rebuild_index_zero_downtime(active_docs)

    def publish_document(
        self,
        doc_code: str,
        title: str,
        category: str,
        year: int,
        article: str,
        page_num: int,
        content: str,
        replace_category: bool = False,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        new_doc = self.db.add_document(
            doc_code=doc_code,
            title=title,
            category=category,
            year=year,
            article=article,
            page_num=page_num,
            content=content,
            deactivate_old_category=replace_category,
        )
        index_ver = self.reindex_zero_downtime()
        cleared_cache = self.redis.invalidate_by_category(category)
        latency_ms = (time.perf_counter() - t0) * 1000
        self.db.add_audit_log(
            "CMS_PUBLISH_ZERO_DOWNTIME",
            "Quản trị viên BA",
            f"Cập nhật {doc_code} (nhóm '{category}'), tái lập chỉ mục v{index_ver} (0s gián đoạn), xóa {cleared_cache} mục Cache cũ",
            latency_ms=latency_ms,
        )
        return {
            "document": new_doc,
            "index_version": index_ver,
            "cleared_cache_entries": cleared_cache,
            "latency_ms": round(latency_ms, 1),
        }

    def toggle_document_status(self, doc_id: int) -> Dict[str, Any]:
        t0 = time.perf_counter()
        doc = self.db.toggle_document(doc_id)
        if not doc:
            return {"error": "Không tìm thấy tài liệu"}
        index_ver = self.reindex_zero_downtime()
        cleared = self.redis.invalidate_by_category(doc["category"])
        latency_ms = (time.perf_counter() - t0) * 1000
        state_str = "Kích hoạt" if doc["is_active"] else "Vô hiệu hóa"
        self.db.add_audit_log(
            "CMS_TOGGLE_DOC",
            "Quản trị viên BA",
            f"{state_str} tài liệu {doc['doc_code']}, chỉ mục v{index_ver}, xóa {cleared} mục Cache",
            latency_ms=latency_ms,
        )
        return {
            "document": doc,
            "index_version": index_ver,
            "cleared_cache_entries": cleared,
        }
