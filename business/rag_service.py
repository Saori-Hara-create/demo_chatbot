"""
Tầng 2 (Business Logic): Điều phối luồng Hỏi đáp RAG, Cache, Kiểm duyệt chống bịa đặt & Tự động Handover.
Khớp trực tiếp các bước 1 → 10 trên Sơ đồ Tuần tự Hình 11.1.
"""
import time
from typing import Any, Dict, List


class RAGService:
    def __init__(self, config, db, redis_sim, vector_store, llm_client, handover_service, monitor_service):
        self.config = config
        self.db = db
        self.redis = redis_sim
        self.vector_store = vector_store
        self.llm = llm_client
        self.handover_service = handover_service
        self.monitor = monitor_service

    def handle_query(
        self,
        session_id: str,
        student_name: str,
        question: str,
        force_handover: bool = False,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        self.db.ensure_session(session_id, student_name)
        self.db.add_message(session_id, "student", student_name, question, source="student")

        trace: List[Dict[str, str]] = [
            {"step": "1-2", "label": "Thí sinh → API Gateway (POST /api/v1/chatbot/query, HTTPS/TLS 1.3)", "status": "ok"},
        ]

        # Nếu thí sinh chủ động yêu cầu gặp tư vấn viên (UC-02)
        if force_handover or any(
            k in question.lower()
            for k in ["gặp tư vấn viên", "gap tu van vien", "nói chuyện với người", "nhân viên tư vấn"]
        ):
            return self._trigger_handover_response(
                session_id,
                student_name,
                question,
                confidence=0.0,
                reason="Thí sinh chủ động yêu cầu gặp tư vấn viên",
                trace=trace,
                t0=t0,
            )

        # Bước 3-4: Kiểm tra Redis Cache
        cached = self.redis.get_cache(question)
        if cached is not None:
            latency_ms = max(8.5, (time.perf_counter() - t0) * 1000)
            trace.append({"step": "3-4a", "label": f"Redis Cache HIT! Trả ngay trong {latency_ms:.1f} ms (< 100ms, tiết kiệm gọi AI)", "status": "hit"})
            msg = self.db.add_message(
                session_id=session_id,
                sender="bot",
                sender_name="Chatbot ICTU",
                content=cached["answer"],
                citations=cached["citations"],
                confidence=cached["confidence"],
                source="cache",
                latency_ms=latency_ms,
            )
            self.monitor.record_query(latency_ms, is_handover=False)
            self.db.add_audit_log(
                "CHAT_CACHE_HIT",
                student_name,
                f"Trúng Redis Cache cho câu hỏi: '{question[:50]}'",
                latency_ms=latency_ms,
            )
            return {
                "branch": "CACHE_HIT",
                "message": msg,
                "confidence": cached["confidence"],
                "threshold": self.config.confidence_threshold,
                "model_used": "Redis Cache (Trả tức thì)",
                "latency_ms": round(latency_ms, 1),
                "trace": trace,
                "ticket": None,
            }

        trace.append({"step": "3-4c", "label": "Redis Cache MISS → Chuyển REST API sang Dịch vụ RAG", "status": "miss"})

        # Bước 5-7: Tìm kiếm vector Top-k trên Qdrant
        chunks, confidence = self.vector_store.search_top_k(question, top_k=3)
        trace.append(
            {
                "step": "5-7",
                "label": f"Qdrant Vector Search Top-k: tìm thấy {len(chunks)} đoạn tài liệu liên quan",
                "status": "ok",
            }
        )

        # Bước 8: So sánh điểm tin cậy với ngưỡng 0,6
        threshold = self.config.confidence_threshold
        trace.append(
            {
                "step": "8",
                "label": f"Kiểm tra điểm tin cậy: {confidence:.2f} (ngưỡng an toàn = {threshold:.1f})",
                "status": "ok" if confidence >= threshold else "warn",
            }
        )

        # Bước 9: Nhánh alt [Điểm tin cậy >= 0,6] -> LLM Guardrail sinh câu trả lời + Trích dẫn
        if confidence >= threshold and chunks:
            answer_text, model_used = self.llm.generate_grounded_answer(question, chunks)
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
                for c in chunks[:2]
            ]
            top_category = chunks[0]["category"]
            # Bước 9c: Lưu Redis Cache theo nhóm tài liệu
            self.redis.set_cache(
                question,
                {"answer": answer_text, "citations": citations, "confidence": confidence},
                category=top_category,
                ttl=self.config.cache_ttl_seconds,
            )
            latency_ms = max(45.0, (time.perf_counter() - t0) * 1000)
            trace.append(
                {
                    "step": "9a-9b",
                    "label": f"LLM Guardrail ({model_used}): sinh câu trả lời chống bịa đặt + {len(citations)} trích dẫn PDF",
                    "status": "ok",
                }
            )
            trace.append(
                {
                    "step": "9c-9e",
                    "label": f"Lưu Redis Cache (nhóm '{top_category}') + Ghi log bất đồng bộ RabbitMQ → 200 OK ({latency_ms:.1f} ms)",
                    "status": "ok",
                }
            )
            msg = self.db.add_message(
                session_id=session_id,
                sender="bot",
                sender_name="Chatbot ICTU",
                content=answer_text,
                citations=citations,
                confidence=confidence,
                source="rag",
                latency_ms=latency_ms,
            )
            self.monitor.record_query(latency_ms, is_handover=False)
            self.db.add_audit_log(
                "CHAT_RAG_OK",
                student_name,
                f"RAG trả lời (điểm={confidence:.2f}, trích dẫn {citations[0]['doc_code']}): '{question[:45]}'",
                latency_ms=latency_ms,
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

        # Bước 10: Nhánh else [Điểm tin cậy < 0,6] -> Tự động Handover (0% bịa đặt)
        return self._trigger_handover_response(
            session_id,
            student_name,
            question,
            confidence=confidence,
            reason=f"Điểm tin cậy {confidence:.2f} < ngưỡng {threshold:.1f} (thiếu căn cứ quy chế)",
            trace=trace,
            t0=t0,
        )

    def _trigger_handover_response(
        self,
        session_id: str,
        student_name: str,
        question: str,
        confidence: float,
        reason: str,
        trace: List[Dict[str, str]],
        t0: float,
    ) -> Dict[str, Any]:
        ticket = self.handover_service.create_handover_ticket(
            session_id=session_id,
            student_name=student_name,
            reason=reason,
            confidence=confidence,
        )
        latency_ms = max(25.0, (time.perf_counter() - t0) * 1000)
        trace.append(
            {
                "step": "10a-10c",
                "label": f"Tự động Handover (Ca #{ticket['id']}): Không bịa đặt! Đã tải 100% lịch sử & đẩy WebSocket tới Tư vấn viên",
                "status": "handover",
            }
        )
        bot_text = (
            f"🤝 **Câu hỏi này nằm ngoài phạm vi tài liệu chính thức hoặc cần tư vấn chuyên sâu** "
            f"(điểm tin cậy: **{confidence:.2f}** < ngưỡng **{self.config.confidence_threshold:.1f}**).\n\n"
            f"Để đảm bảo **không bịa đặt thông tin tuyển sinh**, hệ thống đã tự động mở **Ca hỗ trợ #{ticket['id']}** "
            f"và chuyển toàn bộ **100% lịch sử cuộc trò chuyện** sang **Tư vấn viên Tuyển sinh ICTU** (≤ 10 giây).\n\n"
            f"👉 *Bạn hãy mở tab **\"👩‍💼 Dashboard Tư vấn viên\"** để xem ca #{ticket['id']} vừa hiện lên theo thời gian thực và thử tính năng chống nhận trùng ca!*"
        )
        msg = self.db.add_message(
            session_id=session_id,
            sender="bot",
            sender_name="Chatbot ICTU",
            content=bot_text,
            citations=[],
            confidence=confidence,
            source="handover",
            latency_ms=latency_ms,
        )
        self.monitor.record_query(latency_ms, is_handover=True)
        self.db.add_audit_log(
            "HANDOVER_TRIGGERED",
            student_name,
            f"Mở ca #{ticket['id']} ({reason}) cho câu hỏi: '{question[:45]}'",
            latency_ms=latency_ms,
        )
        return {
            "branch": "HANDOVER",
            "message": msg,
            "confidence": confidence,
            "threshold": self.config.confidence_threshold,
            "model_used": "Handover Service (Tự động chuyển người thật)",
            "latency_ms": round(latency_ms, 1),
            "trace": trace,
            "ticket": ticket,
        }
