"""
===========================================================================
MICROSERVICE 6: ANALYTICS & AUDIT SERVICE — Port 8005
===========================================================================
Vai trò:
  - Database per Service: sở hữu riêng data/analytics_audit.db (bảng audit_logs).
  - Nhận sự kiện bất đồng bộ qua POST /internal/events (mô phỏng Consumer đọc RabbitMQ)
    từ 5 Microservices còn lại mà KHÔNG làm chậm luồng chat chính.
  - Tính toán chỉ số hiệu năng P50/P95, tổng truy vấn, số ca Handover, số lần chặn 409,
    tổng hợp tỷ lệ Cache Hit từ RAG Engine (:8001) & mô phỏng mở rộng Kubernetes HPA (3 -> 15 Pods).
"""
import threading
import time
from typing import Any, Dict, List

import httpx
from fastapi import FastAPI

from data_access.postgres_db import PostgresDatabase
from shared_contracts.config import AppConfig
from shared_contracts.schemas import AuditEventPayload, PeakSimRequest
from shared_contracts.service_registry import SERVICE_URLS

config = AppConfig()
db = PostgresDatabase(config.database_url, schema="audit_svc")

app = FastAPI(
    title="Microservice 6: Analytics & Audit Service",
    description="Tiêu thụ sự kiện bất đồng bộ, lưu nhật ký kiểm toán, tính P50/P95 và mô phỏng Kubernetes HPA.",
    version="2.0.0-microservices",
)


class _AnalyticsState:
    def __init__(self):
        self._lock = threading.Lock()
        self.latencies_ms: List[float] = [42.0, 58.0, 310.0, 480.0, 620.0, 890.0]
        self.total_queries = 0
        self.handover_count = 0
        self.conflict_409_count = 0
        self.simulated_users = 120
        self.cpu_percent = 24
        self.rag_pods = 3
        self.cms_pods = 2
        self.hpa_status = "Ổn định (Bình thường)"
        self.hpa_events: List[Dict[str, Any]] = [
            {
                "time": time.strftime("%H:%M:%S"),
                "event": "Khởi tạo cụm 6 Microservices: RAG Engine = 3 Pods, CMS = 2 Pods, CPU = 24%",
            }
        ]

    def record_event(self, ev: AuditEventPayload):
        with self._lock:
            if ev.is_query:
                self.total_queries += 1
                self.latencies_ms.append(round(ev.latency_ms, 1))
                if len(self.latencies_ms) > 200:
                    self.latencies_ms = self.latencies_ms[-200:]
            if ev.is_handover:
                self.handover_count += 1
            if ev.is_409:
                self.conflict_409_count += 1

    def simulate_peak(self, users: int) -> str:
        with self._lock:
            self.simulated_users = users
            if users >= 3000:
                self.cpu_percent = 89
                self.rag_pods = 15
                self.cms_pods = 2
                self.hpa_status = "HPA ĐÃ KÍCH HOẠT (Scale-out 3 → 15 Pods ≤ 3 phút)"
                msg = f"Cao điểm {users:,} thí sinh → CPU đạt {self.cpu_percent}% (≥ 80%) → K8s HPA tự mở rộng RAG: 3 → 15 Pods (CMS giữ nguyên 2 Pods)."
            else:
                self.cpu_percent = 26
                self.rag_pods = 3
                self.cms_pods = 2
                self.hpa_status = "Ổn định (Đã thu gọn về 3 Pods tiết kiệm chi phí)"
                msg = f"Lưu lượng trở về mức thường ({users:,} thí sinh) → CPU giảm còn {self.cpu_percent}% → K8s HPA thu gọn RAG về 3 Pods."
            self.hpa_events.insert(0, {"time": time.strftime("%H:%M:%S"), "event": msg})
            self.hpa_events = self.hpa_events[:15]
            return msg

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            lats = sorted(self.latencies_ms)
            n = len(lats)
            p50 = lats[int(n * 0.50)] if n else 0.0
            p95 = lats[min(n - 1, int(n * 0.95))] if n else 0.0
            return {
                "total_queries": self.total_queries,
                "handover_count": self.handover_count,
                "conflict_409_count": self.conflict_409_count,
                "p50_ms": round(p50, 1),
                "p95_ms": round(p95, 1),
                "simulated_users": self.simulated_users,
                "cpu_percent": self.cpu_percent,
                "rag_pods": self.rag_pods,
                "cms_pods": self.cms_pods,
                "hpa_status": self.hpa_status,
                "hpa_events": list(self.hpa_events),
            }


state = _AnalyticsState()


@app.get("/health")
async def health():
    return {
        "service": "analytics_audit",
        "port": 8005,
        "status": "UP",
        "database": "PostgreSQL (schema: audit_svc)",
    }


@app.post("/internal/events")
async def consume_event(ev: AuditEventPayload):
    """Nhận sự kiện bất đồng bộ từ các Microservices khác (mô phỏng RabbitMQ Consumer)."""
    state.record_event(ev)
    db.add_audit_log(
        ev.event_type,
        ev.actor,
        ev.summary,
        latency_ms=ev.latency_ms,
        status_code=ev.status_code,
    )
    return {"accepted": True}


async def _build_full_metrics() -> Dict[str, Any]:
    snap = state.snapshot()
    cache_stats = {"hits": 0, "misses": 0, "hit_rate_pct": 0.0, "entries": 0}
    index_version = 1
    active_documents = 6
    async with httpx.AsyncClient(timeout=2.0) as client:
        try:
            r1 = await client.get(f"{SERVICE_URLS['rag_engine']}/internal/rag/stats")
            if r1.status_code == 200:
                d1 = r1.json()
                cache_stats = d1.get("cache", cache_stats)
                index_version = d1.get("index_version", 1)
        except Exception:
            pass
        try:
            r2 = await client.get(f"{SERVICE_URLS['knowledge_cms']}/health")
            if r2.status_code == 200:
                active_documents = r2.json().get("active_documents", active_documents)
        except Exception:
            pass
    snap["cache"] = cache_stats
    snap["vector_index_version"] = index_version
    snap["active_documents"] = active_documents
    return snap


@app.get("/api/v1/monitor/metrics")
async def get_metrics():
    return await _build_full_metrics()


@app.post("/api/v1/monitor/simulate-peak")
async def simulate_peak(req: PeakSimRequest):
    msg = state.simulate_peak(req.users)
    db.add_audit_log("HPA_AUTOSCALE", "Kubernetes HPA", msg, latency_ms=12.0, status_code=200)
    return await _build_full_metrics()


@app.get("/api/v1/monitor/audit-logs")
async def get_audit_logs():
    return {"logs": db.list_audit_logs(limit=40)}
