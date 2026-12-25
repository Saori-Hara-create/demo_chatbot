# Hệ thống Chatbot Tư vấn Tuyển sinh Tự động (ICTU) — 6 Microservices + PostgreSQL 16 + Qdrant + Redis

Bản mẫu kiểm chứng hoàn chỉnh cho đồ án môn **Kiến trúc và Thiết kế Phần mềm** (Nhóm 10 — Lớp KTPM K22B, ICTU), triển khai đồng bộ 100% với thiết kế Chương 3 bằng **PostgreSQL 16**, **Qdrant Vector Database**, **Redis Server** và **6 Microservices FastAPI độc lập**.

- **Web Demo trực tuyến (không cần cài đặt):** https://saori-hara-create.github.io/demo_chatbot/
- **Hạ tầng lưu trữ thật:**
  - **PostgreSQL 16** (`127.0.0.1:5432`): CSDL quan hệ ACID, tách Schema độc lập theo mô hình *Database per Service* (`auth_svc`, `handover_svc`, `cms_svc`, `audit_svc`).
  - **Qdrant Vector Database** (`http://127.0.0.1:6333`): Tìm kiếm vector ngữ nghĩa Cosine 256 chiều, lọc theo năm học và tái lập chỉ mục `0s` gián đoạn qua *Qdrant Collection Alias Swap*.
  - **Redis Server** (`127.0.0.1:6379`): Lưu đệm câu trả lời lặp (`< 100 ms`), xóa Cache chọn lọc theo nhóm tài liệu (`Redis Set`) và khóa phân tán chống nhận trùng ca (`SET lock:handover:<id> <agent> NX EX 15`).

## 1. Cấu trúc 6 Microservices

| STT | Microservice | Cổng | Thư mục mã nguồn | Kho dữ liệu / Vai trò |
|---|---|---|---|---|
| 1 | **API Gateway & Auth** | `8000` | `services/api_gateway/` | Schema PostgreSQL `auth_svc.users`, xác thực JWT HS256, phân quyền RBAC 4 vai trò, WebSocket `/ws`, Rate Limit & định tuyến tới 5 dịch vụ phía sau. |
| 2 | **RAG Search & Vector Engine** | `8001` | `services/rag_engine/` | Kết nối **Redis Server** (`< 100 ms`) và **Qdrant Vector Database** (`ictu_knowledge_active` Top-k). |
| 3 | **LLM Response & Guardrail** | `8002` | `services/llm_guardrail/` | Quản lý ngưỡng tin cậy `0,6` (`.env`), gọi **Google Gemini 1.5 Flash** chống bịa đặt & dự phòng trả trích dẫn gốc. |
| 4 | **Handover & Routing** | `8003` | `services/handover_service/` | Schema PostgreSQL `handover_svc`, tải 100% lịch sử chat, khóa 2 lớp chống nhận trùng ca (**Redis NX EX 15** + **PostgreSQL ACID** `200 OK` vs `409 Conflict`) & kết thúc ca (`RESOLVED`). |
| 5 | **Knowledge Management CMS** | `8004` | `services/knowledge_cms/` | Schema PostgreSQL `cms_svc`, quản trị văn bản PDF, gọi HTTP sang `:8001` để hoán đổi **Qdrant Alias** `0s` gián đoạn & xóa Cache nhóm trên **Redis**. |
| 6 | **Analytics & Audit** | `8005` | `services/analytics_audit/` | Schema PostgreSQL `audit_svc`, nhận sự kiện bất đồng bộ (`/internal/events`), tính P50/P95 & mô phỏng HPA (`3 → 15 Pods`). |

- `shared_contracts/`: Hợp đồng API (Pydantic DTO), danh bạ dịch vụ (`service_registry.py`), Event Bus và cấu hình ngoài `.env`.
- `data_access/`: Các lớp kết nối trực tiếp `postgres_db.py` (`psycopg` v3), `qdrant_store.py` (`qdrant-client`), `redis_store.py` (`redis-py`) và `llm_client.py`.
- `docker-compose.yml`: Chạy trọn bộ `postgres:16-alpine`, `qdrant/qdrant:v1.21.0`, `redis:7-alpine` cùng 6 container Microservices độc lập trên mạng `ictu-net`.

## 2. Cách chạy trên máy cục bộ

### Cách 1: Chạy trực tiếp trên Windows không cần Docker (khuyến nghị)
```powershell
pip install -r requirements.txt
.\setup_infra_windows.ps1   # Chạy 1 lần duy nhất để tải PostgreSQL 16 + Qdrant + Redis portable
python main.py
```
Hoặc mở thư mục bằng **VS Code** và nhấn **`F5`** (hoặc nháy đúp `CHAY_DEMO_FASTAPI.bat`).

Sau khi khởi chạy:
- **Giao diện Demo 5 tab phân quyền RBAC:** http://127.0.0.1:8000
- **Giao diện quản trị Qdrant Vector DB:** http://127.0.0.1:6333/dashboard
- **Kiểm tra trạng thái cả 6 Microservices:** http://127.0.0.1:8000/api/v1/services/health
- **Tài liệu API (Swagger UI) từng dịch vụ:** `http://127.0.0.1:8000/docs` → `http://127.0.0.1:8005/docs`

### Cách 2: Chạy bằng Docker Compose (PostgreSQL + Qdrant + Redis + 6 Microservices)
```bash
docker compose up --build
```
