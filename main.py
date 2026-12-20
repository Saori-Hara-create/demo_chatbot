"""
ICTU Admission Chatbot — Trình khởi chạy Cụm 6 Microservices độc lập (Ports 8000 – 8005)
========================================================================================
Khi chạy `python main.py` (hoặc nhấn F5 trong VS Code), chương trình tự động khởi chạy
6 tiến trình FastAPI (Uvicorn) hoàn toàn độc lập:
  1. services/api_gateway/app.py       -> http://127.0.0.1:8000  (Cổng API, Web UI, WebSocket, Rate Limit)
  2. services/rag_engine/app.py        -> http://127.0.0.1:8001  (Tìm kiếm Vector Qdrant & Redis Cache)
  3. services/llm_guardrail/app.py     -> http://127.0.0.1:8002  (Gemini 1.5 Flash, ngưỡng 0,6 & Dự phòng)
  4. services/handover_service/app.py  -> http://127.0.0.1:8003  (Chuyển tiếp TVV, 100% lịch sử, khóa 2 lớp 200/409)
  5. services/knowledge_cms/app.py     -> http://127.0.0.1:8004  (Quản trị văn bản PDF & gọi re-index 0s gián đoạn)
  6. services/analytics_audit/app.py   -> http://127.0.0.1:8005  (Tiêu thụ sự kiện Audit Log, P50/P95 & HPA)
"""
import os
import signal
import subprocess
import sys
import time
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Thứ tự khởi chạy: các dịch vụ nền trước -> RAG Engine (đồng bộ từ CMS) -> API Gateway (cổng vào 8000)
BOOT_ORDER = [
    (6, "Analytics & Audit Service",  "services.analytics_audit.app:app",  8005),
    (5, "Knowledge Management CMS",   "services.knowledge_cms.app:app",    8004),
    (4, "Handover & Routing Service", "services.handover_service.app:app", 8003),
    (3, "LLM Response & Guardrail",   "services.llm_guardrail.app:app",    8002),
    (2, "RAG Search & Vector Engine", "services.rag_engine.app:app",       8001),
    (1, "API Gateway & Auth (Nginx)", "services.api_gateway.app:app",      8000),
]


def _wait_ready(port: int, timeout_s: float = 12.0) -> bool:
    deadline = time.time() + timeout_s
    url = f"http://127.0.0.1:{port}/health"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.2)
    return False


def main():
    procs = []
    env = os.environ.copy()
    env["PYTHONPATH"] = BASE_DIR
    gateway_port = int(os.getenv("PORT", "8000"))
    gateway_host = "0.0.0.0" if os.getenv("PORT") else "127.0.0.1"
    boot_order = [
        (sid, name, mod, gateway_port if sid == 1 else port)
        for sid, name, mod, port in BOOT_ORDER
    ]

    print("=" * 78)
    print("  KHOI CHAY CUM 6 MICROSERVICES DOC LAP — ICTU ADMISSION CHATBOT")
    print("=" * 78)

    try:
        for svc_id, name, module_path, port in boot_order:
            bind_host = gateway_host if svc_id == 1 else "127.0.0.1"
            cmd = [
                sys.executable, "-m", "uvicorn",
                module_path,
                "--host", bind_host,
                "--port", str(port),
                "--log-level", "warning",
            ]
            p = subprocess.Popen(cmd, cwd=BASE_DIR, env=env)
            procs.append((svc_id, name, port, p))
            ok = _wait_ready(port)
            status = "SAN SANG (UP)" if ok else "KHOI DONG CHAM"
            print(f"  [{svc_id}/6] {name:<30} | http://127.0.0.1:{port} | {status}")

        print("-" * 78)
        print("  -> Mo Giao dien Demo 4 Tab  : http://127.0.0.1:8000")
        print("  -> Kiem tra 6 Microservices : http://127.0.0.1:8000/api/v1/services/health")
        print("  -> Swagger tung dich vu     : http://127.0.0.1:8000..8005/docs")
        print("  -> Nhan Ctrl+C de dung ca 6 Microservices.")
        print("=" * 78)

        while True:
            time.sleep(1.0)
            for svc_id, name, port, p in procs:
                if p.poll() is not None:
                    print(f"[CANH BAO] Dich vu {svc_id} ({name} :{port}) da dung voi ma {p.returncode}")
                    raise KeyboardInterrupt
    except KeyboardInterrupt:
        print("\nDang dung toan bo 6 Microservices...")
    finally:
        for _, _, _, p in procs:
            if p.poll() is None:
                p.terminate()
        for _, _, _, p in procs:
            try:
                p.wait(timeout=3)
            except Exception:
                p.kill()
        print("Da dung sach 6 Microservices.")


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal.default_int_handler)
    main()
