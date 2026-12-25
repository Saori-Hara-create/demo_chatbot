"""
Shared Contracts — Cấu hình ngoài (.env) theo nguyên tắc Defer Binding cho 6 Microservices.
Kết nối trực tiếp tới 3 hạ tầng lưu trữ thật: PostgreSQL 16, Qdrant Vector DB và Redis Server.
"""
import os


def _load_dotenv(env_path: str):
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_load_dotenv(os.path.join(BASE_DIR, ".env"))


class AppConfig:
    def __init__(self):
        self.confidence_threshold = float(os.getenv("CONFIDENCE_THRESHOLD", "0.6"))
        self.cache_ttl_seconds = int(os.getenv("CACHE_TTL_SECONDS", "300"))
        self.active_admission_year = int(os.getenv("ACTIVE_ADMISSION_YEAR", "2026"))
        self.rate_limit_per_min = int(os.getenv("RATE_LIMIT_PER_MIN", "120"))
        self.handover_lock_ttl_seconds = int(os.getenv("HANDOVER_LOCK_TTL_SECONDS", "15"))
        self.gemini_api_key = os.getenv("GEMINI_API_KEY", "")

        # Kết nối 3 hạ tầng thật (khớp 100% thiết kế Chương 3)
        self.database_url = os.getenv(
            "DATABASE_URL",
            "postgresql://postgres@127.0.0.1:5432/ictu_chatbot",
        )
        self.qdrant_url = os.getenv("QDRANT_URL", "http://127.0.0.1:6333")
        self.redis_url = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")

    def to_dict(self):
        return {
            "confidence_threshold": self.confidence_threshold,
            "cache_ttl_seconds": self.cache_ttl_seconds,
            "active_admission_year": self.active_admission_year,
            "rate_limit_per_min": self.rate_limit_per_min,
            "handover_lock_ttl_seconds": self.handover_lock_ttl_seconds,
            "database_engine": "PostgreSQL 16 (Database-per-Service Schemas)",
            "vector_engine": "Qdrant Vector Database",
            "cache_engine": "Redis Server",
            "llm_mode": "Google Gemini 1.5 Flash" if self.gemini_api_key else "Chế độ Guardrail Offline (Trả trích dẫn quy chế)",
        }
