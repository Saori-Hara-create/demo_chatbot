"""
ICTU Admission Chatbot — Trình khởi chạy Hạ tầng Lưu trữ (PostgreSQL 16 + Qdrant + Redis)
& Cụm 6 Microservices độc lập (Ports 8000 – 8005)
========================================================================================
Khi chạy `python main.py` (hoặc nhấn F5 trong VS Code / CHAY_DEMO_FASTAPI.bat):
  - Tự động kiểm tra và khởi động 3 máy chủ hạ tầng thật (nếu chưa chạy qua Docker):
      * PostgreSQL 16 : 127.0.0.1:5432 (CSDL quan hệ ACID, tách Schema per Service)
      * Qdrant Vector : 127.0.0.1:6333 (CSDL Vector ngữ nghĩa Cosine & Alias Swap)
      * Redis Server  : 127.0.0.1:6379 (Cache câu trả lời < 100ms & Khóa ca NX EX 15)
  - Khởi chạy 6 tiến trình FastAPI (Uvicorn) hoàn toàn độc lập:
      1. services/api_gateway/app.py       -> http://127.0.0.1:8000
      2. services/rag_engine/app.py        -> http://127.0.0.1:8001
      3. services/llm_guardrail/app.py     -> http://127.0.0.1:8002
      4. services/handover_service/app.py  -> http://127.0.0.1:8003
      5. services/knowledge_cms/app.py     -> http://127.0.0.1:8004
      6. services/analytics_audit/app.py   -> http://127.0.0.1:8005
"""
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_HOME_INFRA = os.path.join(os.path.expanduser("~"), ".ictu_chatbot_infra")
INFRA_BIN = os.path.join(_HOME_INFRA, "bin") if os.path.exists(os.path.join(_HOME_INFRA, "bin")) else os.path.join(BASE_DIR, "infra_bin")
INFRA_DATA = os.path.join(_HOME_INFRA, "data")

BOOT_ORDER = [
    (6, "Analytics & Audit Service",  "services.analytics_audit.app:app",  8005),
    (5, "Knowledge Management CMS",   "services.knowledge_cms.app:app",    8004),
    (4, "Handover & Routing Service", "services.handover_service.app:app", 8003),
    (3, "LLM Response & Guardrail",   "services.llm_guardrail.app:app",    8002),
    (2, "RAG Search & Vector Engine", "services.rag_engine.app:app",       8001),
    (1, "API Gateway & Auth (Nginx)", "services.api_gateway.app:app",      8000),
]


