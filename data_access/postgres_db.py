"""
Tầng 3 (Data Access): Kết nối PostgreSQL 16 thật (psycopg v3) với giao dịch ACID.
Áp dụng mô hình Database-per-Service qua Schema tách biệt cho từng Microservice:
  - auth_svc     (Microservice 1: API Gateway & Auth)
  - handover_svc (Microservice 4: Handover & Routing Service)
  - cms_svc      (Microservice 5: Knowledge Management CMS)
  - audit_svc    (Microservice 6: Analytics & Audit Service)
"""
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

import psycopg
from psycopg.rows import dict_row


SEED_DOCUMENTS = [
    {
        "doc_code": "QD-456/QĐ-ĐHCNTT&TT",
        "title": "Thông báo Điểm chuẩn trúng tuyển Đại học chính quy năm 2025",
        "category": "diem_chuan",
        "year": 2025,
        "article": "Điều 1 — Bảng điểm chuẩn theo phương thức thi THPT",
        "page_num": 2,
        "content": (
            "Điểm chuẩn trúng tuyển năm 2025 theo kết quả thi Tốt nghiệp THPT tại ICTU: "
            "Ngành Công nghệ Thông tin (CNTT): 23,50 điểm; "
            "Ngành Kỹ thuật Phần mềm (KTPM): 23,25 điểm; "
            "Ngành Trí tuệ Nhân tạo & Khoa học Dữ liệu (AI): 23,75 điểm; "
            "Ngành An toàn Thông tin (ATTT): 22,50 điểm; "
            "Ngành Khoa học Máy tính (KHMT): 22,25 điểm; "
            "Ngành Truyền thông Đa phương tiện (TTĐPT): 22,00 điểm; "
            "Ngành Hệ thống Thông tin và Mạng máy tính: 21,00 điểm. "
            "Các tổ hợp xét tuyển chính gồm A00 (Toán, Lý, Hóa), A01 (Toán, Lý, Anh), D01 (Toán, Văn, Anh), C01."
        ),
    },
    {
        "doc_code": "QD-128/QĐ-ĐHCNTT&TT",
        "title": "Quyết định Quy định mức thu Học phí năm học 2025–2026",
        "category": "hoc_phi",
        "year": 2026,
        "article": "Điều 2 — Định mức học phí theo tín chỉ",
        "page_num": 3,
        "content": (
            "Định mức học phí đại học chính quy tại ICTU năm học 2025–2026 áp dụng theo số tín chỉ đăng ký: "
            "Khối ngành Công nghệ Thông tin, Kỹ thuật Phần mềm, Khoa học Máy tính, An toàn Thông tin, Trí tuệ Nhân tạo: "
            "485.000 đồng/tín chỉ (tương đương khoảng 16,5 triệu đồng/năm học với trung bình 34 tín chỉ). "
            "Khối ngành Kinh tế số, Thương mại điện tử, Truyền thông đa phương tiện: "
            "435.000 đồng/tín chỉ (tương đương khoảng 14,8 triệu đồng/năm học). "
            "Sinh viên đóng học phí theo từng học kỳ qua cổng thanh toán trực tuyến của Nhà trường."
        ),
    },
    {
        "doc_code": "DA-2026/ĐA-ĐHCNTT&TT",
        "title": "Đề án Tuyển sinh Đại học chính quy ICTU năm 2026",
        "category": "xet_tuyen",
        "year": 2026,
        "article": "Mục 2.1 — 4 Phương thức xét tuyển chính quy",
        "page_num": 5,
        "content": (
            "Năm 2026, Trường Đại học Công nghệ Thông tin và Truyền thông (ICTU) tuyển sinh theo 4 phương thức: "
            "(1) Xét kết quả kỳ thi Tốt nghiệp THPT theo các tổ hợp môn (A00, A01, D01, C01...); "
            "(2) Xét học bạ THPT dựa trên điểm trung bình cả năm lớp 12 hoặc 3 học kỳ (ngưỡng nhận hồ sơ từ 18,0 điểm trở lên); "
            "(3) Xét tuyển thẳng và ưu tiên xét tuyển theo Quy chế của Bộ Giáo dục và Đào tạo; "
            "(4) Xét tuyển kết hợp học bạ THPT với chứng chỉ ngoại ngữ quốc tế (IELTS, TOEFL, JLPT, HSK) hoặc điểm thi Đánh giá năng lực (ĐHQGHN, ĐHBK Hà Nội)."
        ),
    },
    {
        "doc_code": "DA-2026/ĐA-ĐHCNTT&TT",
        "title": "Đề án Tuyển sinh Đại học chính quy ICTU năm 2026",
        "category": "xet_tuyen",
        "year": 2026,
        "article": "Mục 2.4 — Bảng quy đổi chứng chỉ ngoại ngữ quốc tế (IELTS)",
        "page_num": 8,
        "content": (
            "Quy đổi điểm chứng chỉ tiếng Anh quốc tế IELTS sang điểm môn Tiếng Anh trong tổ hợp xét tuyển ICTU năm 2026: "
            "IELTS 5,0 quy đổi thành 8,5 điểm; "
            "IELTS 5,5 quy đổi thành 9,0 điểm; "
            "IELTS 6,0 quy đổi thành 9,5 điểm; "
            "IELTS từ 6,5 trở lên quy đổi thành 10,0 điểm. "
            "Chứng chỉ phải còn thời hạn 2 năm tính đến ngày kết thúc nhận hồ sơ đăng ký xét tuyển."
        ),
    },
    {
        "doc_code": "TB-89/TB-ĐHCNTT&TT",
        "title": "Hướng dẫn Thủ tục xác nhận và Hồ sơ Nhập học Tân sinh viên",
        "category": "nhap_hoc",
        "year": 2026,
        "article": "Mục 1 — Danh mục hồ sơ nhập học bắt buộc",
        "page_num": 1,
        "content": (
            "Thí sinh trúng tuyển thực hiện xác nhận nhập học trực tuyến trên Cổng tuyển sinh của Bộ GD&ĐT trước khi đến trường làm thủ tục. "
            "Hồ sơ nhập học trực tiếp tại ICTU gồm: "
            "(1) Giấy báo trúng tuyển (bản chính); "
            "(2) Học bạ THPT (bản sao công chứng kèm bản gốc đối chiếu); "
            "(3) Giấy chứng nhận tốt nghiệp THPT tạm thời hoặc Bằng tốt nghiệp THPT; "
            "(4) Căn cước công dân (bản sao công chứng) và Giấy khai sinh; "
            "(5) Giấy tờ minh chứng đối tượng ưu tiên (nếu có)."
        ),
    },
    {
        "doc_code": "QC-210/QC-ĐHCNTT&TT",
        "title": "Quy chế Học bổng khuyến khích học tập và Hỗ trợ sinh viên ICTU",
        "category": "hoc_bong",
        "year": 2026,
        "article": "Điều 5 — Học bổng tân sinh viên & Học bổng doanh nghiệp",
        "page_num": 4,
        "content": (
            "ICTU dành quỹ học bổng hơn 10 tỷ đồng/năm gồm: "
            "Học bổng Thủ khoa đầu vào (miễn 100% học phí học kỳ 1 và thưởng 10 triệu đồng); "
            "Học bổng Khuyến khích học tập theo từng học kỳ (mức Khá 100%, Giỏi 110%, Xuất sắc 120% học phí); "
            "Học bổng tài trợ từ doanh nghiệp công nghệ (Samsung, FPT Software, Viettel, VNPT) dành cho sinh viên các ngành CNTT, KTPM, AI, ATTT. "
            "Ngoài ra, Nhà trường có khu Ký túc xá khang trang với chi phí chỉ từ 250.000 – 450.000 đồng/tháng."
        ),
    },
]


