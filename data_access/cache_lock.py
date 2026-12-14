"""
Tầng 3 (Data Access): Mô phỏng Redis (Bộ nhớ đệm câu trả lời + Xóa theo nhóm + Khóa tạm thời).
"""
import hashlib
import re
import threading
import time
import unicodedata
from typing import Any, Dict, Optional, Tuple


def normalize_query_key(query: str) -> str:
    text = query.strip().lower()
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]


class RedisSimulator:
    def __init__(self, default_ttl: int = 300):
        self.default_ttl = default_ttl
        self._lock = threading.Lock()
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._locks: Dict[str, Tuple[str, float]] = {}
        self.hits = 0
        self.misses = 0

    def get_cache(self, query: str) -> Optional[Dict[str, Any]]:
        key = normalize_query_key(query)
        now = time.time()
        with self._lock:
            entry = self._cache.get(key)
            if not entry:
                self.misses += 1
                return None
            if entry["expires_at"] < now:
                del self._cache[key]
                self.misses += 1
                return None
            self.hits += 1
            return entry["value"]

    def set_cache(self, query: str, value: Dict[str, Any], category: str = "general", ttl: Optional[int] = None):
        key = normalize_query_key(query)
        expires_at = time.time() + (ttl or self.default_ttl)
        with self._lock:
            self._cache[key] = {
                "value": value,
                "category": category,
                "expires_at": expires_at,
                "query_preview": query[:60],
            }

    def invalidate_by_category(self, category: str) -> int:
        """Xóa chọn lọc Cache theo nhóm tài liệu khi quản trị viên cập nhật quy chế/học phí mới."""
        with self._lock:
            keys_to_del = [
                k for k, v in self._cache.items() if v.get("category") == category or category == "all"
            ]
            for k in keys_to_del:
                del self._cache[k]
            return len(keys_to_del)

    def acquire_temp_lock(self, lock_key: str, owner: str, ttl_seconds: int = 15) -> Tuple[bool, Optional[str]]:
        """
        Khóa tạm thời trên Redis (tự hết hạn sau ttl_seconds).
        Trả về (True, owner) nếu giành khóa thành công; (False, current_owner) nếu đã có người giữ.
        """
        now = time.time()
        with self._lock:
            existing = self._locks.get(lock_key)
            if existing and existing[1] > now:
                return False, existing[0]
            self._locks[lock_key] = (owner, now + ttl_seconds)
            return True, owner

    def stats(self) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            active_keys = sum(1 for v in self._cache.values() if v["expires_at"] > now)
            active_locks = sum(1 for _, exp in self._locks.values() if exp > now)
            total = self.hits + self.misses
            hit_rate = round((self.hits / total) * 100, 1) if total > 0 else 0.0
            return {
                "hits": self.hits,
                "misses": self.misses,
                "hit_rate_pct": hit_rate,
                "active_cache_entries": active_keys,
                "active_locks": active_locks,
            }
