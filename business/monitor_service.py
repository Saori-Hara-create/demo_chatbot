"""
Tầng 2 (Business Logic): Giám sát hiệu năng (P50/P95, Cache Hit Rate) & Mô phỏng Kubernetes HPA (UC-05).
"""
import threading
import time
from typing import Any, Dict, List


class MonitorService:
    def __init__(self, db, redis_sim, vector_store):
        self.db = db
        self.redis = redis_sim
        self.vector_store = vector_store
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
                "event": "Khởi tạo cụm Kubernetes: RAG Engine = 3 Pods, CMS = 2 Pods, CPU = 24%",
            }
        ]

    def record_query(self, latency_ms: float, is_handover: bool = False):
        with self._lock:
            self.total_queries += 1
            self.latencies_ms.append(round(latency_ms, 1))
            if len(self.latencies_ms) > 200:
                self.latencies_ms = self.latencies_ms[-200:]
            if is_handover:
                self.handover_count += 1

    def record_409(self):
        with self._lock:
            self.conflict_409_count += 1

    def simulate_peak_load(self, users: int = 5000) -> Dict[str, Any]:
        """Mô phỏng ngày công bố điểm chuẩn 5.000 thí sinh -> CPU >= 80% -> HPA scale RAG 3 -> 15 Pods."""
        with self._lock:
            self.simulated_users = users
            if users >= 3000:
                self.cpu_percent = 89
                self.rag_pods = 15
                self.cms_pods = 2  # CMS giữ nguyên 2 Pods (chứng minh scale độc lập Microservices!)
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

        self.db.add_audit_log("HPA_AUTOSCALE", "Kubernetes HPA", msg, latency_ms=12.0, status_code=200)
        return self.get_metrics()

    def get_metrics(self) -> Dict[str, Any]:
        with self._lock:
            lats = sorted(self.latencies_ms)
            n = len(lats)
            p50 = lats[int(n * 0.50)] if n else 0.0
            p95 = lats[min(n - 1, int(n * 0.95))] if n else 0.0
            cache_stats = self.redis.stats()
            return {
                "total_queries": self.total_queries,
                "handover_count": self.handover_count,
                "conflict_409_count": self.conflict_409_count,
                "p50_ms": round(p50, 1),
                "p95_ms": round(p95, 1),
                "cache": cache_stats,
                "simulated_users": self.simulated_users,
                "cpu_percent": self.cpu_percent,
                "rag_pods": self.rag_pods,
                "cms_pods": self.cms_pods,
                "hpa_status": self.hpa_status,
                "hpa_events": self.hpa_events,
                "vector_index_version": self.vector_store.index_version,
                "active_documents": len(self.db.list_documents(only_active=True)),
            }
