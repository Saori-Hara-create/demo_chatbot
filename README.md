# Hệ thống Chatbot Tư vấn Tuyển sinh Tự động (ICTU) — Kiến trúc 6 Microservices

Bản mẫu kiểm chứng cho đồ án môn **Kiến trúc và Thiết kế Phần mềm** (Nhóm 10 — Lớp KTPM K22B, ICTU).

- **Web Demo trực tuyến (không cần cài đặt):** https://saori-hara-create.github.io/demo_chatbot/
- **Kiến trúc:** 6 Microservices độc lập chạy trên 6 tiến trình / 6 cổng (`8000`–`8005`) với mô hình **Database per Service**, giao tiếp đồng bộ qua REST API (`httpx`), thời gian thực qua WebSocket (`/ws`) và bất đồng bộ qua Event Bus.

## 1. Cấu trúc 6 Microservices

| STT | Microservice | Cổng | Thư mục mã nguồn | Kho dữ liệu / Vai trò |
|---|---|---|---|---|
| 1 | **API Gateway & Auth** | `8000` | `services/api_gateway/` | Điểm tiếp nhận duy nhất (Web UI, WebSocket `/ws`), Rate Limit chống spam & định tuyến tới 5 dịch vụ phía sau. |
| 2 | **RAG Search & Vector Engine** | `8001` | `services/rag_engine/` | Quản lý **Redis Cache** (`< 100 ms`) và chỉ mục tìm kiếm ngữ nghĩa **Qdrant** Top-k. |
| 3 | **LLM Response & Guardrail** | `8002` | `services/llm_guardrail/` | Quản lý ngưỡng tin cậy `0,6` (`.env`), gọi **Google Gemini 1.5 Flash** chống bịa đặt & dự phòng trả trích dẫn gốc. |
| 4 | **Handover & Routing** | `8003` | `services/handover_service/` | Sở hữu `data/handover_service.db`, tải 100% lịch sử chat, khóa 2 lớp chống nhận trùng ca (`200 OK` vs `409 Conflict`). |
| 5 | **Knowledge Management CMS** | `8004` | `services/knowledge_cms/` | Sở hữu `data/cms_service.db`, quản trị văn bản PDF, gọi HTTP sang `:8001` để re-index `0s` gián đoạn & xóa Cache nhóm. |
| 6 | **Analytics & Audit** | `8005` | `services/analytics_audit/` | Sở hữu `data/analytics_audit.db`, nhận sự kiện bất đồng bộ (`/internal/events`), tính P50/P95 & mô phỏng HPA (`3 → 15 Pods`). |

- `shared_contracts/`: Hợp đồng API (Pydantic DTO), danh bạ dịch vụ (`service_registry.py`), Event Bus và cấu hình ngoài `.env`.
- `data_access/`: Các lớp bọc Adapter cho SQLite, Vector Store, Redis Cache/Lock và LLM Client.
- `docker-compose.yml`: Chạy trọn bộ 6 container độc lập trên mạng `ictu-net`.

## 2. Cách chạy trên máy cục bộ

### Cách 1: Chạy trực tiếp bằng Python / VS Code (khuyến nghị)
```bash
pip install -r requirements.txt
python main.py
```
Hoặc mở thư mục bằng **VS Code** và nhấn **`F5`** (hoặc nháy đúp `run_local.bat` trên Windows).

Sau khi khởi chạy:
- **Giao diện Demo 4 tab:** http://127.0.0.1:8000
- **Kiểm tra trạng thái cả 6 Microservices:** http://127.0.0.1:8000/api/v1/services/health
- **Tài liệu API (Swagger UI) từng dịch vụ:** `http://127.0.0.1:8000/docs` → `http://127.0.0.1:8005/docs`

### Cách 2: Chạy bằng Docker Compose (6 container riêng biệt)
```bash
docker compose up --build
```
