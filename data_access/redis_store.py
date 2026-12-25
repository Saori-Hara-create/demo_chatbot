"""
Tầng 3 (Data Access): Kết nối máy chủ Redis thật (redis-py).
- Bộ nhớ đệm câu trả lời RAG (< 100ms) có hỗ trợ xóa chọn lọc theo nhóm tài liệu (Redis Set).
- Khóa phân tán chống nhận trùng ca (SET key value NX EX 15).
"""
import hashlib
import json
import re
import unicodedata
from typing import Any, Dict, Optional, Tuple

import redis


def normalize_query_key(query: str) -> str:
    text = query.strip().lower()
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]


class RedisStore:
    def __init__(self, redis_url: str = "redis://127.0.0.1:6379/0", default_ttl: int = 300):
        self.redis_url = redis_url
        self.default_ttl = default_ttl
        self.client = redis.Redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
        )

    def ping(self) -> bool:
        try:
            return bool(self.client.ping())
        except Exception:
            return False

    def get_cache(self, query: str) -> Optional[Dict[str, Any]]:
        key = f"rag:cache:{normalize_query_key(query)}"
        raw = self.client.get(key)
        if not raw:
            self.client.incr("rag:stats:misses")
            return None
        self.client.incr("rag:stats:hits")
        return json.loads(raw)

    def set_cache(self, query: str, value: Dict[str, Any], category: str = "general", ttl: Optional[int] = None):
        key = f"rag:cache:{normalize_query_key(query)}"
        ttl_s = ttl or self.default_ttl
        pipe = self.client.pipeline()
        pipe.setex(key, ttl_s, json.dumps(value, ensure_ascii=False))
        pipe.sadd(f"rag:cat:{category}", key)
        pipe.expire(f"rag:cat:{category}", max(ttl_s * 2, 600))
        pipe.execute()

    def invalidate_by_category(self, category: str) -> int:
        """Xóa chọn lọc Cache theo nhóm tài liệu trên Redis khi quản trị viên cập nhật văn bản mới."""
        if category == "all":
            keys = list(self.client.scan_iter(match="rag:cache:*"))
            if keys:
                self.client.delete(*keys)
            cat_keys = list(self.client.scan_iter(match="rag:cat:*"))
            if cat_keys:
                self.client.delete(*cat_keys)
            return len(keys)

        cat_set = f"rag:cat:{category}"
        keys = list(self.client.smembers(cat_set))
        deleted = 0
        if keys:
            deleted = int(self.client.delete(*keys))
        self.client.delete(cat_set)
        return deleted

    def acquire_temp_lock(self, lock_key: str, owner: str, ttl_seconds: int = 15) -> Tuple[bool, Optional[str]]:
        """
        Khóa phân tán nguyên tử trên Redis: SET lock_key owner NX EX ttl_seconds.
        Trả về (True, owner) nếu giành khóa thành công; (False, current_owner) nếu đã có người giữ.
        """
        ok = self.client.set(lock_key, owner, nx=True, ex=ttl_seconds)
        if ok:
            return True, owner
        current = self.client.get(lock_key) or "cán bộ khác"
        return False, current

    def stats(self) -> Dict[str, Any]:
        hits = int(self.client.get("rag:stats:hits") or 0)
        misses = int(self.client.get("rag:stats:misses") or 0)
        active_keys = sum(1 for _ in self.client.scan_iter(match="rag:cache:*"))
        active_locks = sum(1 for _ in self.client.scan_iter(match="lock:handover:*"))
        total = hits + misses
        hit_rate = round((hits / total) * 100, 1) if total > 0 else 0.0
        return {
            "engine": "Redis Server",
            "hits": hits,
            "misses": misses,
            "hit_rate_pct": hit_rate,
            "active_cache_entries": active_keys,
            "active_locks": active_locks,
        }