class PostgresDatabase:
    def __init__(self, dsn: str, schema: str = "public", seed_docs: bool = False):
        self.dsn = dsn
        self.schema = schema
        self._init_schema()
        if seed_docs:
            self._seed_if_empty()

    def _connect(self) -> psycopg.Connection:
        conn = psycopg.connect(self.dsn, row_factory=dict_row)
        with conn.cursor() as cur:
            cur.execute(f"SET search_path TO {self.schema}, public")
        return conn

    def _init_schema(self):
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(f"CREATE SCHEMA IF NOT EXISTS {self.schema}")
        with self._connect() as conn:
            with conn.cursor() as cur:
                if self.schema == "cms_svc":
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS documents (
                            id SERIAL PRIMARY KEY,
                            doc_code TEXT NOT NULL,
                            title TEXT NOT NULL,
                            category TEXT NOT NULL,
                            year INTEGER NOT NULL,
                            article TEXT NOT NULL,
                            page_num INTEGER NOT NULL DEFAULT 1,
                            content TEXT NOT NULL,
                            is_active INTEGER NOT NULL DEFAULT 1,
                            updated_at TEXT NOT NULL
                        )
                        """
                    )
                elif self.schema == "handover_svc":
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS sessions (
                            session_id TEXT PRIMARY KEY,
                            student_name TEXT NOT NULL,
                            created_at TEXT NOT NULL
                        );

                        CREATE TABLE IF NOT EXISTS messages (
                            id SERIAL PRIMARY KEY,
                            session_id TEXT NOT NULL,
                            sender TEXT NOT NULL,
                            sender_name TEXT NOT NULL,
                            content TEXT NOT NULL,
                            citations_json TEXT DEFAULT '[]',
                            confidence DOUBLE PRECISION DEFAULT NULL,
                            source TEXT DEFAULT 'rag',
                            latency_ms DOUBLE PRECISION DEFAULT 0,
                            created_at TEXT NOT NULL
                        );

                        CREATE TABLE IF NOT EXISTS handover_tickets (
                            id SERIAL PRIMARY KEY,
                            session_id TEXT NOT NULL,
                            student_name TEXT NOT NULL,
                            trigger_reason TEXT NOT NULL,
                            confidence DOUBLE PRECISION DEFAULT 0,
                            status TEXT NOT NULL DEFAULT 'PENDING',
                            assigned_agent TEXT DEFAULT NULL,
                            created_at TEXT NOT NULL,
                            claimed_at TEXT DEFAULT NULL
                        );
                        """
                    )
                elif self.schema == "audit_svc":
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS audit_logs (
                            id SERIAL PRIMARY KEY,
                            event_type TEXT NOT NULL,
                            actor TEXT NOT NULL,
                            summary TEXT NOT NULL,
                            latency_ms DOUBLE PRECISION DEFAULT 0,
                            status_code INTEGER DEFAULT 200,
                            created_at TEXT NOT NULL
                        )
                        """
                    )
            conn.commit()

    def _seed_if_empty(self):
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS cnt FROM documents")
                cnt = cur.fetchone()["cnt"]
                if cnt == 0:
                    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    for doc in SEED_DOCUMENTS:
                        cur.execute(
                            """
                            INSERT INTO documents (doc_code, title, category, year, article, page_num, content, is_active, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, 1, %s)
                            """,
                            (
                                doc["doc_code"],
                                doc["title"],
                                doc["category"],
                                doc["year"],
                                doc["article"],
                                doc["page_num"],
                                doc["content"],
                                now,
                            ),
                        )
            conn.commit()

    # --- Documents (cms_svc) ---
    def list_documents(self, only_active: bool = False) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                q = "SELECT * FROM documents"
                if only_active:
                    q += " WHERE is_active = 1"
                q += " ORDER BY id DESC"
                cur.execute(q)
                return list(cur.fetchall())

    def get_document(self, doc_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM documents WHERE id = %s", (doc_id,))
                return cur.fetchone()

    def add_document(
        self,
        doc_code: str,
        title: str,
        category: str,
        year: int,
        article: str,
        page_num: int,
        content: str,
        deactivate_old_category: bool = False,
    ) -> Dict[str, Any]:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            with conn.cursor() as cur:
                if deactivate_old_category:
                    cur.execute(
                        "UPDATE documents SET is_active = 0, updated_at = %s WHERE category = %s AND is_active = 1",
                        (now, category),
                    )
                cur.execute(
                    """
                    INSERT INTO documents (doc_code, title, category, year, article, page_num, content, is_active, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 1, %s)
                    RETURNING *
                    """,
                    (doc_code, title, category, year, article, page_num, content, now),
                )
                row = cur.fetchone()
            conn.commit()
            return dict(row)

    def toggle_document(self, doc_id: int) -> Optional[Dict[str, Any]]:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM documents WHERE id = %s", (doc_id,))
                row = cur.fetchone()
                if not row:
                    return None
                new_state = 0 if row["is_active"] else 1
                cur.execute(
                    "UPDATE documents SET is_active = %s, updated_at = %s WHERE id = %s RETURNING *",
                    (new_state, now, doc_id),
                )
                updated = cur.fetchone()
            conn.commit()
            return dict(updated)

    # --- Sessions & Messages (handover_svc) ---
    def ensure_session(self, session_id: str, student_name: str = "Thí sinh"):
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO sessions (session_id, student_name, created_at)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (session_id) DO NOTHING
                    """,
                    (session_id, student_name, now),
                )
            conn.commit()

    def add_message(
        self,
        session_id: str,
        sender: str,
        sender_name: str,
        content: str,
        citations: Optional[List[Dict[str, Any]]] = None,
        confidence: Optional[float] = None,
        source: str = "rag",
        latency_ms: float = 0.0,
    ) -> Dict[str, Any]:
        now = datetime.now().strftime("%H:%M:%S")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO messages (session_id, sender, sender_name, content, citations_json, confidence, source, latency_ms, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING *
                    """,
                    (
                        session_id,
                        sender,
                        sender_name,
                        content,
                        json.dumps(citations or [], ensure_ascii=False),
                        confidence,
                        source,
                        round(latency_ms, 1),
                        now,
                    ),
                )
                row = dict(cur.fetchone())
            conn.commit()
            row["citations"] = json.loads(row.pop("citations_json") or "[]")
            return row

    def get_session_messages(self, session_id: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM messages WHERE session_id = %s ORDER BY id ASC",
                    (session_id,),
                )
                out = []
                for r in cur.fetchall():
                    d = dict(r)
                    d["citations"] = json.loads(d.pop("citations_json") or "[]")
                    out.append(d)
                return out

    def list_sessions(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        s.session_id,
                        s.student_name,
                        s.created_at,
                        COUNT(m.id) AS message_count,
                        MAX(m.created_at) AS last_time,
                        (SELECT content FROM messages m2 WHERE m2.session_id = s.session_id ORDER BY m2.id DESC LIMIT 1) AS last_message,
                        (SELECT COUNT(*) FROM handover_tickets h WHERE h.session_id = s.session_id) AS handover_count
                    FROM sessions s
                    LEFT JOIN messages m ON m.session_id = s.session_id
                    GROUP BY s.session_id, s.student_name, s.created_at
                    ORDER BY COALESCE(MAX(m.id), 0) DESC, s.created_at DESC
                    LIMIT 60
                    """
                )
                return [dict(r) for r in cur.fetchall()]

    # --- Handover Tickets (PostgreSQL ACID Row-Level Locking) ---
    def create_or_get_open_ticket(
        self, session_id: str, student_name: str, trigger_reason: str, confidence: float
    ) -> Dict[str, Any]:
        now = datetime.now().strftime("%H:%M:%S")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT * FROM handover_tickets
                    WHERE session_id = %s AND status IN ('PENDING', 'ASSIGNED')
                    ORDER BY id DESC LIMIT 1
                    """,
                    (session_id,),
                )
                existing = cur.fetchone()
                if existing:
                    return dict(existing)
                cur.execute(
                    """
                    INSERT INTO handover_tickets (session_id, student_name, trigger_reason, confidence, status, created_at)
                    VALUES (%s, %s, %s, %s, 'PENDING', %s)
                    RETURNING *
                    """,
                    (session_id, student_name, trigger_reason, round(confidence, 2), now),
                )
                row = cur.fetchone()
            conn.commit()
            return dict(row)

    def list_tickets(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM handover_tickets ORDER BY id DESC LIMIT 30")
                return [dict(r) for r in cur.fetchall()]

    def get_ticket(self, ticket_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM handover_tickets WHERE id = %s", (ticket_id,))
                row = cur.fetchone()
                return dict(row) if row else None

    def claim_ticket_transaction(self, ticket_id: int, agent_name: str) -> Optional[Dict[str, Any]]:
        """
        Giao dịch ACID trên PostgreSQL: khóa hàng và cập nhật nguyên tử WHERE status = 'PENDING'.
        Nếu trả về None nghĩa là đã có tư vấn viên khác tiếp nhận -> HTTP 409 Conflict.
        """
        now = datetime.now().strftime("%H:%M:%S")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE handover_tickets
                    SET status = 'ASSIGNED', assigned_agent = %s, claimed_at = %s
                    WHERE id = %s AND status = 'PENDING'
                    RETURNING *
                    """,
                    (agent_name, now, ticket_id),
                )
                row = cur.fetchone()
            conn.commit()
            return dict(row) if row else None

    def close_ticket_transaction(self, ticket_id: int) -> Optional[Dict[str, Any]]:
        """Kết thúc ca hỗ trợ (chuyển trạng thái sang RESOLVED)."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE handover_tickets
                    SET status = 'RESOLVED'
                    WHERE id = %s AND status IN ('ASSIGNED', 'PENDING')
                    RETURNING *
                    """,
                    (ticket_id,),
                )
                row = cur.fetchone()
            conn.commit()
            return dict(row) if row else None

    # --- Audit Logs (audit_svc) ---
    def add_audit_log(
        self, event_type: str, actor: str, summary: str, latency_ms: float = 0.0, status_code: int = 200
    ):
        now = datetime.now().strftime("%H:%M:%S")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO audit_logs (event_type, actor, summary, latency_ms, status_code, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (event_type, actor, summary, round(latency_ms, 1), status_code, now),
                )
            conn.commit()

    def list_audit_logs(self, limit: int = 40) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM audit_logs ORDER BY id DESC LIMIT %s",
                    (limit,),
                )
                return [dict(r) for r in cur.fetchall()]
