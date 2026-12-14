"""
Tầng 2 (Business Logic): Xử lý chuyển tiếp tư vấn viên (UC-02) & Chống tranh chấp nhận trùng ca.
Kết hợp 2 lớp bảo vệ: (1) Khóa tạm thời trên Redis + (2) Kiểm tra trạng thái giao dịch trong DB -> HTTP 409.
"""
import concurrent.futures
import time
from typing import Any, Dict, List, Tuple


class HandoverService:
    def __init__(self, config, db, redis_sim, monitor_service):
        self.config = config
        self.db = db
        self.redis = redis_sim
        self.monitor = monitor_service

    def create_handover_ticket(
        self, session_id: str, student_name: str, reason: str, confidence: float
    ) -> Dict[str, Any]:
        return self.db.create_or_get_open_ticket(session_id, student_name, reason, confidence)

    def list_tickets_with_history(self) -> List[Dict[str, Any]]:
        tickets = self.db.list_tickets()
        for t in tickets:
            t["messages"] = self.db.get_session_messages(t["session_id"])
        return tickets

    def claim_ticket(self, ticket_id: int, agent_name: str) -> Tuple[int, Dict[str, Any]]:
        """
        Trả về (status_code, payload):
          - 200 OK nếu giành khóa Redis + cập nhật giao dịch DB thành công.
          - 409 Conflict nếu đã có tư vấn viên khác giữ khóa hoặc nhận ca trước đó.
          - 404 nếu không tồn tại ca.
        """
        t0 = time.perf_counter()
        existing = self.db.get_ticket(ticket_id)
        if not existing:
            return 404, {"detail": f"Không tìm thấy ca hỗ trợ #{ticket_id}"}

        # Lớp 1: Khóa tạm thời trên Redis (tự hết hạn sau 15 giây)
        lock_key = f"lock:handover:{ticket_id}"
        acquired, holder = self.redis.acquire_temp_lock(
            lock_key, agent_name, ttl_seconds=self.config.handover_lock_ttl_seconds
        )
        if not acquired:
            latency_ms = (time.perf_counter() - t0) * 1000
            self.monitor.record_409()
            self.db.add_audit_log(
                "HANDOVER_409_REDIS_LOCK",
                agent_name,
                f"Bị chặn ở Lớp 1 (Redis Lock): Ca #{ticket_id} đang được '{holder}' tiếp nhận",
                latency_ms=latency_ms,
                status_code=409,
            )
            return 409, {
                "status_code": 409,
                "blocked_by": "Lớp 1 — Khóa tạm thời Redis",
                "agent": agent_name,
                "detail": f"409 Conflict: Ca #{ticket_id} đã có cán bộ ({holder}) bấm nhận trước!",
            }

        # Lớp 2: Kiểm tra trạng thái hợp lệ trong giao dịch DB (WHERE status='PENDING')
        updated = self.db.claim_ticket_transaction(ticket_id, agent_name)
        latency_ms = (time.perf_counter() - t0) * 1000
        if not updated:
            self.monitor.record_409()
            cur = self.db.get_ticket(ticket_id)
            winner = cur["assigned_agent"] if cur else "cán bộ khác"
            self.db.add_audit_log(
                "HANDOVER_409_DB_TX",
                agent_name,
                f"Bị chặn ở Lớp 2 (DB Transaction): Ca #{ticket_id} đã giao cho '{winner}'",
                latency_ms=latency_ms,
                status_code=409,
            )
            return 409, {
                "status_code": 409,
                "blocked_by": "Lớp 2 — Kiểm tra giao dịch Database",
                "agent": agent_name,
                "detail": f"409 Conflict: Ca #{ticket_id} đã có cán bộ ({winner}) tiếp nhận!",
            }

        self.db.add_audit_log(
            "HANDOVER_CLAIMED_OK",
            agent_name,
            f"Nhận ca #{ticket_id} thành công (qua cả 2 lớp khóa Redis + DB Transaction)",
            latency_ms=latency_ms,
            status_code=200,
        )
        updated["messages"] = self.db.get_session_messages(updated["session_id"])
        return 200, {
            "status_code": 200,
            "agent": agent_name,
            "detail": f"200 OK: {agent_name} đã tiếp nhận thành công ca #{ticket_id}!",
            "ticket": updated,
        }

    def simulate_concurrent_claim(
        self, ticket_id: int, agent_a: str = "TVV Nguyễn Thị Lan", agent_b: str = "TVV Trần Quang Minh"
    ) -> Dict[str, Any]:
        """Chạy 2 luồng song song bấm Nhận ca tại cùng 1 mili-giây để kiểm chứng chỉ 1 người thắng (200 vs 409)."""
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(self.claim_ticket, ticket_id, agent_a)
            f2 = pool.submit(self.claim_ticket, ticket_id, agent_b)
            res_a = f1.result()
            res_b = f2.result()
        return {
            "ticket_id": ticket_id,
            "results": [
                {"agent": agent_a, "status_code": res_a[0], **res_a[1]},
                {"agent": agent_b, "status_code": res_b[0], **res_b[1]},
            ],
        }

    def send_agent_reply(self, ticket_id: int, agent_name: str, content: str) -> Tuple[int, Dict[str, Any]]:
        ticket = self.db.get_ticket(ticket_id)
        if not ticket:
            return 404, {"detail": "Không tìm thấy ca hỗ trợ"}
        msg = self.db.add_message(
            session_id=ticket["session_id"],
            sender="agent",
            sender_name=agent_name,
            content=content,
            source="agent",
            latency_ms=12.0,
        )
        self.db.add_audit_log(
            "AGENT_REPLY",
            agent_name,
            f"Trả lời trực tiếp thí sinh ca #{ticket_id}: '{content[:45]}'",
            latency_ms=12.0,
        )
        return 200, {"ticket_id": ticket_id, "session_id": ticket["session_id"], "message": msg}
