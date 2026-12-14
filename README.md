# ICTU Admission Chatbot — Bản mẫu kiểm chứng (Demo)

Bản mẫu kiểm chứng cho đề tài **Hệ thống Chatbot Tư vấn Tuyển sinh Tự động ICTU** (Học phần *Kiến trúc và Thiết kế Phần mềm — KTV332*, Nhóm 03 — KTPM K22B).

Hệ thống minh họa trọn vẹn **5 Use Cases (`UC-01` → `UC-05`)** và **5 kịch bản thuộc tính chất lượng (`QAS-01` → `QAS-05`)**:
- **Tab 1 — Cổng Thí sinh (`UC-01` & `UC-03`):** Hỏi đáp RAG có thẻ trích dẫn văn bản PDF gốc, kiểm chứng **Redis Cache Hit (`< 100ms`)**, câu khó tự động **Handover** khi điểm tin cậy `< 0,6`, và đổi động ngưỡng tin cậy không cần sửa mã nguồn.
- **Tab 2 — Dashboard Tư vấn viên (`UC-02`):** Nhận ca kèm **100% lịch sử hội thoại**, nút giả lập **2 Tư vấn viên bấm nhận ca cùng lúc (`200 OK` vs `409 Conflict`)** và trả lời trực tiếp 2 chiều qua **WebSocket**.
- **Tab 3 — Quản trị Tri thức CMS (`UC-04`):** Ban hành văn bản học phí mới (`520.000đ/tín chỉ`) lập chỉ mục chạy ngầm **0 giây gián đoạn** và tự động xóa Cache cũ nhóm `hoc_phi`.
- **Tab 4 — Giám sát & Mở rộng tải HPA (`UC-05`):** Theo dõi KPI (`P50/P95`, `Cache Hit %`, `409`), mô phỏng cao điểm `5.000` thí sinh (`CPU 89% → RAG 3 → 15 Pods`, `CMS` giữ nguyên `2 Pods`) và Nhật ký kiểm toán tập trung.

---

## Cách 1: Chạy ngay KHÔNG cần cài đặt (1 file HTML / GitHub Pages)

- **Chạy trực tiếp trên máy:** Mở file [`docs/index.html`](docs/index.html) bằng Chrome / Edge / Firefox là trải nghiệm được ngay đủ cả 4 tab (không cần cài Python, không cần mạng).
- **Deploy web tĩnh miễn phí bằng GitHub Pages:**
  1. Vào **Settings → Pages** trên kho GitHub này.
  2. Mục **Source** chọn `Deploy from a branch` → Branch **`main`** → thư mục **`/docs`** → bấm **Save**.
  3. Sau ~1 phút, mở đường dẫn công khai: `https://saori-hara-create.github.io/demo_chatbot/` để bất kỳ ai cũng bấm vào dùng thử ngay!

---

## Cách 2: Chạy Local bản máy chủ Python FastAPI + SQLite thật

Yêu cầu: **Python 3.10+**

### Windows (1-click tự động cài thư viện và mở trình duyệt)
Nháy đúp vào tệp **`run_local.bat`** (tự tạo `.venv`, cài `requirements.txt`, chạy máy chủ và mở trình duyệt).

### Windows / macOS / Linux (qua dòng lệnh)
```bash
git clone https://github.com/Saori-Hara-create/demo_chatbot.git
cd demo_chatbot

python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
python main.py
```
Truy cập trình duyệt tại:
- **Giao diện Demo 4 tab:** http://127.0.0.1:8000
- **Tài liệu kiểm thử API (Swagger UI):** http://127.0.0.1:8000/docs

*(Mặc định chạy 100% offline không cần API key; nếu muốn gọi Google Gemini 1.5 Flash thật, sao chép `.env.example` thành `.env` và điền `GEMINI_API_KEY`.)*

---

## Cách 3: Deploy máy chủ FastAPI lên Cloud miễn phí (Render / Docker)

### Deploy lên Render.com (miễn phí, hỗ trợ WebSocket & Swagger thật)
Kho đã có sẵn cấu hình **`render.yaml`**:
1. Đăng nhập https://render.com → chọn **New + → Blueprint** (hoặc **Web Service**).
2. Kết nối kho `Saori-Hara-create/demo_chatbot` → bấm **Apply / Deploy**.
3. Render tự cài `requirements.txt` và chạy `uvicorn main:app --host 0.0.0.0 --port $PORT`.

### Chạy bằng Docker
```bash
docker build -t ictu-chatbot-demo .
docker run -p 8000:8000 ictu-chatbot-demo
```

---

## Cấu trúc thư mục mã nguồn
```text
demo_chatbot/
├── main.py              # Điểm khởi chạy ứng dụng FastAPI & WebSocket
├── presentation/        # Các bộ định tuyến REST API & WebSocket Hub
├── business/            # Nghiệp vụ RAG, Handover, CMS, Monitor & Cấu hình động
├── data_access/         # CSDL SQLite (ACID), kho Vector Qdrant mô phỏng, Redis Cache/Lock, LLM Client
├── web/index.html       # Giao diện 4 tab kết nối Backend FastAPI
├── docs/index.html      # Bản 1-file chạy trực tiếp không cần server (dùng cho GitHub Pages)
├── run_local.bat / .sh  # Kịch bản chạy nhanh 1-click trên máy local
├── Dockerfile           # Đóng gói chạy bằng Docker
├── render.yaml          # Cấu hình deploy tự động lên Render.com
└── requirements.txt     # Danh sách thư viện Python phổ thông
```