def _port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _wait_port(host: str, port: int, timeout_s: float = 20.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if _port_open(host, port):
            return True
        time.sleep(0.25)
    return False


def _wait_ready(port: int, timeout_s: float = 15.0) -> bool:
    deadline = time.time() + timeout_s
    url = f"http://127.0.0.1:{port}/health"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def _ensure_pg_database(dsn_base: str = "postgresql://postgres@127.0.0.1:5432/postgres", db_name: str = "ictu_chatbot"):
    import psycopg
    with psycopg.connect(dsn_base, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
            if not cur.fetchone():
                cur.execute(f'CREATE DATABASE "{db_name}"')


def _start_portable_infra():
    """Khởi động PostgreSQL 16, Qdrant và Redis portable nếu các cổng chưa mở."""
    started_procs = []
    started_pg_ctl = None
    os.makedirs(INFRA_DATA, exist_ok=True)

    # 1. PostgreSQL 16 (:5432)
    if not _port_open("127.0.0.1", 5432):
        pg_bin = os.path.join(INFRA_BIN, "pgsql", "bin")
        pg_ctl = os.path.join(pg_bin, "pg_ctl.exe")
        initdb = os.path.join(pg_bin, "initdb.exe")
        pgdata = os.path.join(INFRA_DATA, "pgdata")
        pglog = os.path.join(INFRA_DATA, "postgres.log")
        if os.path.exists(pg_ctl):
            if not os.path.exists(os.path.join(pgdata, "PG_VERSION")):
                print("  [INFRA] Khoi tao thu muc du lieu PostgreSQL 16 lan dau...")
                subprocess.run(
                    [initdb, "-D", pgdata, "-U", "postgres", "-A", "trust", "-E", "UTF8", "--no-locale"],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            subprocess.run(
                [pg_ctl, "-D", pgdata, "-l", pglog, "-o", "-p 5432 -h 127.0.0.1", "start"],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            started_pg_ctl = (pg_ctl, pgdata)
            _wait_port("127.0.0.1", 5432, timeout_s=20.0)
    if _port_open("127.0.0.1", 5432):
        _ensure_pg_database()
        print("  [INFRA 1/3] PostgreSQL 16 Server      | 127.0.0.1:5432        | SAN SANG (UP)")
    else:
        print("  [LOI] Khong ket noi duoc PostgreSQL :5432! Hay chay setup_infra_windows.ps1 hoac docker compose up.")
        sys.exit(1)

    # 2. Redis Server (:6379)
    if not _port_open("127.0.0.1", 6379):
        redis_exe = os.path.join(INFRA_BIN, "redis", "redis-server.exe")
        if os.path.exists(redis_exe):
            p = subprocess.Popen(
                [redis_exe, "--port", "6379", "--bind", "127.0.0.1", "--save", "", "--appendonly", "no"],
                cwd=os.path.dirname(redis_exe),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            started_procs.append(("Redis", p))
            _wait_port("127.0.0.1", 6379, timeout_s=10.0)
    if _port_open("127.0.0.1", 6379):
        print("  [INFRA 2/3] Redis Cache & Lock Server | 127.0.0.1:6379        | SAN SANG (UP)")
    else:
        print("  [LOI] Khong ket noi duoc Redis :6379! Hay chay setup_infra_windows.ps1 hoac docker compose up.")
        sys.exit(1)

    # 3. Qdrant Vector Database (:6333)
    if not _port_open("127.0.0.1", 6333):
        qdrant_exe = os.path.join(INFRA_BIN, "qdrant", "qdrant.exe")
        qdrant_dir = os.path.join(INFRA_DATA, "qdrant")
        os.makedirs(qdrant_dir, exist_ok=True)
        if os.path.exists(qdrant_exe):
            q_env = os.environ.copy()
            q_env["QDRANT__SERVICE__HOST"] = "127.0.0.1"
            q_env["QDRANT__SERVICE__HTTP_PORT"] = "6333"
            q_env["QDRANT__STORAGE__STORAGE_PATH"] = os.path.join(qdrant_dir, "storage")
            q_env["QDRANT__STORAGE__SNAPSHOTS_PATH"] = os.path.join(qdrant_dir, "snapshots")
            p = subprocess.Popen(
                [qdrant_exe],
                cwd=qdrant_dir,
                env=q_env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            started_procs.append(("Qdrant", p))
            _wait_port("127.0.0.1", 6333, timeout_s=15.0)
    if _port_open("127.0.0.1", 6333):
        print("  [INFRA 3/3] Qdrant Vector Database    | http://127.0.0.1:6333 | SAN SANG (UP)")
    else:
        print("  [LOI] Khong ket noi duoc Qdrant :6333! Hay chay setup_infra_windows.ps1 hoac docker compose up.")
        sys.exit(1)

    return started_procs, started_pg_ctl


def main():
    procs = []
    infra_procs = []
    pg_ctl_info = None
    env = os.environ.copy()
    env["PYTHONPATH"] = BASE_DIR
    gateway_port = int(os.getenv("PORT", "8000"))
    gateway_host = "0.0.0.0" if os.getenv("PORT") else "127.0.0.1"
    boot_order = [
        (sid, name, mod, gateway_port if sid == 1 else port)
        for sid, name, mod, port in BOOT_ORDER
    ]

    print("=" * 80)
    print("  KHOI CHAY HE THONG CHATBOT ICTU: POSTGRESQL 16 + QDRANT + REDIS + 6 MICROSERVICES")
    print("=" * 80)

    try:
        infra_procs, pg_ctl_info = _start_portable_infra()
        print("-" * 80)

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

        print("-" * 80)
        print("  -> Giao dien Web 5 Tab RBAC : http://127.0.0.1:8000")
        print("  -> Qdrant Vector Dashboard  : http://127.0.0.1:6333/dashboard")
        print("  -> Kiem tra 6 Microservices : http://127.0.0.1:8000/api/v1/services/health")
        print("  -> Swagger tung dich vu     : http://127.0.0.1:8000..8005/docs")
        print("  -> Nhan Ctrl+C de dung sach toan bo dich vu.")
        print("=" * 80)

        while True:
            time.sleep(1.0)
            for svc_id, name, port, p in procs:
                if p.poll() is not None:
                    print(f"[CANH BAO] Dich vu {svc_id} ({name} :{port}) da dung voi ma {p.returncode}")
                    raise KeyboardInterrupt
    except KeyboardInterrupt:
        print("\nDang dung toan bo 6 Microservices va ha tang...")
    finally:
        for _, _, _, p in procs:
            if p.poll() is None:
                p.terminate()
        for _, _, _, p in procs:
            try:
                p.wait(timeout=3)
            except Exception:
                p.kill()
        for _, p in infra_procs:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=3)
                except Exception:
                    p.kill()
        if pg_ctl_info:
            pg_ctl, pgdata = pg_ctl_info
            subprocess.run(
                [pg_ctl, "-D", pgdata, "-m", "fast", "stop"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        print("Da dung sach 6 Microservices va PostgreSQL/Qdrant/Redis.")


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal.default_int_handler)
    main()
